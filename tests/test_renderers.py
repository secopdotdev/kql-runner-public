"""Tests for TableRenderer, JsonRenderer, and CsvRenderer."""

from __future__ import annotations

import csv
import json
from io import StringIO
from typing import Any

import pytest
import typer

from kql_runner.cli import normalize_timespan_sentinel
from kql_runner.models import QueryResult
from kql_runner.renderers.csv_renderer import CsvRenderer
from kql_runner.renderers.json_renderer import JsonRenderer
from kql_runner.renderers.table import TableRenderer

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

FIXTURE = QueryResult(
    columns=["Timestamp", "DeviceName", "Action"],
    rows=[
        ["2026-06-10T00:00:00Z", "ws01", "Login"],
        ["2026-06-10T00:01:00Z", "ws02", "FileCreate"],
    ],
    partial=False,
    backend="sentinel",
)

PARTIAL_FIXTURE = QueryResult(
    columns=["Timestamp", "DeviceName", "Action"],
    rows=[
        ["2026-06-10T00:00:00Z", "ws01", "Login"],
        ["2026-06-10T00:01:00Z", "ws02", "FileCreate"],
    ],
    partial=True,
    backend="sentinel",
)

EMPTY_FIXTURE = QueryResult(
    columns=["A", "B"],
    rows=[],
    partial=False,
    backend="defender",
)

# ---------------------------------------------------------------------------
# TableRenderer tests
# ---------------------------------------------------------------------------


def test_table_renderer_contains_columns(capsys: pytest.CaptureFixture[str]) -> None:
    """TableRenderer output contains column headers."""
    renderer = TableRenderer()
    renderer.render(FIXTURE)
    out = capsys.readouterr().out
    assert "Timestamp" in out
    assert "DeviceName" in out
    assert "Action" in out


def test_table_renderer_no_partial_annotation(capsys: pytest.CaptureFixture[str]) -> None:
    """Full result (partial=False) has no [PARTIAL] annotation."""
    renderer = TableRenderer()
    renderer.render(FIXTURE)
    out = capsys.readouterr().out
    assert "[PARTIAL]" not in out


def test_table_renderer_partial_annotation(capsys: pytest.CaptureFixture[str]) -> None:
    """Partial result (partial=True) includes [PARTIAL] annotation."""
    renderer = TableRenderer()
    renderer.render(PARTIAL_FIXTURE)
    out = capsys.readouterr().out
    assert "[PARTIAL]" in out


def test_table_renderer_contains_data(capsys: pytest.CaptureFixture[str]) -> None:
    """TableRenderer output contains row data."""
    renderer = TableRenderer()
    renderer.render(FIXTURE)
    out = capsys.readouterr().out
    assert "ws01" in out
    assert "ws02" in out
    assert "Login" in out
    assert "FileCreate" in out


def test_table_renderer_empty(capsys: pytest.CaptureFixture[str]) -> None:
    """Empty QueryResult renders without error (empty table, no rows)."""
    renderer = TableRenderer()
    renderer.render(EMPTY_FIXTURE)
    out = capsys.readouterr().out
    # Headers must still appear
    assert "A" in out
    assert "B" in out


# ---------------------------------------------------------------------------
# JsonRenderer tests
# ---------------------------------------------------------------------------


def test_json_renderer_output(capsys: pytest.CaptureFixture[str]) -> None:
    """JsonRenderer produces a JSON object with __partial__ and rows keys."""
    renderer = JsonRenderer()
    renderer.render(FIXTURE)
    out = capsys.readouterr().out
    data: dict[str, Any] = json.loads(out)
    assert isinstance(data, dict)
    assert data["__partial__"] is False
    rows = data["rows"]
    assert len(rows) == 2
    assert rows[0]["Timestamp"] == "2026-06-10T00:00:00Z"
    assert rows[0]["DeviceName"] == "ws01"
    assert rows[0]["Action"] == "Login"
    assert rows[1]["DeviceName"] == "ws02"


