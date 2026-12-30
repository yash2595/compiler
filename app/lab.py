"""CodeArena v13 lab layer: see / scan / experiment with code.

Contract (frontend builds against exactly this):
  POST /api/lab/graphs        {code, language}
      -> {language, call_graph:{nodes,edges}, cfg:{nodes,edges},
          note, error}
  POST /api/lab/scan          {code, language}
      -> {language, score, findings:[{rule,severity,title,detail,
          line,suggestion}], summary, note}
  POST /api/lab/notebook/run  {cells:[{id,code}]}
      -> {cells:[{id,output,error,result}],
          variables:[{name,type,repr}], note}
  POST /api/lab/packages      {action:"list|install|test", package?, code?}
      -> list:    {packages:[{name,version,description,installed}]}
         install: {package,installed,version,output,note,error}
         test:    {package,ok,output,error,note}
  POST /api/lab/db            {sql, reset?}
      -> {columns, rows, rowcount, schema, plan, message, error, note}
  POST /api/lab/transpile     {code, stdin}
      -> {javascript, coverage_pct, unsupported:[{line,construct}],
          python_output, js_output, match, note, error}
  POST /api/lab/concurrency   {code, stdin}
      -> {threads:[{id,name,events}],
          events:[{t_ms,thread,event,line,detail}],
          races:[{variable,threads,detail}], output, error, note}

Everything requires login. Endpoints that execute code (notebook,
packages install/test, db, transpile, concurrency) go through the
shared judge rate limiter and run in subprocesses with the judge
sandbox (scrubbed env, rlimits, own process group, capped output).
Graphs/scan are pure static analysis and never execute the code.
Where a result is a heuristic (non-Python graphs, race detection,
package size accounting) the response says so in ``note``.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from . import auth as auth_mod
from . import db
from . import judge as judge_engine
from . import security as security_mod

router = APIRouter()

CODE_CAP = 100_000
STDIN_CAP = 50_000
OUTPUT_CHAR_CAP = 20_000
RUN_TIMEOUT = 5.0

_LANG_ALIASES = {
    "python": "python", "python3": "python", "py": "python",
    "javascript": "javascript", "js": "javascript", "node": "javascript",
    "cpp": "cpp", "c++": "cpp", "cxx": "cpp",
    "c": "c", "java": "java",
}


def _norm_language(language: str) -> str | None:
    return _LANG_ALIASES.get((language or "").strip().lower())


# --------------------------------------------------------------------------
# Auth (same pattern as app/engine.py — no circular import from main)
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


class NotebookCell(BaseModel):
    id: str = Field(default="", max_length=64)
    code: str = Field(default="", max_length=20_000)


class NotebookRequest(BaseModel):
    cells: list[NotebookCell] = Field(default_factory=list, max_length=20)


class PackagesRequest(BaseModel):
    action: str = Field(max_length=16)
    package: str = Field(default="", max_length=64)
    code: str = Field(default="", max_length=20_000)


class DbRequest(BaseModel):
    sql: str = Field(default="", max_length=20_000)
    reset: bool = False


class StdinCodeRequest(BaseModel):
    code: str = Field(default="", max_length=CODE_CAP)
    stdin: str = Field(default="", max_length=STDIN_CAP)


# --------------------------------------------------------------------------
# Sandboxed subprocess helper (judge sandbox: scrubbed env, rlimits,
# process-group kill on timeout, capped capture)
# --------------------------------------------------------------------------

def _run_sandboxed(files: dict[str, str], argv: list[str], *,
                   stdin: str = "", timeout: float = RUN_TIMEOUT,
                   language_key: str = "python",
                   extra_env: dict[str, str] | None = None,
                   wrap: bool = True,
                   cpu_seconds: int | None = None,
                   memory_mb: int | None = None) -> dict:
    """Write ``files`` into a fresh temp dir and run ``argv`` there.

    Returns {stdout, stderr, returncode, timed_out, workdir_files}
    where workdir_files maps requested result filenames that the child
    may have written (``result.json``) to their text content.
    """
    with tempfile.TemporaryDirectory(prefix="codearena-lab-") as workdir:
        for name, content in files.items():
            path = os.path.join(workdir, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(content)
        kwargs = judge_engine.sandbox_kwargs(
            language_key, workdir,
            cpu_seconds=cpu_seconds or int(timeout) + 2,
            memory_mb=memory_mb)
        if extra_env:
            kwargs["env"] = {**kwargs["env"], **extra_env}
        cmd = judge_engine.sandbox_wrap(argv, workdir) if wrap else argv
        outcome = judge_engine._run_capped(
            cmd, stdin_data=stdin.encode("utf-8"), timeout=timeout, **kwargs)
        result_files = {}
        for name in ("result.json",):
            path = os.path.join(workdir, name)
            if os.path.isfile(path):
                try:
                    with open(path, encoding="utf-8") as fh:
                        result_files[name] = fh.read(2 * 1024 * 1024)
                except OSError:
                    pass
        return {
            "stdout": judge_engine._truncate(
                outcome.stdout, outcome.stdout_truncated),
            "stderr": judge_engine._truncate(
                outcome.stderr, outcome.stderr_truncated),
            "returncode": outcome.returncode,
            "timed_out": outcome.timed_out,
            "result_files": result_files,
        }


def _python_cmd() -> str:
    """Interpreter for sandboxed children. In docker sandbox mode the
    host's sys.executable path does not exist inside the container,
    so use the image's python3 (same as judge.LANGUAGES)."""
    if judge_engine.SANDBOX_MODE == "docker":
        return "python3"
    return sys.executable


def _cap_text(text: str, cap: int = OUTPUT_CHAR_CAP) -> str:
    if len(text) <= cap:
        return text
    return text[:cap] + "\n[output truncated]"


# ==========================================================================
# 1. Graphs — call graph + control-flow graph
# ==========================================================================

def _node(node_id: str, label: str, line: int, kind: str) -> dict:
    return {"id": node_id, "label": label[:80], "line": line, "kind": kind}


def _edge(frm: str, to: str, label: str = "") -> dict:
    return {"from": frm, "to": to, "label": label}


