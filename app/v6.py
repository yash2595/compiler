"""CodeArena v6 practice layer: visual dry-run, code analyzer,
Hinglish mentor hints, daily problem, XP/levels, activity feed and
1v1 battles.

Practice help only — contests/proctoring are untouched. Hidden test
data never appears in any response here: battle judging runs with
``reveal_count=0`` and only the passed *count* is returned.

Auth follows the app/platform.py pattern (session cookie via
app.auth). Everything requires login except GET /api/daily and
GET /api/activity (usernames/titles only).
"""

from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from . import analyzer as analyzer_mod
from . import auth as auth_mod
from . import db
from . import detect as detect_mod
from . import judge as judge_engine
from . import mentor as mentor_mod
from . import security as security_mod
from . import tracer as tracer_mod

router = APIRouter()

# Mentor hints may call an external LLM (when configured), so they get
# their own modest per-user limiter separate from judge executions.
_mentor_limiter = security_mod._Limiter()


# --------------------------------------------------------------------------
# Helpers (same pattern as app/platform.py)
# --------------------------------------------------------------------------

def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def fmt_dt(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S")


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def current_user(request: Request) -> sqlite3.Row | None:
    token = request.cookies.get(auth_mod.SESSION_COOKIE)
    if not token:
        return None
    with db.connect() as conn:
        return auth_mod.user_for_token(conn, token)


def require_user(request: Request) -> sqlite3.Row:
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=401,
                            detail="Please log in to continue.")
    return user


def _published_problem(conn: sqlite3.Connection,
                       slug: str) -> sqlite3.Row:
    row = db.get_problem_row(conn, slug)
    if row is None or not row["is_published"]:
        raise HTTPException(status_code=404,
                            detail=f"Problem not found: {slug}")
    return row


def _judge_slot_or_429(request: Request, user: sqlite3.Row):
    # NOTE: RateLimitExceeded is raised on __enter__, so callers wrap
    # the `with` block in try/except (same pattern as app/main.py).
    return security_mod.judge_slot(request, user)


# --------------------------------------------------------------------------
# Request models
# --------------------------------------------------------------------------

class DryRunRequest(BaseModel):
    code: str = Field(max_length=100_000)
    stdin: str = Field(default="", max_length=65_536)
    problem_slug: str = Field(default="", max_length=200)
    language: str = Field(default="python", max_length=32)


class AnalyzeRequest(BaseModel):
    code: str = Field(max_length=100_000)
    language: str = Field(default="auto", max_length=32)
    problem_slug: str = Field(default="", max_length=200)


class MentorRequest(BaseModel):
    code: str = Field(default="", max_length=100_000)
    language: str = Field(default="", max_length=32)
    problem_slug: str = Field(default="", max_length=200)
    verdict: str = Field(default="", max_length=64)
    error_type: str = Field(default="", max_length=128)
    error_message: str = Field(default="", max_length=2_000)
    failing: dict[str, Any] | None = None
    level: int = 1


class BattleCreateRequest(BaseModel):
    problem_slug: str = Field(default="", max_length=200)
    duration_sec: int = 600


class BattleJoinRequest(BaseModel):
    code: str = Field(max_length=32)


class BattleSubmitRequest(BaseModel):
    code: str = Field(max_length=100_000)
    language: str = Field(default="python", max_length=32)


# --------------------------------------------------------------------------
# Visual dry-run
# --------------------------------------------------------------------------

@router.post("/api/dry-run")
def dry_run(req: DryRunRequest, request: Request) -> dict:
    user = require_user(request)
    if req.language and req.language.strip().lower() not in (
            "python", "python3", "py", "auto", ""):
        raise HTTPException(
            status_code=422,
            detail="Dry-run abhi sirf Python ke liye hai — Python code "
                   "select karke try karo. (Visual dry-run is "
                   "Python-only for now.)")
    if req.language.strip().lower() == "auto":
        detection = detect_mod.detect_language(req.code)
        if detection.language and detection.language != "python":
            raise HTTPException(
                status_code=422,
                detail="Dry-run abhi sirf Python ke liye hai — ye code "
                       f"{detection.label or detection.language} lag raha "
                       "hai. Python code select karke try karo. "
                       "(Visual dry-run is Python-only for now.)")
    try:
        with _judge_slot_or_429(request, user):
            result = tracer_mod.trace_code(req.code, req.stdin)
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=exc.message) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {**result, "language": "python",
            "problem_slug": req.problem_slug or None}


