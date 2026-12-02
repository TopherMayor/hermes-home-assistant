"""Tests for config flow URL validation."""

from __future__ import annotations

import pytest
import voluptuous as vol

from custom_components.hermes_assistant.config_flow import _validate_url
from custom_components.hermes_assistant.const import DEFAULT_PORT


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://hermes.test:9000", ("http://hermes.test:9000", 9000)),
        ("https://hermes.test/", ("https://hermes.test", DEFAULT_PORT)),
        ("hermes.test:8642", ("http://hermes.test:8642", 8642)),
        ("  http://localhost:8642/  ", ("http://localhost:8642", 8642)),
    ],
)
def test_validate_url_normalizes(raw: str, expected: tuple[str, int]) -> None:
    assert _validate_url(raw) == expected


@pytest.mark.parametrize("raw", ["http://bad host", "http://host/path", "ftp://x"])
def test_validate_url_rejects_malformed(raw: str) -> None:
    with pytest.raises(vol.Invalid):
        _validate_url(raw)
