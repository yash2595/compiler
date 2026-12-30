"""CodeArena v14 studio2 layer: test-strength + runtime insight tools.

Contract (frontend builds against exactly this):
  POST /api/studio2/mutation      {code, language,
                                   tests:[{stdin, expected}]}
      -> {score_pct, killed, total, mutants:[{id, line, kind,
          description, status:"killed"|"survived", detail}],
          original_passed, note, error}
          Python only (AST mutations). Only the caller's own visible
          tests are ever run — hidden tests are never touched.
  POST /api/studio2/heatmap       {code, language}
      -> {sizes, types, cells:[{size, type, ms, status, detail}],
          slowest:{size,type,ms}|None, note, error}
          Generated inputs: first line n, second line n numbers.
          Python / JavaScript / C / C++.
  POST /api/studio2/semantic-diff {code_a, code_b, language}
      -> {a:{...features}, b:{...features},
          differences:[hinglish strings], verdict, note, error}
          Pure static analysis, nothing executes.
  POST /api/studio2/complexity    {code, language}
      -> {language, time_complexity, space_complexity,
          level:"good"|"warn"|"bad", reasons:[hinglish strings],
          features:{...}, note, error}
          Live Complexity Meter backend: fast static estimate only.
  POST /api/studio2/autotests     {code, language}
      -> {tests:[{name, stdin, output, status, ms}],
          counterexamples:[{name, stdin, output, status, ms, reason}],
          note, error}
          Edge inputs are generated and actually run; crashes /
          timeouts / empty-or-nan output come back as counterexamples.

Keyboard heatmap is frontend-local by design — there is deliberately
no endpoint for it here.

Everything requires login. Endpoints that execute code (mutation,
heatmap, autotests) go through the shared judge rate limiter and run
through the judge sandbox (scrubbed env, rlimits, own process group,
capped output) via judge._prepare/prepared.run — the same machinery
behind judge.run_custom, prepared once so compiled languages are not
recompiled per cell/test. Semantic-diff and complexity never execute.
Where a result is an estimate or a format guess, ``note`` says so.
"""

from __future__ import annotations

import ast
import copy
import random
import re
import sqlite3
import time
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from . import analyzer as analyzer_mod
from . import auth as auth_mod
from . import db
from . import judge as judge_engine
from . import security as security_mod

router = APIRouter()

CODE_CAP = 100_000
OUTPUT_CHAR_CAP = 2_000

# Mutation: at most 12 mutants x at most 6 visible tests, 1s per run,
# 30s wall-clock cap for the whole request (survived mutants are the
# expensive ones — they run every test the original passed).
MUTATION_MAX_MUTANTS = 12
MUTATION_MAX_TESTS = 6
MUTATION_RUN_TIMEOUT = 1.0
MUTATION_DEADLINE_SECONDS = 30.0

# Heatmap: 4 sizes x 5 types = 20 cells, 2s per cell, 25s total cap.
HEATMAP_SIZES = [10, 100, 1000, 5000]
HEATMAP_TYPES = ["sorted", "reverse", "random", "duplicates",
                 "negative_mix"]
HEATMAP_CELL_TIMEOUT = 2.0
HEATMAP_DEADLINE_SECONDS = 25.0
HEATMAP_LANGUAGES = ("python", "javascript", "cpp", "c")

AUTOTEST_RUN_TIMEOUT = 2.0
AUTOTEST_DEADLINE_SECONDS = 25.0

_LANG_ALIASES = {
    "python": "python", "python3": "python", "py": "python",
    "javascript": "javascript", "js": "javascript", "node": "javascript",
    "cpp": "cpp", "c++": "cpp", "cxx": "cpp",
    "c": "c", "java": "java",
}


def _norm_language(language: str) -> str | None:
    return _LANG_ALIASES.get((language or "").strip().lower())


# --------------------------------------------------------------------------
# Auth (same pattern as app/lab.py — no circular import from main)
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


@contextmanager
def _judge_slot(request: Request, user: sqlite3.Row):
    try:
        with security_mod.judge_slot(request, user):
            yield
    except security_mod.RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=exc.message) from exc


# --------------------------------------------------------------------------
# Request models
# --------------------------------------------------------------------------

class CodeLanguageRequest(BaseModel):
    code: str = Field(default="", max_length=CODE_CAP)
    language: str = Field(default="python", max_length=32)


class MutationTestIn(BaseModel):
    stdin: str = Field(default="", max_length=10_000)
    expected: str = Field(default="", max_length=10_000)


class MutationRequest(BaseModel):
    code: str = Field(default="", max_length=CODE_CAP)
    language: str = Field(default="python", max_length=32)
    tests: list[MutationTestIn] = Field(default_factory=list,
                                        max_length=MUTATION_MAX_TESTS)


