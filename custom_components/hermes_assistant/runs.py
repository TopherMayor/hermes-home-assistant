"""runs.py — fire Home Assistant events for background Hermes runs."""

import asyncio
import logging

from homeassistant.core import HomeAssistant

from .api import HermesApiClient, HermesApiError, HermesAuthError, HermesConnectionError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# Seconds between two status checks. Hermes keeps a finished run for an hour.
RUN_POLL_INTERVAL = 5

# Hermes run status -> event name
_FINISHED = {
    "completed": "run_completed",
    "failed": "run_failed",
    "interrupted": "run_failed",
    "unknown": "run_failed",  # the gateway crashed during the run
    "cancelled": "run_cancelled",
}


async def async_watch_run(
    hass: HomeAssistant, client: HermesApiClient, gateway_url: str, run_id: str
) -> None:
    """Follow a run until it ends and fire an event for each change.

    Polls instead of reading the event stream, so a lost connection or a
    restarted gateway does not lose the result.
    """

    def fire(event: str, status: str, **data: object) -> None:
        hass.bus.async_fire(
            f"{DOMAIN}_{event}",
            {"run_id": run_id, "gateway_url": gateway_url, "status": status, **data},
        )

    fire("run_started", "started")
    reported: set[str] = set()
    while True:
        await asyncio.sleep(RUN_POLL_INTERVAL)
        try:
            run = await client.async_get_run_status(run_id)
        except HermesConnectionError as err:
            _LOGGER.debug("Cannot check run %s, trying again: %s", run_id, err)
            continue
        except (HermesApiError, HermesAuthError, ValueError) as err:
            if isinstance(err, HermesApiError) and (err.status or 0) >= 500:
                continue  # for example a proxy while the gateway restarts
            fire("run_failed", "unknown", output="", error=str(err))
            return

        status = run.get("status", "")
        if status in _FINISHED:
            event, output = _FINISHED[status], run.get("output") or ""
            # Hermes puts the error text of a failed run in the output
            error = (output or f"Run ended as {status}") if event == "run_failed" else None
            fire(event, status, output=output, error=error)
            return
        for prompt in run.get("pending_controls") or []:
            if prompt.get("kind") == "approval" and prompt.get("prompt_id") not in reported:
                reported.add(prompt.get("prompt_id"))
                fire("run_approval_required", status, approval=prompt)
