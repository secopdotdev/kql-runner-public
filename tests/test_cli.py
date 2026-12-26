"""Integration tests for the CLI — mocked backends, no live Azure."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import typer
from azure.core.exceptions import ClientAuthenticationError
from typer.testing import CliRunner

from kql_runner.cli import app, normalize_timespan_sentinel
from kql_runner.models import QueryResult

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE_KQL = str(FIXTURES / "sample.kql")

_REQUIRED_ENV = {
    "SENTINEL_RO_TENANT_ID": "tenant-s",
    "SENTINEL_RO_CLIENT_ID": "client-s",
    "SENTINEL_RO_CLIENT_SECRET": "secret-s",
    "SENTINEL_WORKSPACE_ID": "ws-guid",
    "DEFENDER_RO_TENANT_ID": "tenant-d",
    "DEFENDER_RO_CLIENT_ID": "client-d",
    "DEFENDER_RO_CLIENT_SECRET": "secret-d",
}

_SENTINEL_RESULT = QueryResult(
    columns=["EventID", "Computer"],
    rows=[["4625", "ws01"]],
    partial=False,
    backend="sentinel",
)

_DEFENDER_RESULT = QueryResult(
    columns=["Timestamp", "DeviceName"],
    rows=[["2026-06-10T00:00:00Z", "ws01"]],
    partial=False,
    backend="defender",
)

_PARTIAL_RESULT = QueryResult(
    columns=["EventID"],
    rows=[["4625"]],
    partial=True,
    backend="sentinel",
)

runner = CliRunner()


def _env_patch(monkeypatch: pytest.MonkeyPatch) -> None:
    for k, v in _REQUIRED_ENV.items():
        monkeypatch.setenv(k, v)


# ---------------------------------------------------------------------------
# Sentinel run, table output
# ---------------------------------------------------------------------------


def test_cli_sentinel_table_output(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sentinel run with table output exits 0 and contains column headers."""
    _env_patch(monkeypatch)

    with (
        patch("kql_runner.backends.sentinel.ClientSecretCredential"),
        patch("kql_runner.backends.sentinel.LogsQueryClient") as mock_logs_cls,
    ):
        mock_client = MagicMock()
        mock_client.query_workspace.return_value = _build_sentinel_success()
        mock_logs_cls.return_value = mock_client

        result = runner.invoke(app, [SAMPLE_KQL, "--backend", "sentinel", "--timespan", "PT1H"])

    assert result.exit_code == 0, result.output
    assert "EventID" in result.output
    assert "Computer" in result.output


def test_cli_defender_json_output(monkeypatch: pytest.MonkeyPatch) -> None:
    """Defender run with JSON output exits 0 and stdout is valid JSON."""
    _env_patch(monkeypatch)

    with (
        patch("kql_runner.backends.defender.ClientSecretCredential") as mock_cred_cls,
        patch("kql_runner.backends.defender.httpx") as mock_httpx,
    ):
        mock_cred = MagicMock()
        mock_token = MagicMock()
        mock_token.token = "fake-token"
        mock_cred.get_token.return_value = mock_token
        mock_cred_cls.return_value = mock_cred

        # Mock httpx.Client context manager
        mock_http = MagicMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "schema": [
                {"name": "Timestamp", "type": "DateTime"},
                {"name": "DeviceName", "type": "String"},
            ],
            "results": [{"Timestamp": "2026-06-10T00:00:00Z", "DeviceName": "ws01"}],
        }
        mock_http.__enter__ = MagicMock(return_value=mock_http)
        mock_http.__exit__ = MagicMock(return_value=False)
        mock_http.post.return_value = mock_response
        mock_httpx.Client.return_value = mock_http

        result = runner.invoke(
            app,
            [SAMPLE_KQL, "--backend", "defender", "--timespan", "P7D", "--output", "json"],
        )

    assert result.exit_code == 0, result.output
    # JsonRenderer now emits a JSON object with __partial__ and rows keys
    json_start = result.output.find("{")
    assert json_start >= 0, f"No JSON object in output: {result.output!r}"
    data = json.loads(result.output[json_start:])
    assert isinstance(data, dict)
    assert "__partial__" in data
    assert "rows" in data
    assert isinstance(data["rows"], list)


