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
import secrets
import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import auth as auth_mod
from . import db
from . import detect as detect_mod
from . import integrity as integrity_mod
from . import judge as judge_engine
from . import security as security_mod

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


def get_problem_or_404(conn: sqlite3.Connection, slug: str,
                       user: sqlite3.Row | None = None,
                       allow_draft: bool = False) -> sqlite3.Row:
    """Fetch a problem, hiding drafts (unpublished) from non-admins
    with a plain 404 — hints/editorial/discussion/percentile must not
    leak a draft's existence or content. Admins always see drafts.
    allow_draft is only for the contest-submit path after contest
    membership is verified: an admin may deliberately keep contest
    problems as drafts until the contest runs (students then cannot
    practise them beforehand, but can submit inside the contest)."""
    row = db.get_problem_row(conn, slug)
    if row is None or (not row["is_published"] and not allow_draft
                       and not (user and user["role"] == "admin")):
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
                       runtime_ms: int,
                       exclude_submission_id: int | None = None) -> dict | None:
    """'Beats X%' computed from Accepted submissions for this problem.
    Returns None when there is no data to compare against. Callers
    that just inserted the submission being measured pass
    exclude_submission_id so it is not compared against itself."""
    rows = conn.execute(
        "SELECT runtime_ms FROM submissions WHERE problem_id = ? "
        "AND verdict = 'Accepted' AND id != ? ORDER BY runtime_ms",
        (problem_id, exclude_submission_id or -1)).fetchall()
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
def problem_percentile(slug: str, runtime_ms: int, request: Request) -> dict:
    with db.connect() as conn:
        row = get_problem_or_404(conn, slug, current_user(request))
        return {"percentile": runtime_percentile(conn, row["id"], runtime_ms)}


# --------------------------------------------------------------------------
# Editorial + progressive hints
# --------------------------------------------------------------------------

