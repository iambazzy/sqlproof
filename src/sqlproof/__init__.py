"""sqlproof: when SQL candidates disagree, show the smallest database that proves it."""

from __future__ import annotations

__version__ = "0.1.0"

from .api import Report, compare, resolve
from .database import Database
from .engine import Engine, Query
from .errors import QueryError, SchemaError, SqlProofError
from .schema import Schema
from .session import Session

__all__ = [
    "Database",
    "Engine",
    "Query",
    "QueryError",
    "Report",
    "Schema",
    "SchemaError",
    "Session",
    "SqlProofError",
    "__version__",
    "compare",
    "resolve",
]