def test_cli_backend_both(monkeypatch: pytest.MonkeyPatch) -> None:
    """--backend both calls both clients and renders two results."""
    _env_patch(monkeypatch)

    with (
        patch("kql_runner.cli.SentinelClient") as mock_sent_cls,
        patch("kql_runner.cli.DefenderClient") as mock_def_cls,
    ):
        mock_sent = MagicMock()
        mock_sent.run.return_value = _SENTINEL_RESULT
        mock_sent_cls.return_value = mock_sent

        mock_def = MagicMock()
        mock_def.run.return_value = _DEFENDER_RESULT
        mock_def_cls.return_value = mock_def

        result = runner.invoke(app, [SAMPLE_KQL, "--backend", "both", "--timespan", "PT1H"])

    assert result.exit_code == 0, result.output
    assert mock_sent.run.call_count == 1
    assert mock_def.run.call_count == 1


def test_cli_missing_env_var_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing required env var → exit code 1 with helpful error message."""
    # Do NOT set any env vars
    for k in _REQUIRED_ENV:
        monkeypatch.delenv(k, raising=False)

    result = runner.invoke(app, [SAMPLE_KQL, "--backend", "sentinel", "--timespan", "PT1H"])

    assert result.exit_code == 1
    # Should mention a field name or .env.example
    assert "sentinel" in result.output.lower() or "env" in result.output.lower()


def test_cli_auth_error_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    """ClientAuthenticationError from SentinelClient → exit code 1 with message."""
    _env_patch(monkeypatch)

    with (
        patch("kql_runner.cli.SentinelClient") as mock_sent_cls,
    ):
        mock_sent = MagicMock()
        mock_sent.run.side_effect = ClientAuthenticationError(message="Auth failed")
        mock_sent_cls.return_value = mock_sent

        result = runner.invoke(
            app, [SAMPLE_KQL, "--backend", "sentinel", "--timespan", "PT1H"]
        )

    assert result.exit_code == 1
    assert "auth" in result.output.lower() or "authentication" in result.output.lower()


def test_cli_partial_result_table_shows_partial(monkeypatch: pytest.MonkeyPatch) -> None:
    """PARTIAL result with table renderer shows [PARTIAL] annotation."""
    _env_patch(monkeypatch)

    with (
        patch("kql_runner.cli.SentinelClient") as mock_sent_cls,
    ):
        mock_sent = MagicMock()
        mock_sent.run.return_value = _PARTIAL_RESULT
        mock_sent_cls.return_value = mock_sent

        result = runner.invoke(
            app, [SAMPLE_KQL, "--backend", "sentinel", "--timespan", "PT1H"]
        )

    assert result.exit_code == 0, result.output
    assert "[PARTIAL]" in result.output


def test_cli_verbose_shows_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    """--verbose flag prints frontmatter metadata before the result."""
    _env_patch(monkeypatch)

    with (
        patch("kql_runner.cli.SentinelClient") as mock_sent_cls,
    ):
        mock_sent = MagicMock()
        mock_sent.run.return_value = _SENTINEL_RESULT
        mock_sent_cls.return_value = mock_sent

        result = runner.invoke(
            app,
            [SAMPLE_KQL, "--backend", "sentinel", "--timespan", "PT1H", "--verbose"],
        )

    assert result.exit_code == 0, result.output
    # sample.kql has frontmatter with description
    assert "description" in result.output.lower() or "Sample query" in result.output


# ---------------------------------------------------------------------------
# Helper: build SDK-shaped response for Sentinel
# ---------------------------------------------------------------------------


def _build_sentinel_success() -> object:
    """Build a mock LogsQueryResult for the Sentinel success path."""
    from azure.monitor.query import LogsQueryResult, LogsTable

    table = LogsTable(
        name="PrimaryResult",
        columns=["EventID", "Computer"],
        columns_types=["string", "string"],
        rows=[["4625", "ws01"]],
    )
    return LogsQueryResult(tables=[table])


@pytest.mark.parametrize(
    "value", ["P1M", "P1Y", "P1W", "P", "PT", "junk5Djunk", "5D", "P1DT2Hx", "junkP1D"]
)
def test_unsupported_duration_is_rejected(value: str) -> None:
    """Months, years, weeks and malformed text must error, never shrink the time window."""
    with pytest.raises(typer.BadParameter):
        normalize_timespan_sentinel(value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("PT30M", timedelta(minutes=30)),
        ("P1DT2H", timedelta(days=1, hours=2)),
        ("PT1H30M15S", timedelta(hours=1, minutes=30, seconds=15)),
    ],
)
def test_supported_duration_is_parsed(value: str, expected: timedelta) -> None:
    assert normalize_timespan_sentinel(value) == expected
