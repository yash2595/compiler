"""CodeArena v11 core layer: debugger trace with breakpoints, flowchart,
code fingerprint/analysis, ask-your-code, benchmark, multi-file projects,
share/embed links, GitHub import, export, code movie and structure
inspector.

Contract (frontend builds against exactly this):
  POST /api/core/trace          {code, stdin, breakpoints:[int]}
  POST /api/core/flowchart      {code}
  POST /api/core/analyze        {code, language}
  POST /api/core/ask            {code, stdin, question}
  POST /api/core/benchmark      {code_a, code_b, language, sizes, generator}
  POST /api/core/project/run    {files:[{name,content}], entry, stdin}
  POST /api/core/project/save   {name, files, entry}          -> {id}
  GET  /api/core/projects                                     -> {projects}
  GET  /api/core/projects/{id}                                -> {project}
  POST /api/core/share          {code, language, title}       -> {id, ...}
  GET  /api/core/share/{id}     (public)                      -> {share}
  GET  /embed/share/{id}        (public HTML, code only)
  POST /api/core/github/import  {url}
  POST /api/core/export         {code, language, filename?}
  POST /api/core/movie          {code, stdin, title}
  POST /api/core/inspect        {code, stdin}

Everything requires login except the two public share reads. All code
execution goes through the judge sandbox (scrubbed env, rlimits, own
process group, capped output) and the shared judge rate limiter.
Analysis is rule-based and honest about it (``engine: "rule-based"``);
if GEMINI_API_KEY is configured, only the analyze *suggestion* may be
enhanced by Gemini and the engine field then says so.
"""

from __future__ import annotations

import ast
import html
import json
import math
import os
import re
import secrets
import sqlite3
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from . import analyzer as analyzer_mod
from . import auth as auth_mod
from . import db
from . import judge as judge_engine
from . import security as security_mod
from . import tracer as tracer_mod

router = APIRouter()

CODE_CAP = 100_000
STDIN_CAP = 65_536
FLOWCHART_NODE_CAP = 80
BENCH_MAX_SIZES = 5
BENCH_MAX_SIZE = 200_000
BENCH_TIMEOUT = 3.0
PROJECT_MAX_FILES = 20
PROJECT_TOTAL_CAP = 300_000
PROJECT_TIMEOUT = 5.0
GITHUB_CAP_BYTES = 100 * 1024
OUTPUT_CAP = judge_engine.OUTPUT_CAP_BYTES

_LANG_ALIASES = {
    "python": "python", "python3": "python", "py": "python",
    "javascript": "javascript", "js": "javascript", "node": "javascript",
    "cpp": "cpp", "c++": "cpp", "cxx": "cpp",
    "c": "c", "java": "java",
}
_LANG_EXT = {"python": ".py", "javascript": ".js", "cpp": ".cpp",
             "c": ".c", "java": ".java"}
_EXT_LANG = {".py": "python", ".js": "javascript", ".mjs": "javascript",
             ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".hpp": "cpp",
             ".c": "c", ".h": "c", ".java": "java", ".txt": "text",
             ".md": "text", ".json": "json"}


# --------------------------------------------------------------------------
# Auth (same pattern as app/v6.py — no circular import from main)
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
        raise HTTPException(status_code=401,
                            detail="Please log in to continue.")
    return user


def _judge_slot(request: Request, user: sqlite3.Row):
    return security_mod.judge_slot(request, user)


def _run_traced(request: Request, user: sqlite3.Row,
                code: str, stdin: str) -> dict:
    try:
        with _judge_slot(request, user):
            return tracer_mod.trace_code(code, stdin)
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=exc.message) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _require_python(language: str | None, feature: str) -> None:
    lang = (language or "python").strip().lower()
    if lang in ("", "auto"):
        return
    if _LANG_ALIASES.get(lang) != "python":
        raise HTTPException(
            status_code=422,
            detail=f"{feature} abhi sirf Python ke liye hai — Python "
                   "code select karke try karo. (Python-only for now.)")


def _norm_language(language: str | None, code: str = "") -> str:
    lang = (language or "auto").strip().lower()
    if lang in _LANG_ALIASES:
        return _LANG_ALIASES[lang]
    if lang in ("", "auto"):
        return analyzer_mod.normalize_language("auto", code)
    return lang


# --------------------------------------------------------------------------
# Request models
# --------------------------------------------------------------------------

class TraceRequest(BaseModel):
    code: str = Field(max_length=CODE_CAP)
    stdin: str = Field(default="", max_length=STDIN_CAP)
    breakpoints: list[int] = Field(default_factory=list, max_length=200)
    language: str = Field(default="python", max_length=32)


class FlowchartRequest(BaseModel):
    code: str = Field(max_length=CODE_CAP)
    language: str = Field(default="python", max_length=32)


class AnalyzeRequest(BaseModel):
    code: str = Field(max_length=CODE_CAP)
    language: str = Field(default="auto", max_length=32)


class AskRequest(BaseModel):
    code: str = Field(max_length=CODE_CAP)
    stdin: str = Field(default="", max_length=STDIN_CAP)
    question: str = Field(max_length=500)
    language: str = Field(default="python", max_length=32)


class BenchmarkRequest(BaseModel):
    code_a: str = Field(max_length=CODE_CAP)
    code_b: str = Field(max_length=CODE_CAP)
    language: str = Field(default="python", max_length=32)
    sizes: list[int] = Field(default_factory=lambda: [100, 1000],
                             max_length=20)
    generator: str = Field(default="numbers", max_length=16)


class ProjectFile(BaseModel):
    name: str = Field(max_length=120)
    content: str = Field(default="", max_length=CODE_CAP)


class ProjectRunRequest(BaseModel):
    files: list[ProjectFile] = Field(max_length=PROJECT_MAX_FILES)
    entry: str = Field(max_length=120)
    stdin: str = Field(default="", max_length=STDIN_CAP)


class ProjectSaveRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    files: list[ProjectFile] = Field(max_length=PROJECT_MAX_FILES)
    entry: str = Field(max_length=120)


class ShareRequest(BaseModel):
    code: str = Field(max_length=CODE_CAP)
    language: str = Field(default="python", max_length=32)
    title: str = Field(default="", max_length=160)


class GithubImportRequest(BaseModel):
    url: str = Field(max_length=1000)


class ExportRequest(BaseModel):
    code: str = Field(max_length=CODE_CAP)
    language: str = Field(default="python", max_length=32)
    filename: str = Field(default="", max_length=120)


class MovieRequest(BaseModel):
    code: str = Field(max_length=CODE_CAP)
    stdin: str = Field(default="", max_length=STDIN_CAP)
    title: str = Field(default="Code Movie", max_length=120)
    language: str = Field(default="python", max_length=32)


class InspectRequest(BaseModel):
    code: str = Field(max_length=CODE_CAP)
    stdin: str = Field(default="", max_length=STDIN_CAP)
    language: str = Field(default="python", max_length=32)


# --------------------------------------------------------------------------
# Trace helpers: variable changes derived from consecutive steps.
# A step's locals are the state BEFORE that step's line runs, so a new
# value first visible at step i was produced by the previous step's
# line. changes[] therefore carries step=i (where the new value is
# visible) and line=<the line that produced it>. First appearance has
# old_repr=None.
# --------------------------------------------------------------------------

def _compute_changes(steps: list[dict],
                     only_var: str | None = None) -> list[dict]:
    changes: list[dict] = []
    prev: dict[tuple, str] = {}
    prev_step: dict[tuple, dict] = {}
    for step in steps:
        stack_key = tuple(step.get("stack") or [step.get("func")])
        for var, info in (step.get("locals") or {}).items():
            if only_var is not None and var != only_var:
                continue
            key = (stack_key, var)
            new_repr = str(info.get("repr", ""))
            if key not in prev:
                changes.append({
                    "step": step.get("i"), "line": step.get("line"),
                    "var": var, "old_repr": None, "new_repr": new_repr})
            elif prev[key] != new_repr:
                producer = prev_step.get(key) or step
                changes.append({
                    "step": step.get("i"),
                    "line": producer.get("line", step.get("line")),
                    "var": var, "old_repr": prev[key],
                    "new_repr": new_repr})
            prev[key] = new_repr
            prev_step[key] = step
            if len(changes) >= 500:
                return changes
    return changes


@router.post("/api/core/trace")
def core_trace(req: TraceRequest, request: Request) -> dict:
    user = require_user(request)
    _require_python(req.language, "Trace/debugger")
    breakpoints = sorted({int(b) for b in req.breakpoints
                          if 1 <= int(b) <= 100_000})
    result = _run_traced(request, user, req.code, req.stdin)
    bp_set = set(breakpoints)
    hits = [s.get("i") for s in result.get("steps", [])
            if s.get("line") in bp_set]
    return {**result, "language": "python", "breakpoints": breakpoints,
            "breakpoint_hits": hits,
            "changes": _compute_changes(result.get("steps", []))}


# --------------------------------------------------------------------------
# Flowchart (Python AST)
# --------------------------------------------------------------------------

def _clip(text: str, cap: int = 60) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= cap else text[:cap - 1] + "…"


