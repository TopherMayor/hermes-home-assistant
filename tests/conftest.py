"""Shared test setup.

The unit tests exercise the integration's own logic without a Home Assistant
install. When ``homeassistant`` is not importable, minimal stand-in modules are
registered so the integration modules can be imported as a package.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


class _StubMeta(type):
    """Metaclass whose unknown class attributes resolve to their own names."""

    def __getattr__(cls, name: str) -> str:
        if name.startswith("__"):
            raise AttributeError(name)
        return name

    def __getitem__(cls, item: object) -> _StubMeta:
        return cls


class _StubBase(metaclass=_StubMeta):
    """Generic stand-in for Home Assistant base classes and helpers."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        self.args = args
        self.kwargs = kwargs

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__()


class _StubModule(types.ModuleType):
    """Module whose unknown attributes resolve to generated stub classes."""

    def __getattr__(self, name: str) -> object:
        if name.startswith("__"):
            raise AttributeError(name)
        stub = _StubMeta(name, (_StubBase,), {})
        setattr(self, name, stub)
        return stub


_HA_MODULES = [
    "homeassistant",
    "homeassistant.components",
    "homeassistant.components.binary_sensor",
    "homeassistant.components.button",
    "homeassistant.components.conversation",
    "homeassistant.components.event",
    "homeassistant.components.sensor",
    "homeassistant.config_entries",
    "homeassistant.const",
    "homeassistant.core",
    "homeassistant.exceptions",
    "homeassistant.helpers",
    "homeassistant.helpers.config_validation",
    "homeassistant.helpers.device_registry",
    "homeassistant.helpers.entity",
    "homeassistant.helpers.intent",
    "homeassistant.helpers.update_coordinator",
    "homeassistant.util",
    "homeassistant.util.dt",
]


def _install_homeassistant_stubs() -> None:
    for name in _HA_MODULES:
        module = _StubModule(name)
        module.__path__ = []  # mark as a package so submodules resolve
        sys.modules[name] = module
    for name in _HA_MODULES:
        parent, _, child = name.rpartition(".")
        if parent:
            setattr(sys.modules[parent], child, sys.modules[name])

    exceptions = sys.modules["homeassistant.exceptions"]
    exceptions.ConfigEntryNotReady = type("ConfigEntryNotReady", (Exception,), {})
    const = sys.modules["homeassistant.const"]
    const.CONF_NAME = "name"
    const.CONF_URL = "url"


if importlib.util.find_spec("homeassistant") is None:
    _install_homeassistant_stubs()


@pytest.fixture
def mock_hass() -> MagicMock:
    """A minimal hass object with an event bus."""
    hass = MagicMock()
    hass.data = {}
    hass.bus = MagicMock()
    return hass


@pytest.fixture
def mock_config_entry() -> MagicMock:
    """A config entry for the Hermes integration without SSH settings."""
    entry = MagicMock()
    entry.entry_id = "test_entry_123"
    entry.data = {
        "gateway_url": "http://localhost:8642",
        "api_key": "test-api-key",
        "name": "Hermes",
    }
    entry.options = {}
    return entry