def test_json_renderer_partial_flag(capsys: pytest.CaptureFixture[str]) -> None:
    """JsonRenderer sets __partial__=true for partial results."""
    renderer = JsonRenderer()
    renderer.render(PARTIAL_FIXTURE)
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["__partial__"] is True


def test_json_renderer_empty(capsys: pytest.CaptureFixture[str]) -> None:
    """Empty QueryResult renders with __partial__=false and empty rows list."""
    renderer = JsonRenderer()
    renderer.render(EMPTY_FIXTURE)
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data == {"__partial__": False, "rows": []}


def test_json_renderer_column_keys(capsys: pytest.CaptureFixture[str]) -> None:
    """Each dict in rows has keys matching the columns."""
    renderer = JsonRenderer()
    renderer.render(FIXTURE)
    out = capsys.readouterr().out
    data = json.loads(out)
    for row_dict in data["rows"]:
        assert set(row_dict.keys()) == {"Timestamp", "DeviceName", "Action"}


# ---------------------------------------------------------------------------
# CsvRenderer tests
# ---------------------------------------------------------------------------


def test_csv_renderer_header_and_rows(capsys: pytest.CaptureFixture[str]) -> None:
    """CsvRenderer header row ends with __partial__; data rows end with False."""
    renderer = CsvRenderer()
    renderer.render(FIXTURE)
    out = capsys.readouterr().out
    reader = csv.reader(out.splitlines())
    rows = list(reader)
    assert rows[0] == ["Timestamp", "DeviceName", "Action", "__partial__"]
    assert rows[1] == ["2026-06-10T00:00:00Z", "ws01", "Login", "False"]
    assert rows[2] == ["2026-06-10T00:01:00Z", "ws02", "FileCreate", "False"]


def test_csv_renderer_partial_flag(capsys: pytest.CaptureFixture[str]) -> None:
    """CsvRenderer data rows contain 'True' in __partial__ column for partial results."""
    renderer = CsvRenderer()
    renderer.render(PARTIAL_FIXTURE)
    out = capsys.readouterr().out
    reader = csv.reader(out.splitlines())
    rows = list(reader)
    assert rows[0][-1] == "__partial__"
    assert rows[1][-1] == "True"
    assert rows[2][-1] == "True"


def test_csv_renderer_empty(capsys: pytest.CaptureFixture[str]) -> None:
    """Empty QueryResult renders CSV with only the header row (incl. __partial__ column)."""
    renderer = CsvRenderer()
    renderer.render(EMPTY_FIXTURE)
    out = capsys.readouterr().out
    reader = csv.reader(out.splitlines())
    rows = list(reader)
    assert rows[0] == ["A", "B", "__partial__"]
    assert len(rows) == 1  # header only, no data rows


@pytest.mark.parametrize("value", ["[char]65 + [int]$x", "[/]", "[bold]x[/bold]", "a\\[b]"])
def test_table_renderer_prints_brackets_verbatim(
    value: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Bracketed data (e.g. PowerShell type casts) must not be read as rich markup."""
    result = QueryResult(columns=["[col]"], rows=[[value]], partial=False, backend="defender")
    TableRenderer().render(result)
    out = capsys.readouterr().out
    assert value in out
    assert "[col]" in out


def test_table_renderer_folds_long_values(capsys: pytest.CaptureFixture[str]) -> None:
    """A long unbroken value (hash, encoded command) wraps instead of being cut off."""
    result = QueryResult(columns=["h"], rows=[["z" * 300]], partial=False, backend="defender")
    TableRenderer().render(result)
    assert capsys.readouterr().out.count("z") == 300


def test_wide_result_keeps_every_value() -> None:
    """A result with many columns must not be squeezed until no value shows."""
    columns = [f"c{i}" for i in range(40)]
    buf = StringIO()
    result = QueryResult(
        columns=columns,
        rows=[[f"v{i}" for i in range(40)]],
        partial=False,
        backend="sentinel",
    )
    TableRenderer(file=buf).render(result)
    assert all(f"v{i}" in buf.getvalue() for i in range(40))


def test_bad_interval_start_is_rejected() -> None:
    with pytest.raises(typer.BadParameter):
        normalize_timespan_sentinel("junk/P1D")