@router.get("/api/problems/{slug}/hints")
def list_hints(slug: str, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        row = get_problem_or_404(conn, slug, user)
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
        row = get_problem_or_404(conn, slug, user)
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
        row = get_problem_or_404(conn, slug, user)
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
        row = get_problem_or_404(conn, slug, user)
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
        row = get_problem_or_404(conn, slug, user)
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
        if conn.execute(
                "SELECT d.id FROM discussion_posts d "
                "JOIN problems p ON p.id = d.problem_id WHERE d.id = ? "
                "AND (p.is_published = 1 OR ? = 'admin')",
                (post_id, user["role"])).fetchone() is None:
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
        row = conn.execute(
            "SELECT d.*, p.is_published FROM discussion_posts d "
            "JOIN problems p ON p.id = d.problem_id WHERE d.id = ?",
            (post_id,)).fetchone()
        if row is None or (not row["is_published"]
                           and user["role"] != "admin"):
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


class ProctoringIn(BaseModel):
    """Integrity Engine config. Proctoring is FIXED always-on for every
    contest (v5): enabled/enforce/camera/mic/fullscreen/copy-paste-block
    are not admin choices and any attempt to send weaker values is
    overridden server-side. The only tunable knob is max_warnings."""
    enabled: bool = True
    mode: Literal["monitor", "enforce"] = "enforce"
    max_warnings: int = Field(default=3, ge=1, le=20)
    camera_required: bool = True
    mic_required: bool = True
    identity_required: bool = True
    fullscreen_required: bool = True
    copy_paste: Literal["allow", "log", "block"] = "block"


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
    # Proctoring: flat fields (DB column names) or a nested `proctoring`
    # object with the short names; nested wins when both are sent.
    # Legacy flat fields are accepted for API compatibility but IGNORED
    # except max_warnings: proctoring cannot be weakened or disabled.
    proctoring_enabled: bool = True
    proctor_mode: Literal["monitor", "enforce"] = "enforce"
    proctor_max_warnings: int = Field(default=3, ge=1, le=20)
    proctor_camera_required: bool = True
    proctor_fullscreen_required: bool = True
    proctor_copy_paste: Literal["allow", "log", "block"] = "block"
    proctoring: ProctoringIn | None = None

    def proctoring_config(self) -> ProctoringIn:
        # FIXED always-on: whatever the client sent, the stored config
        # is enforce + camera + mic + identity + fullscreen + block.
        # Only max_warnings is honoured (nested wins over flat).
        mw = (self.proctoring.max_warnings if self.proctoring is not None
              else self.proctor_max_warnings)
        return ProctoringIn(max_warnings=mw)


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


def _proctor_config(row: sqlite3.Row) -> dict:
    """Integrity Engine config for a contest. ALWAYS-ON by design:
    every contest is proctored in enforce mode with camera, mic,
    identity snapshot, fullscreen and copy/paste blocked. The stored
    legacy columns are normalised in db.init_db and ignored here except
    max_warnings, the single admin-tunable knob."""
    keys = row.keys()
    mw = row["proctor_max_warnings"] if "proctor_max_warnings" in keys else 3
    return {
        "enabled": True, "always_on": True, "engine": "Integrity Engine",
        "mode": "enforce",
        "max_warnings": int(mw or 3),
        "camera_required": True, "mic_required": True,
        "identity_required": True, "fullscreen_required": True,
        "copy_paste": "block",
        "lock_score": integrity_mod.LOCK_SCORE,
        "heartbeat_seconds": 20,
    }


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
    status = contest_status(row)
    problem_list = [{"slug": p["slug"], "title": p["title"],
                     "difficulty": p["difficulty"],
                     "tags": db.loads(p["tags_json"], []),
                     "points": p["points"]} for p in problems]
    if status == "upcoming" and not (user and user["role"] == "admin"):
        # Mask title AND slug (and tags) until the contest starts, on
        # every surface that serialises a contest (list, detail, join).
        # Note: the problem statement itself is public practice content
        # — anyone who already knows a slug can practise it. Masking
        # hides the contest linkage; for a contest that must stay
        # secret, keep its problems as drafts (unpublished) until the
        # start — contest submit still works for joined students.
        problem_list = [{"slug": f"locked-{i + 1}",
                         "title": "Locked until contest starts",
                         "difficulty": p["difficulty"], "tags": [],
                         "points": p["points"]}
                        for i, p in enumerate(problem_list)]
    return {
        "id": row["id"], "slug": row["slug"], "title": row["title"],
        "description": row["description"], "starts_at": row["starts_at"],
        "ends_at": row["ends_at"],
        "duration_minutes": int((ends - starts).total_seconds() // 60),
        "penalty_minutes": row["penalty_minutes"],
        "freeze_minutes": row["freeze_minutes"],
        "is_published": bool(row["is_published"]),
        "status": status,
        "server_now": fmt_dt(now_utc()),
        "participants": participants, "joined": joined,
        "proctoring": _proctor_config(row),
        "problems": problem_list,
    }


def _get_contest(conn: sqlite3.Connection, contest_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM contests WHERE id = ?",
                       (contest_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Contest not found.")
    return row


def _get_visible_contest(conn: sqlite3.Connection, contest_id: int,
                         user: sqlite3.Row | None) -> sqlite3.Row:
    """Contest fetch for student-facing endpoints: an unpublished
    contest is a plain 404 for non-admins (join, leaderboard, submit
    and proctoring included — not just the detail page)."""
    row = _get_contest(conn, contest_id)
    if not row["is_published"] and not (user and user["role"] == "admin"):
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
        row = _get_visible_contest(conn, contest_id, user)
        # Upcoming problem titles/slugs are masked in _contest_dict.
        return {"contest": _contest_dict(conn, row, user)}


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
            problem_rows.append((get_problem_or_404(conn, item.slug, admin),
                             item.points))
        proctor = req.proctoring_config()
        cur = conn.execute(
            "INSERT INTO contests (slug, title, description, starts_at, ends_at,"
            " penalty_minutes, freeze_minutes, is_published, created_by,"
            " proctoring_enabled, proctor_mode, proctor_max_warnings,"
            " proctor_camera_required, proctor_fullscreen_required,"
            " proctor_copy_paste)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (req.slug.strip().lower(), req.title, req.description, fmt_dt(starts),
             fmt_dt(ends), req.penalty_minutes, req.freeze_minutes,
             int(req.is_published), admin["id"],
             int(proctor.enabled), proctor.mode, proctor.max_warnings,
             int(proctor.camera_required), int(proctor.fullscreen_required),
             proctor.copy_paste))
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
        row = _get_visible_contest(conn, contest_id, user)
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


def _board_for_viewer(conn: sqlite3.Connection, contest: sqlite3.Row,
                      user: sqlite3.Row | None) -> tuple[list[dict], bool, str]:
    """Leaderboard as this viewer may see it. During the freeze window
    non-admins get the board as of the freeze moment — this MUST be
    used for every board handed to a student, including the board in
    the contest-submit response (returning the live board there would
    bypass the freeze completely). Admins always see the live board."""
    status = contest_status(contest)
    if status == "running" and contest["freeze_minutes"]:
        freeze_at = parse_dt(contest["ends_at"]) - timedelta(
            minutes=contest["freeze_minutes"])
        if now_utc() >= freeze_at and not (user and user["role"] == "admin"):
            return _leaderboard_as_of(conn, contest, freeze_at), True, status
    board = contest_leaderboard(conn, contest)
    if status == "ended":
        _finalize_rating(conn, contest, board)
        board = contest_leaderboard(conn, contest)
    return board, False, status


@router.get("/api/contests/{contest_id}/leaderboard")
def get_leaderboard(contest_id: int, request: Request) -> dict:
    user = current_user(request)
    with db.connect() as conn:
        contest = _get_visible_contest(conn, contest_id, user)
        board, frozen, status = _board_for_viewer(conn, contest, user)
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


# --------------------------------------------------------------------------
# Integrity Engine — always-on contest proctoring (v5)
#
# FIXED, not optional: every contest is proctored in enforce mode with
# camera + mic + identity snapshot + fullscreen + copy/paste blocked.
# Admins may only tune max_warnings. Practice is never proctored.
# All detection runs on the student's device; only events (never video
# or audio) reach the server. The server computes an explainable
# integrity score (app/integrity.py), auto-locks at score < 50 or when
# warning episodes reach max_warnings, and detects client tampering
# via rotating-nonce heartbeats with sequence numbers.
# --------------------------------------------------------------------------

PROCTOR_EVENT_TYPES = integrity_mod.ALL_EVENT_TYPES
PROCTOR_RATE_LIMIT_PER_MINUTE = 120
HEARTBEAT_GAP_SECONDS = 75          # client beats every 20s
CLOCK_SKEW_LIMIT_SECONDS = 120


def proctor_severity(event_type: str, config: dict | None = None) -> str:
    return integrity_mod.severity(event_type)


def _proctor_session(conn, contest_id, user_id):
    return conn.execute(
        "SELECT * FROM proctor_sessions WHERE contest_id = ? AND user_id = ?",
        (contest_id, user_id)).fetchone()


def _student_events(conn, contest_id, user_id):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM proctor_events WHERE contest_id = ? AND user_id = ?"
        " ORDER BY id", (contest_id, user_id)).fetchall()]


def _integrity_for(conn, contest, user_id, decay=True):
    events = _student_events(conn, contest["id"], user_id)
    result = integrity_mod.score_events(events, now=now_utc(), decay=decay)
    result["events"] = events
    return result


def _maybe_lock(conn, contest, user_id, integrity):
    """Auto-lock: score below threshold OR warning episodes at limit.
    Lock is sticky; returns (locked, reason)."""
    config = _proctor_config(contest)
    session = _proctor_session(conn, contest["id"], user_id)
    if session is not None and session["locked"]:
        return True, session["lock_reason"] or "Locked by Integrity Engine."
    reason = ""
    if integrity["score"] < integrity_mod.LOCK_SCORE:
        reason = (f"Integrity score {integrity['score']} fell below "
                  f"{int(integrity_mod.LOCK_SCORE)}.")
    elif integrity["warning_episodes"] >= config["max_warnings"]:
        reason = (f"Warning limit reached "
                  f"({integrity['warning_episodes']}/{config['max_warnings']} episodes).")
    if reason:
        conn.execute(
            "INSERT INTO proctor_sessions (contest_id, user_id, locked,"
            " locked_at, lock_reason) VALUES (?, ?, 1, datetime('now'), ?)"
            " ON CONFLICT(contest_id, user_id) DO UPDATE SET locked = 1,"
            " locked_at = COALESCE(proctor_sessions.locked_at,"
            " excluded.locked_at), lock_reason = excluded.lock_reason",
            (contest["id"], user_id, reason))
        return True, reason
    return False, ""


def _sync_session_score(conn, contest, user_id, integrity, locked):
    band = integrity_mod.band_for(integrity["score"], locked)
    conn.execute(
        "INSERT INTO proctor_sessions (contest_id, user_id, integrity_score,"
        " band) VALUES (?, ?, ?, ?)"
        " ON CONFLICT(contest_id, user_id) DO UPDATE SET"
        " integrity_score = excluded.integrity_score, band = excluded.band",
        (contest["id"], user_id, integrity["score"], band))
    return band


def _record_event(conn, contest_id, user_id, event_type, detail="",
                  seq=None, client_ts=None, meta=None):
    cur = conn.execute(
        "INSERT INTO proctor_events (contest_id, user_id, event_type, detail,"
        " severity, seq, client_ts, weight, meta_json)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (contest_id, user_id, event_type, (detail or "")[:500],
         integrity_mod.severity(event_type), seq, client_ts,
         integrity_mod.EVENT_WEIGHTS.get(event_type, 0),
         json.dumps(meta or {})))
    return cur.lastrowid