class SemanticDiffRequest(BaseModel):
    code_a: str = Field(default="", max_length=CODE_CAP)
    code_b: str = Field(default="", max_length=CODE_CAP)
    language: str = Field(default="python", max_length=32)


# --------------------------------------------------------------------------
# Shared execution helper (judge sandbox, prepared once per request)
# --------------------------------------------------------------------------

def _prepare(language_key: str, code: str):
    """(prepared, error_message). prepared is None on compile error /
    unavailable toolchain; caller must close() a live prepared."""
    prepared, error = judge_engine._prepare(language_key, code)
    if error is not None:
        message = (error.message or error.stderr or error.status).strip()
        return None, message[:OUTPUT_CHAR_CAP]
    return prepared, None


def _short(text: str, cap: int = 120) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= cap else text[:cap] + "…"


# ==========================================================================
# 1. Mutation testing (Python AST)
# ==========================================================================

_BINOP_SWAP = {ast.Add: ast.Sub, ast.Sub: ast.Add,
               ast.Mult: ast.Div, ast.Div: ast.Mult,
               ast.FloorDiv: ast.Div}
_COMPARE_SWAP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt,
                 ast.Gt: ast.GtE, ast.GtE: ast.Gt,
                 ast.Eq: ast.NotEq, ast.NotEq: ast.Eq}
_OP_SYMBOL = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/",
              ast.FloorDiv: "//", ast.Lt: "<", ast.LtE: "<=",
              ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==",
              ast.NotEq: "!=", ast.And: "and", ast.Or: "or"}


def _mutation_sites(tree: ast.Module) -> list[dict]:
    """Every single-change mutation site, in AST walk order. Each site
    remembers its walk index so the same node can be found again in a
    deep-copied tree (deepcopy preserves walk order)."""
    sites: list[dict] = []
    for index, node in enumerate(ast.walk(tree)):
        line = getattr(node, "lineno", 0) or 0
        col = getattr(node, "col_offset", 0) or 0
        if isinstance(node, ast.BinOp) and type(node.op) in _BINOP_SWAP:
            new_op = _BINOP_SWAP[type(node.op)]
            sites.append({
                "index": index, "line": line, "col": col, "kind": "binop",
                "description": (f"Line {line}: '{_OP_SYMBOL[type(node.op)]}'"
                                f" ko '{_OP_SYMBOL[new_op]}' se badla"),
                "action": ("op", new_op)})
        elif isinstance(node, ast.AugAssign) \
                and type(node.op) in _BINOP_SWAP:
            new_op = _BINOP_SWAP[type(node.op)]
            sites.append({
                "index": index, "line": line, "col": col,
                "kind": "augassign",
                "description": (f"Line {line}: '{_OP_SYMBOL[type(node.op)]}='"
                                f" ko '{_OP_SYMBOL[new_op]}=' se badla"),
                "action": ("op", new_op)})
        elif isinstance(node, ast.BoolOp):
            new_op = ast.Or if isinstance(node.op, ast.And) else ast.And
            sites.append({
                "index": index, "line": line, "col": col, "kind": "boolop",
                "description": (f"Line {line}: "
                                f"'{_OP_SYMBOL[type(node.op)]}' ko "
                                f"'{_OP_SYMBOL[new_op]}' se badla"),
                "action": ("op", new_op)})
        elif isinstance(node, ast.Compare):
            for op_index, op in enumerate(node.ops):
                if type(op) in _COMPARE_SWAP:
                    new_op = _COMPARE_SWAP[type(op)]
                    sites.append({
                        "index": index, "line": line, "col": col,
                        "kind": "compare",
                        "description": (f"Line {line}: "
                                        f"'{_OP_SYMBOL[type(op)]}' ko "
                                        f"'{_OP_SYMBOL[new_op]}' se badla"),
                        "action": ("compare_op", op_index, new_op)})
        elif isinstance(node, ast.Constant) \
                and isinstance(node.value, int) \
                and not isinstance(node.value, bool):
            for delta in (1, -1):
                sites.append({
                    "index": index, "line": line, "col": col,
                    "kind": "constant",
                    "description": (f"Line {line}: constant "
                                    f"{node.value} ko "
                                    f"{node.value + delta} kiya"),
                    "action": ("constant", node.value + delta)})
    return sites


def _select_sites(sites: list[dict], cap: int) -> list[dict]:
    """Up to ``cap`` sites, round-robin across kinds so one kind (say,
    constants) cannot crowd out the rest, then back in source order."""
    by_kind: dict[str, list[dict]] = {}
    for site in sites:
        by_kind.setdefault(site["kind"], []).append(site)
    selected: list[dict] = []
    round_no = 0
    while len(selected) < cap:
        progressed = False
        for kind_sites in by_kind.values():
            if round_no < len(kind_sites) and len(selected) < cap:
                selected.append(kind_sites[round_no])
                progressed = True
        if not progressed:
            break
        round_no += 1
    selected.sort(key=lambda s: (s["line"], s["col"], s["kind"],
                                 s["description"]))
    return selected