class _Flowchart:
    def __init__(self, code: str):
        self.lines = code.splitlines()
        self.nodes: list[dict] = []
        self.edges: list[dict] = []
        self.truncated = False

    def node(self, kind: str, label: str, line: int | None) -> str | None:
        if len(self.nodes) >= FLOWCHART_NODE_CAP:
            self.truncated = True
            return None
        nid = f"n{len(self.nodes) + 1}"
        self.nodes.append({"id": nid, "kind": kind,
                           "label": _clip(label), "line": line})
        return nid

    def edge(self, src: str | None, dst: str | None,
             label: str = "") -> None:
        if src and dst and src != dst:
            entry = {"from": src, "to": dst, "label": label}
            if entry not in self.edges:
                self.edges.append(entry)

    def label_of(self, node: ast.AST) -> str:
        seg = ast.get_source_segment("\n".join(self.lines), node)
        if not seg and getattr(node, "lineno", None):
            idx = node.lineno - 1
            seg = self.lines[idx].strip() if 0 <= idx < len(self.lines) \
                else type(node).__name__
        return _clip(seg or type(node).__name__)

    def block(self, stmts: list[ast.stmt]) -> tuple[
            str | None, list[tuple[str, str]]]:
        """Returns (entry_id, [(exit_id, edge_label), ...]) for a
        statement block. Exits are nodes whose flow continues to
        whatever follows the block (a return/break has no continuation
        exit here); the label is preserved so e.g. a decision's "no"
        path keeps its label when it lands on the next node."""
        entry: str | None = None
        pending: list[tuple[str, str]] = []  # (node_id, edge label)
        for stmt in stmts:
            first, exits = self.stmt(stmt)
            if first is None:
                continue
            if entry is None:
                entry = first
            for src, label in pending:
                self.edge(src, first, label)
            pending = exits
            if self.truncated:
                break
        return entry, pending

    def stmt(self, node: ast.stmt) -> tuple[str | None,
                                            list[tuple[str, str]]]:
        line = getattr(node, "lineno", None)
        if isinstance(node, ast.If):
            nid = self.node("decision", self.label_of(node.test), line)
            if nid is None:
                return None, []
            exits: list[tuple[str, str]] = []
            yes_entry, yes_exits = self.block(node.body)
            if yes_entry:
                self.edge(nid, yes_entry, "yes")
                exits += yes_exits
            else:
                exits.append((nid, "yes"))
            if node.orelse:
                no_entry, no_exits = self.block(node.orelse)
                if no_entry:
                    self.edge(nid, no_entry, "no")
                    exits += no_exits
                else:
                    exits.append((nid, "no"))
            else:
                exits.append((nid, "no"))
            return nid, exits
        if isinstance(node, (ast.For, ast.While, ast.AsyncFor)):
            nid = self.node("loop", self.label_of(node), line)
            if nid is None:
                return None, []
            body_entry, body_exits = self.block(node.body)
            if body_entry:
                self.edge(nid, body_entry, "body")
                for e, label in body_exits:
                    # A decision's "no" path that falls out of the
                    # loop body goes back to the loop check too —
                    # keep its label instead of overwriting it.
                    self.edge(e, nid, label or "back")
            exits = [(nid, "exit")]
            if node.orelse:
                else_entry, else_exits = self.block(node.orelse)
                if else_entry:
                    # loop-else runs when the loop ends without break;
                    # drawn from the loop node, replacing plain exit.
                    self.edge(nid, else_entry, "exit")
                    exits = else_exits
            return nid, exits
        if isinstance(node, ast.Return):
            nid = self.node("return", self.label_of(node), line)
            return nid, []  # flow leaves the function
        if isinstance(node, (ast.Break, ast.Continue)):
            nid = self.node("process", self.label_of(node), line)
            return nid, []  # back/exit edges of the loop already drawn
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            kind = "process"
            label = (f"def {node.name}()" if not isinstance(
                node, ast.ClassDef) else f"class {node.name}")
            nid = self.node(kind, label, line)
            if nid is None:
                return None, []
            body_entry, body_exits = self.block(node.body)
            if body_entry:
                self.edge(nid, body_entry, "")
                return nid, body_exits or [(nid, "")]
            return nid, [(nid, "")]
        if isinstance(node, (ast.With, ast.AsyncWith, ast.Try)):
            nid = self.node("process", self.label_of(node), line)
            if nid is None:
                return None, []
            body_entry, body_exits = self.block(node.body)
            exits = list(body_exits)
            if body_entry:
                self.edge(nid, body_entry, "")
            else:
                exits.append((nid, ""))
            for handler in getattr(node, "handlers", []):
                h_entry, h_exits = self.block(handler.body)
                if h_entry:
                    self.edge(nid, h_entry, "except")
                    exits += h_exits
            return nid, exits
        # Simple statements: io if it prints/reads, else process.
        text = self.label_of(node)
        kind = "process"
        if re.search(r"\b(print|input)\s*\(", text):
            kind = "io"
        nid = self.node(kind, text, line)
        return nid, [(nid, "")] if nid else []


@router.post("/api/core/flowchart")
def core_flowchart(req: FlowchartRequest, request: Request) -> dict:
    require_user(request)
    _require_python(req.language, "Flowchart")
    try:
        tree = ast.parse(req.code)
    except SyntaxError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Flowchart nahi ban paya — syntax error"
                   f"{f' line {exc.lineno} par' if exc.lineno else ''}: "
                   f"{exc.msg}. Pehle syntax fix karo.") from exc
    chart = _Flowchart(req.code)
    start = chart.node("start", "Start", 1 if req.code.strip() else None)
    entry, exits = chart.block(tree.body)
    end = chart.node("end", "End",
                     len(req.code.splitlines()) or None)
    if entry:
        chart.edge(start, entry, "")
        for e, label in exits:
            chart.edge(e, end, label)
    else:
        chart.edge(start, end, "")
    # Returns also flow to End.
    for n in chart.nodes:
        if n["kind"] == "return":
            chart.edge(n["id"], end, "")
    return {"nodes": chart.nodes, "edges": chart.edges,
            "truncated": chart.truncated}


# --------------------------------------------------------------------------
# Ask your code (trace evidence, Hinglish)
# --------------------------------------------------------------------------

def _known_vars(steps: list[dict]) -> list[str]:
    seen: list[str] = []
    for step in steps:
        for var in (step.get("locals") or {}):
            if var not in seen:
                seen.append(var)
    return seen


def _pick_variable(question: str, known: list[str]) -> str | None:
    # Exact-case word match, earliest mention in the question wins.
    best: tuple[int, str] | None = None
    for var in known:
        m = re.search(rf"\b{re.escape(var)}\b", question)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), var)
    if best:
        return best[1]
    lower = question.lower()
    for var in known:
        m = re.search(rf"\b{re.escape(var.lower())}\b", lower)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), var)
    return best[1] if best else None


@router.post("/api/core/ask")
def core_ask(req: AskRequest, request: Request) -> dict:
    user = require_user(request)
    _require_python(req.language, "Ask-your-code")
    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=422,
                            detail="Question khaali hai — kuch poochho, "
                                   "jaise 'x ki value kab badli?'")
    result = _run_traced(request, user, req.code, req.stdin)
    steps = result.get("steps", [])
    known = _known_vars(steps)
    var = _pick_variable(question, known)

    if var is None:
        if re.search(r"\b(output|print|result)\b", question.lower()):
            out = (result.get("output") or "").strip()
            answer = (f"Program ka output ye raha:\n{out}" if out else
                      "Program ne kuch print nahi kiya — output khaali "
                      "hai. print() lagaya hai kya, check karo.")
            return {"answer": answer, "evidence": [], "variable": None}
        listing = ", ".join(f"`{v}`" for v in known[:15]) or "koi nahi"
        return {
            "answer": ("Question me koi aisa variable nahi mila jo is "
                       "code ke run me dikha ho. Trace me ye variables "
                       f"mile: {listing}. Inme se kisi ek ka exact naam "
                       "likh ke poochho, jaise 'x kab badla?'"),
            "evidence": [], "variable": None}

    changes = _compute_changes(steps, only_var=var)
    evidence = changes[:20]
    real_changes = [c for c in changes if c["old_repr"] is not None]
    final_repr = changes[-1]["new_repr"] if changes else "?"
    first = changes[0] if changes else None
    parts = []
    if first:
        parts.append(
            f"`{var}` pehli baar line {first['line']} par "
            f"{first['new_repr']} bana (step {first['step']}).")
    if real_changes:
        parts.append(f"Uske baad ye {len(real_changes)} baar badla:")
        for c in real_changes[:8]:
            parts.append(
                f"• line {c['line']} par {c['old_repr']} → "
                f"{c['new_repr']} (step {c['step']})")
        if len(real_changes) > 8:
            parts.append(f"• …aur {len(real_changes) - 8} changes "
                         "evidence me hain.")
    else:
        parts.append("Poore run me iski value ek baar bhi nahi badli.")
    parts.append(f"Aakhri value: `{var}` = {final_repr}.")
    if result.get("error"):
        err = result["error"]
        parts.append(
            f"Note: program {err.get('type')} par ruk gaya"
            f"{f' (line {err.get('line')})' if err.get('line') else ''}"
            f" — {err.get('message')}")
    return {"answer": "\n".join(parts), "evidence": evidence,
            "variable": var}


# --------------------------------------------------------------------------
# Analyze: fingerprint + explain + review + lint + symbols (rule-based;
# Gemini may only enhance the suggestion when a key is configured)
# --------------------------------------------------------------------------

def _lines_of(nodes) -> list[int]:
    return sorted({n.lineno for n in nodes
                   if getattr(n, "lineno", None)})[:10]


