"""Admin PDF import: parse problems + test cases from a templated PDF.

Template format (multiple problems per PDF, markers are case-insensitive):

    === PROBLEM ===
    Title: Sum of Two Numbers
    Slug: sum-of-two            (optional; auto-generated from title)
    Difficulty: Easy            (Easy | Medium | Hard)
    Tags: Math, Basics
    Time Limit (ms): 2000       (optional)
    Statement:
    Read two integers and print their sum.
    Input Format:
    One line with two integers.
    Output Format:
    Print the sum.
    Constraints:
    - -10^9 <= a, b <= 10^9
    Example:
    Input:
    3 5
    Output:
    8
    Explanation:
    3 + 5 = 8.
    Test Case:
    Visibility: visible
    Input:
    3 5
    Output:
    8
    Test Case:
    Visibility: hidden
    Input:
    100 200
    Output:
    300
    === END PROBLEM ===

Parsing never publishes anything: the API returns a preview, the admin
reviews/edits it in the UI, and only an explicit confirm creates problems.
PDF content is treated as plain text data — nothing in it is executed.
"""

from __future__ import annotations

import io
import re
from typing import Any

MAX_PDF_BYTES = 10 * 1024 * 1024  # 10 MB

TEMPLATE_TEXT = """=== PROBLEM ===
Title: Multiply Two Numbers
Slug: multiply-two-numbers
Difficulty: Easy
Tags: Math, Basics
Time Limit (ms): 2000
Statement:
Read two integers and print their product.
Input Format:
A single line containing two space-separated integers a and b.
Output Format:
Print a * b as a single integer.
Constraints:
- -10^6 <= a, b <= 10^6
Example:
Input:
4 5
Output:
20
Explanation:
4 * 5 = 20.
Test Case:
Visibility: visible
Input:
4 5
Output:
20
Test Case:
Visibility: visible
Input:
-3 7
Output:
-21
Test Case:
Visibility: hidden
Input:
0 999
Output:
0
Test Case:
Visibility: hidden
Input:
1000000 1000000
Output:
1000000000000
=== END PROBLEM ===

=== PROBLEM ===
Title: Count Words in a Line
Difficulty: Easy
Tags: Strings
Statement:
Read one full line of text and print how many words it contains.
Words are separated by single spaces. An empty line has 0 words.
Input Format:
A single line of text.
Output Format:
Print the word count as an integer.
Constraints:
- 0 <= length of line <= 10000
Example:
Input:
the quick brown fox
Output:
4
Test Case:
Visibility: visible
Input:
the quick brown fox
Output:
4
Test Case:
Visibility: visible
Input:
hello
Output:
1
Test Case:
Visibility: hidden
Input:
one two three four five six
Output:
6
Test Case:
Visibility: hidden
Input:
CodeArena is a judge
Output:
4
=== END PROBLEM ===
"""


def slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return slug or "untitled-problem"


def extract_pdf_text(data: bytes) -> str:
    """Extract text with pypdf. Raises ValueError with a clear message."""
    if len(data) > MAX_PDF_BYTES:
        raise ValueError(
            f"PDF is too large ({len(data) // (1024 * 1024)} MB). "
            f"Maximum allowed is {MAX_PDF_BYTES // (1024 * 1024)} MB.")
    if not data[:5] == b"%PDF-":
        raise ValueError("That file is not a PDF. Upload a .pdf file in the "
                         "CodeArena template format.")
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:  # corrupt / encrypted / unreadable
        raise ValueError(f"Could not read this PDF ({exc}). "
                         "Make sure it is a text-based PDF, not a scanned image.") from exc
    text = "\n".join(pages)
    if not text.strip():
        raise ValueError("No text found in this PDF. Scanned/image PDFs are not "
                         "supported — export a text PDF in the template format.")
    return text


_FIELD_RE = re.compile(
    r"^(title|slug|difficulty|tags|time\s*limit(?:\s*\(ms\))?|visibility)\s*:\s*(.*)$",
    re.IGNORECASE)