def _proctor_state(conn, contest, user_id, with_breakdown=False):
    config = _proctor_config(contest)
    session = _proctor_session(conn, contest["id"], user_id)
    integrity = _integrity_for(conn, contest, user_id)
    locked = bool(session and session["locked"])
    warnings = sum(1 for e in integrity["events"]
                   if e["severity"] == "warning")
    messages = [dict(r) for r in conn.execute(
        "SELECT id, kind, body, created_at FROM proctor_messages"
        " WHERE contest_id = ? AND user_id = ? AND seen_at IS NULL"
        " ORDER BY id", (contest["id"], user_id)).fetchall()]
    state = {
        "contest_id": contest["id"], "proctoring": config,
        "mode": "enforce", "always_on": True,
        "max_warnings": config["max_warnings"],
        "warning_count": warnings,
        "warning_episodes": integrity["warning_episodes"],
        "remaining_warnings": max(
            0, config["max_warnings"] - integrity["warning_episodes"]),
        "total_events": len(integrity["events"]),
        "integrity_score": integrity["score"],
        "band": integrity_mod.band_for(integrity["score"], locked),
        "lock_score": integrity_mod.LOCK_SCORE,
        "consented": bool(session and session["consented_at"]),
        "consented_at": session["consented_at"] if session else None,
        "precheck": db.loads(session["precheck_json"], {}) if session else {},
        "locked": locked,
        "locked_at": session["locked_at"] if session else None,
        "lock_reason": (session["lock_reason"] if session else "") or "",
        "last_heartbeat_at": session["last_heartbeat_at"] if session else None,
        "current_problem": (session["current_problem"] if session else "") or "",
        "messages": messages,
    }
    if with_breakdown:
        state["score_breakdown"] = integrity["episodes"]
        state["total_deduction"] = integrity["total_deduction"]
    return state


