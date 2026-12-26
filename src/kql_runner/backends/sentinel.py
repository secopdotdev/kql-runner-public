"""SentinelClient — executes KQL against an Azure Log Analytics workspace.

Uses azure-monitor-query LogsQueryClient with full PARTIAL result surfacing
and exponential backoff on HTTP 429 / ThrottledError via the shared
:func:`kql_runner.backoff.with_backoff` utility.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from typing import Any

from azure.core.exceptions import HttpResponseError
from azure.identity import ClientSecretCredential
from azure.monitor.query import LogsQueryClient, LogsQueryStatus

from kql_runner.backoff import ThrottleError, with_backoff
from kql_runner.config import Settings
from kql_runner.models import QueryResult

# Timespan accepted by azure-monitor-query
_Timespan = timedelta | tuple[datetime, timedelta] | tuple[datetime, datetime] | None


class SentinelClient:
    """Executes KQL against a Sentinel / Log Analytics workspace.

    Authentication is via ClientSecretCredential using the SENTINEL_RO_* env vars.
    Results include PARTIAL surfacing: callers never receive truncated data silently.
    Backoff on HTTP 429 is handled by the shared :func:`~kql_runner.backoff.with_backoff`
    utility; :class:`~kql_runner.backoff.ThrottleError` is raised when retries are
    exhausted (it is a subclass of :class:`RuntimeError`).
    """

    def __init__(self, settings: Settings) -> None:
        secret = settings.sentinel_ro_client_secret.get_secret_value()
        credential = ClientSecretCredential(
            tenant_id=settings.sentinel_ro_tenant_id,
            client_id=settings.sentinel_ro_client_id,
            client_secret=secret,
        )
        self._client = LogsQueryClient(credential)
        self._workspace_id = settings.sentinel_workspace_id
        self._server_timeout = settings.sentinel_server_timeout
        self._max_retries = settings.backoff_max_retries

    def run(self, query: str, timespan: Any) -> QueryResult:  # noqa: ANN401
        """Execute *query* against the configured workspace.

        Retries on HTTP 429 with exponential backoff (base 1s, cap 60s) via
        the shared :func:`~kql_runner.backoff.with_backoff` wrapper.
        PARTIAL results are surfaced as warnings on stderr; never silently dropped.

        Args:
            query:    KQL query string — passed verbatim to the API.
            timespan: timedelta, (datetime, timedelta), (datetime, datetime), or None.

        Returns:
            A :class:`QueryResult` with partial=False on success, partial=True on PARTIAL.

        Raises:
            ThrottleError: When throttle retries are exhausted (subclass of RuntimeError).
            azure.core.exceptions.HttpResponseError: On non-retriable errors.
        """

        def _attempt() -> QueryResult:
            try:
                response = self._client.query_workspace(
                    workspace_id=self._workspace_id,
                    query=query,
                    timespan=timespan,
                    server_timeout=self._server_timeout,
                )
            except HttpResponseError as exc:
                if exc.status_code == 429:
                    throttle = ThrottleError(str(exc))
                    throttle.retry_after = None
                    raise throttle from exc
                raise

            if response.status == LogsQueryStatus.SUCCESS:
                table = response.tables[0]
                columns = list(table.columns)
                rows = [list(row) for row in table.rows]
                return QueryResult(
                    columns=columns,
                    rows=rows,
                    partial=False,
                    backend="sentinel",
                )

            # PARTIAL result — surface warning, never silently truncate
            partial_error = response.partial_error
            error_code = partial_error.code if partial_error else "UnknownPartial"
            error_msg = partial_error.message if partial_error else "Partial result received"
            print(
                f"WARNING: PARTIAL result from Sentinel — {error_code}: {error_msg}",
                file=sys.stderr,
            )

            partial_data = response.partial_data
            if partial_data:
                table = partial_data[0]
                columns = list(table.columns)
                rows = [list(row) for row in table.rows]
            else:
                columns = []
                rows = []

            return QueryResult(
                columns=columns,
                rows=rows,
                partial=True,
                backend="sentinel",
            )

        return with_backoff(_attempt, max_retries=self._max_retries)