def _fingerprint_python(tree: ast.Module, code: str) -> list[dict]:
    patterns: list[dict] = []
    nodes = list(ast.walk(tree))

    def add(name, confidence, evidence, note):
        if evidence and not any(p["name"] == name for p in patterns):
            patterns.append({"name": name, "confidence": confidence,
                             "evidence": evidence[:10], "note": note})

    # Binary search: mid = (lo + hi) // 2
    mids = [n for n in nodes if isinstance(n, ast.BinOp)
            and isinstance(n.op, ast.FloorDiv)
            and isinstance(n.left, ast.BinOp)
            and isinstance(n.left.op, ast.Add)]
    add("binary search", 0.9, _lines_of(mids),
        "mid = (lo + hi) // 2 wala halving pattern dikha.")
    # Recursion / backtracking
    for fn in [n for n in nodes if isinstance(
            n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        self_calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
                      and isinstance(n.func, ast.Name)
                      and n.func.id == fn.name]
        if self_calls:
            add("recursion", 0.95, _lines_of(self_calls),
                f"`{fn.name}` khud ko call karta hai.")
            fn_text = ast.unparse(fn)
            if ".append" in fn_text and ".pop" in fn_text:
                add("backtracking", 0.8, [fn.lineno],
                    "Recursion ke saath append/pop — choice try karke "
                    "wapas lene wala pattern.")
        decs = [ast.unparse(d) for d in fn.decorator_list]
        if any("lru_cache" in d or d.strip() in ("cache", "functools.cache")
               for d in decs):
            add("memoization", 0.95, [fn.lineno],
                "@lru_cache/@cache se purane answers yaad rakhe ja rahe "
                "hain.")
    # DP table
    dp_assigns = [n for n in nodes if isinstance(n, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id in ("dp", "memo")
                          for t in n.targets)]
    dp_writes = [n for n in nodes if isinstance(n, ast.Assign)
                 and any(isinstance(t, ast.Subscript)
                         and isinstance(t.value, ast.Name)
                         and t.value.id in ("dp", "memo")
                         for t in n.targets)]
    if dp_assigns and dp_writes:
        add("dynamic programming", 0.85,
            _lines_of(dp_assigns + dp_writes),
            "dp table banti hai aur loop me bharti hai — chhote answers "
            "se bada answer.")
    elif dp_assigns:
        add("memoization", 0.7, _lines_of(dp_assigns),
            "memo/dp dictionary dikhi — purane results store ho rahe "
            "hain shayad.")
    # Two pointers: x = 0 and y = len(...) - 1
    zero_inits, len_inits = [], []
    for n in nodes:
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) \
                and n.value.value == 0:
            zero_inits.append(n)
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.BinOp) \
                and isinstance(n.value.op, ast.Sub) \
                and isinstance(n.value.left, ast.Call) \
                and isinstance(n.value.left.func, ast.Name) \
                and n.value.left.func.id == "len":
            len_inits.append(n)
    whiles = [n for n in nodes if isinstance(n, ast.While)]
    if zero_inits and len_inits and whiles:
        add("two pointers", 0.85,
            _lines_of(zero_inits[:1] + len_inits[:1] + whiles[:1]),
            "Ek pointer shuru se, dusra aakhir se — dono beech ki taraf "
            "badhte hain.")
    # Sliding window: window/left name + for loop
    names = {n.id for n in nodes if isinstance(n, ast.Name)}
    fors = [n for n in nodes if isinstance(n, (ast.For, ast.AsyncFor))]
    if fors and names & {"window", "left", "start"} and \
            names & {"right", "end", "window"}:
        add("sliding window", 0.7, _lines_of(fors[:2]),
            "left/right ya window naam ke saath loop — khidki sarakti "
            "hui lagti hai.")
    # Hash-map counting: d[x] = d.get(x, 0) + 1 or Counter
    counting = [n for n in nodes if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and n.func.attr == "get" and len(n.args) >= 2]
    counters = [n for n in nodes if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name)
                and n.func.id in ("Counter", "defaultdict")]
    if counters:
        add("hash map counting", 0.9, _lines_of(counters),
            "Counter/defaultdict se frequency gin rahe ho.")
    elif counting:
        add("hash map", 0.75, _lines_of(counting),
            "dict.get(x, default) pattern — hash map lookup ho raha hai.")
    # Sorting
    sorts = [n for n in nodes if isinstance(n, ast.Call) and (
        (isinstance(n.func, ast.Name) and n.func.id == "sorted")
        or (isinstance(n.func, ast.Attribute) and n.func.attr == "sort"))]
    add("sorting", 0.95, _lines_of(sorts),
        "sorted()/.sort() use hua hai — O(n log n) yahin lagta hai.")
    if sorts and fors:
        add("greedy (possible)", 0.55, _lines_of(sorts[:1] + fors[:1]),
            "Sort karke ek-ek karke chunna greedy ho sakta hai — pakka "
            "nahi, logic par nirbhar hai.")
    # Stack: same list append + pop
    appends = {n.func.value.id for n in nodes if isinstance(n, ast.Call)
               and isinstance(n.func, ast.Attribute)
               and n.func.attr == "append"
               and isinstance(n.func.value, ast.Name)}
    pops = [n for n in nodes if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "pop"
            and isinstance(n.func.value, ast.Name)
            and n.func.value.id in appends]
    if pops and not any(p["name"] == "backtracking" for p in patterns):
        add("stack", 0.8, _lines_of(pops),
            "Ek hi list par append/pop — stack (LIFO) jaisa istemal.")
    # Queue / BFS
    deques = [n for n in nodes if isinstance(n, ast.Call) and (
        (isinstance(n.func, ast.Name) and n.func.id == "deque")
        or (isinstance(n.func, ast.Attribute)
            and n.func.attr == "popleft"))]
    add("queue / BFS", 0.9, _lines_of(deques),
        "deque/popleft — queue wala level-by-level ghumna.")
    # Heap
    heaps = [n for n in nodes if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Attribute)
             and isinstance(n.func.value, ast.Name)
             and n.func.value.id == "heapq"]
    add("heap", 0.95, _lines_of(heaps),
        "heapq use hua hai — sabse chhota/bada turant milta hai.")
    # Prefix sum
    prefix = [n for n in nodes if isinstance(n, ast.Assign)
              and any(isinstance(t, ast.Name)
                      and "prefix" in t.id.lower() for t in n.targets)]
    add("prefix sum", 0.8, _lines_of(prefix),
        "prefix naam ki running-total list ban rahi hai.")
    # Graph traversal: visited set + loop
    if "visited" in names and fors:
        visited_lines = [n.lineno for n in nodes
                         if isinstance(n, ast.Name) and n.id == "visited"]
        add("graph traversal", 0.75, sorted(set(visited_lines))[:5],
            "visited set ke saath ghumna — graph/tree traversal lagta "
            "hai.")
    # Nested loops
    def loop_depth(node, depth=0):
        best = depth
        for child in ast.iter_child_nodes(node):
            d = depth + 1 if isinstance(
                child, (ast.For, ast.While, ast.AsyncFor)) else depth
            best = max(best, loop_depth(child, d))
        return best
    if loop_depth(tree) >= 2:
        outer = [n for n in fors + whiles
                 if any(isinstance(c, (ast.For, ast.While))
                        for c in ast.walk(n) if c is not n)]
        add("nested loops", 0.85, _lines_of(outer[:3]),
            "Loop ke andar loop — aksar O(n^2), bade input par slow "
            "pad sakta hai.")
    patterns.sort(key=lambda p: -p["confidence"])
    return patterns


