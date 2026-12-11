"""Turning two queries into the *question that separates them*.

A database and two different answers tell you the queries disagree; they do
not tell you what to ask a person. Each rule below recognises one classic way
SQL interpretations diverge and phrases it as a yes/no question about
intent. Rules look only at the ASTs, so the wording is deterministic and
never invented by a model.
"""

from __future__ import annotations

import difflib
from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

from sqlglot import exp

from ..engine import Query

_CMP = {exp.GT: ">", exp.GTE: ">=", exp.LT: "<", exp.LTE: "<=", exp.EQ: "=", exp.NEQ: "<>"}


@dataclass(frozen=True, slots=True)
class Difference:
    kind: str
    question: str  # what a person would be asked
    detail: str  # how the two queries differ, for the technical reader


def _name(node: exp.Expression | None) -> str:
    return node.sql(dialect="sqlite") if node is not None else "?"


def _joins(tree: exp.Expression) -> list[tuple[str, str, str]]:
    """(kind, joined table, base table) for each join."""
    base = tree.args.get("from_") or tree.args.get("from")
    base_name = _name(base.this).split(" ")[0] if base is not None else "?"
    out = []
    for join in tree.args.get("joins") or []:
        side = (join.side or "").upper()
        kind = (join.kind or "").upper()
        label = (side or kind or "INNER").strip()
        out.append((label, _name(join.this).split(" ")[0], base_name))
    return out


def _comparisons(tree: exp.Expression) -> dict[str, set[tuple[str, str]]]:
    found: dict[str, set[tuple[str, str]]] = {}
    for node in tree.find_all(*_CMP):
        left, right = node.this, node.expression
        if isinstance(left, exp.Column) and isinstance(right, (exp.Literal, exp.Neg)):
            found.setdefault(left.name.lower(), set()).add((_CMP[type(node)], _name(right)))
        elif isinstance(right, exp.Column) and isinstance(left, (exp.Literal, exp.Neg)):
            flipped = {">": "<", ">=": "<=", "<": ">", "<=": ">=", "=": "=", "<>": "<>"}[_CMP[type(node)]]
            found.setdefault(right.name.lower(), set()).add((flipped, _name(left)))
    return found


def _aggregates(tree: exp.Expression) -> list[tuple[str, str, bool]]:
    out = []
    for agg in tree.find_all(exp.AggFunc):
        arg = agg.this
        distinct = isinstance(arg, exp.Distinct)
        inner = arg.expressions[0] if distinct and arg.expressions else arg
        star = isinstance(inner, exp.Star) or (isinstance(inner, exp.Literal) and not inner.is_string)
        out.append((type(agg).__name__.upper(), "*" if star else _name(inner), distinct))
    return out


def _rule_join(a: exp.Expression, b: exp.Expression) -> Difference | None:
    ja, jb = _joins(a), _joins(b)
    for (ka, ta, base), (kb, tb, _) in zip(ja, jb, strict=False):
        if ta == tb and ka != kb:
            outer = {"LEFT", "RIGHT", "FULL"}
            keep = ka if ka in outer else kb
            return Difference(
                "join",
                f"Should a row from `{base}` that has no matching `{ta}` still appear in the result?",
                f"one query uses {ka} JOIN on `{ta}`, the other {kb} JOIN ({keep} keeps unmatched rows)",
            )
    return None


def _rule_boundary(a: exp.Expression, b: exp.Expression) -> Difference | None:
    ca, cb = _comparisons(a), _comparisons(b)
    for column in ca.keys() & cb.keys():
        for op_a, val_a in sorted(ca[column] - cb[column]):
            for op_b, val_b in sorted(cb[column] - ca[column]):
                if val_a == val_b and {op_a, op_b} in ({">", ">="}, {"<", "<="}):
                    return Difference(
                        "boundary",
                        f"Should a row where `{column}` is exactly {val_a} be included?",
                        f"`{column} {op_a} {val_a}` in one query, `{column} {op_b} {val_b}` in the other",
                    )
                if val_a == val_b and {op_a, op_b} in ({"=", "<>"},):
                    return Difference(
                        "comparison",
                        f"Should the rows where `{column}` equals {val_a} be the ones kept, or the rest?",
                        f"`{column} {op_a} {val_a}` vs `{column} {op_b} {val_b}`",
                    )
                if op_a == op_b and val_a != val_b:
                    return Difference(
                        "constant",
                        f"Is the cut-off for `{column}` {val_a} or {val_b}?",
                        f"`{column} {op_a} {val_a}` vs `{column} {op_b} {val_b}`",
                    )
    return None


def _rule_distinct(a: exp.Expression, b: exp.Expression) -> Difference | None:
    if isinstance(a, exp.Union) or isinstance(b, exp.Union):
        return None  # UNION vs UNION ALL has its own, better-worded rule
    if bool(a.args.get("distinct")) != bool(b.args.get("distinct")):
        return Difference(
            "distinct",
            "If the same row would appear more than once, should it be listed once or every time?",
            "one query uses SELECT DISTINCT, the other does not",
        )
    return None


def _rule_aggregate(a: exp.Expression, b: exp.Expression) -> Difference | None:
    aa, ab = _aggregates(a), _aggregates(b)
    for (fa, arg_a, da), (fb, arg_b, db_) in zip(aa, ab, strict=False):
        if fa != fb:
            continue
        if fa == "COUNT" and (arg_a == "*") != (arg_b == "*"):
            col = arg_b if arg_a == "*" else arg_a
            return Difference(
                "count-star",
                f"When counting, should rows where `{col}` is empty (NULL) be counted too?",
                f"COUNT(*) counts every row; COUNT({col}) skips NULLs",
            )
        if da != db_:
            col = arg_a if arg_a != "*" else arg_b
            return Difference(
                "count-distinct",
                f"If `{col}` repeats, should each repeat be counted or only distinct values?",
                f"{fa}(DISTINCT {col}) vs {fa}({col})",
            )
    return None


