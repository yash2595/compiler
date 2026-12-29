"""Execution engine for CodeArena.

Runs untrusted code in a subprocess inside a fresh temporary directory,
with a hard wall-clock timeout and an output cap. This is suitable for
local / personal use and for a single-tenant judge service. It is NOT a
production sandbox for arbitrary public code execution: for that, run the
judge inside a container with CPU/memory/network limits (or use Judge0).
See README.md, "Security model".
"""

from __future__ import annotations

import os
import resource
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field

from . import errors as error_parser

TIME_LIMIT_SECONDS = float(os.environ.get("CODEARENA_TIME_LIMIT", "2"))
COMPILE_TIMEOUT_SECONDS = 15.0
OUTPUT_CAP_BYTES = 64 * 1024
CODE_CAP_BYTES = 100 * 1024

# Sandbox mode: "subprocess" (default, local/personal) or "docker"
# (each run executes inside a throwaway container with no network and
# CPU/memory/pids limits — see docker-compose.yml and README).
SANDBOX_MODE = os.environ.get("CODEARENA_SANDBOX", "subprocess").lower()
SANDBOX_IMAGE = os.environ.get("CODEARENA_SANDBOX_IMAGE", "codearena-judge:latest")
SANDBOX_MEMORY = os.environ.get("CODEARENA_SANDBOX_MEMORY", "256m")
SANDBOX_CPUS = os.environ.get("CODEARENA_SANDBOX_CPUS", "1")


def sandbox_wrap(cmd: list[str], workdir: str) -> list[str]:
    """Wrap a run command for the configured sandbox. Subprocess mode is
    the identity; docker mode runs it in an isolated container with the
    workdir mounted read-write (the compiled binary lives there)."""
    if SANDBOX_MODE != "docker":
        return cmd
    return ["docker", "run", "--rm", "--network", "none",
            "--memory", SANDBOX_MEMORY, "--cpus", SANDBOX_CPUS,
            "--pids-limit", "128", "--read-only",
            "--tmpfs", "/tmp:rw,size=64m",
            "-v", f"{workdir}:/work:rw", "-w", "/work",
            SANDBOX_IMAGE, *cmd]


@dataclass(frozen=True)
class Language:
    key: str
    label: str
    filename: str
    toolchain: str  # binary that must exist on PATH
    compile_cmd: tuple[str, ...] | None
    run_cmd: tuple[str, ...]


LANGUAGES: dict[str, Language] = {
    "python": Language("python", "Python 3", "solution.py", "python3", None,
                       ("python3", "solution.py")),
    "javascript": Language("javascript", "JavaScript (Node)", "solution.js", "node", None,
                           ("node", "solution.js")),
    "cpp": Language("cpp", "C++17", "solution.cpp", "g++",
                    ("g++", "-O2", "-std=c++17", "-o", "solution", "solution.cpp"),
                    ("./solution",)),
    "c": Language("c", "C11", "solution.c", "gcc",
                  ("gcc", "-O2", "-std=c11", "-o", "solution", "solution.c"),
                  ("./solution",)),
    "java": Language("java", "Java", "Main.java", "javac",
                     ("javac", "Main.java"), ("java", "Main")),
}


_VERSION_CACHE: dict[str, str | None] = {}


def toolchain_version(toolchain: str) -> str | None:
    """First line of `<toolchain> --version`, cached; None if unavailable."""
    if toolchain in _VERSION_CACHE:
        return _VERSION_CACHE[toolchain]
    version = None
    if shutil.which(toolchain):
        for flag in ("--version", "-version"):
            try:
                proc = subprocess.run([toolchain, flag], capture_output=True,
                                      timeout=5)
                text = (proc.stdout or proc.stderr).decode("utf-8", "replace")
                if text.strip():
                    version = text.strip().splitlines()[0][:120]
                    break
            except (OSError, subprocess.TimeoutExpired):
                pass
    _VERSION_CACHE[toolchain] = version
    return version


def language_status() -> list[dict]:
    return [
        {"key": lang.key, "label": lang.label,
         "available": shutil.which(lang.toolchain) is not None,
         "toolchain": lang.toolchain,
         "version": toolchain_version(lang.toolchain)}
        for lang in LANGUAGES.values()
    ]


@dataclass
class RunResult:
    status: str  # ok | runtime_error | compile_error | tle | unavailable
    stdout: str = ""
    stderr: str = ""
    runtime_ms: int = 0
    memory_kb: int | None = None  # peak child RSS (ru_maxrss, KB on Linux)
    message: str = ""
    errors: list = field(default_factory=list)  # structured, see errors.py


@dataclass
class TestResult:
    index: int
    status: str  # passed | failed | runtime_error | tle
    runtime_ms: int = 0
    input: str | None = None
    expected: str | None = None
    actual: str | None = None
    stderr: str = ""
    errors: list = field(default_factory=list)


@dataclass
class JudgeResult:
    verdict: str
    passed: int
    total: int
    runtime_ms: int
    memory_kb: int | None = None
    tests: list[TestResult] = field(default_factory=list)
    message: str = ""
    errors: list = field(default_factory=list)
    language: str = ""


def _truncate(data: bytes) -> str:
    if len(data) > OUTPUT_CAP_BYTES:
        return data[:OUTPUT_CAP_BYTES].decode("utf-8", "replace") + "\n[output truncated]"
    return data.decode("utf-8", "replace")


def normalize(text: str) -> str:
    """Whitespace-tolerant output comparison: trim trailing spaces per line
    and ignore leading/trailing blank lines."""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    while lines and lines[0] == "":
        lines.pop(0)
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines)