def _apply_mutation(tree: ast.Module, site: dict) -> str:
    mutant_tree = copy.deepcopy(tree)
    node = list(ast.walk(mutant_tree))[site["index"]]
    action = site["action"]
    if action[0] == "op":
        node.op = action[1]()
    elif action[0] == "compare_op":
        node.ops[action[1]] = action[2]()
    elif action[0] == "constant":
        node.value = action[1]
    ast.fix_missing_locations(mutant_tree)
    return ast.unparse(mutant_tree)


def _mutation_error(error: str, note: str,
                    original_passed: int = 0) -> dict:
    return {"score_pct": 0.0, "killed": 0, "total": 0, "mutants": [],
            "original_passed": original_passed, "note": note,
            "error": error}


@router.post("/api/studio2/mutation")
def mutation(req: MutationRequest, request: Request) -> dict:
    user = require_user(request)
    note = ("Sirf tumhare diye hue visible tests chale hain — hidden "
            "tests kabhi use nahi hote. Max 12 mutants, har kind "
            "(operator / compare / constant / and-or / +=) se "
            "baari-baari chune gaye. Survived mutant matlab tumhare "
            "tests us change ko pakad nahi paye — waisa test case "
            "add karo jo use pakde.")
    language = _norm_language(req.language)
    if language is None:
        return _mutation_error(
            f"Unknown language: {req.language}", note)
    if language != "python":
        return _mutation_error(
            "Mutation testing abhi sirf Python ke liye hai (AST par "
            f"chalta hai) — {language} ke liye ye tool available "
            "nahi hai.", note)
    if not req.code.strip():
        return _mutation_error("Code khaali hai — pehle code likho.", note)
    if not req.tests:
        return _mutation_error(
            "Kam se kam ek visible test (stdin + expected output) "
            "chahiye, warna mutant kill hua ya nahi, pata hi nahi "
            "chalega.", note)
    try:
        tree = ast.parse(req.code)
    except SyntaxError as exc:
        return _mutation_error(
            f"Syntax error line {exc.lineno}: {exc.msg} — pehle code "
            "fix karo, phir mutation chalao.", note)
    sites = _select_sites(_mutation_sites(tree), MUTATION_MAX_MUTANTS)
    if not sites:
        return _mutation_error(
            "Code me mutate karne layak kuch mila hi nahi (koi "
            "operator / comparison / constant / and-or nahi hai).",
            note)

    with _judge_slot(request, user):
        deadline = time.monotonic() + MUTATION_DEADLINE_SECONDS
        # 1) Original code on the visible tests first.
        prepared, error = _prepare("python", req.code)
        if prepared is None:
            return _mutation_error(error or "Code run nahi ho paya.", note)
        passed_idx: list[int] = []
        try:
            for i, test in enumerate(req.tests):
                run = prepared.run(test.stdin,
                                   time_limit=MUTATION_RUN_TIMEOUT)
                if run.status == "ok" and judge_engine.normalize(
                        run.stdout) == judge_engine.normalize(test.expected):
                    passed_idx.append(i)
        finally:
            prepared.close()
        if not passed_idx:
            return _mutation_error(
                "Original code tumhare diye tests me se ek bhi pass "
                "nahi kar raha — pehle original ko pass karo, tabhi "
                "mutant killed/survived ka matlab banta hai.", note,
                original_passed=0)

        # 2) Each mutant, only on the tests the original passed.
        mutants: list[dict] = []
        killed = 0
        truncated = False
        for number, site in enumerate(sites, start=1):
            if time.monotonic() > deadline:
                truncated = True
                break
            mutant_code = _apply_mutation(tree, site)
            status = "survived"
            detail = ("Original ke pass kiye saare tests par same "
                      "output aaya — ye change tumhare tests se "
                      "bach gaya.")
            m_prepared, m_error = _prepare("python", mutant_code)
            if m_prepared is None:
                status = "killed"
                detail = f"Mutant run hi nahi ho paya: {_short(m_error or '')}"
            else:
                try:
                    for i in passed_idx:
                        test = req.tests[i]
                        run = m_prepared.run(
                            test.stdin, time_limit=MUTATION_RUN_TIMEOUT)
                        if run.status == "tle":
                            status = "killed"
                            detail = (f"Test {i + 1} par mutant timeout "
                                      "ho gaya, original pass karta tha.")
                            break
                        if run.status != "ok":
                            last = (run.stderr.strip().splitlines()
                                    or ["crash"])[-1]
                            status = "killed"
                            detail = (f"Test {i + 1} par mutant crash "
                                      f"hua: {_short(last)}")
                            break
                        if judge_engine.normalize(run.stdout) != \
                                judge_engine.normalize(test.expected):
                            status = "killed"
                            detail = (f"Test {i + 1} par output badal "
                                      f"gaya: expected "
                                      f"'{_short(test.expected, 60)}', "
                                      f"mila '{_short(run.stdout, 60)}'.")
                            break
                finally:
                    m_prepared.close()
            if status == "killed":
                killed += 1
            mutants.append({
                "id": f"M{number}", "line": site["line"],
                "kind": site["kind"],
                "description": site["description"],
                "status": status, "detail": detail})

    total = len(mutants)
    if truncated:
        note += (f" Time cap ki wajah se {total} mutants hi chal paye, "
                 f"baaki {len(sites) - total} skip ho gaye.")
    return {
        "score_pct": round(killed * 100.0 / total, 1) if total else 0.0,
        "killed": killed, "total": total, "mutants": mutants,
        "original_passed": len(passed_idx), "note": note, "error": None}


