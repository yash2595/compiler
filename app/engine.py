"""CodeArena v12 engine layer: see inside the machine.

Contract (frontend builds against exactly this):
  POST /api/engine/assembly {code, language, opt?:"O2"}
      -> {language, tool, kind:"assembly|bytecode|ir", assembly,
          mapping:[{source_line, source, assembly:[str]}],
          instruction_count, note, error}
  POST /api/engine/optimize {code, language, stdin}
      -> {language, levels:[{level, compile_ms, run_ms, binary_bytes,
          instructions, stdout, error}], summary, note}
  POST /api/engine/sanitize {code, language, stdin}
      -> {language, clean, findings:[{kind, summary, detail, line}],
          stdout, stderr, exit_code, note}
  POST /api/engine/profile  {code, language, stdin}
      -> {language, coverage:[{line, hits}], coverage_pct,
          executable_lines, covered_lines,
          top_functions:[{name, calls, total_ms, self_ms}],
          stdout, error, note}
  POST /api/engine/wasm     {code, language}
      -> {available, wasm_base64, wasm_bytes, exports, note, error}
  GET  /api/engine/status
      -> {sandbox:{mode, network_blocked, rlimits, env_scrubbed,
          process_group_kill}, cache:{hits, misses, entries, bytes,
          max_entries}, limits:{...}, toolchains:[...],
          admin: null | {queue:{...}, cache:{...}}}

Everything requires login; every endpoint that compiles or runs code
goes through the shared judge rate limiter and the judge sandbox
(scrubbed env, rlimits, own process group, capped output). Where a
language honestly cannot do something (JS/JVM optimisation levels,
sanitizers outside C/C++, WASM for interpreted languages) the response
says so in ``note`` instead of faking numbers.
"""

from __future__ import annotations

import base64
import dis
import json
import marshal
import math
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from . import auth as auth_mod
from . import db
from . import detect as detect_mod
from . import judge as judge_engine
from . import security as security_mod

router = APIRouter()

CODE_CAP = 100_000
STDIN_CAP = 50_000
ASSEMBLY_CAP = 256 * 1024       # chars of assembly text returned
MAPPING_CAP = 2_000             # source lines in the mapping
WASM_CAP_BYTES = 2 * 1024 * 1024
TOOL_OUTPUT_CAP = 2 * 1024 * 1024   # objdump/javap/node bytecode capture

_LANG_ALIASES = {
    "python": "python", "python3": "python", "py": "python",
    "javascript": "javascript", "js": "javascript", "node": "javascript",
    "cpp": "cpp", "c++": "cpp", "cxx": "cpp",
    "c": "c", "java": "java",
}
_C_LIKE = ("c", "cpp")
_COMPILER = {"c": "gcc", "cpp": "g++"}
_STD = {"c": "-std=c11", "cpp": "-std=c++17"}
_FILENAME = {"python": "solution.py", "javascript": "solution.js",
             "cpp": "solution.cpp", "c": "solution.c", "java": "Main.java"}


# --------------------------------------------------------------------------
# Auth (same pattern as app/core.py — no circular import from main)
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

class AssemblyRequest(BaseModel):
    code: str = Field(max_length=CODE_CAP)
    language: str = Field(default="auto", max_length=32)
    opt: str = Field(default="O2", max_length=8)


class RunRequest(BaseModel):
    code: str = Field(max_length=CODE_CAP)
    language: str = Field(default="auto", max_length=32)
    stdin: str = Field(default="", max_length=STDIN_CAP)


class WasmRequest(BaseModel):
    code: str = Field(max_length=CODE_CAP)
    language: str = Field(default="auto", max_length=32)


def _norm_language(language: str | None, code: str) -> str:
    lang = (language or "auto").strip().lower()
    if lang in _LANG_ALIASES:
        return _LANG_ALIASES[lang]
    if lang in ("", "auto"):
        detected = detect_mod.detect_language(code).language
        if detected:
            return detected
        raise HTTPException(
            status_code=422,
            detail="Language detect nahi hui — language select karke "
                   "try karo. (Could not detect the language.)")
    raise HTTPException(status_code=422,
                        detail=f"Unknown language: {language}")


def _check_code(code: str) -> None:
    if len(code.encode("utf-8")) > judge_engine.CODE_CAP_BYTES:
        raise HTTPException(status_code=422,
                            detail="Code 100 KB se bada hai. "
                                   "(Code exceeds the 100 KB limit.)")


def _norm_opt(opt: str | None) -> str:
    value = (opt or "O2").strip().upper().lstrip("-")
    if value in ("0", "1", "2", "3"):
        value = "O" + value
    if value not in ("O0", "O1", "O2", "O3"):
        raise HTTPException(status_code=422,
                            detail="opt sirf O0, O1, O2 ya O3 ho sakta hai.")
    return value


# --------------------------------------------------------------------------
# Sandboxed process runner (judge sandbox + larger capture for tools)
# --------------------------------------------------------------------------

def _run(cmd: list[str], workdir: str, *, language: str,
         stdin: str = "", timeout: float | None = None,
         compile_step: bool = False, extra_env: dict | None = None,
         memory_mb: int | None = None,
         cap: int = judge_engine.OUTPUT_CAP_BYTES) -> dict:
    """Run one child in the judge sandbox: scrubbed env (+extra_env,
    only our own tool options), rlimits, own process group killed on
    timeout, stdout/stderr drained with a hard cap."""
    limit = timeout if timeout is not None else judge_engine.TIME_LIMIT_SECONDS
    kwargs = judge_engine.sandbox_kwargs(
        language, workdir, cpu_seconds=int(math.ceil(limit)) + 1,
        compile_step=compile_step, memory_mb=memory_mb)
    if extra_env:
        kwargs["env"] = {**kwargs["env"], **extra_env}
    proc = subprocess.Popen(
        judge_engine.sandbox_wrap(cmd, workdir),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, **kwargs)
    sinks: dict[str, list[bytes]] = {"out": [], "err": []}
    truncated = {"out": False, "err": False}

    def drain(stream, key: str) -> None:
        kept = 0
        try:
            while True:
                chunk = stream.read1(65536)
                if not chunk:
                    break
                if kept < cap:
                    piece = chunk[:cap - kept]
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
    for reader in readers:
        reader.start()

    def feed() -> None:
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
        proc.wait(timeout=limit)
    except subprocess.TimeoutExpired:
        timed_out = True
        judge_engine.kill_process_group(proc.pid)
        proc.wait()
    ms = int((time.perf_counter() - start) * 1000)
    for reader in readers:
        reader.join(timeout=5)
    feeder.join(timeout=1)
    return {
        "returncode": proc.returncode,
        "stdout": b"".join(sinks["out"]).decode("utf-8", "replace"),
        "stderr": b"".join(sinks["err"]).decode("utf-8", "replace"),
        "stdout_truncated": truncated["out"],
        "stderr_truncated": truncated["err"],
        "timed_out": timed_out,
        "ms": ms,
    }