def _explain_python(tree: ast.Module, code: str) -> list[dict]:
    lines = code.splitlines()
    out: list[dict] = []

    def targets(node) -> str:
        names = []
        for t in getattr(node, "targets", []):
            names += [n.id for n in ast.walk(t) if isinstance(n, ast.Name)]
        if isinstance(node, ast.AnnAssign) and isinstance(
                node.target, ast.Name):
            names.append(node.target.id)
        return ", ".join(dict.fromkeys(names)) or "value"

    def describe(node: ast.stmt) -> str | None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = ", ".join(a.arg for a in node.args.args)
            return (f"`{node.name}` naam ka function banaya gaya hai"
                    f"{f' jo {args} leta hai' if args else ''}. Jab ye "
                    "call hoga tabhi andar ka code chalega.")
        if isinstance(node, ast.ClassDef):
            return f"`{node.name}` naam ki class (blueprint) bani hai."
        if isinstance(node, ast.Return):
            val = ast.unparse(node.value) if node.value else "kuch nahi"
            return (f"Function yahan se `{_clip(val, 40)}` wapas bhej "
                    "deta hai aur ruk jata hai.")
        if isinstance(node, (ast.For, ast.AsyncFor)):
            var = ast.unparse(node.target)
            it = _clip(ast.unparse(node.iter), 40)
            return (f"Loop chalta hai: `{var}` ek-ek karke `{it}` ki har "
                    "value leta hai, andar wala kaam har baar hota hai.")
        if isinstance(node, ast.While):
            return (f"Jab tak `{_clip(ast.unparse(node.test), 40)}` sach "
                    "hai, andar wala kaam baar-baar hota rahega. Condition "
                    "kabhi jhoothi honi chahiye warna loop rukega nahi.")
        if isinstance(node, ast.If):
            return (f"Check hota hai: agar "
                    f"`{_clip(ast.unparse(node.test), 40)}` sach hai to "
                    "andar wala block chalega"
                    + (", warna else wala." if node.orelse else "."))
        if isinstance(node, ast.Assign):
            return (f"`{targets(node)}` me "
                    f"`{_clip(ast.unparse(node.value), 40)}` ki value "
                    "store hoti hai.")
        if isinstance(node, ast.AugAssign):
            op = {ast.Add: "badh", ast.Sub: "ghat", ast.Mult: "guna ho",
                  ast.Div: "bhaag ho"}.get(type(node.op), "badal")
            return (f"`{ast.unparse(node.target)}` ki value "
                    f"`{_clip(ast.unparse(node.value), 30)}` se {op}ti "
                    "hai aur wapas usi me store hoti hai.")
        if isinstance(node, ast.Import):
            mods = ", ".join(a.name for a in node.names)
            return f"`{mods}` library import hoti hai taaki uske tools use ho sakein."
        if isinstance(node, ast.ImportFrom):
            return (f"`{node.module or ''}` se kuch cheezein import hoti "
                    "hain.")
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            fname = ast.unparse(call.func)
            if fname == "print":
                return "Screen par output print hota hai."
            if fname.endswith(".append"):
                return (f"List ke aakhir me "
                        f"`{_clip(ast.unparse(call.args[0]), 30) if call.args else 'value'}` "
                        "jod diya jata hai.")
            if fname.endswith(".pop"):
                return "List se aakhri (ya di gayi) value nikaal li jati hai."
            if fname.endswith(".sort"):
                return "List chhote se bade order me sort ho jati hai."
            return f"`{_clip(fname, 40)}` call hota hai — uska kaam chalega."
        if isinstance(node, ast.Try):
            return ("Try block: andar ka code chalega, error aaya to "
                    "except wala hissa sambhal lega, program crash nahi "
                    "hoga.")
        if isinstance(node, ast.With):
            return ("With block: resource (jaise file) khulta hai aur "
                    "block khatm hote hi apne aap band ho jata hai.")
        if isinstance(node, ast.Break):
            return "Loop yahin turant ruk jata hai."
        if isinstance(node, ast.Continue):
            return "Is round ka bacha kaam chhod kar loop agle round par chala jata hai."
        if isinstance(node, ast.Pass):
            return "Yahan kuch nahi hota — khaali jagah bharne ke liye hai."
        return None

    def visit(stmts):
        for node in stmts:
            if len(out) >= 60:
                return
            text = describe(node)
            if text:
                idx = node.lineno - 1
                out.append({"line": node.lineno,
                            "code": lines[idx].strip()
                            if 0 <= idx < len(lines) else "",
                            "text": text})
            for attr in ("body", "orelse", "finalbody"):
                sub = getattr(node, attr, None)
                if isinstance(sub, list) and sub and isinstance(
                        sub[0], ast.stmt):
                    visit(sub)
            for handler in getattr(node, "handlers", []):
                visit(handler.body)

    visit(tree.body)
    out.sort(key=lambda e: e["line"])
    return out[:60]


_BUILTINS_SHADOW = {"list", "dict", "set", "str", "int", "float", "id",
                    "type", "input", "sum", "min", "max", "len", "range"}


def _review_python(tree: ast.Module, code: str) -> list[dict]:
    out: list[dict] = []
    nodes = list(ast.walk(tree))

    def add(line, severity, title, detail):
        out.append({"line": line or 1, "severity": severity,
                    "title": title, "detail": detail})

    for node in nodes:
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            add(node.lineno, "medium", "Bare except",
                "`except:` har error pakad leta hai, asli bug bhi chhup "
                "jata hai. Specific error likho, jaise `except "
                "ValueError:`.")
        if isinstance(node, ast.ExceptHandler) and node.body and \
                all(isinstance(s, ast.Pass) for s in node.body):
            add(node.lineno, "medium", "Error chup-chaap nigal liya",
                "except me sirf `pass` hai — error aaya to pata hi nahi "
                "chalega. Kam se kam print/log karo.")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for default in list(node.args.defaults) + \
                    [d for d in node.args.kw_defaults if d is not None]:
                if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                    add(node.lineno, "high", "Mutable default argument",
                        f"`{node.name}` ka default ek list/dict hai — ye "
                        "sab calls me share hota hai, purani values agli "
                        "call me bhi dikhengi. Default `None` rakho aur "
                        "andar nayi list banao.")
            length = (node.end_lineno or node.lineno) - node.lineno + 1
            if length > 50:
                add(node.lineno, "low", "Bahut lamba function",
                    f"`{node.name}` {length} lines ka hai. Chhote helpers "
                    "me todo to padhna aur test karna aasan hoga.")
            self_calls = [n for n in ast.walk(node)
                          if isinstance(n, ast.Call)
                          and isinstance(n.func, ast.Name)
                          and n.func.id == node.name]
            has_if = any(isinstance(n, ast.If) for n in ast.walk(node))
            if self_calls and not has_if:
                add(node.lineno, "high", "Recursion bina base case ke?",
                    f"`{node.name}` khud ko call karta hai lekin andar "
                    "koi `if` nahi dikha — rukne ki shart (base case) na "
                    "ho to infinite recursion hoga.")
        if isinstance(node, ast.While) and isinstance(node.test, ast.Constant) \
                and node.test.value is True:
            if not any(isinstance(n, (ast.Break, ast.Return))
                       for n in ast.walk(node)):
                add(node.lineno, "high", "while True bina break ke",
                    "Loop rukne ka koi raasta nahi dikha — ye hamesha "
                    "chalta rahega (TLE).")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id in ("eval", "exec"):
            add(node.lineno, "high", f"{node.func.id}() ka istemal",
                f"`{node.func.id}()` koi bhi code chala sakta hai — "
                "input par bharosa mat karo, surakshit tareeka dhundho.")
        if isinstance(node, ast.ImportFrom) and \
                any(a.name == "*" for a in node.names):
            add(node.lineno, "low", "Wildcard import",
                "`import *` se pata nahi chalta kaunsi cheez kahan se "
                "aayi. Naam likh kar import karo.")
        if isinstance(node, ast.Global):
            add(node.lineno, "low", "global variable badla ja raha hai",
                "`global` se function bahar ki value badalta hai — bade "
                "code me track karna mushkil hota hai. Parameter/return "
                "behtar hai.")
        if isinstance(node, ast.Assign):
            for t in node.targets:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name) and \
                            n.id in _BUILTINS_SHADOW:
                        add(node.lineno, "medium",
                            f"Builtin naam `{n.id}` par variable",
                            f"`{n.id}` Python ka apna function hai; is "
                            "naam ka variable bana lene se woh function "
                            "is scope me kaam nahi karega.")
    # Unused imports
    loaded = {n.id for n in nodes if isinstance(n, ast.Name)
              and isinstance(n.ctx, ast.Load)}
    for node in nodes:
        if isinstance(node, ast.Import):
            for a in node.names:
                name = a.asname or a.name.split(".")[0]
                if name not in loaded:
                    add(node.lineno, "low", f"Unused import `{name}`",
                        f"`{name}` import hua lekin kahin use nahi hua — "
                        "hata sakte ho.")
        if isinstance(node, ast.ImportFrom):
            for a in node.names:
                name = a.asname or a.name
                if name != "*" and name not in loaded:
                    add(node.lineno, "low", f"Unused import `{name}`",
                        f"`{name}` import hua lekin kahin use nahi hua — "
                        "hata sakte ho.")
    out.sort(key=lambda r: (r["line"], r["title"]))
    return out[:40]


def _lint_python(tree: ast.Module | None, code: str,
                 syntax_error: SyntaxError | None) -> list[dict]:
    out: list[dict] = []
    if syntax_error is not None:
        out.append({"line": syntax_error.lineno or 1,
                    "column": syntax_error.offset or 1,
                    "severity": "error",
                    "message": f"Syntax error: {syntax_error.msg}"})
    for i, raw in enumerate(code.splitlines(), start=1):
        if len(raw) > 100:
            out.append({"line": i, "column": 101, "severity": "warning",
                        "message": f"Line {len(raw)} characters lambi hai "
                                   "(100 se zyada) — tod kar likho."})
        if raw != raw.rstrip() and raw.strip():
            out.append({"line": i, "column": len(raw.rstrip()) + 1,
                        "severity": "info",
                        "message": "Line ke aakhir me faltu spaces hain."})
        if raw.startswith("\t") or "\t" in raw[:len(raw) - len(raw.lstrip())]:
            out.append({"line": i, "column": 1, "severity": "warning",
                        "message": "Indentation me tab hai — Python me "
                                   "4 spaces ka standard rakho."})
    if tree is not None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare) and any(
                    isinstance(op, (ast.Eq, ast.NotEq)) for op in node.ops):
                operands = [node.left] + list(node.comparators)
                if any(isinstance(o, ast.Constant) and o.value is None
                       for o in operands):
                    out.append({
                        "line": node.lineno,
                        "column": node.col_offset + 1,
                        "severity": "warning",
                        "message": "None se compare karne ke liye `==` ki "
                                   "jagah `is` / `is not` use karo."})
            if isinstance(node, ast.JoinedStr) and not any(
                    isinstance(v, ast.FormattedValue) for v in node.values):
                out.append({
                    "line": node.lineno, "column": node.col_offset + 1,
                    "severity": "info",
                    "message": "f-string me koi {value} nahi hai — saada "
                               "string hi kaafi hai."})
    out.sort(key=lambda r: (r["line"], r["column"]))
    return out[:60]


