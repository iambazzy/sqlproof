"""A small, concrete database instance: the unit sqlproof generates and shrinks."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from .schema import Schema

Value = int | float | str | None
Row = dict[str, Value]


@dataclass(slots=True)
class Database:
    tables: dict[str, list[Row]] = field(default_factory=dict)

    @property
    def size(self) -> int:
        """Total number of rows: what shrinking minimizes."""
        return sum(len(rows) for rows in self.tables.values())

    def copy(self) -> Database:
        return Database({t: [dict(r) for r in rows] for t, rows in self.tables.items()})

    def cells(self) -> Iterator[tuple[str, int, str]]:
        for table, rows in self.tables.items():
            for i, row in enumerate(rows):
                for col in row:
                    yield table, i, col

    def drop_rows(self, schema: Schema, table: str, indexes: set[int]) -> Database:
        """Copy without the given rows, cascading to child rows that referenced them."""
        out = self.copy()
        removed = {i for i in indexes}
        keep = [r for i, r in enumerate(out.tables.get(table, [])) if i not in removed]
        gone = [r for i, r in enumerate(out.tables.get(table, [])) if i in removed]
        out.tables[table] = keep
        for child in schema.tables.values():
            for fk in child.foreign_keys:
                if fk.table.lower() != table.lower():
                    continue
                dead = {r.get(fk.ref_column) for r in gone}
                rows = out.tables.get(child.name, [])
                orphans = {
                    i for i, r in enumerate(rows) if r.get(fk.column) in dead and r.get(fk.column) is not None
                }
                if orphans and child.name != table:
                    out = out.drop_rows(schema, child.name, orphans)
        return out

    def load(self, schema: Schema) -> sqlite3.Connection:
        """Materialize into a fresh in-memory SQLite database."""
        conn = sqlite3.connect(":memory:")
        conn.executescript(schema.ddl)
        for table in schema.insertion_order():
            rows = self.tables.get(table.name, [])
            if not rows:
                continue
            cols = [c.name for c in table.columns]
            placeholders = ", ".join("?" for _ in cols)
            quoted = ", ".join(f'"{c}"' for c in cols)
            conn.executemany(
                f'INSERT INTO "{table.name}" ({quoted}) VALUES ({placeholders})',
                [tuple(r.get(c) for c in cols) for r in rows],
            )
        return conn

    def to_dict(self) -> dict[str, Any]:
        return {t: rows for t, rows in self.tables.items()}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Database:
        return cls({t: [dict(r) for r in rows] for t, rows in data.items()})
