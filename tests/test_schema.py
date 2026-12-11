from __future__ import annotations

import sqlite3

import pytest

from sqlproof import Schema, SchemaError
from sqlproof.schema import Kind


def test_introspects_columns_keys_and_nullability(shop):
    orders = shop.table("orders")
    assert [c.name for c in orders.columns] == ["id", "customer_id", "total", "status"]
    assert orders.primary_key == ["id"]
    assert not orders.column("total").nullable
    assert orders.column("status").nullable
    assert [(f.column, f.table, f.ref_column) for f in orders.foreign_keys] == [
        ("customer_id", "customers", "id")
    ]


@pytest.mark.parametrize(
    ("declared", "kind"),
    [("INTEGER", Kind.INTEGER), ("BIGINT", Kind.INTEGER), ("REAL", Kind.REAL), ("NUMERIC(10,2)", Kind.REAL),
     ("VARCHAR(20)", Kind.TEXT), ("DATE", Kind.DATE), ("TIMESTAMP", Kind.DATE), ("BOOLEAN", Kind.BOOLEAN)],
)  # fmt: skip
def test_declared_types_map_to_value_domains(declared, kind):
    assert Kind.from_declared(declared) is kind


def test_parents_are_inserted_before_children(shop):
    assert [t.name for t in shop.insertion_order()] == ["customers", "orders"]


def test_reference_cycles_do_not_hang():
    schema = Schema.from_ddl(
        "CREATE TABLE a (id INTEGER PRIMARY KEY, b_id INTEGER REFERENCES b(id));"
        "CREATE TABLE b (id INTEGER PRIMARY KEY, a_id INTEGER REFERENCES a(id));"
    )
    assert {t.name for t in schema.insertion_order()} == {"a", "b"}


def test_other_dialects_are_transpiled():
    schema = Schema.from_ddl(
        "CREATE TABLE users (id SERIAL PRIMARY KEY, email VARCHAR(100) NOT NULL, active BOOLEAN)",
        dialect="postgres",
    )
    assert schema.table("users").column("email").kind is Kind.TEXT


def test_loads_from_an_existing_sqlite_file(tmp_path):
    path = tmp_path / "app.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, x TEXT)")
    conn.commit()
    conn.close()
    assert "t" in Schema.from_file(path).tables


@pytest.mark.parametrize("ddl", ["CREATE TABLE (", "", "SELECT 1"])
def test_bad_schemas_are_reported(ddl):
    with pytest.raises(SchemaError):
        Schema.from_ddl(ddl)


def test_missing_schema_file(tmp_path):
    with pytest.raises(SchemaError, match="no such schema file"):
        Schema.from_file(tmp_path / "nope.sql")
