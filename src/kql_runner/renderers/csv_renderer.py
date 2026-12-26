"""CsvRenderer — renders QueryResult as CSV.

A ``__partial__`` column is appended to every row so that structured
consumers (CI pipelines, spreadsheet imports) can detect truncated results
from stdout alone without parsing stderr.

Limitation: when ``rows`` is empty (e.g. a PARTIAL result with no data
rows), the ``__partial__`` column appears only in the header.  Downstream
tools must inspect the header to detect partial-empty results; the
SentinelClient's stderr warning is the primary signal for that edge case.
"""

from __future__ import annotations

import csv
import sys
from io import StringIO
from typing import TextIO

from kql_runner.models import QueryResult


class CsvRenderer:
    """Renders a :class:`QueryResult` as CSV (header + data rows) to stdout.

    Every row includes a ``__partial__`` column whose value is ``"True"`` or
    ``"False"`` so consumers can detect truncated results without parsing
    stderr.
    """

    def __init__(self, file: TextIO | None = None) -> None:
        self._file = file

    def render(self, result: QueryResult) -> None:
        """Print *result* as CSV to stdout (or configured file)."""
        buf = StringIO()
        writer = csv.writer(buf)
        writer.writerow([*result.columns, "__partial__"])
        partial_str = str(result.partial)
        for row in result.rows:
            writer.writerow([*[str(v) for v in row], partial_str])
        dest = self._file if self._file is not None else sys.stdout
        dest.write(buf.getvalue())
