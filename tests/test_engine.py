from __future__ import annotations

import pytest

from sqlproof import Database, Engine, Query, QueryError


def db(**tables):
    return Database({name: [dict(r) for r in rows] for name, rows in tables.items()})


DATA = db(
    customers=[{"id": 1, "name": "Ann", "city": None}],
    orders=[{"id": 1, "customer_id": 1, "total": 120.0, "status": "paid"}],
)


def test_runs_and_normalizes_results(engine):
    result = engine.run(Query("SELECT total, total / 3 FROM orders"), DATA)
    assert result.rows == ((120, 40),)  # whole floats collapse to ints, floats are rounded


def test_dialect_is_transpiled_to_sqlite(engine):
    q = Query("SELECT name ILIKE 'a%' FROM customers", dialect="postgres")
    assert engine.run(q, DATA).rows == ((1,),)


def test_unknown_columns_fail_fast_with_the_sqlite_form(engine):
    with pytest.raises(QueryError, match="no such column"):
        engine.check(Query("SELECT nope FROM orders"))


def test_non_select_is_rejected(engine):
    with pytest.raises(QueryError, match="only SELECT"):
        engine.check(Query("DELETE FROM orders"))


def test_unparseable_sql_is_reported(engine):
    with pytest.raises(QueryError, match="could not parse"):
        engine.check(Query("SELEC FROM"))


def test_runaway_queries_are_stopped(engine):
    heavy = db(customers=[{"id": i, "name": "x", "city": None} for i in range(1, 400)])
    big = Query("SELECT COUNT(*) FROM customers a, customers b, customers c, customers d")
    with pytest.raises(QueryError, match="step limit"):
        engine.run(big, heavy)


def test_row_order_is_ignored_unless_strict(shop):
    asc, desc = Query("SELECT id FROM orders ORDER BY id"), Query("SELECT id FROM orders ORDER BY id DESC")
    two = db(
        customers=[{"id": 1, "name": "A", "city": None}],
        orders=[{"id": i, "customer_id": 1, "total": 1.0, "status": None} for i in (1, 2)],
    )
    loose, strict = Engine(shop), Engine(shop, strict_order=True)
    assert loose.run(asc, two).same_as(loose.run(desc, two))
    assert not strict.run(asc, two).same_as(strict.run(desc, two))


def test_duplicates_matter_as_a_multiset(engine):
    twice = db(
        customers=[{"id": 1, "name": "Ann", "city": None}],
        orders=[{"id": i, "customer_id": 1, "total": 1.0, "status": None} for i in (1, 2)],
    )
    plain = engine.run(Query("SELECT c.name FROM customers c JOIN orders o ON o.customer_id = c.id"), twice)
    distinct = engine.run(
        Query("SELECT DISTINCT c.name FROM customers c JOIN orders o ON o.customer_id = c.id"), twice
    )
    assert not plain.same_as(distinct)
