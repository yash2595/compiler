"""CodeArena v7 crazy modes (practice only).

Ghost Race, Reverse Engineering + Code Golf, Bug Hunt, Break My Code,
Algorithm Visualizer Arena and Interview Simulator.

Rules honoured everywhere: hidden test data never leaves the server
(judging uses reveal_count=0 or only visible/generated cases), help
features are practice-only, contests/proctoring are untouched.
"""

from __future__ import annotations

import heapq
import json
import random
import re
import sqlite3
from collections import deque
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from . import analyzer as analyzer_mod
from . import db
from . import judge as judge_engine
from . import security as security_mod
from .bug_hunt_data import BUG_CHALLENGES
from .v6 import require_user, _published_problem, _judge_slot_or_429

router = APIRouter()


def _judge_all(request, user, problem, code, language):
    """Judge against every test, reveal nothing (counts only)."""
    with db.connect() as conn:
        tests = [{"input": t["input"], "output": t["expected_output"]}
                 for t in db.get_tests(conn, problem["id"])]
    language = analyzer_mod.normalize_language(language or "python", code)
    if language not in judge_engine.LANGUAGES:
        raise HTTPException(status_code=422,
                            detail=f"Unknown language: {language}")
    try:
        with _judge_slot_or_429(request, user):
            return judge_engine.judge(
                language, code, tests, reveal_count=0,
                time_limit=max(0.1, problem["time_limit_ms"] / 1000)), language
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=exc.message) from exc


def _record_score(conn, user_id, mode, challenge, score, detail):
    conn.execute(
        "INSERT INTO crazy_scores (user_id, mode, challenge, score, "
        "detail_json) VALUES (?, ?, ?, ?, ?)",
        (user_id, mode, challenge, float(score), json.dumps(detail)))


# ==========================================================================
# 1. GHOST RACE
# ==========================================================================

def normalize_events(events: list[dict]) -> list[dict]:
    """Clean a recorded timeline: sorted, monotonic passed, deduped."""
    cleaned, best = [], 0
    for e in sorted(events or [], key=lambda x: x.get("t_ms", 0)):
        t = max(0, int(e.get("t_ms", 0)))
        passed = max(best, int(e.get("passed", 0)))
        if cleaned and cleaned[-1]["t_ms"] == t:
            cleaned[-1]["passed"] = passed
        elif not cleaned or passed > best or t > cleaned[-1]["t_ms"]:
            cleaned.append({"t_ms": t, "passed": passed})
        best = max(best, passed)
    return cleaned


def ghost_progress_at(events: list[dict], t_ms: int, total: int) -> float:
    """Ghost completion fraction (0..1) at time t_ms, interpolated
    between recorded events so the bar moves smoothly."""
    if not events or total <= 0:
        return 0.0
    if t_ms <= events[0]["t_ms"]:
        return min(1.0, events[0]["passed"] / total) if t_ms > 0 else 0.0
    for prev, nxt in zip(events, events[1:]):
        if prev["t_ms"] <= t_ms <= nxt["t_ms"]:
            span = max(1, nxt["t_ms"] - prev["t_ms"])
            frac = (t_ms - prev["t_ms"]) / span
            passed = prev["passed"] + frac * (nxt["passed"] - prev["passed"])
            return min(1.0, passed / total)
    return min(1.0, events[-1]["passed"] / total)


def pace_timeline(passed: int, total: int, duration_ms: int) -> list[dict]:
    """Pace-model timeline from a past submission when no recorded
    ghost run exists yet (labelled honestly in the API response)."""
    duration_ms = max(30_000, min(1_800_000, int(duration_ms or 300_000)))
    steps = max(1, passed)
    return [{"t_ms": int(duration_ms * (i + 1) / (steps + 1)),
             "passed": i + 1} for i in range(steps)] + \
           [{"t_ms": duration_ms, "passed": passed}]


class GhostStartRequest(BaseModel):
    problem_slug: str = Field(max_length=200)
    opponent: str = Field(default="mine", max_length=16)  # mine | top


class GhostSubmitRequest(BaseModel):
    problem_slug: str = Field(max_length=200)
    code: str = Field(max_length=100_000)
    language: str = Field(default="python", max_length=32)
    elapsed_ms: int = 0
    ghost_duration_ms: int = 0