# --------------------------------------------------------------------------
# Code analyzer
# --------------------------------------------------------------------------

def _comparison_note(estimate: str, editorial: str | None) -> str:
    if not editorial:
        return ("No editorial complexity is recorded for this problem, "
                "so there is nothing to compare against yet.")
    match = re.search(r"O\([^)]*\)", editorial)
    if not match or estimate == "unknown":
        return (f"Editorial complexity: {editorial}. Your estimate: "
                f"{estimate} — compare them manually.")
    editorial_label = match.group(0).replace(" ", "")
    if editorial_label not in analyzer_mod._RANK and not re.fullmatch(
            r"O\(n\^\d+\)", editorial_label):
        # e.g. O(rows*cols) — not rank-comparable with O(n) estimates.
        return (f"Editorial complexity: {editorial}. Your estimate: "
                f"{estimate} — different variables, compare manually.")
    estimate_rank = analyzer_mod._rank(estimate)
    editorial_rank = analyzer_mod._rank(editorial_label)
    if estimate_rank == editorial_rank:
        return (f"Your estimate {estimate} matches the editorial "
                f"complexity ({editorial}).")
    if estimate_rank > editorial_rank:
        return (f"Your estimate {estimate} is slower than the editorial "
                f"complexity ({editorial}) — there is probably a "
                "faster approach; check the mentor hint or editorial.")
    return (f"Your estimate {estimate} looks faster than the editorial "
            f"complexity ({editorial}) — double-check for hidden costs "
            "(the analyzer is an estimate, not a proof).")


@router.post("/api/analyze")
def analyze_code(req: AnalyzeRequest, request: Request) -> dict:
    require_user(request)
    result = analyzer_mod.analyze(req.code, req.language or "auto")
    editorial_complexity = None
    if req.problem_slug:
        with db.connect() as conn:
            problem = _published_problem(conn, req.problem_slug)
            row = conn.execute(
                "SELECT complexity FROM editorials WHERE problem_id = ?",
                (problem["id"],)).fetchone()
            if row and row["complexity"]:
                editorial_complexity = row["complexity"]
    return {
        **result,
        "problem_slug": req.problem_slug or None,
        "editorial_complexity": editorial_complexity,
        "comparison": _comparison_note(result["time_complexity"],
                                       editorial_complexity),
    }


# --------------------------------------------------------------------------
# Hinglish mentor
# --------------------------------------------------------------------------

@router.post("/api/mentor")
def mentor(req: MentorRequest, request: Request) -> dict:
    user = require_user(request)
    title, tags = "", []
    if req.problem_slug:
        with db.connect() as conn:
            problem = _published_problem(conn, req.problem_slug)
            title = problem["title"]
            tags = db.loads(problem["tags_json"], [])
    failing = None
    if isinstance(req.failing, dict):
        failing = {key: str(req.failing.get(key) or "")[:2_000]
                   for key in ("input", "expected", "actual")}
        if not any(failing.values()):
            failing = None
    try:
        with _mentor_limiter.slot(
                f"user:{user['id']}", rate_limit=30, max_concurrent=2):
            return mentor_mod.mentor_hint(
                code=req.code, language=req.language,
                problem_title=title, tags=tags, verdict=req.verdict,
                error_type=req.error_type,
                error_message=req.error_message, failing=failing,
                level=req.level)
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=exc.message) from exc


# --------------------------------------------------------------------------
# Daily problem
# --------------------------------------------------------------------------

