"""Tests for Settings (Pydantic BaseSettings config loader)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from kql_runner.config import Settings

# Minimal env dict with all required fields
_REQUIRED_FIELDS = {
    "SENTINEL_RO_TENANT_ID": "tenant-sentinel",
    "SENTINEL_RO_CLIENT_ID": "client-sentinel",
    "SENTINEL_RO_CLIENT_SECRET": "secret-sentinel",
    "SENTINEL_WORKSPACE_ID": "workspace-guid",
    "DEFENDER_RO_TENANT_ID": "tenant-defender",
    "DEFENDER_RO_CLIENT_ID": "client-defender",
    "DEFENDER_RO_CLIENT_SECRET": "secret-defender",
}


def test_settings_all_required_fields_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings loads when all required fields are provided."""
    for key, val in _REQUIRED_FIELDS.items():
        monkeypatch.setenv(key, val)
    settings = Settings()  # type: ignore[call-arg]
    assert settings.sentinel_ro_tenant_id == "tenant-sentinel"
    assert settings.sentinel_workspace_id == "workspace-guid"
    assert settings.defender_ro_client_id == "client-defender"


def test_settings_missing_sentinel_secret_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing SENTINEL_RO_CLIENT_SECRET raises ValidationError."""
    for key, val in _REQUIRED_FIELDS.items():
        monkeypatch.setenv(key, val)
    monkeypatch.delenv("SENTINEL_RO_CLIENT_SECRET", raising=False)
    with pytest.raises(ValidationError):
        Settings()  # type: ignore[call-arg]


def test_settings_secret_str_hides_value(monkeypatch: pytest.MonkeyPatch) -> None:
    """SecretStr fields do not reveal the actual value via str()."""
    for key, val in _REQUIRED_FIELDS.items():
        monkeypatch.setenv(key, val)
    settings = Settings()  # type: ignore[call-arg]
    # str() must NOT contain the actual secret
    assert "secret-sentinel" not in str(settings.sentinel_ro_client_secret)
    assert "secret-defender" not in str(settings.defender_ro_client_secret)


def test_settings_get_secret_value(monkeypatch: pytest.MonkeyPatch) -> None:
    """get_secret_value() returns the actual secret."""
    for key, val in _REQUIRED_FIELDS.items():
        monkeypatch.setenv(key, val)
    settings = Settings()  # type: ignore[call-arg]
    assert settings.sentinel_ro_client_secret.get_secret_value() == "secret-sentinel"
    assert settings.defender_ro_client_secret.get_secret_value() == "secret-defender"


def test_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """Optional fields have correct default values."""
    for key, val in _REQUIRED_FIELDS.items():
        monkeypatch.setenv(key, val)
    settings = Settings()  # type: ignore[call-arg]
    assert settings.sentinel_server_timeout == 180
    assert settings.defender_http_timeout == 180
    assert settings.backoff_max_retries == 5
