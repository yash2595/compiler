"""Live streaming execution engine for CodeArena v3.

Unlike the batch judge (run, wait, get everything at once), this engine
runs code as a real terminal session:

  * compile steps are emitted as `$ g++ ...` command events,
  * stdout/stderr stream to the browser line/chunk by chunk over SSE
    while the program is still running,
  * stdin can be typed into the running program (interactive custom run),
  * a Stop button kills the process,
  * test-case mode emits per-test pending/running/passed/failed events
    live, hidden test data still never leaves the server.

Sessions are in-memory with a replay buffer, so an SSE client that
connects a moment late still receives every event from the start.
Concurrency is capped per user and executions are rate-limited.

Children get the same hardening as the batch judge (app/judge.py):
scrubbed environment, own process group killed on stop/timeout, and
POSIX rlimits. In test/submit mode NEITHER stdout NOR stderr is
streamed — a program can print the hidden input it was fed to stderr,
so pumping stderr there would leak hidden tests; visible-test details
are reported in the test_result event instead.
"""

from __future__ import annotations

import asyncio
import math
import os
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from . import errors as error_parser
from . import security as security_mod
from .judge import (CODE_CAP_BYTES, LANGUAGES, is_python_syntax_error,
                    kill_process_group, normalize, sandbox_kwargs,
                    sandbox_wrap, signal_error)

MAX_CONCURRENT_PER_USER = int(os.environ.get("CODEARENA_MAX_CONCURRENT", "2"))
RATE_LIMIT_PER_MINUTE = int(os.environ.get("CODEARENA_RATE_LIMIT", "30"))
STREAM_OUTPUT_CAP = 256 * 1024
CUSTOM_TIME_LIMIT = float(os.environ.get("CODEARENA_CUSTOM_TIME_LIMIT", "15"))
COMPILE_TIMEOUT = 15.0


