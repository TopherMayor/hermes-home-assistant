"""Constants for the Hermes Assistant Home Assistant integration."""

from typing import List

DOMAIN = "hermes_assistant"

DEFAULT_NAME = "Hermes"
DEFAULT_URL = "http://localhost:8642"
DEFAULT_PORT = 8642

# All platforms this integration can register. The actual set is selected
# per-config-entry via entry.options["platforms"] (default: ["conversation"]).
# This keeps HA's voice/Assist pipeline + 3 services enabled by default while
# letting users opt in to diagnostic sensors, control buttons, and event
# entities if they want them.
ALL_PLATFORMS: List[str] = [
    "conversation",
    "sensor",
    "binary_sensor",
    "button",
    "event",
]

# Backwards-compatible alias used by some platform modules.
PLATFORMS: List[str] = ALL_PLATFORMS

# Default platform set when the user hasn't explicitly configured entry.options.
# Conversation is always-on for HA Voice / Assist; the rest are opt-in.
DEFAULT_PLATFORMS: List[str] = ["conversation"]

# Event types dispatched by this integration
EVENT_RUN_COMPLETED = f"{DOMAIN}_run_completed"
EVENT_RESPONSE_READY = f"{DOMAIN}_response_ready"
EVENT_STREAMING_DELTA = f"{DOMAIN}_streaming_delta"
