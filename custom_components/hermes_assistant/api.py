"""API client for the Hermes gateway OpenAI-compatible API server."""

import json
import logging
import os
import ssl
from typing import Any

from .const import API_KEY_ENV, LEGACY_API_KEY_ENV

_LOGGER = logging.getLogger(__name__)

# Seconds to wait for status requests, which Hermes answers at once
POLL_TIMEOUT = 15


def api_key_from_env() -> str:
    """Return the gateway API key from the environment, or an empty string.

    Hermes names this setting API_SERVER_KEY. HERMES_API_KEY is the name this
    integration used before, and still works as a fallback.
    """
    return os.getenv(API_KEY_ENV) or os.getenv(LEGACY_API_KEY_ENV, "")


def _model_field(agent_id: str) -> dict[str, str]:
    """Return the model field of a request.

    Hermes can take an unknown name for a model of the provider, so leave the
    field out unless a name was chosen.
    """
    return {} if agent_id in ("", "default") else {"model": agent_id}


class HermesApiError(Exception):
    """General API error."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class HermesConnectionError(Exception):
    """Cannot connect to Hermes gateway."""
    pass


class HermesTimeoutError(HermesConnectionError):
    """Hermes did not answer in time."""


class HermesAuthError(Exception):
    """Authentication failed with Hermes gateway."""
    pass


class HermesApiClient:
    """Client for the Hermes gateway OpenAI-compatible REST API.

    The Hermes API server exposes the same endpoints as OpenAI's API:
    - POST /v1/chat/completions  — streaming or non-streaming chat
    - POST /v1/runs              — start a background agent run
    - GET  /v1/runs/{run_id}     — get run status
    - GET  /v1/models            — model list, used to test the API key
    - GET  /health               — simple health check
    - GET  /health/detailed      — rich status including model, context

    Auth: Bearer token in Authorization header (set via api_key or the API_SERVER_KEY env var).
    SSL: Uses system CA certs by default. Set HERMES_SSL_NO_VERIFY=1 to disable.
    """

    def __init__(
        self,
        gateway_url: str,
        api_key: str,
        name: str = "Hermes",
        timeout: int = 300,
    ):
        self._gateway_url = gateway_url.rstrip("/")
        self._api_key = api_key or api_key_from_env()
        self._name = name
        self._timeout = timeout
        self._session: Any | None = None
        self._ssl_context: ssl.SSLContext | None = None

        # Respect SSL env var
        if os.getenv("HERMES_SSL_NO_VERIFY") == "1":
            self._ssl_context = ssl.create_default_context()
            self._ssl_context.check_hostname = False
            self._ssl_context.verify_mode = ssl.CERT_NONE

    def _get_ssl(self) -> ssl.SSLContext | None:
        return self._ssl_context

    async def _request(
        self,
        method: str,
        path: str,
        json_data: dict | None = None,
        timeout: int | None = None,
        stream: bool = False,
        extra_headers: dict[str, str] | None = None,
    ) -> Any:
        """Make an HTTP request to the Hermes API server."""
        import aiohttp

        url = f"{self._gateway_url}{path}"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            **(extra_headers or {}),
        }

        if timeout is None:
            timeout = self._timeout

        connector = aiohttp.TCPConnector(ssl=self._get_ssl() or True)
        # Hermes sends nothing until a slow model is done, so limit only the connect time
        timeout_obj = aiohttp.ClientTimeout(total=timeout, sock_connect=10)

        try:
            async with aiohttp.ClientSession(connector=connector, timeout=timeout_obj) as session:
                async with session.request(
                    method, url, json=json_data, headers=headers
                ) as response:
                    if response.status == 401:
                        raise HermesAuthError(
                            f"Invalid API key for {url}. "
                            "It must match API_SERVER_KEY in ~/.hermes/.env on the Hermes host."
                        )
                    if response.status == 403:
                        raise HermesAuthError(
                            f"Access forbidden to {url}. Check your API key permissions."
                        )
                    if response.status >= 400:
                        body = await response.text()
                        raise HermesApiError(
                            f"API error {response.status} for {path}: {body[:500]}",
                            response.status,
                        )

                    if stream:
                        return response

                    text = await response.text()
                    if text:
                        return json.loads(text)
                    return None

        except aiohttp.ConnectionTimeoutError as e:
            raise HermesConnectionError(f"Connection error for {path}: {e}") from e
        except TimeoutError as e:
            raise HermesTimeoutError(f"Request to {path} timed out after {timeout}s") from e
        except aiohttp.ClientError as e:
            raise HermesConnectionError(f"Connection error for {path}: {e}") from e

    async def async_close(self) -> None:
        """Close the HTTP session."""
        if self._session:
            await self._session.close()
            self._session = None

    # -------------------------------------------------------------------------
    # Health & Status
    # -------------------------------------------------------------------------

    async def async_get_health(self) -> dict[str, Any]:
        """Get simple health status."""
        result = await self._request("GET", "/health", timeout=POLL_TIMEOUT)
        return result or {}

    async def async_get_detailed_health(self) -> dict[str, Any]:
        """Get detailed health status (includes model, context info)."""
        result = await self._request("GET", "/health/detailed", timeout=POLL_TIMEOUT)
        return result or {}

    async def async_check_api_key(self) -> None:
        """Raise if this is not a reachable Hermes gateway that accepts the API key.

        Model servers such as Ollama also answer /v1/models, often without a
        key, so first check that /health identifies itself as Hermes.

        Uses /v1/models because every Hermes release protects it. /health is
        public, and /health/detailed was public before Hermes v2026.7.1.
        """
        health = await self._request("GET", "/health", timeout=15)
        if not isinstance(health, dict) or health.get("platform") != "hermes-agent":
            raise HermesApiError("The server answered, but it is not a Hermes gateway")
        await self._request("GET", "/v1/models", timeout=15)

    async def async_get_capabilities(self) -> dict[str, Any]:
        """Get gateway capabilities (model, features, runtime, etc.).

        Returns an empty dict on connection/auth errors.
        """
        try:
            result = await self._request("GET", "/v1/capabilities", timeout=POLL_TIMEOUT)
            return result or {}
        except (HermesConnectionError, HermesAuthError, HermesApiError):
            return {}

    async def async_get_sessions(self) -> list[dict[str, Any]]:
        """Get the 200 most recently used sessions, the most Hermes returns at once.

        Returns an empty list on connection/auth errors.
        Each session includes: id, source, model, started_at, ended_at,
        end_reason, message_count, tool_call_count, input_tokens,
        output_tokens, cache_read_tokens, cache_write_tokens,
        reasoning_tokens, estimated_cost_usd, api_call_count, etc.
        """
        try:
            result = await self._request(
                "GET", "/api/sessions?limit=200", timeout=POLL_TIMEOUT
            )
            if isinstance(result, dict):
                return result.get("data", []) or []
            return result or []
        except (HermesConnectionError, HermesAuthError, HermesApiError):
            return []

    async def async_get_toolsets(self) -> list[dict[str, Any]]:
        """Get list of configured toolsets with enabled/configured state."""
        try:
            result = await self._request("GET", "/v1/toolsets", timeout=POLL_TIMEOUT)
            if isinstance(result, dict):
                return result.get("data", []) or []
            return result or []
        except (HermesConnectionError, HermesAuthError, HermesApiError):
            return []

    async def async_get_skills(self) -> list[dict[str, Any]]:
        """Get list of loaded skills."""
        try:
            result = await self._request("GET", "/v1/skills", timeout=POLL_TIMEOUT)
            if isinstance(result, dict):
                return result.get("data", []) or []
            return result or []
        except (HermesConnectionError, HermesAuthError, HermesApiError):
            return []

    async def async_get_status(self) -> dict[str, Any]:
        """Get current gateway status (used by sensor entity)."""
        try:
            return await self.async_get_detailed_health()
        except HermesConnectionError:
            # Gateway is down
            return {"online": False, "error": "gateway_offline"}
        except HermesAuthError:
            return {"online": False, "error": "auth_failed"}

    # -------------------------------------------------------------------------
    # Conversation (OpenAI Chat Completions compatible)
    # -------------------------------------------------------------------------

    async def async_converse(
        self,
        message: str,
        agent_id: str = "default",
        conversation_id: str | None = None,
        stream: bool = False,
        system_prompt: str | None = None,
    ) -> str:
        """Send a conversation message to Hermes.

        Uses the OpenAI-compatible /v1/chat/completions endpoint.
        Pass stream=True to get an async iterator of response chunks.

        Args:
            message: The user's message
            agent_id: Hermes model route to use (default: the model set in Hermes)
            conversation_id: Optional conversation ID for session continuity
            stream: Whether to stream the response
            system_prompt: Optional system prompt override

        Returns:
            The full response text (non-streaming), or an async iterator (streaming)
        """
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": message})

        payload = {
            **_model_field(agent_id),
            "messages": messages,
            "stream": stream,
        }

        # Hermes keeps the history of the session named in this header
        headers = {"X-Hermes-Session-Id": conversation_id} if conversation_id else None

        response = await self._request(
            "POST",
            "/v1/chat/completions",
            json_data=payload,
            extra_headers=headers,
        )

        if stream:
            return response  # Caller handles SSE streaming

        # Non-streaming: extract content from OpenAI response format
        if response and "choices" in response:
            choice = response["choices"][0]
            text = choice.get("message", {}).get("content", "")
            # A failed turn is still a 200, with the error as the text
            if choice.get("finish_reason") == "error":
                raise HermesApiError(text or "Unknown error")
            return text
        elif response and "error" in response:
            raise HermesApiError(response["error"].get("message", "Unknown error"))
        return ""

    async def async_send_message(
        self,
        message: str,
        session_id: str | None = None,
    ) -> str:
        """Send a message via the OpenAI Responses API and return the reply.

        Args:
            message: The message to send
            session_id: Name of the conversation to continue. Hermes keeps its
                history and creates it on first use.
        """
        payload = {"input": message}
        if session_id:
            payload["conversation"] = session_id

        response = await self._request("POST", "/v1/responses", json_data=payload) or {}
        # A failed turn is still a 200
        if response.get("status") == "failed":
            raise HermesApiError((response.get("error") or {}).get("message") or "Unknown error")

        # The output also lists tool calls, so take only the messages
        return "".join(
            part.get("text", "")
            for item in response.get("output", [])
            if item.get("type") == "message"
            for part in item.get("content", [])
            if part.get("type") == "output_text"
        )

    # -------------------------------------------------------------------------
    # Background Runs
    # -------------------------------------------------------------------------

    async def async_trigger_run(
        self,
        goal: str,
        agent_id: str = "default",
        session_key: str | None = None,
    ) -> dict[str, Any]:
        """Trigger a background Hermes agent run.

        Returns immediately. Use async_get_run_status() to poll for completion.

        Args:
            goal: The task/goal for the agent
            agent_id: Hermes model route to use (default: the model set in Hermes)
            session_key: Optional session key for memory scoping

        Returns:
            {"run_id": "...", "status": "started"}
        """
        result = await self._request(
            "POST",
            "/v1/runs",
            json_data={**_model_field(agent_id), "input": goal},
            timeout=30,
            extra_headers={"X-Hermes-Session-Key": session_key} if session_key else None,
        )
        if not result or not result.get("run_id"):
            raise HermesApiError("Hermes did not return a run ID")
        return {"run_id": result["run_id"], "status": result.get("status", "unknown")}

    async def async_get_run_status(self, run_id: str) -> dict[str, Any]:
        """Get the status of a background run."""
        result = await self._request("GET", f"/v1/runs/{run_id}", timeout=POLL_TIMEOUT)
        return result or {}

    async def async_approve_run(self, run_id: str) -> dict[str, Any]:
        """Approve a pending run (for approval-gated workflows)."""
        result = await self._request("POST", f"/v1/runs/{run_id}/approval")
        return result or {}

    async def async_stop_run(self, run_id: str) -> dict[str, Any]:
        """Stop an in-progress run."""
        result = await self._request("POST", f"/v1/runs/{run_id}/stop")
        return result or {}
