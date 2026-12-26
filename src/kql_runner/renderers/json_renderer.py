"""JsonRenderer — renders QueryResult as a JSON object with metadata.

Output shape::

    {
      "__partial__": false,
      "rows": [{"col1": "val1", ...}, ...]
    }

The ``__partial__`` key is always present so downstream consumers (CI
pipelines, scripts) can distinguish complete results from truncated ones
without parsing stderr.  A list-only shape was intentionally rejected
because it silently drops the partial flag when ``rows`` is empty.
"""

from __future__ import annotations

import json
import sys
from typing import TextIO

from kql_runner.models import QueryResult


class JsonRenderer:
    """Renders a :class:`QueryResult` as a JSON object to stdout.

    The object always includes a top-level ``__partial__`` boolean key so
    that structured consumers never silently receive a truncated result.
    """

    def __init__(self, file: TextIO | None = None) -> None:
        self._file = file

    def render(self, result: QueryResult) -> None:
        """Print *result* as a JSON object to stdout (or configured file)."""
        data = {
            "__partial__": result.partial,
            "rows": [dict(zip(result.columns, row, strict=True)) for row in result.rows],
        }
        output = json.dumps(data, indent=2, default=str)
        dest = self._file if self._file is not None else sys.stdout
        dest.write(output + "\n")
