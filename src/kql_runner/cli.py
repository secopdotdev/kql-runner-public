"""kql-runner CLI — entry point for executing KQL files against Sentinel/Defender.

Usage:
    kql-runner <query_file> [--backend sentinel|defender|both]
                            [--timespan PT1H]
                            [--output table|json|csv]
                            [--verbose]
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

import typer
from azure.core.exceptions import ClientAuthenticationError
from pydantic import ValidationError

from kql_runner.backends.defender import DefenderClient
from kql_runner.backends.sentinel import SentinelClient
from kql_runner.config import Settings
from kql_runner.exceptions import AuthorizationError, KqlRunnerError
from kql_runner.loader import KqlLoader
from kql_runner.models import QueryResult
from kql_runner.renderers.csv_renderer import CsvRenderer
from kql_runner.renderers.json_renderer import JsonRenderer
from kql_runner.renderers.table import TableRenderer

app = typer.Typer(
    name="kql-runner",
    help="Execute KQL queries against Sentinel and Defender XDR.",
    no_args_is_help=True,
    # Tracebacks must never print local variables: they can hold bearer tokens.
    pretty_exceptions_show_locals=False,
)


class BackendChoice(StrEnum):
    sentinel = "sentinel"
    defender = "defender"
    both = "both"


class OutputChoice(StrEnum):
    table = "table"
    json = "json"
    csv = "csv"


# ---------------------------------------------------------------------------
# Timespan normalization
# ---------------------------------------------------------------------------


def normalize_timespan_sentinel(
    ts: str,
) -> timedelta | tuple[datetime, timedelta] | tuple[datetime, datetime]:
    """Convert a user-supplied timespan string to the Sentinel SDK timespan type.

    Supports:
    - ISO 8601 durations: ``PT1H``, ``P7D``, ``P1D``, ``PT30M``
    - ISO 8601 intervals: ``2026-06-01T00:00:00Z/P1D``

    Returns a :class:`timedelta` for durations, or a ``(datetime, timedelta)``
    tuple for interval strings. Give interval starts an offset (``Z`` or ``+00:00``).
    """
    if "/" in ts:
        start_str, duration_str = ts.split("/", 1)
        try:
            start = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
        except ValueError as exc:
            raise typer.BadParameter(f"invalid interval start: {start_str!r}") from exc
        delta = _parse_iso_duration(duration_str)
        return (start, delta)
    return _parse_iso_duration(ts)


_ISO_DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")


def _parse_iso_duration(duration: str) -> timedelta:
    """Parse a simple ISO 8601 duration string into a :class:`timedelta`.

    Supports days (``P#D``), hours (``PT#H``), minutes (``PT#M``), seconds
    (``PT#S``) and combinations like ``P1DT2H``. Years, months and weeks are
    rejected: ``P1M`` means one month and must not be read as one minute.
    """
    match = _ISO_DURATION.fullmatch(duration)
    days, hours, minutes, seconds = (
        (int(part or 0) for part in match.groups()) if match else (0, 0, 0, 0)
    )
    total_seconds = days * 86400 + hours * 3600 + minutes * 60 + seconds

    if total_seconds == 0:
        raise typer.BadParameter(f"Cannot parse ISO 8601 duration: {duration!r}")

    return timedelta(seconds=total_seconds)


def normalize_timespan_defender(ts: str) -> str:
    """Validate and return the timespan string for Defender (pass-through with basic check)."""
    if not ts:
        raise typer.BadParameter("--timespan is required")
    return ts


# ---------------------------------------------------------------------------
# Renderer factory
# ---------------------------------------------------------------------------


def _make_renderer(output: OutputChoice) -> Any:  # noqa: ANN401
    if output == OutputChoice.json:
        return JsonRenderer()
    if output == OutputChoice.csv:
        return CsvRenderer()
    return TableRenderer()


# ---------------------------------------------------------------------------
# CLI commands
# ---------------------------------------------------------------------------


@app.command()
def run(
    query_file: Annotated[Path, typer.Argument(help="Path to the .kql file to execute.")],
    backend: Annotated[
        BackendChoice,
        typer.Option("--backend", help="Which backend(s) to query."),
    ] = BackendChoice.sentinel,
    timespan: Annotated[
        str,
        typer.Option("--timespan", help="ISO 8601 duration or interval (e.g. PT1H, P7D)."),
    ] = "PT1H",
    output: Annotated[
        OutputChoice,
        typer.Option("--output", help="Output format: table, json, or csv."),
    ] = OutputChoice.table,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", help="Print frontmatter metadata before results."),
    ] = False,
) -> None:
    """Execute a KQL file against Sentinel and/or Defender XDR."""
    try:
        settings = Settings()  # type: ignore[call-arg]  # pydantic-settings fills from env
    except ValidationError as exc:
        missing = [str(e["loc"]) for e in exc.errors()]
        typer.echo(
            f"Configuration error — missing or invalid env vars: {', '.join(missing)}\n"
            "Copy .env.example to .env and fill in the required values.",
            err=True,
        )
        raise typer.Exit(code=1) from exc

    query_str, metadata = KqlLoader.load(query_file)

    if verbose and metadata:
        typer.echo("--- Metadata ---")
        for key, val in metadata.items():
            typer.echo(f"  {key}: {val}")
        typer.echo("----------------")

    renderer = _make_renderer(output)

    try:
        if backend in (BackendChoice.sentinel, BackendChoice.both):
            sent_timespan = normalize_timespan_sentinel(timespan)
            sent_client = SentinelClient(settings)
            sent_result: QueryResult = sent_client.run(query_str, sent_timespan)
            renderer.render(sent_result)

        if backend in (BackendChoice.defender, BackendChoice.both):
            def_timespan = normalize_timespan_defender(timespan)
            def_client = DefenderClient(settings)
            def_result: QueryResult = def_client.run(query_str, def_timespan)
            renderer.render(def_result)

    except ClientAuthenticationError as exc:
        typer.echo(
            f"Authentication error — check SENTINEL_RO_* or DEFENDER_RO_* credentials.\n"
            f"Detail: {exc}",
            err=True,
        )
        raise typer.Exit(code=1) from exc
    except AuthorizationError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    except KqlRunnerError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
