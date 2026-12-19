"""Config flow for Hermes Assistant integration."""

import logging
import os
import re

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_NAME, CONF_URL

# Re-use the HermesApiClient for connection testing
from .api import (
    HermesApiClient,
    HermesApiError,
    HermesAuthError,
    HermesConnectionError,
    api_key_from_env,
)
from .const import API_KEY_ENV, DEFAULT_NAME, DEFAULT_PORT, DEFAULT_URL, DOMAIN

_LOGGER = logging.getLogger(__name__)


def _validate_url(url: str) -> tuple[str, int]:
    """Parse and validate a Hermes gateway URL.

    Returns (normalized_url, port).
    Raises vol.Invalid if the URL is malformed.
    """
    url = url.strip().rstrip("/")

    # Auto-append scheme
    if not url.startswith(("http://", "https://")):
        url = f"http://{url}"

    # Validate URL format
    if not re.match(r"^https?://[\w\-\.]+(:\d+)?/?$", url):
        raise vol.Invalid(
            "Invalid URL format. Use format: http://hostname:port or https://hostname"
        )

    # Extract port from URL
    port_match = re.search(r":(\d+)", url)
    port = int(port_match.group(1)) if port_match else DEFAULT_PORT

    return url, port


async def _async_test_connection(gateway_url: str, api_key: str, name: str) -> str | None:
    """Check that the gateway is reachable and accepts the API key.

    Returns None on success, or the error key to show in the form.
    """
    try:
        await HermesApiClient(gateway_url, api_key, name).async_check_api_key()
    except HermesAuthError:
        return "invalid_auth"
    except HermesConnectionError:
        return "cannot_connect"
    except (HermesApiError, ValueError) as err:
        # Something answered, but not like a Hermes API server (error page, HTML, ...)
        _LOGGER.warning("No Hermes API server at %s: %s", gateway_url, err)
        return "cannot_connect"
    except Exception:
        _LOGGER.exception("Unexpected error while testing the Hermes gateway")
        return "unknown"
    return None


class HermesConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):  # type: ignore[call-arg]
    """Config flow for Hermes Assistant.

    Supports three discovery modes:
    1. Manual — user provides gateway URL + API key
    2. Environment — auto-detect from API_SERVER_KEY and HERMES_GATEWAY_URL env vars
    3. Local scan — check localhost:8642 (default Hermes API server port)
    """

    VERSION = 1

    async def async_step_user(self, user_input: dict | None = None):
        """Handle a manual configuration flow."""
        errors = {}

        if user_input is not None:
            # Validate URL
            try:
                gateway_url, _port = _validate_url(user_input.get(CONF_URL, ""))
            except vol.Invalid:
                errors[CONF_URL] = "invalid_url"
                gateway_url = None

            if gateway_url and not errors:
                # Test connection
                api_key = user_input.get("api_key") or api_key_from_env()
                name = user_input.get(CONF_NAME, DEFAULT_NAME)

                error = await _async_test_connection(gateway_url, api_key, name)
                if error:
                    errors["base"] = error

            if not errors:
                return self.async_create_entry(
                    title=user_input.get(CONF_NAME, DEFAULT_NAME),
                    data={
                        "gateway_url": gateway_url,
                        "api_key": api_key,
                        "name": name,
                        "poll_interval": user_input.get("poll_interval", 30),
                    },
                )

        # Show form
        data_schema = vol.Schema(
            {
                vol.Optional(CONF_NAME, default=DEFAULT_NAME): str,
                vol.Required(CONF_URL, default=os.getenv("HERMES_GATEWAY_URL", DEFAULT_URL)): str,
                vol.Optional("api_key", default=api_key_from_env()): str,
                vol.Optional("poll_interval", default=30): int,
            }
        )

        if user_input is not None:
            # Keep what the user typed when the form comes back with an error
            data_schema = self.add_suggested_values_to_schema(data_schema, user_input)

        return self.async_show_form(
            step_id="user",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={
                "default_port": str(DEFAULT_PORT),
                "api_key_env": API_KEY_ENV,
                "gateway_url_env": "HERMES_GATEWAY_URL",
            },
        )

    async def async_step_env(self, user_input: dict | None = None):
        """Auto-detect configuration from environment variables.

        This step is shown when API_SERVER_KEY is set but no config entry exists yet.
        """
        gateway_url = os.getenv("HERMES_GATEWAY_URL", DEFAULT_URL)
        api_key = api_key_from_env()
        name = os.getenv("HERMES_NAME", DEFAULT_NAME)

        try:
            url, _port = _validate_url(gateway_url)
        except vol.Invalid:
            return await self.async_step_user()

        if await _async_test_connection(url, api_key, name):
            return await self.async_step_user()

        return self.async_create_entry(
            title=name,
            data={
                "gateway_url": url,
                "api_key": api_key,
                "name": name,
                "poll_interval": 30,
            },
        )
