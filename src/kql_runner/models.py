"""Canonical normalized query result container.

QueryResult is backend-agnostic: both SentinelClient and DefenderClient
return instances of this type. Downstream renderers only depend on this model.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class QueryResult:
    """Immutable, normalized result from any KQL backend.

    Attributes:
        columns:  Ordered column names.
        rows:     Result rows, each a list whose values align with ``columns``.
        partial:  True if the backend returned a PARTIAL/truncated result.
        backend:  Which backend produced this result.
    """

    columns: list[str]
    rows: list[list[Any]]
    partial: bool
    backend: Literal["sentinel", "defender"]
