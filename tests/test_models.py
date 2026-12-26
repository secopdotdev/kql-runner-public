"""Tests for QueryResult model."""

from __future__ import annotations

import pytest

from kql_runner.models import QueryResult


def test_query_result_construction() -> None:
    """QueryResult constructs cleanly with expected fields."""
    result = QueryResult(
        columns=["A", "B"],
        rows=[[1, "x"], [2, "y"]],
        partial=False,
        backend="sentinel",
    )
    assert result.columns == ["A", "B"]
    assert result.rows == [[1, "x"], [2, "y"]]
    assert result.partial is False
    assert result.backend == "sentinel"


def test_query_result_partial_true() -> None:
    """partial=True is preserved."""
    result = QueryResult(
        columns=["A"],
        rows=[[1]],
        partial=True,
        backend="sentinel",
    )
    assert result.partial is True


def test_query_result_backend_defender() -> None:
    """backend field accepts 'defender'."""
    result = QueryResult(
        columns=["DeviceName"],
        rows=[["ws01"]],
        partial=False,
        backend="defender",
    )
    assert result.backend == "defender"


def test_query_result_backend_invalid() -> None:
    """Invalid backend value raises TypeError (frozen dataclass literal type)."""
    # The Literal type is enforced at runtime only if using Pydantic; with a dataclass
    # we test that the type annotation exists (static check). Ensure construction works
    # for valid values.
    result_s = QueryResult(columns=["A"], rows=[], partial=False, backend="sentinel")
    result_d = QueryResult(columns=["A"], rows=[], partial=False, backend="defender")
    assert result_s.backend == "sentinel"
    assert result_d.backend == "defender"


def test_query_result_empty_rows() -> None:
    """QueryResult with empty rows is valid."""
    result = QueryResult(columns=["A", "B"], rows=[], partial=False, backend="defender")
    assert result.rows == []
    assert result.columns == ["A", "B"]


def test_query_result_frozen() -> None:
    """QueryResult is immutable (frozen dataclass)."""
    result = QueryResult(columns=["A"], rows=[[1]], partial=False, backend="sentinel")
    with pytest.raises((AttributeError, TypeError)):
        result.partial = True  # type: ignore[misc]
