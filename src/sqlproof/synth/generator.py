"""Random database generation that respects keys and favours edge cases."""

from __future__ import annotations

import random

from ..database import Database, Row, Value
from ..schema import Column, Kind, Schema, Table
from .seeds import Seeds, default_values

# Row counts are kept tiny on purpose: small databases make readable questions,
# and almost every semantic difference between queries shows up with <= 4 rows.
_ROW_COUNTS = [0, 1, 1, 2, 2, 3, 3, 4]


class Generator:
    def __init__(self, schema: Schema, seeds: Seeds, rng: random.Random | None = None) -> None:
        self.schema = schema
        self.seeds = seeds
        self.rng = rng or random.Random(0)

    def database(self) -> Database:
        db = Database()
        for table in self.schema.insertion_order():
            db.tables[table.name] = self._rows(table, db)
        return db

    def _rows(self, table: Table, db: Database) -> list[Row]:
        rows: list[Row] = []
        for _ in range(self.rng.choice(_ROW_COUNTS)):
            row = self.make_row(table, db, rows)
            if row is not None:
                rows.append(row)
        return rows

    def make_row(self, table: Table, db: Database, rows: list[Row]) -> Row | None:
        """One new row, or ``None`` if a foreign key has no parent to point at."""
        row: Row = {}
        for col in table.columns:
            value = self._value(table, col, rows, db)
            if value is _SKIP:
                return None
            row[col.name] = value  # type: ignore[assignment]
        return row

    def mutate(self, db: Database) -> Database:
        """A small random edit of ``db``: the engine of the guided search."""
        rng = self.rng
        out = db.copy()
        tables = [t for t in self.schema.insertion_order()]
        for _ in range(rng.choice([1, 1, 2])):
            table = rng.choice(tables)
            rows = out.tables.setdefault(table.name, [])
            op = rng.choice(["tweak", "tweak", "add", "duplicate", "drop"])
            if op == "add" or (op != "add" and not rows):
                row = self.make_row(table, out, rows)
                if row is not None:
                    rows.append(row)
            elif op == "duplicate":
                clone = dict(rng.choice(rows))
                for col in table.columns:
                    if col.primary_key:
                        clone[col.name] = self._next_pk(col, rows)
                rows.append(clone)
            elif op == "drop":
                out = out.drop_rows(self.schema, table.name, {rng.randrange(len(rows))})
            else:
                col = rng.choice(table.columns)
                is_fk = any(f.column == col.name for f in table.foreign_keys)
                if not col.primary_key and not is_fk:
                    rng.choice(rows)[col.name] = self._value(table, col, rows, out)  # type: ignore[assignment]
        return out

    @staticmethod
    def _next_pk(col: Column, rows: list[Row]) -> Value:
        used = [r[col.name] for r in rows if r.get(col.name) is not None]
        if col.kind is Kind.INTEGER:
            return max((v for v in used if isinstance(v, int)), default=0) + 1
        return f"{col.name}{len(used) + 1}"

    def _value(self, table: Table, col: Column, rows: list[Row], db: Database) -> Value | object:
        rng = self.rng
        fk = next((f for f in table.foreign_keys if f.column == col.name), None)
        if fk is not None:
            parents = [r.get(fk.ref_column) for r in db.tables.get(fk.table, [])]
            parents = [p for p in parents if p is not None]
            if col.nullable and (not parents or rng.random() < 0.1):
                return None
            return rng.choice(parents) if parents else _SKIP
        if col.primary_key:
            return self._next_pk(col, rows)

        roll = rng.random()
        if col.nullable and roll < 0.12:
            return None
        seeded = self.seeds.for_column(col.name)
        if seeded and roll < 0.55:
            return _coerce(rng.choice(seeded), col.kind)
        existing = [r[col.name] for r in rows if r.get(col.name) is not None]
        if existing and roll < 0.7:
            return rng.choice(existing)  # duplicates expose DISTINCT / GROUP BY differences
        pool: list[Value] = default_values(col.kind, col.name)
        if col.kind in (Kind.INTEGER, Kind.REAL):
            pool += self.seeds.numbers
        elif col.kind is Kind.TEXT:
            pool += self.seeds.strings
        return _coerce(rng.choice(pool), col.kind)


_SKIP = object()


def _coerce(value: Value, kind: Kind) -> Value:
    if value is None:
        return None
    try:
        if kind is Kind.INTEGER and isinstance(value, float):
            return int(value) if value.is_integer() else value
        if kind in (Kind.TEXT, Kind.DATE) and not isinstance(value, str):
            return str(value)
    except (TypeError, ValueError):
        return value
    return value
