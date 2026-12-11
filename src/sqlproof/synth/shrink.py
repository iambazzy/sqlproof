"""Delta debugging for databases.

Given a database on which some property holds ("these queries disagree"),
find a much smaller database where it still holds. A counterexample with two
rows is a question a human can answer; one with forty is noise.

Phase 1 removes rows (ddmin, children before parents, cascading so foreign
keys stay valid). Phase 2 rewrites the surviving cells to the simplest values
that preserve the property.
"""

from __future__ import annotations

from collections.abc import Callable

from ..database import Database, Value
from ..schema import Kind, Schema, Table
from .seeds import default_values

Predicate = Callable[[Database], bool]


def shrink(schema: Schema, db: Database, holds: Predicate, *, max_checks: int = 400) -> Database:
    """Smallest database found for which ``holds`` still returns True."""
    budget = [max_checks]

    def check(candidate: Database) -> bool:
        if budget[0] <= 0:
            return False
        budget[0] -= 1
        return holds(candidate)

    if not holds(db):
        return db
    current = db
    while True:
        smaller = _merge_parents(schema, _remove_rows(schema, current, check), check)
        if smaller.size >= current.size:
            break
        current = smaller
    return _renumber_keys(schema, _simplify_cells(schema, current, check), check)


def _remove_rows(schema: Schema, db: Database, check: Predicate) -> Database:
    current = db
    changed = True
    while changed:
        changed = False
        # Children first: removing a child never invalidates a parent.
        for table in reversed(schema.insertion_order()):
            n = len(current.tables.get(table.name, []))
            chunk = max(n // 2, 1)
            while chunk >= 1 and n > 0:
                start = 0
                while start < n:
                    drop = set(range(start, min(start + chunk, n)))
                    candidate = current.drop_rows(schema, table.name, drop)
                    if candidate.size < current.size and check(candidate):
                        current, changed = candidate, True
                        n = len(current.tables.get(table.name, []))
                    else:
                        start += chunk
                chunk //= 2
    return current


def _merge_parents(schema: Schema, db: Database, check: Predicate) -> Database:
    """Fold one parent row into another by re-pointing its children.

    Removing a parent also removes its children, which can destroy the very
    interaction being demonstrated; re-pointing keeps the children and
    still reduces the row count (two customers with an order each become one
    customer with two orders).
    """
    current = db
    for table in schema.insertion_order():
        children = [
            (c, fk) for c in schema.tables.values() for fk in c.foreign_keys if fk.table == table.name
        ]
        if not children:
            continue
        progress = True
        while progress:
            progress = False
            rows = current.tables.get(table.name, [])
            for p, q in ((p, q) for p in range(len(rows)) for q in range(len(rows)) if p != q):
                candidate = current.copy()
                src, dst = rows[p], rows[q]
                for child, fk in children:
                    for row in candidate.tables.get(child.name, []):
                        if row.get(fk.column) == src.get(fk.ref_column):
                            row[fk.column] = dst.get(fk.ref_column)
                candidate = candidate.drop_rows(schema, table.name, {p})
                if candidate.size < current.size and check(candidate):
                    current, progress = candidate, True
                    break
    return current


def _renumber_keys(schema: Schema, db: Database, check: Predicate) -> Database:
    """Cosmetics: integer primary keys become 1, 2, 3... (children follow), if that keeps the property."""
    current = db
    for table in schema.insertion_order():
        pk = [c for c in table.columns if c.primary_key]
        rows = current.tables.get(table.name, [])
        if len(pk) != 1 or pk[0].kind is not Kind.INTEGER or not rows:
            continue
        name = pk[0].name
        mapping = {row[name]: i + 1 for i, row in enumerate(rows)}
        if all(old == new for old, new in mapping.items()):
            continue
        candidate = current.copy()
        for row in candidate.tables[table.name]:
            row[name] = mapping[row[name]]
        for child in schema.tables.values():
            for fk in child.foreign_keys:
                if fk.table == table.name and fk.ref_column == name:
                    for row in candidate.tables.get(child.name, []):
                        if row.get(fk.column) in mapping:
                            row[fk.column] = mapping[row[fk.column]]
        if check(candidate):
            current = candidate
    return current


def _simplify_cells(schema: Schema, db: Database, check: Predicate) -> Database:
    current = db
    for table_name, index, column in list(db.cells()):
        table = schema.table(table_name)
        col = table.column(column)
        if col.primary_key or any(f.column == column for f in table.foreign_keys):
            continue
        for replacement in _simpler(table, column, current.tables[table_name][index][column]):
            candidate = current.copy()
            candidate.tables[table_name][index][column] = replacement
            if check(candidate):
                current = candidate
                break
    return current


def _simpler(table: Table, column: str, value: Value) -> list[Value]:
    """Strictly simpler replacements, simplest first."""
    col = table.column(column)
    options: list[Value] = []
    if col.nullable and value is not None:
        options.append(None)
    base = [v for v in default_values(col.kind, column) if v is not None]
    if col.kind in (Kind.INTEGER, Kind.REAL):
        options += [0, 1, 2]
    options += base[:2]
    seen: list[Value] = []
    for option in options:
        if option != value and option not in seen:
            seen.append(option)
    return seen