class ExecutionRejected(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


@dataclass
class Execution:
    id: str
    owner: str                       # user id as str, or "api"
    mode: str                        # custom | tests | submit
    language: str
    code: str
    stdin: str = ""
    interactive: bool = False
    tests: list[dict] = field(default_factory=list)   # input/output/visible
    time_limit: float = 2.0
    on_complete: Callable[[dict], dict] | None = None  # persist submission
    rate_key: str = ""               # shared judge-limiter bucket
    status: str = "queued"           # queued|running|finished|stopped
    events: list[dict] = field(default_factory=list)
    queue: asyncio.Queue = field(default_factory=asyncio.Queue)
    task: asyncio.Task | None = None
    proc: asyncio.subprocess.Process | None = None
    stop_requested: bool = False
    created_at: float = field(default_factory=time.time)
    result: dict = field(default_factory=dict)
    _slot: Any = field(default=None, repr=False)  # limiter context manager

    def emit(self, event: dict) -> None:
        event.setdefault("seq", len(self.events))
        self.events.append(event)
        self.queue.put_nowait(event)


class ExecutionManager:
    def __init__(self) -> None:
        self.executions: dict[str, Execution] = {}

    # -- admission control -------------------------------------------------
    def create(self, **kwargs: Any) -> Execution:
        # Shared with the batch judge endpoints (app/security.py): one
        # 30/minute + 2-concurrent bucket per user/IP across both, so
        # alternating streaming/batch cannot double the caps. The slot
        # is held for the execution's lifetime and released in
        # _run_execution's finally (before the exit event is emitted).
        owner = kwargs["owner"]
        rate_key = kwargs.get("rate_key") or (
            "api" if owner == "api" else f"user:{owner}")
        kwargs["rate_key"] = rate_key
        slot = security_mod.judge_slot_key(rate_key)
        try:
            slot.__enter__()
        except security_mod.RateLimitExceeded as exc:
            raise ExecutionRejected(exc.status_code, exc.message) from exc
        now = time.time()
        execution = Execution(id=uuid.uuid4().hex[:16], **kwargs)
        execution._slot = slot
        self.executions[execution.id] = execution
        # Opportunistic cleanup of old finished sessions.
        for old_id, old in list(self.executions.items()):
            if old.status in ("finished", "stopped") and now - old.created_at > 600:
                del self.executions[old_id]
        return execution

    def get(self, execution_id: str, owner: str) -> Execution | None:
        execution = self.executions.get(execution_id)
        if execution is None or execution.owner != owner:
            return None
        return execution

    def start(self, execution: Execution) -> None:
        try:
            execution.task = asyncio.get_running_loop().create_task(
                _run_execution(execution))
        except Exception:
            _release_slot(execution)
            raise

    async def stop(self, execution: Execution) -> None:
        execution.stop_requested = True
        if execution.proc is not None and execution.proc.returncode is None:
            # Whole process group: children the program spawned must
            # not outlive the Stop button.
            kill_process_group(execution.proc.pid)

    async def write_stdin(self, execution: Execution, data: str,
                          eof: bool = False) -> bool:
        proc = execution.proc
        if proc is None or proc.stdin is None or proc.returncode is not None:
            return False
        try:
            if data:
                proc.stdin.write(data.encode("utf-8"))
                await proc.stdin.drain()
            if eof and not proc.stdin.is_closing():
                proc.stdin.close()
            return True
        except (BrokenPipeError, ConnectionResetError):
            return False


manager = ExecutionManager()


def _release_slot(execution: Execution) -> None:
    slot, execution._slot = execution._slot, None
    if slot is not None:
        slot.__exit__(None, None, None)


def _display_cmd(cmd: tuple[str, ...] | list[str]) -> str:
    return "$ " + " ".join(cmd)


def _run_command(language_key: str) -> list[str]:
    lang = LANGUAGES[language_key]
    cmd = list(lang.run_cmd)
    if language_key == "python":
        cmd = ["python3", "-u", lang.filename]      # unbuffered: live prints
    elif language_key in ("cpp", "c") and shutil.which("stdbuf"):
        cmd = ["stdbuf", "-oL", "-eL", *cmd]        # line-buffered terminal feel
    return cmd


async def _pump(stream: asyncio.StreamReader, execution: Execution,
                kind: str, sink: list[str], budget: list[int],
                emit_output: bool = True) -> None:
    """Drain one pipe. The sink is hard-capped at STREAM_OUTPUT_CAP
    (excess drained and discarded, never buffered), and when
    emit_output is False nothing is emitted at all — test/submit mode
    must not stream stdout OR stderr, or hidden test data the program
    echoes would leak to the client."""
    sink_chars = 0
    sink_truncated = False
    while True:
        chunk = await stream.read(4096)
        if not chunk:
            break
        text = chunk.decode("utf-8", "replace")
        if sink_chars < STREAM_OUTPUT_CAP:
            piece = text[:STREAM_OUTPUT_CAP - sink_chars]
            sink.append(piece)
            sink_chars += len(piece)
            if len(piece) < len(text):
                sink_truncated = True
        else:
            sink_truncated = True
        if emit_output and budget[0] > 0:
            execution.emit({"type": kind, "data": text[:budget[0]]})
            budget[0] -= len(text)
            if budget[0] <= 0:
                execution.emit({"type": "notice",
                                "data": "[output truncated — cap reached]\n"})
    if sink_truncated:
        sink.append("\n[output truncated]")


async def _spawn(execution: Execution, cmd: list[str], workdir: str,
                 *, cpu_seconds: int, compile_step: bool = False):
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **sandbox_kwargs(execution.language, workdir,
                         cpu_seconds=cpu_seconds,
                         compile_step=compile_step),
    )
    execution.proc = proc
    return proc


