"""Visual dry-run tracer for CodeArena v6 (practice help only).

Runs student Python code in a sandboxed subprocess (same hardening as
the judge: scrubbed env, rlimits, own process group, capped output)
with an embedded ``sys.settrace`` runner. The runner appends one JSON
line per step to ``trace.jsonl`` in the workdir and flushes after
every step, so even when the parent has to kill an infinite loop on
timeout, the partial trace already on disk is returned.

Only frames from the student's own code (compiled with filename
``<user>``) are traced — stdlib frames never appear. At most
``MAX_STEPS`` steps are recorded; after that tracing stops gracefully
(``truncated=True``) but the program itself keeps running to
completion (or the timeout), so the final output is still real.

This is a practice aid. It is never used for contests, and it never
touches hidden test data: the only input is the stdin the student
typed themselves.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from . import judge as judge_engine

MAX_STEPS = 600
TIMEOUT_SECONDS = 5.0
CODE_CAP_BYTES = judge_engine.CODE_CAP_BYTES
STDIN_CAP_BYTES = 64 * 1024
_OUTPUT_CAP = judge_engine.OUTPUT_CAP_BYTES

# The runner is deliberately self-contained stdlib-only code: it runs
# inside the sandbox with a scrubbed environment and must not import
# anything from the app package.
_RUNNER = r'''
import io
import json
import math
import sys
import traceback

MAX_STEPS = 600
REPR_CAP = 120
ITEM_CAP = 30
LOCAL_CAP = 50
STACK_CAP = 100
STDOUT_SO_FAR_CAP = 2000
OUTPUT_CAP = 64 * 1024

_trace_fh = open("trace.jsonl", "w", encoding="utf-8")
_steps = 0
_truncated = False


class _CappedWriter(io.TextIOBase):
    """Captures user stdout (capped) and mirrors it to the real
    stdout so the parent still receives output after a timeout kill."""

    def __init__(self, real):
        self._real = real
        self._buf = []
        self._kept = 0

    def write(self, text):
        if not isinstance(text, str):
            text = str(text)
        if self._kept < OUTPUT_CAP:
            piece = text[: OUTPUT_CAP - self._kept]
            self._buf.append(piece)
            self._kept += len(piece)
            try:
                self._real.write(piece)
                self._real.flush()
            except Exception:
                pass
        return len(text)

    def flush(self):
        try:
            self._real.flush()
        except Exception:
            pass

    def value(self):
        return "".join(self._buf)


_writer = _CappedWriter(sys.__stdout__)


def _safe_repr(value):
    try:
        text = repr(value)
    except Exception:
        text = "<unrepresentable %s>" % type(value).__name__
    if len(text) > REPR_CAP:
        text = text[: REPR_CAP - 1] + "…"
    return text


def _safe_value(value, depth=0):
    """Return (True, json_safe_copy) or (False, None). Containers are
    copied with at most ITEM_CAP items; anything exotic is omitted so
    the step stays honest (type + repr still shown)."""
    if value is None or isinstance(value, bool):
        return True, value
    if isinstance(value, int):
        if value.bit_length() > 4096:
            return False, None
        return True, value
    if isinstance(value, float):
        return (True, value) if math.isfinite(value) else (False, None)
    if isinstance(value, str):
        return True, value[:500]
    if depth >= 3:
        return False, None
    if isinstance(value, (list, tuple)):
        out = []
        for item in list(value)[:ITEM_CAP]:
            ok, converted = _safe_value(item, depth + 1)
            out.append(converted if ok else _safe_repr(item))
        return True, out
    if isinstance(value, (set, frozenset)):
        out = []
        for item in list(value)[:ITEM_CAP]:
            ok, converted = _safe_value(item, depth + 1)
            out.append(converted if ok else _safe_repr(item))
        return True, out
    if isinstance(value, dict):
        out = {}
        for key, item in list(value.items())[:ITEM_CAP]:
            ok, converted = _safe_value(item, depth + 1)
            out[str(key)[:80]] = converted if ok else _safe_repr(item)
        return True, out
    return False, None


_SKIP_TYPES = (type(sys), type(len), type, type(lambda: 0))


def _snapshot_locals(frame):
    snapshot = {}
    try:
        items = list(frame.f_locals.items())
    except Exception:
        return snapshot
    for name, value in items[:LOCAL_CAP]:
        if name.startswith("__") and name.endswith("__"):
            continue
        if isinstance(value, _SKIP_TYPES):
            continue
        entry = {"type": type(value).__name__, "repr": _safe_repr(value)}
        ok, converted = _safe_value(value)
        if ok:
            entry["value"] = converted
        snapshot[name] = entry
    return snapshot


def _stack(frame):
    names = []
    current = frame
    while current is not None:
        if current.f_code.co_filename == "<user>":
            names.append(current.f_code.co_name)
        current = current.f_back
    names.reverse()
    return names[-STACK_CAP:]


def _record(frame, event, arg):
    global _steps, _truncated
    if _steps >= MAX_STEPS:
        _truncated = True
        sys.settrace(None)
        return None
    step = {
        "i": _steps,
        "line": frame.f_lineno or 1,
        "event": event,
        "func": frame.f_code.co_name,
        "locals": _snapshot_locals(frame),
        "stack": _stack(frame),
        "stdout_so_far": _writer.value()[:STDOUT_SO_FAR_CAP],
    }
    if event == "return":
        ok, converted = _safe_value(arg)
        step["return_repr"] = _safe_repr(arg)
        if ok:
            step["return_value"] = converted
    elif event == "exception" and arg is not None:
        exc_type, exc_value = arg[0], arg[1]
        step["exception"] = {
            "type": getattr(exc_type, "__name__", "Exception"),
            "message": str(exc_value)[:300],
        }
    try:
        _trace_fh.write(json.dumps(step) + "\n")
        _trace_fh.flush()
    except Exception:
        pass
    _steps += 1
    if _steps >= MAX_STEPS:
        _truncated = True
        sys.settrace(None)
        return None
    return _tracer


def _tracer(frame, event, arg):
    if frame.f_code.co_filename != "<user>":
        return None
    if event in ("call", "line", "return", "exception"):
        return _record(frame, event, arg)
    return _tracer


def _finish(error, exit_ok):
    meta = {
        "truncated": _truncated,
        "error": error,
        "output": _writer.value(),
        "exit_ok": exit_ok,
        "steps_recorded": _steps,
    }
    try:
        with open("result.json", "w", encoding="utf-8") as fh:
            json.dump(meta, fh)
    except Exception:
        pass
    try:
        _trace_fh.close()
    except Exception:
        pass


def main():
    with open("user_code.py", encoding="utf-8") as fh:
        code = fh.read()
    try:
        compiled = compile(code, "<user>", "exec")
    except SyntaxError as exc:
        _finish(
            {"type": type(exc).__name__, "message": exc.msg or str(exc),
             "line": exc.lineno},
            False,
        )
        return
    sys.stdout = _writer
    sys.stderr = _writer
    globals_dict = {"__name__": "__main__", "__builtins__": __builtins__}
    error = None
    exit_ok = True
    sys.settrace(_tracer)
    try:
        exec(compiled, globals_dict)
    except SystemExit as exc:
        if exc.code not in (None, 0):
            exit_ok = False
            error = {"type": "SystemExit",
                     "message": "Program exited with code %s" % (exc.code,),
                     "line": None}
    except BaseException as exc:  # noqa: BLE001 - report, never crash runner
        exit_ok = False
        line = None
        for frame_summary in traceback.extract_tb(exc.__traceback__):
            if frame_summary.filename == "<user>":
                line = frame_summary.lineno
        error = {"type": type(exc).__name__,
                 "message": str(exc)[:500], "line": line}
    finally:
        sys.settrace(None)
    _finish(error, exit_ok)


if __name__ == "__main__":
    main()
'''


def _drain_capped(stream, sink: list[bytes]) -> None:
    kept = 0
    try:
        while True:
            chunk = stream.read1(65536) if hasattr(stream, "read1") \
                else stream.read(65536)
            if not chunk:
                break
            if kept < _OUTPUT_CAP:
                piece = chunk[: _OUTPUT_CAP - kept]
                sink.append(piece)
                kept += len(piece)
    except (OSError, ValueError):
        pass


def _read_steps(workdir: Path) -> list[dict]:
    """Read trace.jsonl defensively: student code shares the workdir,
    so every line is validated and the count is capped again here."""
    steps: list[dict] = []
    try:
        raw = (workdir / "trace.jsonl").read_text(
            encoding="utf-8", errors="replace")
    except OSError:
        return steps
    for line in raw.splitlines():
        if len(steps) >= MAX_STEPS:
            break
        try:
            step = json.loads(line)
        except ValueError:
            continue
        if not isinstance(step, dict):
            continue
        if step.get("event") not in ("call", "line", "return", "exception"):
            continue
        if not isinstance(step.get("line"), int):
            continue
        step["i"] = len(steps)
        if not isinstance(step.get("locals"), dict):
            step["locals"] = {}
        if not isinstance(step.get("stack"), list):
            step["stack"] = []
        if not isinstance(step.get("stdout_so_far"), str):
            step["stdout_so_far"] = ""
        if not isinstance(step.get("func"), str):
            step["func"] = "<module>"
        steps.append(step)
    return steps


def _read_meta(workdir: Path) -> dict | None:
    try:
        meta = json.loads((workdir / "result.json").read_text(
            encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None
    if not isinstance(meta, dict):
        return None
    error = meta.get("error")
    if error is not None and not (
            isinstance(error, dict)
            and isinstance(error.get("type"), str)
            and isinstance(error.get("message"), str)):
        error = None
    return {
        "truncated": bool(meta.get("truncated")),
        "error": error,
        "output": meta.get("output") if isinstance(
            meta.get("output"), str) else "",
        "exit_ok": bool(meta.get("exit_ok")),
    }


def trace_code(code: str, stdin: str = "",
               timeout: float = TIMEOUT_SECONDS) -> dict:
    """Trace ``code`` (Python only) and return
    ``{steps, truncated, error, output, exit_ok}``.

    Raises ValueError for oversized code/stdin (router maps to 422).
    A timeout is NOT an exception: partial steps recorded before the
    kill are returned with a TimeoutError-shaped ``error``.
    """
    if len(code.encode("utf-8")) > CODE_CAP_BYTES:
        raise ValueError("Code exceeds the 100 KB limit.")
    stdin_bytes = (stdin or "").encode("utf-8")
    if len(stdin_bytes) > STDIN_CAP_BYTES:
        raise ValueError("Input exceeds the 64 KB limit.")

    with tempfile.TemporaryDirectory(prefix="codearena-trace-") as tmp:
        workdir = Path(tmp)
        (workdir / "runner.py").write_text(_RUNNER, encoding="utf-8")
        (workdir / "user_code.py").write_text(code, encoding="utf-8")
        cmd = judge_engine.sandbox_wrap(
            ["python3", "runner.py"], str(workdir))
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **judge_engine.sandbox_kwargs(
                "python", str(workdir),
                cpu_seconds=int(math.ceil(timeout)) + 2))
        out_sink: list[bytes] = []
        err_sink: list[bytes] = []
        readers = [
            threading.Thread(target=_drain_capped,
                             args=(proc.stdout, out_sink), daemon=True),
            threading.Thread(target=_drain_capped,
                             args=(proc.stderr, err_sink), daemon=True),
        ]
        for reader in readers:
            reader.start()

        def _feed() -> None:
            try:
                if stdin_bytes:
                    proc.stdin.write(stdin_bytes)
                proc.stdin.close()
            except (BrokenPipeError, OSError, ValueError):
                pass

        feeder = threading.Thread(target=_feed, daemon=True)
        feeder.start()
        timed_out = False
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            judge_engine.kill_process_group(proc.pid)
            proc.wait()
        for reader in readers:
            reader.join(timeout=5)
        feeder.join(timeout=1)

        steps = _read_steps(workdir)
        meta = _read_meta(workdir)
        captured = b"".join(out_sink).decode("utf-8", "replace")

    if timed_out:
        last_line = steps[-1]["line"] if steps else None
        return {
            "steps": steps,
            "truncated": True,
            "error": {
                "type": "TimeoutError",
                "message": (f"Program did not finish within {timeout:g}s — "
                            "likely an infinite loop. Showing the steps "
                            "recorded before it was stopped."),
                "line": last_line,
            },
            "output": captured or (
                steps[-1]["stdout_so_far"] if steps else ""),
            "exit_ok": False,
        }
    if meta is None:
        # Runner died without writing result.json (killed by a signal,
        # e.g. memory limit). Report honestly with whatever steps and
        # output survived.
        sig_error = judge_engine.signal_error(proc.returncode)
        error = sig_error or {
            "type": "RuntimeError",
            "message": "The traced program stopped unexpectedly.",
            "line": steps[-1]["line"] if steps else None,
        }
        return {
            "steps": steps,
            "truncated": len(steps) >= MAX_STEPS,
            "error": {"type": error["type"], "message": error["message"],
                      "line": error.get("line")},
            "output": captured,
            "exit_ok": False,
        }
    return {
        "steps": steps,
        "truncated": meta["truncated"],
        "error": meta["error"],
        "output": meta["output"] or captured,
        "exit_ok": meta["exit_ok"],
    }


# Keep the interpreter reference importable for tests/tooling.
PYTHON = sys.executable
