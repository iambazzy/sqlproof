"""Parsing and executing candidate queries, and comparing their results."""

from __future__ import annotations

import sqlite3
from collections import Counter
from dataclasses import dataclass
from functools import cached_property

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from .database import Database, Value
from .errors import QueryError
from .schema import Schema

# Abort any single query after this many SQLite VM steps (guards accidental cross joins).
_STEP_LIMIT = 2_000_000
_FLOAT_DIGITS = 9


@dataclass(frozen=True)
class Query:
    """A candidate query, kept both as written and as SQLite will run it."""

    sql: str
    dialect: str | None = None

    @cached_property
    def ast(self) -> exp.Query:
        try:
            tree = sqlglot.parse_one(self.sql, read=self.dialect)
        except ParseError as exc:
            raise QueryError(f"could not parse query: {exc}") from exc
        if not isinstance(tree, exp.Query):
            raise QueryError("only SELECT queries can be compared")
        return tree

    @cached_property
    def sqlite(self) -> str:
        return self.ast.sql(dialect="sqlite", comments=False)

    @property
    def ordered(self) -> bool:
        """Does the query promise a row order (top-level ORDER BY)?"""
        return self.ast.args.get("order") is not None

    def pretty(self) -> str:
        return self.ast.sql(dialect=self.dialect, pretty=True, comments=False)

    def oneline(self, limit: int = 100) -> str:
        text = self.ast.sql(dialect=self.dialect, comments=False)
        return text if len(text) <= limit else text[: limit - 1] + "…"

    def __str__(self) -> str:
        return self.sql


@dataclass(frozen=True, slots=True)
class Result:
    columns: tuple[str, ...]
    rows: tuple[tuple[Value, ...], ...]
    ordered: bool

    def key(self) -> object:
        """Canonical form: lists compare in order, bags ignore it."""
        if self.ordered:
            return self.rows
        return frozenset(Counter(self.rows).items())

    def same_as(self, other: Result) -> bool:
        if self.ordered and other.ordered:
            return self.rows == other.rows
        return Counter(self.rows) == Counter(other.rows)


def _normalize(value: object) -> Value:
    if isinstance(value, float):
        rounded = round(value, _FLOAT_DIGITS)
        return int(rounded) if rounded.is_integer() else rounded
    if isinstance(value, bytes):
        return value.hex()
    return value  # type: ignore[return-value]


class Engine:
    """Runs queries against concrete databases for one schema."""

    def __init__(self, schema: Schema, *, strict_order: bool = False) -> None:
        self.schema = schema
        # Row order is only part of the answer when asked for: without a total
        # ORDER BY, two equivalent queries may legitimately order ties differently.
        self.strict_order = strict_order

    def check(self, query: Query) -> None:
        """Fail fast if a query cannot run against this schema at all."""
        self.run_many([query], Database())

    def run(self, query: Query, db: Database) -> Result:
        return self.run_many([query], db)[0]

    def run_many(self, queries: list[Query], db: Database) -> list[Result]:
        conn = db.load(self.schema)
        try:
            return [self._execute(conn, q) for q in queries]
        finally:
            conn.close()

    def _execute(self, conn: sqlite3.Connection, query: Query) -> Result:
        steps = 0

        def guard() -> int:
            nonlocal steps
            steps += 1
            return 1 if steps > _STEP_LIMIT // 1000 else 0

        conn.set_progress_handler(guard, 1000)
        try:
            cursor = conn.execute(query.sqlite)
            rows = cursor.fetchall()
        except sqlite3.OperationalError as exc:
            if "interrupted" in str(exc):
                raise QueryError(f"query exceeded the step limit: {query.sql[:80]}") from exc
            raise QueryError(f"query failed: {exc}", [f"as run on SQLite: {query.sqlite}"]) from exc
        except sqlite3.Error as exc:
            raise QueryError(f"query failed: {exc}") from exc
        finally:
            conn.set_progress_handler(None, 0)
        columns = tuple(d[0] for d in cursor.description or ())
        normalized = tuple(tuple(_normalize(v) for v in row) for row in rows)
        return Result(columns, normalized, self.strict_order and query.ordered)
