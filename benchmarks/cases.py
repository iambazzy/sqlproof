"""Ground-truth cases for the benchmark.

Each case lists candidate queries and the behaviour classes they truly fall
into (verified by reasoning about SQL semantics, not by running sqlproof).
`intended` is the candidate an oracle "user" has in mind when answering.
"""

from __future__ import annotations

from dataclasses import dataclass

SHOP = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, city TEXT);
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id),
                     total REAL NOT NULL, status TEXT);
"""

STAFF = """
CREATE TABLE employees (id INTEGER PRIMARY KEY, name TEXT NOT NULL, manager_id INTEGER, salary INTEGER NOT NULL);
"""


@dataclass(frozen=True)
class Case:
    name: str
    schema: str
    queries: tuple[str, ...]
    classes: tuple[frozenset[int], ...]  # ground-truth behaviour classes (indexes into queries)
    intended: int = 0


def _c(*groups: tuple[int, ...]) -> tuple[frozenset[int], ...]:
    return tuple(frozenset(g) for g in groups)


CASES: list[Case] = [
    # ---- queries that genuinely differ -------------------------------------------------
    Case(
        "boundary (> vs >=)",
        SHOP,
        (
            "SELECT id FROM orders WHERE total > 100",
            "SELECT id FROM orders WHERE total >= 100",
        ),
        _c((0,), (1,)),
    ),
    Case(
        "inner vs left join",
        SHOP,
        (
            "SELECT c.name, o.total FROM customers c JOIN orders o ON o.customer_id = c.id",
            "SELECT c.name, o.total FROM customers c LEFT JOIN orders o ON o.customer_id = c.id",
        ),
        _c((0,), (1,)),
    ),
    Case(
        "DISTINCT after join",
        SHOP,
        (
            "SELECT c.name FROM customers c JOIN orders o ON o.customer_id = c.id",
            "SELECT DISTINCT c.name FROM customers c JOIN orders o ON o.customer_id = c.id",
        ),
        _c((0,), (1,)),
    ),
    Case(
        "COUNT(*) vs COUNT(col)",
        SHOP,
        (
            "SELECT COUNT(*) FROM orders",
            "SELECT COUNT(status) FROM orders",
        ),
        _c((0,), (1,)),
    ),
    Case(
        "COUNT vs COUNT DISTINCT",
        SHOP,
        (
            "SELECT COUNT(city) FROM customers",
            "SELECT COUNT(DISTINCT city) FROM customers",
        ),
        _c((0,), (1,)),
    ),
    Case(
        "NOT IN vs NOT EXISTS (NULL trap)",
        STAFF,
        (
            "SELECT name FROM employees WHERE id NOT IN (SELECT manager_id FROM employees)",
            "SELECT name FROM employees e WHERE NOT EXISTS (SELECT 1 FROM employees m WHERE m.manager_id = e.id)",
        ),
        _c((0,), (1,)),
        intended=1,
    ),
    Case(
        "AND vs OR",
        SHOP,
        (
            "SELECT id FROM orders WHERE total > 50 AND status = 'paid'",
            "SELECT id FROM orders WHERE total > 50 OR status = 'paid'",
        ),
        _c((0,), (1,)),
    ),
    Case(
        "GROUP BY keys",
        SHOP,
        (
            "SELECT customer_id, SUM(total) FROM orders GROUP BY customer_id",
            "SELECT customer_id, SUM(total) FROM orders GROUP BY customer_id, status",
        ),
        _c((0,), (1,)),
    ),
    Case(
        "UNION vs UNION ALL",
        SHOP,
        (
            "SELECT id FROM orders WHERE status = 'paid' UNION SELECT id FROM orders WHERE total > 5",
            "SELECT id FROM orders WHERE status = 'paid' UNION ALL SELECT id FROM orders WHERE total > 5",
        ),
        _c((0,), (1,)),
    ),
    Case(
        "NULL in a negated filter",
        SHOP,
        (
            "SELECT id FROM orders WHERE status = 'paid'",
            "SELECT id FROM orders WHERE status <> 'cancelled'",
        ),
        _c((0,), (1,)),
    ),
    Case(
        "LIMIT 3 vs 5",
        SHOP,
        (
            "SELECT id FROM orders LIMIT 3",
            "SELECT id FROM orders LIMIT 5",
        ),
        _c((0,), (1,)),
    ),
    Case(
        "sum per order vs per customer",
        SHOP,
        (
            "SELECT c.name FROM customers c JOIN orders o ON o.customer_id = c.id WHERE o.total > 100",
            "SELECT c.name FROM customers c JOIN (SELECT customer_id, SUM(total) s FROM orders GROUP BY customer_id) t "
            "ON t.customer_id = c.id WHERE t.s > 100",
        ),
        _c((0,), (1,)),
    ),
    Case(
        "exact value vs prefix match",
        SHOP,
        (
            "SELECT id FROM orders WHERE status = 'shipped'",
            "SELECT id FROM orders WHERE status LIKE 'ship%'",
        ),
        _c((0,), (1,)),
    ),
    Case(
        "four-way ambiguity",
        SHOP,
        (
            "SELECT c.name FROM customers c JOIN orders o ON o.customer_id = c.id WHERE o.total > 100",
            "SELECT c.name FROM customers c JOIN orders o ON o.customer_id = c.id WHERE o.total >= 100",
            "SELECT DISTINCT c.name FROM customers c JOIN orders o ON o.customer_id = c.id WHERE o.total > 100",
            "SELECT c.name FROM customers c LEFT JOIN orders o ON o.customer_id = c.id WHERE o.total > 100 OR o.id IS NULL",
        ),
        _c((0,), (1,), (2,), (3,)),
    ),
    # ---- queries that are genuinely equivalent (false-positive check) -------------------
    Case(
        "IN list vs OR chain",
        SHOP,
        (
            "SELECT id FROM orders WHERE status IN ('paid', 'pending')",
            "SELECT id FROM orders WHERE status = 'paid' OR status = 'pending'",
        ),
        _c((0, 1)),
    ),
    Case(
        "JOIN ON vs implicit join",
        SHOP,
        (
            "SELECT c.name, o.total FROM customers c JOIN orders o ON o.customer_id = c.id",
            "SELECT c.name, o.total FROM customers c, orders o WHERE o.customer_id = c.id",
        ),
        _c((0, 1)),
    ),
    Case(
        "COUNT(*) vs COUNT(1)",
        SHOP,
        (
            "SELECT COUNT(*) FROM orders",
            "SELECT COUNT(1) FROM orders",
        ),
        _c((0, 1)),
    ),
    Case(
        "NOT (x > 5) vs x <= 5",
        SHOP,
        (
            "SELECT id FROM orders WHERE NOT (total > 5)",
            "SELECT id FROM orders WHERE total <= 5",
        ),
        _c((0, 1)),
    ),
    Case(
        "HAVING > 1 vs >= 2 (integers)",
        SHOP,
        (
            "SELECT customer_id FROM orders GROUP BY customer_id HAVING COUNT(*) > 1",
            "SELECT customer_id FROM orders GROUP BY customer_id HAVING COUNT(*) >= 2",
        ),
        _c((0, 1)),
    ),
    Case(
        "EXISTS vs IN (non-null key)",
        SHOP,
        (
            "SELECT name FROM customers WHERE id IN (SELECT customer_id FROM orders)",
            "SELECT name FROM customers c WHERE EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.id)",
        ),
        _c((0, 1)),
    ),
]