def _symbols_python(tree: ast.Module) -> list[dict]:
    out: list[dict] = []
    seen_vars: set[tuple[str, int]] = set()

    def visit(node, scope: str):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = ", ".join(a.arg for a in child.args.args)
                out.append({"name": child.name, "kind": "function",
                            "line": child.lineno,
                            "detail": f"({args})"
                            + (f" — {scope} ke andar" if scope else "")})
                visit(child, child.name)
            elif isinstance(child, ast.ClassDef):
                out.append({"name": child.name, "kind": "class",
                            "line": child.lineno,
                            "detail": "class" + (f" — {scope} ke andar"
                                                  if scope else "")})
                visit(child, child.name)
            elif isinstance(child, (ast.Import, ast.ImportFrom)):
                for a in child.names:
                    out.append({"name": a.asname or a.name,
                                "kind": "import", "line": child.lineno,
                                "detail": f"from {child.module}"
                                if isinstance(child, ast.ImportFrom)
                                and child.module else "import"})
            elif isinstance(child, ast.Assign):
                for t in child.targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name) and \
                                (n.id, child.lineno) not in seen_vars:
                            seen_vars.add((n.id, child.lineno))
                            out.append({
                                "name": n.id, "kind": "variable",
                                "line": child.lineno,
                                "detail": (f"{scope} ke andar"
                                           if scope else "module level")})
                visit(child, scope)
            else:
                visit(child, scope)

    visit(tree, "")
    out.sort(key=lambda s: s["line"])
    return out[:100]