def _py_call_graph(tree: ast.Module) -> dict:
    nodes = [_node("module", "<module>", 1, "module")]
    edges: list[dict] = []
    seen_edges: set[tuple[str, str]] = set()
    functions: dict[str, str] = {}       # qualname -> node id
    by_short_name: dict[str, str] = {}   # short name -> node id (first)

    def collect(body: list[ast.stmt], prefix: str) -> None:
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = f"{prefix}{stmt.name}"
                node_id = f"fn:{qual}@{stmt.lineno}"
                functions[qual] = node_id
                by_short_name.setdefault(stmt.name, node_id)
                nodes.append(_node(node_id, stmt.name, stmt.lineno,
                                   "function"))
                collect(stmt.body, qual + ".")
            elif isinstance(stmt, ast.ClassDef):
                collect(stmt.body, prefix + stmt.name + ".")
            else:
                for child in ast.iter_child_nodes(stmt):
                    if isinstance(child, ast.stmt):
                        collect([child], prefix)

    collect(tree.body, "")

    def resolve(callee: str, caller_qual: str) -> str:
        # Prefer a sibling/nested definition, then any definition with
        # the same short name, else an external node.
        parts = caller_qual.split(".") if caller_qual else []
        for i in range(len(parts), -1, -1):
            qual = ".".join(parts[:i] + [callee]) if i else callee
            if qual in functions:
                return functions[qual]
        if callee in by_short_name:
            return by_short_name[callee]
        node_id = f"ext:{callee}"
        if all(n["id"] != node_id for n in nodes):
            nodes.append(_node(node_id, callee, 0, "external"))
        return node_id

    def visit(node: ast.AST, caller_id: str, caller_qual: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = (f"{caller_qual}.{child.name}" if caller_qual
                        else child.name)
                visit(child, functions.get(qual, caller_id), qual)
            elif isinstance(child, ast.ClassDef):
                qual = (f"{caller_qual}.{child.name}" if caller_qual
                        else child.name)
                visit(child, caller_id, qual)
            else:
                if isinstance(child, ast.Call):
                    func = child.func
                    if isinstance(func, ast.Name):
                        callee = func.id
                    elif isinstance(func, ast.Attribute):
                        callee = func.attr
                    else:
                        callee = None
                    if callee:
                        target = resolve(callee, caller_qual)
                        key = (caller_id, target)
                        if key not in seen_edges:
                            seen_edges.add(key)
                            label = ("recursion" if target == caller_id
                                     else "calls")
                            edges.append(_edge(caller_id, target, label))
                visit(child, caller_id, caller_qual)

    visit(tree, "module", "")
    return {"nodes": nodes, "edges": edges}


class _CfgBuilder:
    """Statement-level CFG for Python: entry/exit plus one node per
    statement, true/false edges out of ifs, loop back-edges."""

    MAX_NODES = 1000

    def __init__(self) -> None:
        self.nodes: list[dict] = []
        self.edges: list[dict] = []
        self._counter = 0
        self._returns: list[str] = []
        self._loops: list[dict] = []   # {id, breaks:[node_id]}
        self.truncated = False

    def _add(self, label: str, line: int, kind: str) -> str:
        self._counter += 1
        node_id = f"n{self._counter}"
        if len(self.nodes) < self.MAX_NODES:
            self.nodes.append(_node(node_id, label, line, kind))
        else:
            self.truncated = True
        return node_id

    def _connect(self, preds: list[tuple[str, str]], target: str) -> None:
        for frm, label in preds:
            self.edges.append(_edge(frm, target, label))

    @staticmethod
    def _label(stmt: ast.stmt) -> str:
        try:
            text = ast.unparse(stmt).splitlines()[0]
        except Exception:
            text = type(stmt).__name__
        return text[:60]

    def build(self, tree: ast.Module) -> dict:
        entry = self._add("entry", 1, "entry")
        exit_id = self._add("exit", 0, "exit")
        exits = self._block(tree.body, [(entry, "")])
        self._connect(exits, exit_id)
        for ret in self._returns:
            self.edges.append(_edge(ret, exit_id, "return"))
        return {"nodes": self.nodes, "edges": self.edges}

    def _block(self, stmts: list[ast.stmt],
               preds: list[tuple[str, str]]) -> list[tuple[str, str]]:
        for stmt in stmts:
            if not preds and not isinstance(
                    stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # Unreachable after return/break: still show the node,
                # just with no incoming edge.
                preds = []
            preds = self._stmt(stmt, preds)
        return preds

    def _stmt(self, stmt: ast.stmt,
              preds: list[tuple[str, str]]) -> list[tuple[str, str]]:
        if isinstance(stmt, ast.If):
            node_id = self._add(f"if {self._label(stmt.test)}",  # type: ignore[arg-type]
                                stmt.lineno, "if")
            self._connect(preds, node_id)
            then_exits = self._block(stmt.body, [(node_id, "true")])
            if stmt.orelse:
                else_exits = self._block(stmt.orelse, [(node_id, "false")])
            else:
                else_exits = [(node_id, "false")]
            return then_exits + else_exits
        if isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
            kind = "while" if isinstance(stmt, ast.While) else "for"
            node_id = self._add(f"{kind} {self._label(stmt.test if kind == 'while' else stmt.target)}",  # type: ignore[attr-defined]
                                stmt.lineno, "loop")
            self._connect(preds, node_id)
            self._loops.append({"id": node_id, "breaks": []})
            body_exits = self._block(stmt.body, [(node_id, "loop")])
            loop_ctx = self._loops.pop()
            for frm, _label in body_exits:   # back edge
                self.edges.append(_edge(frm, node_id, "loop"))
            exits = [(node_id, "false")] + [(b, "break")
                                            for b in loop_ctx["breaks"]]
            if stmt.orelse:
                exits = self._block(stmt.orelse, [(node_id, "false")]) + \
                    [(b, "break") for b in loop_ctx["breaks"]]
            return exits
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node_id = self._add(f"def {stmt.name}()", stmt.lineno,
                                "function")
            self._connect(preds, node_id)
            # Body is its own subgraph hanging off the def node; the
            # outer flow continues past the definition.
            self._block(stmt.body, [(node_id, "enter")])
            return [(node_id, "next")]
        if isinstance(stmt, ast.ClassDef):
            node_id = self._add(f"class {stmt.name}", stmt.lineno, "class")
            self._connect(preds, node_id)
            self._block(stmt.body, [(node_id, "enter")])
            return [(node_id, "next")]
        if isinstance(stmt, ast.Try) or type(stmt).__name__ == "TryStar":
            node_id = self._add("try", stmt.lineno, "try")
            self._connect(preds, node_id)
            exits = self._block(stmt.body, [(node_id, "try")])
            for handler in stmt.handlers:  # type: ignore[attr-defined]
                h_id = self._add(
                    "except " + (self._label(handler.type)
                                 if handler.type else "(bare)"),
                    handler.lineno, "except")
                self.edges.append(_edge(node_id, h_id, "exception"))
                exits += self._block(handler.body, [(h_id, "")])
            if stmt.orelse:
                exits = self._block(stmt.orelse, exits)
            if stmt.finalbody:
                exits = self._block(stmt.finalbody, exits)
            return exits
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            node_id = self._add(self._label(stmt), stmt.lineno, "with")
            self._connect(preds, node_id)
            return self._block(stmt.body, [(node_id, "")])
        if isinstance(stmt, ast.Return):
            node_id = self._add(self._label(stmt), stmt.lineno, "return")
            self._connect(preds, node_id)
            self._returns.append(node_id)
            return []
        if isinstance(stmt, ast.Break):
            node_id = self._add("break", stmt.lineno, "break")
            self._connect(preds, node_id)
            if self._loops:
                self._loops[-1]["breaks"].append(node_id)
            return []
        if isinstance(stmt, ast.Continue):
            node_id = self._add("continue", stmt.lineno, "continue")
            self._connect(preds, node_id)
            if self._loops:
                self.edges.append(_edge(node_id, self._loops[-1]["id"],
                                        "loop"))
            return []
        node_id = self._add(self._label(stmt), stmt.lineno, "statement")
        self._connect(preds, node_id)
        return [(node_id, "next")]


_KEYWORDS = {
    "if", "for", "while", "switch", "return", "sizeof", "catch", "new",
    "delete", "else", "do", "case", "typeof", "function", "print",
    "printf", "scanf", "println", "super", "this",
}


def _heuristic_graphs(code: str, language: str) -> tuple[dict, dict]:
    """Regex/brace heuristic for C/C++/JS/Java — honest approximation,
    labelled as such in the endpoint note."""
    lines = code.splitlines()
    # Blank out string/char literals and // comments so braces and
    # call-looking text inside them do not fool the heuristic.
    cleaned = []
    for line in lines:
        line = re.sub(r'"(?:\\.|[^"\\])*"', '""', line)
        line = re.sub(r"'(?:\\.|[^'\\])'", "''", line)
        line = re.sub(r"//.*$", "", line)
        cleaned.append(line)

    func_patterns = [
        # JS: function name(...) / const name = (...) =>
        re.compile(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\("),
        re.compile(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
                   r"(?:async\s*)?\([^)]*\)\s*=>"),
        # C/C++/Java: [modifiers] type name(...) {
        re.compile(r"^\s*(?:public|private|protected|static|final|"
                   r"virtual|inline|constexpr|async|synchronized|\s)*"
                   r"[A-Za-z_][\w:<>\[\]\*&]*\s+([A-Za-z_]\w*)\s*"
                   r"\([^;{}]*\)\s*(?:const\s*)?\{?\s*$"),
    ]
    functions: list[dict] = []   # {name, start, end}
    for i, line in enumerate(cleaned):
        for pat in func_patterns:
            m = pat.search(line)
            if m and m.group(1) not in _KEYWORDS:
                # Brace-match to find the function end line.
                depth, end, started = 0, i, False
                for j in range(i, len(cleaned)):
                    depth += cleaned[j].count("{") - cleaned[j].count("}")
                    if "{" in cleaned[j]:
                        started = True
                    if started and depth <= 0:
                        end = j
                        break
                    end = j
                if not any(f["name"] == m.group(1) and f["start"] == i
                           for f in functions):
                    functions.append({"name": m.group(1), "start": i,
                                      "end": end})
                break

    cg_nodes = [_node("module", "<module>", 1, "module")]
    fn_ids: dict[str, str] = {}
    for f in functions:
        node_id = f"fn:{f['name']}@{f['start'] + 1}"
        fn_ids.setdefault(f["name"], node_id)
        cg_nodes.append(_node(node_id, f["name"], f["start"] + 1,
                              "function"))
    cg_edges: list[dict] = []
    seen: set[tuple[str, str]] = set()
    call_re = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\(")
    for i, line in enumerate(cleaned):
        caller = "module"
        for f in functions:
            if f["start"] < i <= f["end"]:
                caller = fn_ids[f["name"]]
        for m in call_re.finditer(line):
            callee = m.group(1)
            if callee in _KEYWORDS:
                continue
            if any(f["start"] == i and f["name"] == callee
                   for f in functions):
                continue  # the definition itself
            target = fn_ids.get(callee)
            if target is None:
                target = f"ext:{callee}"
                if all(n["id"] != target for n in cg_nodes):
                    cg_nodes.append(_node(target, callee, 0, "external"))
            if (caller, target) not in seen:
                seen.add((caller, target))
                cg_edges.append(_edge(
                    caller, target,
                    "recursion" if caller == target else "calls"))

    # CFG: one node per significant line, sequential edges plus
    # true/false out of ifs and a loop back-edge (brace-matched).
    cfg_nodes: list[dict] = []
    cfg_edges: list[dict] = []
    line_node: dict[int, str] = {}
    for i, line in enumerate(cleaned[:500]):
        stripped = line.strip()
        if not stripped or stripped in ("{", "}", "};"):
            continue
        if re.match(r"(if|else\s+if)\s*\(", stripped):
            kind = "if"
        elif re.match(r"(for|while)\s*\(", stripped):
            kind = "loop"
        elif stripped.startswith("return"):
            kind = "return"
        elif any(f["start"] == i for f in functions):
            kind = "function"
        else:
            kind = "statement"
        node_id = f"n{i + 1}"
        line_node[i] = node_id
        cfg_nodes.append(_node(node_id, lines[i].strip()[:60], i + 1, kind))
    ordered = sorted(line_node)
    for pos, i in enumerate(ordered):
        node_id = line_node[i]
        kind = next(n["kind"] for n in cfg_nodes if n["id"] == node_id)
        nxt = line_node[ordered[pos + 1]] if pos + 1 < len(ordered) else None
        if kind == "return":
            continue
        if kind in ("if", "loop"):
            if nxt:
                cfg_edges.append(_edge(node_id, nxt, "true"))
            # Block end via brace matching from this line.
            depth, end, started = 0, i, False
            for j in range(i, len(cleaned)):
                depth += cleaned[j].count("{") - cleaned[j].count("}")
                if "{" in cleaned[j]:
                    started = True
                if started and depth <= 0:
                    end = j
                    break
                end = j
            after = next((line_node[k] for k in ordered if k > end), None)
            if after:
                cfg_edges.append(_edge(node_id, after, "false"))
            if kind == "loop":
                last_in = [line_node[k] for k in ordered if i < k <= end]
                if last_in:
                    cfg_edges.append(_edge(last_in[-1], node_id, "loop"))
        elif nxt:
            cfg_edges.append(_edge(node_id, nxt, "next"))
    return ({"nodes": cg_nodes, "edges": cg_edges},
            {"nodes": cfg_nodes, "edges": cfg_edges})


@router.post("/api/lab/graphs")
def lab_graphs(req: CodeLanguageRequest, request: Request) -> dict:
    require_user(request)
    language = _norm_language(req.language)
    empty = {"nodes": [], "edges": []}
    if language is None:
        return {"language": req.language, "call_graph": empty,
                "cfg": empty, "note": "",
                "error": f"Unknown language: {req.language}"}
    if language == "python":
        try:
            tree = ast.parse(req.code)
        except SyntaxError as exc:
            return {"language": language, "call_graph": empty,
                    "cfg": empty, "note": "",
                    "error": f"SyntaxError (line {exc.lineno}): {exc.msg}"}
        builder = _CfgBuilder()
        cfg = builder.build(tree)
        note = ("Python AST se exact graph bana hai — call graph me "
                "recursion edge bhi dikhega, CFG me if ke true/false "
                "aur loop ke back-edge hain.")
        if builder.truncated:
            note += " CFG 1000 nodes par cap hai, baaki kata gaya."
        return {"language": language,
                "call_graph": _py_call_graph(tree), "cfg": cfg,
                "note": note, "error": None}
    call_graph, cfg = _heuristic_graphs(req.code, language)
    return {"language": language, "call_graph": call_graph, "cfg": cfg,
            "note": (f"{language} ke liye ye heuristic graph hai "
                     "(regex + brace matching) — macros, templates aur "
                     "complex control flow me galti ho sakti hai. "
                     "Python par AST se exact milta hai."),
            "error": None}


# ==========================================================================
# 2. Security / quality scan
# ==========================================================================

_SEVERITY_PENALTY = {"high": 25, "medium": 10, "low": 3}
_SECRET_NAME = re.compile(
    r"(password|passwd|pwd|secret|api_?key|access_?token|auth_?token|"
    r"private_?key)", re.IGNORECASE)
_SQL_WORDS = re.compile(
    r"\b(SELECT|INSERT|UPDATE|DELETE|DROP|WHERE|FROM)\b", re.IGNORECASE)


def _finding(findings: list[dict], rule: str, severity: str, title: str,
             detail: str, line: int, suggestion: str) -> None:
    findings.append({"rule": rule, "severity": severity, "title": title,
                     "detail": detail, "line": line,
                     "suggestion": suggestion})


def _scan_python(code: str, findings: list[dict]) -> str | None:
    """Returns a syntax-error note, or None."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        _finding(findings, "syntax-error", "medium", "Syntax error",
                 f"Code parse hi nahi hua (line {exc.lineno}): {exc.msg}. "
                 "Pehle syntax fix karo, phir scan sahi chalega.",
                 exc.lineno or 1, "Error wali line check karo.")
        return f"SyntaxError line {exc.lineno}: {exc.msg}"

    # Import aliases: local name -> dotted original.
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                aliases[a.asname or a.name.split(".")[0]] = a.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            for a in node.names:
                aliases[a.asname or a.name] = f"{node.module}.{a.name}"

    def dotted(func: ast.expr) -> str:
        parts: list[str] = []
        cur: ast.expr = func
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(aliases.get(cur.id, cur.id))
            return ".".join(reversed(parts))
        return ""

    def contains_input(node: ast.AST) -> bool:
        return any(isinstance(n, ast.Call)
                   and isinstance(n.func, ast.Name)
                   and n.func.id == "input" for n in ast.walk(node))

    def is_sql_build(node: ast.AST) -> bool:
        """String formatting/concat/f-string that smells like SQL."""
        if isinstance(node, ast.JoinedStr):
            text = "".join(v.value for v in node.values
                           if isinstance(v, ast.Constant)
                           and isinstance(v.value, str))
            return bool(_SQL_WORDS.search(text))
        if isinstance(node, ast.BinOp) and isinstance(
                node.op, (ast.Mod, ast.Add)):
            text = " ".join(n.value for n in ast.walk(node)
                            if isinstance(n, ast.Constant)
                            and isinstance(n.value, str))
            return bool(_SQL_WORDS.search(text))
        if isinstance(node, ast.Call) and isinstance(node.func,
                                                     ast.Attribute) \
                and node.func.attr == "format":
            base = node.func.value
            return isinstance(base, ast.Constant) \
                and isinstance(base.value, str) \
                and bool(_SQL_WORDS.search(base.value))
        return False

    parents: dict[int, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node

    for node in ast.walk(tree):
        line = getattr(node, "lineno", 1)
        if isinstance(node, ast.Call):
            name = dotted(node.func)
            short = name.rsplit(".", 1)[-1]
            if name in ("eval", "exec"):
                if node.args and contains_input(node.args[0]):
                    _finding(
                        findings, "input-eval", "high",
                        "input() ko seedha eval/exec",
                        "User jo type karega wahi code ban ke chal "
                        "jayega — ye sabse khatarnak pattern hai.",
                        line, "input ko int()/float() se parse karo, "
                        "eval kabhi nahi.")
                else:
                    _finding(
                        findings, "eval-exec", "high",
                        f"{name}() ka istemal",
                        f"{name}() string ko code bana ke chalata hai; "
                        "bahar ka data aaya to pura system compromise "
                        "ho sakta hai.",
                        line, "ast.literal_eval ya proper parsing use "
                        "karo, eval/exec hatao.")
            elif name in ("os.system", "os.popen"):
                _finding(
                    findings, "shell-command", "high",
                    "Shell command string se",
                    f"{name}() shell ke through command chalata hai — "
                    "injection ka seedha rasta hai.",
                    line, "subprocess.run([...], shell=False) use karo.")
            elif name.startswith("subprocess.") and any(
                    kw.arg == "shell" and isinstance(kw.value, ast.Constant)
                    and kw.value.value is True for kw in node.keywords):
                _finding(
                    findings, "shell-true", "high",
                    "subprocess shell=True",
                    "shell=True ke saath string command injection ke "
                    "liye khula darwaza hai.",
                    line, "Argument list do aur shell=False rakho.")
            elif name in ("pickle.loads", "pickle.load", "marshal.loads",
                          "dill.loads", "shelve.open"):
                _finding(
                    findings, "unsafe-deserialization", "high",
                    "Unsafe deserialization",
                    f"{name}() untrusted data par arbitrary code chala "
                    "sakta hai.",
                    line, "JSON jaisa safe format use karo.")
            elif name == "yaml.load":
                loader = next((kw.value for kw in node.keywords
                               if kw.arg == "Loader"), None)
                loader_name = dotted(loader) if loader is not None else ""
                if "Safe" not in loader_name:
                    _finding(
                        findings, "yaml-unsafe-load", "high",
                        "yaml.load bina SafeLoader",
                        "Default yaml.load arbitrary Python objects bana "
                        "sakta hai — code execution ka risk.",
                        line, "yaml.safe_load() use karo.")
            elif name in ("hashlib.md5", "hashlib.sha1", "md5", "sha1"):
                _finding(
                    findings, "weak-hash", "medium",
                    f"Kamzor hash ({short})",
                    f"{short} collision ke liye toota hua hai; password "
                    "ya security ke liye bilkul nahi.",
                    line, "SHA-256 (hashlib.sha256) ya password ke liye "
                    "bcrypt/argon2 use karo.")
            elif name.startswith("random."):
                context = ""
                parent = parents.get(id(node))
                while parent is not None:
                    if isinstance(parent, ast.Assign):
                        context = " ".join(
                            t.id for t in parent.targets
                            if isinstance(t, ast.Name))
                        break
                    parent = parents.get(id(parent))
                sensitive = bool(re.search(
                    r"token|password|otp|secret|key|pin", context,
                    re.IGNORECASE))
                _finding(
                    findings, "insecure-random",
                    "medium" if sensitive else "low",
                    "random module security ke liye nahi",
                    "random predictable hai — token/OTP/password ke "
                    "liye guess ho sakta hai."
                    if sensitive else
                    "random predictable hota hai; sirf games/simulation "
                    "ke liye theek hai, security ke liye nahi.",
                    line, "Security ke liye secrets module use karo "
                    "(secrets.token_hex / secrets.randbelow).")
            elif short in ("execute", "executemany", "executescript") \
                    and node.args and is_sql_build(node.args[0]):
                _finding(
                    findings, "sql-injection", "high",
                    "SQL string bana ke execute",
                    "Query string formatting/concat se bani hai — SQL "
                    "injection ka classic rasta.",
                    line, "Parameterized query use karo: "
                    "execute('... WHERE id = ?', (id,)).")
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) \
                        and _SECRET_NAME.search(target.id) \
                        and isinstance(node.value, ast.Constant) \
                        and isinstance(node.value.value, str) \
                        and len(node.value.value) >= 4:
                    _finding(
                        findings, "hardcoded-secret", "high",
                        "Hardcoded password/secret",
                        f"'{target.id}' code me seedha likha hai — repo "
                        "dekhne wala har banda ise padh sakta hai.",
                        line, "Environment variable ya secret manager "
                        "se lo, code me mat likho.")
            if is_sql_build(node.value):
                _finding(
                    findings, "sql-injection", "high",
                    "SQL string formatting se bani",
                    "Query % / + / f-string se jodi gayi hai — user "
                    "input aate hi injection ho sakta hai.",
                    line, "Parameterized query (? placeholders) use karo.")
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) \
                        and isinstance(key.value, str) \
                        and _SECRET_NAME.search(key.value) \
                        and isinstance(value, ast.Constant) \
                        and isinstance(value.value, str) \
                        and len(value.value) >= 4:
                    _finding(
                        findings, "hardcoded-secret", "high",
                        "Hardcoded password/secret",
                        f"'{key.value}' dict me seedha likha hai.",
                        line, "Environment variable se lo.")
        elif isinstance(node, ast.ExceptHandler) and node.type is None:
            _finding(
                findings, "bare-except", "low", "Bare except:",
                "Bare except har error nigal leta hai — asli bug bhi "
                "chhup jata hai, debug mushkil ho jata hai.",
                line, "Specific exception pakdo, jaise except ValueError:")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defaults = list(node.args.defaults) + [
                d for d in node.args.kw_defaults if d is not None]
            for default in defaults:
                if isinstance(default, (ast.List, ast.Dict, ast.Set,
                                        ast.ListComp, ast.DictComp,
                                        ast.SetComp)):
                    _finding(
                        findings, "mutable-default-arg", "medium",
                        "Mutable default argument",
                        f"{node.name}() ka default ek hi list/dict hai jo "
                        "har call me share hoti hai — purana data agle "
                        "call me leak hota hai.",
                        node.lineno,
                        "Default None rakho, andar nayi list/dict banao.")
        elif isinstance(node, ast.Assert):
            _finding(
                findings, "assert-validation", "low",
                "assert se validation",
                "assert -O flag ke saath gayab ho jata hai — validation "
                "ya security check ke liye bharosa mat karo.",
                line, "Proper if + raise ValueError use karo.")
    return None


def _scan_c_like(code: str, findings: list[dict]) -> None:
    lines = code.splitlines()
    malloc_lines: list[int] = []
    free_count = 0
    for i, raw in enumerate(lines, start=1):
        line = re.sub(r'"(?:\\.|[^"\\])*"', '""', raw)
        for fn in ("strcpy", "strcat", "sprintf", "gets"):
            if re.search(rf"\b{fn}\s*\(", line):
                _finding(
                    findings, "unsafe-string-function", "high",
                    f"{fn}() buffer overflow risk",
                    f"{fn}() size check nahi karta — lamba input buffer "
                    "ke bahar likh ke crash ya exploit kar sakta hai.",
                    i, "snprintf/strncpy jaisa bounded version use karo"
                    + ("; gets to kabhi nahi, fgets use karo."
                       if fn == "gets" else "."))
        if re.search(r"\bsystem\s*\(", line):
            _finding(
                findings, "shell-command", "high", "system() call",
                "system() shell command chalata hai — injection aur "
                "portability dono ka risk.",
                i, "Direct API/library call use karo, shell nahi.")
        if re.search(r"\b(rand|srand)\s*\(", line):
            _finding(
                findings, "insecure-random", "low",
                "rand() predictable hai",
                "rand() ka sequence guess ho sakta hai — token/password "
                "ke liye bilkul nahi.",
                i, "Security ke liye OS ka CSPRNG use karo "
                "(getrandom / arc4random).")
        m = re.search(r"\bprintf\s*\(\s*([A-Za-z_]\w*)\s*[,)]", line)
        if m:
            _finding(
                findings, "format-string", "high",
                "printf me user variable format string",
                f"printf({m.group(1)}) — variable ke andar %n/%x aaya "
                "to memory leak/crash ho sakta hai.",
                i, 'printf("%s", var) likho, variable ko format mat banao.')
        if re.search(r"\b(malloc|calloc|realloc)\s*\(", line):
            malloc_lines.append(i)
        free_count += len(re.findall(r"\bfree\s*\(", line))
    if malloc_lines and free_count < len(malloc_lines):
        _finding(
            findings, "possible-memory-leak", "medium",
            "malloc hai, free kam hai (heuristic)",
            f"{len(malloc_lines)} allocation dikhe, sirf {free_count} "
            "free — heuristic hai, par leak ki sambhavna hai.",
            malloc_lines[0],
            "Har malloc ka matching free pakka karo (error paths par bhi).")


def _scan_js(code: str, findings: list[dict]) -> None:
    for i, raw in enumerate(code.splitlines(), start=1):
        line = re.sub(r"'(?:\\.|[^'\\])*'", "''", raw)
        line = re.sub(r'"(?:\\.|[^"\\])*"', '""', line)
        if re.search(r"\beval\s*\(", line):
            _finding(
                findings, "eval-exec", "high", "eval() ka istemal",
                "eval string ko code bana ke chalata hai — XSS/injection "
                "ka seedha rasta.",
                i, "JSON.parse ya proper logic use karo, eval hatao.")
        if re.search(r"\.innerHTML\s*\+?=", line):
            concat = "+" in line.split("=", 1)[-1]
            _finding(
                findings, "innerhtml-xss", "high" if concat else "medium",
                "innerHTML assignment",
                "innerHTML me bahar ka data gaya to script inject ho "
                "sakta hai (XSS).",
                i, "textContent use karo, ya data ko sanitize karo.")
        if re.search(r"\bdocument\.write\s*\(", line):
            _finding(
                findings, "document-write", "medium", "document.write()",
                "document.write page ko overwrite kar sakta hai aur XSS "
                "ka rasta hai.",
                i, "DOM API (createElement/textContent) use karo.")
        if re.search(r"\bnew\s+Function\s*\(", line):
            _finding(
                findings, "eval-exec", "high", "new Function()",
                "new Function bhi eval jaisa hi hai — string se code.",
                i, "Normal function likho.")
        if re.search(r"\bMath\.random\s*\(", line) and re.search(
                r"token|password|otp|secret", line, re.IGNORECASE):
            _finding(
                findings, "insecure-random", "medium",
                "Math.random security ke liye nahi",
                "Math.random predictable hai — token/OTP guess ho "
                "sakta hai.",
                i, "crypto.getRandomValues use karo.")


def _scan_java(code: str, findings: list[dict]) -> None:
    for i, raw in enumerate(code.splitlines(), start=1):
        line = re.sub(r'"(?:\\.|[^"\\])*"', '""', raw)
        if re.search(r"Runtime\.getRuntime\(\)\.exec|ProcessBuilder", line):
            _finding(
                findings, "shell-command", "high", "External command",
                "Bahar ka command chal raha hai — input aaya to "
                "injection risk.",
                i, "Argument array do, string command mat banao.")
        if re.search(r'MessageDigest\.getInstance\(\s*"(MD5|SHA-1)"', raw):
            _finding(
                findings, "weak-hash", "medium", "Kamzor hash (MD5/SHA-1)",
                "MD5/SHA-1 security ke liye toote hue hain.",
                i, "SHA-256 use karo.")
        if re.search(r"\bnew\s+Random\s*\(", line):
            _finding(
                findings, "insecure-random", "low",
                "java.util.Random predictable hai",
                "Random ka sequence guess ho sakta hai.",
                i, "Security ke liye SecureRandom use karo.")


@router.post("/api/lab/scan")
def lab_scan(req: CodeLanguageRequest, request: Request) -> dict:
    require_user(request)
    language = _norm_language(req.language)
    findings: list[dict] = []
    if language is None:
        return {"language": req.language, "score": 100, "findings": [],
                "summary": "Language pehchani nahi gayi, scan nahi hua.",
                "note": f"Unknown language: {req.language}"}
    note = ""
    if language == "python":
        syntax_note = _scan_python(req.code, findings)
        note = ("Python AST rules se scan hua hai — ye static check hai, "
                "runtime behaviour ki guarantee nahi.")
        if syntax_note:
            note = syntax_note + " " + note
    elif language in ("c", "cpp"):
        _scan_c_like(req.code, findings)
        note = ("C/C++ ke liye pattern-based heuristic scan hai — "
                "malloc/free wala check khaas taur par andaza hai.")
    elif language == "javascript":
        _scan_js(req.code, findings)
        note = "JavaScript ke liye pattern-based heuristic scan hai."
    else:
        _scan_java(req.code, findings)
        note = "Java ke liye pattern-based heuristic scan hai."
    findings.sort(key=lambda f: ({"high": 0, "medium": 1, "low": 2}
                                 [f["severity"]], f["line"]))
    score = max(0, 100 - sum(_SEVERITY_PENALTY[f["severity"]]
                             for f in findings))
    counts = {sev: sum(1 for f in findings if f["severity"] == sev)
              for sev in ("high", "medium", "low")}
    if not findings:
        summary = "Koi dikkat nahi mili — code saaf lag raha hai. Badhai ho!"
    else:
        summary = (f"{len(findings)} dikkat mili: {counts['high']} high, "
                   f"{counts['medium']} medium, {counts['low']} low. "
                   "Pehle high wali fix karo.")
    return {"language": language, "score": score, "findings": findings,
            "summary": summary, "note": note}


# ==========================================================================
# 3. Notebook — Python cells, one namespace, replayed deterministically
# ==========================================================================

_NOTEBOOK_RUNNER = r'''
import ast, io, json, sys, traceback
from contextlib import redirect_stdout, redirect_stderr

with open("cells.json", encoding="utf-8") as fh:
    cells = json.load(fh)

namespace = {"__name__": "__main__"}
results = []

def dump():
    variables = []
    for name in sorted(namespace):
        if name.startswith("_"):
            continue
        value = namespace[name]
        if isinstance(value, type(sys)) or callable(value):
            continue
        try:
            text = repr(value)
        except Exception:
            text = "<repr failed>"
        variables.append({"name": name, "type": type(value).__name__,
                          "repr": text[:200]})
        if len(variables) >= 100:
            break
    with open("result.json", "w", encoding="utf-8") as fh:
        json.dump({"cells": results, "variables": variables}, fh)

for cell in cells:
    out = io.StringIO()
    error = None
    result = None
    try:
        tree = ast.parse(cell["code"])
        body = list(tree.body)
        last_expr = None
        if body and isinstance(body[-1], ast.Expr):
            last_expr = body.pop()
        with redirect_stdout(out), redirect_stderr(out):
            if body:
                module = ast.Module(body=body, type_ignores=[])
                exec(compile(module, "<cell>", "exec"), namespace)
            if last_expr is not None:
                value = eval(compile(ast.Expression(last_expr.value),
                                     "<cell>", "eval"), namespace)
                if value is not None:
                    result = repr(value)[:2000]
    except BaseException:
        error = traceback.format_exc(limit=5)[-4000:]
    output = out.getvalue()
    if len(output) > 20000:
        output = output[:20000] + "\n[output truncated]"
    results.append({"id": cell["id"], "output": output,
                    "error": error, "result": result})
    dump()
dump()
'''


@router.post("/api/lab/notebook/run")
def lab_notebook_run(req: NotebookRequest, request: Request) -> dict:
    user = require_user(request)
    cells = [{"id": c.id or str(i), "code": c.code}
             for i, c in enumerate(req.cells)]
    note = ("Har run me saari cells upar se neeche ek hi namespace me "
            "replay hoti hain, taaki state deterministic rahe — variable "
            "ek cell se dusri cell me yaad rehta hai. Timeout 5 second, "
            "har cell ka output 20000 characters par cap hai.")
    if not cells:
        return {"cells": [], "variables": [], "note": note}
    with _judge_slot(request, user):
        run = _run_sandboxed(
            {"cells.json": json.dumps(cells),
             "runner.py": _NOTEBOOK_RUNNER},
            [_python_cmd(), "runner.py"], timeout=RUN_TIMEOUT)
    parsed: dict = {}
    raw = run["result_files"].get("result.json")
    if raw:
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = {}
    done = {c["id"]: c for c in parsed.get("cells", [])}
    out_cells = []
    for cell in cells:
        if cell["id"] in done:
            out_cells.append(done[cell["id"]])
        elif run["timed_out"]:
            out_cells.append({
                "id": cell["id"], "output": "",
                "error": "Timeout: notebook 5 second me khatm nahi hua "
                         "(infinite loop ho sakta hai).",
                "result": None})
        else:
            out_cells.append({
                "id": cell["id"], "output": "",
                "error": _cap_text(run["stderr"] or
                                   "Notebook runner band ho gaya."),
                "result": None})
    return {"cells": out_cells,
            "variables": parsed.get("variables", []),
            "note": note}


# ==========================================================================
# 4. Packages — small allowlist, per-user pip --target install
# ==========================================================================

_PACKAGE_ALLOWLIST: dict[str, dict] = {
    "tabulate": {"import": "tabulate",
                 "description": "Tables ko sundar text me print karo"},
    "humanize": {"import": "humanize",
                 "description": "Numbers/dates ko insaani bhasha me "
                                "(jaise '3 hours ago')"},
    "colorama": {"import": "colorama",
                 "description": "Terminal output me rang (ANSI colors)"},
    "python-dateutil": {"import": "dateutil",
                        "description": "Dates parse aur calculate karo"},
    "more-itertools": {"import": "more_itertools",
                       "description": "itertools ke extra ready-made "
                                      "helpers"},
}
_PACKAGE_SIZE_CAP = 20 * 1024 * 1024   # 20 MB per user
_PACKAGE_INSTALL_TIMEOUT = 60.0


def _pkg_target(user_id: int) -> Path:
    return Path(tempfile.gettempdir()) / "codearena_pkgs" / str(int(user_id))


def _dir_size(path: Path) -> int:
    total = 0
    if not path.is_dir():
        return 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def _installed_version(target: Path, package: str) -> str | None:
    """Version from the per-user target's *.dist-info, or None."""
    if not target.is_dir():
        return None
    wanted = package.replace("-", "_").lower()
    for entry in target.iterdir():
        if entry.name.endswith(".dist-info"):
            stem = entry.name[: -len(".dist-info")]
            name, _, version = stem.rpartition("-")
            if name.replace("-", "_").lower() == wanted and version:
                return version
    return None


def _normalize_package(name: str) -> str:
    return name.strip().lower().replace("_", "-")


@router.post("/api/lab/packages")
def lab_packages(req: PackagesRequest, request: Request) -> dict:
    user = require_user(request)
    action = req.action.strip().lower()
    target = _pkg_target(user["id"])
    if action == "list":
        packages = []
        for name, meta in _PACKAGE_ALLOWLIST.items():
            version = _installed_version(target, name)
            packages.append({
                "name": name, "version": version,
                "description": meta["description"],
                "installed": version is not None})
        return {"packages": packages}
    if action not in ("install", "test"):
        raise HTTPException(
            status_code=422,
            detail="action sirf list, install ya test ho sakta hai.")
    package = _normalize_package(req.package)
    if package not in _PACKAGE_ALLOWLIST:
        raise HTTPException(
            status_code=422,
            detail=(f"'{req.package}' allowlist me nahi hai. Sirf ye "
                    "packages milte hain: "
                    + ", ".join(sorted(_PACKAGE_ALLOWLIST)) + "."))
    import_name = _PACKAGE_ALLOWLIST[package]["import"]

    if action == "install":
        note = ("Package tumhare per-user folder me install hota hai "
                "(server ke main Python me nahi). Sirf chhote "
                "pure-Python packages allowlist me hain; kul size cap "
                "20 MB hai. Dependencies (jaise python-dateutil ke "
                "saath six) saath aa sakti hain.")
        existing = _installed_version(target, package)
        if existing is not None:
            return {"package": package, "installed": True,
                    "version": existing,
                    "output": f"{package} {existing} pehle se installed hai.",
                    "note": note, "error": None}
        if _dir_size(target) > _PACKAGE_SIZE_CAP:
            return {"package": package, "installed": False,
                    "version": None, "output": "", "note": note,
                    "error": "Per-user package folder 20 MB cap se upar "
                             "hai — naya install nahi ho sakta."}
        # Install into a staging dir first so the 20 MB cap can be
        # enforced before anything lands in the user's folder.
        # --only-binary: wheels only, no sdist build code ever runs.
        with tempfile.TemporaryDirectory(
                prefix="codearena-pkg-stage-") as staging:
            with _judge_slot(request, user):
                run = _run_sandboxed(
                    {},
                    [sys.executable, "-m", "pip", "install",
                     "--target", staging, "--no-cache-dir", "--no-input",
                     "--disable-pip-version-check",
                     "--only-binary=:all:", package],
                    timeout=_PACKAGE_INSTALL_TIMEOUT,
                    wrap=False, cpu_seconds=70, memory_mb=1024)
            output = _cap_text((run["stdout"] + run["stderr"]).strip(),
                               4000)
            if run["timed_out"] or run["returncode"] != 0:
                reason = ("Install 60 second me khatm nahi hua."
                          if run["timed_out"] else
                          "pip install fail hua — network/PyPI tak "
                          "pahunch nahi mili hogi, ya package ka wheel "
                          "is Python ke liye nahi hai.")
                return {"package": package, "installed": False,
                        "version": None, "output": output, "note": note,
                        "error": reason}
            staged_size = _dir_size(Path(staging))
            if _dir_size(target) + staged_size > _PACKAGE_SIZE_CAP:
                return {"package": package, "installed": False,
                        "version": None, "output": output, "note": note,
                        "error": f"Install ke baad size 20 MB cap se upar "
                                 f"jata ({staged_size // 1024} KB ka "
                                 "package) — isliye roka gaya."}
            target.mkdir(parents=True, exist_ok=True)
            shutil.copytree(staging, target, dirs_exist_ok=True)
        version = _installed_version(target, package)
        return {"package": package, "installed": version is not None,
                "version": version, "output": output, "note": note,
                "error": None if version else
                "Install hua par version padh nahi paye."}

    # action == "test": import (+ optional user code) with PYTHONPATH
    note = ("Test ek alag subprocess me chalta hai jiska PYTHONPATH "
            "tumhara per-user package folder hai.")
    script = (f"import {import_name}\n"
              f"print({import_name}.__name__, "
              f"getattr({import_name}, '__version__', 'imported'))\n")
    if req.code.strip():
        script += req.code + "\n"
    extra_env = {}
    if target.is_dir():
        extra_env["PYTHONPATH"] = str(target)
    with _judge_slot(request, user):
        run = _run_sandboxed({"pkg_test.py": script},
                             [_python_cmd(), "pkg_test.py"],
                             timeout=RUN_TIMEOUT, extra_env=extra_env)
    output = _cap_text(run["stdout"])
    if run["timed_out"]:
        return {"package": package, "ok": False, "output": output,
                "error": "Test 5 second me khatm nahi hua.", "note": note}
    if run["returncode"] != 0:
        error = _cap_text(run["stderr"].strip(), 4000)
        if "ModuleNotFoundError" in error or "ImportError" in error:
            error += (f"\n'{package}' abhi installed nahi lagta — pehle "
                      "install karo, phir test karo.")
        return {"package": package, "ok": False, "output": output,
                "error": error, "note": note}
    return {"package": package, "ok": True, "output": output,
            "error": None, "note": note}


# ==========================================================================
# 5. Database playground — per-user SQLite file with sample schema
# ==========================================================================

_DB_ROW_CAP = 200
_DB_LOCKS: dict[int, threading.Lock] = {}
_DB_LOCKS_GUARD = threading.Lock()

_DB_SAMPLE = """
CREATE TABLE students (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT,
    marks INTEGER
);
CREATE TABLE courses (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    credits INTEGER
);
CREATE TABLE enrollments (
    student_id INTEGER REFERENCES students(id),
    course_id INTEGER REFERENCES courses(id),
    grade TEXT,
    PRIMARY KEY (student_id, course_id)
);
INSERT INTO students (id, name, city, marks) VALUES
    (1, 'Asha', 'Delhi', 92),
    (2, 'Rahul', 'Ghaziabad', 78),
    (3, 'Meera', 'Noida', 88),
    (4, 'Arjun', 'Delhi', 65),
    (5, 'Sana', 'Lucknow', 95);
INSERT INTO courses (id, title, credits) VALUES
    (1, 'Python Basics', 3),
    (2, 'Databases', 4),
    (3, 'Web Development', 3),
    (4, 'Data Structures', 4);
INSERT INTO enrollments (student_id, course_id, grade) VALUES
    (1, 1, 'A'), (1, 2, 'A'), (2, 1, 'B'),
    (3, 2, 'A'), (3, 4, 'B'), (5, 3, 'A');
"""

_DB_BLOCKED = re.compile(
    r"\b(ATTACH|DETACH)\b|\bVACUUM\s+INTO\b|load_extension\s*\(|"
    r"\bPRAGMA\s+(writable_schema|journal_mode|synchronous|"
    r"foreign_keys|user_version|application_id|encoding|"
    r"legacy_file_format|trusted_schema)\b",
    re.IGNORECASE)


def _db_path(user_id: int) -> Path:
    folder = Path(tempfile.gettempdir()) / "codearena_lab_db"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{int(user_id)}.sqlite3"


def _db_lock(user_id: int) -> threading.Lock:
    with _DB_LOCKS_GUARD:
        return _DB_LOCKS.setdefault(int(user_id), threading.Lock())


def _db_schema(conn: sqlite3.Connection) -> list[dict]:
    schema = []
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
    for (table,) in tables:
        columns = [{"name": row[1], "type": row[2] or ""}
                   for row in conn.execute(
                       f'PRAGMA table_info("{table}")').fetchall()]
        schema.append({"table": table, "columns": columns})
    return schema


def _split_sql(sql: str) -> list[str]:
    statements, buffer = [], ""
    for chunk in sql.split(";"):
        buffer = f"{buffer};{chunk}" if buffer else chunk
        if sqlite3.complete_statement(buffer + ";"):
            if buffer.strip():
                statements.append(buffer.strip())
            buffer = ""
    if buffer.strip():
        statements.append(buffer.strip())
    return statements


def _json_safe(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value


@router.post("/api/lab/db")
def lab_db(req: DbRequest, request: Request) -> dict:
    user = require_user(request)
    note = ("Ye tumhari apni SQLite file hai (server ke temp folder me) — "
            "reset karne par students/courses/enrollments ka sample data "
            "wapas aa jata hai. Ek baar me kai statements chal sakte "
            "hain; result aakhri SELECT ka dikhta hai. Rows 200 par cap "
            "hain. ATTACH aur khatarnak PRAGMA band hain.")
    result: dict = {"columns": [], "rows": [], "rowcount": 0,
                    "schema": [], "plan": [], "message": "",
                    "error": None, "note": note}
    if _DB_BLOCKED.search(req.sql):
        result["error"] = ("Ye statement band hai (ATTACH / DETACH / "
                           "khatarnak PRAGMA / load_extension allowed "
                           "nahi hai).")
        return result
    with _judge_slot(request, user), _db_lock(user["id"]):
        path = _db_path(user["id"])
        fresh = req.reset or not path.exists()
        if req.reset and path.exists():
            path.unlink()
        conn = sqlite3.connect(str(path), timeout=5)
        try:
            deadline = time.monotonic() + RUN_TIMEOUT
            conn.set_progress_handler(
                lambda: 1 if time.monotonic() > deadline else 0, 1000)

            def _authorizer(action, _p1, _p2, _db, _src):
                if action in (getattr(sqlite3, "SQLITE_ATTACH", -1),
                              getattr(sqlite3, "SQLITE_DETACH", -2)):
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            conn.set_authorizer(_authorizer)
            if fresh:
                conn.executescript(_DB_SAMPLE)
                conn.commit()
                result["message"] = ("Sample database tayyar hai: "
                                     "students, courses, enrollments.")
            statements = _split_sql(req.sql)
            last_select: str | None = None
            for statement in statements:
                cursor = conn.execute(statement)
                if cursor.description is not None:
                    result["columns"] = [d[0] for d in cursor.description]
                    fetched = cursor.fetchmany(_DB_ROW_CAP + 1)
                    truncated = len(fetched) > _DB_ROW_CAP
                    result["rows"] = [
                        [_json_safe(v) for v in row]
                        for row in fetched[:_DB_ROW_CAP]]
                    result["rowcount"] = len(result["rows"])
                    if truncated:
                        result["message"] = (
                            f"Sirf pehli {_DB_ROW_CAP} rows dikhai gayi "
                            "hain (aur bhi hain).")
                    if re.match(r"(?is)\s*(SELECT|WITH)\b", statement):
                        last_select = statement
                else:
                    result["columns"] = []
                    result["rows"] = []
                    result["rowcount"] = max(cursor.rowcount, 0)
                    last_select = None
            conn.commit()
            if statements and not result["message"]:
                result["message"] = "Ho gaya."
            if last_select:
                try:
                    plan_rows = conn.execute(
                        "EXPLAIN QUERY PLAN " + last_select).fetchall()
                    result["plan"] = [str(row[-1]) for row in plan_rows]
                except sqlite3.Error:
                    result["plan"] = []
            result["schema"] = _db_schema(conn)
        except sqlite3.Error as exc:
            conn.rollback()
            result["error"] = f"SQL error: {exc}"
            try:
                result["schema"] = _db_schema(conn)
            except sqlite3.Error:
                result["schema"] = []
        finally:
            conn.close()
    return result


# ==========================================================================
# 6. Transpile — Python subset -> JavaScript, both actually run
# ==========================================================================

_JS_PREAMBLE = r'''
// CodeArena lab: Python subset se generated JavaScript.
// Helpers Python semantics ke kareeb rakhte hain (print, truthiness,
// negative index, floor-mod). Float formatting JS jaisi hai:
// print(4/2) Python me "2.0", yahan "2" aayega.
const __stdinLines = __STDIN_LINES__;
let __stdinPos = 0;
function __input(prompt) {
  if (prompt !== undefined) process.stdout.write(__str(prompt));
  if (__stdinPos >= __stdinLines.length) throw new Error("EOFError: input khatm");
  return __stdinLines[__stdinPos++];
}
function __repr(v) {
  if (typeof v === "string") return "'" + v.replace(/\\/g, "\\\\").replace(/'/g, "\\'") + "'";
  return __str(v);
}
function __str(v) {
  if (v === true) return "True";
  if (v === false) return "False";
  if (v === null || v === undefined) return "None";
  if (Array.isArray(v)) return "[" + v.map(__repr).join(", ") + "]";
  if (v instanceof Set) return v.size ? "{" + [...v].map(__repr).join(", ") + "}" : "set()";
  if (typeof v === "object") return "{" + Object.entries(v).map(([k, val]) => __repr(k) + ": " + __repr(val)).join(", ") + "}";
  return String(v);
}
function __print(args, sep, end) {
  process.stdout.write(args.map(__str).join(sep === undefined ? " " : sep) + (end === undefined ? "\n" : end));
}
function __truthy(v) {
  if (v === null || v === undefined || v === false || v === 0 || v === "") return false;
  if (Array.isArray(v) || typeof v === "string") return v.length > 0;
  if (v instanceof Set) return v.size > 0;
  if (typeof v === "object") return Object.keys(v).length > 0;
  return true;
}
function __len(v) {
  if (typeof v === "string" || Array.isArray(v)) return v.length;
  if (v instanceof Set) return v.size;
  return Object.keys(v).length;
}
function __add(a, b) {
  if (Array.isArray(a) && Array.isArray(b)) return a.concat(b);
  if (typeof a === "number" && typeof b === "number") return a + b;
  if (typeof a === "string" && typeof b === "string") return a + b;
  throw new TypeError("unsupported operand types for +");
}
function __mul(a, b) {
  if (typeof a === "string" && typeof b === "number") return a.repeat(Math.max(0, b));
  if (typeof b === "string" && typeof a === "number") return b.repeat(Math.max(0, a));
  if (Array.isArray(a) && typeof b === "number") return Array.from({length: Math.max(0, b)}, () => a).flat();
  return a * b;
}
function __mod(a, b) { return ((a % b) + b) % b; }
function __idx(v, i) {
  if (Array.isArray(v) || typeof v === "string") return v[i < 0 ? v.length + i : i];
  return v[i];
}
function __setidx(v, i, value) {
  if (Array.isArray(v) && typeof i === "number" && i < 0) v[v.length + i] = value;
  else v[i] = value;
  return value;
}
function __slice(v, lo, hi, step) {
  const arr = typeof v === "string" ? v.split("") : Array.from(v);
  const n = arr.length, s = step === null || step === undefined ? 1 : step;
  let start = lo === null || lo === undefined ? (s > 0 ? 0 : n - 1) : (lo < 0 ? Math.max(0, n + lo) : Math.min(lo, n - (s < 0 ? 1 : 0)));
  let stop = hi === null || hi === undefined ? (s > 0 ? n : -1) : (hi < 0 ? n + hi : Math.min(hi, n));
  const out = [];
  if (s > 0) { for (let i = start; i < stop; i += s) out.push(arr[i]); }
  else { for (let i = start; i > stop; i += s) out.push(arr[i]); }
  return typeof v === "string" ? out.join("") : out;
}
function __range(a, b, step) {
  let start = 0, stop = a, s = step === undefined ? 1 : step;
  if (b !== undefined) { start = a; stop = b; }
  const out = [];
  if (s > 0) { for (let i = start; i < stop; i += s) { out.push(i); if (out.length > 1000000) throw new Error("range bahut bada"); } }
  else if (s < 0) { for (let i = start; i > stop; i += s) { out.push(i); if (out.length > 1000000) throw new Error("range bahut bada"); } }
  return out;
}
function __iter(v) {
  if (typeof v === "string") return v.split("");
  if (v instanceof Set) return [...v];
  if (Array.isArray(v)) return v;
  return Object.keys(v);
}
function __contains(container, item) {
  if (typeof container === "string") return container.includes(item);
  if (Array.isArray(container)) return container.includes(item);
  if (container instanceof Set) return container.has(item);
  return Object.prototype.hasOwnProperty.call(container, item);
}
function __int(v) {
  if (typeof v === "boolean") return v ? 1 : 0;
  if (typeof v === "string") { const n = parseInt(v.trim(), 10); if (Number.isNaN(n)) throw new Error("ValueError: int()"); return n; }
  return Math.trunc(v);
}
function __float(v) {
  if (typeof v === "boolean") return v ? 1 : 0;
  const n = Number(v);
  if (Number.isNaN(n)) throw new Error("ValueError: float()");
  return n;
}
function __sum(v, start) { return __iter(v).reduce((acc, x) => __add(acc, x), start === undefined ? 0 : start); }
function __minmax(args, pick) {
  const items = args.length === 1 ? __iter(args[0]) : args;
  return items.reduce((best, x) => (best === undefined || pick(x, best)) ? x : best, undefined);
}
function __sorted(v, reverse) {
  const out = __iter(v).slice();
  out.sort((a, b) => (typeof a === "number" && typeof b === "number") ? a - b : (__str(a) < __str(b) ? -1 : __str(a) > __str(b) ? 1 : 0));
  if (reverse) out.reverse();
  return out;
}
function __get(obj, key, fallback) {
  return Object.prototype.hasOwnProperty.call(obj, key) ? obj[key] : (fallback === undefined ? null : fallback);
}
function __split(s, sep) {
  if (sep === undefined || sep === null) return s.trim() === "" ? [] : s.trim().split(/\s+/);
  return s.split(sep);
}
function __remove(arr, value) {
  const i = arr.indexOf(value);
  if (i < 0) throw new Error("ValueError: list.remove(x): x not in list");
  arr.splice(i, 1);
}
function __count(v, value) { return __iter(v).filter(x => x === value).length; }
'''


class _Unsupported(Exception):
    def __init__(self, node: ast.AST):
        self.node = node
        super().__init__(type(node).__name__)


def _countable(node: ast.AST) -> bool:
    return not isinstance(node, (ast.Load, ast.Store, ast.Del,
                                 ast.operator, ast.unaryop, ast.boolop,
                                 ast.cmpop, ast.keyword, ast.arguments,
                                 ast.arg, ast.comprehension, ast.alias))


class _Transpiler:
    _BUILTINS = {"print", "len", "str", "int", "float", "bool", "abs",
                 "min", "max", "sum", "input", "range", "list", "dict",
                 "set", "tuple", "sorted", "reversed", "enumerate",
                 "zip", "round", "chr", "ord"}
    _MATH = {"sqrt": "Math.sqrt", "floor": "Math.floor",
             "ceil": "Math.ceil", "pi": "Math.PI", "e": "Math.E",
             "pow": "Math.pow", "fabs": "Math.abs"}

    def __init__(self, tree: ast.Module):
        self.tree = tree
        self.unsupported: list[dict] = []
        self.unsupported_nodes = 0
        self.total_nodes = sum(1 for n in ast.walk(tree) if _countable(n))
        self.scopes: list[set[str]] = [set()]
        self.lines: list[str] = []

    # -- scope helpers -------------------------------------------------
    def _declare(self, name: str) -> bool:
        """True if this is the first assignment in the current scope."""
        if name in self.scopes[-1]:
            return False
        self.scopes[-1].add(name)
        return True

    # -- statements ----------------------------------------------------
    def generate(self) -> str:
        self._block(self.tree.body, 0)
        return "\n".join(self.lines) + "\n"

    def _block(self, stmts: list[ast.stmt], indent: int) -> None:
        if not stmts:
            self.lines.append("  " * indent + "/* pass */")
            return
        for stmt in stmts:
            try:
                self._stmt(stmt, indent)
            except _Unsupported as exc:
                node = exc.node
                self.unsupported_nodes += sum(
                    1 for n in ast.walk(stmt) if _countable(n))
                if len(self.unsupported) < 50:
                    self.unsupported.append({
                        "line": getattr(node, "lineno",
                                        getattr(stmt, "lineno", 1)),
                        "construct": type(node).__name__})
                self.lines.append(
                    "  " * indent +
                    f"// unsupported: {type(node).__name__} "
                    f"(line {getattr(stmt, 'lineno', '?')})")

    def _emit(self, indent: int, text: str) -> None:
        self.lines.append("  " * indent + text)

    def _target_names(self, target: ast.expr) -> list[str]:
        if isinstance(target, ast.Name):
            return [target.id]
        if isinstance(target, (ast.Tuple, ast.List)):
            names: list[str] = []
            for elt in target.elts:
                names += self._target_names(elt)
            return names
        return []

    def _assign_target(self, target: ast.expr, value_js: str,
                       indent: int) -> None:
        if isinstance(target, ast.Name):
            prefix = "let " if self._declare(target.id) else ""
            self._emit(indent, f"{prefix}{target.id} = {value_js};")
        elif isinstance(target, (ast.Tuple, ast.List)):
            names = []
            for elt in target.elts:
                if not isinstance(elt, ast.Name):
                    raise _Unsupported(elt)
                names.append(elt.id)
            fresh = [n for n in names if self._declare(n)]
            if fresh:
                self._emit(indent, "let " + ", ".join(fresh) + ";")
            self._emit(indent,
                       f"[{', '.join(names)}] = {value_js};")
        elif isinstance(target, ast.Subscript):
            obj = self._expr(target.value)
            index = self._expr(target.slice)
            self._emit(indent, f"__setidx({obj}, {index}, {value_js});")
        else:
            raise _Unsupported(target)

    def _stmt(self, stmt: ast.stmt, indent: int) -> None:
        if isinstance(stmt, ast.Assign):
            value_js = self._expr(stmt.value)
            if len(stmt.targets) == 1:
                self._assign_target(stmt.targets[0], value_js, indent)
            else:
                names: list[str] = []
                for target in stmt.targets:
                    if not isinstance(target, ast.Name):
                        raise _Unsupported(target)
                    names.append(target.id)
                fresh = [n for n in names if self._declare(n)]
                if fresh:
                    self._emit(indent, "let " + ", ".join(fresh) + ";")
                self._emit(indent, " = ".join(names) + f" = {value_js};")
        elif isinstance(stmt, ast.AnnAssign):
            if stmt.value is not None:
                self._assign_target(stmt.target, self._expr(stmt.value),
                                    indent)
            elif isinstance(stmt.target, ast.Name) \
                    and self._declare(stmt.target.id):
                self._emit(indent, f"let {stmt.target.id};")
        elif isinstance(stmt, ast.AugAssign):
            if not isinstance(stmt.target, ast.Name):
                raise _Unsupported(stmt.target)
            name = stmt.target.id
            self._declare(name)
            value_js = self._expr(stmt.value)
            op = type(stmt.op)
            if op is ast.Add:
                rhs = f"__add({name}, {value_js})"
            elif op is ast.Mult:
                rhs = f"__mul({name}, {value_js})"
            elif op is ast.Mod:
                rhs = f"__mod({name}, {value_js})"
            elif op is ast.FloorDiv:
                rhs = f"Math.floor({name} / {value_js})"
            elif op is ast.Pow:
                rhs = f"({name} ** {value_js})"
            elif op in (ast.Sub, ast.Div, ast.BitOr, ast.BitAnd,
                        ast.BitXor, ast.LShift, ast.RShift):
                symbol = {ast.Sub: "-", ast.Div: "/", ast.BitOr: "|",
                          ast.BitAnd: "&", ast.BitXor: "^",
                          ast.LShift: "<<", ast.RShift: ">>"}[op]
                rhs = f"({name} {symbol} {value_js})"
            else:
                raise _Unsupported(stmt)
            self._emit(indent, f"{name} = {rhs};")
        elif isinstance(stmt, ast.Expr):
            self._emit(indent, f"{self._expr(stmt.value)};")
        elif isinstance(stmt, ast.If):
            self._emit(indent, f"if (__truthy({self._expr(stmt.test)})) {{")
            self._block(stmt.body, indent + 1)
            if len(stmt.orelse) == 1 and isinstance(stmt.orelse[0], ast.If):
                # elif: reuse the nested if as an else-if chain. The
                # nested _stmt emits its own if; wrap by hand.
                nested = stmt.orelse[0]
                self._emit(indent,
                           f"}} else if (__truthy({self._expr(nested.test)})) {{")
                self._block(nested.body, indent + 1)
                self._else_tail(nested.orelse, indent)
            elif stmt.orelse:
                self._emit(indent, "} else {")
                self._block(stmt.orelse, indent + 1)
                self._emit(indent, "}")
            else:
                self._emit(indent, "}")
        elif isinstance(stmt, ast.For):
            iter_js = self._expr(stmt.iter)
            if isinstance(stmt.target, ast.Name):
                var = stmt.target.id
                self._declare(var)
                binding = var
            elif isinstance(stmt.target, (ast.Tuple, ast.List)):
                names = self._target_names(stmt.target)
                if len(names) != len(stmt.target.elts):
                    raise _Unsupported(stmt.target)
                for n in names:
                    self._declare(n)
                binding = "[" + ", ".join(names) + "]"
            else:
                raise _Unsupported(stmt.target)
            if stmt.orelse:
                raise _Unsupported(stmt)
            self._emit(indent, f"for (let {binding} of __iter({iter_js})) {{")
            self._block(stmt.body, indent + 1)
            self._emit(indent, "}")
        elif isinstance(stmt, ast.While):
            if stmt.orelse:
                raise _Unsupported(stmt)
            self._emit(indent,
                       f"while (__truthy({self._expr(stmt.test)})) {{")
            self._block(stmt.body, indent + 1)
            self._emit(indent, "}")
        elif isinstance(stmt, ast.FunctionDef):
            if stmt.decorator_list:
                raise _Unsupported(stmt)
            params: list[str] = []
            defaults = [None] * (len(stmt.args.args)
                                 - len(stmt.args.defaults)) \
                + list(stmt.args.defaults)
            for arg, default in zip(stmt.args.args, defaults):
                if default is not None:
                    params.append(f"{arg.arg} = {self._expr(default)}")
                else:
                    params.append(arg.arg)
            if stmt.args.vararg:
                params.append("..." + stmt.args.vararg.arg)
            if stmt.args.kwonlyargs or stmt.args.kwarg:
                raise _Unsupported(stmt)
            self._declare(stmt.name)
            self._emit(indent,
                       f"function {stmt.name}({', '.join(params)}) {{")
            scope = {a.arg for a in stmt.args.args}
            if stmt.args.vararg:
                scope.add(stmt.args.vararg.arg)
            self.scopes.append(scope)
            try:
                self._block(stmt.body, indent + 1)
            finally:
                self.scopes.pop()
            self._emit(indent, "}")
        elif isinstance(stmt, ast.Return):
            value = self._expr(stmt.value) if stmt.value else "null"
            self._emit(indent, f"return {value};")
        elif isinstance(stmt, ast.Break):
            self._emit(indent, "break;")
        elif isinstance(stmt, ast.Continue):
            self._emit(indent, "continue;")
        elif isinstance(stmt, ast.Pass):
            self._emit(indent, "/* pass */")
        elif isinstance(stmt, (ast.Global, ast.Nonlocal)):
            for name in stmt.names:
                self.scopes[-1].add(name)
            self._emit(indent, f"/* {type(stmt).__name__.lower()} "
                               f"{', '.join(stmt.names)} */")
        elif isinstance(stmt, ast.Import):
            if all(a.name == "math" for a in stmt.names):
                self._emit(indent, "/* import math -> Math */")
            else:
                raise _Unsupported(stmt)
        elif isinstance(stmt, ast.ImportFrom):
            if stmt.module == "math" and all(
                    a.name in self._MATH for a in stmt.names):
                self._emit(indent, "/* from math import ... -> Math */")
            else:
                raise _Unsupported(stmt)
        else:
            raise _Unsupported(stmt)

    def _else_tail(self, orelse: list[ast.stmt], indent: int) -> None:
        if len(orelse) == 1 and isinstance(orelse[0], ast.If):
            nested = orelse[0]
            self._emit(indent,
                       f"}} else if (__truthy({self._expr(nested.test)})) {{")
            self._block(nested.body, indent + 1)
            self._else_tail(nested.orelse, indent)
        elif orelse:
            self._emit(indent, "} else {")
            self._block(orelse, indent + 1)
            self._emit(indent, "}")
        else:
            self._emit(indent, "}")

    # -- expressions ---------------------------------------------------
    def _expr(self, node: ast.expr) -> str:
        if isinstance(node, ast.Constant):
            value = node.value
            if value is True:
                return "true"
            if value is False:
                return "false"
            if value is None:
                return "null"
            if isinstance(value, (int, float)):
                return repr(value)
            if isinstance(value, str):
                return json.dumps(value)
            raise _Unsupported(node)
        if isinstance(node, ast.Name):
            if node.id in self._MATH and node.id not in self.scopes[-1]:
                return self._MATH[node.id]
            return node.id
        if isinstance(node, ast.BinOp):
            left, right = self._expr(node.left), self._expr(node.right)
            op = type(node.op)
            if op is ast.Add:
                return f"__add({left}, {right})"
            if op is ast.Mult:
                return f"__mul({left}, {right})"
            if op is ast.Mod:
                return f"__mod({left}, {right})"
            if op is ast.FloorDiv:
                return f"Math.floor({left} / {right})"
            if op is ast.Pow:
                return f"({left} ** {right})"
            symbol = {ast.Sub: "-", ast.Div: "/", ast.BitOr: "|",
                      ast.BitAnd: "&", ast.BitXor: "^",
                      ast.LShift: "<<", ast.RShift: ">>"}.get(op)
            if symbol is None:
                raise _Unsupported(node)
            return f"({left} {symbol} {right})"
        if isinstance(node, ast.UnaryOp):
            operand = self._expr(node.operand)
            if isinstance(node.op, ast.Not):
                return f"(!__truthy({operand}))"
            if isinstance(node.op, ast.USub):
                return f"(-{operand})"
            if isinstance(node.op, ast.UAdd):
                return f"(+{operand})"
            if isinstance(node.op, ast.Invert):
                return f"(~{operand})"
            raise _Unsupported(node)
        if isinstance(node, ast.BoolOp):
            parts = [self._expr(v) for v in node.values]
            result = parts[-1]
            for part in reversed(parts[:-1]):
                if isinstance(node.op, ast.And):
                    result = f"(__truthy({part}) ? {result} : {part})"
                else:
                    result = f"(__truthy({part}) ? {part} : {result})"
            return result
        if isinstance(node, ast.Compare):
            operands = [self._expr(node.left)] + \
                [self._expr(c) for c in node.comparators]
            checks = []
            for i, op in enumerate(node.ops):
                left, right = operands[i], operands[i + 1]
                if isinstance(op, ast.In):
                    checks.append(f"__contains({right}, {left})")
                elif isinstance(op, ast.NotIn):
                    checks.append(f"(!__contains({right}, {left}))")
                elif isinstance(op, (ast.Is, ast.Eq)):
                    checks.append(f"({left} === {right})")
                elif isinstance(op, (ast.IsNot, ast.NotEq)):
                    checks.append(f"({left} !== {right})")
                elif isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
                    symbol = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">",
                              ast.GtE: ">="}[type(op)]
                    checks.append(f"({left} {symbol} {right})")
                else:
                    raise _Unsupported(node)
            return "(" + " && ".join(checks) + ")"
        if isinstance(node, ast.IfExp):
            return (f"(__truthy({self._expr(node.test)}) ? "
                    f"{self._expr(node.body)} : {self._expr(node.orelse)})")
        if isinstance(node, (ast.List, ast.Tuple)):
            items = ", ".join(self._expr(e) for e in node.elts)
            return f"[{items}]"
        if isinstance(node, ast.Set):
            items = ", ".join(self._expr(e) for e in node.elts)
            return f"new Set([{items}])"
        if isinstance(node, ast.Dict):
            pairs = []
            for key, value in zip(node.keys, node.values):
                if key is None:
                    raise _Unsupported(node)
                if isinstance(key, ast.Constant) and isinstance(
                        key.value, (str, int, float)):
                    key_js = json.dumps(str(key.value)) \
                        if isinstance(key.value, str) else repr(key.value)
                else:
                    key_js = f"[{self._expr(key)}]"
                pairs.append(f"{key_js}: {self._expr(value)}")
            return "{" + ", ".join(pairs) + "}"
        if isinstance(node, ast.Subscript):
            obj = self._expr(node.value)
            if isinstance(node.slice, ast.Slice):
                sl = node.slice
                lo = self._expr(sl.lower) if sl.lower else "null"
                hi = self._expr(sl.upper) if sl.upper else "null"
                step = self._expr(sl.step) if sl.step else "null"
                return f"__slice({obj}, {lo}, {hi}, {step})"
            return f"__idx({obj}, {self._expr(node.slice)})"
        if isinstance(node, ast.JoinedStr):
            parts = ["`"]
            for value in node.values:
                if isinstance(value, ast.Constant):
                    text = str(value.value).replace("\\", "\\\\") \
                        .replace("`", "\\`").replace("${", "\\${")
                    parts.append(text)
                elif isinstance(value, ast.FormattedValue):
                    if value.format_spec is not None:
                        raise _Unsupported(value)
                    inner = self._expr(value.value)
                    if value.conversion == 114:      # !r
                        parts.append(f"${{__repr({inner})}}")
                    else:
                        parts.append(f"${{__str({inner})}}")
                else:
                    raise _Unsupported(value)
            parts.append("`")
            return "".join(parts)
        if isinstance(node, ast.ListComp):
            if len(node.generators) != 1 or node.generators[0].is_async:
                raise _Unsupported(node)
            gen = node.generators[0]
            if not isinstance(gen.target, ast.Name):
                raise _Unsupported(gen.target)
            var = gen.target.id
            iter_js = self._expr(gen.iter)
            self.scopes.append(set(self.scopes[-1]) | {var})
            try:
                elt_js = self._expr(node.elt)
                conds = [self._expr(c) for c in gen.ifs]
            finally:
                self.scopes.pop()
            result = f"__iter({iter_js})"
            for cond in conds:
                result += f".filter({var} => __truthy({cond}))"
            result += f".map({var} => {elt_js})"
            return result
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) \
                    and node.value.id == "math" \
                    and node.attr in self._MATH:
                return self._MATH[node.attr]
            return f"{self._expr(node.value)}.{node.attr}"
        if isinstance(node, ast.Call):
            return self._call(node)
        raise _Unsupported(node)

    def _call(self, node: ast.Call) -> str:
        func = node.func
        args = [self._expr(a) for a in node.args]
        kwargs = {kw.arg: self._expr(kw.value) for kw in node.keywords
                  if kw.arg is not None}
        if len(kwargs) != len(node.keywords):
            raise _Unsupported(node)   # **kwargs
        if isinstance(func, ast.Name):
            name = func.id
            if name in self._MATH and name not in self.scopes[-1]:
                return f"{self._MATH[name]}({', '.join(args)})"
            if name == "print":
                sep = kwargs.pop("sep", "undefined")
                end = kwargs.pop("end", "undefined")
                if kwargs:
                    raise _Unsupported(node)
                return f"__print([{', '.join(args)}], {sep}, {end})"
            if kwargs and not (name == "sorted"
                               and set(kwargs) <= {"reverse"}):
                raise _Unsupported(node)
            simple = {
                "len": lambda: f"__len({args[0]})",
                "str": lambda: f"__str({args[0] if args else chr(34)*2})",
                "int": lambda: f"__int({args[0]})" if args else "0",
                "float": lambda: f"__float({args[0]})" if args else "0",
                "bool": lambda: f"__truthy({args[0]})" if args else "false",
                "abs": lambda: f"Math.abs({args[0]})",
                "input": lambda: f"__input({args[0] if args else ''})",
                "range": lambda: f"__range({', '.join(args)})",
                "list": lambda: f"__iter({args[0]})" if args else "[]",
                "tuple": lambda: f"__iter({args[0]})" if args else "[]",
                "dict": lambda: "{}",
                "set": lambda: f"new Set(__iter({args[0]}))" if args
                else "new Set()",
                "sum": lambda: f"__sum({', '.join(args)})",
                "min": lambda: f"__minmax([{', '.join(args)}], (x, b) => x < b)",
                "max": lambda: f"__minmax([{', '.join(args)}], (x, b) => x > b)",
                "sorted": lambda: "__sorted({}, {})".format(
                    args[0], kwargs.get("reverse", "false")),
                "reversed": lambda: f"__iter({args[0]}).slice().reverse()",
                "enumerate": lambda: "__iter({}).map((v, i) => [i + {}, v])"
                .format(args[0], args[1] if len(args) > 1 else "0"),
                "zip": lambda: "__iter({0}).map((v, i) => [{1}])".format(
                    args[0],
                    ", ".join(f"__iter({a})[i]" for a in args)),
                "round": lambda: ("Math.round({})".format(args[0])
                                  if len(args) == 1 else
                                  "(Math.round({} * 10 ** {}) / 10 ** {})"
                                  .format(args[0], args[1], args[1])),
                "chr": lambda: f"String.fromCharCode({args[0]})",
                "ord": lambda: f"{args[0]}.charCodeAt(0)",
            }
            if name in simple:
                try:
                    return simple[name]()
                except IndexError:
                    raise _Unsupported(node) from None
            if name in self._BUILTINS:
                raise _Unsupported(node)
            return f"{name}({', '.join(args)})"
        if isinstance(func, ast.Attribute):
            obj = self._expr(func.value)
            method = func.attr
            if kwargs:
                raise _Unsupported(node)
            joined = ", ".join(args)
            mapping = {
                "append": f"{obj}.push({joined})",
                "extend": f"{obj}.push(...__iter({args[0]}))" if args else None,
                "insert": f"{obj}.splice({args[0]}, 0, {args[1]})"
                if len(args) == 2 else None,
                "pop": (f"{obj}.pop()" if not args else
                        f"{obj}.splice({args[0]}, 1)[0]"),
                "remove": f"__remove({obj}, {args[0]})" if args else None,
                "index": f"{obj}.indexOf({args[0]})" if args else None,
                "count": f"__count({obj}, {args[0]})" if args else None,
                "sort": f"__sorted({obj}, false).forEach((v, i) => {obj}[i] = v)",
                "reverse": f"{obj}.reverse()",
                "upper": f"{obj}.toUpperCase()",
                "lower": f"{obj}.toLowerCase()",
                "title": None,
                "strip": f"{obj}.trim()",
                "lstrip": f"{obj}.replace(/^\\s+/, '')",
                "rstrip": f"{obj}.replace(/\\s+$/, '')",
                "split": f"__split({obj}, {args[0] if args else 'null'})",
                "join": f"__iter({args[0]}).map(__str).join({obj})"
                if args else None,
                "replace": f"{obj}.replaceAll({joined})",
                "startswith": f"{obj}.startsWith({joined})",
                "endswith": f"{obj}.endsWith({joined})",
                "find": f"{obj}.indexOf({joined})",
                "isdigit": f"/^\\d+$/.test({obj})",
                "isalpha": f"/^[A-Za-z]+$/.test({obj})",
                "keys": f"Object.keys({obj})",
                "values": f"Object.values({obj})",
                "items": f"Object.entries({obj})",
                "get": f"__get({obj}, {joined})",
                "add": f"{obj}.add({joined})",
                "discard": f"{obj}.delete({joined})",
            }
            if method in mapping and mapping[method] is not None:
                return mapping[method]
            raise _Unsupported(node)
        raise _Unsupported(node)


@router.post("/api/lab/transpile")
def lab_transpile(req: StdinCodeRequest, request: Request) -> dict:
    user = require_user(request)
    note = ("Python ke common subset ka JavaScript bana hai: assign, "
            "print, if/elif/else, for-range, while, function, list/dict, "
            "f-string, input() (stdin lines se). Class/try/import "
            "(math chhod ke)/lambda jaise constructs unsupported list me "
            "aate hain. Dono version asal me run karke output compare "
            "hua hai. Ek jaani hui limit: float formatting JS jaisi hai "
            "(print(4/2) Python me 2.0, JS me 2).")
    try:
        tree = ast.parse(req.code)
    except SyntaxError as exc:
        return {"javascript": "", "coverage_pct": 0.0, "unsupported": [],
                "python_output": "", "js_output": "", "match": False,
                "note": note,
                "error": f"SyntaxError (line {exc.lineno}): {exc.msg}"}
    transpiler = _Transpiler(tree)
    body_js = transpiler.generate()
    coverage = round(
        100.0 * (transpiler.total_nodes - transpiler.unsupported_nodes)
        / transpiler.total_nodes, 1) if transpiler.total_nodes else 100.0
    preamble = _JS_PREAMBLE.replace(
        "__STDIN_LINES__", json.dumps(req.stdin.splitlines()))
    javascript = preamble + "\n" + body_js
    with _judge_slot(request, user):
        py_run = _run_sandboxed({"solution.py": req.code},
                                [_python_cmd(), "solution.py"],
                                stdin=req.stdin, timeout=RUN_TIMEOUT)
        if shutil.which("node"):
            js_run = _run_sandboxed({"main.js": javascript},
                                    ["node", "main.js"],
                                    stdin=req.stdin, timeout=RUN_TIMEOUT,
                                    language_key="javascript")
        else:
            js_run = None
    python_output = _cap_text(py_run["stdout"])
    error = None
    if py_run["timed_out"]:
        error = "Python version 5 second me khatm nahi hua."
    elif py_run["returncode"] != 0:
        error = "Python error: " + _cap_text(
            py_run["stderr"].strip().splitlines()[-1]
            if py_run["stderr"].strip() else "runtime error", 500)
    if js_run is None:
        js_output = ""
        note += " Is server par Node.js nahi hai, isliye JS run nahi hua."
        if error is None:
            error = "Node.js unavailable — JS output verify nahi hua."
    else:
        js_output = _cap_text(js_run["stdout"])
        if error is None and js_run["timed_out"]:
            error = "JavaScript version 5 second me khatm nahi hua."
        elif error is None and js_run["returncode"] != 0:
            error = "JavaScript error: " + _cap_text(
                js_run["stderr"].strip().splitlines()[-1]
                if js_run["stderr"].strip() else "runtime error", 500)
    match = (error is None
             and judge_engine.normalize(python_output)
             == judge_engine.normalize(js_output))
    return {"javascript": javascript, "coverage_pct": coverage,
            "unsupported": transpiler.unsupported,
            "python_output": python_output, "js_output": js_output,
            "match": match, "note": note, "error": error}


# ==========================================================================
# 7. Concurrency — thread events + shared-global race heuristic
# ==========================================================================

_MUTATING_METHODS = {"append", "extend", "insert", "pop", "remove",
                     "clear", "add", "discard", "update", "sort",
                     "reverse", "setdefault"}


def _global_write_map(tree: ast.Module) -> dict[int, list[str]]:
    """line -> global variable names written on that line (AST)."""
    globals_: set[str] = set()
    scopes: list[dict] = []   # {start,end,locals,kind}

    def module_assigns(stmts: list[ast.stmt]) -> None:
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                continue
            for node in ast.walk(stmt):
                if isinstance(node, ast.Name) and isinstance(
                        node.ctx, ast.Store):
                    globals_.add(node.id)

    module_assigns(tree.body)
    for node in ast.walk(tree):
        if isinstance(node, ast.Global):
            globals_.update(node.names)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            locals_: set[str] = {a.arg for a in
                                 node.args.posonlyargs + node.args.args
                                 + node.args.kwonlyargs}
            if node.args.vararg:
                locals_.add(node.args.vararg.arg)
            if node.args.kwarg:
                locals_.add(node.args.kwarg.arg)
            declared_global: set[str] = set()
            for inner in ast.walk(node):
                if isinstance(inner, ast.Name) and isinstance(
                        inner.ctx, ast.Store):
                    locals_.add(inner.id)
                elif isinstance(inner, (ast.Global, ast.Nonlocal)):
                    declared_global.update(inner.names)
            scopes.append({"start": node.lineno,
                           "end": node.end_lineno or node.lineno,
                           "locals": locals_ - declared_global,
                           "kind": "function"})
        elif isinstance(node, ast.ClassDef):
            scopes.append({"start": node.lineno,
                           "end": node.end_lineno or node.lineno,
                           "locals": set(), "kind": "class"})

    def is_global_write(name: str, line: int) -> bool:
        if name not in globals_:
            return False
        enclosing = [s for s in scopes if s["start"] <= line <= s["end"]]
        if not enclosing:
            return True
        innermost = min(enclosing, key=lambda s: s["end"] - s["start"])
        if innermost["kind"] == "class":
            return False
        return name not in innermost["locals"]

    write_map: dict[int, set[str]] = {}

    def record(name: str, line: int) -> None:
        if is_global_write(name, line):
            write_map.setdefault(line, set()).add(name)

    def target_names(target: ast.expr) -> list[str]:
        if isinstance(target, ast.Name):
            return [target.id]
        if isinstance(target, ast.Subscript) and isinstance(
                target.value, ast.Name):
            return [target.value.id]
        if isinstance(target, ast.Attribute) and isinstance(
                target.value, ast.Name):
            return [target.value.id]
        if isinstance(target, (ast.Tuple, ast.List)):
            names: list[str] = []
            for elt in target.elts:
                names += target_names(elt)
            return names
        return []

    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Assign):
            for target in node.targets:
                for name in target_names(target):
                    record(name, line)
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign, ast.For,
                               ast.AsyncFor)):
            for name in target_names(node.target):
                record(name, line)
        elif isinstance(node, ast.Call) and isinstance(
                node.func, ast.Attribute) \
                and node.func.attr in _MUTATING_METHODS \
                and isinstance(node.func.value, ast.Name):
            record(node.func.value.id, line)
    return {line: sorted(names) for line, names in write_map.items()}


_CONCURRENCY_RUNNER = r'''
import json, sys, threading, time, traceback

with open("config.json", encoding="utf-8") as fh:
    config = json.load(fh)
WRITE_MAP = {int(k): v for k, v in config["write_map"].items()}
USER_FILE = "user_code.py"
MAX_EVENTS = 500

start = time.monotonic()
events = []
writes = []
threads = {}
lock = threading.Lock()
main_ident = threading.get_ident()
threads[main_ident] = {"id": main_ident, "name": "MainThread"}
workers_alive = [0]
truncated = [False]
last_line_at = {}
namespace = {"__name__": "__main__", "__file__": USER_FILE}
error_text = [None]

def dump():
    try:
        with open("result.json", "w", encoding="utf-8") as fh:
            json.dump({"events": events, "writes": writes,
                       "threads": list(threads.values()),
                       "error": error_text[0],
                       "truncated": truncated[0]}, fh)
    except OSError:
        pass

def record(event, line, detail):
    ident = threading.get_ident()
    name = threading.current_thread().name
    with lock:
        if ident not in threads:
            threads[ident] = {"id": ident, "name": name}
        if len(events) >= MAX_EVENTS:
            truncated[0] = True
            return
        events.append({
            "t_ms": int(round((time.monotonic() - start) * 1000)),
            "thread": name, "event": event, "line": line,
            "detail": detail, "_tid": ident})
        if len(events) % 25 == 0:
            dump()

def any_lock_held():
    for value in list(namespace.values()):
        if type(value).__name__ in ("lock", "Lock", "RLock"):
            try:
                if value.locked():
                    return True
            except Exception:
                pass
    return False

def tracer(frame, event, arg):
    if frame.f_code.co_filename != USER_FILE:
        return None
    if event == "line":
        line = frame.f_lineno
        ident = threading.get_ident()
        now = time.monotonic()
        written = WRITE_MAP.get(line, [])
        # Sample line events (busy loops) but never sample away a
        # shared-global write.
        if written or now - last_line_at.get(ident, 0) >= 0.0005:
            last_line_at[ident] = now
            record("line", line, "")
        for var in written:
            is_main = ident == main_ident
            if is_main and workers_alive[0] == 0:
                continue  # module-level initialisation, not a race
            held = any_lock_held()
            with lock:
                writes.append({"variable": var,
                               "thread": threading.current_thread().name,
                               "line": line, "locked": held})
            record("write", line,
                   var + (" (lock ke andar)" if held else " (bina lock)"))
    return tracer

_RealThread = threading.Thread

class TracedThread(_RealThread):
    def run(self):
        with lock:
            workers_alive[0] += 1
            threads[threading.get_ident()] = {
                "id": threading.get_ident(), "name": self.name}
        record("thread_start", 0, self.name + " shuru hua")
        try:
            super().run()
        finally:
            record("thread_end", 0, self.name + " khatm hua")
            with lock:
                workers_alive[0] -= 1
            dump()

threading.Thread = TracedThread

def excepthook(args):
    record("error", 0, "".join(traceback.format_exception(
        args.exc_type, args.exc_value, args.exc_traceback))[-1000:])

threading.excepthook = excepthook

with open(USER_FILE, encoding="utf-8") as fh:
    source = fh.read()
threading.settrace(tracer)
sys.settrace(tracer)
try:
    exec(compile(source, USER_FILE, "exec"), namespace)
except BaseException:
    error_text[0] = traceback.format_exc(limit=5)[-4000:]
    record("error", 0, error_text[0].strip().splitlines()[-1]
           if error_text[0].strip() else "error")
finally:
    sys.settrace(None)
    threading.settrace(None)
    dump()
'''


@router.post("/api/lab/concurrency")
def lab_concurrency(req: StdinCodeRequest, request: Request) -> dict:
    user = require_user(request)
    note = ("Thread events sys.settrace se aaye hain; line events "
            "sampled hain aur kul events 500 par cap hain. Race "
            "detection heuristic hai: shared global ko 2 ya zyada "
            "threads bina lock (koi Lock held nahi) likhein to race "
            "flag hota hai — lock kisi list/dict ke andar rakha ho to "
            "ye pehchan nahi payega.")
    try:
        tree = ast.parse(req.code)
    except SyntaxError as exc:
        return {"threads": [], "events": [], "races": [], "output": "",
                "error": f"SyntaxError (line {exc.lineno}): {exc.msg}",
                "note": note}
    write_map = _global_write_map(tree)
    with _judge_slot(request, user):
        run = _run_sandboxed(
            {"user_code.py": req.code,
             "config.json": json.dumps(
                 {"write_map": {str(k): v for k, v in write_map.items()}}),
             "runner.py": _CONCURRENCY_RUNNER},
            [_python_cmd(), "runner.py"], stdin=req.stdin,
            timeout=RUN_TIMEOUT)
    parsed: dict = {}
    raw = run["result_files"].get("result.json")
    if raw:
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = {}
    events = parsed.get("events", [])
    counts: dict[int, int] = {}
    for event in events:
        counts[event.get("_tid")] = counts.get(event.get("_tid"), 0) + 1
        event.pop("_tid", None)
    threads = [{"id": t["id"], "name": t["name"],
                "events": counts.get(t["id"], 0)}
               for t in parsed.get("threads", [])]
    # Race heuristic: same global written unlocked by >= 2 threads.
    unlocked: dict[str, set[str]] = {}
    for write in parsed.get("writes", []):
        if not write.get("locked"):
            unlocked.setdefault(write["variable"], set()).add(
                write["thread"])
    races = []
    for variable, names in sorted(unlocked.items()):
        if len(names) >= 2:
            races.append({
                "variable": variable, "threads": sorted(names),
                "detail": (f"'{variable}' ko {len(names)} threads "
                           f"({', '.join(sorted(names))}) bina lock ke "
                           "likh rahe hain — race condition ho sakti "
                           "hai, value kabhi bhi galat ho sakti hai. "
                           "threading.Lock se is hisse ko guard karo.")})
    error = parsed.get("error")
    if run["timed_out"]:
        error = ("Timeout: program 5 second me khatm nahi hua "
                 "(deadlock ya infinite loop ho sakta hai).")
    elif error is None and run["returncode"] not in (0, None):
        error = _cap_text(run["stderr"].strip(), 2000) or "Runtime error"
    if parsed.get("truncated"):
        note += " Events 500 ki cap par kat gaye."
    return {"threads": threads, "events": events, "races": races,
            "output": _cap_text(run["stdout"]), "error": error,
            "note": note}
