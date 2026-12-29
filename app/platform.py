"""CodeArena v4 platform layer.

Contests (server-side time enforcement, penalty scoring, frozen
leaderboard, Elo-like rating), editorials + progressive hints,
per-problem discussion, runtime percentile, study plans, company/topic
tags, token-similarity plagiarism flags, profile extras (heatmap,
badges, topic chart) and admin analytics / CSV export.

Mounted as an APIRouter from main.py. All contest times are UTC
'YYYY-MM-DD HH:MM:SS' strings; the server clock is the only authority.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import auth as auth_mod
from . import db
from . import detect as detect_mod
from . import judge as judge_engine

router = APIRouter()


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def parse_dt(value: str) -> datetime:
    text = value.strip().replace("T", " ").replace("Z", "")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise HTTPException(status_code=422,
                        detail=f"Invalid datetime '{value}'. Use YYYY-MM-DD HH:MM:SS (UTC).")


def fmt_dt(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S")


def current_user(request: Request) -> sqlite3.Row | None:
    token = request.cookies.get(auth_mod.SESSION_COOKIE)
    if not token:
        return None
    with db.connect() as conn:
        return auth_mod.user_for_token(conn, token)


def require_user(request: Request) -> sqlite3.Row:
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Please log in to continue.")
    return user


def require_admin(request: Request) -> sqlite3.Row:
    user = require_user(request)
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required.")
    return user


def get_problem_or_404(conn: sqlite3.Connection, slug: str) -> sqlite3.Row:
    row = db.get_problem_row(conn, slug)
    if row is None:
        raise HTTPException(status_code=404, detail=f"Problem not found: {slug}")
    return row


def resolve_language(language: str, code: str) -> str:
    if language != "auto":
        return language
    detection = detect_mod.detect_language(code)
    if detection.language is None:
        raise HTTPException(status_code=422,
                            detail="Could not detect the language from this code. "
                                   "Please select it manually.")
    return detection.language


# --------------------------------------------------------------------------
# Runtime percentile (real submission data only)
# --------------------------------------------------------------------------

def runtime_percentile(conn: sqlite3.Connection, problem_id: int,
                       runtime_ms: int) -> dict | None:
    """'Beats X%' computed from Accepted submissions for this problem.
    Returns None when there is no data to compare against."""
    rows = conn.execute(
        "SELECT runtime_ms FROM submissions WHERE problem_id = ? "
        "AND verdict = 'Accepted' ORDER BY runtime_ms", (problem_id,)).fetchall()
    runtimes = [r["runtime_ms"] for r in rows]
    if not runtimes:
        return None
    slower = sum(1 for r in runtimes if r > runtime_ms)
    beats = round(slower * 100 / len(runtimes), 1)
    # 10-bucket distribution for the mini chart.
    lo, hi = min(runtimes), max(runtimes)
    buckets = [0] * 10
    span = max(hi - lo, 1)
    for r in runtimes:
        buckets[min(9, (r - lo) * 10 // span)] += 1
    return {"beats_percent": beats, "sample_size": len(runtimes),
            "runtime_ms": runtime_ms, "fastest_ms": lo, "slowest_ms": hi,
            "distribution": buckets,
            "your_bucket": min(9, max(0, (runtime_ms - lo) * 10 // span))}


@router.get("/api/problems/{slug}/percentile")
def problem_percentile(slug: str, runtime_ms: int) -> dict:
    with db.connect() as conn:
        row = get_problem_or_404(conn, slug)
        return {"percentile": runtime_percentile(conn, row["id"], runtime_ms)}


# --------------------------------------------------------------------------
# Editorial + progressive hints
# --------------------------------------------------------------------------

@router.get("/api/problems/{slug}/hints")
def list_hints(slug: str, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        row = get_problem_or_404(conn, slug)
        hints = conn.execute(
            "SELECT h.id, h.sort_order, h.text, "
            " EXISTS(SELECT 1 FROM hint_unlocks u WHERE u.hint_id = h.id "
            "        AND u.user_id = ?) unlocked "
            "FROM hints h WHERE h.problem_id = ? ORDER BY h.sort_order, h.id",
            (user["id"], row["id"])).fetchall()
    return {"hints": [{"id": h["id"], "order": h["sort_order"],
                       "unlocked": bool(h["unlocked"]),
                       "text": h["text"] if h["unlocked"] else None}
                      for h in hints],
            "total": len(hints)}


@router.post("/api/problems/{slug}/hints/{hint_id}/unlock")
def unlock_hint(slug: str, hint_id: int, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        row = get_problem_or_404(conn, slug)
        hint = conn.execute(
            "SELECT * FROM hints WHERE id = ? AND problem_id = ?",
            (hint_id, row["id"])).fetchone()
        if hint is None:
            raise HTTPException(status_code=404, detail="Hint not found.")
        # Progressive: earlier hints must be unlocked first.
        earlier = conn.execute(
            "SELECT COUNT(*) c FROM hints h WHERE h.problem_id = ? "
            "AND h.sort_order < ? AND NOT EXISTS "
            "(SELECT 1 FROM hint_unlocks u WHERE u.hint_id = h.id AND u.user_id = ?)",
            (row["id"], hint["sort_order"], user["id"])).fetchone()["c"]
        if earlier:
            raise HTTPException(status_code=409,
                                detail="Unlock the earlier hint first.")
        conn.execute("INSERT OR IGNORE INTO hint_unlocks (user_id, hint_id) "
                     "VALUES (?, ?)", (user["id"], hint_id))
    return {"hint": {"id": hint["id"], "order": hint["sort_order"],
                     "text": hint["text"], "unlocked": True}}


@router.get("/api/problems/{slug}/editorial")
def get_editorial(slug: str, request: Request, reveal: bool = False) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        row = get_problem_or_404(conn, slug)
        ed = conn.execute("SELECT * FROM editorials WHERE problem_id = ?",
                          (row["id"],)).fetchone()
        if ed is None:
            return {"editorial": None, "solved": False}
        solved = conn.execute(
            "SELECT COUNT(*) c FROM submissions WHERE user_id = ? AND problem_id = ? "
            "AND verdict = 'Accepted'", (user["id"], row["id"])).fetchone()["c"] > 0
        if not solved and not reveal and user["role"] != "admin":
            return {"editorial": None, "solved": False, "locked": True,
                    "message": "Editorial unlocks after you solve this problem, "
                               "or reveal it now if you are stuck."}
        return {"solved": solved, "editorial": {
            "approach": ed["approach"], "complexity": ed["complexity"],
            "reference": db.loads(ed["reference_json"], {})}}


class EditorialIn(BaseModel):
    approach: str = Field(default="", max_length=20_000)
    complexity: str = Field(default="", max_length=500)
    reference: dict[str, str] = Field(default_factory=dict)
    hints: list[str] = Field(default_factory=list, max_length=10)
    company_tags: list[str] = Field(default_factory=list, max_length=8)


@router.put("/api/admin/problems/{problem_id}/editorial")
def admin_set_editorial(problem_id: int, req: EditorialIn,
                        request: Request) -> dict:
    require_admin(request)
    with db.connect() as conn:
        if conn.execute("SELECT id FROM problems WHERE id = ?",
                        (problem_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail="Problem not found.")
        conn.execute(
            "INSERT INTO editorials (problem_id, approach, complexity, reference_json,"
            " updated_at) VALUES (?, ?, ?, ?, datetime('now')) "
            "ON CONFLICT(problem_id) DO UPDATE SET approach = excluded.approach,"
            " complexity = excluded.complexity,"
            " reference_json = excluded.reference_json,"
            " updated_at = datetime('now')",
            (problem_id, req.approach, req.complexity, json.dumps(req.reference)))
        conn.execute("DELETE FROM hints WHERE problem_id = ?", (problem_id,))
        for order, text in enumerate(req.hints):
            if text.strip():
                conn.execute("INSERT INTO hints (problem_id, sort_order, text) "
                             "VALUES (?, ?, ?)", (problem_id, order, text.strip()))
        conn.execute("UPDATE problems SET company_tags_json = ? WHERE id = ?",
                     (json.dumps([t.strip() for t in req.company_tags if t.strip()]),
                      problem_id))
    return {"ok": True, "problem_id": problem_id,
            "hints": len([h for h in req.hints if h.strip()])}


@router.get("/api/admin/problems/{problem_id}/editorial")
def admin_get_editorial(problem_id: int, request: Request) -> dict:
    require_admin(request)
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM problems WHERE id = ?",
                           (problem_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Problem not found.")
        ed = conn.execute("SELECT * FROM editorials WHERE problem_id = ?",
                          (problem_id,)).fetchone()
        hints = conn.execute(
            "SELECT text FROM hints WHERE problem_id = ? ORDER BY sort_order, id",
            (problem_id,)).fetchall()
    return {"editorial": {
        "approach": ed["approach"] if ed else "",
        "complexity": ed["complexity"] if ed else "",
        "reference": db.loads(ed["reference_json"], {}) if ed else {},
        "hints": [h["text"] for h in hints],
        "company_tags": db.loads(row["company_tags_json"], [])}}


# --------------------------------------------------------------------------
# Discussion (threads, replies, upvotes, moderation)
# --------------------------------------------------------------------------

class PostIn(BaseModel):
    title: str = Field(default="", max_length=160)
    body: str = Field(min_length=1, max_length=10_000)
    parent_id: int | None = None


def _post_dict(conn: sqlite3.Connection, row: sqlite3.Row,
               user_id: int | None) -> dict:
    votes = conn.execute("SELECT COUNT(*) c FROM discussion_votes WHERE post_id = ?",
                         (row["id"],)).fetchone()["c"]
    voted = bool(user_id and conn.execute(
        "SELECT 1 FROM discussion_votes WHERE post_id = ? AND user_id = ?",
        (row["id"], user_id)).fetchone())
    return {"id": row["id"], "parent_id": row["parent_id"],
            "title": row["title"], "body": row["body"],
            "username": row["username"], "display_name": row["display_name"],
            "user_id": row["user_id"], "votes": votes, "voted": voted,
            "created_at": row["created_at"], "replies": []}


@router.get("/api/problems/{slug}/discussion")
def list_discussion(slug: str, request: Request) -> dict:
    user = current_user(request)
    with db.connect() as conn:
        row = get_problem_or_404(conn, slug)
        rows = conn.execute(
            "SELECT d.*, u.username, u.display_name FROM discussion_posts d "
            "JOIN users u ON u.id = d.user_id WHERE d.problem_id = ? "
            "ORDER BY d.id", (row["id"],)).fetchall()
        posts = {r["id"]: _post_dict(conn, r, user["id"] if user else None)
                 for r in rows}
    threads = []
    for post in posts.values():
        if post["parent_id"] and post["parent_id"] in posts:
            posts[post["parent_id"]]["replies"].append(post)
        elif not post["parent_id"]:
            threads.append(post)
    threads.sort(key=lambda p: (-p["votes"], -p["id"]))
    return {"threads": threads, "total_posts": len(posts)}


@router.post("/api/problems/{slug}/discussion", status_code=201)
def create_post(slug: str, req: PostIn, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        row = get_problem_or_404(conn, slug)
        if req.parent_id is not None:
            parent = conn.execute(
                "SELECT id FROM discussion_posts WHERE id = ? AND problem_id = ?",
                (req.parent_id, row["id"])).fetchone()
            if parent is None:
                raise HTTPException(status_code=404, detail="Parent post not found.")
        cur = conn.execute(
            "INSERT INTO discussion_posts (problem_id, user_id, parent_id, title, body)"
            " VALUES (?, ?, ?, ?, ?)",
            (row["id"], user["id"], req.parent_id, req.title.strip(),
             req.body.strip()))
        post_id = cur.lastrowid
        created = conn.execute(
            "SELECT d.*, u.username, u.display_name FROM discussion_posts d "
            "JOIN users u ON u.id = d.user_id WHERE d.id = ?",
            (post_id,)).fetchone()
        return {"post": _post_dict(conn, created, user["id"])}


@router.post("/api/discussion/{post_id}/vote")
def vote_post(post_id: int, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        if conn.execute("SELECT id FROM discussion_posts WHERE id = ?",
                        (post_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail="Post not found.")
        existing = conn.execute(
            "SELECT 1 FROM discussion_votes WHERE post_id = ? AND user_id = ?",
            (post_id, user["id"])).fetchone()
        if existing:
            conn.execute("DELETE FROM discussion_votes WHERE post_id = ? AND user_id = ?",
                         (post_id, user["id"]))
            voted = False
        else:
            conn.execute("INSERT INTO discussion_votes (post_id, user_id) VALUES (?, ?)",
                         (post_id, user["id"]))
            voted = True
        votes = conn.execute(
            "SELECT COUNT(*) c FROM discussion_votes WHERE post_id = ?",
            (post_id,)).fetchone()["c"]
    return {"post_id": post_id, "votes": votes, "voted": voted}


@router.delete("/api/discussion/{post_id}")
def delete_post(post_id: int, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM discussion_posts WHERE id = ?",
                           (post_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Post not found.")
        if row["user_id"] != user["id"] and user["role"] != "admin":
            raise HTTPException(status_code=403,
                                detail="Only the author or an admin can delete this post.")
        conn.execute("DELETE FROM discussion_posts WHERE id = ?", (post_id,))
    return {"ok": True, "deleted_id": post_id}


# --------------------------------------------------------------------------
# Contests
# --------------------------------------------------------------------------

class ContestProblemIn(BaseModel):
    slug: str
    points: int = Field(default=100, ge=1, le=10_000)


class ContestIn(BaseModel):
    title: str = Field(min_length=3, max_length=160)
    slug: str = Field(min_length=3, max_length=80)
    description: str = Field(default="", max_length=4_000)
    starts_at: str
    ends_at: str
    penalty_minutes: int = Field(default=10, ge=0, le=120)
    freeze_minutes: int = Field(default=0, ge=0, le=1440)
    is_published: bool = True
    problems: list[ContestProblemIn] = Field(min_length=1, max_length=20)


class ContestSubmitIn(BaseModel):
    problem_slug: str
    language: str = "auto"
    code: str = Field(min_length=1, max_length=100_000)


def contest_status(contest: sqlite3.Row, at: datetime | None = None) -> str:
    at = at or now_utc()
    if at < parse_dt(contest["starts_at"]):
        return "upcoming"
    if at <= parse_dt(contest["ends_at"]):
        return "running"
    return "ended"


def _contest_dict(conn: sqlite3.Connection, row: sqlite3.Row,
                  user: sqlite3.Row | None) -> dict:
    problems = conn.execute(
        "SELECT cp.points, cp.sort_order, p.slug, p.title, p.difficulty, p.tags_json "
        "FROM contest_problems cp JOIN problems p ON p.id = cp.problem_id "
        "WHERE cp.contest_id = ? ORDER BY cp.sort_order", (row["id"],)).fetchall()
    participants = conn.execute(
        "SELECT COUNT(*) c FROM contest_participants WHERE contest_id = ?",
        (row["id"],)).fetchone()["c"]
    joined = bool(user and conn.execute(
        "SELECT 1 FROM contest_participants WHERE contest_id = ? AND user_id = ?",
        (row["id"], user["id"])).fetchone())
    starts, ends = parse_dt(row["starts_at"]), parse_dt(row["ends_at"])
    return {
        "id": row["id"], "slug": row["slug"], "title": row["title"],
        "description": row["description"], "starts_at": row["starts_at"],
        "ends_at": row["ends_at"],
        "duration_minutes": int((ends - starts).total_seconds() // 60),
        "penalty_minutes": row["penalty_minutes"],
        "freeze_minutes": row["freeze_minutes"],
        "is_published": bool(row["is_published"]),
        "status": contest_status(row),
        "server_now": fmt_dt(now_utc()),
        "participants": participants, "joined": joined,
        "problems": [{"slug": p["slug"], "title": p["title"],
                      "difficulty": p["difficulty"],
                      "tags": db.loads(p["tags_json"], []),
                      "points": p["points"]} for p in problems],
    }


def _get_contest(conn: sqlite3.Connection, contest_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM contests WHERE id = ?",
                       (contest_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Contest not found.")
    return row


@router.get("/api/contests")
def list_contests(request: Request) -> dict:
    user = current_user(request)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM contests WHERE is_published = 1 OR ? = 'admin' "
            "ORDER BY starts_at DESC",
            (user["role"] if user else "",)).fetchall()
        contests = [_contest_dict(conn, r, user) for r in rows]
    order = {"running": 0, "upcoming": 1, "ended": 2}
    contests.sort(key=lambda c: (order[c["status"]], c["starts_at"]))
    return {"contests": contests, "server_now": fmt_dt(now_utc())}


@router.get("/api/contests/{contest_id}")
def get_contest(contest_id: int, request: Request) -> dict:
    user = current_user(request)
    with db.connect() as conn:
        row = _get_contest(conn, contest_id)
        if not row["is_published"] and not (user and user["role"] == "admin"):
            raise HTTPException(status_code=404, detail="Contest not found.")
        contest = _contest_dict(conn, row, user)
        # Problem statements are hidden until the contest starts (non-admin).
        if contest["status"] == "upcoming" and not (user and user["role"] == "admin"):
            contest["problems"] = [
                {**p, "title": "Locked until contest starts", "slug": p["slug"]}
                for p in contest["problems"]]
        return {"contest": contest}


@router.post("/api/admin/contests", status_code=201)
def admin_create_contest(req: ContestIn, request: Request) -> dict:
    admin = require_admin(request)
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", req.slug.strip().lower()):
        raise HTTPException(status_code=422, detail="Slug must be lowercase-hyphenated.")
    starts, ends = parse_dt(req.starts_at), parse_dt(req.ends_at)
    if ends <= starts:
        raise HTTPException(status_code=422, detail="Contest must end after it starts.")
    with db.connect() as conn:
        if conn.execute("SELECT id FROM contests WHERE slug = ?",
                        (req.slug,)).fetchone():
            raise HTTPException(status_code=409,
                                detail=f"A contest with slug '{req.slug}' already exists.")
        problem_rows = []
        for item in req.problems:
            problem_rows.append((get_problem_or_404(conn, item.slug), item.points))
        cur = conn.execute(
            "INSERT INTO contests (slug, title, description, starts_at, ends_at,"
            " penalty_minutes, freeze_minutes, is_published, created_by)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (req.slug.strip().lower(), req.title, req.description, fmt_dt(starts),
             fmt_dt(ends), req.penalty_minutes, req.freeze_minutes,
             int(req.is_published), admin["id"]))
        contest_id = cur.lastrowid
        for order, (problem, points) in enumerate(problem_rows):
            conn.execute(
                "INSERT OR REPLACE INTO contest_problems"
                " (contest_id, problem_id, points, sort_order) VALUES (?, ?, ?, ?)",
                (contest_id, problem["id"], points, order))
        row = _get_contest(conn, contest_id)
        return {"contest": _contest_dict(conn, row, admin)}


@router.delete("/api/admin/contests/{contest_id}")
def admin_delete_contest(contest_id: int, request: Request) -> dict:
    require_admin(request)
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM contests WHERE id = ?", (contest_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Contest not found.")
    return {"ok": True, "deleted_id": contest_id}


@router.post("/api/contests/{contest_id}/join")
def join_contest(contest_id: int, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        row = _get_contest(conn, contest_id)
        if contest_status(row) == "ended":
            raise HTTPException(status_code=409, detail="This contest has ended.")
        conn.execute(
            "INSERT OR IGNORE INTO contest_participants (contest_id, user_id) "
            "VALUES (?, ?)", (contest_id, user["id"]))
        return {"ok": True, "contest": _contest_dict(conn, row, user)}


def contest_leaderboard(conn: sqlite3.Connection, contest: sqlite3.Row,
                        at: datetime | None = None) -> list[dict]:
    """Score = sum of points for solved problems. Penalty = minutes from
    contest start to first Accepted per solved problem + penalty_minutes
    per wrong submission before that solve. Rank: score desc, penalty asc."""
    starts = parse_dt(contest["starts_at"])
    problems = conn.execute(
        "SELECT cp.problem_id, cp.points, p.slug FROM contest_problems cp "
        "JOIN problems p ON p.id = cp.problem_id WHERE cp.contest_id = ? "
        "ORDER BY cp.sort_order", (contest["id"],)).fetchall()
    points = {p["problem_id"]: p["points"] for p in problems}
    participants = conn.execute(
        "SELECT u.id, u.username, u.display_name, u.rating "
        "FROM contest_participants cp JOIN users u ON u.id = cp.user_id "
        "WHERE cp.contest_id = ?", (contest["id"],)).fetchall()
    subs = conn.execute(
        "SELECT * FROM submissions WHERE contest_id = ? ORDER BY id",
        (contest["id"],)).fetchall()
    by_user: dict[int, list[sqlite3.Row]] = {}
    for s in subs:
        if s["user_id"] is not None:
            by_user.setdefault(s["user_id"], []).append(s)
    board = []
    for user in participants:
        per_problem: dict[str, dict] = {}
        score = penalty = solved = 0
        for p in problems:
            attempts = [s for s in by_user.get(user["id"], [])
                        if s["problem_id"] == p["problem_id"]]
            first_ac = next((s for s in attempts if s["verdict"] == "Accepted"), None)
            wrong_before = 0
            if first_ac is not None:
                wrong_before = sum(1 for s in attempts
                                   if s["id"] < first_ac["id"]
                                   and s["verdict"] != "Accepted")
                minutes = max(0, int((parse_dt(first_ac["created_at"]) - starts)
                                     .total_seconds() // 60))
                problem_penalty = minutes + wrong_before * contest["penalty_minutes"]
                score += points[p["problem_id"]]
                penalty += problem_penalty
                solved += 1
                per_problem[p["slug"]] = {
                    "status": "solved", "attempts": len(attempts),
                    "wrong_before_solve": wrong_before,
                    "solve_minutes": minutes, "penalty": problem_penalty,
                    "points": points[p["problem_id"]]}
            else:
                per_problem[p["slug"]] = {
                    "status": "attempted" if attempts else "unsolved",
                    "attempts": len(attempts), "wrong_before_solve": len(attempts),
                    "solve_minutes": None, "penalty": 0,
                    "points": points[p["problem_id"]]}
        board.append({"user_id": user["id"], "username": user["username"],
                      "display_name": user["display_name"] or user["username"],
                      "rating": user["rating"], "score": score,
                      "penalty": penalty, "solved": solved,
                      "problems": per_problem})
    board.sort(key=lambda r: (-r["score"], r["penalty"], r["username"]))
    for i, entry in enumerate(board, start=1):
        entry["rank"] = i
    return board


@router.get("/api/contests/{contest_id}/leaderboard")
def get_leaderboard(contest_id: int, request: Request) -> dict:
    user = current_user(request)
    with db.connect() as conn:
        contest = _get_contest(conn, contest_id)
        status = contest_status(contest)
        frozen = False
        at = now_utc()
        if status == "running" and contest["freeze_minutes"]:
            freeze_at = parse_dt(contest["ends_at"]) - timedelta(
                minutes=contest["freeze_minutes"])
            if at >= freeze_at and not (user and user["role"] == "admin"):
                frozen = True
                # Frozen board = state at freeze moment: only submissions
                # created before freeze_at count. Implement by filtering in
                # a temp view through a cutoff query.
                board = _leaderboard_as_of(conn, contest, freeze_at)
                return {"leaderboard": board, "frozen": True, "status": status,
                        "server_now": fmt_dt(at)}
        board = contest_leaderboard(conn, contest)
        if status == "ended":
            _finalize_rating(conn, contest, board)
            board = contest_leaderboard(conn, contest)
    return {"leaderboard": board, "frozen": frozen, "status": status,
            "server_now": fmt_dt(now_utc())}


def _leaderboard_as_of(conn: sqlite3.Connection, contest: sqlite3.Row,
                       cutoff: datetime) -> list[dict]:
    """Leaderboard counting only submissions created before cutoff."""
    rows = conn.execute(
        "SELECT * FROM submissions WHERE contest_id = ? AND created_at < ? "
        "ORDER BY id", (contest["id"], fmt_dt(cutoff))).fetchall()
    # Reuse contest_leaderboard logic on a filtered in-memory copy by
    # temporarily pointing it at the same tables is complex; instead
    # compute directly here with the same rules.
    starts = parse_dt(contest["starts_at"])
    problems = conn.execute(
        "SELECT cp.problem_id, cp.points, p.slug FROM contest_problems cp "
        "JOIN problems p ON p.id = cp.problem_id WHERE cp.contest_id = ? "
        "ORDER BY cp.sort_order", (contest["id"],)).fetchall()
    participants = conn.execute(
        "SELECT u.id, u.username, u.display_name, u.rating "
        "FROM contest_participants cp JOIN users u ON u.id = cp.user_id "
        "WHERE cp.contest_id = ?", (contest["id"],)).fetchall()
    board = []
    for user in participants:
        score = penalty = solved = 0
        per_problem = {}
        for p in problems:
            attempts = [s for s in rows if s["user_id"] == user["id"]
                        and s["problem_id"] == p["problem_id"]]
            first_ac = next((s for s in attempts if s["verdict"] == "Accepted"), None)
            if first_ac is not None:
                wrong = sum(1 for s in attempts if s["id"] < first_ac["id"]
                            and s["verdict"] != "Accepted")
                minutes = max(0, int((parse_dt(first_ac["created_at"]) - starts)
                                     .total_seconds() // 60))
                pen = minutes + wrong * contest["penalty_minutes"]
                score += p["points"]
                penalty += pen
                solved += 1
                per_problem[p["slug"]] = {"status": "solved",
                                          "attempts": len(attempts),
                                          "wrong_before_solve": wrong,
                                          "solve_minutes": minutes,
                                          "penalty": pen, "points": p["points"]}
            else:
                per_problem[p["slug"]] = {
                    "status": "attempted" if attempts else "unsolved",
                    "attempts": len(attempts), "wrong_before_solve": len(attempts),
                    "solve_minutes": None, "penalty": 0, "points": p["points"]}
        board.append({"user_id": user["id"], "username": user["username"],
                      "display_name": user["display_name"] or user["username"],
                      "rating": user["rating"], "score": score, "penalty": penalty,
                      "solved": solved, "problems": per_problem})
    board.sort(key=lambda r: (-r["score"], r["penalty"], r["username"]))
    for i, entry in enumerate(board, start=1):
        entry["rank"] = i
    return board


def _finalize_rating(conn: sqlite3.Connection, contest: sqlite3.Row,
                     board: list[dict]) -> None:
    """Simple pairwise Elo: each participant's actual score vs every other
    (win=1, draw=0.5 by rank tie on score+penalty) against expected score
    from rating difference. K=32, averaged over opponents. Idempotent via
    contests.rated_finalized."""
    if contest["rated_finalized"] or len(board) < 2:
        if not contest["rated_finalized"]:
            conn.execute("UPDATE contests SET rated_finalized = 1 WHERE id = ?",
                         (contest["id"],))
        return
    deltas: dict[int, float] = {}
    for a in board:
        total = 0.0
        for b in board:
            if a["user_id"] == b["user_id"]:
                continue
            expected = 1 / (1 + 10 ** ((b["rating"] - a["rating"]) / 400))
            if (a["score"], -a["penalty"]) > (b["score"], -b["penalty"]):
                actual = 1.0
            elif (a["score"], -a["penalty"]) == (b["score"], -b["penalty"]):
                actual = 0.5
            else:
                actual = 0.0
            total += actual - expected
        deltas[a["user_id"]] = 32 * total / (len(board) - 1)
    for entry in board:
        new_rating = max(100, int(round(entry["rating"] + deltas[entry["user_id"]])))
        conn.execute("UPDATE users SET rating = ? WHERE id = ?",
                     (new_rating, entry["user_id"]))
        conn.execute(
            "INSERT INTO rating_history (user_id, contest_id, old_rating, new_rating)"
            " VALUES (?, ?, ?, ?)",
            (entry["user_id"], contest["id"], entry["rating"], new_rating))
    conn.execute("UPDATE contests SET rated_finalized = 1 WHERE id = ?",
                 (contest["id"],))


@router.post("/api/contests/{contest_id}/submit")
def contest_submit(contest_id: int, req: ContestSubmitIn,
                   request: Request) -> dict:
    user = require_user(request)
    language = resolve_language(req.language, req.code)
    with db.connect() as conn:
        contest = _get_contest(conn, contest_id)
        status = contest_status(contest)
        if status == "upcoming":
            raise HTTPException(status_code=409,
                                detail="Contest has not started yet.")
        if status == "ended":
            raise HTTPException(
                status_code=409,
                detail="Contest has ended. Submissions are closed "
                       "(server time enforcement).")
        joined = conn.execute(
            "SELECT 1 FROM contest_participants WHERE contest_id = ? AND user_id = ?",
            (contest_id, user["id"])).fetchone()
        if not joined and user["role"] != "admin":
            raise HTTPException(status_code=403,
                                detail="Join the contest before submitting.")
        problem = get_problem_or_404(conn, req.problem_slug)
        in_contest = conn.execute(
            "SELECT points FROM contest_problems WHERE contest_id = ? AND problem_id = ?",
            (contest_id, problem["id"])).fetchone()
        if in_contest is None:
            raise HTTPException(status_code=422,
                                detail="This problem is not part of the contest.")
        tests = db.get_tests(conn, problem["id"])
        visible = [{"input": t["input"], "output": t["expected_output"]}
                   for t in tests if t["is_visible"]]
        hidden = [{"input": t["input"], "output": t["expected_output"]}
                  for t in tests if not t["is_visible"]]
        time_limit = problem["time_limit_ms"] / 1000
    result = judge_engine.judge(language, req.code, visible + hidden,
                                reveal_count=len(visible), time_limit=time_limit)
    with db.connect() as conn:
        # Re-check the clock after judging: a submission that finishes after
        # the end still counts only if it started in time; we enforce on
        # record time to keep it strict and simple.
        contest = _get_contest(conn, contest_id)
        if contest_status(contest) == "ended":
            raise HTTPException(
                status_code=409,
                detail="Contest ended while judging. Submission not recorded.")
        cur = conn.execute(
            "INSERT INTO submissions (user_id, problem_id, language, code, verdict,"
            " passed, total, runtime_ms, memory_kb, source, contest_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'contest', ?)",
            (user["id"], problem["id"], language, req.code, result.verdict,
             result.passed, result.total, result.runtime_ms, result.memory_kb,
             contest_id))
        submission_id = cur.lastrowid
        percentile = (runtime_percentile(conn, problem["id"], result.runtime_ms)
                      if result.verdict == "Accepted" else None)
        flags = _check_similarity(conn, contest_id, submission_id, user["id"],
                                  problem["id"], language, req.code)
        board = contest_leaderboard(conn, contest)
    from dataclasses import asdict
    body = asdict(result)
    body.update({"submission_id": submission_id, "contest_id": contest_id,
                 "percentile": percentile, "similarity_flags": flags,
                 "leaderboard": board})
    return body


# --------------------------------------------------------------------------
# Similarity / plagiarism (token-based)
# --------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+|[^\sA-Za-z0-9_]")
_KEYWORDS = {
    "def", "return", "if", "else", "elif", "for", "while", "import", "from",
    "class", "public", "static", "void", "int", "long", "char", "double",
    "float", "bool", "boolean", "new", "using", "namespace", "include",
    "const", "let", "var", "function", "print", "println", "cout", "cin",
    "System", "String", "True", "False", "None", "true", "false", "null",
    "break", "continue", "pass", "in", "of", "and", "or", "not", "len",
}


def tokenize(code: str) -> list[str]:
    """Normalize code to a token stream: identifiers -> ID (keywords kept),
    numbers -> NUM, comments/strings stripped. Renaming variables or
    reformatting does not defeat the comparison."""
    code = re.sub(r"//[^\n]*|#[^\n]*|/\*.*?\*/", " ", code, flags=re.S)
    code = re.sub(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'', " STR ", code)
    tokens = []
    for tok in _TOKEN_RE.findall(code):
        if tok.isdigit():
            tokens.append("NUM")
        elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", tok):
            tokens.append(tok if tok in _KEYWORDS else "ID")
        else:
            tokens.append(tok)
    return tokens


def similarity(code_a: str, code_b: str, ngram: int = 5) -> float:
    """Jaccard similarity over token n-grams, 0..1."""
    def grams(code: str) -> Counter:
        toks = tokenize(code)
        if len(toks) < ngram:
            return Counter([tuple(toks)]) if toks else Counter()
        return Counter(tuple(toks[i:i + ngram])
                       for i in range(len(toks) - ngram + 1))
    a, b = grams(code_a), grams(code_b)
    if not a or not b:
        return 0.0
    inter = sum((a & b).values())
    union = sum((a | b).values())
    return round(inter / union, 4) if union else 0.0


SIMILARITY_THRESHOLD = 0.85


def _check_similarity(conn: sqlite3.Connection, contest_id: int,
                      submission_id: int, user_id: int, problem_id: int,
                      language: str, code: str) -> int:
    others = conn.execute(
        "SELECT id, code FROM submissions WHERE contest_id = ? AND problem_id = ? "
        "AND language = ? AND user_id IS NOT NULL AND user_id != ? AND id != ? "
        "AND verdict = 'Accepted'",
        (contest_id, problem_id, language, user_id, submission_id)).fetchall()
    created = 0
    for other in others:
        score = similarity(code, other["code"])
        if score >= SIMILARITY_THRESHOLD:
            a, b = sorted((submission_id, other["id"]))
            cur = conn.execute(
                "INSERT OR IGNORE INTO similarity_flags"
                " (contest_id, submission_a, submission_b, similarity)"
                " VALUES (?, ?, ?, ?)", (contest_id, a, b, score))
            created += cur.rowcount
    return created


@router.get("/api/admin/similarity-flags")
def admin_similarity_flags(request: Request, contest_id: int = 0) -> dict:
    require_admin(request)
    with db.connect() as conn:
        query = ("SELECT f.*, ua.username user_a, ub.username user_b, p.slug, "
                 "p.title, c.title contest_title FROM similarity_flags f "
                 "JOIN submissions sa ON sa.id = f.submission_a "
                 "JOIN submissions sb ON sb.id = f.submission_b "
                 "LEFT JOIN users ua ON ua.id = sa.user_id "
                 "LEFT JOIN users ub ON ub.id = sb.user_id "
                 "JOIN problems p ON p.id = sa.problem_id "
                 "LEFT JOIN contests c ON c.id = f.contest_id ")
        params: list[Any] = []
        if contest_id:
            query += "WHERE f.contest_id = ? "
            params.append(contest_id)
        query += "ORDER BY f.similarity DESC, f.id DESC LIMIT 200"
        rows = conn.execute(query, params).fetchall()
    return {"flags": [dict(r) for r in rows],
            "threshold": SIMILARITY_THRESHOLD}


# --------------------------------------------------------------------------
# Study plans + tags
# --------------------------------------------------------------------------

@router.get("/api/study-plans")
def list_study_plans(request: Request) -> dict:
    user = current_user(request)
    with db.connect() as conn:
        plans = conn.execute("SELECT * FROM study_plans ORDER BY id").fetchall()
        result = []
        for plan in plans:
            items = conn.execute(
                "SELECT spi.day, p.slug, p.title, p.difficulty FROM study_plan_items spi "
                "JOIN problems p ON p.id = spi.problem_id WHERE spi.plan_id = ? "
                "ORDER BY spi.day, spi.sort_order", (plan["id"],)).fetchall()
            solved_slugs = set()
            if user:
                solved_slugs = {r["slug"] for r in conn.execute(
                    "SELECT DISTINCT p.slug FROM submissions s "
                    "JOIN problems p ON p.id = s.problem_id "
                    "WHERE s.user_id = ? AND s.verdict = 'Accepted'",
                    (user["id"],)).fetchall()}
            item_list = [{**dict(i), "solved": i["slug"] in solved_slugs}
                         for i in items]
            result.append({
                "id": plan["id"], "slug": plan["slug"], "title": plan["title"],
                "description": plan["description"], "days": plan["days"],
                "total": len(item_list),
                "solved": sum(1 for i in item_list if i["solved"]),
                "items": item_list})
    return {"study_plans": result}


@router.get("/api/tags")
def list_tags() -> dict:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT tags_json, company_tags_json FROM problems "
            "WHERE is_published = 1").fetchall()
    topics, companies = Counter(), Counter()
    for r in rows:
        topics.update(db.loads(r["tags_json"], []))
        companies.update(db.loads(r["company_tags_json"], []))
    return {"topics": [{"tag": t, "count": c} for t, c in topics.most_common()],
            "company_tags": [{"tag": t, "count": c}
                             for t, c in companies.most_common()]}


# --------------------------------------------------------------------------
# Profile extras: heatmap, badges, topic chart, rating
# --------------------------------------------------------------------------

def compute_badges(solved_total: int, streak: int, contests_played: int,
                   contest_wins: int, hard_solved: int,
                   active_days: int) -> list[dict]:
    catalog = [
        ("first-solve", "First Solve", "Solve your first problem", solved_total >= 1),
        ("ten-solved", "Getting Serious", "Solve 10 problems", solved_total >= 10),
        ("fifty-solved", "Arena Regular", "Solve 50 problems", solved_total >= 50),
        ("streak-7", "7-Day Streak", "Submit on 7 consecutive days", streak >= 7),
        ("streak-30", "30-Day Streak", "Submit on 30 consecutive days", streak >= 30),
        ("hard-slayer", "Hard Slayer", "Solve 5 Hard problems", hard_solved >= 5),
        ("contestant", "Contestant", "Play your first contest", contests_played >= 1),
        ("champion", "Champion", "Win a contest", contest_wins >= 1),
        ("century-days", "100 Active Days", "Be active on 100 days", active_days >= 100),
    ]
    return [{"key": k, "name": n, "description": d, "earned": bool(e)}
            for k, n, d, e in catalog]


@router.get("/api/profile/extras")
def profile_extras(request: Request) -> dict:
    user = require_user(request)
    today = now_utc().date()
    with db.connect() as conn:
        day_rows = conn.execute(
            "SELECT date(created_at) d, COUNT(*) c FROM submissions "
            "WHERE user_id = ? AND created_at >= date('now', '-370 days') "
            "GROUP BY d", (user["id"],)).fetchall()
        heatmap = {r["d"]: r["c"] for r in day_rows}
        topic_rows = conn.execute(
            "SELECT p.tags_json FROM submissions s JOIN problems p "
            "ON p.id = s.problem_id WHERE s.user_id = ? AND s.verdict = 'Accepted' "
            "GROUP BY s.problem_id", (user["id"],)).fetchall()
        topics = Counter()
        for r in topic_rows:
            topics.update(db.loads(r["tags_json"], []))
        solved_total = conn.execute(
            "SELECT COUNT(DISTINCT problem_id) c FROM submissions "
            "WHERE user_id = ? AND verdict = 'Accepted'",
            (user["id"],)).fetchone()["c"]
        hard_solved = conn.execute(
            "SELECT COUNT(DISTINCT s.problem_id) c FROM submissions s "
            "JOIN problems p ON p.id = s.problem_id WHERE s.user_id = ? "
            "AND s.verdict = 'Accepted' AND p.difficulty = 'Hard'",
            (user["id"],)).fetchone()["c"]
        contests_played = conn.execute(
            "SELECT COUNT(*) c FROM contest_participants WHERE user_id = ?",
            (user["id"],)).fetchone()["c"]
        rating_history = conn.execute(
            "SELECT rh.old_rating, rh.new_rating, rh.created_at, c.title "
            "FROM rating_history rh LEFT JOIN contests c ON c.id = rh.contest_id "
            "WHERE rh.user_id = ? ORDER BY rh.id DESC LIMIT 20",
            (user["id"],)).fetchall()
        # Contest wins: rank 1 on a finished contest board.
        wins = 0
        finished = conn.execute(
            "SELECT c.* FROM contests c JOIN contest_participants cp "
            "ON cp.contest_id = c.id WHERE cp.user_id = ? AND c.ends_at < ?",
            (user["id"], fmt_dt(now_utc()))).fetchall()
        for contest in finished:
            board = contest_leaderboard(conn, contest)
            if board and board[0]["user_id"] == user["id"] and board[0]["score"] > 0:
                wins += 1
        fresh_user = conn.execute("SELECT rating FROM users WHERE id = ?",
                                  (user["id"],)).fetchone()
    active = set(heatmap)
    streak, cursor = 0, today
    if cursor.isoformat() not in active:
        cursor -= timedelta(days=1)
    while cursor.isoformat() in active:
        streak += 1
        cursor -= timedelta(days=1)
    return {
        "rating": fresh_user["rating"],
        "heatmap": heatmap,
        "active_days": len(active),
        "streak_days": streak,
        "solved_by_topic": [{"topic": t, "solved": c}
                            for t, c in topics.most_common()],
        "badges": compute_badges(solved_total, streak, contests_played, wins,
                                 hard_solved, len(active)),
        "contests_played": contests_played,
        "contest_wins": wins,
        "rating_history": [dict(r) for r in rating_history],
    }


# --------------------------------------------------------------------------
# Admin analytics + CSV export
# --------------------------------------------------------------------------

@router.get("/api/admin/analytics")
def admin_analytics(request: Request) -> dict:
    require_admin(request)
    with db.connect() as conn:
        per_problem = conn.execute(
            "SELECT p.slug, p.title, p.difficulty, COUNT(s.id) submissions, "
            "SUM(s.verdict = 'Accepted') accepted, "
            "COUNT(DISTINCT s.user_id) solvers "
            "FROM problems p LEFT JOIN submissions s ON s.problem_id = p.id "
            "GROUP BY p.id ORDER BY submissions DESC, p.title").fetchall()
        contests = conn.execute(
            "SELECT c.id, c.title, c.starts_at, c.ends_at, "
            "COUNT(DISTINCT cp.user_id) participants, "
            "(SELECT COUNT(*) FROM submissions s WHERE s.contest_id = c.id) "
            "contest_submissions "
            "FROM contests c LEFT JOIN contest_participants cp "
            "ON cp.contest_id = c.id GROUP BY c.id ORDER BY c.starts_at DESC"
        ).fetchall()
        flags = conn.execute("SELECT COUNT(*) c FROM similarity_flags").fetchone()["c"]
        by_language = conn.execute(
            "SELECT language, COUNT(*) c FROM submissions GROUP BY language "
            "ORDER BY c DESC").fetchall()
    return {
        "per_problem": [{
            "slug": r["slug"], "title": r["title"], "difficulty": r["difficulty"],
            "submissions": r["submissions"] or 0,
            "accepted": r["accepted"] or 0,
            "acceptance_rate": (round(r["accepted"] * 100 / r["submissions"], 1)
                                if r["submissions"] else None),
            "solvers": r["solvers"] or 0} for r in per_problem],
        "contests": [{**dict(r),
                      "status": contest_status(r)} for r in contests],
        "similarity_flags": flags,
        "by_language": [{"language": r["language"], "count": r["c"]}
                        for r in by_language],
    }


@router.get("/api/admin/submissions.csv")
def admin_submissions_csv(request: Request) -> Response:
    require_admin(request)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT s.id, s.created_at, u.username, p.slug, p.title, s.language,"
            " s.verdict, s.passed, s.total, s.runtime_ms, s.memory_kb, s.source,"
            " s.contest_id FROM submissions s JOIN problems p ON p.id = s.problem_id "
            "LEFT JOIN users u ON u.id = s.user_id ORDER BY s.id DESC").fetchall()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["id", "created_at", "username", "problem_slug",
                     "problem_title", "language", "verdict", "passed", "total",
                     "runtime_ms", "memory_kb", "source", "contest_id"])
    for r in rows:
        writer.writerow([r[k] for k in r.keys()])
    return Response(
        content=buffer.getvalue(), media_type="text/csv",
        headers={"Content-Disposition":
                 'attachment; filename="codearena-submissions.csv"'})