@contextmanager
def _workdir(language: str, code: str):
    with tempfile.TemporaryDirectory(prefix="codearena-engine-") as tmp:
        Path(tmp, _FILENAME[language]).write_text(code, encoding="utf-8")
        yield tmp


def _source_lines(code: str) -> list[str]:
    return code.splitlines()


def _mapping_from_pairs(pairs: dict[int, list[str]], code: str) -> list[dict]:
    lines = _source_lines(code)
    mapping = []
    for line_no in sorted(pairs):
        if not (1 <= line_no <= len(lines)) or not pairs[line_no]:
            continue
        mapping.append({"source_line": line_no,
                        "source": lines[line_no - 1].strip(),
                        "assembly": pairs[line_no]})
        if len(mapping) >= MAPPING_CAP:
            break
    return mapping


def _cap_text(text: str) -> tuple[str, bool]:
    if len(text) > ASSEMBLY_CAP:
        return text[:ASSEMBLY_CAP] + "\n; [assembly truncated]", True
    return text, False


# --------------------------------------------------------------------------
# 1. Assembly / bytecode view
# --------------------------------------------------------------------------

_OBJDUMP_INSN = re.compile(r"^\s+[0-9a-f]+:\t(?:[0-9a-f]{2} )+\s*\t(.+)$")
_OBJDUMP_SRC = re.compile(r"^(.+):(\d+)$")


def _assembly_c_like(language: str, code: str, opt: str) -> dict:
    compiler = _COMPILER[language]
    base = {"language": language, "tool": f"{compiler} -S -masm=intel "
            "+ objdump -d -S", "kind": "assembly", "assembly": "",
            "mapping": [], "instruction_count": 0, "note": "", "error": None}
    if shutil.which(compiler) is None or shutil.which("objdump") is None:
        base["error"] = f"{compiler}/objdump is server par available nahi hai."
        return base
    filename = _FILENAME[language]
    with _workdir(language, code) as tmp:
        # Intel-syntax assembly text straight from the compiler.
        asm = _run([compiler, f"-{opt}", _STD[language], "-S",
                    "-masm=intel", "-o", "solution.s", filename],
                   tmp, language=language, compile_step=True,
                   timeout=judge_engine.COMPILE_TIMEOUT_SECONDS)
        if asm["timed_out"] or asm["returncode"] != 0:
            base["error"] = ("Compilation timed out." if asm["timed_out"]
                             else (asm["stderr"] or asm["stdout"]).strip())
            return base
        assembly_text = Path(tmp, "solution.s").read_text(
            encoding="utf-8", errors="replace")
        # Debug-info object + objdump interleaving gives the exact
        # source-line -> machine-instruction mapping.
        obj = _run([compiler, f"-{opt}", _STD[language], "-g", "-c",
                    "-o", "solution.o", filename],
                   tmp, language=language, compile_step=True,
                   timeout=judge_engine.COMPILE_TIMEOUT_SECONDS)
        pairs: dict[int, list[str]] = {}
        total = 0
        if obj["returncode"] == 0:
            dump = _run(["objdump", "-d", "-S", "-C", "-M", "intel",
                         "--line-numbers", "solution.o"],
                        tmp, language=language, compile_step=True,
                        timeout=judge_engine.COMPILE_TIMEOUT_SECONDS,
                        cap=TOOL_OUTPUT_CAP)
            current_line: int | None = None
            for raw in dump["stdout"].splitlines():
                src = _OBJDUMP_SRC.match(raw.strip())
                if src and os.path.basename(src.group(1)) == filename:
                    current_line = int(src.group(2))
                    continue
                if src and "/" in src.group(1):
                    current_line = None  # header/inlined library line
                    continue
                insn = _OBJDUMP_INSN.match(raw)
                if insn:
                    total += 1
                    if current_line is not None:
                        pairs.setdefault(current_line, []).append(
                            insn.group(1).strip())
    text, truncated = _cap_text(assembly_text)
    base["assembly"] = text
    base["mapping"] = _mapping_from_pairs(pairs, code)
    base["instruction_count"] = total
    base["note"] = (
        f"-{opt} par compile hua hai. Mapping objdump ke debug-info "
        "(DWARF line table) se aayi hai — optimized code me ek source "
        "line ki instructions idhar-udhar ho sakti hain, kuch lines "
        "inline/merge bhi ho jaati hain."
        + (" Assembly text bada tha, kata hua dikhaya hai." if truncated
           else ""))
    return base


def _python_code_objects(code_obj):
    yield code_obj
    for const in code_obj.co_consts:
        if hasattr(const, "co_consts"):
            yield from _python_code_objects(const)


def _assembly_python(code: str) -> dict:
    base = {"language": "python", "tool": "dis (CPython bytecode)",
            "kind": "bytecode", "assembly": "", "mapping": [],
            "instruction_count": 0, "note": "", "error": None}
    try:
        compiled = compile(code, "solution.py", "exec")
    except SyntaxError as exc:
        base["error"] = f"{exc.msg} (line {exc.lineno})"
        return base
    pairs: dict[int, list[str]] = {}
    blocks: list[str] = []
    total = 0
    for code_obj in _python_code_objects(compiled):
        label = code_obj.co_qualname
        blocks.append(f"# --- {label} ---")
        for insn in dis.get_instructions(code_obj):
            total += 1
            text = f"{insn.offset:>4} {insn.opname}"
            if insn.argrepr:
                text += f" {insn.argrepr}"
            blocks.append(text)
            line = insn.positions.lineno if insn.positions else None
            if line:
                pairs.setdefault(line, []).append(text.strip())
    text, truncated = _cap_text("\n".join(blocks))
    base["assembly"] = text
    base["mapping"] = _mapping_from_pairs(pairs, code)
    base["instruction_count"] = total
    base["note"] = ("Ye CPython ki bytecode hai — Python machine code "
                    "nahi banata, interpreter inhi instructions ko "
                    "chalata hai. Nested functions bhi shamil hain."
                    + (" Text kata hua hai." if truncated else ""))
    return base


_JS_HARNESS = """\
const vm = require("vm");
const fs = require("fs");
new vm.Script("1+1");  // warm up vm internals before the flag flips
require("v8").setFlagsFromString("--print-bytecode");
try {
  // Compile ONLY — the user code never runs here.
  new vm.Script(fs.readFileSync("solution.js", "utf8"),
                { filename: "solution.js" });
} catch (e) {
  console.error("COMPILE_ERROR: " + e.message);
  process.exit(3);
}
"""

_JS_INSN = re.compile(
    r"^\s*(?:(\d+)\s+[SE]>\s+)?0x[0-9a-f]+ @\s*\d+ :\s+(?:[0-9a-f]{2} )+\s*(\S.*)$")


