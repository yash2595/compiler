"""Execution engine for CodeArena.

Runs untrusted code in a subprocess inside a fresh temporary directory,
with a hard wall-clock timeout and an output cap. Hardening applied to
every compile/run child (see README.md, "Security model"):

  * scrubbed environment — only PATH, HOME=<workdir>, LANG and
    TMPDIR=<workdir> reach executed code, never inherited secrets
    (API keys, database URLs, ... from the server process);
  * its own session/process group (start_new_session=True), and the
    whole group is SIGKILLed on timeout so spawned children cannot
    outlive the run;
  * POSIX rlimits via preexec_fn (CPU seconds, address space, file
    size, core dumps off, process count for non-root);
  * stdout/stderr are drained with a hard cap while the program runs,
    so an output flood cannot grow server memory.

Honest limitation: in subprocess mode the network CANNOT be blocked
and the filesystem is the host's — this is suitable for local /
personal use and a single-tenant judge service, NOT a production
sandbox for arbitrary public code execution. Docker mode
(CODEARENA_SANDBOX=docker, --network none + cpu/memory/pids caps per
run) is the isolation path; see docker-compose.yml and README.
"""

from __future__ import annotations

import hashlib
import math
import os
import resource
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections import OrderedDict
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


def scrubbed_env(workdir: str) -> dict[str, str]:
    """The ONLY environment executed code ever sees. Inheriting the
    server environment would hand student code every secret the server
    was started with (CODEARENA_API_KEY, cloud credentials, ...)."""
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": workdir,
        "LANG": "C.UTF-8",
        "TMPDIR": workdir,
    }


# RLIMIT_AS (virtual address space) per language. Python/C/C++ run
# happily in 512 MB. Node/V8 reserves >1 GB of virtual space before
# user code runs (measured: Node 24 dies at 1 GB, starts at 1.5 GB),
# and the JVM reserves gigabytes (compressed class space alone is a
# 1 GB reservation), so those get larger virtual caps; their real
# memory is still bounded by the wall clock, RLIMIT_CPU and, in docker
# mode, the container memory limit.
_MEMORY_LIMIT_MB = {
    "python": 512,
    "c": 512,
    "cpp": 512,
    "javascript": 2048,
    "java": 4096,
}
_COMPILE_MEMORY_LIMIT_MB = {
    "c": 1024,
    "cpp": 1024,
    "java": 4096,
}
_FILE_SIZE_LIMIT_BYTES = 16 * 1024 * 1024
_COMPILE_FILE_SIZE_LIMIT_BYTES = 32 * 1024 * 1024
# RLIMIT_NPROC counts tasks per real UID (not per process tree), so it
# must stay generous or a busy multi-user server / JVM thread pool
# breaks; 1024 still stops an unbounded fork bomb. Skipped for root:
# root bypasses the limit anyway, and the judge should not run as root.
_NPROC_LIMIT = 1024


def _make_preexec(cpu_seconds: int, memory_mb: int, file_size_bytes: int):
    """preexec_fn applying rlimits in the child between fork and exec.
    Only async-signal-safe-ish setrlimit calls — no locks, no I/O — so
    it is safe to use from the threaded server / event loop."""
    def _apply() -> None:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
        mem = memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
        resource.setrlimit(resource.RLIMIT_FSIZE,
                           (file_size_bytes, file_size_bytes))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if os.geteuid() != 0:
            try:
                resource.setrlimit(resource.RLIMIT_NPROC,
                                   (_NPROC_LIMIT, _NPROC_LIMIT))
            except (ValueError, OSError):
                pass  # a lower inherited hard limit already applies
    return _apply


