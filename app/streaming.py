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
"""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from . import errors as error_parser
from .judge import CODE_CAP_BYTES, LANGUAGES, normalize, sandbox_wrap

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
    status: str = "queued"           # queued|running|finished|stopped
    events: list[dict] = field(default_factory=list)
    queue: asyncio.Queue = field(default_factory=asyncio.Queue)
    task: asyncio.Task | None = None
    proc: asyncio.subprocess.Process | None = None
    stop_requested: bool = False
    created_at: float = field(default_factory=time.time)
    result: dict = field(default_factory=dict)

    def emit(self, event: dict) -> None:
        event.setdefault("seq", len(self.events))
        self.events.append(event)
        self.queue.put_nowait(event)


class ExecutionManager:
    def __init__(self) -> None:
        self.executions: dict[str, Execution] = {}
        self._rate: dict[str, list[float]] = {}

    # -- admission control -------------------------------------------------
    def create(self, **kwargs: Any) -> Execution:
        owner = kwargs["owner"]
        now = time.time()
        active = [e for e in self.executions.values()
                  if e.owner == owner and e.status in ("queued", "running")]
        if len(active) >= MAX_CONCURRENT_PER_USER:
            raise ExecutionRejected(
                429, f"Too many running executions (max {MAX_CONCURRENT_PER_USER}). "
                     "Stop one first.")
        window = [t for t in self._rate.get(owner, []) if now - t < 60]
        if len(window) >= RATE_LIMIT_PER_MINUTE:
            raise ExecutionRejected(
                429, f"Rate limit reached ({RATE_LIMIT_PER_MINUTE} runs/minute). "
                     "Wait a moment and try again.")
        window.append(now)
        self._rate[owner] = window
        execution = Execution(id=uuid.uuid4().hex[:16], **kwargs)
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
        execution.task = asyncio.get_running_loop().create_task(
            _run_execution(execution))

    async def stop(self, execution: Execution) -> None:
        execution.stop_requested = True
        if execution.proc is not None and execution.proc.returncode is None:
            try:
                execution.proc.kill()
            except ProcessLookupError:
                pass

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
                kind: str, sink: list[str], budget: list[int]) -> None:
    while True:
        chunk = await stream.read(1024)
        if not chunk:
            break
        text = chunk.decode("utf-8", "replace")
        sink.append(text)
        if budget[0] > 0:
            execution.emit({"type": kind, "data": text[:budget[0]]})
            budget[0] -= len(text)
            if budget[0] <= 0:
                execution.emit({"type": "notice",
                                "data": "[output truncated — cap reached]\n"})


async def _spawn(execution: Execution, cmd: list[str], workdir: str):
    proc = await asyncio.create_subprocess_exec(
        *cmd, cwd=workdir,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    execution.proc = proc
    return proc


async def _run_one(execution: Execution, cmd: list[str], workdir: str,
                   stdin_data: str | None, time_limit: float,
                   stream_output: bool = True) -> dict:
    """Run one process, streaming output; stdin_data=None means interactive
    (stdin stays open for terminal typing until EOF/stop/timeout)."""
    proc = await _spawn(execution, sandbox_wrap(cmd, workdir), workdir)
    stdout_parts: list[str] = []
    stderr_parts: list[str] = []
    budget = [STREAM_OUTPUT_CAP]
    pumps = [
        asyncio.create_task(_pump(proc.stdout, execution,
                                  "stdout" if stream_output else "hidden_stdout",
                                  stdout_parts, budget if stream_output else [0])),
        asyncio.create_task(_pump(proc.stderr, execution, "stderr",
                                  stderr_parts, budget)),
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
        try:
            proc.kill()
        except ProcessLookupError:
            pass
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
                    stdin_data="", time_limit=COMPILE_TIMEOUT)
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
                if parsed:
                    execution.emit({"type": "runtime_error", "errors": parsed})
                execution.result = {
                    "verdict": ("Stopped" if result["stopped"] else
                                "Time Limit Exceeded" if result["timed_out"] else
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
                        verdict = "Runtime Error"
                elif normalize(run["stdout"]) == normalize(test["output"]):
                    status = "passed"
                    passed += 1
                else:
                    status = "failed"
                    if verdict == "Accepted":
                        verdict = "Wrong Answer"
                parsed = error_parser.parse_errors(execution.language,
                                                   run["stderr"])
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
        execution.emit({
            "type": "exit",
            "status": execution.status,
            "runtime_ms": int((time.perf_counter() - started) * 1000),
            "result": execution.result,
        })
