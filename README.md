<p align="center">
  <img src="docs/assets/banner.png" alt="sqlproof: two queries, one tiny database that tells them apart" width="100%">
</p>

<p align="center">
  <a href="https://github.com/iambazzy/sqlproof/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/iambazzy/sqlproof/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python" src="https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-2f6bff">
  <img alt="Dependencies" src="https://img.shields.io/badge/runtime%20deps-2%20(sqlglot%2C%20rich)-1f4fd8">
  <img alt="Typed" src="https://img.shields.io/badge/mypy-strict-6ea8ff">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-c6f432">
</p>

<p align="center">
  <b>Two SQL queries can both look right and still answer different questions.</b><br>
  <code>sqlproof</code> finds the smallest database where they disagree, shows you both results,<br>
  and asks one plain-English question. You never have to read the SQL.
</p>

---

<p align="center">
  <img src="docs/assets/demo.svg" alt="sqlproof settling four candidate queries in two questions" width="92%">
</p>

"Which customers spent over 100?" has at least four reasonable SQL answers, and all four run without errors. `sqlproof` generated 45 databases in 13 ms and found that they behave as four different programs. It then asked two questions, **is exactly 100 included?** and **per order or per customer total?**, each with a 2-row database as evidence. When you answer, it hands you the one query that matches your intent.

## Why this exists

Text-to-SQL, whether written by a person or a model, fails in a particular way. The query is valid, it runs, it returns plausible rows, and it is subtly wrong: a `>` where `>=` was meant, an inner join that drops customers with no orders, a `NOT IN` that silently returns nothing because one value is `NULL`. Reading the SQL does not catch these. Looking at output does not catch them either, because you cannot see what is missing.

`sqlproof` treats it as a testing problem instead. Several candidate queries are the "implementations". It searches for inputs on which they differ, shrinks each to a handful of rows, and puts the difference in front of you as data.

| | eyeball the SQL | run it on prod data | ask an LLM to double-check | **sqlproof** |
|---|:---:|:---:|:---:|:---:|
| Catches boundary and NULL bugs | if you are careful | only if the data has them | guess | **✓ it builds the data** |
| Works without a database to hand | ✓ | ✗ | ✓ | **✓** |
| Shows evidence, not opinion | ✗ | partial | ✗ | **✓ (a real counterexample)** |
| Counterexample is small enough to read | n/a | ✗ (thousands of rows) | n/a | **✓ (1-3 rows)** |
| Asks you the *minimum* number of questions | ✗ | ✗ | ✗ | **✓ (about log₂ n)** |
| Leaves a regression test behind | ✗ | ✗ | ✗ | **✓** |

## How it works

```mermaid
flowchart LR
    S[schema.sql] --> G
    Q[candidate queries] --> G
    G["generate databases<br/>seeded from the queries' own constants"] --> M["mutate and hill-climb<br/>toward disagreement"]
    M --> W[witness bank]
    W --> C["behaviour classes<br/>(same results everywhere = same class)"]
    C --> P["planner: pick the database<br/>that splits the classes most evenly"]
    P --> SH["shrink to a minimal<br/>database"]
    SH --> A["ask one question,<br/>discard the losing classes"]
    A -->|still ambiguous| P
    A -->|one class left| T["the query you meant<br/>+ a pytest file"]
```

1. **Seed from the queries.** Bugs live at the values the queries mention. Every constant is collected along with its neighbours (`100` gives 99, 100, 101; `'shipped'` gives near misses), then `NULL`, empty and duplicate values are mixed in. Random data alone almost never lands on `total = 100`.
2. **Search and mutate.** Each generated database is run through every candidate in SQLite. Databases that separate more candidates are kept and mutated further.
3. **Group by behaviour.** Candidates with identical results on the whole witness bank form one class. Equivalent rewrites collapse, so you are never asked to choose between two queries that always agree.
4. **Plan.** Among the witnesses, pick the one that splits the remaining classes most evenly. This is minimax, so *n* candidates need about log₂ *n* questions.
5. **Shrink.** Delta-debugging removes rows (with foreign-key cascade), merges parents, simplifies cell values and renumbers keys, until every remaining row matters. Counterexamples come out at 1 to 3 rows.
6. **Explain.** A rule engine over the SQL ASTs turns the difference into a question a non-engineer can answer, such as "if the excluded list contains an empty value, should rows still be returned?". Wording is deterministic; there is no model in this loop.

<p align="center">
  <img src="docs/assets/null-trap.svg" alt="sqlproof catching the NOT IN versus NOT EXISTS NULL trap" width="92%">
</p>

That one-row database is the whole bug report. `NOT IN` returns nothing as soon as the subquery yields a `NULL`, and `NOT EXISTS` does not. Most people have been bitten by this once and then forgotten it.

## Install and use

```bash
git clone https://github.com/iambazzy/sqlproof.git && cd sqlproof
pip install .             # Python 3.11+, two dependencies: sqlglot and rich
# or, without cloning:  pip install git+https://github.com/iambazzy/sqlproof
```

```bash
# Are these queries the same? Exit code 1 if any two differ, so it works in CI.
sqlproof check examples/shop/schema.sql examples/shop/big_spenders.sql

# Settle it interactively, or script the answers.
sqlproof resolve examples/shop/schema.sql examples/shop/big_spenders.sql
sqlproof resolve schema.sql candidates.sql --answer B,A --emit-test test_intent.py

# Let a model propose the candidates, then settle them with evidence.
export SQLPROOF_MODEL=<model> SQLPROOF_BASE_URL=<openai-compatible-url> SQLPROOF_API_KEY=<key>
sqlproof ask "which customers spent over 100?" --schema schema.sql
```

