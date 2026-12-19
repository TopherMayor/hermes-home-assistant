"""Constants for the Hermes Assistant Home Assistant integration."""


DOMAIN = "hermes_assistant"

DEFAULT_NAME = "Hermes"
DEFAULT_URL = "http://localhost:8642"
DEFAULT_PORT = 8642

API_KEY_ENV = "API_SERVER_KEY"
LEGACY_API_KEY_ENV = "HERMES_API_KEY"

PLATFORMS: list[str] = ["conversation", "sensor", "binary_sensor", "button", "event"]
