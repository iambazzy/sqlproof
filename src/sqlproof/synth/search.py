"""Witness search: find tiny databases on which candidate queries disagree.

Strategy, in the order it matters:

1. **Seeded generation.** Constants mentioned by the queries (and their
   neighbours) are favoured, so boundary cases such as ``total = 100`` show up
   immediately instead of once in a million random draws.
2. **Guided mutation.** Databases that already separate some pair of queries
   are mutated (a cell tweaked, a row added, duplicated or dropped) and kept
   when they help, a hill-climb towards the pairs random draws keep missing.
3. **Smallest wins.** For every pair of queries the smallest witness seen is
   kept; the shrinker then reduces whichever witness gets asked about.

A pair for which nothing is found is reported as *indistinguishable within
the budget*: empirical equivalence, never a proof.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from itertools import combinations

from ..database import Database
from ..engine import Engine, Query
from ..errors import QueryError
from .generator import Generator
from .seeds import Seeds, collect


@dataclass(slots=True)
class Witness:
    """A database plus how it splits the candidates."""

    db: Database
    keys: tuple[object, ...]  # canonical result per candidate, same index as the queries

    def groups(self) -> list[list[int]]:
        by_key: dict[object, list[int]] = {}
        for i, key in enumerate(self.keys):
            by_key.setdefault(key, []).append(i)
        return list(by_key.values())

    def separates(self, i: int, j: int) -> bool:
        return self.keys[i] != self.keys[j]


@dataclass(slots=True)
class SearchResult:
    queries: list[Query]
    bank: list[Witness] = field(default_factory=list)
    separated: set[tuple[int, int]] = field(default_factory=set)
    tries: int = 0
    skipped: int = 0
    elapsed: float = 0.0

    @property
    def pairs(self) -> int:
        n = len(self.queries)
        return n * (n - 1) // 2

    @property
    def complete(self) -> bool:
        return len(self.separated) == self.pairs

    def classes(self) -> list[list[int]]:
        """Candidates grouped by identical behaviour on every witness in the bank."""
        by_signature: dict[tuple[object, ...], list[int]] = {}
        for i in range(len(self.queries)):
            by_signature.setdefault(tuple(w.keys[i] for w in self.bank), []).append(i)
        return list(by_signature.values())


def _keys(engine: Engine, queries: list[Query], db: Database, strict: bool) -> tuple[object, ...]:
    results = engine.run_many(queries, db)
    return tuple(r.rows if strict and r.ordered else frozenset(_bag(r.rows).items()) for r in results)


def _bag(rows: tuple[tuple[object, ...], ...]) -> dict[tuple[object, ...], int]:
    counts: dict[tuple[object, ...], int] = {}
    for row in rows:
        counts[row] = counts.get(row, 0) + 1
    return counts


def search(
    engine: Engine,
    queries: list[Query],
    *,
    tries: int = 3000,
    seed: int = 0,
    time_limit: float = 20.0,
    guided: bool = True,
) -> SearchResult:
    """Search for witnesses. ``guided=False`` turns off seeding and mutation (an ablation baseline)."""
    for q in queries:
        engine.check(q)
    started = time.perf_counter()
    rng = random.Random(seed)
    generator = Generator(engine.schema, collect(queries) if guided else Seeds(), rng)
    strict = engine.strict_order and all(q.ordered for q in queries)
    out = SearchResult(queries=queries)
    best: dict[tuple[int, int], Witness] = {}
    pool: list[Database] = []

    for attempt in range(tries):
        if out.complete or time.perf_counter() - started > time_limit:
            break
        out.tries = attempt + 1
        if guided and pool and rng.random() < 0.45:
            db = generator.mutate(rng.choice(pool))
        else:
            db = generator.database()
        try:
            keys = _keys(engine, queries, db, strict)
        except QueryError:
            out.skipped += 1  # a query failed on this particular data: not comparable
            continue
        witness = Witness(db, keys)
        useful = False
        for i, j in combinations(range(len(queries)), 2):
            if witness.separates(i, j):
                out.separated.add((i, j))
                if (i, j) not in best or db.size < best[(i, j)].db.size:
                    best[(i, j)] = witness
                    useful = True
        if useful:
            pool.append(db)
            if len(pool) > 40:
                pool.pop(0)

    unique: dict[int, Witness] = {id(w): w for w in best.values()}
    out.bank = sorted(unique.values(), key=lambda w: w.db.size)
    out.elapsed = time.perf_counter() - started
    return out