# ==========================================================================
# 2. Runtime heatmap (input size x input type)
# ==========================================================================

def _heatmap_numbers(size: int, kind: str) -> list[int]:
    if kind == "sorted":
        return list(range(1, size + 1))
    if kind == "reverse":
        return list(range(size, 0, -1))
    rng = random.Random(42 + size)  # deterministic cells, same every run
    if kind == "random":
        return [rng.randint(0, 10 * size) for _ in range(size)]
    if kind == "duplicates":
        return [rng.choice([1, 7, 7, 7, 42, 42, 99])
                for _ in range(size)]
    # negative_mix: alternating sign, growing magnitude
    return [(-1) ** i * (i + 1) for i in range(size)]


@router.post("/api/studio2/heatmap")
def heatmap(req: CodeLanguageRequest, request: Request) -> dict:
    user = require_user(request)
    note = ("Input format: pehli line n, dusri line n numbers "
            "(space-separated). Agar tumhara code koi aur format "
            "padhta hai to cells error/timeout dikha sakte hain — "
            "wo format mismatch hai, speed ka faisla nahi. Har cell "
            "2s timeout; ek type chhote size par timeout ho jaye to "
            "usse bade size usi type ke liye run skip karke timeout "
            "mark hote hain (detail me likha hai). Random/duplicates "
            "inputs fixed seed se bante hain, har run same.")
    base = {"sizes": HEATMAP_SIZES, "types": HEATMAP_TYPES,
            "cells": [], "slowest": None, "note": note, "error": None}
    language = _norm_language(req.language)
    if language is None:
        return {**base, "error": f"Unknown language: {req.language}"}
    if language not in HEATMAP_LANGUAGES:
        return {**base, "error": (
            "Runtime heatmap abhi Python / JavaScript / C / C++ ke "
            f"liye hai — {language} ke liye available nahi hai.")}
    if not req.code.strip():
        return {**base, "error": "Code khaali hai — pehle code likho."}

    cells: list[dict] = []
    with _judge_slot(request, user):
        deadline = time.monotonic() + HEATMAP_DEADLINE_SECONDS
        prepared, error = _prepare(language, req.code)
        if prepared is None:
            for size in HEATMAP_SIZES:
                for kind in HEATMAP_TYPES:
                    cells.append({"size": size, "type": kind, "ms": 0,
                                  "status": "error",
                                  "detail": _short(error or "", 200)})
            return {**base, "cells": cells,
                    "error": error or "Code run nahi ho paya."}
        timed_out_types: set[str] = set()
        try:
            for size in HEATMAP_SIZES:
                for kind in HEATMAP_TYPES:
                    if kind in timed_out_types:
                        cells.append({
                            "size": size, "type": kind,
                            "ms": int(HEATMAP_CELL_TIMEOUT * 1000),
                            "status": "timeout",
                            "detail": ("Chhote size par hi timeout ho "
                                       "gaya tha, isliye bada size run "
                                       "skip kiya (estimate).")})
                        continue
                    if time.monotonic() > deadline:
                        cells.append({
                            "size": size, "type": kind, "ms": 0,
                            "status": "error",
                            "detail": ("Total time cap khatam ho gaya, "
                                       "ye cell run nahi hua.")})
                        continue
                    numbers = _heatmap_numbers(size, kind)
                    stdin = (f"{size}\n"
                             + " ".join(map(str, numbers)) + "\n")
                    run = prepared.run(stdin,
                                       time_limit=HEATMAP_CELL_TIMEOUT)
                    if run.status == "ok":
                        status, detail = "ok", ""
                    elif run.status == "tle":
                        status = "timeout"
                        detail = (f"{HEATMAP_CELL_TIMEOUT:g}s me khatam "
                                  "nahi hua.")
                        timed_out_types.add(kind)
                    else:
                        status = "error"
                        last = (run.stderr.strip().splitlines()
                                or [run.message or "error"])[-1]
                        detail = _short(last, 200)
                    cells.append({"size": size, "type": kind,
                                  "ms": run.runtime_ms,
                                  "status": status, "detail": detail})
        finally:
            prepared.close()

    ok_cells = [c for c in cells if c["status"] == "ok"]
    slowest = None
    if ok_cells:
        worst = max(ok_cells, key=lambda c: c["ms"])
        slowest = {"size": worst["size"], "type": worst["type"],
                   "ms": worst["ms"]}
    return {**base, "cells": cells, "slowest": slowest}