def _proctor_submit_guard(conn, contest, user):
    """Every contest submission requires a passed pre-check and an
    unlocked Integrity Engine session. Admins are exempt (they run the
    contest); practice submissions never reach this guard."""
    if user["role"] == "admin":
        return
    session = _proctor_session(conn, contest["id"], user["id"])
    if session is not None and session["locked"]:
        raise HTTPException(
            status_code=403,
            detail="You are locked by the Integrity Engine: "
                   + (session["lock_reason"] or "warning limit reached.")
                   + " Submissions are closed for this contest.")
    if session is None or not session["consented_at"]:
        raise HTTPException(
            status_code=403,
            detail="Integrity Engine pre-check is required before "
                   "submitting. Complete camera, mic, identity and "
                   "fullscreen checks first.")


class ProctorConsentIn(BaseModel):
    precheck: dict[str, Any] = Field(default_factory=dict)


@router.post("/api/contests/{contest_id}/proctor/consent")
def proctor_consent(contest_id: int, req: ProctorConsentIn, request: Request):
    user = require_user(request)
    if len(json.dumps(req.precheck)) > 4_000:
        raise HTTPException(status_code=422, detail="Precheck payload too large.")
    with db.connect() as conn:
        contest = _get_visible_contest(conn, contest_id, user)
        # Mandatory pre-check: no pass, no entry. Every signal true.
        required = ("camera", "mic", "fullscreen", "identity", "consent")
        missing = [k for k in required if not req.precheck.get(k)]
        if missing:
            raise HTTPException(
                status_code=422,
                detail="Integrity Engine pre-check incomplete: "
                       + ", ".join(missing) + " required. Proctoring is "
                       "always-on for every contest and cannot be skipped.")
        if contest_status(contest) == "ended":
            raise HTTPException(status_code=409, detail="This contest has ended.")
        joined = conn.execute(
            "SELECT 1 FROM contest_participants WHERE contest_id = ? AND user_id = ?",
            (contest_id, user["id"])).fetchone()
        if not joined and user["role"] != "admin":
            raise HTTPException(status_code=403,
                                detail="Join the contest before the pre-check.")
        existing = _proctor_session(conn, contest_id, user["id"])
        already = bool(existing and existing["consented_at"])
        nonce = secrets.token_hex(16)
        conn.execute(
            "INSERT INTO proctor_sessions (contest_id, user_id, consented_at,"
            " precheck_json, heartbeat_nonce, last_seq)"
            " VALUES (?, ?, datetime('now'), ?, ?, 0)"
            " ON CONFLICT(contest_id, user_id) DO UPDATE SET"
            " consented_at = COALESCE(proctor_sessions.consented_at,"
            " excluded.consented_at), precheck_json = excluded.precheck_json,"
            " heartbeat_nonce = excluded.heartbeat_nonce, last_seq = 0",
            (contest_id, user["id"], json.dumps(req.precheck), nonce))
        if not already:
            _record_event(conn, contest_id, user["id"], "consent")
            _record_event(conn, contest_id, user["id"], "precheck_passed",
                          "camera+mic+fullscreen+identity")
            _record_event(conn, contest_id, user["id"], "identity_verified",
                          "snapshot captured and hashed on device")
        state = _proctor_state(conn, contest, user["id"], with_breakdown=True)
    return {"ok": True, "already_consented": already,
            "heartbeat_nonce": nonce, "heartbeat_seconds": 20, **state}


class ProctorEventIn(BaseModel):
    event_type: str = Field(max_length=60)
    detail: str = Field(default="", max_length=500)
    seq: int | None = Field(default=None, ge=0)
    client_ts: str | None = Field(default=None, max_length=40)
    meta: dict[str, Any] = Field(default_factory=dict)


@router.post("/api/contests/{contest_id}/proctor/events")
def proctor_event(contest_id: int, req: ProctorEventIn, request: Request):
    user = require_user(request)
    if req.event_type not in integrity_mod.EVENT_WEIGHTS:
        raise HTTPException(status_code=422,
                            detail=f"Unknown proctoring event: {req.event_type}")
    if len(json.dumps(req.meta)) > 2_000:
        raise HTTPException(status_code=422, detail="Event meta too large.")
    with db.connect() as conn:
        contest = _get_visible_contest(conn, contest_id, user)
        status = contest_status(contest)
        if status != "running":
            raise HTTPException(
                status_code=409,
                detail=f"Contest is {status}; proctoring events are only "
                       "accepted while it is running.")
        joined = conn.execute(
            "SELECT 1 FROM contest_participants WHERE contest_id = ? AND user_id = ?",
            (contest_id, user["id"])).fetchone()
        if not joined:
            raise HTTPException(
                status_code=403,
                detail="Only contest participants can send proctoring events.")
        recent = conn.execute(
            "SELECT COUNT(*) c FROM proctor_events WHERE contest_id = ?"
            " AND user_id = ? AND event_type NOT IN"
            " ('consent', 'precheck_passed', 'identity_verified')"
            " AND created_at > datetime('now', '-60 seconds')",
            (contest_id, user["id"])).fetchone()["c"]
        if recent >= PROCTOR_RATE_LIMIT_PER_MINUTE:
            raise HTTPException(
                status_code=429,
                detail="Too many proctoring events. Slow down and retry.")
        event_id = _record_event(conn, contest_id, user["id"], req.event_type,
                                 req.detail.strip(), seq=req.seq,
                                 client_ts=req.client_ts, meta=req.meta)
        integrity = _integrity_for(conn, contest, user["id"])
        locked, reason = _maybe_lock(conn, contest, user["id"], integrity)
        _sync_session_score(conn, contest, user["id"], integrity, locked)
        state = _proctor_state(conn, contest, user["id"], with_breakdown=True)
    return {"ok": True, "event_id": event_id, "event_type": req.event_type,
            "severity": integrity_mod.severity(req.event_type),
            "label": integrity_mod.EVENT_LABELS.get(req.event_type, req.event_type),
            **state}


