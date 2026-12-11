"""Exporting what was learned as a standalone regression test.

Every answered question is a counterexample database plus the result the
person confirmed. Emitted as a pytest file, those become a permanent guard:
if the query is ever rewritten, the *intent* that was clarified once keeps
being checked. The file depends on nothing but the standard library.
"""

from __future__ import annotations

import pprint

from .engine import Query
from .schema import Schema
from .session import Session


def render_pytest(session: Session, chosen: Query, schema: Schema) -> str:
    cases = []
    for answered in session.history:
        option = answered.question.options[answered.chosen]
        cases.append(
            {
                "why": answered.question.prompt,
                "db": answered.question.db.to_dict(),
                "expected": [list(row) for row in option.result.rows],
            }
        )
    cases_src = pprint.pformat(cases, width=100, sort_dicts=False)
    return f'''"""Regression tests emitted by sqlproof.

Each case is a tiny database on which several readings of the question gave
different answers, plus the answer that was confirmed to be the intended one.
Results are compared as multisets (row order is not part of the contract).
"""

import sqlite3

import pytest

SCHEMA = {schema.ddl.strip()!r}

QUERY = {chosen.sqlite!r}

CASES = {cases_src}


def _run(db):
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA)
    for table, rows in db.items():
        for row in rows:
            cols = ", ".join(f'"{{c}}"' for c in row)
            marks = ", ".join("?" for _ in row)
            conn.execute(f'INSERT INTO "{{table}}" ({{cols}}) VALUES ({{marks}})', tuple(row.values()))
    return [tuple(r) for r in conn.execute(QUERY).fetchall()]


@pytest.mark.parametrize("case", CASES, ids=[c["why"][:60] for c in CASES])
def test_query_matches_confirmed_intent(case):
    got = sorted(_run(case["db"]), key=repr)
    want = sorted((tuple(r) for r in case["expected"]), key=repr)
    assert got == want
'''