def pick_daily_slug(slugs: list[str], date_str: str) -> str | None:
    """Deterministic daily pick: SHA-256 of the UTC date over the
    sorted published slugs. Same date + same problem set = same
    problem for everyone; different dates rotate."""
    if not slugs:
        return None
    ordered = sorted(slugs)
    digest = hashlib.sha256(date_str.encode("utf-8")).hexdigest()
    return ordered[int(digest, 16) % len(ordered)]


def _daily_problem_row(conn: sqlite3.Connection,
                       date_str: str) -> sqlite3.Row | None:
    slugs = [r["slug"] for r in conn.execute(
        "SELECT slug FROM problems WHERE is_published = 1").fetchall()]
    slug = pick_daily_slug(slugs, date_str)
    return db.get_problem_row(conn, slug) if slug else None


@router.get("/api/daily")
def daily(request: Request) -> dict:
    user = current_user(request)
    today = now_utc().date().isoformat()
    with db.connect() as conn:
        problem = _daily_problem_row(conn, today)
        if problem is None:
            raise HTTPException(status_code=404,
                                detail="No published problems yet.")
        stats = conn.execute(
            "SELECT COUNT(*) total, "
            "SUM(CASE WHEN verdict = 'Accepted' THEN 1 ELSE 0 END) "
            "accepted FROM submissions WHERE problem_id = ?",
            (problem["id"],)).fetchone()
        total = stats["total"] or 0
        accepted = stats["accepted"] or 0
        solved = False
        if user is not None:
            solved = conn.execute(
                "SELECT 1 FROM submissions WHERE user_id = ? "
                "AND problem_id = ? AND verdict = 'Accepted' LIMIT 1",
                (user["id"], problem["id"])).fetchone() is not None
    return {
        "date": today,
        "problem": {
            "id": problem["id"],
            "slug": problem["slug"],
            "title": problem["title"],
            "difficulty": problem["difficulty"],
            "tags": db.loads(problem["tags_json"], []),
            "acceptance_rate": round(accepted * 100 / total, 1)
            if total else None,
        },
        "solved_by_me": solved,
        "xp_reward": 50,
    }


# --------------------------------------------------------------------------
# XP / levels
# --------------------------------------------------------------------------

XP_BY_DIFFICULTY = {"Easy": 100, "Medium": 200, "Hard": 350}
DAILY_BONUS_XP = 50
BATTLE_WIN_XP = 150
STREAK_BONUS_PER_DAY = 10
STREAK_BONUS_CAP = 300
LEVEL_THRESHOLDS = [0, 300, 800, 1500, 2500, 4000, 6000, 9000, 13000,
                    18000]
LEVEL_TITLES = ["Novice", "Explorer", "Coder", "Problem Solver",
                "Algorithmist", "Arena Fighter", "Code Warrior",
                "Grandmaster", "Legend", "CodeArena God"]


def level_for_xp(xp: int) -> tuple[int, str, int | None, float]:
    level = 1
    for index, threshold in enumerate(LEVEL_THRESHOLDS):
        if xp >= threshold:
            level = index + 1
    title = LEVEL_TITLES[level - 1]
    if level >= len(LEVEL_THRESHOLDS):
        return level, title, None, 100.0
    current = LEVEL_THRESHOLDS[level - 1]
    next_xp = LEVEL_THRESHOLDS[level]
    progress = round((xp - current) * 100 / (next_xp - current), 1) \
        if next_xp > current else 100.0
    return level, title, next_xp, progress