class ProctorHeartbeatIn(BaseModel):
    seq: int = Field(ge=1)
    nonce: str = Field(min_length=8, max_length=128)
    client_ts: str | None = Field(default=None, max_length=40)
    current_problem: str = Field(default="", max_length=120)
    signals: dict[str, Any] = Field(default_factory=dict)


@router.post("/api/contests/{contest_id}/proctor/heartbeat")
def proctor_heartbeat(contest_id: int, req: ProctorHeartbeatIn,
                      request: Request):
    """Anti-tamper heartbeat: rotating nonce (replay = flagged),
    monotonic sequence (gap = flagged), server-side gap detection
    (client killed/disabled = flagged), clock-skew check."""
    user = require_user(request)
    with db.connect() as conn:
        contest = _get_visible_contest(conn, contest_id, user)
        if contest_status(contest) != "running":
            raise HTTPException(status_code=409,
                                detail="Contest is not running.")
        session = _proctor_session(conn, contest_id, user["id"])
        if session is None or not session["consented_at"]:
            raise HTTPException(status_code=403,
                                detail="Complete the pre-check first.")
        now = now_utc()
        tamper = []
        if not session["heartbeat_nonce"] or not secrets.compare_digest(
                str(session["heartbeat_nonce"]), req.nonce):
            tamper.append(("nonce_mismatch", "heartbeat nonce replay/mismatch"))
        last_seq = session["last_seq"] or 0
        if req.seq <= last_seq:
            tamper.append(("seq_gap", f"sequence replay {req.seq} <= {last_seq}"))
        elif req.seq > last_seq + 1:
            tamper.append(("seq_gap",
                           f"sequence jumped {last_seq} -> {req.seq}"))
        if session["last_heartbeat_at"]:
            last = datetime.strptime(session["last_heartbeat_at"],
                                     "%Y-%m-%d %H:%M:%S")
            gap = (now - last).total_seconds()
            if gap > HEARTBEAT_GAP_SECONDS:
                tamper.append(("heartbeat_gap",
                               f"no heartbeat for {int(gap)}s"))
        if req.client_ts:
            try:
                client_now = datetime.strptime(
                    req.client_ts.replace("T", " ")[:19], "%Y-%m-%d %H:%M:%S")
                skew = abs((now - client_now).total_seconds())
                if skew > CLOCK_SKEW_LIMIT_SECONDS:
                    tamper.append(("clock_skew", f"clock skew {int(skew)}s"))
            except ValueError:
                pass
        for etype, detail in tamper:
            _record_event(conn, contest_id, user["id"], etype, detail,
                          seq=req.seq, client_ts=req.client_ts)
        next_nonce = secrets.token_hex(16)
        conn.execute(
            "UPDATE proctor_sessions SET heartbeat_nonce = ?, last_seq = ?,"
            " last_heartbeat_at = ?, current_problem = ?, signals_json = ?"
            " WHERE contest_id = ? AND user_id = ?",
            (next_nonce, max(req.seq, last_seq), fmt_dt(now),
             req.current_problem[:120], json.dumps(req.signals)[:2000],
             contest_id, user["id"]))
        integrity = _integrity_for(conn, contest, user["id"])
        locked, _reason = _maybe_lock(conn, contest, user["id"], integrity)
        _sync_session_score(conn, contest, user["id"], integrity, locked)
        state = _proctor_state(conn, contest, user["id"], with_breakdown=True)
        if state["messages"]:
            conn.execute(
                "UPDATE proctor_messages SET seen_at = datetime('now')"
                " WHERE contest_id = ? AND user_id = ? AND seen_at IS NULL",
                (contest_id, user["id"]))
    return {"ok": True, "next_nonce": next_nonce,
            "server_now": fmt_dt(now), "tamper_events": [t for t, _ in tamper],
            **state}


@router.get("/api/contests/{contest_id}/proctor/status")
def proctor_status(contest_id: int, request: Request):
    user = require_user(request)
    with db.connect() as conn:
        contest = _get_visible_contest(conn, contest_id, user)
        state = _proctor_state(conn, contest, user["id"], with_breakdown=True)
        state["joined"] = bool(conn.execute(
            "SELECT 1 FROM contest_participants WHERE contest_id = ? AND user_id = ?",
            (contest_id, user["id"])).fetchone())
        state["contest_status"] = contest_status(contest)
    return state


