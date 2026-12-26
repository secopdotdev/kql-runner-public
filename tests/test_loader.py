"""Tests for KqlLoader — file loading with optional YAML frontmatter."""

from __future__ import annotations

from pathlib import Path

import pytest

from kql_runner.loader import KqlLoader

FIXTURES = Path(__file__).parent / "fixtures"


def test_loader_with_frontmatter() -> None:
    """File with valid YAML frontmatter yields metadata and clean KQL body."""
    path = FIXTURES / "query_with_frontmatter.kql"
    query_str, metadata = KqlLoader.load(path)
    assert metadata["description"] == "Detect failed sign-ins from risky IPs"
    assert metadata["mitre_technique"] == "T1078"
    assert metadata["author"] == "example-author"
    # KQL body must not contain frontmatter markers
    assert "---" not in query_str
    assert "SigninLogs" in query_str
    assert "ResultType" in query_str


def test_loader_without_frontmatter() -> None:
    """File with no frontmatter returns empty metadata and full file content as query."""
    path = FIXTURES / "query_no_frontmatter.kql"
    query_str, metadata = KqlLoader.load(path)
    assert metadata == {}
    assert "SecurityEvent" in query_str
    assert "EventID" in query_str


def test_loader_malformed_frontmatter(capsys: pytest.CaptureFixture[str]) -> None:
    """Malformed YAML frontmatter: warning to stderr, metadata={}, full content returned."""
    path = FIXTURES / "query_malformed_frontmatter.kql"
    query_str, metadata = KqlLoader.load(path)
    assert metadata == {}
    # Full file content is returned as query (graceful degradation)
    assert "SigninLogs" in query_str
    # Warning emitted to stderr
    captured = capsys.readouterr()
    assert captured.err  # some warning was printed


def test_loader_file_not_found() -> None:
    """Missing file raises FileNotFoundError containing the path."""
    path = FIXTURES / "nonexistent.kql"
    with pytest.raises(FileNotFoundError) as exc_info:
        KqlLoader.load(path)
    assert "nonexistent.kql" in str(exc_info.value)
