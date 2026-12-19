"""Tests for button entities that do not need a live gateway or SSH host."""

from __future__ import annotations

from unittest.mock import MagicMock

from custom_components.hermes_assistant.button import (
    HermesRestartButton,
    async_setup_entry,
)
from custom_components.hermes_assistant.const import DOMAIN


async def test_restart_button_only_added_with_ssh_host(mock_hass, mock_config_entry) -> None:
    mock_hass.data[DOMAIN] = {
        mock_config_entry.entry_id: {"coordinator": MagicMock(), "client": MagicMock()}
    }
    added: list = []
    await async_setup_entry(mock_hass, mock_config_entry, added.extend)
    assert not any(isinstance(b, HermesRestartButton) for b in added)

    mock_config_entry.data = {**mock_config_entry.data, "ssh_host": "hermes.test"}
    added.clear()
    await async_setup_entry(mock_hass, mock_config_entry, added.extend)
    assert any(isinstance(b, HermesRestartButton) for b in added)


async def test_restart_without_ssh_host_fires_failure(mock_hass, mock_config_entry) -> None:
    button = HermesRestartButton(mock_hass, mock_config_entry)
    await button.async_press()
    mock_hass.bus.async_fire.assert_called_once()
    event, data = mock_hass.bus.async_fire.call_args.args
    assert event == f"{DOMAIN}_restart_failed"
    assert data["reason"] == "ssh_host not configured"