def _integrity_student_rows(conn, contest):
    """Per-student integrity summary shared by live monitor + report."""
    config = _proctor_config(contest)
    people = conn.execute(
        "SELECT u.id, u.username, u.display_name FROM users u WHERE u.id IN ("
        " SELECT user_id FROM contest_participants WHERE contest_id = ?"
        " UNION SELECT user_id FROM proctor_sessions WHERE contest_id = ?"
        " UNION SELECT user_id FROM proctor_events WHERE contest_id = ?)",
        (contest["id"], contest["id"], contest["id"])).fetchall()
    participants = {r["user_id"] for r in conn.execute(
        "SELECT user_id FROM contest_participants WHERE contest_id = ?",
        (contest["id"],)).fetchall()}
    sessions = {r["user_id"]: r for r in conn.execute(
        "SELECT * FROM proctor_sessions WHERE contest_id = ?",
        (contest["id"],)).fetchall()}
    similarity_counts = {r["user_id"]: r["c"] for r in conn.execute(
        "SELECT s.user_id, COUNT(*) c FROM similarity_flags f"
        " JOIN submissions s ON s.id IN (f.submission_a, f.submission_b)"
        " WHERE f.contest_id = ? AND s.user_id IS NOT NULL"
        " GROUP BY s.user_id", (contest["id"],)).fetchall()}
    solved = {r["user_id"]: r["c"] for r in conn.execute(
        "SELECT user_id, COUNT(DISTINCT problem_id) c FROM submissions"
        " WHERE contest_id = ? AND verdict = 'Accepted' AND user_id IS NOT NULL"
        " GROUP BY user_id", (contest["id"],)).fetchall()}
    now = now_utc()
    students = []
    for person in people:
        integrity = _integrity_for(conn, contest, person["id"])
        session = sessions.get(person["id"])
        locked = bool(session and session["locked"])
        events = integrity["events"]
        counts: dict[str, int] = {}
        for e in events:
            counts[e["event_type"]] = counts.get(e["event_type"], 0) + 1
        warnings = sum(1 for e in events if e["severity"] == "warning")
        sim = similarity_counts.get(person["id"], 0)
        heartbeat_age = None
        if session and session["last_heartbeat_at"]:
            heartbeat_age = int((now - datetime.strptime(
                session["last_heartbeat_at"], "%Y-%m-%d %H:%M:%S")
            ).total_seconds())
        last_event = events[-1] if events else None
        students.append({
            "user_id": person["id"], "username": person["username"],
            "display_name": person["display_name"] or person["username"],
            "joined": person["id"] in participants,
            "integrity_score": integrity["score"],
            "band": integrity_mod.band_for(integrity["score"], locked),
            "warnings": warnings,
            "warning_episodes": integrity["warning_episodes"],
            "max_warnings": config["max_warnings"],
            "total_events": len(events), "event_counts": counts,
            "score_breakdown": integrity["episodes"],
            "total_deduction": integrity["total_deduction"],
            "consented": bool(session and session["consented_at"]),
            "consented_at": session["consented_at"] if session else None,
            "precheck": db.loads(session["precheck_json"], {}) if session else {},
            "locked": locked,
            "locked_at": session["locked_at"] if session else None,
            "lock_reason": (session["lock_reason"] if session else "") or "",
            "similarity_flags": sim,
            "flagged": bool(locked or sim > 0 or integrity["score"] < 85),
            "current_problem": (session["current_problem"] if session else "") or "",
            "signals": db.loads(session["signals_json"], {}) if session else {},
            "last_heartbeat_at": session["last_heartbeat_at"] if session else None,
            "heartbeat_age_seconds": heartbeat_age,
            "heartbeat_stale": bool(
                contest_status(contest) == "running"
                and session and session["consented_at"]
                and (heartbeat_age is None
                     or heartbeat_age > HEARTBEAT_GAP_SECONDS)),
            "last_event": ({k: last_event[k] for k in
                            ("id", "event_type", "detail", "severity",
                             "created_at")} if last_event else None),
            "last_event_at": last_event["created_at"] if last_event else None,
            "solved": solved.get(person["id"], 0),
            "typing_summary": {
                k: counts.get(k, 0) for k in
                ("typing_burst", "inhuman_typing", "code_chunk", "paste")},
            "recommendation": integrity_mod.recommendation(
                integrity["score"], locked, sim,
                integrity["warning_episodes"]),
        })
    band_order = {"Locked": 0, "Flagged": 1, "Watch": 2, "Clean": 3}
    students.sort(key=lambda s: (band_order.get(s["band"], 9),
                                 s["integrity_score"], s["username"]))
    return students


@router.get("/api/admin/contests/{contest_id}/integrity-live")
def admin_integrity_live(contest_id: int, request: Request):
    """Real-time monitoring feed (admin polls; flagged students first)."""
    require_admin(request)
    with db.connect() as conn:
        contest = _get_contest(conn, contest_id)
        students = _integrity_student_rows(conn, contest)
    return {
        "contest": {"id": contest["id"], "title": contest["title"],
                    "status": contest_status(contest),
                    "proctoring": _proctor_config(contest)},
        "server_now": fmt_dt(now_utc()),
        "summary": {
            "students": len(students),
            "clean": sum(1 for s in students if s["band"] == "Clean"),
            "watch": sum(1 for s in students if s["band"] == "Watch"),
            "flagged": sum(1 for s in students if s["band"] == "Flagged"),
            "locked": sum(1 for s in students if s["band"] == "Locked"),
            "heartbeat_stale": sum(1 for s in students
                                   if s["heartbeat_stale"]),
        },
        "students": students,
    }


