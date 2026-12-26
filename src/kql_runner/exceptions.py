"""kql-runner application exceptions."""

from __future__ import annotations


class KqlRunnerError(Exception):
    """Base exception for kql-runner errors."""


class AuthorizationError(KqlRunnerError):
    """Raised when a backend returns an authorization or entitlement error.

    The message should be actionable: name the missing permission AND
    the required SKU where applicable.
    """