# ==========================================================================
# 3 + 4. Static features (shared by semantic-diff and complexity meter)
# ==========================================================================

_COMPLEXITY_RANK = {"O(1)": 0, "O(log n)": 1, "O(n)": 2,
                    "O(n log n)": 3, "O(n^2)": 4, "O(n^2 log n)": 4.5,
                    "O(n^3)": 5, "O(2^n)": 7, "unknown": -1}


def _canonical_data_structures(labels: list[str]) -> list[str]:
    found: set[str] = set()
    for label in labels:
        low = label.lower()
        if "heap" in low:
            found.add("heap")
        elif "queue" in low or "deque" in low:
            found.add("queue")
        elif "stack" in low:
            found.add("stack")
        elif "dict" in low or "hash" in low or "counter" in low \
                or "defaultdict" in low or "map" in low:
            found.add("dict")
        elif "set" in low:
            found.add("set")
        elif "list" in low or "array" in low:
            found.add("list")
        elif "tuple" in low:
            found.add("tuple")
    return sorted(found)


def _features(code: str, language: str) -> dict:
    """Static feature snapshot of one solution. Reuses app/analyzer.py
    for complexity/loops/recursion/patterns; adds closed-form,
    two-pointer, hash-lookup and recursion-branching detection."""
    analysis = analyzer_mod.analyze(code, language)
    patterns = set(analysis.get("patterns") or [])
    structures = _canonical_data_structures(
        analysis.get("data_structures") or [])
    loop_depth = analysis.get("loop_nesting_depth") or 0
    loops = (analysis.get("metrics") or {}).get("loops") or 0
    recursion = bool(analysis.get("recursion"))

    math_ops = 0
    hash_lookup = bool({"dict", "set"} & set(structures))
    two_pointer = "two pointers" in patterns
    recursion_branching = 0
    if language == "python":
        try:
            tree = ast.parse(code)
        except SyntaxError:
            tree = None
        if tree is not None:
            names: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, (ast.BinOp, ast.AugAssign)):
                    math_ops += 1
                elif isinstance(node, ast.Name):
                    names.add(node.id)
                elif isinstance(node, ast.Compare) and any(
                        isinstance(op, (ast.In, ast.NotIn))
                        for op in node.ops):
                    hash_lookup = True
                elif isinstance(node, ast.Import):
                    if any(a.name.split(".")[0] == "heapq"
                           for a in node.names):
                        structures = sorted(set(structures) | {"heap"})
                elif isinstance(node, ast.ImportFrom) \
                        and (node.module or "").split(".")[0] == "heapq":
                    structures = sorted(set(structures) | {"heap"})
            if {"left", "right"} <= names or {"lo", "hi"} <= names \
                    or {"low", "high"} <= names:
                if "binary search" not in patterns:
                    two_pointer = True
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)):
                    calls = sum(
                        1 for sub in ast.walk(node)
                        if isinstance(sub, ast.Call)
                        and isinstance(sub.func, ast.Name)
                        and sub.func.id == node.name)
                    recursion_branching = max(recursion_branching, calls)
    else:
        math_ops = len(re.findall(r"[+\-*/%]", code))
        if re.search(r"\bleft\b", code) and re.search(r"\bright\b", code) \
                and "binary search" not in patterns:
            two_pointer = True
        if recursion:
            recursion_branching = 2 if analysis.get(
                "time_complexity") == "O(2^n)" else 1

    closed_form = (loop_depth == 0 and loops == 0 and not recursion
                   and math_ops > 0)
    return {
        "loop_depth": loop_depth,
        "loops": loops,
        "recursion": recursion,
        "recursive_functions": analysis.get("recursive_functions") or [],
        "recursion_branching": recursion_branching,
        "data_structures": structures,
        "closed_form": closed_form,
        "math_ops": math_ops,
        "sorting": "sorting" in patterns,
        "two_pointer": two_pointer,
        "hash_lookup": hash_lookup,
        "patterns": sorted(patterns),
        "time_complexity": analysis.get("time_complexity") or "unknown",
        "space_complexity": analysis.get("space_complexity") or "unknown",
        "lines": len([ln for ln in code.splitlines() if ln.strip()]),
        "syntax_error": analysis.get("syntax_error"),
    }