class _Prepared:
    """A compiled/ready program in a temp dir, reusable across test cases."""

    def __init__(self, language: Language, code: str):
        self.language = language
        self._tmp = tempfile.TemporaryDirectory(prefix="codearena-")
        self.workdir = self._tmp.name
        self.compile_error: str | None = None
        path = os.path.join(self.workdir, language.filename)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(code)
        if language.compile_cmd:
            try:
                proc = subprocess.run(
                    list(language.compile_cmd), cwd=self.workdir,
                    capture_output=True, timeout=COMPILE_TIMEOUT_SECONDS,
                )
                if proc.returncode != 0:
                    self.compile_error = _truncate(proc.stderr or proc.stdout)
            except subprocess.TimeoutExpired:
                self.compile_error = "Compilation timed out."

    def run(self, stdin: str, time_limit: float | None = None) -> RunResult:
        limit = time_limit if time_limit is not None else TIME_LIMIT_SECONDS
        start = time.perf_counter()
        try:
            proc = subprocess.run(
                sandbox_wrap(list(self.language.run_cmd), self.workdir),
                cwd=self.workdir,
                input=stdin.encode("utf-8"), capture_output=True,
                timeout=limit,
            )
        except subprocess.TimeoutExpired as exc:
            return RunResult(
                status="tle", stdout=_truncate(exc.stdout or b""),
                stderr=_truncate(exc.stderr or b""),
                runtime_ms=int(limit * 1000),
                message=f"Exceeded {limit:g}s time limit.",
            )
        runtime_ms = int((time.perf_counter() - start) * 1000)
        peak_kb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        if proc.returncode != 0:
            stderr_text = _truncate(proc.stderr)
            return RunResult(status="runtime_error", stdout=_truncate(proc.stdout),
                             stderr=stderr_text, runtime_ms=runtime_ms, memory_kb=int(peak_kb),
                             errors=error_parser.parse_errors(
                                 self.language.key, stderr_text))
        return RunResult(status="ok", stdout=_truncate(proc.stdout),
                         stderr=_truncate(proc.stderr), runtime_ms=runtime_ms,
                         memory_kb=int(peak_kb))

    def close(self) -> None:
        self._tmp.cleanup()


def _prepare(language_key: str, code: str) -> tuple[_Prepared | None, RunResult | None]:
    language = LANGUAGES.get(language_key)
    if language is None:
        return None, RunResult(status="unavailable",
                               message=f"Unknown language: {language_key}")
    if len(code.encode("utf-8")) > CODE_CAP_BYTES:
        return None, RunResult(status="runtime_error", message="Code exceeds 100 KB limit.")
    if shutil.which(language.toolchain) is None:
        return None, RunResult(
            status="unavailable",
            message=f"{language.label} is not available on this server "
                    f"({language.toolchain} not found).",
        )
    prepared = _Prepared(language, code)
    if prepared.compile_error is not None:
        err = RunResult(status="compile_error", stderr=prepared.compile_error,
                        message="Compilation failed.",
                        errors=error_parser.parse_errors(
                            language_key, prepared.compile_error))
        prepared.close()
        return None, err
    return prepared, None


def run_custom(language_key: str, code: str, stdin: str,
               time_limit: float | None = None) -> RunResult:
    prepared, error = _prepare(language_key, code)
    if error is not None:
        return error
    try:
        return prepared.run(stdin, time_limit=time_limit)
    finally:
        prepared.close()


def judge(language_key: str, code: str, tests: list[dict],
          reveal_count: int = 0,
          time_limit: float | None = None) -> JudgeResult:
    """Judge code against tests.

    Input/expected/actual details are included only for the first
    `reveal_count` tests. Callers pass reveal_count = number of visible
    tests so hidden test data never leaves the server.
    """
    prepared, error = _prepare(language_key, code)
    if error is not None:
        verdict = {
            "compile_error": "Compile Error",
            "unavailable": "Language Unavailable",
        }.get(error.status, "Runtime Error")
        return JudgeResult(verdict=verdict, passed=0, total=len(tests),
                           runtime_ms=0, message=error.message or error.stderr,
                           errors=error.errors, language=language_key)

    results: list[TestResult] = []
    passed = 0
    total_runtime = 0
    peak_memory_kb = None
    verdict = "Accepted"
    try:
        for i, test in enumerate(tests):
            run = prepared.run(test["input"], time_limit=time_limit)
            total_runtime += run.runtime_ms
            if run.memory_kb:
                peak_memory_kb = max(peak_memory_kb or 0, run.memory_kb)
            reveal = i < reveal_count
            if run.status == "tle":
                status = "tle"
                if verdict == "Accepted":
                    verdict = "Time Limit Exceeded"
            elif run.status != "ok":
                status = "runtime_error"
                if verdict == "Accepted":
                    verdict = "Runtime Error"
            elif normalize(run.stdout) == normalize(test["output"]):
                status = "passed"
                passed += 1
            else:
                status = "failed"
                if verdict == "Accepted":
                    verdict = "Wrong Answer"
            results.append(TestResult(
                index=i + 1, status=status, runtime_ms=run.runtime_ms,
                input=test["input"] if reveal else None,
                expected=test["output"] if reveal else None,
                actual=run.stdout if reveal else None,
                stderr=run.stderr if reveal else "",
                errors=run.errors if reveal else [],
            ))
    finally:
        prepared.close()

    if passed == len(tests):
        verdict = "Accepted"
    first_errors = next((t.errors for t in results if t.errors), [])
    return JudgeResult(verdict=verdict, passed=passed, total=len(tests),
                       runtime_ms=total_runtime, memory_kb=peak_memory_kb,
                       tests=results,
                       errors=first_errors, language=language_key)
