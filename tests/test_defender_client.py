"""Tests for DefenderClient — all HTTP interactions mocked via respx."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx
import pytest
import respx

from kql_runner.backends.defender import DefenderClient
from kql_runner.backends.protocol import BackendProtocol
from kql_runner.backoff import ThrottleError
from kql_runner.config import Settings
from kql_runner.exceptions import AuthorizationError
from kql_runner.models import QueryResult

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_REQUIRED_FIELDS = {
    "SENTINEL_RO_TENANT_ID": "tenant-s",
    "SENTINEL_RO_CLIENT_ID": "client-s",
    "SENTINEL_RO_CLIENT_SECRET": "secret-s",
    "SENTINEL_WORKSPACE_ID": "ws-guid",
    "DEFENDER_RO_TENANT_ID": "tenant-d",
    "DEFENDER_RO_CLIENT_ID": "client-d",
    "DEFENDER_RO_CLIENT_SECRET": "secret-d",
}

_HUNT_URL = "https://graph.microsoft.com/v1.0/security/runHuntingQuery"

_SUCCESS_BODY = {
    "schema": [
        {"name": "Timestamp", "type": "DateTime"},
        {"name": "DeviceName", "type": "String"},
    ],
    "results": [
        {"Timestamp": "2026-06-10T00:00:00Z", "DeviceName": "ws01"},
    ],
}


def _make_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    for k, v in _REQUIRED_FIELDS.items():
        monkeypatch.setenv(k, v)
    return Settings()  # type: ignore[call-arg]


def _patch_token() -> MagicMock:
    """Return a mock AccessToken with a fake bearer token."""
    mock_token = MagicMock()
    mock_token.token = "fake-token"
    mock_token.expires_on = 9999999999
    return mock_token


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@respx.mock
def test_defender_success(monkeypatch: pytest.MonkeyPatch) -> None:
    """200 response maps to QueryResult with correct columns/rows."""
    settings = _make_settings(monkeypatch)

    respx.post(_HUNT_URL).mock(return_value=httpx.Response(200, json=_SUCCESS_BODY))

    with patch(
        "kql_runner.backends.defender.ClientSecretCredential"
    ) as mock_cred_cls:
        mock_cred = MagicMock()
        mock_cred.get_token.return_value = _patch_token()
        mock_cred_cls.return_value = mock_cred

        client = DefenderClient(settings)
        result = client.run("DeviceEvents | limit 10", "P7D")

    assert isinstance(result, QueryResult)
    assert result.columns == ["Timestamp", "DeviceName"]
    assert result.rows == [["2026-06-10T00:00:00Z", "ws01"]]
    assert result.partial is False
    assert result.backend == "defender"


@respx.mock
def test_defender_column_ordering(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rows follow schema order even if result dict has keys in different order."""
    settings = _make_settings(monkeypatch)

    body = {
        "schema": [
            {"name": "A", "type": "String"},
            {"name": "B", "type": "String"},
        ],
        "results": [
            {"B": "val-b", "A": "val-a"},  # reversed key order
        ],
    }
    respx.post(_HUNT_URL).mock(return_value=httpx.Response(200, json=body))

    with patch("kql_runner.backends.defender.ClientSecretCredential") as mock_cred_cls:
        mock_cred = MagicMock()
        mock_cred.get_token.return_value = _patch_token()
        mock_cred_cls.return_value = mock_cred

        client = DefenderClient(settings)
        result = client.run("DeviceEvents | limit 10", "P7D")

    assert result.columns == ["A", "B"]
    assert result.rows == [["val-a", "val-b"]]  # schema order: A first


@respx.mock
def test_defender_429_retry_success(monkeypatch: pytest.MonkeyPatch) -> None:
    """First call returns 429 with Retry-After: 2; second returns 200.

    Sleep is patched at the backoff module level because with_backoff() handles
    all sleeping (the defender module no longer calls time.sleep directly).
    """
    settings = _make_settings(monkeypatch)

    respx.post(_HUNT_URL).mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "2"}, json={"error": "throttled"}),
            httpx.Response(200, json=_SUCCESS_BODY),
        ]
    )

    with (
        patch("kql_runner.backends.defender.ClientSecretCredential") as mock_cred_cls,
        patch("kql_runner.backoff.time.sleep") as mock_sleep,
    ):
        mock_cred = MagicMock()
        mock_cred.get_token.return_value = _patch_token()
        mock_cred_cls.return_value = mock_cred

        client = DefenderClient(settings)
        result = client.run("DeviceEvents | limit 10", "P7D")

    assert result.partial is False
    assert result.columns == ["Timestamp", "DeviceName"]
    # sleep must have been called with at least 2 seconds (Retry-After)
    mock_sleep.assert_called_once()
    call_arg = mock_sleep.call_args[0][0]
    assert call_arg >= 2