def _rule_set_op(a: exp.Expression, b: exp.Expression) -> Difference | None:
    if (
        isinstance(a, exp.Union)
        and isinstance(b, exp.Union)
        and bool(a.args.get("distinct")) != bool(b.args.get("distinct"))
    ):
        return Difference(
            "union",
            "If a row comes out of both halves, should it be listed once or twice?",
            "UNION (deduplicates) vs UNION ALL (keeps duplicates)",
        )
    return None


def _rule_not_in(a: exp.Expression, b: exp.Expression) -> Difference | None:
    def has_not_in(tree: exp.Expression) -> bool:
        return any(isinstance(n.this, exp.In) and n.this.args.get("query") for n in tree.find_all(exp.Not))

    def has_not_exists(tree: exp.Expression) -> bool:
        return any(isinstance(n.this, exp.Exists) for n in tree.find_all(exp.Not))

    if (has_not_in(a) and has_not_exists(b)) or (has_not_in(b) and has_not_exists(a)):
        return Difference(
            "not-in-null",
            "If the excluded list contains an empty (NULL) value, should rows still be returned?",
            "NOT IN returns nothing when the subquery yields a NULL; NOT EXISTS does not",
        )
    return None


def _rule_connective(a: exp.Expression, b: exp.Expression) -> Difference | None:
    def kinds(tree: exp.Expression) -> set[str]:
        where = tree.args.get("where")
        if where is None:
            return set()
        return {"AND" for _ in where.find_all(exp.And)} | {"OR" for _ in where.find_all(exp.Or)}

    ka, kb = kinds(a), kinds(b)
    if ka != kb and ka and kb:
        return Difference(
            "connective",
            "Must a row satisfy all of the conditions, or is any one of them enough?",
            "the WHERE clauses combine their conditions with different AND/OR",
        )
    return None


def _rule_group(a: exp.Expression, b: exp.Expression) -> Difference | None:
    def keys(tree: exp.Expression) -> list[str]:
        group = tree.args.get("group")
        return [_name(e) for e in group.expressions] if group else []

    ga, gb = keys(a), keys(b)
    if ga != gb:
        return Difference(
            "group",
            f"Should results be one row per {_describe(ga)} or per {_describe(gb)}?",
            f"GROUP BY {', '.join(ga) or '(none)'} vs GROUP BY {', '.join(gb) or '(none)'}",
        )
    return None


def _describe(columns: list[str]) -> str:
    return " and ".join(f"`{c}`" for c in columns) if columns else "whole table"


def _rule_limit(a: exp.Expression, b: exp.Expression) -> Difference | None:
    la, lb = a.args.get("limit"), b.args.get("limit")
    if la is None and lb is None:
        return None
    na = _name(la.expression) if la is not None else None
    nb = _name(lb.expression) if lb is not None else None
    if na == nb:
        return None
    if na and nb:
        question = f"Should the result stop at {na} rows or at {nb}?"
    else:
        question = f"Should the result be cut to just {na or nb} rows?"
    return Difference("limit", question, f"LIMIT {na or 'none'} vs LIMIT {nb or 'none'}")


def _rule_filter_presence(a: exp.Expression, b: exp.Expression) -> Difference | None:
    wa, wb = a.args.get("where"), b.args.get("where")
    if (wa is None) != (wb is None):
        cond = _name((wa or wb).this)  # type: ignore[union-attr]
        return Difference(
            "filter",
            f"Should the rows be restricted to those where {cond}?",
            "one query filters with WHERE and the other does not",
        )
    return None


def _rule_pre_aggregation(a: exp.Expression, b: exp.Expression) -> Difference | None:
    """One query filters rows directly; the other first totals them per group in a derived table."""

    def derived(tree: exp.Expression) -> list[exp.Subquery]:
        return [
            sub
            for sub in tree.find_all(exp.Subquery)
            if isinstance(sub.parent, (exp.From, exp.Join)) and sub.find(exp.Group) is not None
        ]

    da, db = derived(a), derived(b)
    if bool(da) == bool(db):
        return None
    sub = (da or db)[0]
    table = _name(sub.find(exp.Table))
    return Difference(
        "pre-aggregation",
        f"Should the condition apply to each individual `{table}` row, or to a total computed per group?",
        "one query filters single rows; the other filters after summing them in a subquery",
    )


_RULES: list[Callable[[exp.Expression, exp.Expression], Difference | None]] = [
    _rule_join,
    _rule_boundary,
    _rule_not_in,
    _rule_distinct,
    _rule_aggregate,
    _rule_set_op,
    _rule_connective,
    _rule_group,
    _rule_limit,
    _rule_filter_presence,
    _rule_pre_aggregation,
]


def differences(a: Query, b: Query) -> list[Difference]:
    """All recognised differences between two queries, most specific first."""
    found = []
    for rule in _RULES:
        diff = rule(cast(exp.Expression, a.ast), cast(exp.Expression, b.ast))
        if diff is not None:
            found.append(diff)
    if not found:
        found.append(_textual(a, b))
    return found


def _textual(a: Query, b: Query) -> Difference:
    lines_a = a.pretty().splitlines()
    lines_b = b.pretty().splitlines()
    changed = [line[2:].strip() for line in difflib.ndiff(lines_a, lines_b) if line.startswith(("- ", "+ "))]
    snippet = "; ".join(changed[:4]) or "the queries differ structurally"
    snippet = snippet.replace("(;", "(")
    return Difference(
        "other",
        "Which of these results is the one you meant?",
        f"differs at: {snippet}",
    )
