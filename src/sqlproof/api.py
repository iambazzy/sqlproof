"""The high-level Python API.

>>> import sqlproof
>>> report = sqlproof.compare(schema_sql, [query_a, query_b])
>>> report.equivalent
False
>>> report.counterexample()      # smallest database where they disagree
"""

from __future__ import annotations

from dataclasses import dataclass

from .database import Database
from .engine import Engine, Query
from .explain import Difference, differences
from .schema import Schema
from .session import Session


@dataclass
class Report:
    session: Session

    @property
    def equivalent(self) -> bool:
        """True when no distinguishing database was found (evidence, not proof)."""
        return not self.session.ambiguous

    @property
    def behaviours(self) -> list[list[int]]:
        """Candidate indexes grouped by identical behaviour."""
        return self.session.classes

    def counterexample(self, a: int = 0, b: int = 1) -> Database | None:
        """The smallest database found on which candidates ``a`` and ``b`` disagree."""
        return self.session.separating_db(a, b)

    def differences(self, a: int = 0, b: int = 1) -> list[Difference]:
        return differences(self.session.queries[a], self.session.queries[b])


def compare(
    schema: str | Schema,
    queries: list[str] | list[Query],
    *,
    dialect: str | None = None,
    tries: int = 3000,
    seed: int = 0,
    strict_order: bool = False,
) -> Report:
    """Search for databases on which the candidate queries disagree."""
    sch = schema if isinstance(schema, Schema) else Schema.from_ddl(schema, dialect)
    qs = [q if isinstance(q, Query) else Query(q, dialect) for q in queries]
    return Report(Session.start(Engine(sch, strict_order=strict_order), qs, tries=tries, seed=seed))


def resolve(
    schema: str | Schema,
    queries: list[str] | list[Query],
    *,
    dialect: str | None = None,
    tries: int = 3000,
    seed: int = 0,
    strict_order: bool = False,
) -> Session:
    """Start an interactive disambiguation session."""
    return compare(
        schema, queries, dialect=dialect, tries=tries, seed=seed, strict_order=strict_order
    ).session