def sandbox_kwargs(language_key: str, workdir: str, *,
                   cpu_seconds: int, compile_step: bool = False,
                   memory_mb: int | None = None) -> dict:
    """Popen/create_subprocess_exec kwargs for one compile/run child:
    scrubbed env, own session (process-group kill), rlimits.

    In docker mode the rlimits are skipped: they would apply to the
    docker CLI client (a Go binary with large virtual reservations),
    while the container's own --memory/--cpus/--pids-limit are the
    real boundary for the executed code."""
    kwargs: dict = {
        "cwd": workdir,
        "env": scrubbed_env(workdir),
        "start_new_session": True,
    }
    if SANDBOX_MODE != "docker":
        if compile_step:
            default_memory_mb = _COMPILE_MEMORY_LIMIT_MB.get(language_key, 1024)
            file_size = _COMPILE_FILE_SIZE_LIMIT_BYTES
        else:
            default_memory_mb = _MEMORY_LIMIT_MB.get(language_key, 512)
            file_size = _FILE_SIZE_LIMIT_BYTES
        kwargs["preexec_fn"] = _make_preexec(
            cpu_seconds, memory_mb or default_memory_mb, file_size)
    return kwargs


def kill_process_group(pid: int) -> None:
    """SIGKILL the child's whole process group (it is a session leader
    via start_new_session, so pgid == pid). Falls back to killing just
    the child if the group is already gone."""
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass


def signal_error(returncode: int | None) -> dict | None:
    """Structured error entry for death-by-signal (segfault etc.), where
    stderr is usually empty. None for normal exits."""
    if returncode is None or returncode >= 0:
        return None
    sig = -returncode
    try:
        name = signal.Signals(sig).name
    except ValueError:
        name = f"signal {sig}"
    if name == "SIGSEGV":
        return {"type": "SegmentationFault",
                "message": "Segmentation fault (SIGSEGV) — invalid memory "
                           "access (array/pointer).",
                "line": None, "column": None,
                "summary": "Segmentation fault — invalid memory access "
                           "(array/pointer)."}
    if name == "SIGXCPU":
        message = "CPU time limit exceeded (SIGXCPU)."
    elif name == "SIGKILL":
        message = "Program was killed (SIGKILL) — time or memory limit."
    elif name == "SIGABRT":
        message = "Program aborted (SIGABRT)."
    elif name == "SIGFPE":
        message = "Arithmetic error (SIGFPE) — e.g. division by zero."
    else:
        message = f"Program terminated by signal {name}."
    return {"type": "RuntimeError", "message": message,
            "line": None, "column": None,
            "summary": "The program crashed while running."}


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


# --------------------------------------------------------------------------
# Compile cache (v12)
#
# Compiled languages only (C/C++/Java): the same code submitted again —
# a re-run, a second test batch, another student with identical code —
# skips the compiler entirely. Key = sha256(language + full code +
# compile command + toolchain version + sandbox mode), so a flag or
# compiler change can never serve a stale binary (no cache poisoning
# across toolchains). Artifacts are COPIED into each run's temp dir,
# never executed in place: student code cannot modify/delete the cached
# binary for the next user. LRU, max 64 entries, thread-safe.
# --------------------------------------------------------------------------

CACHE_MAX_ENTRIES = 64


def _cache_dir() -> str:
    configured = os.environ.get("CODEARENA_CACHE_DIR", "").strip()
    candidates = [configured] if configured else []
    candidates.append(os.path.join(tempfile.gettempdir(),
                                   "codearena-compile-cache"))
    for path in candidates:
        try:
            os.makedirs(path, exist_ok=True)
            return path
        except OSError:
            continue  # e.g. /data not writable on this deployment
    return candidates[-1]


