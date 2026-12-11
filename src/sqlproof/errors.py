"""Exceptions with user-facing hints."""

from __future__ import annotations


class SqlProofError(Exception):
    """Base class for all sqlproof errors."""

    def __init__(self, message: str, hints: list[str] | None = None) -> None:
        super().__init__(message)
        self.hints = [h for h in (hints or []) if h]


class SchemaError(SqlProofError):
    """The schema could not be loaded."""


class QueryError(SqlProofError):
    """A query is invalid or cannot run against the schema."""
