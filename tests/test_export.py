from __future__ import annotations

import subprocess
import sys

from sqlproof import Session
from sqlproof.export import render_pytest
from test_session import FOUR, settle


def run_pytest(path):
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(path)],
        capture_output=True, text=True, cwd=path.parent,
    )  # fmt: skip


def test_emitted_tests_pass_for_the_confirmed_query(engine, shop, tmp_path):
    session = Session.start(engine, FOUR)
    settle(session, 1)
    path = tmp_path / "test_intent.py"
    path.write_text(render_pytest(session, session.resolved, shop))
    done = run_pytest(path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "passed" in done.stdout


def test_emitted_tests_catch_a_later_regression(engine, shop, tmp_path):
    session = Session.start(engine, FOUR)
    settle(session, 1)  # intent: ">= 100"
    source = render_pytest(session, session.resolved, shop)
    broken = source.replace(">= 100", "> 100")
    assert broken != source
    path = tmp_path / "test_regress.py"
    path.write_text(broken)
    assert run_pytest(path).returncode == 1


def test_emitted_file_is_standalone(engine, shop):
    session = Session.start(engine, FOUR)
    settle(session, 0)
    source = render_pytest(session, session.resolved, shop)
    assert "import sqlite3" in source and "sqlproof" not in source.split('"""', 2)[2]