class _CompileCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lru: OrderedDict[str, int] = OrderedDict()  # key -> bytes
        self._hits = 0
        self._misses = 0
        self._scanned = False

    def _scan_locked(self, base: str) -> None:
        """Adopt entries left by a previous process (oldest first)."""
        if self._scanned:
            return
        self._scanned = True
        try:
            names = sorted(
                (n for n in os.listdir(base)
                 if len(n) == 64 and all(c in "0123456789abcdef" for c in n)),
                key=lambda n: os.path.getmtime(os.path.join(base, n)))
        except OSError:
            return
        for name in names:
            size = _dir_size(os.path.join(base, name))
            if size > 0:
                self._lru[name] = size
        self._evict_locked(base)

    def _evict_locked(self, base: str) -> None:
        while len(self._lru) > CACHE_MAX_ENTRIES:
            old_key, _ = self._lru.popitem(last=False)
            shutil.rmtree(os.path.join(base, old_key), ignore_errors=True)

    def lookup(self, key: str, workdir: str) -> bool:
        """Copy cached artifacts into workdir. True on hit."""
        base = _cache_dir()
        with self._lock:
            self._scan_locked(base)
            entry = os.path.join(base, key)
            if key not in self._lru or not os.path.isdir(entry):
                self._lru.pop(key, None)
                self._misses += 1
                return False
            try:
                names = os.listdir(entry)
                if not names:  # corrupt/empty entry — never serve it
                    shutil.rmtree(entry, ignore_errors=True)
                    self._lru.pop(key, None)
                    self._misses += 1
                    return False
                for name in names:
                    shutil.copy2(os.path.join(entry, name),
                                 os.path.join(workdir, name))
            except OSError:
                self._misses += 1
                return False
            self._lru.move_to_end(key)
            self._hits += 1
            return True

    def store(self, key: str, workdir: str, artifacts: list[str]) -> None:
        base = _cache_dir()
        tmp = tempfile.mkdtemp(prefix=".tmp-", dir=base)
        try:
            total = 0
            for name in artifacts:
                src = os.path.join(workdir, name)
                shutil.copy2(src, os.path.join(tmp, name))
                total += os.path.getsize(src)
            with self._lock:
                self._scan_locked(base)
                entry = os.path.join(base, key)
                if os.path.isdir(entry) and os.listdir(entry):
                    shutil.rmtree(tmp, ignore_errors=True)
                else:
                    shutil.rmtree(entry, ignore_errors=True)
                    os.rename(tmp, entry)  # atomic publish
                self._lru[key] = total
                self._lru.move_to_end(key)
                self._evict_locked(base)
        except OSError:
            shutil.rmtree(tmp, ignore_errors=True)

    def stats(self) -> dict:
        base = _cache_dir()
        with self._lock:
            self._scan_locked(base)
            return {"hits": self._hits, "misses": self._misses,
                    "entries": len(self._lru),
                    "bytes": sum(self._lru.values()),
                    "max_entries": CACHE_MAX_ENTRIES}

    def clear(self) -> None:
        """Test/maintenance helper: drop every entry + counters."""
        base = _cache_dir()
        with self._lock:
            for key in list(self._lru):
                shutil.rmtree(os.path.join(base, key), ignore_errors=True)
            self._lru.clear()
            self._hits = self._misses = 0
            self._scanned = True


def _dir_size(path: str) -> int:
    total = 0
    try:
        for name in os.listdir(path):
            try:
                total += os.path.getsize(os.path.join(path, name))
            except OSError:
                pass
    except OSError:
        pass
    return total


_compile_cache = _CompileCache()


def cache_stats() -> dict:
    return _compile_cache.stats()


