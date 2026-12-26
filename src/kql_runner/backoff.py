"""Exponential backoff utility.

Provides :func:`with_backoff` — a wrapper that retries a callable on
:class:`ThrottleError` with exponential delay (base * 2^attempt, capped).
Non-retriable exceptions are re-raised immediately.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

_T = TypeVar("_T")


class ThrottleError(RuntimeError):
    """Raised when a backend is throttling requests (HTTP 429 / ThrottledError).

    Optionally carries a ``retry_after`` float (seconds) from the Retry-After
    header; when present it is used as the delay floor for the next attempt.

    Inherits from :class:`RuntimeError` so callers that catch ``RuntimeError``
    (e.g. "retry limit exceeded") receive it without a second exception type.
    """

    retry_after: float | None = None


def with_backoff(  # noqa: UP047
    fn: Callable[[], _T],
    max_retries: int = 5,
    base_delay: float = 1.0,
    cap: float = 60.0,
) -> _T:
    """Call *fn* with exponential backoff on :class:`ThrottleError`.

    Retries up to *max_retries* times. On each retry the delay is::

        delay = min(base_delay * 2**attempt, cap)

    If the exception carries a ``retry_after`` attribute, the delay is
    ``max(computed_delay, retry_after)``.

    Args:
        fn:          Zero-argument callable to invoke.
        max_retries: Maximum number of retry attempts (default 5).
        base_delay:  Base delay in seconds for the first retry (default 1.0).
        cap:         Maximum delay in seconds (default 60.0).

    Returns:
        Whatever *fn* returns on success.

    Raises:
        ThrottleError: When *fn* raises :class:`ThrottleError` on every attempt
            and *max_retries* is exhausted. The message includes the retry count.
        Any other exception: Re-raised immediately without retry.
    """
    last_exc: ThrottleError | None = None

    for attempt in range(max_retries + 1):
        try:
            return fn()
        except ThrottleError as exc:
            last_exc = exc
            if attempt >= max_retries:
                break
            computed = min(base_delay * (2**attempt), cap)
            retry_after = getattr(exc, "retry_after", None)
            if retry_after is not None:
                delay = max(computed, float(retry_after))
            else:
                delay = computed
            time.sleep(delay)

    if last_exc is not None:
        raise ThrottleError(
            f"Throttle retry limit ({max_retries}) exceeded: {last_exc}"
        ) from last_exc
    # Unreachable — satisfies pyright
    raise RuntimeError("with_backoff: unexpected state")  # pragma: no cover