@router.post("/api/studio2/semantic-diff")
def semantic_diff(req: SemanticDiffRequest, request: Request) -> dict:
    require_user(request)
    note = ("Ye static analysis hai — code run nahi hua, isliye "
            "complexity ek estimate hai, proof nahi. Python par AST "
            "se pakka structure milta hai; baaki languages par "
            "heuristic estimate hai.")
    language = _norm_language(req.language)
    if language is None:
        return {"a": {}, "b": {}, "differences": [], "verdict": "",
                "note": note,
                "error": f"Unknown language: {req.language}"}
    if not req.code_a.strip() or not req.code_b.strip():
        return {"a": {}, "b": {}, "differences": [], "verdict": "",
                "note": note,
                "error": "Dono solutions (A aur B) ka code chahiye."}

    a = _features(req.code_a, language)
    b = _features(req.code_b, language)
    differences: list[str] = []

    if a["closed_form"] != b["closed_form"]:
        formula, other = ("A", "B") if a["closed_form"] else ("B", "A")
        differences.append(
            f"{formula} formula (closed-form) use karta hai, {other} "
            "loop/recursion se hisaab lagata hai — formula me n kitna "
            "bhi bada ho, kaam utna hi rehta hai.")
    if a["loop_depth"] != b["loop_depth"]:
        differences.append(
            f"Loop nesting: A ki depth {a['loop_depth']} hai, B ki "
            f"{b['loop_depth']} — depth badhne par kaam n ki power me "
            "badhta hai.")
    if a["recursion"] != b["recursion"]:
        rec, other = ("A", "B") if a["recursion"] else ("B", "A")
        differences.append(
            f"{rec} recursion use karta hai, {other} nahi — recursion "
            "me call stack ki space bhi lagti hai.")
    elif a["recursion"] and a["recursion_branching"] != \
            b["recursion_branching"]:
        differences.append(
            f"Dono recursive hain, lekin A ek call me "
            f"{a['recursion_branching']} baar khud ko bulata hai, B "
            f"{b['recursion_branching']} baar — zyada branching matlab "
            "call tree tez phailta hai.")
    if a["sorting"] != b["sorting"]:
        srt, other = ("A", "B") if a["sorting"] else ("B", "A")
        differences.append(
            f"{srt} pehle sort karta hai (O(n log n) cost), {other} "
            "bina sort ke kaam karta hai.")
    if a["two_pointer"] != b["two_pointer"]:
        tp, other = ("A", "B") if a["two_pointer"] else ("B", "A")
        differences.append(
            f"{tp} two-pointer pattern use karta hai, {other} nahi — "
            "two-pointer aksar ek loop level bacha deta hai.")
    if a["hash_lookup"] != b["hash_lookup"]:
        hsh, other = ("A", "B") if a["hash_lookup"] else ("B", "A")
        differences.append(
            f"{hsh} dict/set (hash) lookup use karta hai — average "
            f"O(1) me dhoondh leta hai, {other} ko shayad scan karna "
            "padta hai.")
    if a["data_structures"] != b["data_structures"]:
        differences.append(
            "Data structures: A me "
            f"{', '.join(a['data_structures']) or 'kuch khaas nahi'}, "
            "B me "
            f"{', '.join(b['data_structures']) or 'kuch khaas nahi'}.")
    if a["time_complexity"] != b["time_complexity"]:
        differences.append(
            f"Time complexity estimate: A {a['time_complexity']}, "
            f"B {b['time_complexity']}.")
    if a["space_complexity"] != b["space_complexity"]:
        differences.append(
            f"Space complexity estimate: A {a['space_complexity']}, "
            f"B {b['space_complexity']}.")
    if not differences:
        differences.append(
            "Dono ka approach lagbhag ek jaisa lag raha hai — "
            "structure me koi bada farak nahi mila.")

    rank_a = _COMPLEXITY_RANK.get(a["time_complexity"], -1)
    rank_b = _COMPLEXITY_RANK.get(b["time_complexity"], -1)
    if rank_a < 0 or rank_b < 0:
        verdict = ("Complexity ka pakka estimate nahi ban paya "
                   "(code parse nahi hua hoga) — upar ke farak dekho.")
    elif rank_a < rank_b:
        verdict = (f"A zyada efficient lag raha hai "
                   f"({a['time_complexity']} vs {b['time_complexity']}) "
                   "— bade input par A aage rahega.")
    elif rank_b < rank_a:
        verdict = (f"B zyada efficient lag raha hai "
                   f"({b['time_complexity']} vs {a['time_complexity']}) "
                   "— bade input par B aage rahega.")
    else:
        verdict = (f"Complexity barabar hai ({a['time_complexity']}) — "
                   "farak approach ka hai, speed class ka nahi.")
    return {"a": a, "b": b, "differences": differences,
            "verdict": verdict, "note": note, "error": None}


