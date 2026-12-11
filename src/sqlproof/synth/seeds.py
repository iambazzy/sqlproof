"""Seeding: values worth trying, mined from the queries themselves.

Random values almost never hit `WHERE total >= 100` exactly on the boundary.
The constants a query mentions, and their neighbours, are where queries that
"look the same" actually diverge, so the generator is biased towards them.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field

from sqlglot import exp

from ..database import Value
from ..engine import Query
from ..schema import Kind

_COMPARISONS = (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Like, exp.ILike)


@dataclass(slots=True)
class Seeds:
    by_column: dict[str, list[Value]] = field(default_factory=lambda: defaultdict(list))
    numbers: list[Value] = field(default_factory=list)
    strings: list[Value] = field(default_factory=list)

    def for_column(self, name: str) -> list[Value]:
        return self.by_column.get(name.lower(), [])


def _literal(node: exp.Expression) -> Value | None:
    if isinstance(node, exp.Neg) and isinstance(node.this, exp.Literal):
        inner = _literal(node.this)
        return -inner if isinstance(inner, (int, float)) else None
    if not isinstance(node, exp.Literal):
        return None
    if node.is_string:
        return str(node.this)
    text = str(node.this)
    try:
        return int(text)
    except ValueError:
        try:
            return float(text)
        except ValueError:
            return None


def _neighbours(value: Value) -> list[Value]:
    """The value and its boundary neighbours."""
    if isinstance(value, bool) or value is None:
        return [value]
    if isinstance(value, int):
        return [value, value - 1, value + 1]
    if isinstance(value, float):
        return [value, value - 0.5, value + 0.5]
    try:
        day = dt.date.fromisoformat(value[:10])
    except ValueError:
        stripped = value.strip("%_")
        return [value, stripped, stripped.upper(), stripped + "x"] if stripped else [value]
    one = dt.timedelta(days=1)
    return [value, (day - one).isoformat(), (day + one).isoformat()]


def _column_name(node: exp.Expression) -> str | None:
    while isinstance(node, (exp.Lower, exp.Upper, exp.Trim, exp.Cast, exp.Paren)):
        node = node.this
    return node.name.lower() if isinstance(node, exp.Column) else None


def collect(queries: list[Query]) -> Seeds:
    seeds = Seeds()
    for query in queries:
        tree = query.ast
        for literal in tree.find_all(exp.Literal):
            value = _literal(literal)
            if isinstance(value, str):
                seeds.strings.extend(_neighbours(value))
            elif value is not None:
                seeds.numbers.extend(_neighbours(value))
        for node in tree.find_all(*_COMPARISONS):
            for col_side, lit_side in ((node.this, node.expression), (node.expression, node.this)):
                name, value = _column_name(col_side), _literal(lit_side)
                if name and value is not None:
                    seeds.by_column[name].extend(_neighbours(value))
        for in_node in tree.find_all(exp.In):
            name = _column_name(in_node.this)
            if name:
                for item in in_node.expressions:
                    value = _literal(item)
                    if value is not None:
                        seeds.by_column[name].extend(_neighbours(value))
        for between in tree.find_all(exp.Between):
            name = _column_name(between.this)
            if name:
                for bound in (between.args.get("low"), between.args.get("high")):
                    value = _literal(bound) if bound is not None else None
                    if value is not None:
                        seeds.by_column[name].extend(_neighbours(value))
    # Deduplicate, keep first-seen order (deterministic generation).
    seeds.numbers = list(dict.fromkeys(seeds.numbers))
    seeds.strings = list(dict.fromkeys(seeds.strings))
    for name, values in list(seeds.by_column.items()):
        seeds.by_column[name] = list(dict.fromkeys(values))
    return seeds


# Readable defaults when no seed applies: counterexamples should look like data.
VOCABULARY: dict[str, list[str]] = {
    "name": ["Ann", "Bob", "Cy", "Dee"],
    "city": ["Pune", "Oslo", "Lima"],
    "country": ["IN", "NO", "PE"],
    "status": ["paid", "pending", "cancelled"],
    "email": ["ann@x.io", "bob@x.io"],
    "title": ["Intro", "Draft"],
    "category": ["books", "games"],
    "type": ["a", "b"],
}


def default_text(column: str) -> list[str]:
    lowered = column.lower()
    for key, words in VOCABULARY.items():
        if key in lowered:
            return words
    return ["x", "y", "z"]


def default_values(kind: Kind, column: str) -> list[Value]:
    match kind:
        case Kind.INTEGER:
            return [1, 2, 3, 0, 10]
        case Kind.REAL:
            return [1.5, 10.0, 0.0, 99.5]
        case Kind.BOOLEAN:
            return [0, 1]
        case Kind.DATE:
            return ["2024-01-01", "2024-01-02", "2024-02-01"]
        case _:
            return list(default_text(column))
