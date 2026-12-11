from __future__ import annotations

import random

from conftest import queries
from sqlproof import Database, Engine
from sqlproof.synth import Generator, collect, search, shrink


def foreign_keys_hold(schema, db: Database) -> bool:
    for table in schema.tables.values():
        for fk in table.foreign_keys:
            parents = {r[fk.ref_column] for r in db.tables.get(fk.table, [])}
            if any(
                r[fk.column] is not None and r[fk.column] not in parents
                for r in db.tables.get(table.name, [])
            ):
                return False
    return True


def test_seeds_include_constants_and_their_neighbours():
    seeds = collect(queries("SELECT id FROM orders WHERE total >= 100 AND status = 'shipped'"))
    assert {99, 100, 101} <= set(seeds.for_column("total"))
    assert "shipped" in seeds.for_column("status")


def test_generated_databases_respect_foreign_keys(shop):
    gen = Generator(shop, collect([]), random.Random(1))
    for _ in range(200):
        assert foreign_keys_hold(shop, gen.database())


def test_mutation_keeps_databases_valid(shop):
    gen = Generator(shop, collect([]), random.Random(2))
    db = gen.database()
    for _ in range(300):
        db = gen.mutate(db)
        assert foreign_keys_hold(shop, db)


def test_generation_is_reproducible_for_a_seed(shop):
    a = Generator(shop, collect([]), random.Random(7)).database()
    b = Generator(shop, collect([]), random.Random(7)).database()
    assert a.to_dict() == b.to_dict()


def test_dropping_a_parent_cascades_to_children(shop):
    db = Database(
        {
            "customers": [{"id": 1, "name": "A", "city": None}, {"id": 2, "name": "B", "city": None}],
            "orders": [{"id": 1, "customer_id": 1, "total": 5.0, "status": None},
                       {"id": 2, "customer_id": 2, "total": 7.0, "status": None}],
        }
    )  # fmt: skip
    out = db.drop_rows(shop, "customers", {0})
    assert [r["id"] for r in out.tables["orders"]] == [2]


def test_shrink_removes_irrelevant_rows_and_keeps_the_property(shop):
    db = Database(
        {
            "customers": [{"id": i, "name": f"N{i}", "city": "Pune"} for i in range(1, 5)],
            "orders": [{"id": i, "customer_id": (i % 4) + 1, "total": float(i * 40), "status": "paid"} for i in range(1, 8)],
        }
    )  # fmt: skip
    engine = Engine(shop)
    q = queries("SELECT id FROM orders WHERE total > 100")[0]
    holds = lambda d: len(engine.run(q, d).rows) >= 1  # noqa: E731
    small = shrink(shop, db, holds)
    assert holds(small)
    assert small.size == 2  # one order and the one customer it needs
    assert foreign_keys_hold(shop, small)


def test_shrink_merges_parents_instead_of_losing_the_interaction(shop):
    # Property: the join returns a duplicated name. Deleting either of the two customers breaks it,
    # so plain row removal is stuck at 4 rows; re-pointing one customer's order reaches 3.
    db = Database(
        {
            "customers": [{"id": 1, "name": "A", "city": None}, {"id": 2, "name": "A", "city": None}],
            "orders": [{"id": 1, "customer_id": 1, "total": 9.0, "status": None},
                       {"id": 2, "customer_id": 2, "total": 9.0, "status": None}],
        }
    )  # fmt: skip
    engine = Engine(shop)
    q = queries("SELECT c.name FROM customers c JOIN orders o ON o.customer_id = c.id")[0]

    def duplicated(d: Database) -> bool:
        rows = engine.run(q, d).rows
        return len(rows) == 2 and rows[0] == rows[1]

    small = shrink(shop, db, duplicated)
    assert duplicated(small) and small.size == 3
    assert len(small.tables["customers"]) == 1


def test_shrunk_keys_are_renumbered_from_one(shop):
    db = Database(
        {
            "customers": [{"id": 41, "name": "A", "city": None}],
            "orders": [{"id": 77, "customer_id": 41, "total": 120.0, "status": None}],
        }
    )
    engine = Engine(shop)
    q = queries("SELECT id FROM orders WHERE total > 100")[0]
    small = shrink(shop, db, lambda d: bool(engine.run(q, d).rows))
    assert small.tables["customers"][0]["id"] == 1
    assert small.tables["orders"][0]["customer_id"] == 1


def test_search_finds_a_boundary_witness_immediately(engine):
    qs = queries("SELECT id FROM orders WHERE total > 100", "SELECT id FROM orders WHERE total >= 100")
    found = search(engine, qs)
    assert found.complete and found.tries <= 10


def test_search_is_deterministic_for_a_seed(engine):
    qs = queries("SELECT id FROM orders WHERE total > 100", "SELECT id FROM orders WHERE total >= 100")
    a, b = search(engine, qs, seed=3), search(engine, qs, seed=3)
    assert [w.db.to_dict() for w in a.bank] == [w.db.to_dict() for w in b.bank]


def test_equivalent_queries_are_never_separated(engine):
    qs = queries(
        "SELECT id FROM orders WHERE status IN ('paid', 'pending')",
        "SELECT id FROM orders WHERE status = 'paid' OR status = 'pending'",
    )
    for seed in range(5):
        found = search(engine, qs, tries=400, seed=seed)
        assert not found.separated, "a witness for equivalent queries would be a false positive"
        assert len(found.classes()) == 1


def test_the_null_trap_of_not_in_is_found():
    from sqlproof import Schema

    staff = Schema.from_ddl("CREATE TABLE e (id INTEGER PRIMARY KEY, name TEXT NOT NULL, boss INTEGER)")
    qs = queries(
        "SELECT name FROM e WHERE id NOT IN (SELECT boss FROM e)",
        "SELECT name FROM e x WHERE NOT EXISTS (SELECT 1 FROM e y WHERE y.boss = x.id)",
    )
    assert search(Engine(staff), qs).complete


def test_unguided_search_is_a_weaker_baseline(engine):
    qs = queries("SELECT id FROM orders WHERE total > 100", "SELECT id FROM orders WHERE total >= 100")
    assert search(engine, qs, tries=200, guided=False).complete is False
