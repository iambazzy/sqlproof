from __future__ import annotations

import pytest

from sqlproof import Engine, Query, Schema

SHOP_DDL = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, city TEXT);
CREATE TABLE orders (
  id INTEGER PRIMARY KEY,
  customer_id INTEGER NOT NULL REFERENCES customers(id),
  total REAL NOT NULL,
  status TEXT
);
"""


@pytest.fixture
def shop() -> Schema:
    return Schema.from_ddl(SHOP_DDL)


@pytest.fixture
def engine(shop: Schema) -> Engine:
    return Engine(shop)


def queries(*sql: str) -> list[Query]:
    return [Query(s) for s in sql]
