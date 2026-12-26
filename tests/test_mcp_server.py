from datetime import UTC, datetime
from typing import Any

import pytest

from kql_runner import mcp_server
from kql_runner.models import QueryResult


class _FakeClient:
    def __init__(self, backend: str = "sentinel") -> None:
        self._backend = backend

    def run(self, query: str, timespan: Any) -> QueryResult:
        return QueryResult(
            columns=["C"],
            rows=[["v"]],
            partial=False,
            backend=self._backend,  # type: ignore[arg-type]
        )


def _fake_settings() -> object:
    return object()


def _fake_sentinel(settings: Any) -> _FakeClient:
    return _FakeClient(backend="sentinel")


def _fake_defender(settings: Any) -> _FakeClient:
    return _FakeClient(backend="defender")


def test_run_kql_sentinel(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server, "Settings", _fake_settings)
    monkeypatch.setattr(mcp_server, "SentinelClient", _fake_sentinel)
    out = mcp_server.run_kql("Heartbeat | take 1", backend="sentinel", timespan="PT1H")
    assert out["backend"] == "sentinel"
    assert out["rows"] == [["v"]]


def test_run_kql_defender(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server, "Settings", _fake_settings)
    monkeypatch.setattr(mcp_server, "DefenderClient", _fake_defender)
    out = mcp_server.run_kql("DeviceInfo | take 1", backend="defender", timespan="P7D")
    assert out["backend"] == "defender"
    assert out["rows"] == [["v"]]


def test_run_kql_bad_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    # Monkeypatch Settings to a non-failing stub so that if the backend guard
    # did NOT fire first, Settings() would succeed and the test would pass
    # without reaching the validation error — proving the guard branch runs.
    monkeypatch.setattr(mcp_server, "Settings", lambda: object())
    with pytest.raises(ValueError, match="backend"):
        mcp_server.run_kql("x", backend="splunk", timespan="PT1H")  # type: ignore[arg-type]


class _DatetimeClient:
    def run(self, query: str, timespan: Any) -> QueryResult:
        return QueryResult(
            columns=["TimeGenerated", "Value"],
            rows=[[datetime(2026, 1, 1, 12, 0, tzinfo=UTC), "v"]],
            partial=False,
            backend="sentinel",
        )


def _fake_datetime_sentinel(settings: Any) -> _DatetimeClient:
    return _DatetimeClient()


def test_run_kql_datetime_is_json_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    # Sentinel rows can contain datetime values; the returned dict must be
    # JSON-able (datetime coerced to str), not raise during serialization.
    monkeypatch.setattr(mcp_server, "Settings", _fake_settings)
    monkeypatch.setattr(mcp_server, "SentinelClient", _fake_datetime_sentinel)
    out = mcp_server.run_kql("Heartbeat | take 1", backend="sentinel", timespan="PT1H")
    # The datetime in the row round-tripped through json.dumps(default=str) → str.
    assert isinstance(out["rows"][0][0], str)
    assert out["rows"][0][1] == "v"
