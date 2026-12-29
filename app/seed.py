"""Seed the database with demo accounts and the starter problem bank.

Usage:
    python -m app.seed            # idempotent: only inserts what is missing
    python -m app.seed --reset    # wipe the DB file and reseed from scratch

Demo credentials (LOCAL DEMO ONLY — change before any real deployment):
    admin@codearena.local   / Admin@123     (role: admin)
    student@codearena.local / Student@123   (role: student)
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys

from . import db
from .auth import hash_password
from .problems import PROBLEMS

# Passwords can (and on any public deployment MUST) be overridden via env:
#   CODEARENA_ADMIN_PASSWORD / CODEARENA_STUDENT_PASSWORD
# When an env password is set, seeding also rotates the stored hash to match.
DEMO_USERS = [
    ("admin", "admin@codearena.local", "Arena Admin",
     os.environ.get("CODEARENA_ADMIN_PASSWORD") or "Admin@123", "admin",
     bool(os.environ.get("CODEARENA_ADMIN_PASSWORD"))),
    ("student", "student@codearena.local", "Demo Student",
     os.environ.get("CODEARENA_STUDENT_PASSWORD") or "Student@123", "student",
     bool(os.environ.get("CODEARENA_STUDENT_PASSWORD"))),
]


def _seed_users(conn: sqlite3.Connection) -> dict[str, int]:
    ids: dict[str, int] = {}
    for username, email, display, password, role, env_override in DEMO_USERS:
        row = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if row is None:
            cur = conn.execute(
                "INSERT INTO users (username, email, display_name, password_hash, role) "
                "VALUES (?, ?, ?, ?, ?)",
                (username, email, display, hash_password(password), role))
            ids[username] = cur.lastrowid
        else:
            if env_override:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (hash_password(password), row["id"]))
            ids[username] = row["id"]
    return ids


def _seed_problems(conn: sqlite3.Connection, admin_id: int) -> int:
    inserted = 0
    for p in PROBLEMS:
        if db.get_problem_row(conn, p["slug"]) is not None:
            continue
        cur = conn.execute(
            "INSERT INTO problems (slug, title, statement, input_format, output_format,"
            " constraints_json, examples_json, difficulty, tags_json, starter_code_json,"
            " time_limit_ms, is_published, created_by)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (p["slug"], p["title"], p["statement"], p["input_format"],
             p["output_format"], json.dumps(p["constraints"]),
             json.dumps(p["examples"]), p["difficulty"], json.dumps(p["tags"]),
             json.dumps(p["starter_code"]), 2000, admin_id))
        problem_id = cur.lastrowid
        order = 0
        for is_visible, tests in ((1, p["visible_tests"]), (0, p["hidden_tests"])):
            for t in tests:
                conn.execute(
                    "INSERT INTO test_cases (problem_id, input, expected_output,"
                    " is_visible, sort_order) VALUES (?, ?, ?, ?, ?)",
                    (problem_id, t["input"], t["output"], is_visible, order))
                order += 1
        inserted += 1
    return inserted


def seed() -> dict:
    db.init_db()
    with db.connect() as conn:
        user_ids = _seed_users(conn)
        inserted = _seed_problems(conn, user_ids["admin"])
        counts = {
            "users": conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"],
            "problems": conn.execute("SELECT COUNT(*) c FROM problems").fetchone()["c"],
            "test_cases": conn.execute("SELECT COUNT(*) c FROM test_cases").fetchone()["c"],
            "problems_inserted": inserted,
        }
    return counts


def main() -> None:
    if "--reset" in sys.argv:
        path = db.db_path()
        for suffix in ("", "-wal", "-shm"):
            candidate = path.with_name(path.name + suffix)
            if candidate.exists():
                candidate.unlink()
        print(f"Removed {path}")
    counts = seed()
    print(f"Seeded: {counts}")
    admin_pw = "env CODEARENA_ADMIN_PASSWORD" if os.environ.get(
        "CODEARENA_ADMIN_PASSWORD") else "Admin@123"
    student_pw = "env CODEARENA_STUDENT_PASSWORD" if os.environ.get(
        "CODEARENA_STUDENT_PASSWORD") else "Student@123"
    print(f"Demo admin:   admin@codearena.local / {admin_pw}")
    print(f"Demo student: student@codearena.local / {student_pw}")


if __name__ == "__main__":
    main()
