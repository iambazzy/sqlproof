from __future__ import annotations

import math

import pytest

from conftest import queries
from sqlproof import Engine, Session, SqlProofError

FOUR = queries(
    "SELECT c.name FROM customers c JOIN orders o ON o.customer_id = c.id WHERE o.total > 100",
    "SELECT c.name FROM customers c JOIN orders o ON o.customer_id = c.id WHERE o.total >= 100",
    "SELECT DISTINCT c.name FROM customers c JOIN orders o ON o.customer_id = c.id WHERE o.total > 100",
    "SELECT c.name FROM customers c LEFT JOIN orders o ON o.customer_id = c.id WHERE o.total > 100 OR o.id IS NULL",
)


def settle(session: Session, intended: int) -> int:
    """Answer like a user who means candidate ``intended``; returns the number of questions."""
    asked = 0
    while (q := session.question()) is not None:
        asked += 1
        members = [[i for c in o.classes for i in session.classes[c]] for o in q.options]
        session.answer(next(k for k, m in enumerate(members) if intended in m))
    return asked


@pytest.mark.parametrize("intended", range(4))
def test_any_intended_query_is_reached_within_log_n_questions(engine, intended):
    session = Session.start(engine, FOUR)
    asked = settle(session, intended)
    assert session.queries.index(session.resolved) == intended
    assert asked <= math.ceil(math.log2(len(FOUR))) + 1


def test_questions_use_small_databases(engine):
    session = Session.start(engine, FOUR)
    while (q := session.question()) is not None:
        assert q.db.size <= 4
        session.answer(0)


def test_every_option_in_a_question_has_a_distinct_result(engine):
    session = Session.start(engine, FOUR)
    q = session.question()
    keys = {frozenset(o.result.rows) for o in q.options}
    assert len(keys) == len(q.options) >= 2


def test_equivalent_candidates_are_not_asked_about(engine):
    session = Session.start(
        engine,
        queries(
            "SELECT id FROM orders WHERE status IN ('paid', 'pending')",
            "SELECT id FROM orders WHERE status = 'paid' OR status = 'pending'",
        ),
    )
    assert not session.ambiguous and session.question() is None


def test_candidates_with_identical_behaviour_resolve_together(engine):
    qs = queries(
        "SELECT id FROM orders WHERE total > 100",
        "SELECT id FROM orders WHERE NOT (total <= 100)",
        "SELECT id FROM orders WHERE total >= 100",
    )
    session = Session.start(engine, qs)
    assert len(session.classes) == 2
    settle(session, 0)
    assert [q.sql for q in session.equivalents] == [qs[1].sql]


def test_the_question_is_stable_until_answered(engine):
    session = Session.start(engine, FOUR)
    assert session.question() is session.question()


def test_bad_answers_are_rejected(engine):
    session = Session.start(engine, FOUR)
    with pytest.raises(SqlProofError):
        session.answer("Z")


def test_needs_two_candidates(engine):
    with pytest.raises(SqlProofError, match="at least two"):
        Session.start(engine, queries("SELECT 1"))


def test_pairwise_counterexamples_are_minimal(engine):
    session = Session.start(engine, FOUR)
    assert session.separating_db(0, 1).size == 2  # one customer + one order at exactly 100
    assert session.separating_db(0, 2).size <= 3


def test_strict_order_compares_sequences(shop):
    qs = queries("SELECT id FROM orders ORDER BY id", "SELECT id FROM orders ORDER BY id DESC")
    assert not Session.start(Engine(shop), qs).ambiguous
    assert Session.start(Engine(shop, strict_order=True), qs).ambiguous