def _assembly_javascript(code: str) -> dict:
    base = {"language": "javascript",
            "tool": "V8 Ignition bytecode (node --print-bytecode)",
            "kind": "bytecode", "assembly": "", "mapping": [],
            "instruction_count": 0, "note": "", "error": None}
    if shutil.which("node") is None:
        base["error"] = "node is server par available nahi hai."
        return base
    with _workdir("javascript", code) as tmp:
        Path(tmp, "_arena_harness.js").write_text(_JS_HARNESS,
                                                  encoding="utf-8")
        # compile_step=False on purpose: Node/V8 needs the 2 GB run
        # address-space limit, the 1 GB compile default OOMs it.
        out = _run(["node", "_arena_harness.js"], tmp,
                   language="javascript",
                   timeout=judge_engine.COMPILE_TIMEOUT_SECONDS,
                   cap=TOOL_OUTPUT_CAP)
    if out["timed_out"]:
        base["error"] = "Bytecode banane me time out ho gaya."
        return base
    if out["returncode"] != 0:
        base["error"] = out["stderr"].replace("COMPILE_ERROR: ", "").strip() \
            or "JavaScript compile nahi hua."
        return base
    # Source offsets in the dump -> source lines.
    line_starts = [0]
    for match in re.finditer("\n", code):
        line_starts.append(match.end())

    def line_of(offset: int) -> int:
        lo, hi = 0, len(line_starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if line_starts[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1

    pairs: dict[int, list[str]] = {}
    kept: list[str] = []
    total = 0
    current_offset: int | None = None
    for raw in out["stdout"].splitlines():
        if raw.startswith(("[generated bytecode", "Bytecode length",
                           "Parameter count", "Register count",
                           "Frame size")):
            kept.append(raw)
            continue
        insn = _JS_INSN.match(raw)
        if insn:
            total += 1
            if insn.group(1) is not None:
                current_offset = int(insn.group(1))
            text = insn.group(2).strip()
            kept.append("    " + text)
            if current_offset is not None and current_offset < len(code):
                pairs.setdefault(line_of(current_offset), []).append(text)
    text, truncated = _cap_text("\n".join(kept))
    base["assembly"] = text
    base["mapping"] = _mapping_from_pairs(pairs, code)
    base["instruction_count"] = total
    base["note"] = ("Ye V8 (Node) ki Ignition bytecode hai, code sirf "
                    "compile hua hai — run nahi hua. Inner functions "
                    "V8 lazily compile karta hai (pehli call par), isliye "
                    "yahan sirf top-level bytecode dikhta hai; garam "
                    "code baad me JIT se machine code banta hai."
                    + (" Text kata hua hai." if truncated else ""))
    return base


_JAVAP_INSN = re.compile(r"^\s*(\d+):\s+(\S.*)$")
_JAVAP_LINE = re.compile(r"^\s*line (\d+):\s*(\d+)\s*$")


def _parse_javap(text: str) -> tuple[dict[int, list[str]], int]:
    """javap -c -l output -> {source_line: [instructions]}, count."""
    pairs: dict[int, list[str]] = {}
    total = 0
    instructions: list[tuple[int, str]] = []   # (offset, text) per method
    line_table: list[tuple[int, int]] = []     # (line, start offset)

    def flush() -> None:
        nonlocal instructions, line_table
        if instructions and line_table:
            table = sorted(line_table, key=lambda item: item[1])
            for offset, insn_text in instructions:
                line = table[0][0]
                for table_line, start in table:
                    if start <= offset:
                        line = table_line
                pairs.setdefault(line, []).append(insn_text)
        instructions, line_table = [], []

    for raw in text.splitlines():
        line_match = _JAVAP_LINE.match(raw)
        if line_match:
            line_table.append((int(line_match.group(1)),
                               int(line_match.group(2))))
            continue
        insn = _JAVAP_INSN.match(raw)
        if insn and not raw.strip().startswith("line "):
            total += 1
            instructions.append((int(insn.group(1)),
                                 insn.group(2).strip()))
            continue
        if raw.strip().endswith(";") and "(" in raw and instructions:
            flush()  # next method signature
    flush()
    return pairs, total


def _assembly_java(code: str) -> dict:
    base = {"language": "java", "tool": "javap -c -l (JVM bytecode)",
            "kind": "bytecode", "assembly": "", "mapping": [],
            "instruction_count": 0, "note": "", "error": None}
    if shutil.which("javac") is None or shutil.which("javap") is None:
        base["error"] = ("Java toolchain (javac/javap) is server par "
                         "available nahi hai.")
        base["note"] = "JVM bytecode ke liye server par JDK chahiye."
        return base
    with _workdir("java", code) as tmp:
        compiled = _run(["javac", "-g", "Main.java"], tmp, language="java",
                        compile_step=True,
                        timeout=judge_engine.COMPILE_TIMEOUT_SECONDS)
        if compiled["timed_out"] or compiled["returncode"] != 0:
            base["error"] = ("Compilation timed out." if compiled["timed_out"]
                             else (compiled["stderr"]
                                   or compiled["stdout"]).strip())
            return base
        classes = sorted(p.stem for p in Path(tmp).glob("*.class"))
        dump = _run(["javap", "-c", "-l", "-p", *classes], tmp,
                    language="java", compile_step=True,
                    timeout=judge_engine.COMPILE_TIMEOUT_SECONDS,
                    cap=TOOL_OUTPUT_CAP)
    pairs, total = _parse_javap(dump["stdout"])
    text, truncated = _cap_text(dump["stdout"])
    base["assembly"] = text
    base["mapping"] = _mapping_from_pairs(pairs, code)
    base["instruction_count"] = total
    base["note"] = ("Ye JVM bytecode hai — javac machine code nahi "
                    "banata; JVM garam methods ko JIT se machine code "
                    "me badalta hai. Mapping LineNumberTable se aayi hai."
                    + (" Text kata hua hai." if truncated else ""))
    return base


@router.post("/api/engine/assembly")
def engine_assembly(req: AssemblyRequest, request: Request) -> dict:
    user = require_user(request)
    _check_code(req.code)
    language = _norm_language(req.language, req.code)
    opt = _norm_opt(req.opt)
    with _judge_slot(request, user):
        if language in _C_LIKE:
            return _assembly_c_like(language, req.code, opt)
        if language == "python":
            return _assembly_python(req.code)
        if language == "javascript":
            return _assembly_javascript(req.code)
        return _assembly_java(req.code)


# --------------------------------------------------------------------------
# 2. Optimization lab
# --------------------------------------------------------------------------

def _count_instructions(binary: str, workdir: str, language: str) -> int:
    if shutil.which("objdump") is None:
        return 0
    dump = _run(["objdump", "-d", binary], workdir, language=language,
                compile_step=True,
                timeout=judge_engine.COMPILE_TIMEOUT_SECONDS,
                cap=TOOL_OUTPUT_CAP)
    return sum(1 for line in dump["stdout"].splitlines()
               if _OBJDUMP_INSN.match(line))


def _optimize_c_like(language: str, code: str, stdin: str) -> dict:
    compiler = _COMPILER[language]
    filename = _FILENAME[language]
    levels: list[dict] = []
    with _workdir(language, code) as tmp:
        for opt in ("O0", "O1", "O2", "O3"):
            entry = {"level": opt, "compile_ms": 0, "run_ms": 0,
                     "binary_bytes": 0, "instructions": 0,
                     "stdout": "", "error": None}
            if shutil.which(compiler) is None:
                entry["error"] = f"{compiler} available nahi hai."
                levels.append(entry)
                continue
            binary = f"solution_{opt.lower()}"
            compiled = _run([compiler, f"-{opt}", _STD[language],
                             "-o", binary, filename],
                            tmp, language=language, compile_step=True,
                            timeout=judge_engine.COMPILE_TIMEOUT_SECONDS)
            entry["compile_ms"] = compiled["ms"]
            if compiled["timed_out"] or compiled["returncode"] != 0:
                entry["error"] = ("Compilation timed out."
                                  if compiled["timed_out"] else
                                  (compiled["stderr"]
                                   or compiled["stdout"]).strip())
                levels.append(entry)
                continue
            entry["binary_bytes"] = os.path.getsize(
                os.path.join(tmp, binary))
            entry["instructions"] = _count_instructions(binary, tmp, language)
            ran = _run([f"./{binary}"], tmp, language=language,
                       stdin=stdin)
            entry["run_ms"] = ran["ms"]
            entry["stdout"] = ran["stdout"]
            if ran["timed_out"]:
                entry["error"] = (f"Time limit "
                                  f"({judge_engine.TIME_LIMIT_SECONDS:g}s) "
                                  "par rok diya gaya.")
            elif ran["returncode"] != 0:
                entry["error"] = (ran["stderr"].strip()
                                  or f"Exit code {ran['returncode']}")
            levels.append(entry)
    ok = [entry for entry in levels if entry["error"] is None]
    if len(ok) >= 2:
        first, last = ok[0], ok[-1]
        def _diff(before: int, after: int, unit: str) -> str:
            delta = after - before
            if delta == 0:
                return f"koi farak nahi ({unit})"
            return (f"{abs(delta)} {unit} "
                    f"{'zyada' if delta > 0 else 'kam'}")

        summary = (
            f"{first['level']} se {last['level']} tak: instructions "
            f"{first['instructions']} -> {last['instructions']} "
            f"({_diff(first['instructions'], last['instructions'], 'instructions')}), "
            f"binary {first['binary_bytes']} -> "
            f"{last['binary_bytes']} bytes "
            f"({_diff(first['binary_bytes'], last['binary_bytes'], 'bytes')}), run time "
            f"{first['run_ms']}ms -> {last['run_ms']}ms. Dhyan do: "
            "chhote program me run_ms me noise zyada hota hai — asli "
            "farak instructions/size me dikhta hai, aur -O2 aam taur "
            "par speed/size ka best balance hota hai.")
    elif ok:
        summary = "Sirf ek level safal hua — comparison ke liye baaki levels ke error dekho."
    else:
        summary = "Koi level compile/run nahi hua — pehle error theek karo."
    return {"language": language, "levels": levels, "summary": summary,
            "note": "Har level alag se compile + diye gaye stdin par run "
                    "hua hai. Instructions objdump -d se gine gaye hain "
                    "(poori binary, library startup code samet)."}


def _optimize_python(code: str, stdin: str) -> dict:
    levels: list[dict] = []
    for label, flags, optimize in (("normal", [], 0),
                                   ("-O (assert strip)", ["-O"], 2)):
        entry = {"level": label, "compile_ms": 0, "run_ms": 0,
                 "binary_bytes": 0, "instructions": 0,
                 "stdout": "", "error": None}
        start = time.perf_counter()
        try:
            compiled = compile(code, "solution.py", "exec",
                               optimize=optimize)
        except SyntaxError as exc:
            entry["error"] = f"{exc.msg} (line {exc.lineno})"
            levels.append(entry)
            continue
        entry["compile_ms"] = int((time.perf_counter() - start) * 1000)
        entry["binary_bytes"] = len(marshal.dumps(compiled))
        entry["instructions"] = sum(
            1 for code_obj in _python_code_objects(compiled)
            for _ in dis.get_instructions(code_obj))
        with _workdir("python", code) as tmp:
            ran = _run(["python3", *flags, "solution.py"], tmp,
                       language="python", stdin=stdin)
        entry["run_ms"] = ran["ms"]
        entry["stdout"] = ran["stdout"]
        if ran["timed_out"]:
            entry["error"] = "Time limit par rok diya gaya."
        elif ran["returncode"] != 0:
            entry["error"] = ran["stderr"].strip() or \
                f"Exit code {ran['returncode']}"
        levels.append(entry)
    return {
        "language": "python", "levels": levels,
        "summary": "Python me -O1/-O2 jaisi optimization nahi hoti — "
                   "sirf -O hai, jo assert statements aur __debug__ "
                   "blocks hata deta hai. Speed ka farak aam taur par "
                   "bahut chhota hota hai; agar assert par logic rakha "
                   "hai to -O me output badal jayega, dono stdout "
                   "compare karke dekho.",
        "note": "binary_bytes yahan compiled bytecode (marshal) ka size "
                "hai, machine binary nahi — Python machine code banata "
                "hi nahi.",
    }


def _optimize_single(language: str, code: str, stdin: str) -> dict:
    """JS/Java: JIT runtimes — one honest level, no fake -O ladder."""
    if language == "javascript":
        label = "default (V8 JIT)"
        note = ("JavaScript me compile-time -O levels nahi hote — V8 "
                "pehle bytecode chalata hai, garam functions ko JIT se "
                "machine code me badalta hai. Isliye ek hi level hai.")
        with _workdir(language, code) as tmp:
            ran = _run(["node", "solution.js"], tmp, language=language,
                       stdin=stdin)
        entry = {"level": label, "compile_ms": 0, "run_ms": ran["ms"],
                 "binary_bytes": 0, "instructions": 0,
                 "stdout": ran["stdout"],
                 "error": ("Time limit par rok diya gaya."
                           if ran["timed_out"] else
                           (ran["stderr"].strip() or None)
                           if ran["returncode"] != 0 else None)}
        return {"language": language, "levels": [entry],
                "summary": "Ek hi level: V8 JIT khud decide karta hai "
                           "kya optimize karna hai.",
                "note": note}
    # Java
    label = "default (JVM JIT)"
    note = ("Java me javac -O levels nahi deta — JVM runtime par JIT "
            "optimization karta hai. Isliye ek hi level hai; "
            "instructions javap se gine gaye JVM bytecode instructions "
            "hain.")
    entry = {"level": label, "compile_ms": 0, "run_ms": 0,
             "binary_bytes": 0, "instructions": 0, "stdout": "",
             "error": None}
    if shutil.which("javac") is None:
        entry["error"] = "Java toolchain (javac) is server par available nahi hai."
        return {"language": language, "levels": [entry],
                "summary": "Java available nahi hai, isliye koi level "
                           "nahi chala.", "note": note}
    with _workdir(language, code) as tmp:
        compiled = _run(["javac", "Main.java"], tmp, language=language,
                        compile_step=True,
                        timeout=judge_engine.COMPILE_TIMEOUT_SECONDS)
        entry["compile_ms"] = compiled["ms"]
        if compiled["timed_out"] or compiled["returncode"] != 0:
            entry["error"] = ("Compilation timed out."
                              if compiled["timed_out"] else
                              (compiled["stderr"]
                               or compiled["stdout"]).strip())
        else:
            entry["binary_bytes"] = sum(
                p.stat().st_size for p in Path(tmp).glob("*.class"))
            if shutil.which("javap"):
                classes = sorted(p.stem for p in Path(tmp).glob("*.class"))
                dump = _run(["javap", "-c", "-p", *classes], tmp,
                            language=language, compile_step=True,
                            timeout=judge_engine.COMPILE_TIMEOUT_SECONDS,
                            cap=TOOL_OUTPUT_CAP)
                _, entry["instructions"] = _parse_javap(dump["stdout"])
            ran = _run(["java", "Main"], tmp, language=language,
                       stdin=stdin)
            entry["run_ms"] = ran["ms"]
            entry["stdout"] = ran["stdout"]
            if ran["timed_out"]:
                entry["error"] = "Time limit par rok diya gaya."
            elif ran["returncode"] != 0:
                entry["error"] = ran["stderr"].strip() or \
                    f"Exit code {ran['returncode']}"
    return {"language": language, "levels": [entry],
            "summary": "Ek hi level: JVM JIT khud decide karta hai kya "
                       "optimize karna hai.", "note": note}


@router.post("/api/engine/optimize")
def engine_optimize(req: RunRequest, request: Request) -> dict:
    user = require_user(request)
    _check_code(req.code)
    language = _norm_language(req.language, req.code)
    with _judge_slot(request, user):
        if language in _C_LIKE:
            return _optimize_c_like(language, req.code, req.stdin)
        if language == "python":
            return _optimize_python(req.code, req.stdin)
        return _optimize_single(language, req.code, req.stdin)


# --------------------------------------------------------------------------
# 3. Sanitizers
# --------------------------------------------------------------------------

_ASAN_SUMMARIES = {
    "heap-buffer-overflow": "Heap buffer overflow — malloc wali memory "
                            "ki hadd se bahar likha/padha gaya.",
    "stack-buffer-overflow": "Stack buffer overflow — local array ki "
                             "hadd se bahar gaya.",
    "global-buffer-overflow": "Global buffer overflow — global array "
                              "ki hadd se bahar gaya.",
    "heap-use-after-free": "Use-after-free — free ki hui memory dobara "
                           "use hui.",
    "stack-use-after-return": "Function return ke baad uski local "
                              "memory use hui.",
    "stack-use-after-scope": "Scope khatm hone ke baad local variable "
                             "use hua.",
    "double-free": "Double free — ek hi memory do baar free hui.",
    "attempting free on address which was not malloc()-ed":
        "Jo memory malloc se nahi mili, use free karne ki koshish hui.",
    "SEGV": "Segfault — galat address access hua (null/dangling "
            "pointer ho sakta hai).",
}
_ASAN_ERROR = re.compile(r"ERROR: AddressSanitizer: ([^\n]+)")
_ASAN_FRAME = re.compile(r"#\d+ 0x[0-9a-f]+ in \S+ .*?(\S+):(\d+)")
_LEAK = re.compile(r"(Direct|Indirect) leak of (\d+) byte\(s\) in (\d+) "
                   r"object\(s\)")
_UBSAN = re.compile(r"^(\S+):(\d+):(\d+): runtime error: (.+)$", re.M)


def _parse_sanitizer_findings(stderr: str, filename: str) -> list[dict]:
    findings: list[dict] = []
    seen: set[tuple] = set()

    def add(kind: str, summary: str, detail: str, line) -> None:
        key = (kind, line, detail[:80])
        if key not in seen:
            seen.add(key)
            findings.append({"kind": kind, "summary": summary,
                             "detail": detail, "line": line})

    for match in _ASAN_ERROR.finditer(stderr):
        raw_kind = match.group(1).strip()
        kind = raw_kind.split(" on address")[0].strip()
        # First stack frame inside the student's own file = the line.
        tail = stderr[match.end():match.end() + 4000]
        line = None
        for frame in _ASAN_FRAME.finditer(tail):
            if os.path.basename(frame.group(1)) == filename:
                line = int(frame.group(2))
                break
        summary = _ASAN_SUMMARIES.get(
            kind, f"AddressSanitizer ne memory galti pakdi: {kind}.")
        add(kind, summary, f"AddressSanitizer: {raw_kind}", line)
    for match in _LEAK.finditer(stderr):
        tail = stderr[match.end():match.end() + 2000]
        line = None
        for frame in _ASAN_FRAME.finditer(tail):
            if os.path.basename(frame.group(1)) == filename:
                line = int(frame.group(2))
                break
        add("memory-leak",
            f"Memory leak — {match.group(2)} bytes allocate hue par "
            "free nahi hue. Har malloc/new ke saath free/delete yaad "
            "rakho.",
            f"{match.group(1)} leak of {match.group(2)} byte(s) in "
            f"{match.group(3)} object(s) (LeakSanitizer)", line)
    for match in _UBSAN.finditer(stderr):
        line = (int(match.group(2))
                if os.path.basename(match.group(1)) == filename else None)
        add("undefined-behavior",
            "Undefined behavior — ye operation C/C++ standard me "
            "allowed nahi hai, compiler kuch bhi kar sakta hai: "
            + match.group(4).strip(),
            f"UBSan: {match.group(4).strip()}", line)
    return findings


def _sanitize_c_like(language: str, code: str, stdin: str) -> dict:
    compiler = _COMPILER[language]
    filename = _FILENAME[language]
    base = {"language": language, "clean": False, "findings": [],
            "stdout": "", "stderr": "", "exit_code": None,
            "note": "AddressSanitizer + UndefinedBehaviorSanitizer + "
                    "LeakSanitizer ke saath compile karke chalaya gaya "
                    "hai (-fsanitize=address,undefined). Ye sirf wahi "
                    "raaste check karta hai jo is run me chale — dusre "
                    "input par aur galtiyan ho sakti hain."}
    if shutil.which(compiler) is None:
        base["findings"] = [{"kind": "unavailable",
                             "summary": f"{compiler} available nahi hai.",
                             "detail": "", "line": None}]
        return base
    with _workdir(language, code) as tmp:
        compiled = _run(
            [compiler, "-g", "-O1", _STD[language],
             "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
             "-o", "solution_san", filename],
            tmp, language=language, compile_step=True,
            timeout=judge_engine.COMPILE_TIMEOUT_SECONDS)
        if compiled["timed_out"] or compiled["returncode"] != 0:
            base["stderr"] = (compiled["stderr"]
                              or compiled["stdout"]).strip()
            base["findings"] = [{
                "kind": "compile_error",
                "summary": "Code compile hi nahi hua — pehle compile "
                           "error theek karo, phir sanitizer chalega.",
                "detail": base["stderr"][:500], "line": None}]
            return base
        ran = _run(["./solution_san"], tmp, language=language,
                   stdin=stdin,
                   # ASan reserves ~15 TB of shadow *virtual* memory;
                   # the normal 512 MB RLIMIT_AS kills it at startup.
                   # Real memory stays capped by hard_rss_limit_mb.
                   memory_mb=32 * 1024 * 1024,
                   extra_env={
                       "ASAN_OPTIONS": "detect_leaks=1:abort_on_error=0"
                                       ":hard_rss_limit_mb=512",
                       "UBSAN_OPTIONS": "print_stacktrace=1"})
    base["stdout"] = ran["stdout"]
    base["stderr"] = ran["stderr"]
    base["exit_code"] = ran["returncode"]
    findings = _parse_sanitizer_findings(ran["stderr"], filename)
    if ran["timed_out"]:
        findings.append({"kind": "timeout",
                         "summary": "Program time limit par rok diya "
                                    "gaya — infinite loop ho sakta hai.",
                         "detail": "", "line": None})
        base["exit_code"] = None
    elif ran["returncode"] != 0 and not findings:
        findings.append({
            "kind": "runtime_error",
            "summary": f"Program error ke saath band hua (exit code "
                       f"{ran['returncode']}) — sanitizer ko koi memory "
                       "galti nahi mili, stderr dekho.",
            "detail": ran["stderr"].strip()[:500], "line": None})
    base["findings"] = findings
    base["clean"] = not findings and ran["returncode"] == 0
    return base


_PY_SANITIZE_HARNESS = '''\
import json, sys, tracemalloc, traceback, warnings
solution, report_path = sys.argv[1], sys.argv[2]
source = open(solution, encoding="utf-8").read()
findings, error, exit_code = [], None, 0
tracemalloc.start()
try:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            exec(compile(source, solution, "exec"),
                 {"__name__": "__main__", "__file__": solution})
        except SystemExit as exc:
            if isinstance(exc.code, int):
                exit_code = exc.code
            elif exc.code is not None:
                print(exc.code, file=sys.stderr)
                exit_code = 1
        except BaseException:
            traceback.print_exc()
            exit_code = 1
    for warning in caught:
        if warning.filename == solution:
            findings.append({
                "kind": warning.category.__name__,
                "detail": str(warning.message),
                "line": warning.lineno})
except BaseException:
    traceback.print_exc()
    exit_code = 1
current, peak = tracemalloc.get_traced_memory()
tracemalloc.stop()
json.dump({"findings": findings, "exit_code": exit_code,
           "peak_bytes": peak, "current_bytes": current},
          open(report_path, "w"))
'''

_WARNING_SUMMARIES = {
    "DeprecationWarning": "Deprecated cheez use ho rahi hai — aane "
                          "wale Python me hat jayegi.",
    "SyntaxWarning": "Syntax par warning hai — aksar galat escape "
                     "sequence ya 'is' se literal compare.",
    "RuntimeWarning": "Runtime warning — kuch ajeeb hua par program "
                      "ruka nahi.",
    "ResourceWarning": "Resource band nahi hua (file/socket) — "
                       "with-block ya close() use karo.",
    "UserWarning": "Program ne khud warning di hai.",
}


def _sanitize_python(code: str, stdin: str) -> dict:
    base = {"language": "python", "clean": False, "findings": [],
            "stdout": "", "stderr": "", "exit_code": None, "note": ""}
    with _workdir("python", code) as tmp:
        Path(tmp, "_arena_harness.py").write_text(_PY_SANITIZE_HARNESS,
                                                  encoding="utf-8")
        ran = _run(["python3", "_arena_harness.py",
                    os.path.join(tmp, "solution.py"),
                    os.path.join(tmp, "report.json")],
                   tmp, language="python", stdin=stdin)
        report = None
        report_path = Path(tmp, "report.json")
        if report_path.exists():
            try:
                report = json.loads(report_path.read_text())
            except (ValueError, OSError):
                report = None
    base["stdout"] = ran["stdout"]
    base["stderr"] = ran["stderr"]
    if ran["timed_out"] or report is None:
        base["findings"] = [{
            "kind": "timeout" if ran["timed_out"] else "runtime_error",
            "summary": "Program time limit par rok diya gaya — "
                       "infinite loop ho sakta hai."
                       if ran["timed_out"] else
                       "Program pura nahi chala — stderr dekho.",
            "detail": ran["stderr"].strip()[:500], "line": None}]
        base["note"] = "Run pura nahi hua, isliye warning/memory report adhura hai."
        return base
    findings = [{
        "kind": item["kind"],
        "summary": _WARNING_SUMMARIES.get(
            item["kind"], f"{item['kind']}: {item['detail']}"),
        "detail": item["detail"], "line": item["line"]}
        for item in report["findings"]]
    base["exit_code"] = report["exit_code"]
    if report["exit_code"] != 0:
        findings.append({
            "kind": "runtime_error",
            "summary": "Program error ke saath band hua — stderr me "
                       "traceback dekho.",
            "detail": ran["stderr"].strip()[-500:], "line": None})
    base["findings"] = findings
    base["clean"] = not findings
    base["note"] = (
        "Python me ASan jaisa sanitizer nahi hota — yahan warnings "
        f"pakdi gayi hain aur tracemalloc se memory napti hai: peak "
        f"{report['peak_bytes']} bytes, khatm hone par "
        f"{report['current_bytes']} bytes bachi. Ye leak ka proof "
        "nahi hai, sirf is run ka memory footprint hai.")
    return base


def _sanitize_other(language: str, code: str, stdin: str) -> dict:
    result = judge_engine.run_custom(language, code, stdin)
    exit_code = {"ok": 0, "runtime_error": 1}.get(result.status)
    findings = []
    if result.status != "ok":
        findings.append({
            "kind": result.status,
            "summary": result.message or "Program safal nahi hua — "
                                         "stderr dekho.",
            "detail": (result.stderr or "")[:500], "line": None})
    label = "JavaScript (V8)" if language == "javascript" else "Java (JVM)"
    return {
        "language": language, "clean": result.status == "ok",
        "findings": findings, "stdout": result.stdout,
        "stderr": result.stderr, "exit_code": exit_code,
        "note": f"{label} me memory sanitizer nahi hota — garbage "
                "collector memory sambhalta hai, isliye buffer overflow "
                "/ leak jaisi galtiyan yahan hoti hi nahi. Program "
                "normal chalakar output dikhaya hai; clean ka matlab "
                "sirf 'bina error chala' hai.",
    }


@router.post("/api/engine/sanitize")
def engine_sanitize(req: RunRequest, request: Request) -> dict:
    user = require_user(request)
    _check_code(req.code)
    language = _norm_language(req.language, req.code)
    with _judge_slot(request, user):
        if language in _C_LIKE:
            return _sanitize_c_like(language, req.code, req.stdin)
        if language == "python":
            return _sanitize_python(req.code, req.stdin)
        return _sanitize_other(language, req.code, req.stdin)


# --------------------------------------------------------------------------
# 4. Profiler / coverage
# --------------------------------------------------------------------------

_PY_PROFILE_HARNESS = '''\
import cProfile, io, json, pstats, sys, traceback
solution, report_path = sys.argv[1], sys.argv[2]
source = open(solution, encoding="utf-8").read()
hits, error = {}, None

def tracer(frame, event, arg):
    if frame.f_code.co_filename == solution:
        if event == "line":
            hits[frame.f_lineno] = hits.get(frame.f_lineno, 0) + 1
        return tracer
    return None

profiler = cProfile.Profile()
sys.settrace(tracer)
profiler.enable()
try:
    exec(compile(source, solution, "exec"),
         {"__name__": "__main__", "__file__": solution})
except SystemExit as exc:
    if exc.code not in (None, 0):
        error = f"SystemExit: {exc.code}"
        print(error, file=sys.stderr)
except BaseException:
    traceback.print_exc()
    error = traceback.format_exc(limit=1).strip().splitlines()[-1]
finally:
    profiler.disable()
    sys.settrace(None)

stats = pstats.Stats(profiler, stream=io.StringIO())
top = []
for (filename, _line, name), (_cc, nc, tt, ct, _callers) in \\
        stats.stats.items():
    if filename == solution:
        top.append({"name": name, "calls": nc,
                    "total_ms": round(ct * 1000, 3),
                    "self_ms": round(tt * 1000, 3)})
top.sort(key=lambda item: -item["total_ms"])
json.dump({"hits": hits, "top_functions": top[:10], "error": error},
          open(report_path, "w"))
'''


def _executable_lines(code: str) -> set[int]:
    try:
        compiled = compile(code, "solution.py", "exec")
    except SyntaxError:
        return set()
    lines: set[int] = set()
    for code_obj in _python_code_objects(compiled):
        for _start, _end, line in code_obj.co_lines():
            if line:
                lines.add(line)
    return lines


def _profile_result(language: str, coverage: list[dict],
                    top_functions: list[dict], stdout: str,
                    error: str | None, note: str) -> dict:
    executable = len(coverage)
    covered = sum(1 for entry in coverage if entry["hits"] > 0)
    return {
        "language": language, "coverage": coverage,
        "coverage_pct": round(covered * 100 / executable, 1)
        if executable else 0.0,
        "executable_lines": executable, "covered_lines": covered,
        "top_functions": top_functions, "stdout": stdout,
        "error": error, "note": note,
    }


def _profile_python(code: str, stdin: str) -> dict:
    executable = _executable_lines(code)
    with _workdir("python", code) as tmp:
        Path(tmp, "_arena_harness.py").write_text(_PY_PROFILE_HARNESS,
                                                  encoding="utf-8")
        ran = _run(["python3", "_arena_harness.py",
                    os.path.join(tmp, "solution.py"),
                    os.path.join(tmp, "report.json")],
                   tmp, language="python", stdin=stdin)
        report = None
        report_path = Path(tmp, "report.json")
        if report_path.exists():
            try:
                report = json.loads(report_path.read_text())
            except (ValueError, OSError):
                report = None
    note = ("Line hits sys.settrace se aur function time cProfile se "
            "aaya hai, ek hi run me. Profiling program ko slow karta "
            "hai, isliye time asal run se zyada dikhega — hisaab "
            "(kaunsi line/function bhaari hai) sahi rehta hai.")
    if ran["timed_out"] or report is None:
        coverage = [{"line": line, "hits": 0}
                    for line in sorted(executable)]
        error = ("Time limit par rok diya gaya — coverage adhura hai."
                 if ran["timed_out"] else
                 (ran["stderr"].strip() or "Program pura nahi chala."))
        return _profile_result("python", coverage, [], ran["stdout"],
                               error, note)
    hits = {int(line): count for line, count in report["hits"].items()}
    coverage = [{"line": line, "hits": hits.get(line, 0)}
                for line in sorted(executable | set(hits))]
    return _profile_result("python", coverage, report["top_functions"],
                           ran["stdout"], report["error"], note)


_GCOV_LINE = re.compile(r"^\s*([^:]+):\s*(\d+):")


def _profile_c_like(language: str, code: str, stdin: str) -> dict:
    compiler = _COMPILER[language]
    filename = _FILENAME[language]
    note = ("Coverage gcov se aayi hai (--coverage compile, phir run). "
            "Function-wise time (gprof) yahan nahi hai, isliye "
            "top_functions khaali hai — line hits se hi pata chalega "
            "garam raasta kaunsa hai.")
    if shutil.which(compiler) is None or shutil.which("gcov") is None:
        return _profile_result(language, [], [], "",
                               f"{compiler}/gcov available nahi hai.",
                               note)
    with _workdir(language, code) as tmp:
        compiled = _run([compiler, "--coverage", "-O0", "-g",
                         _STD[language], "-o", "solution_cov", filename],
                        tmp, language=language, compile_step=True,
                        timeout=judge_engine.COMPILE_TIMEOUT_SECONDS)
        if compiled["timed_out"] or compiled["returncode"] != 0:
            error = ("Compilation timed out." if compiled["timed_out"]
                     else (compiled["stderr"]
                           or compiled["stdout"]).strip())
            return _profile_result(language, [], [], "", error, note)
        ran = _run(["./solution_cov"], tmp, language=language,
                   stdin=stdin)
        gcda_files = sorted(p.name for p in Path(tmp).glob("*.gcda"))
        if gcda_files:
            _run(["gcov", *gcda_files], tmp, language=language,
                 compile_step=True,
                 timeout=judge_engine.COMPILE_TIMEOUT_SECONDS)
        coverage: list[dict] = []
        gcov_path = Path(tmp, filename + ".gcov")
        if gcov_path.exists():
            for raw in gcov_path.read_text(
                    encoding="utf-8", errors="replace").splitlines():
                match = _GCOV_LINE.match(raw)
                if not match:
                    continue
                count_text, line_no = match.group(1).strip(), \
                    int(match.group(2))
                if line_no == 0 or count_text == "-":
                    continue  # header / non-executable line
                if count_text.startswith("#"):
                    hits = 0
                else:
                    digits = re.match(r"(\d+)", count_text)
                    hits = int(digits.group(1)) if digits else 0
                coverage.append({"line": line_no, "hits": hits})
    error = None
    if ran["timed_out"]:
        error = "Time limit par rok diya gaya — coverage adhura ho sakta hai."
    elif ran["returncode"] != 0:
        error = ran["stderr"].strip() or f"Exit code {ran['returncode']}"
    if not coverage and error is None:
        error = "gcov data nahi mila — program crash hua hoga."
    return _profile_result(language, coverage, [], ran["stdout"],
                           error, note)


def _profile_other(language: str, code: str, stdin: str) -> dict:
    result = judge_engine.run_custom(language, code, stdin)
    label = "JavaScript (V8)" if language == "javascript" else "Java (JVM)"
    error = None
    if result.status != "ok":
        error = result.message or result.stderr.strip() or result.status
    return _profile_result(
        language, [], [], result.stdout, error,
        f"{label} ke liye line coverage yahan available nahi hai — "
        "program normal chalakar output dikhaya hai. Coverage ke liye "
        "Python ya C/C++ select karo.")


@router.post("/api/engine/profile")
def engine_profile(req: RunRequest, request: Request) -> dict:
    user = require_user(request)
    _check_code(req.code)
    language = _norm_language(req.language, req.code)
    with _judge_slot(request, user):
        if language == "python":
            return _profile_python(req.code, req.stdin)
        if language in _C_LIKE:
            return _profile_c_like(language, req.code, req.stdin)
        return _profile_other(language, req.code, req.stdin)


# --------------------------------------------------------------------------
# 5. WebAssembly export
# --------------------------------------------------------------------------

def _wasm_exports(data: bytes) -> list[str]:
    """Parse the export section (id 7) of a wasm module by hand —
    no wasm-objdump dependency."""
    if len(data) < 8 or data[:4] != b"\x00asm":
        return []
    pos = 8

    def read_leb() -> int:
        nonlocal pos
        result = shift = 0
        while pos < len(data):
            byte = data[pos]
            pos += 1
            result |= (byte & 0x7F) << shift
            if not byte & 0x80:
                break
            shift += 7
        return result

    exports: list[str] = []
    try:
        while pos < len(data):
            section = data[pos]
            pos += 1
            size = read_leb()
            end = pos + size
            if section == 7:
                for _ in range(read_leb()):
                    name_len = read_leb()
                    name = data[pos:pos + name_len].decode(
                        "utf-8", "replace")
                    pos += name_len
                    pos += 1  # kind byte
                    read_leb()  # index
                    exports.append(name)
            pos = end
    except (IndexError, UnicodeDecodeError):
        return exports
    return exports


def _wasm(language: str, code: str) -> dict:
    base = {"available": False, "wasm_base64": None, "wasm_bytes": 0,
            "exports": [], "note": "", "error": None}
    if language not in _C_LIKE:
        base["note"] = ("WASM export sirf C/C++ ke liye hai — "
                        "Python/JavaScript/Java ka code is tarah "
                        "browser WASM me compile nahi hota.")
        return base
    clang = shutil.which("clang++") if language == "cpp" else None
    clang = clang or shutil.which("clang")
    if clang is None:
        base["note"] = ("clang is server par available nahi hai, "
                        "isliye WASM nahi ban sakta. (Docker image me "
                        "clang judne ke baad ye chalega.)")
        return base
    filename = _FILENAME[language]
    cmd = [clang, "--target=wasm32", "-nostdlib", "-O2",
           "-Wl,--no-entry", "-Wl,--export-all"]
    if language == "cpp":
        cmd += ["-fno-exceptions", "-fno-rtti"]
        if os.path.basename(clang) == "clang":
            cmd += ["-x", "c++"]
    cmd += ["-o", "solution.wasm", filename]
    with _workdir(language, code) as tmp:
        compiled = _run(cmd, tmp, language=language, compile_step=True,
                        timeout=judge_engine.COMPILE_TIMEOUT_SECONDS)
        if compiled["timed_out"] or compiled["returncode"] != 0:
            base["error"] = ("Compilation timed out."
                             if compiled["timed_out"] else
                             (compiled["stderr"]
                              or compiled["stdout"]).strip())
            base["note"] = ("WASM -nostdlib banta hai: printf/cin jaisi "
                            "library cheezein nahi milti. Pure functions "
                            "likho (jaise int add(int,int)) — wahi "
                            "browser me export hokar call honge.")
            return base
        data = Path(tmp, "solution.wasm").read_bytes()
    if len(data) > WASM_CAP_BYTES:
        base["error"] = f"WASM file bahut badi hai ({len(data)} bytes)."
        return base
    exports = [name for name in _wasm_exports(data)
               if not name.startswith("__")]
    base.update({
        "available": True,
        "wasm_base64": base64.b64encode(data).decode("ascii"),
        "wasm_bytes": len(data),
        "exports": exports,
        "note": "Ye -nostdlib WASM hai: stdin/stdout wala program "
                "browser me nahi chalega. Pure functions export hue "
                "hain — browser me WebAssembly.instantiate karke "
                "exports.<function>(...) call karo. C++ ke naam "
                "mangled (_Z...) dikh sakte hain; extern \"C\" likhne "
                "se saaf naam milega.",
    })
    return base


@router.post("/api/engine/wasm")
def engine_wasm(req: WasmRequest, request: Request) -> dict:
    user = require_user(request)
    _check_code(req.code)
    language = _norm_language(req.language, req.code)
    with _judge_slot(request, user):
        return _wasm(language, req.code)


# --------------------------------------------------------------------------
# 6. Engine status
# --------------------------------------------------------------------------

def _queue_status() -> dict:
    limiter = security_mod.judge_limiter
    now = time.monotonic()
    with limiter._lock:
        active_buckets = sum(
            1 for hits in limiter._hits.values()
            if any(now - hit < 60.0 for hit in hits))
        active_executions = sum(limiter._active.values())
    return {
        "rate_limit_per_minute": security_mod.BATCH_RATE_LIMIT_PER_MINUTE,
        "max_concurrent_per_user": security_mod.BATCH_MAX_CONCURRENT,
        "active_buckets": active_buckets,
        "active_executions": active_executions,
    }


@router.get("/api/engine/status")
def engine_status(request: Request) -> dict:
    user = require_user(request)
    cache = judge_engine.cache_stats()
    toolchains = judge_engine.language_status()
    toolchains.append({
        "key": "clang", "label": "Clang (WebAssembly)",
        "available": shutil.which("clang") is not None,
        "toolchain": "clang",
        "version": judge_engine.toolchain_version("clang"),
    })
    return {
        "sandbox": {
            "mode": judge_engine.SANDBOX_MODE,
            "network_blocked": judge_engine.SANDBOX_MODE == "docker",
            "rlimits": {
                "cpu_s": int(math.ceil(
                    judge_engine.TIME_LIMIT_SECONDS)) + 1,
                "memory_mb": dict(judge_engine._MEMORY_LIMIT_MB),
                "output_cap_bytes": judge_engine.OUTPUT_CAP_BYTES,
                "file_size_mb": judge_engine._FILE_SIZE_LIMIT_BYTES
                // (1024 * 1024),
                "nproc": judge_engine._NPROC_LIMIT,
            },
            "env_scrubbed": True,
            "process_group_kill": True,
        },
        "cache": cache,
        "limits": {
            "time_limit_s": judge_engine.TIME_LIMIT_SECONDS,
            "compile_timeout_s": judge_engine.COMPILE_TIMEOUT_SECONDS,
            "output_cap_bytes": judge_engine.OUTPUT_CAP_BYTES,
            "code_cap_bytes": judge_engine.CODE_CAP_BYTES,
        },
        "toolchains": toolchains,
        "admin": ({"queue": _queue_status(), "cache": cache}
                  if user["role"] == "admin" else None),
    }