@router.post("/api/studio2/complexity")
def complexity(req: CodeLanguageRequest, request: Request) -> dict:
    require_user(request)
    note = ("Ye halka static estimate hai, code run nahi hua — asal "
            "runtime dekhna hai to heatmap chalao. Python par AST "
            "based hai, baaki languages par heuristic.")
    language = _norm_language(req.language)
    if language is None:
        return {"language": req.language, "time_complexity": "unknown",
                "space_complexity": "unknown", "level": "warn",
                "reasons": [], "features": {}, "note": note,
                "error": f"Unknown language: {req.language}"}
    if not req.code.strip():
        return {"language": language, "time_complexity": "unknown",
                "space_complexity": "unknown", "level": "warn",
                "reasons": [], "features": {}, "note": note,
                "error": "Code khaali hai — pehle code likho."}

    feats = _features(req.code, language)
    time_label = feats["time_complexity"]
    rank = _COMPLEXITY_RANK.get(time_label, -1)
    if rank < 0:
        level = "warn"
    elif rank <= 3:            # O(1) .. O(n log n)
        level = "good"
    elif rank <= 4.5:          # O(n^2), O(n^2 log n)
        level = "warn"
    else:                      # O(n^3)+, O(2^n)
        level = "bad"

    reasons: list[str] = []
    depth = feats["loop_depth"]
    if depth >= 3:
        reasons.append(
            f"Loop ke andar loop ke andar loop hai (depth {depth}) — "
            "n thoda sa badha to kaam bahut zyada badhega, TLE pakka "
            "hai bade input par.")
    elif depth == 2:
        reasons.append(
            "Loop ke andar loop hai (depth 2) — n double hua to kaam "
            "lagbhag chaar guna. Hash map ya two-pointer se ek level "
            "hat sakta hai kya, socho.")
    elif depth == 1:
        reasons.append(
            "Ek level ka loop hai — input ek baar scan hota hai, "
            "ye aam taur par theek rehta hai.")
    if feats["closed_form"]:
        reasons.append(
            "Koi loop nahi, seedha formula hai — n kitna bhi bada "
            "ho, kaam utna hi. Sabse tez class hai ye.")
    if feats["sorting"]:
        reasons.append(
            "Sorting use ho raha hai — uski apni O(n log n) cost "
            "judti hai, lekin aksar uske baad kaam aasan ho jata hai.")
    if feats["hash_lookup"]:
        reasons.append(
            "Dict/set (hash) lookup hai — average O(1) me mil jata "
            "hai, isliye loop ke andar bhi sasta padta hai.")
    if feats["two_pointer"]:
        reasons.append(
            "Two-pointer pattern dikh raha hai — aam taur par O(n) "
            "me kaam nipta deta hai.")
    if feats["recursion"]:
        if feats["recursion_branching"] >= 2 and time_label == "O(2^n)":
            reasons.append(
                "Recursion ek call me khud ko 2+ baar bulata hai aur "
                "memoisation nahi dikh raha — call tree phat jayega "
                "(O(2^n)). DP/memo lagao.")
        else:
            reasons.append(
                "Recursion hai — call stack ki space bhi ginti me "
                "rakho, gehra recursion stack overflow de sakta hai.")
    if not reasons:
        reasons.append(
            "Koi loop/recursion/sort nahi mila — kaam input size se "
            "nahi badhta lag raha.")

    error = None
    syntax = feats.get("syntax_error")
    if syntax:
        error = (f"Syntax error line {syntax.get('line')}: "
                 f"{syntax.get('message')} — estimate bharosemand "
                 "nahi hai.")
    return {"language": language, "time_complexity": time_label,
            "space_complexity": feats["space_complexity"],
            "level": level, "reasons": reasons, "features": feats,
            "note": note, "error": error}


# ==========================================================================
# 5. Auto edge-case tests
# ==========================================================================