def compute_xp(conn: sqlite3.Connection, user_id: int,
               today=None) -> dict:
    """XP is recomputed deterministically from submissions/battles —
    no stored counter that can drift. The streak part reflects the
    *current* streak (10/day, capped at 300)."""
    today = today or now_utc().date()

    first_solves = conn.execute(
        "SELECT p.difficulty difficulty, COUNT(*) c FROM ("
        "  SELECT problem_id, MIN(created_at) first_at FROM submissions"
        "  WHERE user_id = ? AND verdict = 'Accepted'"
        "  GROUP BY problem_id) fs "
        "JOIN problems p ON p.id = fs.problem_id GROUP BY p.difficulty",
        (user_id,)).fetchall()
    solves_xp = sum(XP_BY_DIFFICULTY.get(r["difficulty"], 100) * r["c"]
                    for r in first_solves)
    solved_count = sum(r["c"] for r in first_solves)

    # Daily bonus: distinct UTC dates on which the user accepted that
    # date's daily problem (any time that date, first or repeat).
    accepted_rows = conn.execute(
        "SELECT DISTINCT problem_id, date(created_at) day "
        "FROM submissions WHERE user_id = ? AND verdict = 'Accepted'",
        (user_id,)).fetchall()
    accepted_by_day: dict[str, set[int]] = {}
    for row in accepted_rows:
        accepted_by_day.setdefault(row["day"], set()).add(row["problem_id"])
    slug_to_id = {r["slug"]: r["id"] for r in conn.execute(
        "SELECT id, slug FROM problems WHERE is_published = 1")}
    daily_days = 0
    for day, problem_ids in accepted_by_day.items():
        daily_slug = pick_daily_slug(list(slug_to_id), day)
        if daily_slug is not None and \
                slug_to_id[daily_slug] in problem_ids:
            daily_days += 1
    daily_xp = daily_days * DAILY_BONUS_XP

    battle_wins = conn.execute(
        "SELECT COUNT(*) c FROM battles WHERE winner_id = ? "
        "AND status = 'finished'", (user_id,)).fetchone()["c"]
    battles_xp = battle_wins * BATTLE_WIN_XP

    active = {r["day"] for r in conn.execute(
        "SELECT DISTINCT date(created_at) day FROM submissions "
        "WHERE user_id = ?", (user_id,)).fetchall()}
    streak, cursor = 0, today
    if cursor.isoformat() not in active:
        cursor -= timedelta(days=1)
    while cursor.isoformat() in active:
        streak += 1
        cursor -= timedelta(days=1)
    streak_xp = min(STREAK_BONUS_CAP, streak * STREAK_BONUS_PER_DAY)

    xp = solves_xp + daily_xp + battles_xp + streak_xp
    level, title, next_xp, progress = level_for_xp(xp)
    return {
        "xp": xp,
        "level": level,
        "title": title,
        "next_level_xp": next_xp,
        "progress_pct": progress,
        "breakdown": {"solves": solves_xp, "daily": daily_xp,
                      "battles": battles_xp, "streak": streak_xp},
        "streak_days": streak,
        "counts": {"solved": solved_count, "daily_days": daily_days,
                   "battle_wins": battle_wins},
    }


@router.get("/api/me/xp")
def my_xp(request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        return compute_xp(conn, user["id"])


# --------------------------------------------------------------------------
# Activity feed (public, usernames/titles only)
# --------------------------------------------------------------------------

@router.get("/api/activity")
def activity(limit: int = 15) -> dict:
    limit = max(1, min(50, int(limit or 15)))
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT u.username, u.display_name, p.title problem_title, "
            "p.slug problem_slug, p.difficulty, s.created_at "
            "FROM submissions s "
            "JOIN users u ON u.id = s.user_id "
            "JOIN problems p ON p.id = s.problem_id "
            "WHERE s.verdict = 'Accepted' "
            "ORDER BY s.created_at DESC, s.id DESC LIMIT ?",
            (limit,)).fetchall()
    return {"activity": [
        {"username": r["username"],
         "display_name": r["display_name"] or r["username"],
         "problem_title": r["problem_title"],
         "problem_slug": r["problem_slug"],
         "difficulty": r["difficulty"],
         "created_at": r["created_at"]}
        for r in rows]}


# --------------------------------------------------------------------------
# 1v1 battles
# --------------------------------------------------------------------------

