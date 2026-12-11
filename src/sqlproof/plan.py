"""Planning questions: which counterexample to show next.

Every witness splits the still-possible interpretations into groups; the
person's answer keeps exactly one group. The planner picks the witness whose
*largest* group is smallest (minimax), then prefers more groups and fewer
rows, so n interpretations are settled in about log2(n) questions with the
smallest, most readable database that does the job.
"""

from __future__ import annotations

from dataclasses import dataclass

from .database import Database
from .engine import Engine, Query, Result
from .synth import SearchResult, Witness, shrink


@dataclass(slots=True)
class Option:
    """One possible answer to a question: a result and who produces it."""

    label: str
    result: Result
    classes: list[int]  # indexes into the session's behaviour classes

    @property
    def size(self) -> int:
        return len(self.classes)


@dataclass(slots=True)
class Plan:
    witness: Witness
    groups: list[list[int]]  # class indexes grouped by result on the witness

    @property
    def score(self) -> tuple[int, int, int]:
        return (max(len(g) for g in self.groups), -len(self.groups), self.witness.db.size)


def best_witness(bank: list[Witness], representatives: list[int], alive: list[int]) -> Plan | None:
    """The most informative witness for the classes still alive.

    ``representatives[c]`` is the query index standing for behaviour class ``c``.
    """
    best: Plan | None = None
    for witness in bank:
        by_key: dict[object, list[int]] = {}
        for c in alive:
            by_key.setdefault(witness.keys[representatives[c]], []).append(c)
        if len(by_key) < 2:
            continue
        plan = Plan(witness, list(by_key.values()))
        if best is None or plan.score < best.score:
            best = plan
    return best


def shrink_for_question(
    engine: Engine,
    queries: list[Query],
    representatives: list[int],
    alive: list[int],
    plan: Plan,
) -> Database:
    """Reduce the witness while every alive class keeps the same result group."""
    reps = [queries[representatives[c]] for c in alive]
    strict = engine.strict_order and all(q.ordered for q in reps)

    def grouping(db: Database) -> tuple[frozenset[int], ...]:
        results = engine.run_many(reps, db)
        by_key: dict[object, set[int]] = {}
        for pos, result in enumerate(results):
            key = result.rows if strict and result.ordered else frozenset(_counts(result.rows).items())
            by_key.setdefault(key, set()).add(alive[pos])
        return tuple(sorted((frozenset(g) for g in by_key.values()), key=lambda g: min(g)))

    target = tuple(sorted((frozenset(g) for g in plan.groups), key=lambda g: min(g)))
    return shrink(engine.schema, plan.witness.db, lambda db: grouping(db) == target)


def _counts(rows: tuple[tuple[object, ...], ...]) -> dict[tuple[object, ...], int]:
    out: dict[tuple[object, ...], int] = {}
    for row in rows:
        out[row] = out.get(row, 0) + 1
    return out


def classes_of(search: SearchResult) -> tuple[list[list[int]], list[int]]:
    """Behaviour classes and one representative query per class (first in input order)."""
    groups = search.classes()
    return groups, [min(g) for g in groups]