def _cache_key(language: Language, code: str) -> str:
    digest = hashlib.sha256()
    for part in (language.key, code, "\0".join(language.compile_cmd or ()),
                 toolchain_version(language.toolchain) or "?",
                 SANDBOX_MODE):
        digest.update(part.encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


def _compiled_artifacts(language: Language, workdir: str) -> list[str]:
    """Files a successful compile produced and a run needs."""
    if language.key in ("c", "cpp"):
        return ["solution"] if os.path.isfile(
            os.path.join(workdir, "solution")) else []
    if language.key == "java":
        try:
            return sorted(n for n in os.listdir(workdir)
                          if n.endswith(".class"))
        except OSError:
            return []
    return []


@dataclass
class RunResult:
    status: str  # ok | runtime_error | compile_error | tle | unavailable
    stdout: str = ""
    stderr: str = ""
    runtime_ms: int = 0
    memory_kb: int | None = None  # peak child RSS (ru_maxrss, KB on Linux)
    message: str = ""
    errors: list = field(default_factory=list)  # structured, see errors.py
    cache_hit: bool = False  # compiled binary came from the compile cache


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


def _truncate(data: bytes, truncated: bool = False) -> str:
    if truncated or len(data) > OUTPUT_CAP_BYTES:
        return (data[:OUTPUT_CAP_BYTES].decode("utf-8", "replace")
                + "\n[output truncated]")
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


@dataclass
class _ProcOutcome:
    returncode: int | None
    stdout: bytes = b""
    stderr: bytes = b""
    stdout_truncated: bool = False
    stderr_truncated: bool = False
    timed_out: bool = False


def _drain_capped(stream, sink: list[bytes], truncated: list[bool]) -> None:
    """Read a pipe to EOF keeping at most OUTPUT_CAP_BYTES. Excess is
    drained and discarded (never buffered), so a program printing
    gigabytes cannot grow server memory or block on a full pipe."""
    kept = 0
    try:
        while True:
            chunk = stream.read1(65536) if hasattr(stream, "read1") \
                else stream.read(65536)
            if not chunk:
                break
            if kept < OUTPUT_CAP_BYTES:
                piece = chunk[:OUTPUT_CAP_BYTES - kept]
                sink.append(piece)
                kept += len(piece)
                if len(piece) < len(chunk):
                    truncated[0] = True
            else:
                truncated[0] = True
    except (OSError, ValueError):
        pass


def _run_capped(cmd: list[str], *, stdin_data: bytes, timeout: float,
                **popen_kwargs) -> _ProcOutcome:
    """subprocess.run replacement with capped capture, scrubbed-env /
    rlimit kwargs supplied by the caller, and process-group kill on
    timeout (children spawned by the program die with it)."""
    proc = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, **popen_kwargs)
    out_sink: list[bytes] = []
    err_sink: list[bytes] = []
    out_trunc, err_trunc = [False], [False]
    readers = [
        threading.Thread(target=_drain_capped,
                         args=(proc.stdout, out_sink, out_trunc), daemon=True),
        threading.Thread(target=_drain_capped,
                         args=(proc.stderr, err_sink, err_trunc), daemon=True),
    ]
    for reader in readers:
        reader.start()

    def _feed_stdin() -> None:
        try:
            if stdin_data:
                proc.stdin.write(stdin_data)
            proc.stdin.close()
        except (BrokenPipeError, OSError, ValueError):
            pass

    feeder = threading.Thread(target=_feed_stdin, daemon=True)
    feeder.start()
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill_process_group(proc.pid)
        proc.wait()
    for reader in readers:
        reader.join(timeout=5)
    feeder.join(timeout=1)
    return _ProcOutcome(
        returncode=proc.returncode,
        stdout=b"".join(out_sink), stderr=b"".join(err_sink),
        stdout_truncated=out_trunc[0], stderr_truncated=err_trunc[0],
        timed_out=timed_out)