_BATTLE_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def _new_battle_code(conn: sqlite3.Connection) -> str:
    for _ in range(50):
        code = "".join(secrets.choice(_BATTLE_CODE_ALPHABET)
                       for _ in range(6))
        if conn.execute("SELECT 1 FROM battles WHERE code = ?",
                        (code,)).fetchone() is None:
            return code
    raise HTTPException(status_code=500,
                        detail="Could not allocate a battle code.")


def _create_battle(conn: sqlite3.Connection, host_id: int,
                   problem_id: int, duration_sec: int) -> int:
    code = _new_battle_code(conn)
    cur = conn.execute(
        "INSERT INTO battles (code, problem_id, host_id, duration_sec) "
        "VALUES (?, ?, ?, ?)", (code, problem_id, host_id, duration_sec))
    battle_id = cur.lastrowid
    conn.execute(
        "INSERT INTO battle_players (battle_id, user_id) VALUES (?, ?)",
        (battle_id, host_id))
    return battle_id


def _maybe_finish(conn: sqlite3.Connection,
                  battle: sqlite3.Row) -> sqlite3.Row:
    """Auto-finish an active battle past ends_at: an Accepted player
    wins (earliest finish), else higher passed count, else draw."""
    if battle["status"] != "active":
        return battle
    ends = parse_dt(battle["ends_at"])
    if ends is None or now_utc() < ends:
        return battle
    players = conn.execute(
        "SELECT * FROM battle_players WHERE battle_id = ?",
        (battle["id"],)).fetchall()
    accepted = [p for p in players if p["verdict"] == "Accepted"]
    winner_id = None
    if accepted:
        accepted.sort(key=lambda p: p["finished_at"] or "9999")
        winner_id = accepted[0]["user_id"]
    elif players:
        best = max(p["passed"] for p in players)
        leaders = [p for p in players if p["passed"] == best]
        if len(leaders) == 1 and best > 0:
            winner_id = leaders[0]["user_id"]
        elif len(leaders) == 1:
            winner_id = None  # nobody passed anything: draw
    conn.execute(
        "UPDATE battles SET status = 'finished', winner_id = ? "
        "WHERE id = ? AND status = 'active'", (winner_id, battle["id"]))
    return conn.execute("SELECT * FROM battles WHERE id = ?",
                        (battle["id"],)).fetchone()


def _battle_dict(conn: sqlite3.Connection, battle: sqlite3.Row,
                 viewer_id: int) -> dict:
    problem = conn.execute("SELECT * FROM problems WHERE id = ?",
                           (battle["problem_id"],)).fetchone()
    players = conn.execute(
        "SELECT bp.*, u.username, u.display_name FROM battle_players bp "
        "JOIN users u ON u.id = bp.user_id WHERE bp.battle_id = ? "
        "ORDER BY (bp.user_id = ?) DESC, bp.user_id",
        (battle["id"], battle["host_id"])).fetchall()
    ends = parse_dt(battle["ends_at"])
    if battle["status"] == "active" and ends is not None:
        seconds_left = max(0, int((ends - now_utc()).total_seconds()))
    elif battle["status"] == "waiting":
        seconds_left = battle["duration_sec"]
    else:
        seconds_left = 0
    return {
        "id": battle["id"],
        "code": battle["code"],
        "status": battle["status"],
        "problem": {"id": problem["id"], "slug": problem["slug"],
                    "title": problem["title"],
                    "difficulty": problem["difficulty"]},
        "duration_sec": battle["duration_sec"],
        "starts_at": battle["started_at"],
        "started_at": battle["started_at"],
        "ends_at": battle["ends_at"],
        "seconds_left": seconds_left,
        "winner_id": battle["winner_id"],
        "is_draw": battle["status"] == "finished"
        and battle["winner_id"] is None,
        "host_id": battle["host_id"],
        "guest_id": battle["guest_id"],
        "players": [
            {"user_id": p["user_id"], "username": p["username"],
             "display_name": p["display_name"] or p["username"],
             "passed": p["passed"], "verdict": p["verdict"],
             "submissions": p["submissions"],
             "finished": p["finished_at"] is not None,
             "is_me": p["user_id"] == viewer_id}
            for p in players],
    }


