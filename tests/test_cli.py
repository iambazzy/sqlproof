from __future__ import annotations

import json
import textwrap

import pytest

from sqlproof import cli
from sqlproof.cli import main
from test_candidates import FENCED, FakeModel

SCHEMA = textwrap.dedent(
    """
    CREATE TABLE orders (id INTEGER PRIMARY KEY, total REAL NOT NULL, status TEXT);
    """
)


@pytest.fixture
def files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("COLUMNS", "120")
    (tmp_path / "schema.sql").write_text(SCHEMA)
    (tmp_path / "differ.sql").write_text(
        "SELECT id FROM orders WHERE total > 100;\nSELECT id FROM orders WHERE total >= 100;\n"
    )
    (tmp_path / "same.sql").write_text(
        "SELECT id FROM orders WHERE status IN ('a','b');\nSELECT id FROM orders WHERE status = 'a' OR status = 'b';\n"
    )
    return tmp_path


def test_check_exits_1_when_queries_differ(files, capsys):
    assert main(["check", "schema.sql", "differ.sql"]) == 1
    out = capsys.readouterr().out
    assert "2 distinct behaviours" in out and "≠ 2" in out


def test_check_exits_0_when_equivalent(files, capsys):
    assert main(["check", "schema.sql", "same.sql"]) == 0
    assert "no counterexample" in capsys.readouterr().out


def test_check_accepts_inline_sql_and_several_files(files):
    assert (
        main(["check", "schema.sql", "SELECT id FROM orders", "SELECT id FROM orders WHERE total > 1"]) == 1
    )


def test_check_json(files, capsys):
    main(["check", "schema.sql", "differ.sql", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert (
        data["equivalent"] is False
        and data["behaviours"] == [[1], [2]]
        and data["separating_pairs"] == [[1, 2]]
    )


def test_resolve_with_scripted_answers_and_emitted_test(files, capsys):
    code = main(["resolve", "schema.sql", "differ.sql", "--answer", "B", "--emit-test", "test_intent.py"])
    assert code == 0
    out = capsys.readouterr().out
    assert "exactly 100" in out and "resolved" in out
    assert "total >= 100" in out
    assert (files / "test_intent.py").exists()


def test_resolve_without_an_answer_exits_3_when_not_interactive(files, capsys):
    assert main(["resolve", "schema.sql", "differ.sql"]) == 3
    assert "no answer given" in capsys.readouterr().out


def test_resolve_json_emits_the_question_for_scripts(files, capsys):
    assert main(["resolve", "schema.sql", "differ.sql", "--json"]) == 3
    data = json.loads(capsys.readouterr().out)
    assert [o["label"] for o in data["options"]] == ["A", "B"] and "database" in data


def test_a_single_query_is_an_error(files, capsys):
    assert main(["check", "schema.sql", "SELECT 1"]) == 2
    assert "at least two" in capsys.readouterr().err


def test_bad_schema_is_a_friendly_error(files, capsys):
    (files / "bad.sql").write_text("CREATE TABLE (")
    assert main(["check", "bad.sql", "differ.sql"]) == 2
    assert "invalid schema" in capsys.readouterr().err


def test_ask_requires_a_model(files, capsys, monkeypatch):
    monkeypatch.delenv("SQLPROOF_MODEL", raising=False)
    assert main(["ask", "big orders", "--schema", "schema.sql"]) == 2
    assert "SQLPROOF_MODEL" in capsys.readouterr().err


def test_ask_proposes_then_resolves(files, capsys, monkeypatch):
    monkeypatch.setattr(cli, "from_env", lambda: FakeModel(FENCED))
    assert main(["ask", "big orders", "--schema", "schema.sql", "--answer", "A"]) == 0
    assert "resolved" in capsys.readouterr().out