class _Prepared:
    """A compiled/ready program in a temp dir, reusable across test cases."""

    def __init__(self, language: Language, code: str):
        self.language = language
        self._tmp = tempfile.TemporaryDirectory(prefix="codearena-")
        self.workdir = self._tmp.name
        self.compile_error: str | None = None
        self.cache_hit = False
        path = os.path.join(self.workdir, language.filename)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(code)
        if language.compile_cmd:
            cache_key = _cache_key(language, code)
            if _compile_cache.lookup(cache_key, self.workdir):
                self.cache_hit = True
                return
            outcome = _run_capped(
                sandbox_wrap(list(language.compile_cmd), self.workdir),
                stdin_data=b"", timeout=COMPILE_TIMEOUT_SECONDS,
                **sandbox_kwargs(language.key, self.workdir,
                                 cpu_seconds=int(COMPILE_TIMEOUT_SECONDS) + 5,
                                 compile_step=True))
            if outcome.timed_out:
                self.compile_error = "Compilation timed out."
            elif outcome.returncode != 0:
                self.compile_error = _truncate(
                    outcome.stderr or outcome.stdout,
                    outcome.stderr_truncated or outcome.stdout_truncated)
            else:
                artifacts = _compiled_artifacts(language, self.workdir)
                if artifacts:
                    _compile_cache.store(cache_key, self.workdir, artifacts)

    def run(self, stdin: str, time_limit: float | None = None) -> RunResult:
        limit = time_limit if time_limit is not None else TIME_LIMIT_SECONDS
        start = time.perf_counter()
        outcome = _run_capped(
            sandbox_wrap(list(self.language.run_cmd), self.workdir),
            stdin_data=stdin.encode("utf-8"), timeout=limit,
            **sandbox_kwargs(self.language.key, self.workdir,
                             cpu_seconds=int(math.ceil(limit)) + 1))
        runtime_ms = int((time.perf_counter() - start) * 1000)
        if outcome.timed_out:
            return RunResult(
                status="tle",
                stdout=_truncate(outcome.stdout, outcome.stdout_truncated),
                stderr=_truncate(outcome.stderr, outcome.stderr_truncated),
                runtime_ms=int(limit * 1000),
                message=f"Exceeded {limit:g}s time limit.",
                cache_hit=self.cache_hit,
            )
        peak_kb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        stdout = _truncate(outcome.stdout, outcome.stdout_truncated)
        stderr_text = _truncate(outcome.stderr, outcome.stderr_truncated)
        if outcome.returncode != 0:
            errors = error_parser.parse_errors(self.language.key, stderr_text)
            sig_error = signal_error(outcome.returncode)
            if sig_error is not None:
                if not errors:
                    errors = [sig_error]
                if sig_error["message"] not in stderr_text:
                    stderr_text = (stderr_text.rstrip() + "\n"
                                   + sig_error["message"]).strip()
            return RunResult(status="runtime_error", stdout=stdout,
                             stderr=stderr_text, runtime_ms=runtime_ms,
                             memory_kb=int(peak_kb), errors=errors,
                             cache_hit=self.cache_hit)
        return RunResult(status="ok", stdout=stdout, stderr=stderr_text,
                         runtime_ms=runtime_ms, memory_kb=int(peak_kb),
                         cache_hit=self.cache_hit)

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


# Python syntax problems are compile-time failures, not runtime ones:
# the program never started. Mapped to a Compile Error verdict in
# judge() (run_custom keeps status="runtime_error" with the structured
# SyntaxError entry, as before).
PYTHON_SYNTAX_ERROR_TYPES = {"SyntaxError", "IndentationError", "TabError"}


def is_python_syntax_error(language_key: str, errors: list) -> bool:
    return language_key == "python" and any(
        isinstance(e, dict) and e.get("type") in PYTHON_SYNTAX_ERROR_TYPES
        for e in errors)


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
    syntax_errors: list = []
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
                if is_python_syntax_error(language_key, run.errors):
                    # A property of the code, not of the (possibly
                    # hidden) test — safe to surface at top level.
                    syntax_errors = syntax_errors or run.errors
                    if verdict == "Accepted":
                        verdict = "Compile Error"
                elif verdict == "Accepted":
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
    # Per-test errors are already redacted for hidden tests, so this
    # only ever surfaces revealed-test errors (plus syntax errors).
    first_errors = next((t.errors for t in results if t.errors),
                        syntax_errors)
    return JudgeResult(verdict=verdict, passed=passed, total=len(tests),
                       runtime_ms=total_runtime, memory_kb=peak_memory_kb,
                       tests=results,
                       errors=first_errors, language=language_key)