def _get_battle_participant(conn: sqlite3.Connection, battle_id: int,
                            user_id: int) -> sqlite3.Row:
    battle = conn.execute("SELECT * FROM battles WHERE id = ?",
                          (battle_id,)).fetchone()
    if battle is None:
        raise HTTPException(status_code=404, detail="Battle not found.")
    if user_id not in (battle["host_id"], battle["guest_id"]):
        raise HTTPException(
            status_code=403,
            detail="Only the two battle players can view this battle.")
    return _maybe_finish(conn, battle)


@router.post("/api/battles", status_code=201)
def create_battle(req: BattleCreateRequest, request: Request) -> dict:
    user = require_user(request)
    duration = max(120, min(1800, int(req.duration_sec or 600)))
    with db.connect() as conn:
        if req.problem_slug:
            problem = _published_problem(conn, req.problem_slug)
        else:
            problem = conn.execute(
                "SELECT * FROM problems WHERE is_published = 1 "
                "ORDER BY RANDOM() LIMIT 1").fetchone()
            if problem is None:
                raise HTTPException(status_code=404,
                                    detail="No published problems yet.")
        battle_id = _create_battle(conn, user["id"], problem["id"],
                                   duration)
        battle = conn.execute("SELECT * FROM battles WHERE id = ?",
                              (battle_id,)).fetchone()
        return {"battle": _battle_dict(conn, battle, user["id"])}


@router.post("/api/battles/join")
def join_battle(req: BattleJoinRequest, request: Request) -> dict:
    user = require_user(request)
    code = req.code.strip().upper()
    with db.connect() as conn:
        battle = conn.execute("SELECT * FROM battles WHERE code = ?",
                              (code,)).fetchone()
        if battle is None:
            raise HTTPException(status_code=404,
                                detail="Battle code not found.")
        battle = _maybe_finish(conn, battle)
        if battle["guest_id"] == user["id"]:
            return {"battle": _battle_dict(conn, battle, user["id"])}
        if battle["host_id"] == user["id"]:
            raise HTTPException(
                status_code=409,
                detail="You created this battle — share the code with "
                       "your opponent instead of joining it yourself.")
        if battle["status"] == "finished":
            raise HTTPException(status_code=409,
                                detail="This battle is already finished.")
        if battle["guest_id"] is not None or battle["status"] != "waiting":
            raise HTTPException(status_code=409,
                                detail="This battle is already full.")
        started = now_utc()
        ends = started + timedelta(seconds=battle["duration_sec"])
        cur = conn.execute(
            "UPDATE battles SET guest_id = ?, status = 'active', "
            "started_at = ?, ends_at = ? "
            "WHERE id = ? AND status = 'waiting' AND guest_id IS NULL",
            (user["id"], fmt_dt(started), fmt_dt(ends), battle["id"]))
        if cur.rowcount == 0:
            raise HTTPException(status_code=409,
                                detail="This battle is already full.")
        conn.execute(
            "INSERT INTO battle_players (battle_id, user_id) "
            "VALUES (?, ?)", (battle["id"], user["id"]))
        battle = conn.execute("SELECT * FROM battles WHERE id = ?",
                              (battle["id"],)).fetchone()
        return {"battle": _battle_dict(conn, battle, user["id"])}


