"""Tests for SentinelClient — all scenarios mocked, no live Azure required."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from azure.core.exceptions import HttpResponseError
from azure.monitor.query import (
    LogsQueryError,
    LogsQueryPartialResult,
    LogsQueryResult,
    LogsTable,
)

from kql_runner.backends.protocol import BackendProtocol
from kql_runner.backends.sentinel import SentinelClient
from kql_runner.backoff import ThrottleError
from kql_runner.config import Settings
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

TIMESPAN = timedelta(hours=1)
QUERY = "SecurityEvent | limit 10"


def _make_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    for k, v in _REQUIRED_FIELDS.items():
        monkeypatch.setenv(k, v)
    return Settings()  # type: ignore[call-arg]


def _make_success_response() -> LogsQueryResult:
    """Build a SUCCESS LogsQueryResult with two columns and one row."""
    table = LogsTable(
        name="PrimaryResult",
        columns=["A", "B"],
        columns_types=["string", "string"],
        rows=[["1", "x"]],
    )
    return LogsQueryResult(tables=[table])


def _make_partial_response(
    error_code: str = "ThrottledError",
    partial_data: list[Any] | None = None,
) -> LogsQueryPartialResult:
    """Build a PARTIAL LogsQueryPartialResult."""
    error = LogsQueryError(code=error_code, message=f"{error_code} encountered")
    if partial_data is None:
        table = LogsTable(
            name="PrimaryResult",
            columns=["A", "B"],
            columns_types=["string", "string"],
            rows=[["partial-val", "y"]],
        )
        partial_data = [table]
    return LogsQueryPartialResult(partial_data=partial_data, partial_error=error)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_sentinel_success(monkeypatch: pytest.MonkeyPatch) -> None:
    """SUCCESS response maps to QueryResult with partial=False."""
    settings = _make_settings(monkeypatch)
    response = _make_success_response()

    with (
        patch("kql_runner.backends.sentinel.ClientSecretCredential"),
        patch("kql_runner.backends.sentinel.LogsQueryClient") as mock_client_cls,
    ):
        mock_client = MagicMock()
        mock_client.query_workspace.return_value = response
        mock_client_cls.return_value = mock_client

        client = SentinelClient(settings)
        result = client.run(QUERY, TIMESPAN)

    assert isinstance(result, QueryResult)
    assert result.columns == ["A", "B"]
    assert result.rows == [["1", "x"]]
    assert result.partial is False
    assert result.backend == "sentinel"


def test_sentinel_partial_throttle_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """PARTIAL ThrottledError → partial=True, warning on stderr with 'ThrottledError'."""
    settings = _make_settings(monkeypatch)
    response = _make_partial_response(error_code="ThrottledError")

    with (
        patch("kql_runner.backends.sentinel.ClientSecretCredential"),
        patch("kql_runner.backends.sentinel.LogsQueryClient") as mock_client_cls,
    ):
        mock_client = MagicMock()
        mock_client.query_workspace.return_value = response
        mock_client_cls.return_value = mock_client

        client = SentinelClient(settings)
        result = client.run(QUERY, TIMESPAN)

    assert result.partial is True
    assert result.backend == "sentinel"
    captured = capsys.readouterr()
    assert "ThrottledError" in captured.err


def test_sentinel_partial_non_throttle(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """PARTIAL with a non-throttle error code → partial=True, error code in stderr."""
    settings = _make_settings(monkeypatch)
    response = _make_partial_response(error_code="TimeoutError")

    with (
        patch("kql_runner.backends.sentinel.ClientSecretCredential"),
        patch("kql_runner.backends.sentinel.LogsQueryClient") as mock_client_cls,
    ):
        mock_client = MagicMock()
        mock_client.query_workspace.return_value = response
        mock_client_cls.return_value = mock_client

        client = SentinelClient(settings)
        result = client.run(QUERY, TIMESPAN)

    assert result.partial is True
    captured = capsys.readouterr()
    assert "TimeoutError" in captured.err


def test_sentinel_partial_data_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PARTIAL with partial_data=None → partial=True, rows=[], no exception."""
    settings = _make_settings(monkeypatch)
    response = _make_partial_response(error_code="ThrottledError", partial_data=None)
    # Override: set partial_data to None explicitly (simulate SDK behavior)
    response.partial_data = None  # type: ignore[assignment]

    with (
        patch("kql_runner.backends.sentinel.ClientSecretCredential"),
        patch("kql_runner.backends.sentinel.LogsQueryClient") as mock_client_cls,
    ):
        mock_client = MagicMock()
        mock_client.query_workspace.return_value = response
        mock_client_cls.return_value = mock_client

        client = SentinelClient(settings)
        result = client.run(QUERY, TIMESPAN)

    assert result.partial is True
    assert result.rows == []
    assert result.columns == []