_SECTION_RE = re.compile(
    r"^(statement|input\s*format|output\s*format|constraints|example|"
    r"test\s*case|input|output|explanation)\s*:?\s*$", re.IGNORECASE)


def _clean_block(lines: list[str]) -> str:
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(line.rstrip() for line in lines)


def parse_problems_text(text: str) -> dict[str, Any]:
    """Parse template text into problem dicts + per-problem errors/warnings.

    Returns {"problems": [...], "errors": [...]} where each problem dict
    matches the admin ProblemIn payload shape (plus "_errors" if invalid).
    """
    # Split into problem chunks. If markers are missing but a Title exists,
    # treat the whole document as one problem (forgiving), with a warning.
    chunks: list[str] = []
    warnings: list[str] = []
    parts = re.split(r"={2,}\s*PROBLEM\s*={2,}", text, flags=re.IGNORECASE)
    if len(parts) > 1:
        for part in parts[1:]:
            part = re.split(r"={2,}\s*END\s*PROBLEM\s*={2,}", part,
                            flags=re.IGNORECASE)[0]
            if part.strip():
                chunks.append(part)
    elif re.search(r"^\s*title\s*:", text, re.IGNORECASE | re.MULTILINE):
        chunks = [text]
        warnings.append("No '=== PROBLEM ===' markers found; treated the whole "
                        "PDF as a single problem. Use markers for multiple problems.")
    else:
        return {"problems": [], "warnings": warnings,
                "errors": ["No problems found. The PDF must follow the CodeArena "
                           "template: start each problem with '=== PROBLEM ===' "
                           "and include Title, Statement and Test Case blocks."]}

    problems, errors = [], []
    for idx, chunk in enumerate(chunks, start=1):
        problem, p_errors = _parse_chunk(chunk)
        if p_errors:
            errors.extend(f"Problem {idx}: {e}" for e in p_errors)
            problem["_errors"] = p_errors
        problems.append(problem)
    return {"problems": problems, "warnings": warnings, "errors": errors}


