"""KqlLoader — reads .kql files with optional YAML frontmatter.

Frontmatter is optional; malformed YAML is handled gracefully (warning + full
file content returned). File-not-found raises FileNotFoundError.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import yaml


class KqlLoader:
    """Loads KQL files from disk, optionally parsing YAML frontmatter.

    Frontmatter format::

        ---
        description: "..."
        mitre_technique: "T1078"
        author: "..."
        ---
        SigninLogs | ...

    If the file starts with ``---``, the first ``---``...``---`` block is
    parsed as YAML frontmatter. The KQL body is everything after the closing
    ``---``. If YAML parsing fails, a warning is printed to stderr and the
    full file content is returned as the query with empty metadata.
    """

    @staticmethod
    def load(path: Path) -> tuple[str, dict[str, str]]:
        """Read a ``.kql`` file and return ``(query_str, metadata_dict)``.

        Args:
            path: Path to the ``.kql`` file.

        Returns:
            A tuple of (KQL query string, metadata dict). Metadata is ``{}``
            when there is no frontmatter or when frontmatter fails to parse.

        Raises:
            FileNotFoundError: When *path* does not exist.
        """
        if not path.exists():
            raise FileNotFoundError(f"KQL file not found: {path}")

        content = path.read_text(encoding="utf-8")

        # Detect frontmatter: file must start with "---" (on its own line)
        if not content.startswith("---"):
            return content, {}

        # Find the closing ---
        lines = content.splitlines(keepends=True)
        end_idx: int | None = None
        for i, line in enumerate(lines[1:], start=1):
            if line.strip() == "---":
                end_idx = i
                break

        if end_idx is None:
            # Opening --- but no closing --- → treat as plain KQL
            return content, {}

        frontmatter_text = "".join(lines[1:end_idx])
        kql_body = "".join(lines[end_idx + 1 :])

        try:
            parsed: Any = yaml.safe_load(frontmatter_text)
            if isinstance(parsed, dict):
                metadata: dict[str, str] = {
                    str(k): str(v) for k, v in parsed.items()  # type: ignore[union-attr]
                }
            else:
                metadata = {}
        except yaml.YAMLError as exc:
            print(
                f"WARNING: Failed to parse KQL frontmatter in {path}: {exc}",
                file=sys.stderr,
            )
            return content, {}

        return kql_body, metadata