<p align="center">
  <img src="docs/assets/check.svg" alt="sqlproof check output" width="92%">
</p>

Schemas can be `.sql` DDL or an existing `.db` file. Other dialects are transpiled (`--dialect postgres`). Every command supports `--json`, and `--seed` makes runs reproducible.

| exit code | meaning |
|---:|---|
| 0 | all candidates behave the same, or the ambiguity was resolved |
| 1 | `check` found two candidates that differ |
| 2 | bad input: unparseable query, unknown column, invalid schema |
| 3 | `resolve` needs an answer and none was given (non-interactive) |

### As a library

```python
import sqlproof

report = sqlproof.compare(
    open("schema.sql").read(),
    [
        "SELECT id FROM orders WHERE total > 100",
        "SELECT id FROM orders WHERE total >= 100",
    ],
)
report.equivalent  # False
report.counterexample().to_dict()  # {'orders': [{'id': 1, 'total': 100, ...}]}
report.differences()[0].question  # "Should a row where `total` is exactly 100 be included?"
```

### Keep the answer: a regression test

Resolving writes a standalone pytest file. It needs only `sqlite3` and `pytest`, not `sqlproof`. Each case is a small database on which the readings disagreed, paired with the answer you confirmed. Change the query later and the test tells you which question you just answered differently.

```text
$ pytest -q test_intent.py
..                                                                       [100%]
```

## Results

The benchmark in [`benchmarks/`](benchmarks) has 20 cases with known ground truth: 14 genuinely different query pairs (boundaries, joins, `DISTINCT`, `NULL` traps, `LIMIT`, aggregation level and others) and 6 pairs that are truly equivalent. It also runs a four-way ambiguity. Regenerate it with `cd benchmarks && python run.py`.

| | |
|---|---|
| Cases classified exactly as ground truth | **20 / 20** |
| Ambiguous cases that ended on the intended query (simulated user) | **14 / 14** |
| False positives on truly equivalent pairs (3000 databases each) | **0 / 6** |
| Typical time to a counterexample | 1 to 3 databases, under 15 ms |
| Four-way ambiguity | 29 databases, 15 ms, 3 questions, counterexamples of at most 3 rows |

The seeding and guidance matter. Two needles that plain random generation cannot find in 400 tries, over 25 seeds:

| needle | plain random | seeded + guided | median tries |
|---|---:|---:|---:|
| `total > 100` vs `total >= 100` | 0 / 25 | **25 / 25** | 1 |
| `status = 'shipped'` vs `status LIKE 'ship%'` | 0 / 25 | **25 / 25** | 1 |

## Project layout

```text
src/sqlproof/
├── schema.py        DDL or .db file -> typed Schema (columns, keys, nullability)
├── database.py      Database value type, FK-aware row removal, in-memory SQLite loading
├── engine.py        Query parsing/transpiling, bounded execution, multiset comparison
├── synth/
│   ├── seeds.py     constants and neighbours harvested from the queries
│   ├── generator.py FK-valid random databases and mutations
│   ├── search.py    guided search, witness bank, behaviour classes
│   └── shrink.py    delta-debugging: rows, parents, cells, keys
├── explain/
│   └── differences.py   AST rules: difference -> plain-English question
├── plan.py          minimax question planner
├── session.py       the question/answer state machine
├── export.py        standalone pytest regression files
├── candidates.py    optional: model-proposed candidates (validated before use)
├── llm.py           stdlib OpenAI-compatible client
├── render/terminal.py   rich output
├── api.py           compare() / resolve()
└── cli.py           check / resolve / ask
```

Each stage is a separate module with a small interface, and the pipeline is covered by 89 tests: unit tests per stage, property-style checks (foreign keys always hold, equivalent queries are never separated across seeds, shrinking keeps the property), CLI exit codes, and an end-to-end test that runs the emitted pytest file and confirms it fails when the query is changed. Lint and `mypy --strict` run in CI on Python 3.11, 3.12 and 3.13.

## Limitations

Stated plainly, because they bound what the tool can claim.

- **Equivalence is empirical.** When no database separates two queries after thousands of tries, `sqlproof` reports them equivalent. That is strong evidence, not a proof. A difference that needs a very specific combination of values can be missed. Constant seeding makes the usual ones easy to hit, and `--tries` raises the budget.
- **SQLite semantics.** Queries run on SQLite, with other dialects transpiled. Behaviour that differs between engines (collation, integer division, date functions) is judged by SQLite's rules.
- **Bag comparison by default.** Row order is ignored unless you pass `--strict-order`, because most questions do not define one. `LIMIT` without `ORDER BY` is therefore flagged as ambiguity, not compared by tie order.
- **Read-only `SELECT` queries.** No DML, no stored procedures.
- **Questions come from rules.** Common ambiguity patterns get a tailored question. An unrecognised difference falls back to showing the two results and a textual diff, so you still get the evidence, only less polished wording.

## Roadmap

- An SMT-backed search for the cases random search finds hard (equality chains across joins)
- More question rules: window functions, `CASE`, date arithmetic
- A database-connection mode that checks candidates against a sample of real rows
- A `pytest` plugin that re-checks stored intent files in CI

## License

MIT. See [LICENSE](LICENSE).