async def _run_one(execution: Execution, cmd: list[str], workdir: str,
                   stdin_data: str | None, time_limit: float,
                   stream_output: bool = True,
                   compile_step: bool = False) -> dict:
    """Run one process, streaming output; stdin_data=None means interactive
    (stdin stays open for terminal typing until EOF/stop/timeout).
    stream_output=False (test/submit mode) suppresses BOTH stdout and
    stderr events — see module docstring (hidden-test leak)."""
    proc = await _spawn(
        execution, sandbox_wrap(cmd, workdir), workdir,
        cpu_seconds=int(math.ceil(time_limit)) + 1
        + (5 if compile_step else 0),
        compile_step=compile_step)
    stdout_parts: list[str] = []
    stderr_parts: list[str] = []
    budget = [STREAM_OUTPUT_CAP]
    pumps = [
        asyncio.create_task(_pump(proc.stdout, execution, "stdout",
                                  stdout_parts, budget,
                                  emit_output=stream_output)),
        asyncio.create_task(_pump(proc.stderr, execution, "stderr",
                                  stderr_parts, budget,
                                  emit_output=stream_output)),
    ]
    if stdin_data is not None:
        try:
            proc.stdin.write(stdin_data.encode("utf-8"))
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        if not proc.stdin.is_closing():
            proc.stdin.close()
    start = time.perf_counter()
    timed_out = False
    try:
        await asyncio.wait_for(proc.wait(), timeout=time_limit)
    except asyncio.TimeoutError:
        timed_out = True
        kill_process_group(proc.pid)
        await proc.wait()
    await asyncio.gather(*pumps, return_exceptions=True)
    execution.proc = None
    return {
        "exit_code": proc.returncode,
        "stdout": "".join(stdout_parts),
        "stderr": "".join(stderr_parts),
        "runtime_ms": int((time.perf_counter() - start) * 1000),
        "timed_out": timed_out,
        "stopped": execution.stop_requested,
    }


