"""BackendProtocol — structural interface for KQL backend clients.

Any class implementing ``run(query, timespan) -> QueryResult`` satisfies
this protocol. Use with ``isinstance(client, BackendProtocol)`` for runtime
checks (runtime_checkable).
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from kql_runner.models import QueryResult


@runtime_checkable
class BackendProtocol(Protocol):
    """Structural interface for backend query clients."""

    def run(self, query: str, timespan: Any) -> QueryResult:  # noqa: ANN401
        """Execute a KQL query and return normalized results.

        Args:
            query:    KQL query string — passed verbatim, never interpolated.
            timespan: Backend-specific timespan (timedelta/tuple for Sentinel;
                      ISO 8601 string for Defender).

        Returns:
            A :class:`QueryResult` with columns, rows, partial flag, and backend label.
        """
        ...
