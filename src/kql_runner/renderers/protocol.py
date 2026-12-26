"""RendererProtocol — structural interface for output renderers."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from kql_runner.models import QueryResult


@runtime_checkable
class RendererProtocol(Protocol):
    """Structural interface for result renderers."""

    def render(self, result: QueryResult) -> None:
        """Render *result* to stdout (or the configured output stream)."""
        ...
