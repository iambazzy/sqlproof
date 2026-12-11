from __future__ import annotations

import pytest

from sqlproof import Query
from sqlproof.explain import differences

PAIRS = [
    ("join", "SELECT c.name FROM customers c JOIN orders o ON o.customer_id=c.id",
             "SELECT c.name FROM customers c LEFT JOIN orders o ON o.customer_id=c.id", "no matching `orders`"),
    ("boundary", "SELECT id FROM orders WHERE total > 100", "SELECT id FROM orders WHERE total >= 100", "exactly 100"),
    ("distinct", "SELECT name FROM customers", "SELECT DISTINCT name FROM customers", "once or every time"),
    ("count-star", "SELECT COUNT(*) FROM orders", "SELECT COUNT(status) FROM orders", "`status`"),
    ("count-distinct", "SELECT COUNT(city) FROM customers", "SELECT COUNT(DISTINCT city) FROM customers", "`city`"),
    ("not-in-null", "SELECT name FROM customers WHERE id NOT IN (SELECT customer_id FROM orders)",
                    "SELECT name FROM customers c WHERE NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id=c.id)", "NULL"),
    ("connective", "SELECT id FROM orders WHERE total>1 AND status='paid'", "SELECT id FROM orders WHERE total>1 OR status='paid'", "all of the conditions"),
    ("group", "SELECT customer_id, SUM(total) FROM orders GROUP BY customer_id",
              "SELECT customer_id, SUM(total) FROM orders GROUP BY customer_id, status", "one row per"),
    ("limit", "SELECT id FROM orders LIMIT 3", "SELECT id FROM orders LIMIT 5", "3 rows or at 5"),
    ("filter", "SELECT id FROM orders", "SELECT id FROM orders WHERE status='paid'", "status = 'paid'"),
    ("union", "SELECT id FROM orders UNION SELECT id FROM orders", "SELECT id FROM orders UNION ALL SELECT id FROM orders", "once or twice"),
    ("pre-aggregation", "SELECT c.name FROM customers c JOIN orders o ON o.customer_id=c.id WHERE o.total > 100",
        "SELECT c.name FROM customers c JOIN (SELECT customer_id, SUM(total) s FROM orders GROUP BY customer_id) t ON t.customer_id=c.id WHERE t.s > 100",
        "each individual `orders` row"),
    ("constant", "SELECT id FROM orders WHERE total > 100", "SELECT id FROM orders WHERE total > 150", "100 or 150"),
]  # fmt: skip


@pytest.mark.parametrize(("kind", "a", "b", "phrase"), PAIRS, ids=[p[0] for p in PAIRS])
def test_known_ambiguities_get_a_plain_english_question(kind, a, b, phrase):
    found = differences(Query(a), Query(b))
    assert found[0].kind == kind
    assert phrase in found[0].question + found[0].detail


def test_union_is_reported_once():
    found = differences(
        Query("SELECT id FROM orders UNION SELECT id FROM orders"),
        Query("SELECT id FROM orders UNION ALL SELECT id FROM orders"),
    )
    assert [d.kind for d in found] == ["union"]


def test_unrecognised_differences_fall_back_to_a_textual_diff():
    found = differences(Query("SELECT id + 1 FROM orders"), Query("SELECT id + 2 FROM orders"))
    assert found[0].kind == "other" and "differs at" in found[0].detail