async def _run_execution(execution: Execution) -> None:
    execution.status = "running"
    lang = LANGUAGES.get(execution.language)
    started = time.perf_counter()
    try:
        if lang is None:
            execution.emit({"type": "error", "message":
                            f"Unknown language: {execution.language}"})
            execution.result = {"verdict": "Language Unavailable"}
            return
        if len(execution.code.encode("utf-8")) > CODE_CAP_BYTES:
            execution.emit({"type": "error", "message": "Code exceeds 100 KB limit."})
            execution.result = {"verdict": "Runtime Error"}
            return
        if shutil.which(lang.toolchain) is None:
            msg = (f"{lang.label} is not available on this server "
                   f"({lang.toolchain} not found).")
            execution.emit({"type": "error", "message": msg})
            execution.result = {"verdict": "Language Unavailable", "message": msg}
            return

        with tempfile.TemporaryDirectory(prefix="codearena-stream-") as workdir:
            with open(os.path.join(workdir, lang.filename), "w",
                      encoding="utf-8") as fh:
                fh.write(execution.code)

            # ---- compile step (streamed like a real terminal) ----
            if lang.compile_cmd:
                execution.emit({"type": "command",
                                "data": _display_cmd(lang.compile_cmd) + "\n"})
                compile_run = await _run_one(
                    execution, list(lang.compile_cmd), workdir,
                    stdin_data="", time_limit=COMPILE_TIMEOUT,
                    compile_step=True)
                if compile_run["exit_code"] != 0:
                    parsed = error_parser.parse_errors(
                        execution.language, compile_run["stderr"])
                    execution.emit({"type": "compile_error",
                                    "errors": parsed,
                                    "stderr": compile_run["stderr"]})
                    execution.result = {
                        "verdict": "Compile Error", "passed": 0,
                        "total": len(execution.tests), "errors": parsed,
                        "runtime_ms": compile_run["runtime_ms"]}
                    if execution.on_complete:
                        execution.result.update(
                            execution.on_complete(execution.result) or {})
                    return
                execution.emit({"type": "notice", "data": "Compiled successfully.\n"})

            run_cmd = _run_command(execution.language)

            # ---- custom / interactive terminal run ----
            if execution.mode == "custom":
                execution.emit({"type": "command",
                                "data": _display_cmd(
                                    [c for c in run_cmd if c not in
                                     ("stdbuf", "-oL", "-eL", "-u")]) + "\n"})
                result = await _run_one(
                    execution, run_cmd, workdir,
                    stdin_data=None if execution.interactive else execution.stdin,
                    time_limit=CUSTOM_TIME_LIMIT)
                parsed = error_parser.parse_errors(execution.language,
                                                   result["stderr"])
                if not parsed:
                    sig = signal_error(result["exit_code"])
                    parsed = [sig] if sig else []
                if parsed:
                    execution.emit({"type": "runtime_error", "errors": parsed})
                execution.result = {
                    "verdict": ("Stopped" if result["stopped"] else
                                "Time Limit Exceeded" if result["timed_out"] else
                                "Compile Error" if is_python_syntax_error(
                                    execution.language, parsed) else
                                "Runtime Error" if result["exit_code"] != 0 else "OK"),
                    "exit_code": result["exit_code"],
                    "runtime_ms": result["runtime_ms"], "errors": parsed}
                return

            # ---- test-case / submit run: live per-test events ----
            passed = 0
            total_runtime = 0
            verdict = "Accepted"
            test_results: list[dict] = []
            for i, test in enumerate(execution.tests):
                visible = bool(test.get("visible"))
                execution.emit({"type": "test_start", "index": i + 1,
                                "visible": visible,
                                "total": len(execution.tests)})
                if execution.stop_requested:
                    verdict = "Stopped"
                    break
                run = await _run_one(
                    execution, run_cmd, workdir,
                    stdin_data=test["input"], time_limit=execution.time_limit,
                    stream_output=False)
                total_runtime += run["runtime_ms"]
                if run["stopped"]:
                    status, verdict = "stopped", "Stopped"
                elif run["timed_out"]:
                    status = "tle"
                    if verdict == "Accepted":
                        verdict = "Time Limit Exceeded"
                elif run["exit_code"] != 0:
                    status = "runtime_error"
                    if verdict == "Accepted":
                        verdict = ("Compile Error" if is_python_syntax_error(
                            execution.language,
                            error_parser.parse_errors(execution.language,
                                                      run["stderr"]))
                            else "Runtime Error")
                elif normalize(run["stdout"]) == normalize(test["output"]):
                    status = "passed"
                    passed += 1
                else:
                    status = "failed"
                    if verdict == "Accepted":
                        verdict = "Wrong Answer"
                parsed = error_parser.parse_errors(execution.language,
                                                   run["stderr"])
                if not parsed:
                    sig = signal_error(run["exit_code"])
                    parsed = [sig] if sig else []
                event = {"type": "test_result", "index": i + 1,
                         "visible": visible, "status": status,
                         "runtime_ms": run["runtime_ms"],
                         "errors": parsed if visible else []}
                if visible:
                    event.update({"input": test["input"],
                                  "expected": test["output"],
                                  "actual": run["stdout"],
                                  "stderr": run["stderr"]})
                execution.emit(event)
                test_results.append({k: event[k] for k in
                                     ("index", "visible", "status", "runtime_ms")})
            if passed == len(execution.tests) and execution.tests:
                verdict = "Accepted"
            execution.result = {
                "verdict": verdict, "passed": passed,
                "total": len(execution.tests), "runtime_ms": total_runtime,
                "tests": test_results}
            if execution.mode == "submit" and execution.on_complete:
                execution.result.update(
                    execution.on_complete(execution.result) or {})
    except Exception as exc:  # engine must always terminate the stream
        execution.emit({"type": "error", "message": f"Execution failed: {exc}"})
        execution.result = {"verdict": "Runtime Error", "message": str(exc)}
    finally:
        execution.status = "stopped" if execution.stop_requested else "finished"
        # Release before emitting exit so a client that immediately
        # starts the next run never races its own finished slot.
        _release_slot(execution)
        execution.emit({
            "type": "exit",
            "status": execution.status,
            "runtime_ms": int((time.perf_counter() - started) * 1000),
            "result": execution.result,
        })
