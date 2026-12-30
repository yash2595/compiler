"""CodeArena v7 extra modes: Weakness Radar, Verified Skill
Certificate, Classroom Live, Code Translate, Submission Replay,
Tournament Bracket and Problem Generator. Practice-only except
certificates (issued from real proctored contest results)."""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from . import analyzer as analyzer_mod
from . import db
from . import judge as judge_engine
from . import security as security_mod
from .crazy import _judge_all, _record_score
from .problems import STARTERS
from .v6 import require_user, _published_problem, _judge_slot_or_429

router = APIRouter()
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def _new_code(conn, table, length=6):
    for _ in range(50):
        code = "".join(secrets.choice(_CODE_ALPHABET)
                       for _ in range(length))
        if conn.execute(f"SELECT 1 FROM {table} WHERE code = ?",
                        (code,)).fetchone() is None:
            return code
    raise HTTPException(status_code=500, detail="Code allocate nahi hua.")


# ==========================================================================
# 1. WEAKNESS RADAR
# ==========================================================================

@router.get("/api/weakness")
def weakness(request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT p.tags_json, p.difficulty, s.verdict, s.problem_id "
            "FROM submissions s JOIN problems p ON p.id = s.problem_id "
            "WHERE s.user_id = ?", (user["id"],)).fetchall()
        problems = conn.execute(
            "SELECT * FROM problems WHERE is_published = 1").fetchall()
        solved_ids = {r["problem_id"] for r in conn.execute(
            "SELECT DISTINCT problem_id FROM submissions "
            "WHERE user_id = ? AND verdict = 'Accepted'", (user["id"],))}
    topics: dict[str, dict] = {}
    for row in rows:
        for tag in db.loads(row["tags_json"], []):
            t = topics.setdefault(tag, {"topic": tag, "attempts": 0,
                                        "accepted": 0, "problems": set(),
                                        "solved_problems": set()})
            t["attempts"] += 1
            t["problems"].add(row["problem_id"])
            if row["verdict"] == "Accepted":
                t["accepted"] += 1
                t["solved_problems"].add(row["problem_id"])
    radar = []
    for t in topics.values():
        attempted = len(t["problems"])
        solved = len(t["solved_problems"])
        strength = round(100 * solved / attempted) if attempted else 0
        radar.append({"topic": t["topic"], "attempts": t["attempts"],
                      "accepted": t["accepted"],
                      "problems_attempted": attempted,
                      "problems_solved": solved,
                      "strength": strength,
                      "acceptance_rate": round(
                          100 * t["accepted"] / t["attempts"], 1)
                      if t["attempts"] else 0})
    radar.sort(key=lambda x: (x["strength"], -x["attempts"]))
    weakest = [r for r in radar if r["strength"] < 100][:3]
    # Personal plan: unsolved problems in weakest topics, Easy first,
    # spread over 7 days (2 per day).
    weak_topics = {w["topic"] for w in weakest}
    diff_rank = {"Easy": 0, "Medium": 1, "Hard": 2}
    candidates = []
    for p in problems:
        if p["id"] in solved_ids:
            continue
        tags = db.loads(p["tags_json"], [])
        overlap = len(weak_topics & set(tags))
        if overlap:
            candidates.append((overlap, -diff_rank[p["difficulty"]], p))
    candidates.sort(key=lambda x: (-x[0], diff_rank[x[2]["difficulty"]],
                                   x[2]["title"]))
    plan_problems = [{"slug": p["slug"], "title": p["title"],
                      "difficulty": p["difficulty"],
                      "tags": db.loads(p["tags_json"], [])}
                     for _, _, p in candidates[:14]]
    plan = [{"day": day + 1,
             "focus": weakest[day % len(weakest)]["topic"] if weakest
             else "Revision",
             "problems": plan_problems[day * 2:day * 2 + 2]}
            for day in range(7)]
    return {"radar": radar, "weakest": weakest, "plan": plan,
            "total_submissions": len(rows),
            "message": ("Abhi data kam hai — kuch problems solve karo, "
                        "radar khud ban jayega." if not radar else
                        f"Sabse kamzor: {weakest[0]['topic']} "
                        f"({weakest[0]['strength']}% strength). "
                        "7-day plan taiyaar hai." if weakest else
                        "Koi kamzori nahi dikhi — Hard problems try karo!")}


# ==========================================================================
# 2. VERIFIED SKILL CERTIFICATE
# ==========================================================================

def _cert_hash(code: str, user_id: int, contest_title: str,
               integrity: float, solved: int, issued_at: str) -> str:
    secret = os.environ.get("CODEARENA_SECRET_KEY", "codearena-dev-secret")
    payload = "|".join([code, str(user_id), contest_title,
                        f"{integrity:.1f}", str(solved), issued_at, secret])
    return hashlib.sha256(payload.encode()).hexdigest()


def _eligible_contests(conn, user_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT c.id, c.title, ps.integrity_score, ps.locked, "
        "ps.consented_at, "
        "(SELECT COUNT(DISTINCT problem_id) FROM submissions "
        " WHERE user_id = ? AND contest_id = c.id "
        " AND verdict = 'Accepted') solved "
        "FROM proctor_sessions ps JOIN contests c ON c.id = ps.contest_id "
        "WHERE ps.user_id = ?", (user_id, user_id)).fetchall()
    out = []
    for r in rows:
        eligible = bool(r["consented_at"]) and not r["locked"] \
            and (r["integrity_score"] or 0) >= 70 and r["solved"] >= 1
        out.append({"contest_id": r["id"], "contest_title": r["title"],
                    "integrity_score": r["integrity_score"],
                    "locked": bool(r["locked"]), "solved": r["solved"],
                    "eligible": eligible,
                    "reason": None if eligible else
                    "Chahiye: proctored contest me consent + integrity "
                    "score 70+ + kam se kam 1 Accepted, bina lock hue."})
    return out


