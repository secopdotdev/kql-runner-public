"""FastMCP server exposing kql-runner — read-only KQL against Sentinel/Defender XDR."""
from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from kql_runner.backends.defender import DefenderClient
from kql_runner.backends.sentinel import SentinelClient
from kql_runner.cli import normalize_timespan_defender, normalize_timespan_sentinel
from kql_runner.config import Settings

mcp = FastMCP("kql-runner")


@mcp.tool()
def run_kql(
    query: str,
    backend: Literal["sentinel", "defender"] = "sentinel",
    timespan: str = "PT1H",
) -> dict[str, Any]:
    """Execute a KQL query (read-only) against Microsoft Sentinel or Defender XDR.

    Args:
        query: KQL query string (passed verbatim, never interpolated).
        backend: "sentinel" or "defender".
        timespan: ISO-8601 duration (PT1H, P7D) or interval (start/duration).
    Returns:
        QueryResult as a JSON-able dict: columns, rows, partial, backend.
    """
    # Validate the backend BEFORE constructing Settings: MCP clients send
    # arbitrary JSON strings regardless of the Literal annotation, so this is a
    # live runtime boundary that must fire before any env-dependent work.
    if backend not in ("sentinel", "defender"):  # pyright: ignore[reportUnnecessaryContains]
        raise ValueError(f"backend must be 'sentinel' or 'defender', got {backend!r}")

    try:
        settings = Settings()  # type: ignore[call-arg]  # pydantic-settings fills from env
    except ValidationError as exc:
        missing = ", ".join(str(e["loc"]) for e in exc.errors())
        raise ValueError(f"kql-runner config incomplete: {missing}") from exc

    if backend == "sentinel":
        client: SentinelClient | DefenderClient = SentinelClient(settings)
        try:
            ts: Any = normalize_timespan_sentinel(timespan)
        except Exception as exc:
            raise ValueError(f"invalid timespan {timespan!r}: {exc}") from exc
    else:
        client = DefenderClient(settings)
        try:
            ts = normalize_timespan_defender(timespan)
        except Exception as exc:
            raise ValueError(f"invalid timespan {timespan!r}: {exc}") from exc

    result = client.run(query, ts)
    # asdict() does not coerce non-JSON-native values (e.g. datetime in Sentinel
    # rows); round-trip through json with default=str so the dict is truly JSON-able.
    return json.loads(json.dumps(asdict(result), default=str))


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
