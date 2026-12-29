"""Structured error parsing for CodeArena.

Raw compiler/interpreter output is unreadable for students. This module
turns stderr from Python, Node, gcc/g++ and javac/java into structured
errors — type, message, line, column — so the UI can highlight the exact
editor line, show a friendly summary, and still offer the raw output.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class CodeError:
    type: str                 # SyntaxError | NameError | CompileError | ...
    message: str
    line: int | None = None
    column: int | None = None
    summary: str = ""         # one friendly line for the student

    def as_dict(self) -> dict:
        return {"type": self.type, "message": self.message,
                "line": self.line, "column": self.column,
                "summary": self.summary}


_FRIENDLY = {
    "SyntaxError": "Your code has a syntax mistake — check the highlighted line.",
    "IndentationError": "Indentation is off — Python needs consistent spaces.",
    "NameError": "You used a name that was never defined. Check spelling and order.",
    "TypeError": "A value of the wrong type was used in an operation.",
    "ValueError": "A value could not be converted or is out of the expected range.",
    "IndexError": "You accessed a position that does not exist in the list/string.",
    "KeyError": "That key does not exist in the dictionary.",
    "ZeroDivisionError": "Division by zero — guard the denominator.",
    "RecursionError": "Recursion went too deep — check your base case.",
    "ReferenceError": "You used a variable that was never declared.",
    "RangeError": "A value is outside the allowed range (often deep recursion).",
    "CompileError": "The code did not compile — fix the highlighted line first.",
    "RuntimeError": "The program crashed while running.",
    "NullPointerException": "You called a method on a null object.",
    "ArrayIndexOutOfBoundsException": "Array index out of bounds.",
    "NumberFormatException": "A string could not be parsed as a number.",
    "InputMismatchException": "Input type does not match what Scanner expected.",
    "NoSuchElementException": "Program tried to read more input than was given.",
    "EOFError": "Program tried to read more input than was given.",
    "SegmentationFault": "Segmentation fault — invalid memory access (array/pointer).",
}


def _friendly(err_type: str, line: int | None) -> str:
    base = _FRIENDLY.get(err_type, "Something went wrong while running your code.")
    return f"Line {line}: {base}" if line else base


def _parse_python(stderr: str) -> list[CodeError]:
    errors: list[CodeError] = []
    # Last traceback frame in the student's file wins for runtime errors;
    # SyntaxError blocks carry their own File/line.
    frames = re.findall(r'File "[^"]+", line (\d+)', stderr)
    exc = re.search(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Warning))"
                    r"(?::\s*(.*))?$", stderr, re.MULTILINE)
    if exc:
        err_type = exc.group(1).split(".")[-1]
        message = (exc.group(2) or "").strip()
        line = int(frames[-1]) if frames else None
        errors.append(CodeError(err_type, message or err_type, line,
                                summary=_friendly(err_type, line)))
    return errors


def _parse_javascript(stderr: str) -> list[CodeError]:
    errors: list[CodeError] = []
    # Node: /path/solution.js:3  or  at Object.<anonymous> (/path/solution.js:3:5)
    loc = re.search(r"solution\.js:(\d+)(?::(\d+))?", stderr)
    exc = re.search(r"^([A-Za-z]*Error):\s*(.*)$", stderr, re.MULTILINE)
    if exc:
        err_type = exc.group(1)
        line = int(loc.group(1)) if loc else None
        col = int(loc.group(2)) if loc and loc.group(2) else None
        errors.append(CodeError(err_type, exc.group(2).strip(), line, col,
                                _friendly(err_type, line)))
    elif loc:
        line = int(loc.group(1))
        errors.append(CodeError("RuntimeError", stderr.strip().splitlines()[-1],
                                line, summary=_friendly("RuntimeError", line)))
    return errors


def _parse_gcc(stderr: str) -> list[CodeError]:
    errors: list[CodeError] = []
    # solution.cpp:4:5: error: 'x' was not declared in this scope
    for m in re.finditer(r"solution\.(?:cpp|c):(\d+)(?::(\d+))?:\s*"
                         r"(fatal error|error|warning):\s*(.+)", stderr):
        if m.group(3) == "warning" and errors:
            continue
        line = int(m.group(1))
        errors.append(CodeError(
            "CompileError", m.group(4).strip(), line,
            int(m.group(2)) if m.group(2) else None,
            _friendly("CompileError", line)))
        if len(errors) >= 5:
            break
    if not errors and re.search(r"segmentation fault|segfault", stderr, re.I):
        errors.append(CodeError("SegmentationFault", "Segmentation fault (core dumped)",
                                None, summary=_friendly("SegmentationFault", None)))
    return errors


def _parse_java(stderr: str) -> list[CodeError]:
    errors: list[CodeError] = []
    # Compile: Main.java:4: error: ';' expected
    for m in re.finditer(r"Main\.java:(\d+):\s*error:\s*(.+)", stderr):
        line = int(m.group(1))
        errors.append(CodeError("CompileError", m.group(2).strip(), line,
                                summary=_friendly("CompileError", line)))
        if len(errors) >= 5:
            break
    if errors:
        return errors
    # Runtime: Exception in thread "main" java.lang.NullPointerException: ...
    #          at Main.main(Main.java:6)
    exc = re.search(r'Exception in thread "[^"]*"\s+([\w.]+)(?::\s*(.*))?', stderr)
    if exc:
        err_type = exc.group(1).split(".")[-1]
        loc = re.search(r"\(Main\.java:(\d+)\)", stderr)
        line = int(loc.group(1)) if loc else None
        errors.append(CodeError(err_type, (exc.group(2) or err_type).strip(), line,
                                summary=_friendly(err_type, line)))
    return errors


_PARSERS = {
    "python": _parse_python,
    "javascript": _parse_javascript,
    "cpp": _parse_gcc,
    "c": _parse_gcc,
    "java": _parse_java,
}


def parse_errors(language: str, stderr: str) -> list[dict]:
    """Parse stderr into structured errors (dicts ready for JSON)."""
    if not stderr or not stderr.strip():
        return []
    parser = _PARSERS.get(language)
    if parser is None:
        return []
    try:
        return [e.as_dict() for e in parser(stderr)]
    except Exception:  # parsing must never break judging
        return []
