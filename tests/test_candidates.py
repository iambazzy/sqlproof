from __future__ import annotations

from dataclasses import dataclass

import pytest

from sqlproof import SqlProofError
from sqlproof.candidates import parse_reply, propose


@dataclass
class FakeModel:
    reply: str
    name: str = "fake"

    def complete(self, system: str, user: str) -> str:
        self.seen = (system, user)
        return self.reply


FENCED = """```json
{"queries": [
  "SELECT id FROM orders WHERE total > 100;",
  "SELECT id FROM orders WHERE total >= 100",
  "SELECT id FROM orders WHERE total > 100",
  "SELECT nope FROM orders",
  "   "
]}
```"""


def test_parses_fenced_json():
    assert len(parse_reply(FENCED)) == 4  # blanks are ignored here, validity is checked later


def test_invalid_and_duplicate_candidates_are_dropped(shop):
    queries, notes = propose("big orders", shop, FakeModel(FENCED))
    assert [q.sql for q in queries] == [
        "SELECT id FROM orders WHERE total > 100",
        "SELECT id FROM orders WHERE total >= 100",
    ]
    assert len(notes) == 1 and "does not run" in notes[0]


def test_prompt_carries_the_schema_and_the_question(shop):
    model = FakeModel('{"queries": []}')
    propose("who are our best customers?", shop, model)
    assert "CREATE TABLE orders" in model.seen[1] and "best customers" in model.seen[1]


@pytest.mark.parametrize("reply", ["no json here", '{"oops": 1}', "{broken"])
def test_garbage_replies_raise(reply):
    with pytest.raises(SqlProofError):
        parse_reply(reply)
