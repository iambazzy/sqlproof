"""Command-line interface.

sqlproof check   schema.sql a.sql b.sql   are these queries equivalent? (exit 1 if not)
sqlproof resolve schema.sql a.sql b.sql   settle which one you meant, one question at a time
sqlproof ask "question" --schema s.sql    let a model propose readings, then settle them
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

import sqlglot
from rich.console import Console
from rich.text import Text

from . import __version__
from .candidates import propose
from .engine import Engine, Query
from .errors import SqlProofError
from .export import render_pytest
from .llm import from_env
from .schema import Schema
from .session import Question, Session

console = Console(highlight=False)
err = Console(stderr=True, highlight=False)

EXIT_EQUIVALENT, EXIT_DIFFERENT, EXIT_ERROR, EXIT_NEEDS_ANSWER = 0, 1, 2, 3


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--dialect", help="SQL dialect of the queries/schema (default: SQLite)")
    p.add_argument("--tries", type=int, default=3000, help="databases to try (default: 3000)")
    p.add_argument("--seed", type=int, default=0, help="random seed (default: 0; runs are reproducible)")
    p.add_argument("--time-limit", type=float, default=20.0, help="seconds to search (default: 20)")
    p.add_argument(
        "--strict-order", action="store_true", help="row order counts (needs ORDER BY on every query)"
    )
    p.add_argument("--json", action="store_true", help="machine-readable output")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sqlproof",
        description="When several SQL queries could answer a question, find the tiny database "
        "that proves they differ, and ask which result is right.",
    )
    parser.add_argument("--version", action="version", version=f"sqlproof {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="compare queries; exit 1 if any two differ")
    c.add_argument("schema", help="schema file (.sql DDL or a .db/.sqlite file)")
    c.add_argument("queries", nargs="+", help="query files (several statements allowed) or inline SELECTs")
    _common(c)

    r = sub.add_parser("resolve", help="interactively choose between differing queries")
    r.add_argument("schema")
    r.add_argument("queries", nargs="+")
    r.add_argument("--answer", metavar="A,B,...", help="answer questions non-interactively, in order")
    r.add_argument(
        "--emit-test", metavar="FILE", help="write a standalone pytest file with the confirmed behaviour"
    )
    _common(r)

    a = sub.add_parser("ask", help="generate candidate readings with a model, then resolve")
    a.add_argument("question")
    a.add_argument("--schema", required=True)
    a.add_argument("-n", type=int, default=6, help="how many readings to request (default: 6)")
    a.add_argument("--answer", metavar="A,B,...")
    a.add_argument("--emit-test", metavar="FILE")
    _common(a)
    return parser


def load_queries(sources: Sequence[str], dialect: str | None) -> list[Query]:
    """Files may hold several statements; anything that is not a file is inline SQL."""
    texts: list[str] = []
    for source in sources:
        path = Path(source)
        texts.append(path.read_text(encoding="utf-8") if path.is_file() else source)
    queries: list[Query] = []
    for text in texts:
        try:
            statements = [s for s in sqlglot.parse(text, read=dialect) if s is not None]
        except sqlglot.errors.ParseError as exc:
            raise SqlProofError(f"could not parse SQL: {exc}") from exc
        queries += [Query(s.sql(dialect=dialect, comments=False), dialect) for s in statements]
    if len(queries) < 2:
        raise SqlProofError(
            "need at least two queries to compare",
            ["pass several files, or one file with several statements"],
        )
    return queries


def _session(args: argparse.Namespace, queries: list[Query]) -> Session:
    schema = Schema.from_file(args.schema, args.dialect)
    engine = Engine(schema, strict_order=args.strict_order)
    return Session.start(engine, queries, tries=args.tries, seed=args.seed, time_limit=args.time_limit)


def cmd_check(args: argparse.Namespace) -> int:
    from .render.terminal import render_matrix, render_search

    session = _session(args, load_queries(args.queries, args.dialect))
    if args.json:
        console.print_json(json.dumps(_check_json(session)))
    else:
        render_search(session, console, detail=True)
        if session.ambiguous and len(session.queries) <= 8:
            console.print()
            render_matrix(session, console)
        if session.ambiguous:
            console.print(
                Text(
                    "\n  next: sqlproof resolve <schema> <queries...>  to settle which one you meant",
                    style="dim",
                )
            )
    return EXIT_DIFFERENT if session.ambiguous else EXIT_EQUIVALENT


def _check_json(session: Session) -> dict[str, object]:
    return {
        "equivalent": not session.ambiguous,
        "candidates": len(session.queries),
        "behaviours": [[i + 1 for i in members] for members in session.classes],
        "databases_tried": session.result.tries,
        "separating_pairs": sorted([i + 1, j + 1] for i, j in session.result.separated),
    }


def _run_session(args: argparse.Namespace, session: Session) -> int:
    from .render.terminal import render_question, render_resolved, render_search

    scripted = [a.strip() for a in args.answer.split(",")] if args.answer else []
    if not args.json:
        render_search(session, console, detail=False)
    if not session.ambiguous:
        if args.json:
            console.print_json(json.dumps({"resolved": session.queries[0].sql, "questions": 0}))
        return EXIT_EQUIVALENT

    number = 0
    while (question := session.question()) is not None:
        number += 1
        if not args.json:
            console.print()
            render_question(session, question, number, console)
        if scripted:
            choice = scripted.pop(0)
            if not args.json:
                console.print(Text(f"\n  answer: {choice.upper()}", style="bold"))
        elif sys.stdin.isatty() and not args.json:
            choice = _ask_interactively(question)
            if choice is None:
                return EXIT_NEEDS_ANSWER
        else:
            if args.json:
                console.print_json(json.dumps(_question_json(session, question)))
            else:
                console.print(Text("\n  (no answer given: pass --answer, or run in a terminal)", style="dim"))
            return EXIT_NEEDS_ANSWER
        session.answer(choice)

    chosen = session.resolved
    assert chosen is not None
    test_path = None
    if args.emit_test:
        Path(args.emit_test).write_text(
            render_pytest(session, chosen, session.engine.schema), encoding="utf-8"
        )
        test_path = args.emit_test
    if args.json:
        console.print_json(json.dumps({"resolved": chosen.sql, "questions": number, "test": test_path}))
    else:
        render_resolved(session, console, test_path=test_path)
    return EXIT_EQUIVALENT


def _ask_interactively(question: Question) -> str | None:
    labels = [o.label for o in question.options]
    while True:
        raw = console.input(
            Text(f"\n  Which result is right? [{'/'.join(labels)}, q to quit] ", style="bold")
        ).strip()
        if raw.lower() in {"q", "quit", "exit"}:
            return None
        if raw.upper() in labels:
            return raw.upper()


def _question_json(session: Session, q: Question) -> dict[str, object]:
    return {
        "question": q.prompt,
        "database": q.db.to_dict(),
        "options": [
            {
                "label": o.label,
                "rows": [list(r) for r in o.result.rows],
                "queries": [qq.sql for qq in session.queries_for(o)],
            }
            for o in q.options
        ],
    }


def cmd_resolve(args: argparse.Namespace) -> int:
    return _run_session(args, _session(args, load_queries(args.queries, args.dialect)))


def cmd_ask(args: argparse.Namespace) -> int:
    model = from_env()
    if model is None:
        raise SqlProofError(
            "no model configured",
            [
                "export SQLPROOF_MODEL=<name> (and SQLPROOF_BASE_URL / SQLPROOF_API_KEY if needed)",
                "or skip the model: write the candidate queries yourself and use `sqlproof resolve`",
            ],
        )
    schema = Schema.from_file(args.schema, args.dialect)
    queries, notes = propose(args.question, schema, model, n=args.n, dialect=args.dialect)
    for note in notes:
        err.print(Text(f"note: {note}", style="yellow"))
    if len(queries) < 2:
        raise SqlProofError("the model produced fewer than two usable, different queries")
    session = Session.start(
        Engine(schema, strict_order=args.strict_order),
        queries,
        tries=args.tries,
        seed=args.seed,
        time_limit=args.time_limit,
    )
    return _run_session(args, session)


COMMANDS = {"check": cmd_check, "resolve": cmd_resolve, "ask": cmd_ask}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except SqlProofError as exc:
        err.print(Text.assemble(("error ", "bold red"), str(exc)))
        for hint in exc.hints:
            err.print(Text(f"  hint: {hint}", style="dim"))
        return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