@respx.mock
def test_defender_throttle_exhaustion_raises_throttle_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """All attempts return 429 → ThrottleError (RuntimeError subclass) raised.

    Verifies the documented contract: exhausted retries raise ThrottleError
    (which is a RuntimeError) with a message containing the retry count.
    """
    settings = _make_settings(monkeypatch)

    # Always 429 — more responses than max_retries to ensure exhaustion
    respx.post(_HUNT_URL).mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "1"}, json={"error": "throttled"})
        ]
        * 20
    )

    with (
        patch("kql_runner.backends.defender.ClientSecretCredential") as mock_cred_cls,
        patch("kql_runner.backoff.time.sleep"),
    ):
        mock_cred = MagicMock()
        mock_cred.get_token.return_value = _patch_token()
        mock_cred_cls.return_value = mock_cred

        client = DefenderClient(settings)
        with pytest.raises(ThrottleError) as exc_info:
            client.run("DeviceEvents | limit 10", "P7D")

    # ThrottleError IS a RuntimeError — both assertions must pass
    assert isinstance(exc_info.value, RuntimeError)
    # Message includes the retry count (default 5)
    assert "5" in str(exc_info.value)


@respx.mock
def test_defender_403_raises_authorization_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """403 response raises AuthorizationError mentioning ThreatHunting.Read.All and SKU."""
    settings = _make_settings(monkeypatch)

    respx.post(_HUNT_URL).mock(return_value=httpx.Response(403, json={"error": "Forbidden"}))

    with patch("kql_runner.backends.defender.ClientSecretCredential") as mock_cred_cls:
        mock_cred = MagicMock()
        mock_cred.get_token.return_value = _patch_token()
        mock_cred_cls.return_value = mock_cred

        client = DefenderClient(settings)
        with pytest.raises(AuthorizationError) as exc_info:
            client.run("DeviceEvents | limit 10", "P7D")

    error_msg = str(exc_info.value)
    assert "ThreatHunting.Read.All" in error_msg
    assert "SKU" in error_msg


@respx.mock
def test_defender_token_header_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bearer token from ClientSecretCredential.get_token is sent in Authorization header."""
    settings = _make_settings(monkeypatch)

    captured_request: list[httpx.Request] = []

    def capture_and_respond(request: httpx.Request) -> httpx.Response:
        captured_request.append(request)
        return httpx.Response(200, json=_SUCCESS_BODY)

    respx.post(_HUNT_URL).mock(side_effect=capture_and_respond)

    with patch("kql_runner.backends.defender.ClientSecretCredential") as mock_cred_cls:
        mock_cred = MagicMock()
        mock_cred.get_token.return_value = _patch_token()
        mock_cred_cls.return_value = mock_cred

        client = DefenderClient(settings)
        client.run("DeviceEvents | limit 10", "P7D")

    assert len(captured_request) == 1
    auth_header = captured_request[0].headers.get("authorization", "")
    assert auth_header == "Bearer fake-token"


def test_defender_satisfies_protocol(monkeypatch: pytest.MonkeyPatch) -> None:
    """DefenderClient satisfies BackendProtocol via isinstance check."""
    settings = _make_settings(monkeypatch)
    with patch("kql_runner.backends.defender.ClientSecretCredential"):
        client = DefenderClient(settings)
    assert isinstance(client, BackendProtocol)


def test_defender_passes_client_secret_to_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _make_settings(monkeypatch)
    with patch("kql_runner.backends.defender.ClientSecretCredential") as credential:
        DefenderClient(settings)
    assert credential.call_args.kwargs["client_secret"] == "secret-d"
