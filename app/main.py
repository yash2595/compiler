"""CodeArena — professional online judge platform.

FastAPI backend serving:
  * a premium single-page web app (problems, workspace, admin, profile,
    leaderboard, auth) from app/static/
  * a clean REST API under /api/*
  * a server-to-server judge API for MyLAT (PHP/MySQL) guarded by an
    optional X-API-Key header (CODEARENA_API_KEY)
  * admin PDF import (upload -> preview -> confirm, never blind publish)

Auth model: browser users authenticate with an HttpOnly session cookie.
Judge endpoints additionally accept a valid X-API-Key (MyLAT calls), in
which case submissions are recorded with source='api' and no user.
Admin endpoints always require an admin session — an API key is not admin.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import re
import sqlite3
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import auth as auth_mod
from . import db
from . import judge as judge_engine
from . import detect as detect_mod
from . import pdf_import
from . import platform as platform_mod
from . import security as security_mod
from . import streaming
from . import v6 as v6_mod
from . import crazy as crazy_mod
from . import crazy2 as crazy2_mod
from . import core as core_mod
from . import engine as engine_mod
from . import lab as lab_mod
from . import studio2 as studio2_mod
from .problems import STARTERS
from .seed import seed

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
API_KEY = os.environ.get("CODEARENA_API_KEY", "")

@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    seed()
    yield


# CODEARENA_ENV=production (set it on Render / any HTTPS deployment)
# disables the interactive docs and OpenAPI schema entirely; local
# development keeps them. Evaluated once at startup, like the routes.
_PRODUCTION = security_mod.is_production()
app = FastAPI(
    title="CodeArena Judge API", version="14.0.0", lifespan=lifespan,
    docs_url=None if _PRODUCTION else "/docs",
    redoc_url=None if _PRODUCTION else "/redoc",
    openapi_url=None if _PRODUCTION else "/openapi.json")
app.include_router(platform_mod.router)
app.include_router(v6_mod.router)
app.include_router(crazy_mod.router)
app.include_router(crazy2_mod.router)
app.include_router(core_mod.router)
app.include_router(engine_mod.router)
app.include_router(lab_mod.router)
app.include_router(studio2_mod.router)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    # frame-ancestors * is deliberate: /embed must be iframable by
    # MyLAT, so there is intentionally NO X-Frame-Options (it would
    # break the embed). Restrict frame-ancestors to the MyLAT origin
    # here if the embed ever gets a single fixed host.
    response.headers["Content-Security-Policy"] = "frame-ancestors *"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if security_mod.is_production():
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains")
    return response


# --------------------------------------------------------------------------
# Request models
# --------------------------------------------------------------------------

class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    email: str = Field(min_length=5, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(default="", max_length=80)

    @field_validator("username")
    @classmethod
    def _username_shape(cls, v: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", v):
            raise ValueError("Username may contain letters, digits, _ . - only.")
        return v

    @field_validator("email")
    @classmethod
    def _email_shape(cls, v: str) -> str:
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("Enter a valid email address.")
        return v.lower()


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=3, max_length=120)
    password: str = Field(min_length=1, max_length=128)


class CodeRequest(BaseModel):
    problem_slug: str
    language: str
    code: str = Field(min_length=1, max_length=100_000)


class CustomRunRequest(BaseModel):
    language: str
    code: str = Field(min_length=1, max_length=100_000)
    stdin: str = Field(default="", max_length=50_000)


class TestCaseIn(BaseModel):
    input: str = Field(default="", max_length=50_000)
    output: str = Field(default="", max_length=50_000)
    is_visible: bool = True


class ExampleIn(BaseModel):
    input: str = Field(default="", max_length=10_000)
    output: str = Field(default="", max_length=10_000)
    explanation: str = Field(default="", max_length=2_000)


class ProblemIn(BaseModel):
    title: str = Field(min_length=3, max_length=160)
    slug: str = Field(min_length=3, max_length=80)
    statement: str = Field(min_length=10, max_length=20_000)
    input_format: str = Field(default="", max_length=4_000)
    output_format: str = Field(default="", max_length=4_000)
    constraints: list[str] = Field(default_factory=list, max_length=30)
    examples: list[ExampleIn] = Field(default_factory=list, max_length=10)
    difficulty: str = "Easy"
    tags: list[str] = Field(default_factory=list, max_length=12)
    starter_code: dict[str, str] = Field(default_factory=dict)
    time_limit_ms: int = Field(default=2000, ge=250, le=10_000)
    is_published: bool = True
    test_cases: list[TestCaseIn] = Field(min_length=1, max_length=60)

    @field_validator("slug")
    @classmethod
    def _slug_shape(cls, v: str) -> str:
        v = v.strip().lower()
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", v):
            raise ValueError("Slug must be lowercase words separated by hyphens.")
        return v

    @field_validator("difficulty")
    @classmethod
    def _difficulty(cls, v: str) -> str:
        if v not in ("Easy", "Medium", "Hard"):
            raise ValueError("Difficulty must be Easy, Medium or Hard.")
        return v

    @field_validator("test_cases")
    @classmethod
    def _need_visible(cls, v: list[TestCaseIn]) -> list[TestCaseIn]:
        if not any(t.is_visible for t in v):
            raise ValueError("At least one test case must be visible to students.")
        return v


class DetectRequest(BaseModel):
    code: str = Field(min_length=1, max_length=100_000)


class ExecutionRequest(BaseModel):
    mode: str = Field(pattern="^(custom|tests|submit)$")
    language: str = "auto"          # a language key, or "auto" to detect
    code: str = Field(min_length=1, max_length=100_000)
    problem_slug: str = ""
    stdin: str = Field(default="", max_length=50_000)
    interactive: bool = False       # keep stdin open for terminal typing
    custom_tests: list[TestCaseIn] = Field(default_factory=list, max_length=20)


class StdinRequest(BaseModel):
    data: str = Field(default="", max_length=50_000)
    eof: bool = False


class PublishRequest(BaseModel):
    is_published: bool


class ImportConfirmRequest(BaseModel):
    problems: list[ProblemIn] = Field(min_length=1, max_length=50)
    publish: bool = False


# --------------------------------------------------------------------------
# Auth helpers
# --------------------------------------------------------------------------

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


def api_key_ok(request: Request) -> bool:
    provided = request.headers.get("x-api-key") or ""
    return bool(API_KEY) and hmac.compare_digest(
        provided.encode("utf-8"), API_KEY.encode("utf-8"))


def judge_actor(request: Request) -> tuple[sqlite3.Row | None, str]:
    user = current_user(request)
    if user is not None:
        return user, "web"
    if api_key_ok(request):
        return None, "api"
    if API_KEY and request.headers.get("x-api-key"):
        raise HTTPException(status_code=401, detail="Invalid X-API-Key header.")
    raise HTTPException(status_code=401, detail="Please log in to run code.")


def _cookie_secure(request: Request) -> bool:
    """Secure flag in production / on HTTPS; plain-HTTP local dev
    (no CODEARENA_ENV) keeps working without it."""
    return security_mod.is_production() or request.url.scheme == "https"


def _set_session_cookie(request: Request, response: Response,
                        token: str) -> None:
    response.set_cookie(auth_mod.SESSION_COOKIE, token,
                        max_age=auth_mod.SESSION_DAYS * 24 * 3600,
                        httponly=True, samesite="lax", path="/",
                        secure=_cookie_secure(request))


# --------------------------------------------------------------------------
# Health + auth
# --------------------------------------------------------------------------

@app.get("/api/health")
def health() -> dict:
    with db.connect() as conn:
        problems = conn.execute(
            "SELECT COUNT(*) c FROM problems WHERE is_published = 1").fetchone()["c"]
    return {"status": "ok", "service": "codearena-judge", "version": "14.0.0",
            "languages": judge_engine.language_status(),
            "published_problems": problems,
            "api_key_configured": bool(API_KEY),
            "features": ["auto-language-detection", "live-terminal-sse",
                         "structured-errors", "admin-pdf-import",
                         "contests", "integrity-engine-always-on-proctoring",
                         "integrity-score", "live-admin-monitoring",
                         "editorials-hints", "discussion",
                         "runtime-percentile", "study-plans",
                         "similarity-flags", "rating",
                         "visual-dry-run", "code-analyzer",
                         "hinglish-mentor", "daily-problem", "xp-levels",
                         "activity-feed", "1v1-battles","ghost-race","reverse-golf","bug-hunt","break-my-code","visualizer-arena","interview-simulator","weakness-radar","verified-certificate","classroom-live","code-translate","submission-replay","tournament","problem-generator","stripe-classy-gradient-glass-ui",
                         "core-trace-breakpoints","flowchart",
                         "code-fingerprint","ask-your-code","benchmark",
                         "multi-file-projects","share-embed",
                         "github-import","export","code-movie",
                         "structure-inspector",
                         "assembly-bytecode-view","optimization-lab",
                         "sanitizers-asan-ubsan","profiler-coverage",
                         "wasm-export","compile-cache","engine-status",
                         "mutation-testing","runtime-heatmap",
                         "semantic-diff","complexity-meter",
                         "auto-edge-tests"],
            "limits": {"max_concurrent_per_user": streaming.MAX_CONCURRENT_PER_USER,
                       "rate_limit_per_minute": streaming.RATE_LIMIT_PER_MINUTE}}


@app.post("/api/auth/register", status_code=201)
def register(req: RegisterRequest, request: Request,
             response: Response) -> dict:
    with db.connect() as conn:
        clash = conn.execute(
            "SELECT id FROM users WHERE email = ? OR username = ?",
            (req.email, req.username)).fetchone()
        if clash:
            raise HTTPException(
                status_code=409,
                detail="An account with this email or username already exists.")
        cur = conn.execute(
            "INSERT INTO users (username, email, display_name, password_hash, role) "
            "VALUES (?, ?, ?, ?, 'student')",
            (req.username, req.email, req.display_name or req.username,
             auth_mod.hash_password(req.password)))
        user = conn.execute("SELECT * FROM users WHERE id = ?",
                            (cur.lastrowid,)).fetchone()
        token = auth_mod.create_session(conn, user["id"])
    _set_session_cookie(request, response, token)
    return {"user": db.public_user(user)}


@app.post("/api/auth/login")
def login(req: LoginRequest, request: Request, response: Response) -> dict:
    # Brute-force throttle: 10 failed logins/minute/IP, then 429.
    # Successful logins do not count (classroom NAT safety).
    try:
        security_mod.check_login_allowed(request)
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=exc.status_code,
                            detail=exc.message) from exc
    with db.connect() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE email = ? OR username = ?",
            (req.identifier.lower(), req.identifier)).fetchone()
        if user is None or not auth_mod.verify_password(
                req.password, user["password_hash"]):
            security_mod.record_login_failure(request)
            raise HTTPException(status_code=401,
                                detail="Invalid email/username or password.")
        token = auth_mod.create_session(conn, user["id"])
    _set_session_cookie(request, response, token)
    return {"user": db.public_user(user)}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response) -> dict:
    with db.connect() as conn:
        auth_mod.delete_session(conn, request.cookies.get(auth_mod.SESSION_COOKIE))
    response.delete_cookie(auth_mod.SESSION_COOKIE, path="/",
                           httponly=True, samesite="lax",
                           secure=_cookie_secure(request))
    return {"ok": True}


@app.get("/api/auth/me")
def me(request: Request) -> dict:
    user = current_user(request)
    return {"user": db.public_user(user) if user else None}


# --------------------------------------------------------------------------
# Problems (student-facing)
# --------------------------------------------------------------------------

def _problem_stats(conn: sqlite3.Connection, problem_id: int) -> dict:
    row = conn.execute(
        "SELECT COUNT(*) total, SUM(verdict = 'Accepted') accepted "
        "FROM submissions WHERE problem_id = ?", (problem_id,)).fetchone()
    total, accepted = row["total"] or 0, row["accepted"] or 0
    return {"submissions": total,
            "acceptance_rate": round(accepted * 100 / total, 1) if total else None}


def _user_status(conn: sqlite3.Connection, user_id: int | None,
                 problem_id: int) -> str | None:
    if user_id is None:
        return None
    row = conn.execute(
        "SELECT MAX(verdict = 'Accepted') solved, COUNT(*) attempts "
        "FROM submissions WHERE user_id = ? AND problem_id = ?",
        (user_id, problem_id)).fetchone()
    if row["solved"]:
        return "solved"
    return "attempted" if row["attempts"] else None


@app.get("/api/problems")
def list_problems(request: Request, search: str = "", difficulty: str = "",
                  tag: str = "", company_tag: str = "") -> dict:
    user = current_user(request)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM problems WHERE is_published = 1 "
            "ORDER BY CASE difficulty WHEN 'Easy' THEN 0 WHEN 'Medium' THEN 1 "
            "ELSE 2 END, title").fetchall()
        problems, all_tags = [], set()
        for row in rows:
            p = db.problem_from_row(row)
            all_tags.update(p["tags"])
            if search and search.lower() not in (
                    p["title"] + " " + p["slug"] + " " + " ".join(p["tags"])).lower():
                continue
            if difficulty and p["difficulty"] != difficulty:
                continue
            if tag and tag not in p["tags"]:
                continue
            if company_tag and company_tag not in p.get("company_tags", []):
                continue
            p.pop("statement"), p.pop("visible_tests")
            p.update(_problem_stats(conn, row["id"]))
            p["user_status"] = _user_status(conn, user["id"] if user else None,
                                            row["id"])
            problems.append(p)
    return {"problems": problems, "tags": sorted(all_tags)}


@app.get("/api/problems/{slug}")
def get_problem(slug: str, request: Request) -> dict:
    user = current_user(request)
    with db.connect() as conn:
        row = db.get_problem_row(conn, slug)
        if row is None or (not row["is_published"]
                           and not (user and user["role"] == "admin")):
            raise HTTPException(status_code=404, detail=f"Problem not found: {slug}")
        problem = db.problem_from_row(row, db.get_tests(conn, row["id"]))
        problem.update(_problem_stats(conn, row["id"]))
        problem["user_status"] = _user_status(conn, user["id"] if user else None,
                                              row["id"])
    return {"problem": problem}


# --------------------------------------------------------------------------
# Language detection
# --------------------------------------------------------------------------

def resolve_language(language: str, code: str) -> tuple[str, dict | None]:
    """'auto' -> detect from code (backend is source of truth on run).
    Returns (effective_language, detection_dict_or_None)."""
    if language != "auto":
        return language, None
    detection = detect_mod.detect_language(code)
    if detection.language is None:
        raise HTTPException(
            status_code=422,
            detail="Could not detect the language from this code. "
                   "Please select it manually.")
    return detection.language, detection.as_dict()


@app.post("/api/detect")
def detect_language(req: DetectRequest, request: Request) -> dict:
    judge_actor(request)
    return {"detection": detect_mod.detect_language(req.code).as_dict()}


# --------------------------------------------------------------------------
# Judge
# --------------------------------------------------------------------------

def _load_for_judging(slug: str, user: sqlite3.Row | None):
    with db.connect() as conn:
        row = db.get_problem_row(conn, slug)
        if row is None or (not row["is_published"]
                           and not (user and user["role"] == "admin")):
            raise HTTPException(status_code=404, detail=f"Problem not found: {slug}")
        tests = db.get_tests(conn, row["id"])
    visible = [{"input": t["input"], "output": t["expected_output"]}
               for t in tests if t["is_visible"]]
    hidden = [{"input": t["input"], "output": t["expected_output"]}
              for t in tests if not t["is_visible"]]
    return row, visible, hidden


def _judge_slot_or_429(request: Request, user):
    """Batch-judge admission control (30/min + 2 concurrent per
    user/IP, same caps as streaming). Returns the context manager."""
    return security_mod.judge_slot(request, user)


@app.post("/api/run")
def run_visible(req: CodeRequest, request: Request) -> dict:
    user, _source = judge_actor(request)
    language, detection = resolve_language(req.language, req.code)
    row, visible, _hidden = _load_for_judging(req.problem_slug, user)
    try:
        with _judge_slot_or_429(request, user):
            result = judge_engine.judge(language, req.code, visible,
                                        reveal_count=len(visible),
                                        time_limit=row["time_limit_ms"] / 1000)
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=exc.status_code,
                            detail=exc.message) from exc
    body = asdict(result)
    body["detection"] = detection
    return body


@app.post("/api/submit")
def submit(req: CodeRequest, request: Request) -> dict:
    user, source = judge_actor(request)
    language, detection = resolve_language(req.language, req.code)
    row, visible, hidden = _load_for_judging(req.problem_slug, user)
    tests = visible + hidden
    try:
        with _judge_slot_or_429(request, user):
            result = judge_engine.judge(language, req.code, tests,
                                        reveal_count=len(visible),
                                        time_limit=row["time_limit_ms"] / 1000)
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=exc.status_code,
                            detail=exc.message) from exc
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO submissions (user_id, problem_id, language, code, verdict,"
            " passed, total, runtime_ms, memory_kb, source)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user["id"] if user else None, row["id"], language, req.code,
             result.verdict, result.passed, result.total, result.runtime_ms,
             result.memory_kb, source))
        submission_id = cur.lastrowid
        percentile = (platform_mod.runtime_percentile(
            conn, row["id"], result.runtime_ms,
            exclude_submission_id=submission_id)
            if result.verdict == "Accepted" else None)
    body = asdict(result)
    body["submission_id"] = submission_id
    body["percentile"] = percentile
    body["detection"] = detection
    return body


@app.post("/api/custom")
def custom_run(req: CustomRunRequest, request: Request) -> dict:
    user, _source = judge_actor(request)
    language, detection = resolve_language(req.language, req.code)
    try:
        with _judge_slot_or_429(request, user):
            body = asdict(judge_engine.run_custom(language, req.code, req.stdin))
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=exc.status_code,
                            detail=exc.message) from exc
    body["language"] = language
    body["detection"] = detection
    return body


# --------------------------------------------------------------------------
# Live terminal executions (SSE streaming)
#
# POST   /api/executions                 create + start (custom|tests|submit)
# GET    /api/executions/{id}/events     Server-Sent Events stream (replayable)
# POST   /api/executions/{id}/stdin      type into the running program
# POST   /api/executions/{id}/stop       kill the running process
# Events: command, stdout, stderr, notice, compile_error, runtime_error,
#         test_start, test_result, error, exit (final, carries result).
# --------------------------------------------------------------------------

def _owner_key(user: sqlite3.Row | None) -> str:
    return str(user["id"]) if user else "api"


@app.post("/api/executions", status_code=201)
async def create_execution(req: ExecutionRequest, request: Request) -> dict:
    user, source = judge_actor(request)
    language, detection = resolve_language(req.language, req.code)
    tests: list[dict] = []
    time_limit = 2.0
    on_complete = None
    if req.mode in ("tests", "submit"):
        if not req.problem_slug:
            raise HTTPException(status_code=422,
                                detail="problem_slug is required for test runs.")
        row, visible, hidden = _load_for_judging(req.problem_slug, user)
        time_limit = row["time_limit_ms"] / 1000
        tests = [{"input": t["input"], "output": t["output"], "visible": True}
                 for t in visible]
        if req.mode == "submit":
            tests += [{"input": t["input"], "output": t["output"],
                       "visible": False} for t in hidden]
        else:
            tests += [{"input": t.input, "output": t.output, "visible": True}
                      for t in req.custom_tests]
        if req.mode == "submit":
            problem_id = row["id"]
            user_id = user["id"] if user else None

            def on_complete(result: dict) -> dict:
                with db.connect() as conn:
                    cur = conn.execute(
                        "INSERT INTO submissions (user_id, problem_id, language,"
                        " code, verdict, passed, total, runtime_ms, source)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (user_id, problem_id, language, req.code,
                         result["verdict"], result.get("passed", 0),
                         result.get("total", len(tests)),
                         result.get("runtime_ms", 0), source))
                    extra = {"submission_id": cur.lastrowid}
                    if result["verdict"] == "Accepted":
                        extra["percentile"] = platform_mod.runtime_percentile(
                            conn, problem_id, result.get("runtime_ms", 0),
                            exclude_submission_id=cur.lastrowid)
                    return extra
    try:
        execution = streaming.manager.create(
            owner=_owner_key(user),
            rate_key=security_mod.actor_key(request, user),
            mode=req.mode, language=language,
            code=req.code, stdin=req.stdin, interactive=req.interactive,
            tests=tests, time_limit=time_limit, on_complete=on_complete)
    except streaming.ExecutionRejected as exc:
        raise HTTPException(status_code=exc.status_code,
                            detail=exc.message) from exc
    streaming.manager.start(execution)
    return {"execution_id": execution.id, "language": language,
            "detection": detection, "mode": req.mode,
            "events_url": f"/api/executions/{execution.id}/events"}


def _get_execution(execution_id: str, request: Request) -> streaming.Execution:
    user, _source = judge_actor(request)
    execution = streaming.manager.get(execution_id, _owner_key(user))
    if execution is None:
        raise HTTPException(status_code=404, detail="Execution not found.")
    return execution


@app.get("/api/executions/{execution_id}/events")
async def execution_events(execution_id: str, request: Request):
    execution = _get_execution(execution_id, request)

    async def event_stream():
        index = 0
        while True:
            while index < len(execution.events):
                event = execution.events[index]
                index += 1
                yield f"event: {event['type']}\ndata: {json.dumps(event)}\n\n"
                if event["type"] == "exit":
                    return
            if execution.status in ("finished", "stopped") and \
                    index >= len(execution.events):
                return
            try:
                await asyncio.wait_for(execution.queue.get(), timeout=15)
            except asyncio.TimeoutError:
                yield ": keepalive\n\n"

    return StreamingResponse(
        event_stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/executions/{execution_id}/stdin")
async def execution_stdin(execution_id: str, req: StdinRequest,
                          request: Request) -> dict:
    execution = _get_execution(execution_id, request)
    ok = await streaming.manager.write_stdin(execution, req.data, req.eof)
    return {"ok": ok}


@app.post("/api/executions/{execution_id}/stop")
async def execution_stop(execution_id: str, request: Request) -> dict:
    execution = _get_execution(execution_id, request)
    await streaming.manager.stop(execution)
    return {"ok": True, "status": execution.status}


# --------------------------------------------------------------------------
# Submissions, profile, leaderboard
# --------------------------------------------------------------------------

def _submission_dict(row: sqlite3.Row, include_code: bool = False) -> dict:
    data = {
        "id": row["id"], "problem_slug": row["slug"],
        "problem_title": row["title"], "difficulty": row["difficulty"],
        "language": row["language"], "verdict": row["verdict"],
        "passed": row["passed"], "total": row["total"],
        "runtime_ms": row["runtime_ms"], "source": row["source"],
        "created_at": row["created_at"],
        "username": row["username"] if "username" in row.keys() else None,
    }
    if include_code:
        data["code"] = row["code"]
    return data


_SUBMISSION_SELECT = (
    "SELECT s.*, p.slug, p.title, p.difficulty, u.username "
    "FROM submissions s JOIN problems p ON p.id = s.problem_id "
    "LEFT JOIN users u ON u.id = s.user_id ")


@app.get("/api/submissions")
def my_submissions(request: Request, problem_slug: str = "",
                   limit: int = 50) -> dict:
    user = require_user(request)
    limit = max(1, min(limit, 200))
    query = _SUBMISSION_SELECT + "WHERE s.user_id = ? "
    params: list[Any] = [user["id"]]
    if problem_slug:
        query += "AND p.slug = ? "
        params.append(problem_slug)
    query += "ORDER BY s.id DESC LIMIT ?"
    params.append(limit)
    with db.connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return {"submissions": [_submission_dict(r) for r in rows]}


@app.get("/api/submissions/{submission_id}")
def get_submission(submission_id: int, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        row = conn.execute(_SUBMISSION_SELECT + "WHERE s.id = ?",
                           (submission_id,)).fetchone()
    if row is None or (row["user_id"] != user["id"] and user["role"] != "admin"):
        raise HTTPException(status_code=404, detail="Submission not found.")
    return {"submission": _submission_dict(row, include_code=True)}


@app.get("/api/profile/me")
def profile(request: Request) -> dict:
    from datetime import date, timedelta
    user = require_user(request)
    with db.connect() as conn:
        solved_rows = conn.execute(
            "SELECT p.difficulty, COUNT(DISTINCT s.problem_id) solved "
            "FROM submissions s JOIN problems p ON p.id = s.problem_id "
            "WHERE s.user_id = ? AND s.verdict = 'Accepted' "
            "GROUP BY p.difficulty", (user["id"],)).fetchall()
        totals = conn.execute(
            "SELECT difficulty, COUNT(*) c FROM problems WHERE is_published = 1 "
            "GROUP BY difficulty").fetchall()
        stats = conn.execute(
            "SELECT COUNT(*) total, SUM(verdict = 'Accepted') accepted "
            "FROM submissions WHERE user_id = ?", (user["id"],)).fetchone()
        days = conn.execute(
            "SELECT DISTINCT date(created_at) d FROM submissions "
            "WHERE user_id = ? ORDER BY d DESC", (user["id"],)).fetchall()
        recent = conn.execute(
            _SUBMISSION_SELECT + "WHERE s.user_id = ? ORDER BY s.id DESC LIMIT 10",
            (user["id"],)).fetchall()
    solved = {r["difficulty"]: r["solved"] for r in solved_rows}
    total_by = {r["difficulty"]: r["c"] for r in totals}
    active = {r["d"] for r in days}
    streak, cursor = 0, date.today()
    if cursor.isoformat() not in active:
        cursor -= timedelta(days=1)
    while cursor.isoformat() in active:
        streak += 1
        cursor -= timedelta(days=1)
    total_subs, accepted = stats["total"] or 0, stats["accepted"] or 0
    return {
        "user": db.public_user(user),
        "solved": {d: solved.get(d, 0) for d in ("Easy", "Medium", "Hard")},
        "solved_total": sum(solved.values()),
        "problems_total": {d: total_by.get(d, 0) for d in ("Easy", "Medium", "Hard")},
        "submissions_total": total_subs,
        "accepted_total": accepted,
        "acceptance_rate": round(accepted * 100 / total_subs, 1) if total_subs else None,
        "active_days": len(active),
        "streak_days": streak,
        "recent_submissions": [_submission_dict(r) for r in recent],
    }


@app.get("/api/leaderboard")
def leaderboard(limit: int = 50) -> dict:
    limit = max(1, min(limit, 200))
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT u.id, u.username, u.display_name, "
            " COUNT(DISTINCT CASE WHEN s.verdict = 'Accepted' THEN s.problem_id END) solved, "
            " COUNT(s.id) submissions, SUM(s.verdict = 'Accepted') accepted, "
            " MAX(s.created_at) last_active "
            "FROM users u LEFT JOIN submissions s ON s.user_id = u.id "
            "WHERE u.role = 'student' "
            "GROUP BY u.id ORDER BY solved DESC, accepted DESC, u.id LIMIT ?",
            (limit,)).fetchall()
    return {"leaderboard": [
        {"rank": i, "username": r["username"],
         "display_name": r["display_name"] or r["username"],
         "solved": r["solved"] or 0, "submissions": r["submissions"] or 0,
         "accepted": r["accepted"] or 0, "last_active": r["last_active"]}
        for i, r in enumerate(rows, start=1)]}


# --------------------------------------------------------------------------
# Admin
# --------------------------------------------------------------------------

@app.get("/api/admin/stats")
def admin_stats(request: Request) -> dict:
    require_admin(request)
    with db.connect() as conn:
        def one(sql: str) -> int:
            return conn.execute(sql).fetchone()["c"]
        total_subs = one("SELECT COUNT(*) c FROM submissions")
        accepted = one("SELECT COUNT(*) c FROM submissions WHERE verdict = 'Accepted'")
        recent = conn.execute(_SUBMISSION_SELECT + "ORDER BY s.id DESC LIMIT 10").fetchall()
        by_verdict = conn.execute(
            "SELECT verdict, COUNT(*) c FROM submissions GROUP BY verdict "
            "ORDER BY c DESC").fetchall()
        return {
            "problems_total": one("SELECT COUNT(*) c FROM problems"),
            "problems_published": one("SELECT COUNT(*) c FROM problems WHERE is_published = 1"),
            "users_total": one("SELECT COUNT(*) c FROM users"),
            "students_total": one("SELECT COUNT(*) c FROM users WHERE role = 'student'"),
            "submissions_total": total_subs,
            "accepted_total": accepted,
            "acceptance_rate": round(accepted * 100 / total_subs, 1) if total_subs else None,
            "test_cases_total": one("SELECT COUNT(*) c FROM test_cases"),
            "by_verdict": [{"verdict": r["verdict"], "count": r["c"]} for r in by_verdict],
            "recent_submissions": [_submission_dict(r) for r in recent],
        }


@app.get("/api/admin/problems")
def admin_problems(request: Request) -> dict:
    require_admin(request)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM problems ORDER BY updated_at DESC, id DESC").fetchall()
        problems = []
        for row in rows:
            p = db.problem_from_row(row, db.get_tests(conn, row["id"]),
                                    include_hidden=True)
            for key in ("statement", "visible_tests", "hidden_tests", "test_cases"):
                p.pop(key)
            p.update(_problem_stats(conn, row["id"]))
            problems.append(p)
    return {"problems": problems}


@app.get("/api/admin/problems/{problem_id}")
def admin_problem_detail(problem_id: int, request: Request) -> dict:
    require_admin(request)
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM problems WHERE id = ?",
                           (problem_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Problem not found.")
        problem = db.problem_from_row(row, db.get_tests(conn, row["id"]),
                                      include_hidden=True)
    return {"problem": problem}


def _write_problem(conn: sqlite3.Connection, req: ProblemIn,
                   admin_id: int, problem_id: int | None) -> int:
    starter = {**STARTERS, **{k: v for k, v in req.starter_code.items()
                               if k in STARTERS and v.strip()}}
    values = (req.slug, req.title, req.statement, req.input_format,
              req.output_format, json.dumps(req.constraints),
              json.dumps([e.model_dump() for e in req.examples]),
              req.difficulty,
              json.dumps([t.strip() for t in req.tags if t.strip()]),
              json.dumps(starter), req.time_limit_ms, int(req.is_published))
    if problem_id is None:
        cur = conn.execute(
            "INSERT INTO problems (slug, title, statement, input_format, output_format,"
            " constraints_json, examples_json, difficulty, tags_json, starter_code_json,"
            " time_limit_ms, is_published, created_by)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            values + (admin_id,))
        problem_id = cur.lastrowid
    else:
        conn.execute(
            "UPDATE problems SET slug = ?, title = ?, statement = ?, input_format = ?,"
            " output_format = ?, constraints_json = ?, examples_json = ?, difficulty = ?,"
            " tags_json = ?, starter_code_json = ?, time_limit_ms = ?, is_published = ?,"
            " updated_at = datetime('now') WHERE id = ?",
            values + (problem_id,))
        conn.execute("DELETE FROM test_cases WHERE problem_id = ?", (problem_id,))
    for order, t in enumerate(req.test_cases):
        conn.execute(
            "INSERT INTO test_cases (problem_id, input, expected_output, is_visible,"
            " sort_order) VALUES (?, ?, ?, ?, ?)",
            (problem_id, t.input, t.output, int(t.is_visible), order))
    return problem_id


def _check_slug_free(conn: sqlite3.Connection, slug: str,
                     exclude_id: int | None = None) -> None:
    row = db.get_problem_row(conn, slug)
    if row is not None and row["id"] != exclude_id:
        raise HTTPException(status_code=409,
                            detail=f"A problem with slug '{slug}' already exists.")


@app.post("/api/admin/problems", status_code=201)
def admin_create_problem(req: ProblemIn, request: Request) -> dict:
    admin = require_admin(request)
    with db.connect() as conn:
        _check_slug_free(conn, req.slug)
        problem_id = _write_problem(conn, req, admin["id"], None)
        row = conn.execute("SELECT * FROM problems WHERE id = ?",
                           (problem_id,)).fetchone()
        problem = db.problem_from_row(row, db.get_tests(conn, problem_id),
                                      include_hidden=True)
    return {"problem": problem}


@app.put("/api/admin/problems/{problem_id}")
def admin_update_problem(problem_id: int, req: ProblemIn, request: Request) -> dict:
    admin = require_admin(request)
    with db.connect() as conn:
        if conn.execute("SELECT id FROM problems WHERE id = ?",
                        (problem_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail="Problem not found.")
        _check_slug_free(conn, req.slug, exclude_id=problem_id)
        _write_problem(conn, req, admin["id"], problem_id)
        row = conn.execute("SELECT * FROM problems WHERE id = ?",
                           (problem_id,)).fetchone()
        problem = db.problem_from_row(row, db.get_tests(conn, problem_id),
                                      include_hidden=True)
    return {"problem": problem}


@app.delete("/api/admin/problems/{problem_id}")
def admin_delete_problem(problem_id: int, request: Request) -> dict:
    require_admin(request)
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM problems WHERE id = ?", (problem_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Problem not found.")
    return {"ok": True, "deleted_id": problem_id}


@app.post("/api/admin/problems/{problem_id}/publish")
def admin_publish(problem_id: int, req: PublishRequest, request: Request) -> dict:
    require_admin(request)
    with db.connect() as conn:
        cur = conn.execute(
            "UPDATE problems SET is_published = ?, updated_at = datetime('now') "
            "WHERE id = ?", (int(req.is_published), problem_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Problem not found.")
    return {"ok": True, "id": problem_id, "is_published": req.is_published}


@app.get("/api/admin/submissions")
def admin_submissions(request: Request, limit: int = 50) -> dict:
    require_admin(request)
    limit = max(1, min(limit, 200))
    with db.connect() as conn:
        rows = conn.execute(
            _SUBMISSION_SELECT + "ORDER BY s.id DESC LIMIT ?", (limit,)).fetchall()
    return {"submissions": [_submission_dict(r) for r in rows]}


@app.get("/api/admin/users")
def admin_users(request: Request) -> dict:
    require_admin(request)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT u.*, COUNT(DISTINCT CASE WHEN s.verdict = 'Accepted' "
            " THEN s.problem_id END) solved, COUNT(s.id) submissions "
            "FROM users u LEFT JOIN submissions s ON s.user_id = u.id "
            "GROUP BY u.id ORDER BY u.id").fetchall()
    return {"users": [{**db.public_user(r), "solved": r["solved"] or 0,
                       "submissions": r["submissions"] or 0} for r in rows]}


# --------------------------------------------------------------------------
# Admin PDF import: upload -> preview -> confirm (never blind publish)
# --------------------------------------------------------------------------

@app.get("/api/admin/import/template.pdf")
def import_template(request: Request) -> Response:
    require_admin(request)
    return Response(
        content=pdf_import.build_template_pdf(), media_type="application/pdf",
        headers={"Content-Disposition":
                 'attachment; filename="codearena-import-template.pdf"'})


@app.get("/api/admin/import/template")
def import_template_text(request: Request) -> dict:
    require_admin(request)
    return {"template": pdf_import.TEMPLATE_TEXT,
            "max_pdf_mb": pdf_import.MAX_PDF_BYTES // (1024 * 1024)}


@app.post("/api/admin/import/pdf")
async def import_pdf_preview(request: Request,
                             file: UploadFile = File(...)) -> dict:
    require_admin(request)
    data = await file.read(pdf_import.MAX_PDF_BYTES + 1)
    try:
        result = pdf_import.parse_pdf(data)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # Flag slug clashes with existing problems so admin can rename in preview.
    with db.connect() as conn:
        for p in result["problems"]:
            if p.get("slug") and db.get_problem_row(conn, p["slug"]) is not None:
                p.setdefault("_errors", []).append(
                    f"slug '{p['slug']}' already exists — rename it before import.")
    result["filename"] = file.filename
    return result


@app.post("/api/admin/import/confirm", status_code=201)
def import_confirm(req: ImportConfirmRequest, request: Request) -> dict:
    admin = require_admin(request)
    created, skipped = [], []
    with db.connect() as conn:
        for problem_in in req.problems:
            if db.get_problem_row(conn, problem_in.slug) is not None:
                skipped.append({"slug": problem_in.slug,
                                "reason": "slug already exists"})
                continue
            problem_in.is_published = req.publish
            problem_id = _write_problem(conn, problem_in, admin["id"], None)
            created.append({"id": problem_id, "slug": problem_in.slug,
                            "title": problem_in.title,
                            "test_cases": len(problem_in.test_cases),
                            "is_published": req.publish})
    return {"created": created, "skipped": skipped,
            "created_count": len(created), "skipped_count": len(skipped)}


# --------------------------------------------------------------------------
# Web UI
# --------------------------------------------------------------------------

@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/embed")
def embed() -> FileResponse:
    """Same UI, intended for iframe embedding (e.g. inside MyLAT)."""
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