def _gemini_suggestion(code: str, language: str,
                       patterns: list[dict]) -> str | None:
    """Optional: only the suggestion text. None on ANY failure."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash").strip() \
        or "gemini-2.0-flash"
    names = ", ".join(p["name"] for p in patterns) or "koi khaas nahi"
    prompt = (
        "Tum CodeArena ke Hinglish coding mentor ho. Student ke code "
        f"({language}) me ye patterns mile: {names}. Ek chhoti si "
        "suggestion do (2-3 lines, Roman Hinglish) ki code ko behtar "
        "kaise kare. Poora solution ya code mat do.\n\nCode:\n"
        + code[:4000])
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": 300},
    }).encode("utf-8")
    request = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent",
        data=payload,
        headers={"Content-Type": "application/json",
                 "x-goog-api-key": api_key},
        method="POST")
    try:
        with urllib.request.urlopen(request, timeout=6) as response:
            data = json.loads(response.read().decode("utf-8"))
        parts = data["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts).strip()
    except Exception:
        return None
    return text[:800] if text and "```" not in text else None


def _rule_suggestion(patterns: list[dict], analysis: dict) -> str:
    names = {p["name"] for p in patterns}
    complexity = analysis.get("time_complexity", "unknown")
    if "nested loops" in names and not names & {
            "hash map", "hash map counting", "two pointers"}:
        return ("Loop ke andar loop hai, isliye time "
                f"{complexity} tak ja raha hai. Ek hash map (dict/set) "
                "ya two pointers se aksar ek loop hat jata hai — pehle "
                "socho ki andar wala loop kya dhundh raha hai, wahi "
                "cheez dict me pehle se rakh sakte ho kya.")
    if "recursion" in names and "memoization" not in names:
        return ("Recursion hai lekin memoization nahi — agar same input "
                "baar-baar aa raha hai to @lru_cache lagane se bahut "
                "time bachega.")
    if "sorting" in names:
        return (f"Sorting ki wajah se time {complexity} hai. Agar sirf "
                "sabse chhota/bada chahiye to poori sort ki jagah heap "
                "ya min/max sasta padega.")
    if patterns:
        top = patterns[0]["name"]
        return (f"Code ka main pattern {top} lagta hai, estimated time "
                f"{complexity}. Edge cases test karo: khaali input, ek "
                "element, aur sabse bada input.")
    return (f"Koi khaas pattern nahi mila; estimated time {complexity} "
            "hai. Edge cases test karo: khaali input, ek element, aur "
            "sabse bada input.")


@router.post("/api/core/analyze")
def core_analyze(req: AnalyzeRequest, request: Request) -> dict:
    require_user(request)
    language = _norm_language(req.language, req.code)
    analysis = analyzer_mod.analyze(req.code, language)
    engine = "rule-based"

    if language == "python":
        try:
            tree: ast.Module | None = ast.parse(req.code)
            syntax_error = None
        except SyntaxError as exc:
            tree, syntax_error = None, exc
        if tree is None:
            patterns: list[dict] = []
            explain = [{"line": syntax_error.lineno or 1,
                        "code": "",
                        "text": "Yahan syntax error hai, isliye code "
                                "padha nahi ja saka. Pehle ye line fix "
                                "karo, phir analysis chalega."}]
            review = [{"line": syntax_error.lineno or 1,
                       "severity": "high", "title": "Syntax error",
                       "detail": syntax_error.msg}]
            symbols: list[dict] = []
            suggestion = "Pehle syntax error fix karo, phir dobara analyze karo."
        else:
            patterns = _fingerprint_python(tree, req.code)
            explain = _explain_python(tree, req.code)
            review = _review_python(tree, req.code)
            symbols = _symbols_python(tree)
            suggestion = _rule_suggestion(patterns, analysis)
        lint = _lint_python(tree, req.code, syntax_error)
    else:
        # Non-Python: honest regex-level analysis.
        patterns = []
        for name in analysis.get("patterns", []):
            patterns.append({"name": name, "confidence": 0.7,
                             "evidence": [], "note":
                             "Keyword pattern se andaza (AST analysis "
                             "sirf Python ke liye hai)."})
        lines = req.code.splitlines()
        explain = []
        for i, raw in enumerate(lines[:60], start=1):
            s = raw.strip()
            if not s or s in ("{", "}"):
                continue
            if re.search(r"\b(for|while)\b", s):
                text = "Loop chalta hai — andar wala kaam baar-baar hoga."
            elif re.search(r"\bif\b", s):
                text = "Condition check hoti hai; sach ho to andar wala block chalega."
            elif re.search(r"\breturn\b", s):
                text = "Function yahan se value wapas bhej deta hai."
            elif re.search(r"(printf|cout|console\.log|System\.out)", s):
                text = "Screen par output print hota hai."
            else:
                continue
            explain.append({"line": i, "code": s, "text": text})
        review = []
        if re.search(r"\bgets\s*\(", req.code):
            review.append({"line": 1, "severity": "high",
                           "title": "gets() unsafe hai",
                           "detail": "gets() buffer overflow kar sakta "
                                     "hai — fgets use karo."})
        lint = [{"line": i, "column": 101, "severity": "warning",
                 "message": "Line 100 characters se lambi hai."}
                for i, raw in enumerate(lines, start=1) if len(raw) > 100]
        symbols = []
        for i, raw in enumerate(lines, start=1):
            m = re.search(r"\b(?:class|struct)\s+(\w+)", raw)
            if m:
                symbols.append({"name": m.group(1), "kind": "class",
                                "line": i, "detail": "class/struct"})
        suggestion = _rule_suggestion(patterns, analysis)

    gemini_text = _gemini_suggestion(req.code, language, patterns)
    if gemini_text:
        suggestion = gemini_text
        engine = "gemini+rule-based"
    return {
        "language": language,
        "engine": engine,
        "fingerprint": {"patterns": patterns, "suggestion": suggestion},
        "explain": explain,
        "review": review,
        "lint": lint,
        "symbols": symbols,
        "complexity": {
            "time": analysis.get("time_complexity", "unknown"),
            "space": analysis.get("space_complexity", "unknown"),
            "estimated": True,
        },
    }


# --------------------------------------------------------------------------
# Benchmark: same generated stdin to both programs, sandboxed.
# Input format — numbers/sorted/reverse: line 1 = n, line 2 = n numbers
# space-separated. string: one long string of length n.
# --------------------------------------------------------------------------

def _bench_stdin(generator: str, size: int) -> str:
    if generator == "string":
        return "".join(chr(97 + ((i * 7 + 3) % 26))
                       for i in range(size)) + "\n"
    if generator == "sorted":
        values = list(range(1, size + 1))
    elif generator == "reverse":
        values = list(range(size, 0, -1))
    else:  # numbers: deterministic pseudo-random, same for a and b
        values = [((i + 1) * 2654435761 + size * 97) % 1_000_000
                  for i in range(size)]
    return f"{size}\n" + " ".join(map(str, values)) + "\n"


@router.post("/api/core/benchmark")
def core_benchmark(req: BenchmarkRequest, request: Request) -> dict:
    user = require_user(request)
    language = _norm_language(req.language, req.code_a)
    if language not in judge_engine.LANGUAGES:
        raise HTTPException(
            status_code=422,
            detail=f"Benchmark is language ke liye nahi hai: "
                   f"{req.language}. Python, JavaScript, C, C++ ya Java "
                   "chuno.")
    generator = req.generator.strip().lower()
    if generator not in ("numbers", "sorted", "reverse", "string"):
        raise HTTPException(
            status_code=422,
            detail="Generator sirf numbers, sorted, reverse ya string "
                   "ho sakta hai.")
    if not req.code_a.strip() or not req.code_b.strip():
        raise HTTPException(status_code=422,
                            detail="Dono code (A aur B) bharne zaroori "
                                   "hain benchmark ke liye.")
    sizes: list[int] = []
    capped = False
    for raw in req.sizes:
        size = int(raw)
        if size <= 0:
            continue
        if size > BENCH_MAX_SIZE:
            size, capped = BENCH_MAX_SIZE, True
        if size not in sizes:
            sizes.append(size)
    if not sizes:
        raise HTTPException(status_code=422,
                            detail="Kam se kam ek valid size do "
                                   "(1 se 200000 ke beech).")
    if len(sizes) > BENCH_MAX_SIZES:
        sizes = sizes[:BENCH_MAX_SIZES]
        capped = True

    def run_one(code: str, stdin: str) -> dict:
        res = judge_engine.run_custom(language, code, stdin,
                                      time_limit=BENCH_TIMEOUT)
        preview = (res.stdout or "")[:200]
        if res.status != "ok" and not preview:
            preview = (res.stderr or res.message or "")[:200]
        return {"ms": res.runtime_ms, "memory_kb": res.memory_kb,
                "ok": res.status == "ok", "status": res.status,
                "output_preview": preview}

    results = []
    try:
        with _judge_slot(request, user):
            for size in sizes:
                stdin = _bench_stdin(generator, size)
                a = run_one(req.code_a, stdin)
                b = run_one(req.code_b, stdin)
                if a["ok"] and b["ok"]:
                    diff = abs(a["ms"] - b["ms"])
                    if diff <= 2 or diff <= 0.05 * max(a["ms"], b["ms"]):
                        winner = "tie"
                    else:
                        winner = "a" if a["ms"] < b["ms"] else "b"
                elif a["ok"]:
                    winner = "a"
                elif b["ok"]:
                    winner = "b"
                else:
                    winner = "none"
                results.append({"size": size, "a": a, "b": b,
                                "winner": winner})
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=exc.message) from exc

    fmt = ("ek lambi string (length = size)" if generator == "string"
           else "pehli line n, dusri line n numbers")
    note = (f"Har size par dono code ko bilkul same stdin mila "
            f"({fmt}). Time me process start bhi shamil hai aur har run "
            f"ka timeout {BENCH_TIMEOUT:g}s hai — chhote size par farak "
            "noise ho sakta hai, bade size ka result zyada bharosemand "
            "hai.")
    if capped:
        note += (f" Sizes cap lage: zyada se zyada {BENCH_MAX_SIZES} "
                 f"sizes, har size zyada se zyada {BENCH_MAX_SIZE}.")
    return {"results": results, "note": note, "language": language,
            "generator": generator}


# --------------------------------------------------------------------------
# Multi-file Python projects
# --------------------------------------------------------------------------

_PROJECT_NAME_RE = re.compile(
    r"^[A-Za-z0-9_][A-Za-z0-9_.-]*\.(py|txt|json|csv)$")


def _validate_project_files(files: list[ProjectFile],
                            entry: str) -> list[dict]:
    if not files:
        raise HTTPException(status_code=422,
                            detail="Project me kam se kam ek file "
                                   "honi chahiye.")
    if len(files) > PROJECT_MAX_FILES:
        raise HTTPException(status_code=422,
                            detail=f"Zyada se zyada {PROJECT_MAX_FILES} "
                                   "files allowed hain.")
    seen: set[str] = set()
    total = 0
    cleaned = []
    for f in files:
        name = f.name.strip()
        if "/" in name or "\\" in name or ".." in name or \
                not _PROJECT_NAME_RE.match(name):
            raise HTTPException(
                status_code=422,
                detail=f"File naam sahi nahi hai: {f.name!r}. Sirf "
                       "saade naam chalte hain (jaise main.py, data.txt) "
                       "— folder/path nahi, aur extension .py/.txt/"
                       ".json/.csv hi hoga.")
        if name.lower() in seen:
            raise HTTPException(status_code=422,
                                detail=f"Ek hi naam ki do files hain: "
                                       f"{name}")
        seen.add(name.lower())
        total += len(f.content.encode("utf-8"))
        cleaned.append({"name": name, "content": f.content})
    if total > PROJECT_TOTAL_CAP:
        raise HTTPException(status_code=422,
                            detail="Project bahut bada hai (300 KB se "
                                   "zyada).")
    entry_name = entry.strip()
    if entry_name not in {c["name"] for c in cleaned}:
        raise HTTPException(status_code=422,
                            detail=f"Entry file '{entry}' files me nahi "
                                   "mili.")
    if not entry_name.endswith(".py"):
        raise HTTPException(status_code=422,
                            detail="Entry file .py honi chahiye — wahi "
                                   "chalegi, baaki files uski madad "
                                   "karengi.")
    return cleaned


def _run_sandboxed(cmd: list[str], workdir: str, stdin: str,
                   timeout: float, language: str = "python") -> dict:
    """Run cmd in the judge sandbox with capped output capture."""
    proc = subprocess.Popen(
        judge_engine.sandbox_wrap(cmd, workdir),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **judge_engine.sandbox_kwargs(
            language, workdir,
            cpu_seconds=int(math.ceil(timeout)) + 1))
    sinks: dict[str, list[bytes]] = {"out": [], "err": []}
    truncated = {"out": False, "err": False}

    def drain(stream, key):
        kept = 0
        try:
            while True:
                chunk = stream.read1(65536)
                if not chunk:
                    break
                if kept < OUTPUT_CAP:
                    piece = chunk[:OUTPUT_CAP - kept]
                    sinks[key].append(piece)
                    kept += len(piece)
                    if len(piece) < len(chunk):
                        truncated[key] = True
                else:
                    truncated[key] = True
        except (OSError, ValueError):
            pass

    readers = [threading.Thread(target=drain, args=(proc.stdout, "out"),
                                daemon=True),
               threading.Thread(target=drain, args=(proc.stderr, "err"),
                                daemon=True)]
    for r in readers:
        r.start()

    def feed():
        try:
            data = stdin.encode("utf-8")
            if data:
                proc.stdin.write(data)
            proc.stdin.close()
        except (BrokenPipeError, OSError, ValueError):
            pass

    feeder = threading.Thread(target=feed, daemon=True)
    feeder.start()
    start = time.perf_counter()
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        judge_engine.kill_process_group(proc.pid)
        proc.wait()
    ms = int((time.perf_counter() - start) * 1000)
    for r in readers:
        r.join(timeout=5)
    feeder.join(timeout=1)
    output = b"".join(sinks["out"]).decode("utf-8", "replace")
    error = b"".join(sinks["err"]).decode("utf-8", "replace")
    if truncated["out"]:
        output += "\n[output truncated]"
    if truncated["err"]:
        error += "\n[error truncated]"
    if timed_out:
        error = (error.rstrip() + f"\nProgram {timeout:g}s me khatm "
                 "nahi hua — infinite loop ho sakta hai, rok diya "
                 "gaya.").strip()
    return {"output": output, "error": error,
            "exit_ok": proc.returncode == 0 and not timed_out,
            "ms": ms, "timed_out": timed_out}


@router.post("/api/core/project/run")
def core_project_run(req: ProjectRunRequest, request: Request) -> dict:
    user = require_user(request)
    files = _validate_project_files(req.files, req.entry)
    try:
        with _judge_slot(request, user):
            with tempfile.TemporaryDirectory(
                    prefix="codearena-project-") as tmp:
                for f in files:
                    (Path(tmp) / f["name"]).write_text(
                        f["content"], encoding="utf-8")
                result = _run_sandboxed(
                    ["python3", req.entry.strip()], tmp, req.stdin,
                    PROJECT_TIMEOUT)
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=exc.message) from exc
    return {"output": result["output"], "error": result["error"],
            "exit_ok": result["exit_ok"], "ms": result["ms"]}


@router.post("/api/core/project/save")
def core_project_save(req: ProjectSaveRequest, request: Request) -> dict:
    user = require_user(request)
    files = _validate_project_files(req.files, req.entry)
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO core_projects (user_id, name, entry, files_json) "
            "VALUES (?, ?, ?, ?)",
            (user["id"], req.name.strip(), req.entry.strip(),
             json.dumps(files)))
        project_id = cur.lastrowid
    return {"id": project_id}


@router.get("/api/core/projects")
def core_projects(request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, name, entry, updated_at, "
            "json_array_length(files_json) AS file_count "
            "FROM core_projects WHERE user_id = ? "
            "ORDER BY updated_at DESC, id DESC LIMIT 100",
            (user["id"],)).fetchall()
    return {"projects": [dict(r) for r in rows]}


@router.get("/api/core/projects/{project_id}")
def core_project_get(project_id: int, request: Request) -> dict:
    user = require_user(request)
    with db.connect() as conn:
        row = conn.execute(
            "SELECT id, name, entry, files_json, updated_at "
            "FROM core_projects WHERE id = ? AND user_id = ?",
            (project_id, user["id"])).fetchone()
    if row is None:
        raise HTTPException(status_code=404,
                            detail="Project nahi mila.")
    return {"project": {
        "id": row["id"], "name": row["name"], "entry": row["entry"],
        "files": db.loads(row["files_json"], []),
        "updated_at": row["updated_at"]}}


# --------------------------------------------------------------------------
# Share + embed (public reads; unguessable token id)
# --------------------------------------------------------------------------

@router.post("/api/core/share")
def core_share_create(req: ShareRequest, request: Request) -> dict:
    user = require_user(request)
    if not req.code.strip():
        raise HTTPException(status_code=422,
                            detail="Share karne ke liye code khaali hai.")
    language = _norm_language(req.language, req.code)
    title = req.title.strip() or "Untitled snippet"
    with db.connect() as conn:
        for _ in range(5):
            share_id = secrets.token_urlsafe(18)
            try:
                conn.execute(
                    "INSERT INTO core_shares "
                    "(id, user_id, code, language, title) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (share_id, user["id"], req.code, language, title))
                break
            except sqlite3.IntegrityError:
                continue
        else:
            raise HTTPException(status_code=500,
                                detail="Share link nahi ban paya, "
                                       "dobara try karo.")
    return {"id": share_id, "url_path": f"#/share/{share_id}",
            "embed_path": f"/embed/share/{share_id}"}


def _get_share(share_id: str) -> sqlite3.Row | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", share_id or ""):
        return None
    with db.connect() as conn:
        return conn.execute(
            "SELECT id, code, language, title, created_at "
            "FROM core_shares WHERE id = ?", (share_id,)).fetchone()


@router.get("/api/core/share/{share_id}")
def core_share_get(share_id: str) -> dict:
    row = _get_share(share_id)
    if row is None:
        raise HTTPException(status_code=404,
                            detail="Ye share link nahi mila — link "
                                   "galat ho sakta hai ya hata diya "
                                   "gaya hai.")
    return {"share": {"code": row["code"], "language": row["language"],
                      "title": row["title"],
                      "created_at": row["created_at"]}}


@router.get("/embed/share/{share_id}", response_class=HTMLResponse)
def core_share_embed(share_id: str) -> HTMLResponse:
    row = _get_share(share_id)
    if row is None:
        return HTMLResponse(
            "<!DOCTYPE html><html><head><meta charset='utf-8'>"
            "<title>Not found</title></head><body style='font-family:"
            "system-ui;padding:24px'><h1>Share not found</h1>"
            "<p>Ye link galat hai ya hata diya gaya hai.</p>"
            "</body></html>", status_code=404)
    title = html.escape(row["title"])
    language = html.escape(row["language"])
    code = html.escape(row["code"])
    link = html.escape(f"/#/share/{row['id']}", quote=True)
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} — CodeArena</title>
<style>
 body{{margin:0;font-family:system-ui,-apple-system,sans-serif;
 background:#0f172a;color:#e2e8f0}}
 .wrap{{max-width:900px;margin:0 auto;padding:20px}}
 h1{{font-size:18px;margin:0 0 4px}}
 .meta{{color:#94a3b8;font-size:13px;margin-bottom:14px}}
 pre{{background:#1e293b;border:1px solid #334155;border-radius:10px;
 padding:16px;overflow:auto;font-size:13.5px;line-height:1.55;
 white-space:pre}}
 a.btn{{display:inline-block;background:#2563eb;color:#fff;
 text-decoration:none;padding:9px 16px;border-radius:8px;
 font-size:14px;font-weight:600}}
 .note{{color:#94a3b8;font-size:13px;margin-top:12px}}
</style></head><body><div class="wrap">
<h1>{title}</h1>
<div class="meta">{language} · shared via CodeArena</div>
<pre><code>{code}</code></pre>
<a class="btn" href="{link}">Open in CodeArena</a>
<p class="note">Ye embed sirf code dikhata hai. Code chalane ke liye
CodeArena me kholo — wahan login ke baad run hoga.</p>
</div></body></html>"""
    return HTMLResponse(page)


