"""Database schemas: loaded by letting SQLite itself parse the DDL.

Instead of re-implementing DDL parsing, the DDL (transpiled from any dialect
with sqlglot) is executed against an in-memory SQLite database, and the result
is introspected with PRAGMAs. Whatever SQLite accepts, sqlproof understands.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

import sqlglot
from sqlglot.errors import ParseError

from .errors import SchemaError


class Kind(StrEnum):
    """Value domain of a column, derived from its declared type."""

    INTEGER = "integer"
    REAL = "real"
    TEXT = "text"
    DATE = "date"
    BOOLEAN = "boolean"

    @classmethod
    def from_declared(cls, declared: str) -> Kind:
        t = declared.upper()
        if "BOOL" in t:
            return cls.BOOLEAN
        if "DATE" in t or "TIME" in t:
            return cls.DATE
        if "INT" in t:
            return cls.INTEGER
        if any(k in t for k in ("REAL", "FLOA", "DOUB", "NUM", "DEC", "MONEY")):
            return cls.REAL
        return cls.TEXT


@dataclass(frozen=True, slots=True)
class Column:
    name: str
    declared: str
    kind: Kind
    nullable: bool
    primary_key: bool


@dataclass(frozen=True, slots=True)
class ForeignKey:
    column: str
    table: str
    ref_column: str


@dataclass(slots=True)
class Table:
    name: str
    columns: list[Column]
    foreign_keys: list[ForeignKey] = field(default_factory=list)

    def column(self, name: str) -> Column:
        for col in self.columns:
            if col.name.lower() == name.lower():
                return col
        raise KeyError(name)

    @property
    def primary_key(self) -> list[str]:
        return [c.name for c in self.columns if c.primary_key]


@dataclass(slots=True)
class Schema:
    tables: dict[str, Table]
    ddl: str

    @classmethod
    def from_ddl(cls, ddl: str, dialect: str | None = None) -> Schema:
        if dialect and dialect != "sqlite":
            try:
                statements = sqlglot.transpile(ddl, read=dialect, write="sqlite")
            except ParseError as exc:
                raise SchemaError(f"could not parse schema as {dialect}: {exc}") from exc
            ddl = ";\n".join(statements) + ";"
        conn = sqlite3.connect(":memory:")
        try:
            conn.executescript(ddl)
        except sqlite3.Error as exc:
            raise SchemaError(f"invalid schema: {exc}", ["pass --dialect if it is not SQLite DDL"]) from exc
        try:
            return cls(tables=_introspect(conn), ddl=ddl)
        finally:
            conn.close()

    @classmethod
    def from_file(cls, path: str | Path, dialect: str | None = None) -> Schema:
        p = Path(path)
        if not p.exists():
            raise SchemaError(f"no such schema file: {p}")
        if p.suffix in {".db", ".sqlite", ".sqlite3"}:
            conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
            try:
                rows = conn.execute(
                    "SELECT sql FROM sqlite_master WHERE type = 'table' AND sql IS NOT NULL "
                    "AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            finally:
                conn.close()
            return cls.from_ddl(";\n".join(r[0] for r in rows) + ";")
        return cls.from_ddl(p.read_text(encoding="utf-8"), dialect)

    def table(self, name: str) -> Table:
        for key, table in self.tables.items():
            if key.lower() == name.lower():
                return table
        raise KeyError(name)

    def insertion_order(self) -> list[Table]:
        """Tables ordered so that referenced tables come first."""
        done: list[str] = []
        pending = dict(self.tables)
        while pending:
            ready = [
                name
                for name, t in pending.items()
                if all(fk.table not in pending or fk.table == name for fk in t.foreign_keys)
            ]
            if not ready:  # reference cycle: break it deterministically
                ready = [sorted(pending)[0]]
            for name in sorted(ready):
                done.append(name)
                del pending[name]
        return [self.tables[n] for n in done]


def _introspect(conn: sqlite3.Connection) -> dict[str, Table]:
    names = [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    if not names:
        raise SchemaError("schema defines no tables")
    tables: dict[str, Table] = {}
    for name in names:
        cols = []
        for _cid, col, declared, notnull, _default, pk in conn.execute(f'PRAGMA table_info("{name}")'):
            cols.append(
                Column(
                    name=col,
                    declared=declared or "",
                    kind=Kind.from_declared(declared or ""),
                    nullable=not notnull and not pk,
                    primary_key=bool(pk),
                )
            )
        fks = [
            ForeignKey(column=row[3], table=row[2], ref_column=row[4] or "id")
            for row in conn.execute(f'PRAGMA foreign_key_list("{name}")')
        ]
        tables[name] = Table(name=name, columns=cols, foreign_keys=fks)
    return tables
