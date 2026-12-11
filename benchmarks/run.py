"""Run the benchmark: correctness vs ground truth, search cost and question cost.

python benchmarks/run.py            # prints the markdown tables used in the README
"""

from __future__ import annotations

import statistics
import sys
import time

from cases import CASES, Case

from sqlproof.engine import Engine, Query
from sqlproof.schema import Schema
from sqlproof.session import Session
from sqlproof.synth import search


def run_case(case: Case, seed: int = 0) -> dict[str, object]:
    schema = Schema.from_ddl(case.schema)
    queries = [Query(q) for q in case.queries]
    started = time.perf_counter()
    session = Session.start(Engine(schema), queries, seed=seed)
    found = {frozenset(c) for c in session.classes}
    questions, rows = 0, []
    # Oracle user: always picks the option containing the intended query.
    while (q := session.question()) is not None:
        questions += 1
        rows.append(q.db.size)
        pick = next(
            i
            for i, o in enumerate(q.options)
            if case.intended in [m for c in o.classes for m in session.classes[c]]
        )
        session.answer(pick)
    elapsed = time.perf_counter() - started
    reached = True
    if session.resolved is not None:
        members = session.classes[session.alive[0]]
        reached = case.intended in members
    return {
        "name": case.name,
        "candidates": len(queries),
        "expected": len(case.classes),
        "found": len(found),
        "correct": found == set(case.classes),
        "tries": session.result.tries,
        "ms": elapsed * 1000,
        "questions": questions,
        "max_rows": max(rows, default=0),
        "reached_intended": reached,
    }


def table_one() -> list[dict[str, object]]:
    print(
        "| case | candidates | true behaviours | found | tries | time | questions | largest counterexample |"
    )
    print("|---|---:|---:|---:|---:|---:|---:|---:|")
    results = []
    for case in CASES:
        r = run_case(case)
        results.append(r)
        mark = "" if r["correct"] else " ✗"
        print(
            f"| {r['name']} | {r['candidates']} | {r['expected']} | {r['found']}{mark} | {r['tries']} "
            f"| {r['ms']:.0f} ms | {r['questions']} | {r['max_rows']} rows |"
        )
    return results


NEEDLES = [
    ("`total > 100` vs `>= 100`", CASES[0]),
    (
        "`status = 'shipped'` vs `LIKE 'ship%'`",
        next(c for c in CASES if c.name == "exact value vs prefix match"),
    ),
]


def ablation(trials: int = 25, budget: int = 400) -> None:
    print("\n| needle | search | found in budget | median tries when found |")
    print("|---|---|---:|---:|")
    for label, case in NEEDLES:
        schema = Schema.from_ddl(case.schema)
        queries = [Query(q) for q in case.queries]
        for guided in (False, True):
            hits, tries = 0, []
            for seed in range(trials):
                r = search(Engine(schema), queries, tries=budget, seed=seed, guided=guided, time_limit=60)
                if r.complete:
                    hits += 1
                    tries.append(r.tries)
            median = f"{statistics.median(tries):.0f}" if tries else "-"
            name = "seeded + guided" if guided else "plain random"
            print(f"| {label} | {name} | {hits}/{trials} | {median} |")


if __name__ == "__main__":
    print(f"Python {sys.version.split()[0]}\n")
    results = table_one()
    wrong = [r["name"] for r in results if not r["correct"]]
    print(f"\n{len(results) - len(wrong)}/{len(results)} cases classified exactly as the ground truth")
    asked = [r for r in results if r["questions"]]
    print(
        f"{sum(bool(r['reached_intended']) for r in asked)}/{len(asked)} ambiguous cases ended on the intended query"
    )
    false_pos = [r for r in results if r["expected"] == 1 and r["found"] > 1]
    print(
        f"{len(false_pos)} false positives across {sum(r['expected'] == 1 for r in results)} truly equivalent pairs"
    )
    ablation()
