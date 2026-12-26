"""DefenderClient — executes Advanced Hunting queries via Microsoft Graph.

Uses raw httpx against graph.microsoft.com/v1.0/security/runHuntingQuery.
Token is acquired via ClientSecretCredential (azure-identity); no full Graph SDK.
Backoff on HTTP 429 is handled by the shared :func:`kql_runner.backoff.with_backoff`
utility; Retry-After header value is propagated via :class:`~kql_runner.backoff.ThrottleError`.

Required app permission: ThreatHunting.Read.All (application, admin-consented).
Tenant must have Defender XDR / Microsoft 365 E5 / Defender for Endpoint Plan 2.
"""

from __future__ import annotations

from typing import Any

import httpx
from azure.identity import ClientSecretCredential

from kql_runner.backoff import ThrottleError, with_backoff
from kql_runner.config import Settings
from kql_runner.exceptions import AuthorizationError
from kql_runner.models import QueryResult

_HUNTING_URL = "https://graph.microsoft.com/v1.0/security/runHuntingQuery"
_GRAPH_SCOPE = "https://graph.microsoft.com/.default"


class DefenderClient:
    """Executes Advanced Hunting KQL via Microsoft Graph runHuntingQuery.

    Authentication is via ClientSecretCredential using the DEFENDER_RO_* env vars.
    Handles 429 throttling with exponential backoff (respecting Retry-After) via
    the shared :func:`~kql_runner.backoff.with_backoff` utility.
    """

    def __init__(self, settings: Settings) -> None:
        secret = settings.defender_ro_client_secret.get_secret_value()
        self._credential = ClientSecretCredential(
            tenant_id=settings.defender_ro_tenant_id,
            client_id=settings.defender_ro_client_id,
            client_secret=secret,
        )
        self._timeout = settings.defender_http_timeout
        self._max_retries = settings.backoff_max_retries

    def run(self, query: str, timespan: Any) -> QueryResult:  # noqa: ANN401
        """Execute *query* against Defender XDR Advanced Hunting.

        Args:
            query:    KQL query string — passed verbatim, never interpolated.
            timespan: ISO 8601 duration or interval string (e.g. "P7D",
                      "2026-06-01T00:00:00Z/P1D").

        Returns:
            A :class:`QueryResult` with partial=False.

        Raises:
            AuthorizationError: On HTTP 403 or 404 (permission or SKU issue).
            ThrottleError: When throttle retries are exhausted (subclass of RuntimeError).
            httpx.HTTPError: On other HTTP errors.
        """
        token = self._credential.get_token(_GRAPH_SCOPE).token

        with httpx.Client(timeout=self._timeout) as http:

            def _attempt() -> QueryResult:
                response = http.post(
                    _HUNTING_URL,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json",
                    },
                    json={"Query": query, "Timespan": str(timespan)},
                )

                if response.status_code == 200:
                    return self._normalize(response.json())

                if response.status_code in (403, 404):
                    raise AuthorizationError(
                        f"Defender {response.status_code} — verify: "
                        "(1) ThreatHunting.Read.All app permission admin-consented, "
                        "(2) tenant has Defender XDR / E5 entitlement (SKU required "
                        "even with permission granted)"
                    )

                if response.status_code == 429:
                    retry_after_header = response.headers.get("Retry-After")
                    throttle = ThrottleError(
                        f"Defender HTTP 429 — throttled (Retry-After: {retry_after_header})"
                    )
                    if retry_after_header is not None:
                        try:
                            throttle.retry_after = float(retry_after_header)
                        except ValueError:
                            throttle.retry_after = None
                    raise throttle

                response.raise_for_status()
                # raise_for_status raises for non-2xx; unreachable for 2xx paths above
                raise RuntimeError(  # pragma: no cover
                    f"Unexpected status {response.status_code} after raise_for_status"
                )

            return with_backoff(_attempt, max_retries=self._max_retries)

    @staticmethod
    def _normalize(body: dict[str, Any]) -> QueryResult:
        """Convert Graph runHuntingQuery response body to QueryResult."""
        schema = body.get("schema", [])
        results = body.get("results", [])
        columns = [col["name"] for col in schema]
        rows = [[row.get(col) for col in columns] for row in results]
        return QueryResult(
            columns=columns,
            rows=rows,
            partial=False,
            backend="defender",
        )
