"""Consistency checks between the manifest, constants and platform modules."""

from __future__ import annotations

import importlib
import json
from pathlib import Path

from custom_components.hermes_assistant.const import DOMAIN, PLATFORMS
from custom_components.hermes_assistant.sensor import SENSORS

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components" / "hermes_assistant"


def test_manifest_matches_domain() -> None:
    manifest = json.loads((COMPONENT / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == DOMAIN
    assert manifest["config_flow"] is True


def test_every_platform_module_imports() -> None:
    for platform in PLATFORMS:
        module = importlib.import_module(f"custom_components.hermes_assistant.{platform}")
        assert hasattr(module, "async_setup_entry"), platform


def test_sensor_definitions_are_unique_and_complete() -> None:
    keys = [sensor[0] for sensor in SENSORS]
    assert len(keys) == len(set(keys))
    assert all(len(sensor) == 7 for sensor in SENSORS)
