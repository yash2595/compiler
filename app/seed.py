"""Seed the database with demo accounts and the starter problem bank.

Usage:
    python -m app.seed            # idempotent: only inserts what is missing
    python -m app.seed --reset    # wipe the DB file and reseed from scratch

Demo student (public demo account, works everywhere incl. live):
    student@codearena.local / Student@123   (role: student)
Admin password comes from CODEARENA_ADMIN_PASSWORD on public deployments
(local default Admin@123 only when that env var is unset).
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys

from . import db
from .auth import hash_password
from .problems import PROBLEMS

# Admin password: CODEARENA_ADMIN_PASSWORD env on public deployments
# (seeding rotates the stored hash to match). Demo student is a public
# demo account: password is ALWAYS Student@123, env is ignored, and
# seeding rotates it back so the one-click demo login never breaks.
DEMO_STUDENT_PASSWORD = "Student@123"


def _demo_users():
    admin_env = os.environ.get("CODEARENA_ADMIN_PASSWORD")
    return [
        ("admin", "admin@codearena.local", "Arena Admin",
         admin_env or "Admin@123", "admin", True),
        ("student", "student@codearena.local", "Demo Student",
         DEMO_STUDENT_PASSWORD, "student", True),
    ]


DEMO_USERS = _demo_users()


def _seed_users(conn: sqlite3.Connection) -> dict[str, int]:
    ids: dict[str, int] = {}
    for username, email, display, password, role, rotate in _demo_users():
        row = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if row is None:
            cur = conn.execute(
                "INSERT INTO users (username, email, display_name, password_hash, role) "
                "VALUES (?, ?, ?, ?, ?)",
                (username, email, display, hash_password(password), role))
            ids[username] = cur.lastrowid
        else:
            if rotate:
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
        inserted += _seed_v4(conn, user_ids["admin"])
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
    print("Admin: admin@codearena.local / " + ("env CODEARENA_ADMIN_PASSWORD" if os.environ.get("CODEARENA_ADMIN_PASSWORD") else "Admin@123 (local default)"))
    print("Demo student: student@codearena.local / Student@123")



# --------------------------------------------------------------------------
# v4 seed: 50-problem bank, editorials/hints, study plans, demo contests
# --------------------------------------------------------------------------

def _insert_problem(conn, p, admin_id):
    cur = conn.execute(
        "INSERT INTO problems (slug, title, statement, input_format, output_format,"
        " constraints_json, examples_json, difficulty, tags_json, starter_code_json,"
        " time_limit_ms, is_published, created_by, company_tags_json)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
        (p["slug"], p["title"], p["statement"], p["input_format"],
         p["output_format"], json.dumps(p["constraints"]),
         json.dumps(p["examples"]), p["difficulty"], json.dumps(p["tags"]),
         json.dumps(p["starter_code"]), 2000, admin_id,
         json.dumps(p.get("company_tags", []))))
    problem_id = cur.lastrowid
    order = 0
    for is_visible, tests in ((1, p["visible_tests"]), (0, p["hidden_tests"])):
        for t in tests:
            conn.execute(
                "INSERT INTO test_cases (problem_id, input, expected_output,"
                " is_visible, sort_order) VALUES (?, ?, ?, ?, ?)",
                (problem_id, t["input"], t["output"], is_visible, order))
            order += 1
    return problem_id


def _seed_editorial(conn, problem_id, editorial):
    if not editorial:
        return
    conn.execute(
        "INSERT OR IGNORE INTO editorials (problem_id, approach, complexity,"
        " reference_json) VALUES (?, ?, ?, ?)",
        (problem_id, editorial.get("approach", ""),
         editorial.get("complexity", ""),
         json.dumps(editorial.get("reference", {}))))
    existing = conn.execute("SELECT COUNT(*) c FROM hints WHERE problem_id = ?",
                            (problem_id,)).fetchone()["c"]
    if not existing:
        for order, text in enumerate(editorial.get("hints", [])):
            conn.execute("INSERT INTO hints (problem_id, sort_order, text) "
                         "VALUES (?, ?, ?)", (problem_id, order, text))


def _seed_v4(conn, admin_id):
    from datetime import datetime, timedelta, timezone

    from .editorials import EDITORIALS
    try:
        from .bank import BANK_PROBLEMS
    except ImportError:  # bank not generated yet
        BANK_PROBLEMS = []

    inserted = 0
    for p in BANK_PROBLEMS:
        row = db.get_problem_row(conn, p["slug"])
        if row is None:
            problem_id = _insert_problem(conn, p, admin_id)
            inserted += 1
        else:
            problem_id = row["id"]
        _seed_editorial(conn, problem_id, p.get("editorial") and {
            **p["editorial"], "hints": p.get("hints", [])})
        if p.get("company_tags"):
            conn.execute(
                "UPDATE problems SET company_tags_json = ? WHERE id = ? "
                "AND (company_tags_json = '[]' OR company_tags_json IS NULL)",
                (json.dumps(p["company_tags"]), problem_id))

    for slug, editorial in EDITORIALS.items():
        row = db.get_problem_row(conn, slug)
        if row is not None:
            _seed_editorial(conn, row["id"], editorial)
            if editorial.get("company_tags"):
                conn.execute(
                    "UPDATE problems SET company_tags_json = ? WHERE id = ? "
                    "AND (company_tags_json = '[]' OR company_tags_json IS NULL)",
                    (json.dumps(editorial["company_tags"]), row["id"]))

    # Study plans (curated from whatever is in the bank).
    def slugs_where(predicate, limit):
        rows = conn.execute(
            "SELECT slug, difficulty, tags_json FROM problems "
            "WHERE is_published = 1 ORDER BY id").fetchall()
        picked = []
        for r in rows:
            if predicate(r["difficulty"], json.loads(r["tags_json"])):
                picked.append(r["slug"])
            if len(picked) >= limit:
                break
        return picked

    plans = [
        ("30-day-arena", "30-Day Arena Plan",
         "One problem a day for 30 days: Easy warm-ups first, then Medium "
         "patterns, finishing with Hard challenges.", 30,
         slugs_where(lambda d, t: d == "Easy", 10)
         + slugs_where(lambda d, t: d == "Medium", 14)
         + slugs_where(lambda d, t: d == "Hard", 6)),
        ("interview-core", "Interview Core Patterns",
         "The patterns interviews actually test: hash maps, two pointers, "
         "binary search, stack, BFS/DFS and DP.", 14,
         slugs_where(lambda d, t: bool(set(t) & {"Hash Map", "Two Pointers",
                                                 "Binary Search", "Stack",
                                                 "BFS", "DFS", "DP"}), 14)),
        ("dp-bootcamp", "DP Bootcamp",
         "Dynamic programming from Fibonacci to knapsack-style recurrences.", 7,
         slugs_where(lambda d, t: "DP" in t, 10)),
    ]
    for slug, title, description, days, problem_slugs in plans:
        if conn.execute("SELECT id FROM study_plans WHERE slug = ?",
                        (slug,)).fetchone():
            continue
        cur = conn.execute(
            "INSERT INTO study_plans (slug, title, description, days) "
            "VALUES (?, ?, ?, ?)", (slug, title, description, days))
        plan_id = cur.lastrowid
        per_day = max(1, -(-len(problem_slugs) // days)) if problem_slugs else 1
        for order, problem_slug in enumerate(problem_slugs):
            row = db.get_problem_row(conn, problem_slug)
            if row is not None:
                conn.execute(
                    "INSERT OR IGNORE INTO study_plan_items"
                    " (plan_id, problem_id, day, sort_order) VALUES (?, ?, ?, ?)",
                    (plan_id, row["id"], order // per_day + 1, order))

    # Demo contests: one running now, one upcoming (only on a fresh arena).
    if not conn.execute("SELECT COUNT(*) c FROM contests").fetchone()["c"]:
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        fmt = "%Y-%m-%d %H:%M:%S"
        easy_medium = slugs_where(lambda d, t: d in ("Easy", "Medium"), 4)
        mixed = (slugs_where(lambda d, t: d == "Easy", 2)
                 + slugs_where(lambda d, t: d == "Medium", 2)
                 + slugs_where(lambda d, t: d == "Hard", 1))
        demos = [
            ("weekly-arena-1", "Weekly Arena #1",
             "Four problems, two hours. Score first, penalty breaks ties. "
             "Wrong submissions add 10 penalty minutes.",
             now - timedelta(minutes=30), now + timedelta(minutes=90),
             10, 0, easy_medium, 1),  # Integrity Engine always-on
            ("grand-arena-1", "Grand Arena #1",
             "Five problems across all difficulties. Leaderboard freezes "
             "for the last 15 minutes.",
             now + timedelta(days=1), now + timedelta(days=1, hours=3),
             10, 15, mixed, 1),
        ]
        for slug, title, desc, starts, ends, penalty, freeze, pslugs, proctored in demos:
            cur = conn.execute(
                "INSERT INTO contests (slug, title, description, starts_at,"
                " ends_at, penalty_minutes, freeze_minutes, is_published,"
                " created_by, proctoring_enabled, proctor_mode,"
                " proctor_max_warnings, proctor_camera_required,"
                " proctor_fullscreen_required, proctor_copy_paste)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, 1, 'enforce', 3, 1, 1, 'block')",
                (slug, title, desc, starts.strftime(fmt), ends.strftime(fmt),
                 penalty, freeze, admin_id))
            contest_id = cur.lastrowid
            points_by_diff = {"Easy": 100, "Medium": 200, "Hard": 300}
            for order, problem_slug in enumerate(pslugs):
                row = db.get_problem_row(conn, problem_slug)
                if row is not None:
                    conn.execute(
                        "INSERT OR IGNORE INTO contest_problems"
                        " (contest_id, problem_id, points, sort_order)"
                        " VALUES (?, ?, ?, ?)",
                        (contest_id, row["id"],
                         points_by_diff.get(row["difficulty"], 100), order))
    return inserted

if __name__ == "__main__":
    main()
