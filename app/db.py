"""SQLite persistence layer for CodeArena.

Stdlib sqlite3 only — no ORM dependency, one file database that is trivial
to back up and inspect. Path is controlled by CODEARENA_DB_PATH so tests can
point at a throwaway database.
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "codearena.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'student' CHECK (role IN ('admin', 'student')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS problems (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE COLLATE NOCASE,
    title TEXT NOT NULL,
    statement TEXT NOT NULL,
    input_format TEXT NOT NULL DEFAULT '',
    output_format TEXT NOT NULL DEFAULT '',
    constraints_json TEXT NOT NULL DEFAULT '[]',
    examples_json TEXT NOT NULL DEFAULT '[]',
    difficulty TEXT NOT NULL DEFAULT 'Easy'
        CHECK (difficulty IN ('Easy', 'Medium', 'Hard')),
    tags_json TEXT NOT NULL DEFAULT '[]',
    starter_code_json TEXT NOT NULL DEFAULT '{}',
    time_limit_ms INTEGER NOT NULL DEFAULT 2000,
    is_published INTEGER NOT NULL DEFAULT 1,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS test_cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    problem_id INTEGER NOT NULL REFERENCES problems(id) ON DELETE CASCADE,
    input TEXT NOT NULL DEFAULT '',
    expected_output TEXT NOT NULL DEFAULT '',
    is_visible INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    problem_id INTEGER NOT NULL REFERENCES problems(id) ON DELETE CASCADE,
    language TEXT NOT NULL,
    code TEXT NOT NULL,
    verdict TEXT NOT NULL,
    passed INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    runtime_ms INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'web',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_test_cases_problem ON test_cases(problem_id, sort_order);
CREATE INDEX IF NOT EXISTS idx_submissions_user ON submissions(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_submissions_problem ON submissions(problem_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
"""


def db_path() -> Path:
    raw = os.environ.get("CODEARENA_DB_PATH")
    return Path(raw) if raw else DEFAULT_DB_PATH


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = db_path()
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def loads(raw: str | None, fallback: Any) -> Any:
    try:
        value = json.loads(raw or "")
        return value if isinstance(value, type(fallback)) else fallback
    except (ValueError, TypeError):
        return fallback


def problem_from_row(row: sqlite3.Row, tests: list[sqlite3.Row] | None = None,
                     include_hidden: bool = False) -> dict[str, Any]:
    """Serialize a problem row. Hidden tests are only included when
    include_hidden=True (admin views and the judge itself)."""
    visible, hidden = [], []
    for t in tests or []:
        item = {"id": t["id"], "input": t["input"], "output": t["expected_output"],
                "is_visible": bool(t["is_visible"])}
        (visible if t["is_visible"] else hidden).append(item)
    problem = {
        "id": row["id"],
        "slug": row["slug"],
        "title": row["title"],
        "statement": row["statement"],
        "input_format": row["input_format"],
        "output_format": row["output_format"],
        "constraints": loads(row["constraints_json"], []),
        "examples": loads(row["examples_json"], []),
        "difficulty": row["difficulty"],
        "tags": loads(row["tags_json"], []),
        "starter_code": loads(row["starter_code_json"], {}),
        "time_limit_ms": row["time_limit_ms"],
        "is_published": bool(row["is_published"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "visible_tests": visible,
        "test_count": len(visible) + len(hidden),
        "visible_test_count": len(visible),
        "hidden_test_count": len(hidden),
    }
    if include_hidden:
        problem["hidden_tests"] = hidden
        problem["test_cases"] = visible + hidden
    return problem


def get_problem_row(conn: sqlite3.Connection, slug: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM problems WHERE slug = ?", (slug,)).fetchone()


def get_tests(conn: sqlite3.Connection, problem_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM test_cases WHERE problem_id = ? "
        "ORDER BY is_visible DESC, sort_order, id", (problem_id,)).fetchall()


def public_user(row: sqlite3.Row | dict) -> dict[str, Any]:
    data = dict(row)
    return {
        "id": data["id"],
        "username": data["username"],
        "email": data["email"],
        "display_name": data.get("display_name") or data["username"],
        "role": data["role"],
        "created_at": data.get("created_at"),
    }
