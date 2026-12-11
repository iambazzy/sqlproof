"""Candidate generation: ask a model for several *different* readings of a question.

The model's job is only to be diverse. Whether two readings actually differ is
decided by running them, and which one is right is decided by the person, so
a wrong or redundant query costs nothing worse than one extra question.
"""

from __future__ import annotations

import json
import re

from .engine import Engine, Query
from .errors import QueryError, SqlProofError
from .llm import ChatModel
from .schema import Schema

SYSTEM = """\
You translate a business question into SQL for SQLite. Natural language is \
ambiguous, so you return SEVERAL different, plausible readings, each as a \
complete SELECT query.

Rules:
- Return ONLY a JSON object: {"queries": ["SELECT ...", "SELECT ..."]}.
- Each query must behave differently on some data, not just be formatted \
differently. Vary the things analysts genuinely disagree on: inclusive vs \
exclusive bounds, NULL handling, duplicates (DISTINCT), joins that keep or \
drop rows with no match, which column is counted or grouped, NOT IN vs NOT EXISTS.
- Use only tables and columns that exist in the schema.
- No comments, no explanations, no markdown.
"""


def build_prompt(question: str, schema: Schema, n: int) -> str:
    return f"Schema:\n{schema.ddl.strip()}\n\nQuestion: {question}\n\nReturn {n} different readings."


def parse_reply(reply: str) -> list[str]:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", reply.strip(), flags=re.IGNORECASE)
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        raise SqlProofError("the model did not return JSON", [reply[:200]])
    try:
        data = json.loads(match.group(0))
        queries = data["queries"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise SqlProofError("the model returned malformed JSON") from exc
    return [q for q in queries if isinstance(q, str) and q.strip()]


def propose(
    question: str, schema: Schema, model: ChatModel, *, n: int = 6, dialect: str | None = None
) -> tuple[list[Query], list[str]]:
    """Candidate queries (validated and de-duplicated) and notes about any that were dropped."""
    engine = Engine(schema)
    notes: list[str] = []
    seen: set[str] = set()
    queries: list[Query] = []
    for sql in parse_reply(model.complete(SYSTEM, build_prompt(question, schema, n))):
        query = Query(sql.rstrip(";"), dialect)
        try:
            engine.check(query)
        except QueryError as exc:
            notes.append(f"dropped a candidate that does not run on this schema: {exc}")
            continue
        if query.sqlite in seen:
            continue
        seen.add(query.sqlite)
        queries.append(query)
    return queries, notes