def _autotest_cases(code: str, language: str) -> tuple[list[tuple[str, str]], str]:
    """(cases, format_guess_note). Numeric n+array format by default;
    a Python program that reads a bare string gets string edges."""
    reads_string = (
        language == "python"
        and "input()" in code
        and not re.search(r"(int|float)\s*\(\s*input", code)
        and "map(int" not in code.replace(" ", "")
        and ".split()" not in code)
    if reads_string:
        return ([
            ("empty_input", ""),
            ("empty_line", "\n"),
            ("single_char", "a\n"),
            ("plain_word", "hello\n"),
            ("with_spaces", "hello world foo\n"),
            ("all_same_char", "aaaaaaa\n"),
            ("palindrome_like", "madam\n"),
            ("mixed_case_digits", "AbC123xYz\n"),
            ("long_string", "x" * 5000 + "\n"),
        ], "Format guess: code ek string line padhta lag raha hai, "
           "isliye string edge cases bheje gaye hain.")
    big = " ".join(str(i) for i in range(1000))
    return ([
        ("empty_input", ""),
        ("zero_n", "0\n\n"),
        ("single_element", "1\n42\n"),
        ("single_number_only", "42\n"),
        ("two_sorted", "2\n1 2\n"),
        ("reverse_sorted", "5\n5 4 3 2 1\n"),
        ("duplicates", "6\n7 7 7 7 7 7\n"),
        ("negatives", "5\n-5 -1 0 3 -9\n"),
        ("large_values",
         "4\n1000000000 999999999 -1000000000 123456789\n"),
        ("large_n", f"1000\n{big}\n"),
    ], "Format guess: pehli line n, dusri line n numbers. Agar "
       "tumhara format alag hai (jaise sirf ek number, ya bina n ke "
       "numbers) to kuch crash format mismatch ke ho sakte hain — "
       "single_number_only wala case usi ke liye hai.")


@router.post("/api/studio2/autotests")
def autotests(req: CodeLanguageRequest, request: Request) -> dict:
    user = require_user(request)
    language = _norm_language(req.language)
    if language is None:
        return {"tests": [], "counterexamples": [],
                "note": "Edge inputs code chala kar check hote hain.",
                "error": f"Unknown language: {req.language}"}
    if not req.code.strip():
        return {"tests": [], "counterexamples": [],
                "note": "Edge inputs code chala kar check hote hain.",
                "error": "Code khaali hai — pehle code likho."}

    cases, format_note = _autotest_cases(req.code, language)
    note = (format_note + " Ye tests asal me chale hain, lekin "
            "expected output humein pata nahi — isliye sahi/galat ka "
            "faisla nahi hota. Crash, timeout, khaali output ya "
            "nan/inf wala output counterexample mana gaya hai.")
    tests: list[dict] = []
    counterexamples: list[dict] = []
    with _judge_slot(request, user):
        deadline = time.monotonic() + AUTOTEST_DEADLINE_SECONDS
        prepared, error = _prepare(language, req.code)
        if prepared is None:
            return {"tests": [], "counterexamples": [], "note": note,
                    "error": error or "Code run nahi ho paya."}
        try:
            for name, stdin in cases:
                if time.monotonic() > deadline:
                    entry = {"name": name, "stdin": _short(stdin, 200),
                             "output": "", "status": "error", "ms": 0}
                    tests.append(entry)
                    counterexamples.append({**entry, "reason": (
                        "Total time cap khatam ho gaya, ye case run "
                        "nahi hua.")})
                    continue
                run = prepared.run(stdin, time_limit=AUTOTEST_RUN_TIMEOUT)
                if run.status == "ok":
                    status = "ok"
                elif run.status == "tle":
                    status = "timeout"
                else:
                    status = "error"
                output = run.stdout[:OUTPUT_CHAR_CAP]
                entry = {"name": name, "stdin": _short(stdin, 200),
                         "output": output, "status": status,
                         "ms": run.runtime_ms}
                tests.append(entry)
                reason = None
                if status == "timeout":
                    reason = (f"{AUTOTEST_RUN_TIMEOUT:g}s me khatam "
                              "nahi hua — is input par code atak raha "
                              "hai ya bahut slow hai.")
                elif status == "error":
                    last = (run.stderr.strip().splitlines()
                            or [run.message or "crash"])[-1]
                    reason = f"Crash hua: {_short(last, 200)}"
                elif stdin.strip() and not output.strip():
                    reason = ("Input diya tha lekin output khaali aaya "
                              "— kuch print hi nahi hua, ajeeb hai.")
                elif re.search(r"\b(nan|inf|-inf|infinity)\b",
                               output, re.IGNORECASE):
                    reason = ("Output me nan/inf aaya — division ya "
                              "overflow ka chakkar lag raha hai.")
                if reason:
                    counterexamples.append({**entry, "reason": reason})
        finally:
            prepared.close()
    return {"tests": tests, "counterexamples": counterexamples,
            "note": note, "error": None}