class AdminProctorActionIn(BaseModel):
    action: Literal["warn", "message", "lock", "unlock"]
    body: str = Field(default="", max_length=500)


@router.post("/api/admin/contests/{contest_id}/proctor/{user_id}/action")
def admin_proctor_action(contest_id: int, user_id: int,
                         req: AdminProctorActionIn, request: Request):
    require_admin(request)
    with db.connect() as conn:
        contest = _get_contest(conn, contest_id)
        target = conn.execute("SELECT id FROM users WHERE id = ?",
                              (user_id,)).fetchone()
        if target is None:
            raise HTTPException(status_code=404, detail="Student not found.")
        body = req.body.strip()
        if req.action == "warn":
            _record_event(conn, contest_id, user_id, "admin_warning",
                          body or "Warning issued by admin")
            conn.execute(
                "INSERT INTO proctor_messages (contest_id, user_id, kind, body)"
                " VALUES (?, ?, 'warning', ?)",
                (contest_id, user_id,
                 body or "Admin warning: stay within contest rules."))
        elif req.action == "message":
            if not body:
                raise HTTPException(status_code=422,
                                    detail="Message body required.")
            _record_event(conn, contest_id, user_id, "admin_message", body)
            conn.execute(
                "INSERT INTO proctor_messages (contest_id, user_id, kind, body)"
                " VALUES (?, ?, 'message', ?)", (contest_id, user_id, body))
        elif req.action == "lock":
            reason = body or "Locked by admin."
            conn.execute(
                "INSERT INTO proctor_sessions (contest_id, user_id, locked,"
                " locked_at, lock_reason) VALUES (?, ?, 1, datetime('now'), ?)"
                " ON CONFLICT(contest_id, user_id) DO UPDATE SET locked = 1,"
                " locked_at = COALESCE(proctor_sessions.locked_at,"
                " excluded.locked_at), lock_reason = excluded.lock_reason",
                (contest_id, user_id, reason))
            conn.execute(
                "INSERT INTO proctor_messages (contest_id, user_id, kind, body)"
                " VALUES (?, ?, 'lock', ?)", (contest_id, user_id, reason))
        else:  # unlock
            conn.execute(
                "UPDATE proctor_sessions SET locked = 0, locked_at = NULL,"
                " lock_reason = '' WHERE contest_id = ? AND user_id = ?",
                (contest_id, user_id))
            conn.execute(
                "INSERT INTO proctor_messages (contest_id, user_id, kind, body)"
                " VALUES (?, ?, 'unlock', ?)",
                (contest_id, user_id, body or "Admin unlocked your contest."))
        integrity = _integrity_for(conn, contest, user_id)
        locked, _r = (False, "") if req.action == "unlock" else \
            _maybe_lock(conn, contest, user_id, integrity)
        _sync_session_score(conn, contest, user_id, integrity, locked)
        state = _proctor_state(conn, contest, user_id, with_breakdown=True)
    return {"ok": True, "action": req.action, "user_id": user_id, **state}


@router.get("/api/admin/contests/{contest_id}/proctor-report")
def admin_proctor_report(contest_id: int, request: Request):
    require_admin(request)
    with db.connect() as conn:
        contest = _get_contest(conn, contest_id)
        students = _integrity_student_rows(conn, contest)
        events = conn.execute(
            "SELECT e.id, e.user_id, u.username, e.event_type, e.detail,"
            " e.severity, e.weight, e.seq, e.created_at FROM proctor_events e"
            " JOIN users u ON u.id = e.user_id WHERE e.contest_id = ?"
            " ORDER BY e.id DESC LIMIT 1000", (contest_id,)).fetchall()
        flags = conn.execute(
            "SELECT f.*, ua.username user_a, ub.username user_b, p.slug,"
            " p.title, c.title contest_title FROM similarity_flags f"
            " JOIN submissions sa ON sa.id = f.submission_a"
            " JOIN submissions sb ON sb.id = f.submission_b"
            " LEFT JOIN users ua ON ua.id = sa.user_id"
            " LEFT JOIN users ub ON ub.id = sb.user_id"
            " JOIN problems p ON p.id = sa.problem_id"
            " LEFT JOIN contests c ON c.id = f.contest_id"
            " WHERE f.contest_id = ?"
            " ORDER BY f.similarity DESC, f.id DESC LIMIT 200",
            (contest_id,)).fetchall()
    return {
        "contest": {"id": contest["id"], "slug": contest["slug"],
                    "title": contest["title"],
                    "status": contest_status(contest),
                    "starts_at": contest["starts_at"],
                    "ends_at": contest["ends_at"],
                    "proctoring": _proctor_config(contest)},
        "summary": {
            "participants": sum(1 for s in students if s["joined"]),
            "students": len(students),
            "consented": sum(1 for s in students if s["consented"]),
            "locked": sum(1 for s in students if s["locked"]),
            "flagged": sum(1 for s in students if s["flagged"]),
            "total_events": sum(s["total_events"] for s in students),
            "total_warnings": sum(s["warnings"] for s in students),
        },
        "students": students,
        "events": [dict(e) for e in events],
        "similarity_flags": [dict(f) for f in flags],
        "similarity_threshold": SIMILARITY_THRESHOLD,
        "event_labels": integrity_mod.EVENT_LABELS,
    }