@router.post("/api/ghost/start")
def ghost_start(req: GhostStartRequest, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        problem = _published_problem(conn, req.problem_slug)
        total = conn.execute(
            "SELECT COUNT(*) c FROM test_cases WHERE problem_id = ?",
            (problem["id"],)).fetchone()["c"]
        if req.opponent == "top":
            run = conn.execute(
                "SELECT * FROM ghost_runs WHERE problem_id = ? "
                "AND accepted = 1 AND user_id != ? "
                "ORDER BY duration_ms ASC LIMIT 1",
                (problem["id"], user["id"])).fetchone()
            label = "Arena Ghost — top solver (anonymized)"
        else:
            run = conn.execute(
                "SELECT * FROM ghost_runs WHERE problem_id = ? "
                "AND user_id = ? AND accepted = 1 "
                "ORDER BY duration_ms ASC LIMIT 1",
                (problem["id"], user["id"])).fetchone()
            label = "Your past best"
        if run is not None:
            events = normalize_events(db.loads(run["events_json"], []))
            source = "recorded"
            duration = run["duration_ms"]
        else:
            # Fall back to a pace model from the best past submission.
            if req.opponent == "top":
                sub = conn.execute(
                    "SELECT passed, total, runtime_ms FROM submissions "
                    "WHERE problem_id = ? AND verdict = 'Accepted' "
                    "AND user_id != ? ORDER BY runtime_ms ASC LIMIT 1",
                    (problem["id"], user["id"])).fetchone()
            else:
                sub = conn.execute(
                    "SELECT passed, total, runtime_ms FROM submissions "
                    "WHERE problem_id = ? AND verdict = 'Accepted' "
                    "AND user_id = ? ORDER BY runtime_ms ASC LIMIT 1",
                    (problem["id"], user["id"])).fetchone()
            if sub is not None:
                events = pace_timeline(total, total, 240_000)
                source = "pace-model"
                duration = 240_000
                label += " (pace model — first recorded run replaces it)"
            else:
                events = pace_timeline(total, total, 360_000)
                source = "arena-pace"
                duration = 360_000
                label = "Arena Pace Ghost — beat 6:00 to set your ghost"
        statement = db.problem_from_row(
            problem, db.get_tests(conn, problem["id"]))
    # Never expose test counts split; total progress uses passed only.
    return {"problem": {"slug": problem["slug"], "title": problem["title"],
                        "difficulty": problem["difficulty"],
                        "statement": statement["statement"],
                        "examples": statement["examples"],
                        "starter_code": statement["starter_code"]},
            "ghost": {"label": label, "source": source,
                      "duration_ms": duration, "events": events,
                      "total": total}}


@router.post("/api/ghost/submit")
def ghost_submit(req: GhostSubmitRequest, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        problem = _published_problem(conn, req.problem_slug)
    result, language = _judge_all(request, user, problem, req.code,
                                  req.language)
    elapsed = max(0, min(3_600_000, int(req.elapsed_ms or 0)))
    accepted = result.verdict == "Accepted"
    ghost_duration = max(0, int(req.ghost_duration_ms or 0))
    won = bool(accepted and ghost_duration and elapsed < ghost_duration)
    with db.connect() as conn:
        events = [{"t_ms": elapsed, "passed": result.passed}]
        conn.execute(
            "INSERT INTO ghost_runs (user_id, problem_id, events_json, "
            "duration_ms, accepted) VALUES (?, ?, ?, ?, ?)",
            (user["id"], problem["id"], json.dumps(events), elapsed,
             1 if accepted else 0))
        conn.execute(
            "INSERT INTO submissions (user_id, problem_id, language, code, "
            "verdict, passed, total, runtime_ms, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ghost')",
            (user["id"], problem["id"], language, req.code, result.verdict,
             result.passed, result.total, result.runtime_ms))
        if won:
            _record_score(conn, user["id"], "ghost", problem["slug"], 100,
                          {"elapsed_ms": elapsed,
                           "ghost_ms": ghost_duration})
    return {"verdict": result.verdict, "passed": result.passed,
            "total": result.total, "runtime_ms": result.runtime_ms,
            "elapsed_ms": elapsed, "won": won,
            "message": ("Ghost ko hara diya! Ye run ab tera naya ghost hai."
                        if won else
                        "Accepted — lekin ghost tez tha. Phir race kar!"
                        if accepted else
                        "Abhi Accepted nahi — ghost aage nikal raha hai!")}


# ==========================================================================
# 2. REVERSE ENGINEERING + CODE GOLF
# ==========================================================================

def _rule_square_plus(inp: str) -> str:
    return str(int(inp.strip()) ** 2 + 1)


def _rule_reverse_words(inp: str) -> str:
    return " ".join(inp.strip().split()[::-1])


def _rule_vowel_count_x2(inp: str) -> str:
    return str(sum(c in "aeiouAEIOU" for c in inp) * 2)


def _rule_digit_sum_cube(inp: str) -> str:
    return str(sum(int(c) for c in inp.strip() if c.isdigit()) ** 3)


def _rule_caesar3(inp: str) -> str:
    out = []
    for c in inp.strip():
        if c.isalpha():
            base = ord("a") if c.islower() else ord("A")
            out.append(chr((ord(c) - base + 3) % 26 + base))
        else:
            out.append(c)
    return "".join(out)


def _rule_collatz_steps(inp: str) -> str:
    n, steps = int(inp.strip()), 0
    while n != 1 and steps < 10000:
        n = n // 2 if n % 2 == 0 else 3 * n + 1
        steps += 1
    return str(steps)


REVERSE_CHALLENGES = [
    {"id": "rev-square", "title": "Mystery Rule #1", "difficulty": "Easy",
     "kind": "reverse", "pairs": ["3", "5", "10", "0"],
     "check_inputs": ["7", "12", "-4"], "rule": _rule_square_plus,
     "hint": "Output input se kaafi bada hai — kuch multiply ho raha hai."},
    {"id": "rev-words", "title": "Mystery Rule #2", "difficulty": "Easy",
     "kind": "reverse", "pairs": ["hello brave world", "code arena rocks",
                                  "one two"],
     "check_inputs": ["alpha beta gamma", "solo"],
     "rule": _rule_reverse_words,
     "hint": "Words wahi hain, bas order ulta hai."},
    {"id": "rev-vowels", "title": "Mystery Rule #3", "difficulty": "Medium",
     "kind": "reverse", "pairs": ["CodeArena", "xyz", "Programming"],
     "check_inputs": ["banana", "AEIOU"], "rule": _rule_vowel_count_x2,
     "hint": "Kuch gin raha hai, phir double kar raha hai."},
    {"id": "rev-digits", "title": "Mystery Rule #4", "difficulty": "Medium",
     "kind": "reverse", "pairs": ["123", "999", "40"],
     "check_inputs": ["555", "1000"], "rule": _rule_digit_sum_cube,
     "hint": "Pehle digits ka kuch hota hai, phir power lagti hai."},
    {"id": "rev-caesar", "title": "Mystery Rule #5", "difficulty": "Medium",
     "kind": "reverse", "pairs": ["abc", "Hello", "xyz"],
     "check_inputs": ["Code", "zzz"], "rule": _rule_caesar3,
     "hint": "Har letter aage khisak raha hai — kitna?"},
    {"id": "rev-collatz", "title": "Mystery Rule #6", "difficulty": "Hard",
     "kind": "reverse", "pairs": ["6", "27", "1"],
     "check_inputs": ["7", "100"], "rule": _rule_collatz_steps,
     "hint": "Even par aadha, odd par 3n+1 — 1 tak kitne steps?"},
]

GOLF_CHALLENGES = [
    {"id": "golf-triangle", "title": "Star Triangle", "difficulty": "Easy",
     "kind": "golf", "par": 45,
     "target": "*\n**\n***\n****\n*****",
     "brief": "5 rows ka star triangle print karo. Kam characters = zyada score."},
    {"id": "golf-fizzbuzz", "title": "FizzBuzz 1..30", "difficulty": "Easy",
     "kind": "golf", "par": 90,
     "target": "\n".join("FizzBuzz" if i % 15 == 0 else "Fizz" if i % 3 == 0
                         else "Buzz" if i % 5 == 0 else str(i)
                         for i in range(1, 31)),
     "brief": "1 se 30 tak FizzBuzz, sabse chhote code me."},
    {"id": "golf-powers", "title": "Powers of Two", "difficulty": "Easy",
     "kind": "golf", "par": 35,
     "target": "\n".join(str(2 ** i) for i in range(11)),
     "brief": "2^0 se 2^10 tak har line me ek number."},
    {"id": "golf-chess", "title": "Chessboard 8x8", "difficulty": "Medium",
     "kind": "golf", "par": 55,
     "target": "\n".join("".join("#" if (r + c) % 2 else "."
                                for c in range(8)) for r in range(8)),
     "brief": "8x8 chessboard — '.' aur '#' alternate."},
    {"id": "golf-primes", "title": "Primes under 50", "difficulty": "Medium",
     "kind": "golf", "par": 80,
     "target": " ".join(str(n) for n in range(2, 50)
                        if all(n % d for d in range(2, int(n ** .5) + 1))),
     "brief": "50 se chhote saare primes, space-separated, ek line me."},
    {"id": "golf-pyramid", "title": "Number Pyramid", "difficulty": "Medium",
     "kind": "golf", "par": 60,
     "target": "\n".join(" ".join(str(i) for i in range(1, r + 1))
                         for r in range(1, 7)),
     "brief": "1 / 1 2 / 1 2 3 ... 6 rows ki pyramid."},
    {"id": "golf-fib", "title": "Fibonacci 15", "difficulty": "Hard",
     "kind": "golf", "par": 55,
     "target": " ".join(str(x) for x in
                        [0, 1, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 144, 233, 377]),
     "brief": "Pehle 15 Fibonacci numbers, space-separated."},
    {"id": "golf-hollow", "title": "Hollow Square", "difficulty": "Hard",
     "kind": "golf", "par": 70,
     "target": "*****\n*   *\n*   *\n*   *\n*****",
     "brief": "5x5 khokhla (hollow) square stars se."},
]

ALL_REVERSE = {c["id"]: c for c in REVERSE_CHALLENGES + GOLF_CHALLENGES}


def golf_score(chars: int, par: int) -> dict:
    stars = 3 if chars <= par else 2 if chars <= par * 1.6 else 1
    score = max(10, round(1000 * par / max(1, chars)))
    return {"chars": chars, "par": par, "stars": stars, "score": score}


@router.get("/api/reverse/challenges")
def reverse_challenges(request: Request) -> dict:
    require_user(request)
    out = []
    for c in REVERSE_CHALLENGES:
        out.append({"id": c["id"], "title": c["title"], "kind": "reverse",
                    "difficulty": c["difficulty"], "hint": c["hint"],
                    "pairs": [{"input": i, "output": c["rule"](i)}
                              for i in c["pairs"]]})
    for c in GOLF_CHALLENGES:
        out.append({"id": c["id"], "title": c["title"], "kind": "golf",
                    "difficulty": c["difficulty"], "par": c["par"],
                    "brief": c["brief"], "target": c["target"]})
    return {"challenges": out}


class ReverseSubmitRequest(BaseModel):
    challenge_id: str = Field(max_length=64)
    code: str = Field(max_length=100_000)
    language: str = Field(default="python", max_length=32)


@router.post("/api/reverse/submit")
def reverse_submit(req: ReverseSubmitRequest, request: Request) -> dict:
    user = require_user(request)
    challenge = ALL_REVERSE.get(req.challenge_id)
    if challenge is None:
        raise HTTPException(status_code=404, detail="Challenge not found.")
    language = analyzer_mod.normalize_language(req.language, req.code)
    if language not in judge_engine.LANGUAGES:
        raise HTTPException(status_code=422,
                            detail=f"Unknown language: {req.language}")
    if challenge["kind"] == "reverse":
        tests = [{"input": i, "output": challenge["rule"](i)}
                 for i in challenge["pairs"] + challenge["check_inputs"]]
    else:
        tests = [{"input": "", "output": challenge["target"]}]
    try:
        with _judge_slot_or_429(request, user):
            result = judge_engine.judge(language, req.code, tests,
                                        reveal_count=len(tests))
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=exc.message) from exc
    chars = len(req.code.strip())
    payload = {"verdict": result.verdict, "passed": result.passed,
               "total": result.total, "chars": chars,
               "tests": [{"input": t.input, "expected": t.expected,
                          "actual": t.actual, "status": t.status}
                         for t in result.tests]}
    if result.verdict == "Accepted":
        if challenge["kind"] == "golf":
            payload.update(golf_score(chars, challenge["par"]))
        else:
            payload.update({"score": 500, "stars": 3})
        with db.connect() as conn:
            _record_score(conn, user["id"], "reverse", challenge["id"],
                          payload["score"],
                          {"chars": chars, "kind": challenge["kind"]})
    return payload


# ==========================================================================
# 3. BUG HUNT
# ==========================================================================

def bug_score(elapsed_sec: int, attempts: int, difficulty: str) -> int:
    base = {"Easy": 500, "Medium": 800, "Hard": 1200}.get(difficulty, 500)
    time_penalty = min(base // 2, max(0, elapsed_sec - 60) * 2)
    attempt_penalty = max(0, attempts - 1) * 75
    return max(50, base - time_penalty - attempt_penalty)


@router.get("/api/bug-hunt/challenges")
def bug_hunt_list(request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        solved = {r["challenge"] for r in conn.execute(
            "SELECT DISTINCT challenge FROM crazy_scores "
            "WHERE user_id = ? AND mode = 'bug-hunt'", (user["id"],))}
    return {"challenges": [
        {"id": c["slug"], "title": c["title"],
         "difficulty": c["difficulty"], "category": c["category"],
         "solved_by_me": c["slug"] in solved}
        for c in BUG_CHALLENGES]}


@router.get("/api/bug-hunt/challenges/{challenge_id}")
def bug_hunt_get(challenge_id: str, request: Request) -> dict:
    require_user(request)
    challenge = next((c for c in BUG_CHALLENGES
                      if c["slug"] == challenge_id), None)
    if challenge is None:
        raise HTTPException(status_code=404, detail="Challenge not found.")
    with db.connect() as conn:
        problem = _published_problem(conn, challenge["slug"])
        statement = db.problem_from_row(problem, [])
    return {"id": challenge["slug"], "title": challenge["title"],
            "difficulty": challenge["difficulty"],
            "category": challenge["category"],
            "statement": statement["statement"],
            "buggy_code": challenge["buggy_code"],
            "failing": challenge["failing"],
            "verdict": challenge["verdict"]}


class BugSubmitRequest(BaseModel):
    code: str = Field(max_length=100_000)
    language: str = Field(default="python", max_length=32)
    elapsed_sec: int = 0


@router.post("/api/bug-hunt/challenges/{challenge_id}/submit")
def bug_hunt_submit(challenge_id: str, req: BugSubmitRequest,
                    request: Request) -> dict:
    user = require_user(request)
    challenge = next((c for c in BUG_CHALLENGES
                      if c["slug"] == challenge_id), None)
    if challenge is None:
        raise HTTPException(status_code=404, detail="Challenge not found.")
    with db.connect() as conn:
        problem = _published_problem(conn, challenge["slug"])
        attempts = conn.execute(
            "SELECT COUNT(*) c FROM crazy_scores WHERE user_id = ? "
            "AND mode = 'bug-hunt-attempt' AND challenge = ?",
            (user["id"], challenge_id)).fetchone()["c"] + 1
        _record_score(conn, user["id"], "bug-hunt-attempt", challenge_id,
                      0, {})
    result, language = _judge_all(request, user, problem, req.code,
                                  req.language)
    fixed = result.verdict == "Accepted"
    score = bug_score(max(0, int(req.elapsed_sec or 0)), attempts,
                      challenge["difficulty"]) if fixed else 0
    if fixed:
        with db.connect() as conn:
            _record_score(conn, user["id"], "bug-hunt", challenge_id, score,
                          {"attempts": attempts,
                           "elapsed_sec": req.elapsed_sec,
                           "category": challenge["category"]})
    return {"verdict": result.verdict, "passed": result.passed,
            "total": result.total, "fixed": fixed, "attempts": attempts,
            "score": score,
            "message": ("Bug pakda gaya! Code fix ho gaya."
                        if fixed else
                        "Abhi bhi fail hai — failing case ko dhyaan se dekho.")}


# ==========================================================================
# 4. BREAK MY CODE (adversarial / property-based)
# ==========================================================================

def _numeric_tokens(line: str) -> list[int] | None:
    parts = line.split()
    if not parts:
        return None
    try:
        return [int(p) for p in parts]
    except ValueError:
        return None


def generate_attack_inputs(visible_inputs: list[str]) -> list[dict]:
    """Structure-preserving edge-case mutations of visible inputs.
    Every candidate is validated against the reference solution before
    it can become a counterexample, so invalid shapes are discarded."""
    attacks: list[dict] = []
    seen: set[str] = set()

    def add(category: str, value: str):
        value = value.strip("\n")
        if value not in seen and len(attacks) < 16:
            seen.add(value)
            attacks.append({"category": category, "input": value})

    for raw in visible_inputs:
        lines = [l for l in raw.strip().split("\n")]
        first = _numeric_tokens(lines[0]) if lines else None
        # n + array shape
        if first and len(first) == 1 and len(lines) >= 2:
            n = first[0]
            arr = _numeric_tokens(lines[1]) or []
            rest = lines[2:]
            def build(values, n_override=None):
                head = str(n_override if n_override is not None
                           else len(values))
                return "\n".join([head, " ".join(map(str, values))] + rest)
            add("all-duplicates", build([7] * max(1, n)))
            add("all-zeros", build([0] * max(1, n)))
            add("negatives", build([-5, -1, -9, -3, -7][:max(1, n)]))
            add("sorted", build(sorted(arr) if arr else [1, 2, 3]))
            add("reverse-sorted",
                build(sorted(arr, reverse=True) if arr else [3, 2, 1]))
            add("single-element", build([42]))
            add("overflow-values",
                build([10 ** 9, -10 ** 9, 10 ** 9 - 1][:max(1, n)]))
            big = [(i * 37) % 1000 - 500 for i in range(300)]
            add("large-input", build(big))
            continue
        if first and len(first) >= 2 and len(lines) == 1:
            add("all-zeros", " ".join("0" for _ in first))
            add("negatives", " ".join(str(-abs(x) - 1) for x in first))
            add("overflow-values",
                " ".join(str(10 ** 9) for _ in first))
            add("duplicates", " ".join(str(first[0]) for _ in first))
            continue
        if first and len(first) == 1 and len(lines) == 1:
            for cat, val in [("zero", "0"), ("one", "1"),
                             ("negative", "-5"), ("large", "1000"),
                             ("overflow-values", str(10 ** 9))]:
                add(cat, val)
            continue
        # text line shape
        text = lines[0] if lines else ""
        if text:
            add("single-char", text[0])
            add("repeated-char", text[0] * 20)
            add("palindrome", text + text[::-1])
            add("uppercase", text.upper())
            add("with-spaces", text + " " + text)
    return attacks


@router.get("/api/break/problems")
def break_problems(request: Request) -> dict:
    require_user(request)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT p.slug, p.title, p.difficulty FROM problems p "
            "JOIN editorials e ON e.problem_id = p.id "
            "WHERE p.is_published = 1 AND e.reference_json != '{}' "
            "ORDER BY p.title").fetchall()
    return {"problems": [dict(r) for r in rows]}


class BreakRequest(BaseModel):
    problem_slug: str = Field(max_length=200)
    code: str = Field(max_length=100_000)
    language: str = Field(default="python", max_length=32)


@router.post("/api/break/attack")
def break_attack(req: BreakRequest, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        problem = _published_problem(conn, req.problem_slug)
        tests = db.get_tests(conn, problem["id"])
        visible = [t["input"] for t in tests if t["is_visible"]]
        row = conn.execute(
            "SELECT reference_json FROM editorials WHERE problem_id = ?",
            (problem["id"],)).fetchone()
    reference = db.loads(row["reference_json"], {}) if row else {}
    ref_code = reference.get("python")
    if not ref_code:
        raise HTTPException(
            status_code=422,
            detail="Is problem ke liye reference solution available nahi "
                   "hai — Break My Code list se problem chuno.")
    language = analyzer_mod.normalize_language(req.language, req.code)
    if language not in judge_engine.LANGUAGES:
        raise HTTPException(status_code=422,
                            detail=f"Unknown language: {req.language}")
    candidates = generate_attack_inputs(visible)
    valid: list[dict] = []
    try:
        with _judge_slot_or_429(request, user):
            for cand in candidates:
                ref_run = judge_engine.run_custom(
                    "python", ref_code, cand["input"])
                if ref_run.status != "ok":
                    continue  # invalid shape for this problem — discard
                valid.append({**cand, "expected": ref_run.stdout})
            if not valid:
                raise HTTPException(
                    status_code=422,
                    detail="Koi valid edge-case input generate nahi ho paya.")
            result = judge_engine.judge(
                language, req.code,
                [{"input": v["input"], "output": v["expected"]}
                 for v in valid],
                reveal_count=len(valid), time_limit=2.0)
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=exc.message) from exc
    attacks = []
    counterexample = None
    for cand, test in zip(valid, result.tests):
        entry = {"category": cand["category"], "input": cand["input"],
                 "expected": cand["expected"].strip(),
                 "actual": (test.actual or "").strip(),
                 "status": test.status}
        attacks.append(entry)
        if counterexample is None and test.status != "passed":
            counterexample = entry
    survived = counterexample is None
    if survived:
        with db.connect() as conn:
            _record_score(conn, user["id"], "break", req.problem_slug, 300,
                          {"attacks": len(attacks)})
    return {"survived": survived, "attacks_tried": len(attacks),
            "passed": result.passed, "counterexample": counterexample,
            "attacks": attacks,
            "message": ("Tera code saare attacks jhel gaya — solid hai bhai!"
                        if survived else
                        f"Tera code yahan toota: {counterexample['category']} "
                        "case par.")}


# ==========================================================================
# 5. ALGORITHM VISUALIZER ARENA
# ==========================================================================

def _sort_steps(algo: str, arr: list[int]) -> list[dict]:
    a = list(arr)
    steps: list[dict] = []
    counters = {"comparisons": 0, "swaps": 0}

    def snap(note, highlight=(), sorted_idx=()):
        steps.append({"array": list(a), "highlight": list(highlight),
                      "sorted": list(sorted_idx), "note": note,
                      **counters})

    snap("Shuruaat — unsorted array")
    if algo == "bubble":
        n = len(a)
        for i in range(n):
            swapped = False
            for j in range(n - 1 - i):
                counters["comparisons"] += 1
                if a[j] > a[j + 1]:
                    a[j], a[j + 1] = a[j + 1], a[j]
                    counters["swaps"] += 1
                    swapped = True
                    snap(f"{a[j]} aur {a[j+1]} swap — bada element right gaya",
                         (j, j + 1), range(n - i, n))
                else:
                    snap(f"{a[j]} ≤ {a[j+1]} — order sahi hai",
                         (j, j + 1), range(n - i, n))
            if not swapped:
                break
    elif algo == "quick":
        def qs(lo, hi):
            if lo >= hi:
                return
            pivot, i = a[hi], lo
            snap(f"Pivot = {pivot} (index {hi})", (hi,))
            for j in range(lo, hi):
                counters["comparisons"] += 1
                if a[j] < pivot:
                    a[i], a[j] = a[j], a[i]
                    counters["swaps"] += 1
                    snap(f"{a[i]} pivot se chhota — left side gaya", (i, j))
                    i += 1
                else:
                    snap(f"{a[j]} pivot se bada/barabar — right rahega", (j,))
            a[i], a[hi] = a[hi], a[i]
            counters["swaps"] += 1
            snap(f"Pivot {pivot} apni sahi jagah (index {i}) par", (i,))
            qs(lo, i - 1)
            qs(i + 1, hi)
        qs(0, len(a) - 1)
    elif algo == "merge":
        def ms(lo, hi):
            if hi - lo <= 1:
                return
            mid = (lo + hi) // 2
            ms(lo, mid)
            ms(mid, hi)
            merged, i, j = [], lo, mid
            while i < mid and j < hi:
                counters["comparisons"] += 1
                if a[i] <= a[j]:
                    merged.append(a[i]); i += 1
                else:
                    merged.append(a[j]); j += 1
            merged += a[i:mid] + a[j:hi]
            for k, value in enumerate(merged):
                if a[lo + k] != value:
                    counters["swaps"] += 1
                a[lo + k] = value
            snap(f"[{lo}:{hi}] merge ho gaya — sorted tukda taiyaar",
                 range(lo, hi))
        ms(0, len(a))
    snap("Sorted! Har element apni jagah par hai.", (), range(len(a)))
    return steps


def _binary_search_steps(arr: list[int], target: int) -> list[dict]:
    a = sorted(arr)
    steps, lo, hi, comparisons = [], 0, len(a) - 1, 0
    steps.append({"array": a, "highlight": [], "sorted": list(range(len(a))),
                  "note": f"Sorted array me {target} dhoondh rahe hain",
                  "comparisons": 0, "swaps": 0, "lo": lo, "hi": hi})
    found = -1
    while lo <= hi:
        mid = (lo + hi) // 2
        comparisons += 1
        if a[mid] == target:
            found = mid
            steps.append({"array": a, "highlight": [mid],
                          "sorted": list(range(len(a))),
                          "note": f"Mil gaya! {target} index {mid} par hai "
                                  f"({comparisons} comparisons)",
                          "comparisons": comparisons, "swaps": 0,
                          "lo": lo, "hi": hi, "found": mid})
            break
        if a[mid] < target:
            steps.append({"array": a, "highlight": [mid],
                          "sorted": list(range(len(a))),
                          "note": f"a[{mid}]={a[mid]} < {target} — right half "
                                  "me dekho, left discard",
                          "comparisons": comparisons, "swaps": 0,
                          "lo": lo, "hi": hi})
            lo = mid + 1
        else:
            steps.append({"array": a, "highlight": [mid],
                          "sorted": list(range(len(a))),
                          "note": f"a[{mid}]={a[mid]} > {target} — left half "
                                  "me dekho, right discard",
                          "comparisons": comparisons, "swaps": 0,
                          "lo": lo, "hi": hi})
            hi = mid - 1
    if found < 0:
        steps.append({"array": a, "highlight": [],
                      "sorted": list(range(len(a))),
                      "note": f"{target} array me nahi hai "
                              f"({comparisons} comparisons me pata chal gaya)",
                      "comparisons": comparisons, "swaps": 0,
                      "lo": lo, "hi": hi, "found": -1})
    return steps


DEFAULT_GRID = [
    "S....#....",
    ".##..#..#.",
    ".#...#..#.",
    ".#.###..#.",
    ".#......#.",
    ".#####.#..",
    "......#..G",
]


def _grid_steps(algo: str, grid: list[str]) -> list[dict]:
    rows, cols = len(grid), len(grid[0])
    start = goal = None
    walls = set()
    for r in range(rows):
        for c in range(cols):
            if grid[r][c] == "S":
                start = (r, c)
            elif grid[r][c] == "G":
                goal = (r, c)
            elif grid[r][c] == "#":
                walls.add((r, c))
    # Deterministic cell weights for Dijkstra (1..4).
    weight = {(r, c): (r * 3 + c * 7) % 4 + 1
              for r in range(rows) for c in range(cols)}
    steps: list[dict] = []
    visited: list[tuple[int, int]] = []
    parent: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
    dist = {start: 0}

    def snap(note, frontier=(), path=()):
        steps.append({"grid": grid, "visited": [list(v) for v in visited],
                      "frontier": [list(v) for v in frontier],
                      "path": [list(v) for v in path], "note": note,
                      "comparisons": len(visited), "swaps": 0})

    def neighbours(cell):
        r, c = cell
        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nxt = (r + dr, c + dc)
            if 0 <= nxt[0] < rows and 0 <= nxt[1] < cols \
                    and nxt not in walls:
                yield nxt

    snap(f"{algo.upper()} shuru — S se G tak ka rasta dhoondho")
    found = False
    if algo == "bfs":
        queue = deque([start])
        seen = {start}
        while queue and not found:
            cell = queue.popleft()
            visited.append(cell)
            if cell == goal:
                found = True
                break
            for nxt in neighbours(cell):
                if nxt not in seen:
                    seen.add(nxt)
                    parent[nxt] = cell
                    queue.append(nxt)
            snap(f"Cell {cell} explore — queue me {len(queue)} cells",
                 list(queue))
    elif algo == "dfs":
        stack = [start]
        seen = set()
        while stack and not found:
            cell = stack.pop()
            if cell in seen:
                continue
            seen.add(cell)
            visited.append(cell)
            if cell == goal:
                found = True
                break
            for nxt in neighbours(cell):
                if nxt not in seen:
                    parent.setdefault(nxt, cell)
                    stack.append(nxt)
            snap(f"Gehrai me gaya — cell {cell}, stack {len(stack)}",
                 list(stack))
    else:  # dijkstra
        pq = [(0, start)]
        seen = set()
        while pq and not found:
            cost, cell = heapq.heappop(pq)
            if cell in seen:
                continue
            seen.add(cell)
            visited.append(cell)
            if cell == goal:
                found = True
                break
            for nxt in neighbours(cell):
                new_cost = cost + weight[nxt]
                if nxt not in dist or new_cost < dist[nxt]:
                    dist[nxt] = new_cost
                    parent[nxt] = cell
                    heapq.heappush(pq, (new_cost, nxt))
            snap(f"Sabse sasta cell {cell} (cost {cost}) settle ho gaya",
                 [c for _, c in pq])
    path = []
    if found or goal in parent:
        cell = goal
        while cell is not None:
            path.append(cell)
            cell = parent.get(cell)
        path.reverse()
        if path and path[0] == start:
            snap(f"Rasta mil gaya! {len(path) - 1} steps, "
                 f"{len(visited)} cells explore hue", (), path)
            return steps
    snap("Koi rasta nahi mila — G band hai.", (), ())
    return steps


VISUALIZERS = {
    "bubble": ("Bubble Sort", "O(n²)"),
    "quick": ("Quick Sort", "O(n log n) avg"),
    "merge": ("Merge Sort", "O(n log n)"),
    "binary-search": ("Binary Search", "O(log n)"),
    "bfs": ("BFS Pathfinding", "O(V+E)"),
    "dfs": ("DFS Pathfinding", "O(V+E)"),
    "dijkstra": ("Dijkstra", "O((V+E) log V)"),
}


class VisualizerRequest(BaseModel):
    algo: str = Field(max_length=32)
    array: list[int] = Field(default_factory=list, max_length=40)
    target: int | None = None
    grid: list[str] = Field(default_factory=list, max_length=20)


@router.post("/api/visualizer/steps")
def visualizer_steps(req: VisualizerRequest, request: Request) -> dict:
    require_user(request)
    algo = req.algo.strip().lower()
    if algo not in VISUALIZERS:
        raise HTTPException(status_code=422,
                            detail=f"Unknown algorithm: {req.algo}")
    if algo in ("bubble", "quick", "merge"):
        arr = req.array or [42, 17, 88, 5, 63, 29, 71, 12, 54, 36]
        arr = [max(-999, min(999, int(x))) for x in arr][:24]
        steps = _sort_steps(algo, arr)
    elif algo == "binary-search":
        arr = req.array or [5, 12, 17, 29, 36, 42, 54, 63, 71, 88]
        target = req.target if req.target is not None else 42
        steps = _binary_search_steps(arr, int(target))
    else:
        grid = req.grid or DEFAULT_GRID
        if not grid or any(len(r) != len(grid[0]) for r in grid) \
                or not any("S" in r for r in grid) \
                or not any("G" in r for r in grid):
            raise HTTPException(
                status_code=422,
                detail="Grid me S (start) aur G (goal) dono chahiye, "
                       "saari rows ek jitni lambi.")
        steps = _grid_steps(algo, grid)
    name, complexity = VISUALIZERS[algo]
    return {"algo": algo, "name": name, "complexity": complexity,
            "steps": steps[:600], "total_steps": len(steps)}


# ==========================================================================
# 6. INTERVIEW SIMULATOR
# ==========================================================================

INTERVIEW_PHASES = [
    {"key": "understand", "label": "Samjho", "minutes": 3,
     "prompt": "Problem ko apne shabdon me samjhao. Input-output kya hai? "
               "Koi edge case dikha?"},
    {"key": "approach", "label": "Approach", "minutes": 5,
     "prompt": "Code se pehle approach bolo — kaunsa data structure, "
               "kyun? Brute force se better kaise?"},
    {"key": "code", "label": "Code", "minutes": 20,
     "prompt": "Ab code likho. Sochte hue bolo (think-aloud) — "
               "interviewer ko tumhari soch sunni hai."},
    {"key": "test", "label": "Test", "minutes": 5,
     "prompt": "Apne code ko ek example par dry-run karo. "
               "Edge cases: empty, single, duplicates, bade values?"},
]

FOLLOWUPS_BY_TAG = {
    "Arrays": "Array bahut bada ho (10^7) to approach badlega? Memory?",
    "Hash Map": "Hash map ki jagah sorting use karte to kya trade-off hota?",
    "DP": "DP state ko ek line me define karo. Space optimize ho sakta hai?",
    "Graphs": "Graph disconnected ho to tumhara code kya karega?",
    "BFS": "BFS hi kyun, DFS kyun nahi? Queue ka size worst case me?",
    "Stack": "Stack empty hone par kya hoga — handle kiya hai?",
    "Strings": "Unicode / badi string (10^6 chars) par kya hoga?",
    "Two Pointers": "Two pointers ki correctness ka proof ek line me?",
    "Binary Search": "Overflow se bachne ke liye mid kaise nikala?",
    "Greedy": "Greedy choice sahi hai — counterexample soch sakte ho?",
}
GENERIC_FOLLOWUPS = [
    "Time aur space complexity batao — aur kyun?",
    "Sabse tricky edge case kaunsa tha?",
    "Isse aur optimize kar sakte ho? Kahan bottleneck hai?",
]


class InterviewStartRequest(BaseModel):
    difficulty: str = Field(default="", max_length=16)


@router.post("/api/interview/start")
def interview_start(req: InterviewStartRequest, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        if req.difficulty in ("Easy", "Medium", "Hard"):
            rows = conn.execute(
                "SELECT * FROM problems WHERE is_published = 1 "
                "AND difficulty = ?", (req.difficulty,)).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM problems WHERE is_published = 1").fetchall()
        if not rows:
            raise HTTPException(status_code=404,
                                detail="No published problems yet.")
        # Deterministic-ish pick rotating by user + day count of scores.
        seed = user["id"] * 7919 + conn.execute(
            "SELECT COUNT(*) c FROM crazy_scores WHERE user_id = ? "
            "AND mode = 'interview'", (user["id"],)).fetchone()["c"]
        problem = rows[seed % len(rows)]
        statement = db.problem_from_row(
            problem, db.get_tests(conn, problem["id"]))
    tags = statement["tags"]
    followups = [FOLLOWUPS_BY_TAG[t] for t in tags
                 if t in FOLLOWUPS_BY_TAG] + GENERIC_FOLLOWUPS
    return {"problem": {"slug": problem["slug"], "title": problem["title"],
                        "difficulty": problem["difficulty"], "tags": tags,
                        "statement": statement["statement"],
                        "examples": statement["examples"],
                        "starter_code": statement["starter_code"]},
            "phases": INTERVIEW_PHASES,
            "followups": followups[:4],
            "total_minutes": sum(p["minutes"] for p in INTERVIEW_PHASES)}


def score_interview(verdict: str, passed: int, total: int,
                    elapsed_sec: int, answers: list[str],
                    complexity_ok: bool) -> dict:
    correctness = round(50 * passed / total) if total else 0
    if verdict == "Accepted":
        correctness = 50
    budget = 33 * 60
    speed = 15 if elapsed_sec <= budget else \
        max(0, 15 - (elapsed_sec - budget) // 300)
    words = sum(len(a.split()) for a in answers)
    keywords = ("complexity", "edge", "o(", "space", "time", "optimize",
                "hash", "sort", "empty", "duplicate")
    hits = sum(1 for a in answers for k in keywords if k in a.lower())
    communication = min(20, words // 8 + hits * 2)
    complexity = 15 if complexity_ok else 5
    total_score = correctness + speed + communication + complexity
    grade = ("Strong Hire" if total_score >= 85 else
             "Hire" if total_score >= 70 else
             "Borderline" if total_score >= 50 else "No Hire — practice karo")
    return {"correctness": correctness, "speed": speed,
            "communication": communication, "complexity": complexity,
            "total": total_score, "grade": grade}


class InterviewSubmitRequest(BaseModel):
    problem_slug: str = Field(max_length=200)
    code: str = Field(max_length=100_000)
    language: str = Field(default="python", max_length=32)
    elapsed_sec: int = 0
    answers: list[str] = Field(default_factory=list, max_length=8)


@router.post("/api/interview/submit")
def interview_submit(req: InterviewSubmitRequest, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        problem = _published_problem(conn, req.problem_slug)
    result, language = _judge_all(request, user, problem, req.code,
                                  req.language)
    analysis = analyzer_mod.analyze(req.code, language)
    complexity_ok = analysis.get("time_complexity") not in (
        "O(n^2)", "O(n^3)", "unknown", None)
    card = score_interview(result.verdict, result.passed, result.total,
                           max(0, int(req.elapsed_sec or 0)),
                           [a[:2000] for a in req.answers], complexity_ok)
    with db.connect() as conn:
        _record_score(conn, user["id"], "interview", problem["slug"],
                      card["total"],
                      {"verdict": result.verdict, "grade": card["grade"]})
        conn.execute(
            "INSERT INTO submissions (user_id, problem_id, language, code, "
            "verdict, passed, total, runtime_ms, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'interview')",
            (user["id"], problem["id"], language, req.code, result.verdict,
             result.passed, result.total, result.runtime_ms))
    return {"verdict": result.verdict, "passed": result.passed,
            "total": result.total, "scorecard": card,
            "analysis": {"time_complexity": analysis.get("time_complexity"),
                         "space_complexity": analysis.get("space_complexity"),
                         "quality_score": analysis.get("quality_score")},
            "feedback": (
                "Solid interview bhai — approach, code, communication sab "
                "strong." if card["total"] >= 70 else
                "Code chala, lekin follow-up answers aur complexity "
                "explanation par kaam karo." if result.verdict == "Accepted"
                else "Pehle approach phase me zyada time do — seedha code "
                     "par kudna interview me mehenga padta hai.")}