def _parse_chunk(chunk: str) -> tuple[dict[str, Any], list[str]]:
    problem: dict[str, Any] = {
        "title": "", "slug": "", "difficulty": "Easy", "tags": [],
        "statement": "", "input_format": "", "output_format": "",
        "constraints": [], "examples": [], "starter_code": {},
        "time_limit_ms": 2000, "is_published": False, "test_cases": [],
    }
    errors: list[str] = []
    section: str | None = None          # statement/input_format/.../example/test
    sub: str | None = None              # input/output/explanation inside example/test
    buffer: list[str] = []
    current_example: dict[str, str] | None = None
    current_test: dict[str, Any] | None = None

    def flush() -> None:
        nonlocal buffer
        text = _clean_block(buffer)
        buffer = []
        if section in ("statement", "input_format", "output_format"):
            problem[section] = (problem[section] + "\n" + text).strip() \
                if problem[section] else text
        elif section == "constraints":
            for line in text.split("\n"):
                line = line.strip().lstrip("-•* ").strip()
                if line:
                    problem["constraints"].append(line)
        elif section == "example" and current_example is not None and sub:
            current_example[sub] = text
        elif section == "test" and current_test is not None and sub:
            current_test[sub] = text

    for raw_line in chunk.split("\n"):
        line = raw_line.rstrip()
        stripped = line.strip()

        field = _FIELD_RE.match(stripped)
        section_match = _SECTION_RE.match(stripped)

        if field and section not in ("example", "test") or (
                field and field.group(1).lower() == "visibility"):
            flush()
            name = re.sub(r"\s+", " ", field.group(1).lower())
            value = field.group(2).strip()
            if name == "title":
                problem["title"] = value
            elif name == "slug":
                problem["slug"] = slugify(value)
            elif name == "difficulty":
                diff = value.capitalize()
                if diff in ("Easy", "Medium", "Hard"):
                    problem["difficulty"] = diff
                else:
                    errors.append(f"invalid Difficulty '{value}' "
                                  "(use Easy, Medium or Hard); defaulted to Easy.")
            elif name == "tags":
                problem["tags"] = [t.strip() for t in value.split(",") if t.strip()]
            elif name.startswith("time limit"):
                digits = re.sub(r"[^0-9]", "", value)
                if digits:
                    problem["time_limit_ms"] = max(250, min(10_000, int(digits)))
            elif name == "visibility" and current_test is not None:
                vis = value.lower()
                if vis in ("visible", "public", "shown", "sample"):
                    current_test["is_visible"] = True
                elif vis in ("hidden", "private", "secret"):
                    current_test["is_visible"] = False
                else:
                    errors.append(f"invalid Visibility '{value}' "
                                  "(use visible or hidden); defaulted to hidden.")
                    current_test["is_visible"] = False
            continue

        if section_match:
            name = re.sub(r"\s+", " ", section_match.group(1).lower())
            flush()
            if name in ("statement", "input format", "output format", "constraints"):
                section = name.replace(" ", "_")
                sub = None
            elif name == "example":
                section, sub = "example", None
                current_example = {"input": "", "output": "", "explanation": ""}
                problem["examples"].append(current_example)
            elif name == "test case":
                section, sub = "test", None
                current_test = {"input": "", "output": "", "is_visible": False}
                problem["test_cases"].append(current_test)
            elif name in ("input", "output", "explanation") and section in ("example", "test"):
                sub = name
            else:
                buffer.append(line)
            continue

        buffer.append(line)
    flush()

    if not problem["slug"]:
        problem["slug"] = slugify(problem["title"]) if problem["title"] else ""
    if not problem["title"]:
        errors.append("missing 'Title:'.")
    if len(problem["statement"]) < 10:
        errors.append("missing or too short 'Statement:' section.")
    if not problem["test_cases"]:
        errors.append("no 'Test Case:' blocks found.")
    elif not any(t["is_visible"] for t in problem["test_cases"]):
        errors.append("no visible test case — mark at least one "
                      "'Visibility: visible'.")
    for i, t in enumerate(problem["test_cases"], start=1):
        if t["output"] == "" and t["input"] == "":
            errors.append(f"test case {i} has empty Input and Output.")
    problem["examples"] = [e for e in problem["examples"]
                           if e["input"] or e["output"]]
    return problem, errors


def parse_pdf(data: bytes) -> dict[str, Any]:
    return parse_problems_text(extract_pdf_text(data))


def build_template_pdf() -> bytes:
    """Generate the downloadable sample/template PDF (reportlab)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (Paragraph, Preformatted, SimpleDocTemplate,
                                    Spacer)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm,
                            rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=16 * mm,
                            title="CodeArena Problem Import Template",
                            author="CodeArena")
    title_style = ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=17,
                                 leading=21, textColor="#111827")
    body_style = ParagraphStyle("b", fontName="Helvetica", fontSize=10.5,
                                leading=15, textColor="#374151")
    mono_style = ParagraphStyle("m", fontName="Courier", fontSize=9.5,
                                leading=13.5, textColor="#111827")
    story = [
        Paragraph("CodeArena — Problem Import Template", title_style),
        Spacer(1, 4 * mm),
        Paragraph(
            "Write problems in exactly this format and upload the PDF from "
            "Admin &rarr; Import PDF. One PDF may contain many problems. "
            "Each test case must declare <b>Visibility: visible</b> (shown to "
            "students) or <b>Visibility: hidden</b> (used only for judging). "
            "After upload you will see a preview to review and edit before "
            "anything is created. The two sample problems below are ready "
            "to import as-is.", body_style),
        Spacer(1, 6 * mm),
        Preformatted(TEMPLATE_TEXT, mono_style),
    ]
    doc.build(story)
    return buf.getvalue()
