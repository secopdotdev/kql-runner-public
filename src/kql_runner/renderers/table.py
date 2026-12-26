"""TableRenderer — renders QueryResult as a rich terminal table."""

from __future__ import annotations

import sys
from io import StringIO
from typing import TextIO

from rich.console import Console
from rich.table import Table
from rich.text import Text

from kql_runner.models import QueryResult


class TableRenderer:
    """Renders a :class:`QueryResult` as a rich-formatted terminal table.

    Adds a ``[PARTIAL] (results may be truncated)`` caption when the result
    is partial, so truncated data is never silently displayed.
    """

    def __init__(self, file: TextIO | None = None) -> None:
        self._file = file

    def render(self, result: QueryResult) -> None:
        """Print *result* as a rich table to stdout (or configured file)."""
        caption = "[PARTIAL] (results may be truncated)" if result.partial else None
        table = Table(
            caption=caption,
            show_header=True,
            header_style="bold",
        )
        # Text() keeps rich from reading query data such as "[char]" as markup, and
        # "fold" wraps long values instead of cutting them off.
        for column in result.columns:
            table.add_column(Text(column), overflow="fold")
        for row in result.rows:
            table.add_row(*[Text(str(v)) for v in row])

        # Write to a buffer first so we can write to sys.stdout directly
        buf = StringIO()
        console = Console(file=buf, highlight=False)
        # At a narrow width a wide result would be squeezed until no value shows.
        console.width = max(console.width, 12 * len(result.columns) + 1)
        console.print(table)
        output = buf.getvalue()

        dest = self._file if self._file is not None else sys.stdout
        dest.write(output)
