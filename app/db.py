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

-- v4 platform layer -------------------------------------------------------
CREATE TABLE IF NOT EXISTS editorials (
    problem_id INTEGER PRIMARY KEY REFERENCES problems(id) ON DELETE CASCADE,
    approach TEXT NOT NULL DEFAULT '',
    complexity TEXT NOT NULL DEFAULT '',
    reference_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS hints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    problem_id INTEGER NOT NULL REFERENCES problems(id) ON DELETE CASCADE,
    sort_order INTEGER NOT NULL DEFAULT 0,
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hint_unlocks (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    hint_id INTEGER NOT NULL REFERENCES hints(id) ON DELETE CASCADE,
    unlocked_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, hint_id)
);
CREATE TABLE IF NOT EXISTS discussion_posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    problem_id INTEGER NOT NULL REFERENCES problems(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    parent_id INTEGER REFERENCES discussion_posts(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS discussion_votes (
    post_id INTEGER NOT NULL REFERENCES discussion_posts(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (post_id, user_id)
);
CREATE TABLE IF NOT EXISTS contests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE COLLATE NOCASE,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    starts_at TEXT NOT NULL,          -- UTC ISO 'YYYY-MM-DD HH:MM:SS'
    ends_at TEXT NOT NULL,
    penalty_minutes INTEGER NOT NULL DEFAULT 10,
    freeze_minutes INTEGER NOT NULL DEFAULT 0,  -- leaderboard frozen last N min
    is_published INTEGER NOT NULL DEFAULT 1,
    rated_finalized INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS contest_problems (
    contest_id INTEGER NOT NULL REFERENCES contests(id) ON DELETE CASCADE,
    problem_id INTEGER NOT NULL REFERENCES problems(id) ON DELETE CASCADE,
    points INTEGER NOT NULL DEFAULT 100,
    sort_order INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (contest_id, problem_id)
);
CREATE TABLE IF NOT EXISTS contest_participants (
    contest_id INTEGER NOT NULL REFERENCES contests(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    joined_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (contest_id, user_id)
);
CREATE TABLE IF NOT EXISTS study_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE COLLATE NOCASE,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    days INTEGER NOT NULL DEFAULT 30
);
CREATE TABLE IF NOT EXISTS study_plan_items (
    plan_id INTEGER NOT NULL REFERENCES study_plans(id) ON DELETE CASCADE,
    problem_id INTEGER NOT NULL REFERENCES problems(id) ON DELETE CASCADE,
    day INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (plan_id, problem_id)
);
CREATE TABLE IF NOT EXISTS similarity_flags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contest_id INTEGER REFERENCES contests(id) ON DELETE CASCADE,
    submission_a INTEGER NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    submission_b INTEGER NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    similarity REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (submission_a, submission_b)
);
CREATE TABLE IF NOT EXISTS rating_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    contest_id INTEGER REFERENCES contests(id) ON DELETE SET NULL,
    old_rating INTEGER NOT NULL,
    new_rating INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Contest proctoring -----------------------------------------------------
-- Per-contest config lives on contests (columns added via _MIGRATIONS
-- below, so pre-existing databases upgrade in place; v5 forces every
-- contest proctored (see init_db normalisation)). Events are the audit timeline; sessions
-- hold consent + lock state, one row per (contest, student).
CREATE TABLE IF NOT EXISTS proctor_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contest_id INTEGER NOT NULL REFERENCES contests(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    severity TEXT NOT NULL DEFAULT 'info'
        CHECK (severity IN ('info', 'warning')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS proctor_sessions (
    contest_id INTEGER NOT NULL REFERENCES contests(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    consented_at TEXT,               -- NULL until consent is recorded
    precheck_json TEXT NOT NULL DEFAULT '{}',
    locked INTEGER NOT NULL DEFAULT 0,
    locked_at TEXT,
    PRIMARY KEY (contest_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_test_cases_problem ON test_cases(problem_id, sort_order);
CREATE INDEX IF NOT EXISTS idx_submissions_user ON submissions(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_submissions_problem ON submissions(problem_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_proctor_events_contest_user
    ON proctor_events(contest_id, user_id, created_at);
CREATE TABLE IF NOT EXISTS proctor_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contest_id INTEGER NOT NULL REFERENCES contests(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'message',
    body TEXT NOT NULL,
    seen_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- v6 practice layer -------------------------------------------------------
-- 1v1 battles: host creates (waiting), guest joins by code (active,
-- started_at/ends_at set), first Accepted submission wins; on expiry
-- the higher passed-count wins, equal counts are a draw (winner_id
-- NULL). battle_players.passed is a count only — hidden test data
-- never leaves the server. Times are UTC 'YYYY-MM-DD HH:MM:SS'.
CREATE TABLE IF NOT EXISTS battles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    problem_id INTEGER NOT NULL REFERENCES problems(id) ON DELETE CASCADE,
    host_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    guest_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'waiting'
        CHECK (status IN ('waiting', 'active', 'finished')),
    duration_sec INTEGER NOT NULL DEFAULT 600,
    started_at TEXT,
    ends_at TEXT,
    winner_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS battle_players (
    battle_id INTEGER NOT NULL REFERENCES battles(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    passed INTEGER NOT NULL DEFAULT 0,
    verdict TEXT NOT NULL DEFAULT '',
    submissions INTEGER NOT NULL DEFAULT 0,
    finished_at TEXT,
    PRIMARY KEY (battle_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_battles_code ON battles(code);
CREATE INDEX IF NOT EXISTS idx_battle_players_user ON battle_players(user_id);

-- v7 crazy modes ----------------------------------------------------------
-- Ghost race recordings: progress events [{t_ms, passed}] per run; replayed
-- as the ghost timeline. Counts only, never test data or code of others.
CREATE TABLE IF NOT EXISTS ghost_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    problem_id INTEGER NOT NULL REFERENCES problems(id) ON DELETE CASCADE,
    events_json TEXT NOT NULL DEFAULT '[]',
    duration_ms INTEGER NOT NULL DEFAULT 0,
    accepted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_ghost_runs ON ghost_runs(problem_id, accepted, duration_ms);
-- Generic score ledger for crazy modes (bug hunt, golf, interview, ...).
CREATE TABLE IF NOT EXISTS crazy_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    mode TEXT NOT NULL,
    challenge TEXT NOT NULL DEFAULT '',
    score REAL NOT NULL DEFAULT 0,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_crazy_scores ON crazy_scores(user_id, mode, created_at DESC);
-- Verified skill certificates (proctored contest pass, QR verify page).
CREATE TABLE IF NOT EXISTS certificates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    contest_id INTEGER REFERENCES contests(id) ON DELETE SET NULL,
    contest_title TEXT NOT NULL DEFAULT '',
    integrity_score REAL NOT NULL DEFAULT 0,
    solved INTEGER NOT NULL DEFAULT 0,
    payload_hash TEXT NOT NULL,
    issued_at TEXT NOT NULL DEFAULT (datetime('now'))
);
-- Classroom live mode: teacher room + student members with live progress.
CREATE TABLE IF NOT EXISTS classrooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT 'Classroom',
    problem_id INTEGER REFERENCES problems(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'live' CHECK (status IN ('live','ended')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS classroom_members (
    classroom_id INTEGER NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    passed INTEGER NOT NULL DEFAULT 0,
    verdict TEXT NOT NULL DEFAULT '',
    submissions INTEGER NOT NULL DEFAULT 0,
    last_activity_at TEXT NOT NULL DEFAULT (datetime('now')),
    joined_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (classroom_id, user_id)
);
-- Tournament: 8-player knockout bracket over battle-style judging.
CREATE TABLE IF NOT EXISTS tournaments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    host_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT 'Arena Cup',
    status TEXT NOT NULL DEFAULT 'waiting'
        CHECK (status IN ('waiting','active','finished')),
    champion_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS tournament_players (
    tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    seed INTEGER NOT NULL DEFAULT 0,
    eliminated INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (tournament_id, user_id)
);
CREATE TABLE IF NOT EXISTS tournament_matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
    round INTEGER NOT NULL DEFAULT 1,
    slot INTEGER NOT NULL DEFAULT 0,
    problem_id INTEGER REFERENCES problems(id) ON DELETE SET NULL,
    player_a INTEGER REFERENCES users(id) ON DELETE SET NULL,
    player_b INTEGER REFERENCES users(id) ON DELETE SET NULL,
    winner_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    passed_a INTEGER NOT NULL DEFAULT 0,
    passed_b INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'waiting'
        CHECK (status IN ('waiting','active','finished')),
    UNIQUE (tournament_id, round, slot)
);

-- v11 core layer ----------------------------------------------------------
-- Multi-file projects: files_json is [{name, content}, ...], owner-only.
CREATE TABLE IF NOT EXISTS core_projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    entry TEXT NOT NULL,
    files_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_core_projects_user
    ON core_projects(user_id, updated_at DESC);
-- Share links: id is an unguessable random token, read is public.
CREATE TABLE IF NOT EXISTS core_shares (
    id TEXT PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    code TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'python',
    title TEXT NOT NULL DEFAULT 'Untitled snippet',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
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


# Columns added after v3 — applied to pre-existing databases too.
_MIGRATIONS = [
    ("users", "rating", "INTEGER NOT NULL DEFAULT 1500"),
    ("problems", "company_tags_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("submissions", "contest_id", "INTEGER REFERENCES contests(id) ON DELETE SET NULL"),
    ("submissions", "memory_kb", "INTEGER"),
    # Contest proctoring config. Defaults: disabled, monitor-only, so every
    # pre-existing contest (and practice) is completely unaffected. Value
    # domains ('monitor'|'enforce', 'allow'|'log'|'block') are validated in
    # app/platform.py — SQLite cannot add a CHECK via ALTER TABLE reliably.
    ("contests", "proctoring_enabled", "INTEGER NOT NULL DEFAULT 0"),
    ("contests", "proctor_mode", "TEXT NOT NULL DEFAULT 'monitor'"),
    ("contests", "proctor_max_warnings", "INTEGER NOT NULL DEFAULT 3"),
    ("contests", "proctor_camera_required", "INTEGER NOT NULL DEFAULT 0"),
    ("contests", "proctor_fullscreen_required", "INTEGER NOT NULL DEFAULT 1"),
    ("contests", "proctor_copy_paste", "TEXT NOT NULL DEFAULT 'log'"),
    # v5 Integrity Engine: anti-tamper + explainable score state.
    ("proctor_events", "seq", "INTEGER"),
    ("proctor_events", "client_ts", "TEXT"),
    ("proctor_events", "weight", "REAL NOT NULL DEFAULT 0"),
    ("proctor_events", "meta_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("proctor_sessions", "integrity_score", "REAL NOT NULL DEFAULT 100"),
    ("proctor_sessions", "band", "TEXT NOT NULL DEFAULT 'Clean'"),
    ("proctor_sessions", "last_seq", "INTEGER NOT NULL DEFAULT 0"),
    ("proctor_sessions", "last_heartbeat_at", "TEXT"),
    ("proctor_sessions", "heartbeat_nonce", "TEXT"),
    ("proctor_sessions", "current_problem", "TEXT NOT NULL DEFAULT ''"),
    ("proctor_sessions", "signals_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("proctor_sessions", "lock_reason", "TEXT NOT NULL DEFAULT ''"),
]


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        for table, column, decl in _MIGRATIONS:
            cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            if column not in cols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
        # v5: proctoring is FIXED always-on for every contest. Normalise
        # every existing contest row so no legacy contest can run
        # unproctored. Admins may only tune proctor_max_warnings.
        conn.execute(
            "UPDATE contests SET proctoring_enabled = 1,"
            " proctor_mode = 'enforce', proctor_camera_required = 1,"
            " proctor_fullscreen_required = 1, proctor_copy_paste = 'block'")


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
        "company_tags": loads(row["company_tags_json"], []) if "company_tags_json" in row.keys() else [],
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
        "rating": data.get("rating", 1500),
    }