@router.get("/api/certificate/eligibility")
def certificate_eligibility(request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        contests = _eligible_contests(conn, user["id"])
        mine = conn.execute(
            "SELECT * FROM certificates WHERE user_id = ? "
            "ORDER BY issued_at DESC", (user["id"],)).fetchall()
    return {"contests": contests,
            "certificates": [{"code": c["code"],
                              "contest_title": c["contest_title"],
                              "integrity_score": c["integrity_score"],
                              "solved": c["solved"],
                              "issued_at": c["issued_at"],
                              "verify_url": f"#/verify/{c['code']}"}
                             for c in mine]}


class CertificateIssueRequest(BaseModel):
    contest_id: int


@router.post("/api/certificate/issue", status_code=201)
def certificate_issue(req: CertificateIssueRequest,
                      request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        contests = _eligible_contests(conn, user["id"])
        match = next((c for c in contests
                      if c["contest_id"] == req.contest_id), None)
        if match is None or not match["eligible"]:
            raise HTTPException(
                status_code=403,
                detail="Certificate ke liye proctored contest pass karna "
                       "zaroori hai (integrity 70+, 1+ Accepted, no lock).")
        existing = conn.execute(
            "SELECT * FROM certificates WHERE user_id = ? AND contest_id = ?",
            (user["id"], req.contest_id)).fetchone()
        if existing is not None:
            return {"certificate": _cert_dict(conn, existing)}
        code = "CA-" + _new_code(conn, "certificates", 8)
        issued = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        payload_hash = _cert_hash(code, user["id"], match["contest_title"],
                                  match["integrity_score"], match["solved"],
                                  issued)
        conn.execute(
            "INSERT INTO certificates (code, user_id, contest_id, "
            "contest_title, integrity_score, solved, payload_hash, "
            "issued_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (code, user["id"], req.contest_id, match["contest_title"],
             match["integrity_score"], match["solved"], payload_hash,
             issued))
        cert = conn.execute("SELECT * FROM certificates WHERE code = ?",
                            (code,)).fetchone()
        return {"certificate": _cert_dict(conn, cert)}


def _qr_svg(text: str) -> str:
    try:
        from reportlab.graphics import renderSVG
        from reportlab.graphics.barcode.qr import QrCodeWidget
        from reportlab.graphics.shapes import Drawing
        drawing = Drawing(160, 160)
        widget = QrCodeWidget(text, barWidth=160, barHeight=160)
        drawing.add(widget)
        svg = renderSVG.drawToString(drawing)
        # Strip XML header so it can inline in HTML.
        return svg[svg.find("<svg"):] if "<svg" in svg else ""
    except Exception:
        return ""


def _cert_dict(conn, cert: sqlite3.Row, base_url: str = "") -> dict:
    holder = conn.execute("SELECT display_name, username FROM users "
                          "WHERE id = ?", (cert["user_id"],)).fetchone()
    expected = _cert_hash(cert["code"], cert["user_id"],
                          cert["contest_title"], cert["integrity_score"],
                          cert["solved"], cert["issued_at"])
    verify_url = f"{base_url}/#/verify/{cert['code']}"
    return {"code": cert["code"],
            "holder": (holder["display_name"] or holder["username"])
            if holder else "Unknown",
            "contest_title": cert["contest_title"],
            "integrity_score": cert["integrity_score"],
            "solved": cert["solved"], "issued_at": cert["issued_at"],
            "hash": cert["payload_hash"],
            "valid": expected == cert["payload_hash"],
            "verify_url": verify_url,
            "qr_svg": _qr_svg(verify_url)}


@router.get("/api/certificate/verify/{code}")
def certificate_verify(code: str, request: Request) -> dict:
    with db.connect() as conn:
        cert = conn.execute("SELECT * FROM certificates WHERE code = ?",
                            (code.strip().upper(),)).fetchone()
        if cert is None:
            raise HTTPException(status_code=404,
                                detail="Certificate nahi mila — code "
                                       "galat ho sakta hai.")
        base = str(request.base_url).rstrip("/")
        return {"certificate": _cert_dict(conn, cert, base)}


# ==========================================================================
# 3. CLASSROOM LIVE MODE
# ==========================================================================

class ClassroomCreateRequest(BaseModel):
    title: str = Field(default="Classroom", max_length=120)
    problem_slug: str = Field(default="", max_length=200)


class ClassroomJoinRequest(BaseModel):
    code: str = Field(max_length=32)


class ClassroomSubmitRequest(BaseModel):
    code: str = Field(max_length=100_000)
    language: str = Field(default="python", max_length=32)


def _classroom_dict(conn, room: sqlite3.Row, viewer_id: int) -> dict:
    problem = None
    if room["problem_id"]:
        p = conn.execute("SELECT slug, title, difficulty FROM problems "
                         "WHERE id = ?", (room["problem_id"],)).fetchone()
        problem = dict(p) if p else None
    members = conn.execute(
        "SELECT cm.*, u.username, u.display_name FROM classroom_members cm "
        "JOIN users u ON u.id = cm.user_id WHERE cm.classroom_id = ? "
        "ORDER BY cm.passed DESC, cm.submissions ASC",
        (room["id"],)).fetchall()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    grid = []
    for m in members:
        last = None
        try:
            last = datetime.strptime(m["last_activity_at"],
                                     "%Y-%m-%d %H:%M:%S")
        except (ValueError, TypeError):
            pass
        idle_sec = int((now - last).total_seconds()) if last else 0
        stuck = m["verdict"] != "Accepted" and (
            idle_sec > 180 or m["submissions"] >= 3)
        grid.append({"user_id": m["user_id"], "username": m["username"],
                     "display_name": m["display_name"] or m["username"],
                     "passed": m["passed"], "verdict": m["verdict"],
                     "submissions": m["submissions"],
                     "idle_sec": idle_sec, "stuck": stuck,
                     "is_me": m["user_id"] == viewer_id})
    return {"id": room["id"], "code": room["code"], "title": room["title"],
            "status": room["status"], "problem": problem,
            "is_teacher": room["teacher_id"] == viewer_id,
            "members": grid,
            "summary": {"students": len(grid),
                        "accepted": sum(1 for g in grid
                                        if g["verdict"] == "Accepted"),
                        "stuck": sum(1 for g in grid if g["stuck"])}}


@router.post("/api/classrooms", status_code=201)
def classroom_create(req: ClassroomCreateRequest,
                     request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        problem_id = None
        if req.problem_slug:
            problem_id = _published_problem(conn, req.problem_slug)["id"]
        code = _new_code(conn, "classrooms")
        cur = conn.execute(
            "INSERT INTO classrooms (code, teacher_id, title, problem_id) "
            "VALUES (?, ?, ?, ?)",
            (code, user["id"], req.title.strip() or "Classroom", problem_id))
        room = conn.execute("SELECT * FROM classrooms WHERE id = ?",
                            (cur.lastrowid,)).fetchone()
        return {"classroom": _classroom_dict(conn, room, user["id"])}


@router.post("/api/classrooms/join")
def classroom_join(req: ClassroomJoinRequest, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        room = conn.execute("SELECT * FROM classrooms WHERE code = ?",
                            (req.code.strip().upper(),)).fetchone()
        if room is None:
            raise HTTPException(status_code=404,
                                detail="Classroom code nahi mila.")
        if room["status"] != "live":
            raise HTTPException(status_code=409,
                                detail="Class khatam ho chuki hai.")
        if room["teacher_id"] != user["id"]:
            conn.execute(
                "INSERT OR IGNORE INTO classroom_members "
                "(classroom_id, user_id) VALUES (?, ?)",
                (room["id"], user["id"]))
        return {"classroom": _classroom_dict(conn, room, user["id"])}


@router.get("/api/classrooms/{classroom_id}")
def classroom_get(classroom_id: int, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        room = conn.execute("SELECT * FROM classrooms WHERE id = ?",
                            (classroom_id,)).fetchone()
        if room is None:
            raise HTTPException(status_code=404, detail="Classroom nahi mila.")
        member = conn.execute(
            "SELECT 1 FROM classroom_members WHERE classroom_id = ? "
            "AND user_id = ?", (classroom_id, user["id"])).fetchone()
        if room["teacher_id"] != user["id"] and member is None:
            raise HTTPException(status_code=403,
                                detail="Pehle room code se join karo.")
        if member is not None:
            conn.execute(
                "UPDATE classroom_members SET last_activity_at = "
                "datetime('now') WHERE classroom_id = ? AND user_id = ?",
                (classroom_id, user["id"]))
        return {"classroom": _classroom_dict(conn, room, user["id"])}


@router.post("/api/classrooms/{classroom_id}/problem")
def classroom_set_problem(classroom_id: int, req: ClassroomCreateRequest,
                          request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        room = conn.execute("SELECT * FROM classrooms WHERE id = ?",
                            (classroom_id,)).fetchone()
        if room is None:
            raise HTTPException(status_code=404, detail="Classroom nahi mila.")
        if room["teacher_id"] != user["id"]:
            raise HTTPException(status_code=403,
                                detail="Sirf teacher problem badal sakta hai.")
        problem = _published_problem(conn, req.problem_slug)
        conn.execute("UPDATE classrooms SET problem_id = ? WHERE id = ?",
                     (problem["id"], classroom_id))
        conn.execute(
            "UPDATE classroom_members SET passed = 0, verdict = '', "
            "submissions = 0 WHERE classroom_id = ?", (classroom_id,))
        room = conn.execute("SELECT * FROM classrooms WHERE id = ?",
                            (classroom_id,)).fetchone()
        return {"classroom": _classroom_dict(conn, room, user["id"])}


@router.post("/api/classrooms/{classroom_id}/submit")
def classroom_submit(classroom_id: int, req: ClassroomSubmitRequest,
                     request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        room = conn.execute("SELECT * FROM classrooms WHERE id = ?",
                            (classroom_id,)).fetchone()
        if room is None or room["problem_id"] is None:
            raise HTTPException(status_code=422,
                                detail="Teacher ne abhi problem set nahi kiya.")
        member = conn.execute(
            "SELECT * FROM classroom_members WHERE classroom_id = ? "
            "AND user_id = ?", (classroom_id, user["id"])).fetchone()
        if member is None:
            raise HTTPException(status_code=403,
                                detail="Pehle room code se join karo.")
        problem = conn.execute("SELECT * FROM problems WHERE id = ?",
                               (room["problem_id"],)).fetchone()
    result, language = _judge_all(request, user, problem, req.code,
                                  req.language)
    with db.connect() as conn:
        conn.execute(
            "UPDATE classroom_members SET passed = MAX(passed, ?), "
            "verdict = ?, submissions = submissions + 1, "
            "last_activity_at = datetime('now') "
            "WHERE classroom_id = ? AND user_id = ?",
            (result.passed, result.verdict, classroom_id, user["id"]))
        room = conn.execute("SELECT * FROM classrooms WHERE id = ?",
                            (classroom_id,)).fetchone()
        return {"verdict": result.verdict, "passed": result.passed,
                "total": result.total,
                "classroom": _classroom_dict(conn, room, user["id"])}


# ==========================================================================
# 4. CODE TRANSLATE (rule/template based, verified by running)
# ==========================================================================

def _translate_python_line(line: str, target: str) -> tuple[str, str] | None:
    """Map one Python line to C++/Java. Returns (code, explanation)
    or None when unsupported (honest TODO)."""
    s = line.strip()
    indent = line[:len(line) - len(line.lstrip())]
    cpp = target == "cpp"
    if not s or s.startswith("#"):
        comment = "//" + s[1:] if s.startswith("#") else ""
        return indent + comment, "Comment"
    if s in ("import sys", "def solve() -> None:", "def solve():",
             "if __name__ == \"__main__\":", "if __name__ == '__main__':",
             "solve()", "data = sys.stdin.read()",
             "d=list(map(int,sys.stdin.read().split()))",
             "data = list(map(int, sys.stdin.read().split()))"):
        return None, "Boilerplate — target language ke main() me samaya"
    m = re.match(r"print\((.*)\)$", s)
    if m:
        expr = m.group(1).replace("'", '"')
        return (indent + (f"cout << {expr} << '\\n';" if cpp
                          else f"System.out.println({expr});"),
                "print → output stream")
    m = re.match(r"for (\w+) in range\((.+)\):$", s)
    if m:
        var, arg = m.group(1), m.group(2)
        parts = [p.strip() for p in arg.split(",")]
        start, end = ("0", parts[0]) if len(parts) == 1 else parts[:2]
        decl = f"int {var}" if cpp else f"int {var}"
        return (indent + f"for ({decl} = {start}; {var} < {end}; {var}++) {{",
                "range loop → C-style for loop")
    m = re.match(r"for (\w+) in (\w+):$", s)
    if m:
        var, coll = m.group(1), m.group(2)
        return (indent + (f"for (auto {var} : {coll}) {{" if cpp
                          else f"for (var {var} : {coll}) {{"),
                "for-each loop")
    m = re.match(r"(if|elif) (.+):$", s)
    if m:
        kw = "if" if m.group(1) == "if" else "else if"
        cond = m.group(2).replace(" and ", " && ").replace(" or ", " || ") \
            .replace("True", "true").replace("False", "false")
        cond = re.sub(r"\bnot ", "!", cond)
        return indent + f"{kw} ({cond}) {{", "Condition"
    if s == "else:":
        return indent + "} else {", "Else branch"
    m = re.match(r"while (.+):$", s)
    if m:
        cond = m.group(1).replace(" and ", " && ").replace(" or ", " || ")
        return indent + f"while ({cond}) {{", "While loop"
    m = re.match(r"return (.+)$", s)
    if m:
        return indent + f"return {m.group(1)};", "Return value"
    if s == "return":
        return indent + "return;", "Return"
    if s in ("break", "continue", "pass"):
        return indent + (";" if s == "pass" else s + ";"), s.capitalize()
    m = re.match(r"(\w+)\.append\((.+)\)$", s)
    if m:
        return (indent + (f"{m.group(1)}.push_back({m.group(2)});" if cpp
                          else f"{m.group(1)}.add({m.group(2)});"),
                "List append")
    m = re.match(r"(\w+) = (.+)$", s)
    if m:
        var, expr = m.group(1), m.group(2)
        if re.search(r"\bfor\b.*\bin\b", expr) or "lambda" in expr \
                or "sys.stdin" in expr or "input(" in expr:
            return None, "Comprehension/input pattern"
        expr = expr.replace("True", "true").replace("False", "false")
        expr = re.sub(r"len\((\w+)\)", r"\1.size()" if cpp else r"\1.size()",
                      expr)
        if re.fullmatch(r"-?\d+", expr):
            decl = f"int {var} = {expr};"
        elif expr.startswith(('"', "'")):
            decl = (f"string {var} = {expr};" if cpp
                    else f"String {var} = {expr};")
        elif expr in ("[]", "list()"):
            decl = (f"vector<long long> {var};" if cpp
                    else f"List<Long> {var} = new ArrayList<>();")
        elif expr in ("{}", "dict()"):
            decl = (f"map<string,long long> {var};" if cpp
                    else f"Map<String,Long> {var} = new HashMap<>();")
        else:
            decl = f"auto {var} = {expr};" if cpp else f"var {var} = {expr};"
        return indent + decl, "Variable declaration (type inferred)"
    m = re.match(r"(\w+) ([+\-*/])= (.+)$", s)
    if m:
        return indent + f"{m.group(1)} {m.group(2)}= {m.group(3)};", \
            "Augmented assignment"
    return None, "Unsupported pattern"


def translate_code(code: str, source: str, target: str) -> dict:
    lines = code.split("\n")
    mapped, out_lines = [], []
    if source == "python" and target in ("cpp", "java"):
        header = (["#include <bits/stdc++.h>", "using namespace std;",
                   "int main() {", "    ios::sync_with_stdio(false);",
                   "    cin.tie(nullptr);"] if target == "cpp" else
                  ["import java.util.*;", "public class Main {",
                   "  public static void main(String[] args) {"])
        out_lines.extend(header)
        # Normalise indentation: code inside solve() is indented one
        # level; top-level code is not. Block stack closes braces on
        # dedent so translated control flow matches the original.
        body_indents = [len(l) - len(l.lstrip()) for l in lines
                        if l.strip() and not l.strip().startswith(
                            ("def solve", "import sys", "if __name__",
                             "solve()"))]
        base_indent = min(body_indents) if body_indents else 0
        block_stack: list[int] = []  # python indent levels of open blocks
        depth = 1
        for i, line in enumerate(lines, 1):
            stripped = line.strip()
            if stripped:
                level = max(0, (len(line) - len(line.lstrip())
                                - base_indent) // 4)
                is_else = stripped.startswith(("else:", "elif "))
                while block_stack and level < block_stack[-1] + 1 \
                        and not (is_else and level == block_stack[-1]):
                    block_stack.pop()
                    depth -= 1
                    out_lines.append("    " * depth + "}")
                if is_else and block_stack and level == block_stack[-1]:
                    block_stack.pop()
                    depth -= 1
            else:
                level = len(block_stack)
            result = _translate_python_line(line, target)
            if result is None or result[0] is None:
                note = result[1] if result else "Unsupported"
                if "Boilerplate" in note:
                    mapped.append({"line": i, "source": line,
                                   "translated": "", "note": note})
                    continue
                translated = "    " * depth + \
                    f"// TODO translate manually: {line.strip()}"
                mapped.append({"line": i, "source": line,
                               "translated": translated.strip(),
                               "note": "⚠ " + note +
                               " — manually translate karo"})
                out_lines.append(translated)
                continue
            translated, note = result
            stripped = line.strip()
            if stripped.endswith(":") and not stripped.startswith("#"):
                out_lines.append("    " * depth + translated.strip())
                mapped.append({"line": i, "source": line,
                               "translated": translated.strip(),
                               "note": note})
                depth += 1
                block_stack.append(level)
            else:
                out_lines.append("    " * depth + translated.strip()
                                 if translated.strip() else "")
                mapped.append({"line": i, "source": line,
                               "translated": translated.strip(),
                               "note": note})
        while depth > 1:
            depth -= 1
            out_lines.append("    " * depth + "}")
        out_lines.append("    return 0;" if target == "cpp" else "  }")
        out_lines.append("}")
    elif source in ("cpp", "java") and target == "python":
        out_lines.append("import sys")
        out_lines.append("def solve() -> None:")
        for i, line in enumerate(lines, 1):
            s = line.strip().rstrip(";")
            if not s or s.startswith(("#include", "using", "import",
                                      "public class", "public static",
                                      "int main", "ios::", "cin.tie",
                                      "{", "}", "return 0")):
                mapped.append({"line": i, "source": line, "translated": "",
                               "note": "Boilerplate"})
                continue
            m = re.match(r"cout << (.+?) << (?:'\\n'|endl)$", s) or \
                re.match(r"System\.out\.println\((.+)\)$", s)
            if m:
                translated = f"    print({m.group(1)})"
                note = "Output → print"
            else:
                m2 = re.match(r"(?:int|long long|long|auto|var) (\w+) = (.+)$",
                              s)
                if m2:
                    translated = f"    {m2.group(1)} = {m2.group(2)}"
                    note = "Variable (type Python me nahi chahiye)"
                elif re.match(r"for \(int (\w+) = (.+); \1 < (.+); \1\+\+\)",
                              s):
                    m3 = re.match(
                        r"for \(int (\w+) = (.+); \1 < (.+); \1\+\+\)", s)
                    translated = (f"    for {m3.group(1)} in "
                                  f"range({m3.group(2)}, {m3.group(3)}):")
                    note = "C-style for → range"
                elif s.startswith("if ("):
                    cond = s[4:].rstrip("{").strip().rstrip(")")
                    translated = f"    if {cond}:"
                    note = "Condition"
                else:
                    translated = f"    # TODO translate manually: {s}"
                    note = "⚠ Unsupported — manually translate karo"
            out_lines.append(translated)
            mapped.append({"line": i, "source": line,
                           "translated": translated.strip(), "note": note})
        out_lines.append("if __name__ == \"__main__\":")
        out_lines.append("    solve()")
    else:
        raise HTTPException(
            status_code=422,
            detail="Supported: Python ↔ C++ / Java. Ye pair abhi nahi hai.")
    supported = sum(1 for m in mapped if not m["note"].startswith("⚠"))
    return {"translated_code": "\n".join(out_lines), "line_map": mapped,
            "coverage": round(100 * supported / max(1, len(mapped))),
            "note": "Rule/template-based translation hai — har line ka "
                    "mapping upar diya hai. TODO wali lines manually "
                    "check karo, phir verify run chalao."}


class TranslateRequest(BaseModel):
    code: str = Field(max_length=100_000)
    source: str = Field(max_length=16)
    target: str = Field(max_length=16)
    stdin: str = Field(default="", max_length=10_000)
    verify: bool = True


@router.post("/api/translate")
def translate(req: TranslateRequest, request: Request) -> dict:
    user = require_user(request)
    result = translate_code(req.code, req.source.strip().lower(),
                            req.target.strip().lower())
    verification = None
    if req.verify:
        try:
            with _judge_slot_or_429(request, user):
                original = judge_engine.run_custom(
                    req.source.strip().lower(), req.code, req.stdin)
                translated = judge_engine.run_custom(
                    req.target.strip().lower(),
                    result["translated_code"], req.stdin)
            verification = {
                "original_status": original.status,
                "translated_status": translated.status,
                "original_output": original.stdout.strip()[:1000],
                "translated_output": translated.stdout.strip()[:1000],
                "same_output": original.status == "ok"
                and translated.status == "ok"
                and judge_engine.normalize(original.stdout)
                == judge_engine.normalize(translated.stdout),
                "translated_stderr": translated.stderr.strip()[:500],
            }
        except security_mod.RateLimitExceeded as exc:
            raise HTTPException(status_code=429,
                                detail=exc.message) from exc
    return {**result, "verification": verification}


# ==========================================================================
# 5. SUBMISSION REPLAY
# ==========================================================================

@router.get("/api/replay/{problem_slug}")
def replay(problem_slug: str, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        problem = _published_problem(conn, problem_slug)
        rows = conn.execute(
            "SELECT id, language, code, verdict, passed, total, "
            "runtime_ms, source, created_at FROM submissions "
            "WHERE user_id = ? AND problem_id = ? ORDER BY created_at, id",
            (user["id"], problem["id"])).fetchall()
    frames, prev_lines = [], []
    for row in rows:
        lines = row["code"].split("\n")
        added = [l for l in lines if l not in prev_lines]
        removed = [l for l in prev_lines if l not in lines]
        frames.append({"submission_id": row["id"],
                       "created_at": row["created_at"],
                       "language": row["language"], "verdict": row["verdict"],
                       "passed": row["passed"], "total": row["total"],
                       "runtime_ms": row["runtime_ms"],
                       "source": row["source"], "code": row["code"],
                       "lines_added": len(added),
                       "lines_removed": len(removed)})
        prev_lines = lines
    return {"problem": {"slug": problem["slug"], "title": problem["title"]},
            "frames": frames,
            "note": "Typing timeline record nahi hoti — ye tumhari "
                    "submission history ka replay hai: har submit par code "
                    "kaisa badla, verdict kya aaya."}


# ==========================================================================
# 6. TOURNAMENT BRACKET (8-player knockout)
# ==========================================================================

class TournamentCreateRequest(BaseModel):
    title: str = Field(default="Arena Cup", max_length=120)


class TournamentJoinRequest(BaseModel):
    code: str = Field(max_length=32)


class TournamentSubmitRequest(BaseModel):
    code: str = Field(max_length=100_000)
    language: str = Field(default="python", max_length=32)


def _tournament_dict(conn, tourney: sqlite3.Row, viewer_id: int) -> dict:
    players = conn.execute(
        "SELECT tp.*, u.username, u.display_name FROM tournament_players tp "
        "JOIN users u ON u.id = tp.user_id WHERE tp.tournament_id = ? "
        "ORDER BY tp.seed", (tourney["id"],)).fetchall()
    matches = conn.execute(
        "SELECT tm.*, p.slug problem_slug, p.title problem_title "
        "FROM tournament_matches tm "
        "LEFT JOIN problems p ON p.id = tm.problem_id "
        "WHERE tm.tournament_id = ? ORDER BY tm.round, tm.slot",
        (tourney["id"],)).fetchall()
    names = {p["user_id"]: p["display_name"] or p["username"]
             for p in players}
    return {"id": tourney["id"], "code": tourney["code"],
            "title": tourney["title"], "status": tourney["status"],
            "is_host": tourney["host_id"] == viewer_id,
            "champion": names.get(tourney["champion_id"]),
            "players": [{"user_id": p["user_id"],
                         "display_name": names[p["user_id"]],
                         "seed": p["seed"],
                         "eliminated": bool(p["eliminated"]),
                         "is_me": p["user_id"] == viewer_id}
                        for p in players],
            "matches": [{"id": m["id"], "round": m["round"],
                         "slot": m["slot"], "status": m["status"],
                         "problem_slug": m["problem_slug"],
                         "problem_title": m["problem_title"],
                         "player_a": names.get(m["player_a"]),
                         "player_b": names.get(m["player_b"]),
                         "player_a_id": m["player_a"],
                         "player_b_id": m["player_b"],
                         "winner": names.get(m["winner_id"]),
                         "passed_a": m["passed_a"],
                         "passed_b": m["passed_b"],
                         "i_play": viewer_id in (m["player_a"],
                                                 m["player_b"])}
                        for m in matches]}


def _advance_tournament(conn, tournament_id: int) -> None:
    """Create next-round matches / crown champion when a round ends."""
    tourney = conn.execute("SELECT * FROM tournaments WHERE id = ?",
                           (tournament_id,)).fetchone()
    if tourney["status"] != "active":
        return
    current_round = conn.execute(
        "SELECT MAX(round) r FROM tournament_matches "
        "WHERE tournament_id = ?", (tournament_id,)).fetchone()["r"]
    matches = conn.execute(
        "SELECT * FROM tournament_matches WHERE tournament_id = ? "
        "AND round = ? ORDER BY slot",
        (tournament_id, current_round)).fetchall()
    if not matches or any(m["status"] != "finished" for m in matches):
        return
    winners = [m["winner_id"] for m in matches if m["winner_id"]]
    if len(winners) == 1:
        conn.execute(
            "UPDATE tournaments SET status = 'finished', champion_id = ? "
            "WHERE id = ?", (winners[0], tournament_id))
        return
    problems = conn.execute(
        "SELECT id FROM problems WHERE is_published = 1 "
        "ORDER BY RANDOM() LIMIT ?", (len(winners) // 2 + 1,)).fetchall()
    for slot in range(len(winners) // 2):
        conn.execute(
            "INSERT OR IGNORE INTO tournament_matches "
            "(tournament_id, round, slot, problem_id, player_a, player_b, "
            "status) VALUES (?, ?, ?, ?, ?, ?, 'active')",
            (tournament_id, current_round + 1, slot,
             problems[slot % len(problems)]["id"] if problems else None,
             winners[slot * 2], winners[slot * 2 + 1]))


@router.post("/api/tournaments", status_code=201)
def tournament_create(req: TournamentCreateRequest,
                      request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        code = _new_code(conn, "tournaments")
        cur = conn.execute(
            "INSERT INTO tournaments (code, host_id, title) VALUES (?, ?, ?)",
            (code, user["id"], req.title.strip() or "Arena Cup"))
        conn.execute(
            "INSERT INTO tournament_players (tournament_id, user_id, seed) "
            "VALUES (?, ?, 1)", (cur.lastrowid, user["id"]))
        tourney = conn.execute("SELECT * FROM tournaments WHERE id = ?",
                               (cur.lastrowid,)).fetchone()
        return {"tournament": _tournament_dict(conn, tourney, user["id"])}


@router.post("/api/tournaments/join")
def tournament_join(req: TournamentJoinRequest, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        tourney = conn.execute("SELECT * FROM tournaments WHERE code = ?",
                               (req.code.strip().upper(),)).fetchone()
        if tourney is None:
            raise HTTPException(status_code=404,
                                detail="Tournament code nahi mila.")
        if tourney["status"] != "waiting":
            raise HTTPException(status_code=409,
                                detail="Tournament shuru ho chuka hai.")
        count = conn.execute(
            "SELECT COUNT(*) c FROM tournament_players "
            "WHERE tournament_id = ?", (tourney["id"],)).fetchone()["c"]
        already = conn.execute(
            "SELECT 1 FROM tournament_players WHERE tournament_id = ? "
            "AND user_id = ?", (tourney["id"], user["id"])).fetchone()
        if already is None:
            if count >= 8:
                raise HTTPException(status_code=409,
                                    detail="Bracket full hai (8 players).")
            conn.execute(
                "INSERT INTO tournament_players "
                "(tournament_id, user_id, seed) VALUES (?, ?, ?)",
                (tourney["id"], user["id"], count + 1))
        return {"tournament": _tournament_dict(conn, tourney, user["id"])}


@router.post("/api/tournaments/{tournament_id}/start")
def tournament_start(tournament_id: int, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        tourney = conn.execute("SELECT * FROM tournaments WHERE id = ?",
                               (tournament_id,)).fetchone()
        if tourney is None:
            raise HTTPException(status_code=404,
                                detail="Tournament nahi mila.")
        if tourney["host_id"] != user["id"]:
            raise HTTPException(status_code=403,
                                detail="Sirf host tournament start karega.")
        if tourney["status"] != "waiting":
            raise HTTPException(status_code=409,
                                detail="Tournament pehle se chal raha hai.")
        players = conn.execute(
            "SELECT user_id FROM tournament_players "
            "WHERE tournament_id = ? ORDER BY seed",
            (tournament_id,)).fetchall()
        if len(players) < 2:
            raise HTTPException(status_code=422,
                                detail="Kam se kam 2 players chahiye.")
        ids = [p["user_id"] for p in players]
        # Pad to next power of two with byes (None).
        size = 1
        while size < len(ids):
            size *= 2
        ids += [None] * (size - len(ids))
        problems = conn.execute(
            "SELECT id FROM problems WHERE is_published = 1 "
            "ORDER BY RANDOM() LIMIT ?", (size // 2,)).fetchall()
        conn.execute("UPDATE tournaments SET status = 'active' WHERE id = ?",
                     (tournament_id,))
        for slot in range(size // 2):
            a, b = ids[slot], ids[size - 1 - slot]
            winner = a if b is None else b if a is None else None
            conn.execute(
                "INSERT INTO tournament_matches "
                "(tournament_id, round, slot, problem_id, player_a, "
                "player_b, winner_id, status) VALUES (?, 1, ?, ?, ?, ?, ?, ?)",
                (tournament_id, slot,
                 problems[slot % len(problems)]["id"] if problems else None,
                 a, b, winner,
                 "finished" if winner else "active"))
        _advance_tournament(conn, tournament_id)
        tourney = conn.execute("SELECT * FROM tournaments WHERE id = ?",
                               (tournament_id,)).fetchone()
        return {"tournament": _tournament_dict(conn, tourney, user["id"])}


@router.get("/api/tournaments/{tournament_id}")
def tournament_get(tournament_id: int, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        tourney = conn.execute("SELECT * FROM tournaments WHERE id = ?",
                               (tournament_id,)).fetchone()
        if tourney is None:
            raise HTTPException(status_code=404,
                                detail="Tournament nahi mila.")
        return {"tournament": _tournament_dict(conn, tourney, user["id"])}


@router.post("/api/tournaments/{tournament_id}/matches/{match_id}/submit")
def tournament_submit(tournament_id: int, match_id: int,
                      req: TournamentSubmitRequest,
                      request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        match = conn.execute(
            "SELECT * FROM tournament_matches WHERE id = ? "
            "AND tournament_id = ?", (match_id, tournament_id)).fetchone()
        if match is None or match["status"] != "active":
            raise HTTPException(status_code=409,
                                detail="Ye match active nahi hai.")
        if user["id"] not in (match["player_a"], match["player_b"]):
            raise HTTPException(status_code=403,
                                detail="Ye tumhara match nahi hai.")
        problem = conn.execute("SELECT * FROM problems WHERE id = ?",
                               (match["problem_id"],)).fetchone()
    result, language = _judge_all(request, user, problem, req.code,
                                  req.language)
    with db.connect() as conn:
        match = conn.execute("SELECT * FROM tournament_matches WHERE id = ?",
                             (match_id,)).fetchone()
        if match["status"] == "active":
            is_a = user["id"] == match["player_a"]
            column = "passed_a" if is_a else "passed_b"
            conn.execute(
                f"UPDATE tournament_matches SET {column} = MAX({column}, ?) "
                "WHERE id = ?", (result.passed, match_id))
            match = conn.execute(
                "SELECT * FROM tournament_matches WHERE id = ?",
                (match_id,)).fetchone()
            winner = None
            if result.verdict == "Accepted":
                winner = user["id"]
            elif match["passed_a"] > 0 and match["passed_b"] > 0:
                winner = match["player_a"] \
                    if match["passed_a"] >= match["passed_b"] \
                    else match["player_b"]
            if winner:
                loser = match["player_b"] if winner == match["player_a"] \
                    else match["player_a"]
                conn.execute(
                    "UPDATE tournament_matches SET status = 'finished', "
                    "winner_id = ? WHERE id = ? AND status = 'active'",
                    (winner, match_id))
                if loser:
                    conn.execute(
                        "UPDATE tournament_players SET eliminated = 1 "
                        "WHERE tournament_id = ? AND user_id = ?",
                        (tournament_id, loser))
                _advance_tournament(conn, tournament_id)
        tourney = conn.execute("SELECT * FROM tournaments WHERE id = ?",
                               (tournament_id,)).fetchone()
        return {"verdict": result.verdict, "passed": result.passed,
                "total": result.total,
                "tournament": _tournament_dict(conn, tourney, user["id"])}


# ==========================================================================
# 7. PROBLEM GENERATOR (template-generated, reference verified)
# ==========================================================================

def _gen_templates(topic: str, difficulty: str, rng: random.Random):
    """Return (title, statement, input_fmt, output_fmt, tests,
    reference_python) for a generated problem. Expected outputs are
    computed by the same logic the reference implements, and the
    reference is judge-verified before the problem is published."""
    if topic == "Arrays" and difficulty == "Easy":
        k = rng.choice([2, 3, 5, 7])
        def solve(arr):
            return str(sum(x for x in arr if x % k == 0))
        tests = []
        for _ in range(6):
            arr = [rng.randint(-20, 50) for _ in range(rng.randint(1, 12))]
            tests.append({"input": f"{len(arr)}\n" +
                          " ".join(map(str, arr)), "output": solve(arr)})
        ref = ("import sys\ndef solve():\n"
               "    d=list(map(int,sys.stdin.read().split()))\n"
               f"    a=d[1:1+d[0]] if d else []\n"
               f"    print(sum(x for x in a if x % {k} == 0))\n"
               "solve()\n")
        return (f"Sum of Multiples of {k}",
                f"Given an array, print the sum of all elements divisible "
                f"by {k}. If none, print 0.",
                "First line: n. Second line: n integers.",
                "Print the sum.", tests, ref)
    if topic == "Arrays":
        target = rng.randint(5, 40)
        def solve(arr):
            seen, pairs = {}, 0
            for x in arr:
                pairs += seen.get(target - x, 0)
                seen[x] = seen.get(x, 0) + 1
            return str(pairs)
        tests = []
        for _ in range(6):
            arr = [rng.randint(0, 40) for _ in range(rng.randint(2, 15))]
            tests.append({"input": f"{len(arr)}\n" +
                          " ".join(map(str, arr)), "output": solve(arr)})
        ref = ("import sys\ndef solve():\n"
               "    d=list(map(int,sys.stdin.read().split()))\n"
               "    a=d[1:1+d[0]] if d else []\n"
               "    seen={}; pairs=0\n"
               "    for x in a:\n"
               f"        pairs+=seen.get({target}-x,0)\n"
               "        seen[x]=seen.get(x,0)+1\n"
               "    print(pairs)\nsolve()\n")
        return (f"Pairs That Sum to {target}",
                f"Count pairs of indices (i < j) whose values add up to "
                f"{target}.",
                "First line: n. Second line: n integers.",
                "Print the pair count.", tests, ref)
    if topic == "Strings" and difficulty == "Easy":
        def solve(s):
            return str(sum(c.isalpha() and c.lower() not in "aeiou"
                           for c in s))
        words = ["CodeArena", "Programming", "hello world", "xyz",
                 "Bharat", "algorithm"]
        tests = [{"input": w, "output": solve(w)} for w in words]
        ref = ("import sys\ndef solve():\n"
               "    s=sys.stdin.read().strip()\n"
               "    print(sum(c.isalpha() and c.lower() not in 'aeiou' "
               "for c in s))\nsolve()\n")
        return ("Count the Consonants",
                "Read one line of text and count its consonants "
                "(letters that are not vowels).",
                "A single line of text.", "Print the count.", tests, ref)
    if topic == "Strings":
        def solve(s):
            return " ".join(w[::-1] for w in s.split())
        phrases = ["hello brave world", "code arena", "one two three",
                   "reverse each word please", "a bb ccc", "solo"]
        tests = [{"input": p, "output": solve(p)} for p in phrases]
        ref = ("import sys\ndef solve():\n"
               "    s=sys.stdin.read().strip()\n"
               "    print(' '.join(w[::-1] for w in s.split()))\n"
               "solve()\n")
        return ("Reverse Every Word",
                "Reverse each word in the line, keeping word order and "
                "single spaces between words.",
                "A single line of text.", "Print the transformed line.",
                tests, ref)
    if topic == "Math" and difficulty == "Easy":
        def solve(n):
            return str(sum(int(c) ** 2 for c in str(abs(n))))
        tests = [{"input": str(n), "output": solve(n)}
                 for n in [123, 999, 40, 7, 1000, 555]]
        ref = ("import sys\ndef solve():\n"
               "    n=int(sys.stdin.read().strip() or 0)\n"
               "    print(sum(int(c)**2 for c in str(abs(n))))\n"
               "solve()\n")
        return ("Sum of Squared Digits",
                "Given an integer, print the sum of squares of its digits.",
                "A single integer.", "Print the sum.", tests, ref)
    if topic == "Math":
        def solve(n):
            count = 0
            for x in range(2, n + 1):
                if all(x % d for d in range(2, int(x ** .5) + 1)):
                    count += 1
            return str(count)
        tests = [{"input": str(n), "output": solve(n)}
                 for n in [10, 50, 100, 2, 1000, 1]]
        ref = ("import sys\ndef solve():\n"
               "    n=int(sys.stdin.read().strip() or 0)\n"
               "    sieve=[True]*(n+1); count=0\n"
               "    for x in range(2,n+1):\n"
               "        if sieve[x]:\n"
               "            count+=1\n"
               "            for m in range(x*x,n+1,x): sieve[m]=False\n"
               "    print(count)\nsolve()\n")
        return ("Count Primes up to N",
                "Print how many prime numbers are <= n.",
                "A single integer n.", "Print the prime count.",
                tests, ref)
    # DP / default
    coins = sorted(rng.sample([1, 2, 5, 10, 20], 3))
    def solve(amount):
        dp = [0] * (amount + 1)
        dp[0] = 1
        for coin in coins:
            for x in range(coin, amount + 1):
                dp[x] += dp[x - coin]
        return str(dp[amount])
    tests = [{"input": str(a), "output": solve(a)}
             for a in [5, 10, 20, 0, 50, 7]]
    ref = ("import sys\ndef solve():\n"
           "    amount=int(sys.stdin.read().strip() or 0)\n"
           f"    coins={coins}\n"
           "    dp=[0]*(amount+1); dp[0]=1\n"
           "    for coin in coins:\n"
           "        for x in range(coin,amount+1):\n"
           "            dp[x]+=dp[x-coin]\n"
           "    print(dp[amount])\nsolve()\n")
    return (f"Coin Change Ways {coins}",
            f"With coins of denominations {coins}, count the number of "
            "ways to make the given amount (order of coins does not "
            "matter).",
            "A single integer: amount.", "Print the number of ways.",
            tests, ref)


class GeneratorRequest(BaseModel):
    topic: str = Field(default="Arrays", max_length=32)
    difficulty: str = Field(default="Easy", max_length=16)


@router.post("/api/generator/problem", status_code=201)
def generate_problem(req: GeneratorRequest, request: Request) -> dict:
    user = require_user(request)
    topic = req.topic.strip().title()
    if topic not in ("Arrays", "Strings", "Math", "Dp"):
        raise HTTPException(status_code=422,
                            detail="Topics: Arrays, Strings, Math, DP.")
    topic = "DP" if topic == "Dp" else topic
    difficulty = req.difficulty.strip().title()
    if difficulty not in ("Easy", "Medium", "Hard"):
        raise HTTPException(status_code=422,
                            detail="Difficulty: Easy, Medium ya Hard.")
    rng = random.Random(secrets.randbits(32))
    title, statement, in_fmt, out_fmt, tests, reference = _gen_templates(
        topic, difficulty, rng)
    # Verify the reference solution against every generated test
    # before publishing — a generated problem is never blind-published.
    try:
        with _judge_slot_or_429(request, user):
            check = judge_engine.judge("python", reference, tests,
                                       reveal_count=0)
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=exc.message) from exc
    if check.verdict != "Accepted":
        raise HTTPException(status_code=500,
                            detail="Generated problem verification fail — "
                                   "dobara try karo.")
    slug_base = re.sub(r"[^a-z0-9]+", "-",
                       f"gen-{topic}-{title}".lower()).strip("-")
    with db.connect() as conn:
        slug, suffix = slug_base, 2
        while db.get_problem_row(conn, slug) is not None:
            slug = f"{slug_base}-{suffix}"
            suffix += 1
        cur = conn.execute(
            "INSERT INTO problems (slug, title, statement, input_format, "
            "output_format, constraints_json, examples_json, difficulty, "
            "tags_json, starter_code_json, created_by) "
            "VALUES (?, ?, ?, ?, ?, '[]', ?, ?, ?, ?, ?)",
            (slug, title, statement, in_fmt, out_fmt,
             json.dumps([{"input": tests[0]["input"],
                          "output": tests[0]["output"]}]),
             difficulty, json.dumps([topic, "Generated"]),
             json.dumps(STARTERS), user["id"]))
        problem_id = cur.lastrowid
        for i, test in enumerate(tests):
            conn.execute(
                "INSERT INTO test_cases (problem_id, input, "
                "expected_output, is_visible, sort_order) "
                "VALUES (?, ?, ?, ?, ?)",
                (problem_id, test["input"], test["output"],
                 1 if i < 2 else 0, i))
        conn.execute(
            "INSERT INTO editorials (problem_id, approach, complexity, "
            "reference_json) VALUES (?, ?, '', ?)",
            (problem_id,
             "Template-generated problem; reference solution verified "
             "against all generated tests before publishing.",
             json.dumps({"python": reference})))
        _record_score(conn, user["id"], "generator", slug, 50,
                      {"topic": topic, "difficulty": difficulty})
    return {"problem": {"slug": slug, "title": title,
                        "difficulty": difficulty, "topic": topic,
                        "statement": statement,
                        "example": tests[0]},
            "verified": True,
            "message": "Naya problem ban gaya aur reference solution se "
                       "verify bhi ho gaya — ab solve karo!"}
