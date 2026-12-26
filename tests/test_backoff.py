"""Tests for the backoff utility module."""

from __future__ import annotations

from unittest.mock import call, patch

import pytest  # noqa: I001

from kql_runner.backoff import ThrottleError, with_backoff

# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_immediate_success_no_sleep() -> None:
    """Function succeeds on first call → no sleep, returns result."""
    call_count = 0

    def fn() -> str:
        nonlocal call_count
        call_count += 1
        return "success"

    with patch("kql_runner.backoff.time.sleep") as mock_sleep:
        result = with_backoff(fn, max_retries=3)

    assert result == "success"
    assert call_count == 1
    mock_sleep.assert_not_called()


def test_success_after_n_retries() -> None:
    """Function raises on first N-1 calls, succeeds on Nth; sleep called N-1 times."""
    attempt_count = 0

    def fn() -> str:
        nonlocal attempt_count
        attempt_count += 1
        if attempt_count < 3:
            raise ThrottleError("throttled")
        return "ok"

    with patch("kql_runner.backoff.time.sleep") as mock_sleep:
        result = with_backoff(fn, max_retries=5, base_delay=1.0, cap=60.0)

    assert result == "ok"
    assert attempt_count == 3
    assert mock_sleep.call_count == 2
    # Delays should be exponential: 1s, 2s
    calls = mock_sleep.call_args_list
    assert calls[0] == call(1.0)
    assert calls[1] == call(2.0)


def test_exhausted_retries_raises_throttle_error() -> None:
    """Function always raises → ThrottleError raised after max_retries."""

    def fn() -> str:
        raise ThrottleError("always throttled")

    with patch("kql_runner.backoff.time.sleep"):
        with pytest.raises(ThrottleError) as exc_info:
            with_backoff(fn, max_retries=3)

    assert "3" in str(exc_info.value)


def test_retry_after_header_respected() -> None:
    """If exception carries retry_after > computed delay, use retry_after as floor."""
    attempt_count = 0

    def fn() -> str:
        nonlocal attempt_count
        attempt_count += 1
        if attempt_count == 1:
            exc = ThrottleError("throttled")
            exc.retry_after = 10.0  # larger than computed 1s
            raise exc
        return "ok"

    with patch("kql_runner.backoff.time.sleep") as mock_sleep:
        result = with_backoff(fn, max_retries=3, base_delay=1.0)

    assert result == "ok"
    mock_sleep.assert_called_once_with(10.0)


def test_non_retriable_exception_raised_immediately() -> None:
    """Non-ThrottleError exception re-raised immediately without retry."""
    call_count = 0

    def fn() -> str:
        nonlocal call_count
        call_count += 1
        raise ValueError("not a throttle error")

    with patch("kql_runner.backoff.time.sleep") as mock_sleep:
        with pytest.raises(ValueError, match="not a throttle error"):
            with_backoff(fn, max_retries=5)

    assert call_count == 1
    mock_sleep.assert_not_called()


def test_exponential_cap() -> None:
    """Delay is capped at cap parameter."""
    attempt_count = 0

    def fn() -> str:
        nonlocal attempt_count
        attempt_count += 1
        if attempt_count <= 10:
            raise ThrottleError("throttled")
        return "ok"

    with patch("kql_runner.backoff.time.sleep") as mock_sleep:
        result = with_backoff(fn, max_retries=15, base_delay=1.0, cap=5.0)

    assert result == "ok"
    # All delays after the first few should be capped at 5.0
    for c in mock_sleep.call_args_list:
        assert c[0][0] <= 5.0