# --------------------------------------------------------------------------
# GitHub import (blob -> raw; SSRF-guarded to two hosts only)
# --------------------------------------------------------------------------

_GITHUB_HOSTS = {"github.com", "www.github.com"}
_RAW_HOST = "raw.githubusercontent.com"


class _GuardedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        host = urllib.parse.urlparse(newurl).hostname or ""
        if host not in _GITHUB_HOSTS and host != _RAW_HOST:
            raise urllib.error.URLError(
                f"Redirect to disallowed host: {host}")
        return super().redirect_request(req, fp, code, msg, headers,
                                        newurl)


def _fetch_github(raw_url: str) -> bytes:
    """Fetch a raw GitHub file (size-capped). Separate function so
    tests can monkeypatch it — no network in tests."""
    opener = urllib.request.build_opener(_GuardedRedirect)
    request = urllib.request.Request(
        raw_url, headers={"User-Agent": "CodeArena/11",
                          "Accept": "text/plain"})
    with opener.open(request, timeout=8) as response:
        return response.read(GITHUB_CAP_BYTES + 1)


def _github_raw_url(url: str) -> tuple[str, str]:
    """Validate + convert to (raw_url, filename). 422 on anything
    that is not a github.com blob or raw.githubusercontent.com URL."""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme != "https" or parsed.username or parsed.password \
            or (parsed.port and parsed.port != 443):
        raise HTTPException(
            status_code=422,
            detail="Sirf https://github.com/.../blob/... ya "
                   "https://raw.githubusercontent.com/... wala link "
                   "chalega.")
    host = (parsed.hostname or "").lower()
    parts = [p for p in parsed.path.split("/") if p != ""]
    if host == _RAW_HOST:
        if len(parts) < 4:
            raise HTTPException(status_code=422,
                                detail="Raw GitHub link adhoora lag "
                                       "raha hai.")
        filename = urllib.parse.unquote(parts[-1])
        return url.strip(), filename
    if host in _GITHUB_HOSTS:
        # /owner/repo/blob/branch/path/to/file
        if len(parts) < 5 or parts[2] != "blob":
            raise HTTPException(
                status_code=422,
                detail="GitHub par kisi file ka page kholo aur uska "
                       "link do — link me /blob/ hona chahiye, jaise "
                       "github.com/user/repo/blob/main/solution.py")
        owner, repo, branch = parts[0], parts[1], parts[3]
        path = "/".join(parts[4:])
        raw = (f"https://{_RAW_HOST}/{owner}/{repo}/{branch}/{path}")
        return raw, urllib.parse.unquote(parts[-1])
    raise HTTPException(
        status_code=422,
        detail="Sirf github.com ke file link import hote hain — ye "
               "link kisi aur site ka hai.")


@router.post("/api/core/github/import")
def core_github_import(req: GithubImportRequest,
                       request: Request) -> dict:
    require_user(request)
    raw_url, filename = _github_raw_url(req.url)
    try:
        data = _fetch_github(raw_url)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise HTTPException(
                status_code=404,
                detail="GitHub par ye file nahi mili — link ya branch "
                       "check karo (private repo import nahi hota).") \
                from exc
        raise HTTPException(status_code=502,
                            detail=f"GitHub se file nahi aayi "
                                   f"(HTTP {exc.code}).") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise HTTPException(status_code=502,
                            detail="GitHub tak pahunch nahi paye — "
                                   "thodi der me dobara try karo.") \
            from exc
    if len(data) > GITHUB_CAP_BYTES:
        raise HTTPException(status_code=422,
                            detail="File 100 KB se badi hai — import "
                                   "nahi hogi.")
    if b"\x00" in data:
        raise HTTPException(status_code=422,
                            detail="Ye binary file lagti hai, code "
                                   "nahi — text/code file ka link do.")
    code = data.decode("utf-8", "replace")
    ext = Path(filename).suffix.lower()
    return {"filename": filename, "code": code,
            "language_guess": _EXT_LANG.get(ext, "text")}


# --------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------

@router.post("/api/core/export")
def core_export(req: ExportRequest, request: Request) -> dict:
    require_user(request)
    language = _norm_language(req.language, req.code)
    ext = _LANG_EXT.get(language, ".txt")
    raw_name = (req.filename or "").strip().replace("\\", "/")
    stem = Path(raw_name).name if raw_name else ""
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("._-")
    if stem:
        # Drop a known code extension; the right one is re-added.
        for known in set(_LANG_EXT.values()) | {".txt", ".md"}:
            if stem.lower().endswith(known):
                stem = stem[: -len(known)]
                break
    if not stem:
        stem = "Main" if language == "java" else "solution"
    return {"filename": f"{stem}{ext}", "content": req.code}


# --------------------------------------------------------------------------
# Code movie: self-contained animated HTML replay of the trace.
# No external resources; code/title escaped; steps JSON embedded with
# '<' unicode-escaped so user code can never break out of the script.
# --------------------------------------------------------------------------