def test_sentinel_throttle_retry_success(monkeypatch: pytest.MonkeyPatch) -> None:
    """429 HttpResponseError on first 2 calls, success on 3rd → sleeps twice.

    Sleep is patched at the backoff module level because with_backoff() handles
    all sleeping (the sentinel module no longer calls time.sleep directly).
    """
    settings = _make_settings(monkeypatch)
    success_response = _make_success_response()

    throttle_error = HttpResponseError(message="Too Many Requests")
    throttle_error.status_code = 429  # type: ignore[attr-defined]

    side_effects = [throttle_error, throttle_error, success_response]

    with (
        patch("kql_runner.backends.sentinel.ClientSecretCredential"),
        patch("kql_runner.backends.sentinel.LogsQueryClient") as mock_client_cls,
        patch("kql_runner.backoff.time.sleep") as mock_sleep,
    ):
        mock_client = MagicMock()
        mock_client.query_workspace.side_effect = side_effects
        mock_client_cls.return_value = mock_client

        client = SentinelClient(settings)
        result = client.run(QUERY, TIMESPAN)

    assert result.partial is False
    assert result.rows == [["1", "x"]]
    assert mock_sleep.call_count == 2


def test_sentinel_throttle_exhaustion_raises_throttle_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """All attempts return 429 → ThrottleError (RuntimeError subclass) raised.

    Verifies the documented contract: exhausted retries raise ThrottleError
    (which is a RuntimeError) with a message containing the retry count.
    """
    settings = _make_settings(monkeypatch)

    throttle_error = HttpResponseError(message="Too Many Requests")
    throttle_error.status_code = 429  # type: ignore[attr-defined]

    with (
        patch("kql_runner.backends.sentinel.ClientSecretCredential"),
        patch("kql_runner.backends.sentinel.LogsQueryClient") as mock_client_cls,
        patch("kql_runner.backoff.time.sleep"),
    ):
        mock_client = MagicMock()
        # Always return 429 — more side-effects than max_retries to cover exhaustion
        mock_client.query_workspace.side_effect = [throttle_error] * 20
        mock_client_cls.return_value = mock_client

        client = SentinelClient(settings)
        with pytest.raises(ThrottleError) as exc_info:
            client.run(QUERY, TIMESPAN)

    # ThrottleError IS a RuntimeError — both assertions must pass
    assert isinstance(exc_info.value, RuntimeError)
    # Message includes the retry count (default 5)
    assert "5" in str(exc_info.value)


def test_sentinel_satisfies_protocol(monkeypatch: pytest.MonkeyPatch) -> None:
    """SentinelClient satisfies BackendProtocol via isinstance check."""
    settings = _make_settings(monkeypatch)
    with (
        patch("kql_runner.backends.sentinel.ClientSecretCredential"),
        patch("kql_runner.backends.sentinel.LogsQueryClient"),
    ):
        client = SentinelClient(settings)
    assert isinstance(client, BackendProtocol)


def test_sentinel_passes_client_secret_to_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _make_settings(monkeypatch)
    with patch("kql_runner.backends.sentinel.ClientSecretCredential") as credential:
        with patch("kql_runner.backends.sentinel.LogsQueryClient"):
            SentinelClient(settings)
    assert credential.call_args.kwargs["client_secret"] == "secret-s"