@router.get("/api/admin/contests/{contest_id}/integrity-report")
def admin_integrity_report_export(contest_id: int, request: Request,
                                  format: str = "json"):
    """Post-contest integrity report, exportable as JSON or CSV."""
    require_admin(request)
    with db.connect() as conn:
        contest = _get_contest(conn, contest_id)
        students = _integrity_student_rows(conn, contest)
    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["username", "display_name", "integrity_score",
                         "band", "warning_episodes", "warnings",
                         "total_events", "similarity_flags", "locked",
                         "lock_reason", "solved", "recommendation",
                         "score_breakdown"])
        for s in students:
            breakdown = "; ".join(
                f"{ep['event_type']} x{ep['count']} (-{ep['points']})"
                for ep in s["score_breakdown"])
            writer.writerow([s["username"], s["display_name"],
                             s["integrity_score"], s["band"],
                             s["warning_episodes"], s["warnings"],
                             s["total_events"], s["similarity_flags"],
                             int(s["locked"]), s["lock_reason"], s["solved"],
                             s["recommendation"], breakdown])
        return Response(
            content=buf.getvalue(), media_type="text/csv",
            headers={"Content-Disposition":
                     f'attachment; filename="integrity-contest-{contest_id}.csv"'})
    return {"contest": {"id": contest["id"], "title": contest["title"],
                        "status": contest_status(contest)},
            "generated_at": fmt_dt(now_utc()), "students": students}


@router.post("/api/contests/{contest_id}/submit")
def contest_submit(contest_id: int, req: ContestSubmitIn,
                   request: Request) -> dict:
    user = require_user(request)
    language = resolve_language(req.language, req.code)
    with db.connect() as conn:
        contest = _get_visible_contest(conn, contest_id, user)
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
        _proctor_submit_guard(conn, contest, user)
        # Draft problems deliberately placed in this contest by an admin
        # are submittable by joined students (allow_draft), but a draft
        # that is NOT in the contest stays a plain 404.
        problem = get_problem_or_404(conn, req.problem_slug, user,
                                     allow_draft=True)
        in_contest = conn.execute(
            "SELECT points FROM contest_problems WHERE contest_id = ? AND problem_id = ?",
            (contest_id, problem["id"])).fetchone()
        if in_contest is None:
            if not problem["is_published"] and user["role"] != "admin":
                raise HTTPException(
                    status_code=404,
                    detail=f"Problem not found: {req.problem_slug}")
            raise HTTPException(status_code=422,
                                detail="This problem is not part of the contest.")
        tests = db.get_tests(conn, problem["id"])
        visible = [{"input": t["input"], "output": t["expected_output"]}
                   for t in tests if t["is_visible"]]
        hidden = [{"input": t["input"], "output": t["expected_output"]}
                  for t in tests if not t["is_visible"]]
        time_limit = problem["time_limit_ms"] / 1000
    try:
        with security_mod.judge_slot(request, user):
            result = judge_engine.judge(language, req.code, visible + hidden,
                                        reveal_count=len(visible),
                                        time_limit=time_limit)
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=exc.status_code,
                            detail=exc.message) from exc
    with db.connect() as conn:
        # Re-check the clock after judging: a submission that finishes after
        # the end still counts only if it started in time; we enforce on
        # record time to keep it strict and simple.
        contest = _get_visible_contest(conn, contest_id, user)
        if contest_status(contest) == "ended":
            raise HTTPException(
                status_code=409,
                detail="Contest ended while judging. Submission not recorded.")
        # A lock landing while judging (events from the same student)
        # also stops the submission from being recorded.
        _proctor_submit_guard(conn, contest, user)
        cur = conn.execute(
            "INSERT INTO submissions (user_id, problem_id, language, code, verdict,"
            " passed, total, runtime_ms, memory_kb, source, contest_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'contest', ?)",
            (user["id"], problem["id"], language, req.code, result.verdict,
             result.passed, result.total, result.runtime_ms, result.memory_kb,
             contest_id))
        submission_id = cur.lastrowid
        percentile = (runtime_percentile(conn, problem["id"],
                                         result.runtime_ms,
                                         exclude_submission_id=submission_id)
                      if result.verdict == "Accepted" else None)
        flags = _check_similarity(conn, contest_id, submission_id, user["id"],
                                  problem["id"], language, req.code)
        # Freeze-aware: the submit response must not bypass the freeze.
        board, frozen, _status = _board_for_viewer(conn, contest, user)
    from dataclasses import asdict
    body = asdict(result)
    body.update({"submission_id": submission_id, "contest_id": contest_id,
                 "percentile": percentile, "similarity_flags": flags,
                 "leaderboard": board, "frozen": frozen})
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
                "AND (p.is_published = 1 OR ? = 'admin') "
                "ORDER BY spi.day, spi.sort_order",
                (plan["id"], user["role"] if user else "")).fetchall()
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
        writer.writerow([security_mod.csv_safe_cell(r[k]) for k in r.keys()])
    return Response(
        content=buffer.getvalue(), media_type="text/csv",
        headers={"Content-Disposition":
                 'attachment; filename="codearena-submissions.csv"'})