@router.post("/api/core/movie")
def core_movie(req: MovieRequest, request: Request) -> dict:
    user = require_user(request)
    _require_python(req.language, "Code movie")
    result = _run_traced(request, user, req.code, req.stdin)
    title = req.title.strip() or "Code Movie"
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") \
        or "code-movie"
    steps_json = json.dumps(result.get("steps", [])) \
        .replace("<", "\\u003c").replace(">", "\\u003e") \
        .replace("&", "\\u0026")
    code_lines = req.code.splitlines() or [""]
    lines_html = "\n".join(
        f'<div class="ln" id="ln{i}"><span class="no">{i}</span>'
        f'<span class="src">{html.escape(line) or " "}</span></div>'
        for i, line in enumerate(code_lines, start=1))
    error = result.get("error")
    error_html = ""
    if error:
        error_html = (f'<p class="err">{html.escape(str(error.get("type")))}'
                      f': {html.escape(str(error.get("message")))}</p>')
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} — CodeArena Code Movie</title>
<style>
 body{{margin:0;font-family:system-ui,-apple-system,sans-serif;
 background:#0f172a;color:#e2e8f0}}
 .wrap{{max-width:920px;margin:0 auto;padding:20px}}
 h1{{font-size:20px;margin:0 0 14px}}
 .code{{background:#1e293b;border:1px solid #334155;border-radius:10px;
 padding:12px 0;font-family:ui-monospace,Menlo,Consolas,monospace;
 font-size:13.5px;line-height:1.6;overflow:auto}}
 .ln{{display:flex;padding:0 14px;white-space:pre}}
 .ln .no{{width:34px;flex:none;color:#64748b;text-align:right;
 margin-right:14px;user-select:none}}
 .ln.active{{background:#1d4ed8;color:#fff}}
 .ln.active .no{{color:#bfdbfe}}
 .bar{{display:flex;gap:8px;align-items:center;margin:14px 0;
 flex-wrap:wrap}}
 button{{background:#2563eb;color:#fff;border:0;border-radius:8px;
 padding:8px 14px;font-size:14px;cursor:pointer}}
 button.ghost{{background:#334155}}
 input[type=range]{{flex:1;min-width:140px}}
 .panels{{display:grid;grid-template-columns:1fr 1fr;gap:14px}}
 @media(max-width:640px){{.panels{{grid-template-columns:1fr}}}}
 .panel{{background:#1e293b;border:1px solid #334155;border-radius:10px;
 padding:14px;min-height:90px}}
 .panel h2{{font-size:13px;text-transform:uppercase;letter-spacing:.06em;
 color:#94a3b8;margin:0 0 10px}}
 table{{border-collapse:collapse;font-family:ui-monospace,monospace;
 font-size:13px}}
 td{{padding:2px 14px 2px 0;vertical-align:top}}
 td.k{{color:#93c5fd}}
 pre.out{{margin:0;white-space:pre-wrap;font-size:13.5px}}
 .err{{color:#fca5a5}}
 .meta{{color:#94a3b8;font-size:13px}}
</style></head><body><div class="wrap">
<h1>{html.escape(title)}</h1>
<div class="code">{lines_html}</div>
{error_html}
<div class="bar">
 <button id="play">▶ Play</button>
 <button class="ghost" id="prev">← Prev</button>
 <button class="ghost" id="next">Next →</button>
 <input type="range" id="seek" min="0" value="0">
 <span class="meta" id="pos"></span>
</div>
<div class="panels">
 <div class="panel"><h2>Variables</h2><div id="vars"></div></div>
 <div class="panel"><h2>Output so far</h2><pre class="out" id="out"></pre></div>
</div>
<p class="meta">Made with CodeArena — trace replay, koi internet nahi chahiye.</p>
</div>
<script>
var STEPS = {steps_json};
var idx = 0, timer = null;
var seek = document.getElementById('seek');
seek.max = Math.max(0, STEPS.length - 1);
function esc(s){{return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;');}}
function show(i){{
  if (!STEPS.length) return;
  idx = Math.max(0, Math.min(STEPS.length - 1, i));
  var st = STEPS[idx];
  var act = document.querySelectorAll('.ln.active');
  for (var a = 0; a < act.length; a++) act[a].classList.remove('active');
  var el = document.getElementById('ln' + st.line);
  if (el) {{ el.classList.add('active'); el.scrollIntoView({{block:'nearest'}}); }}
  var rows = '';
  var locals = st.locals || {{}};
  for (var k in locals) {{
    rows += '<tr><td class="k">' + esc(k) + '</td><td>' +
            esc(locals[k].repr) + '</td></tr>';
  }}
  document.getElementById('vars').innerHTML =
    rows ? '<table>' + rows + '</table>' : '<span class="meta">—</span>';
  document.getElementById('out').textContent = st.stdout_so_far || '';
  document.getElementById('pos').textContent =
    'Step ' + (idx + 1) + ' / ' + STEPS.length + ' · line ' + st.line;
  seek.value = idx;
}}
function stop(){{ if (timer) {{ clearInterval(timer); timer = null;
  document.getElementById('play').textContent = '▶ Play'; }} }}
document.getElementById('play').onclick = function(){{
  if (timer) {{ stop(); return; }}
  if (idx >= STEPS.length - 1) show(0);
  this.textContent = '⏸ Pause';
  timer = setInterval(function(){{
    if (idx >= STEPS.length - 1) {{ stop(); return; }}
    show(idx + 1);
  }}, 700);
}};
document.getElementById('prev').onclick = function(){{ stop(); show(idx - 1); }};
document.getElementById('next').onclick = function(){{ stop(); show(idx + 1); }};
seek.oninput = function(){{ stop(); show(parseInt(this.value, 10)); }};
show(0);
</script></body></html>"""
    return {"filename": f"{slug}-movie.html", "html": page}


# --------------------------------------------------------------------------
# Inspect: trace + per-step structures + stack/heap view.
# Linked-list/tree/graph detection is an honest heuristic over the
# traced type/repr/value and carries a confidence label.
# --------------------------------------------------------------------------

_BUILTIN_TYPES = {"int", "float", "bool", "str", "list", "dict", "set",
                  "frozenset", "tuple", "NoneType", "bytes", "complex"}
_GRAPH_NAME_HINT = re.compile(r"(graph|adj|edges)", re.I)
_NODE_NAME_HINT = re.compile(r"(node|linked|listnode)", re.I)
_TREE_NAME_HINT = re.compile(r"(tree|treenode|bst|root)", re.I)


def _structure_for(var: str, info: dict) -> dict | None:
    typ = str(info.get("type", ""))
    repr_text = str(info.get("repr", ""))
    value = info.get("value")

    if typ in ("list", "tuple"):
        items = value if isinstance(value, list) else []
        return {"var": var, "kind": "list", "confidence": "high",
                "render": {"items": items, "length": len(items),
                           "repr": repr_text}}
    if typ in ("set", "frozenset"):
        items = value if isinstance(value, list) else []
        return {"var": var, "kind": "set", "confidence": "high",
                "render": {"items": items, "length": len(items),
                           "repr": repr_text}}
    if typ == "dict":
        entries = ([[k, v] for k, v in value.items()]
                   if isinstance(value, dict) else [])
        looks_adjacency = bool(entries) and all(
            isinstance(v, list) for _k, v in entries)
        if looks_adjacency and _GRAPH_NAME_HINT.search(var):
            return {"var": var, "kind": "graph", "confidence": "medium",
                    "note": "Naam aur adjacency-list jaisi shape se "
                            "graph ka andaza hai.",
                    "render": {"adjacency": entries,
                               "nodes": [k for k, _v in entries],
                               "repr": repr_text}}
        return {"var": var, "kind": "dict", "confidence": "high",
                "render": {"entries": entries, "length": len(entries),
                           "repr": repr_text}}
    if typ == "str":
        text = value if isinstance(value, str) else repr_text
        return {"var": var, "kind": "string", "confidence": "high",
                "render": {"text": text[:200], "length": len(text),
                           "repr": repr_text}}
    if typ not in _BUILTIN_TYPES:
        # Custom object: linked list / tree heuristics over repr.
        if "->" in repr_text:
            chain = [p.strip() for p in repr_text.split("->")
                     if p.strip()]
            return {"var": var, "kind": "linked-list",
                    "confidence": "medium",
                    "note": "repr me '->' chain dikhi, isliye linked "
                            "list ka andaza hai.",
                    "render": {"nodes": chain[:30], "repr": repr_text}}
        vals = re.findall(r"(?:val|value|data)\s*=\s*([^,)]+)",
                          repr_text)
        has_next = bool(re.search(r"\bnext\s*=", repr_text))
        has_children = bool(re.search(r"\b(left|right)\s*=", repr_text))
        if has_children or (_TREE_NAME_HINT.search(typ)
                            and len(vals) >= 1):
            return {"var": var, "kind": "tree",
                    "confidence": "medium" if has_children else "low",
                    "note": "left/right ya tree-jaisi type se andaza "
                            "hai — pakka structure code par nirbhar "
                            "hai.",
                    "render": {"values": vals[:30], "repr": repr_text}}
        if has_next or _NODE_NAME_HINT.search(typ):
            return {"var": var, "kind": "linked-list",
                    "confidence": "medium" if has_next else "low",
                    "note": "next pointer ya Node-jaisi type se linked "
                            "list ka andaza hai.",
                    "render": {"nodes": vals[:30] or [repr_text],
                               "repr": repr_text}}
    return None


def _inspect_step(step: dict) -> dict:
    locals_map = step.get("locals") or {}
    structures = []
    for var, info in locals_map.items():
        found = _structure_for(var, info)
        if found:
            structures.append(found)
    # Heap: container/custom locals; refs = vars sharing the same repr
    # (aliasing heuristic — same repr, likely same object).
    heap = []
    repr_groups: dict[str, list[str]] = {}
    for var, info in locals_map.items():
        if str(info.get("type")) not in (
                "int", "float", "bool", "NoneType", "complex"):
            repr_groups.setdefault(str(info.get("repr", "")), []) \
                .append(var)
    counter = 0
    for var, info in locals_map.items():
        typ = str(info.get("type", ""))
        if typ in ("int", "float", "bool", "NoneType", "complex"):
            continue
        counter += 1
        heap.append({
            "id": f"obj-{counter}", "var": var, "type": typ,
            "repr": str(info.get("repr", "")),
            "refs": repr_groups.get(str(info.get("repr", "")), [var]),
        })
    stack_names = step.get("stack") or [step.get("func") or "<module>"]
    stack = [{"func": name,
              "vars": list(locals_map.keys())
              if i == len(stack_names) - 1 else []}
             for i, name in enumerate(stack_names)]
    return {**step, "structures": structures,
            "memory": {"stack": stack, "heap": heap}}


@router.post("/api/core/inspect")
def core_inspect(req: InspectRequest, request: Request) -> dict:
    user = require_user(request)
    _require_python(req.language, "Structure inspector")
    result = _run_traced(request, user, req.code, req.stdin)
    steps = [_inspect_step(s) for s in result.get("steps", [])]
    return {**result, "steps": steps, "language": "python",
            "changes": _compute_changes(result.get("steps", [])),
            "note": "Linked-list/tree/graph pehchan repr/type par "
                    "andaza (heuristic) hai — har structure ke saath "
                    "confidence diya hai."}