@router.get("/api/battles/{battle_id}")
def get_battle(battle_id: int, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        battle = _get_battle_participant(conn, battle_id, user["id"])
        return {"battle": _battle_dict(conn, battle, user["id"])}


@router.post("/api/battles/{battle_id}/submit")
def submit_battle(battle_id: int, req: BattleSubmitRequest,
                  request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        battle = _get_battle_participant(conn, battle_id, user["id"])
        if battle["status"] == "waiting":
            raise HTTPException(
                status_code=409,
                detail="Battle has not started yet — waiting for an "
                       "opponent to join.")
        if battle["status"] == "finished":
            raise HTTPException(status_code=409,
                                detail="This battle is already finished.")
        problem = conn.execute("SELECT * FROM problems WHERE id = ?",
                               (battle["problem_id"],)).fetchone()
        tests = [{"input": t["input"], "output": t["expected_output"]}
                 for t in db.get_tests(conn, problem["id"])]

    language = (req.language or "python").strip().lower()
    if language == "auto":
        detection = detect_mod.detect_language(req.code)
        if detection.language is None:
            raise HTTPException(
                status_code=422,
                detail="Could not detect the language from this code. "
                       "Please select it manually.")
        language = detection.language
    language = analyzer_mod.normalize_language(language, req.code)
    if language not in judge_engine.LANGUAGES:
        raise HTTPException(status_code=422,
                            detail=f"Unknown language: {req.language}")

    # reveal_count=0: no test input/expected/actual ever leaves here.
    try:
        with _judge_slot_or_429(request, user):
            result = judge_engine.judge(
                language, req.code, tests, reveal_count=0,
                time_limit=max(0.1, problem["time_limit_ms"] / 1000))
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=exc.message) from exc

    with db.connect() as conn:
        # Re-check state: the battle may have ended while judging.
        battle = _get_battle_participant(conn, battle_id, user["id"])
        conn.execute(
            "INSERT INTO submissions (user_id, problem_id, language, "
            "code, verdict, passed, total, runtime_ms, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'battle')",
            (user["id"], problem["id"], language, req.code,
             result.verdict, result.passed, result.total,
             result.runtime_ms))
        player = conn.execute(
            "SELECT * FROM battle_players WHERE battle_id = ? "
            "AND user_id = ?", (battle_id, user["id"])).fetchone()
        if battle["status"] != "active":
            # Battle ended (expiry/opponent) while judging: the
            # submission still counts for XP/activity, but battle
            # standings are frozen as decided.
            return {
                "battle": _battle_dict(conn, battle, user["id"]),
                "result": {"verdict": result.verdict,
                           "passed": result.passed,
                           "runtime_ms": result.runtime_ms},
            }
        best_passed = max(player["passed"], result.passed)
        verdict = result.verdict if (
            result.passed >= player["passed"]
            or player["verdict"] == "") else player["verdict"]
        finished_at = fmt_dt(now_utc()) \
            if result.verdict == "Accepted" else player["finished_at"]
        conn.execute(
            "UPDATE battle_players SET passed = ?, verdict = ?, "
            "submissions = submissions + 1, finished_at = ? "
            "WHERE battle_id = ? AND user_id = ?",
            (best_passed, verdict, finished_at, battle_id, user["id"]))
        if result.verdict == "Accepted" and battle["status"] == "active":
            # First Accepted wins; the status guard makes simultaneous
            # accepts safe (only one UPDATE can flip active->finished).
            conn.execute(
                "UPDATE battles SET status = 'finished', winner_id = ? "
                "WHERE id = ? AND status = 'active'",
                (user["id"], battle_id))
        battle = conn.execute("SELECT * FROM battles WHERE id = ?",
                              (battle_id,)).fetchone()
        battle = _maybe_finish(conn, battle)
        return {
            "battle": _battle_dict(conn, battle, user["id"]),
            "result": {"verdict": result.verdict,
                       "passed": result.passed,
                       "runtime_ms": result.runtime_ms},
        }


@router.post("/api/battles/{battle_id}/rematch", status_code=201)
def rematch_battle(battle_id: int, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        battle = _get_battle_participant(conn, battle_id, user["id"])
        if battle["status"] != "finished":
            raise HTTPException(
                status_code=409,
                detail="Rematch is available after the battle finishes.")
        new_id = _create_battle(conn, user["id"], battle["problem_id"],
                                battle["duration_sec"])
        new_battle = conn.execute("SELECT * FROM battles WHERE id = ?",
                                  (new_id,)).fetchone()
        return {"battle": _battle_dict(conn, new_battle, user["id"])}
