"""A disambiguation session: ask, narrow down, repeat."""

from __future__ import annotations

from dataclasses import dataclass, field
from string import ascii_uppercase

from .database import Database
from .engine import Engine, Query, Result
from .errors import SqlProofError
from .explain import Difference, differences
from .plan import Option, best_witness, classes_of, shrink_for_question
from .synth import SearchResult, search, shrink


@dataclass(slots=True)
class Question:
    """A counterexample and the choice it poses."""

    prompt: str
    db: Database
    options: list[Option]
    differences: list[Difference]
    remaining: int  # behaviour classes still in play before answering


@dataclass(slots=True)
class Answered:
    question: Question
    chosen: int  # option index


@dataclass
class Session:
    """State machine over the candidate queries.

    >>> session = Session(engine, queries)
    >>> while (q := session.question()) is not None:
    ...     session.answer(pick(q))
    >>> session.resolved
    """

    engine: Engine
    queries: list[Query]
    result: SearchResult
    classes: list[list[int]] = field(default_factory=list)
    representatives: list[int] = field(default_factory=list)
    alive: list[int] = field(default_factory=list)
    history: list[Answered] = field(default_factory=list)
    _pending: Question | None = None
    _pair_cache: dict[tuple[int, int], Database | None] = field(default_factory=dict)

    @classmethod
    def start(
        cls,
        engine: Engine,
        queries: list[Query],
        *,
        tries: int = 3000,
        seed: int = 0,
        time_limit: float = 20.0,
    ) -> Session:
        if len(queries) < 2:
            raise SqlProofError("need at least two candidate queries to compare")
        found = search(engine, queries, tries=tries, seed=seed, time_limit=time_limit)
        classes, reps = classes_of(found)
        return cls(engine, queries, found, classes, reps, alive=list(range(len(classes))))

    # -- progress ---------------------------------------------------------
    @property
    def ambiguous(self) -> bool:
        """Do at least two candidates behave differently?"""
        return len(self.classes) > 1

    @property
    def resolved(self) -> Query | None:
        """The chosen query once a single behaviour remains."""
        if len(self.alive) == 1:
            return self.queries[self.representatives[self.alive[0]]]
        return None

    @property
    def equivalents(self) -> list[Query]:
        """Other candidates behaving identically to the resolved one."""
        if len(self.alive) != 1:
            return []
        members = self.classes[self.alive[0]]
        keep = self.representatives[self.alive[0]]
        return [self.queries[i] for i in members if i != keep]

    def separating_db(self, a: int, b: int) -> Database | None:
        """The smallest database found on which candidates ``a`` and ``b`` disagree (shrunk)."""
        key = (min(a, b), max(a, b))
        if key in self._pair_cache:
            return self._pair_cache[key]
        candidates = [w for w in self.result.bank if w.separates(*key)]
        if not candidates:
            return None
        start = min(candidates, key=lambda w: w.db.size)
        qa, qb = self.queries[key[0]], self.queries[key[1]]

        def differ(db: Database) -> bool:
            ra, rb = self.engine.run_many([qa, qb], db)
            return not ra.same_as(rb)

        small = shrink(self.engine.schema, start.db, differ)
        self._pair_cache[key] = small
        return small

    # -- asking -----------------------------------------------------------
    def question(self) -> Question | None:
        if len(self.alive) <= 1:
            return None
        if self._pending is not None:
            return self._pending
        plan = best_witness(self.result.bank, self.representatives, self.alive)
        if plan is None:  # cannot happen when classes came from the same bank
            return None
        db = shrink_for_question(self.engine, self.queries, self.representatives, self.alive, plan)
        reps = [self.queries[self.representatives[g[0]]] for g in plan.groups]
        results = self.engine.run_many(reps, db)
        options = [
            Option(label=ascii_uppercase[i], result=results[i], classes=list(group))
            for i, group in enumerate(plan.groups)
        ]
        diffs = _collect_differences(reps)
        prompt = diffs[0].question if diffs else "Which of these results is the one you meant?"
        self._pending = Question(prompt, db, options, diffs, remaining=len(self.alive))
        return self._pending

    def answer(self, choice: int | str) -> None:
        """Keep only the behaviours that produce the chosen result."""
        question = self.question()
        if question is None:
            raise SqlProofError("nothing left to ask")
        index = ascii_uppercase.index(choice.upper()) if isinstance(choice, str) else choice
        if not 0 <= index < len(question.options):
            raise SqlProofError(f"choose one of {', '.join(o.label for o in question.options)}")
        self.history.append(Answered(question, index))
        self.alive = list(question.options[index].classes)
        self._pending = None

    def queries_for(self, option: Option) -> list[Query]:
        return [self.queries[self.representatives[c]] for c in option.classes]

    def result_of(self, query_index: int, db: Database) -> Result:
        return self.engine.run(self.queries[query_index], db)


def _collect_differences(reps: list[Query]) -> list[Difference]:
    seen: dict[str, Difference] = {}
    base = reps[0]
    for other in reps[1:]:
        for d in differences(base, other):
            seen.setdefault(d.kind + d.question, d)
    return list(seen.values())
