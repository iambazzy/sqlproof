from __future__ import annotations

import sqlproof

DDL = "CREATE TABLE orders (id INTEGER PRIMARY KEY, total REAL NOT NULL);"


def test_compare_reports_a_counterexample_and_the_reason():
    report = sqlproof.compare(
        DDL, ["SELECT id FROM orders WHERE total > 5", "SELECT id FROM orders WHERE total >= 5"]
    )
    assert not report.equivalent
    db = report.counterexample()
    assert db.size == 1 and db.tables["orders"][0]["total"] == 5
    assert "exactly 5" in report.differences()[0].question


def test_compare_equivalent_queries():
    report = sqlproof.compare(DDL, ["SELECT COUNT(*) FROM orders", "SELECT COUNT(1) FROM orders"])
    assert report.equivalent and report.counterexample() is None


def test_resolve_returns_an_interactive_session():
    session = sqlproof.resolve(
        DDL, ["SELECT id FROM orders WHERE total > 5", "SELECT id FROM orders WHERE total >= 5"]
    )
    q = session.question()
    session.answer(q.options[0].label)
    assert session.resolved is not None
