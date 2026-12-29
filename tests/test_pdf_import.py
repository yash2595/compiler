"""Admin PDF import: template generation, parsing, preview, confirm, E2E."""
import uuid

from app import pdf_import


def test_template_pdf_parses_into_two_problems():
    pdf_bytes = pdf_import.build_template_pdf()
    assert pdf_bytes[:5] == b"%PDF-"
    result = pdf_import.parse_pdf(pdf_bytes)
    assert result["errors"] == [], result["errors"]
    assert len(result["problems"]) == 2

    multiply, words = result["problems"]
    assert multiply["title"] == "Multiply Two Numbers"
    assert multiply["slug"] == "multiply-two-numbers"
    assert multiply["difficulty"] == "Easy"
    assert multiply["tags"] == ["Math", "Basics"]
    assert len(multiply["test_cases"]) == 4
    visible = [t for t in multiply["test_cases"] if t["is_visible"]]
    hidden = [t for t in multiply["test_cases"] if not t["is_visible"]]
    assert len(visible) == 2 and len(hidden) == 2
    assert visible[0] == {"input": "4 5", "output": "20", "is_visible": True}
    assert hidden[1]["output"] == "1000000000000"
    assert multiply["examples"][0]["explanation"] == "4 * 5 = 20."

    assert words["title"] == "Count Words in a Line"
    assert words["slug"] == "count-words-in-a-line"  # auto-generated
    assert len(words["test_cases"]) == 4
    assert sum(t["is_visible"] for t in words["test_cases"]) == 2


def test_parser_reports_clear_errors():
    result = pdf_import.parse_problems_text(
        "=== PROBLEM ===\nTitle: Broken\nDifficulty: Impossible\n"
        "Statement:\nShort.\nTest Case:\nVisibility: maybe\n"
        "Input:\n1\nOutput:\n2\n=== END PROBLEM ===")
    assert result["problems"]
    joined = " ".join(result["errors"])
    assert "Difficulty" in joined
    assert "Visibility" in joined
    assert "visible" in joined

    empty = pdf_import.parse_problems_text("just some random text")
    assert empty["problems"] == []
    assert "template" in empty["errors"][0]


def test_extract_rejects_non_pdf_and_oversize():
    for bad in (b"not a pdf", b"%PDF-" + b"x" * (pdf_import.MAX_PDF_BYTES + 1)):
        try:
            pdf_import.extract_pdf_text(bad)
            raise AssertionError("should have raised")
        except ValueError:
            pass


def test_import_endpoints_are_admin_only(student_client, client):
    files = {"file": ("t.pdf", pdf_import.build_template_pdf(), "application/pdf")}
    assert student_client.post("/api/admin/import/pdf", files=files).status_code == 403
    assert client.post("/api/admin/import/pdf", files=files).status_code == 401
    assert student_client.get("/api/admin/import/template.pdf").status_code == 403


def test_admin_import_preview_confirm_student_solves(admin_client, student_client, client):
    # Download the sample template from the API itself.
    template = admin_client.get("/api/admin/import/template.pdf")
    assert template.status_code == 200
    assert template.content[:5] == b"%PDF-"

    # Upload -> preview. Nothing is created yet.
    suffix = uuid.uuid4().hex[:6]
    preview = admin_client.post(
        "/api/admin/import/pdf",
        files={"file": ("template.pdf", template.content, "application/pdf")})
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert len(body["problems"]) == 2
    # Rename slugs to avoid clashing with earlier runs, like an admin would.
    for p in body["problems"]:
        p["slug"] = f"{p['slug']}-{suffix}"
        p.pop("_errors", None)
    assert client.get(f"/api/problems/multiply-two-numbers-{suffix}").status_code == 404

    # Confirm as drafts first: students must not see them.
    confirm = admin_client.post("/api/admin/import/confirm", json={
        "problems": body["problems"], "publish": False})
    assert confirm.status_code == 201, confirm.text
    assert confirm.json()["created_count"] == 2
    assert client.get(f"/api/problems/multiply-two-numbers-{suffix}").status_code == 404

    # Publish, then a student solves it with hidden tests enforced.
    admin_problems = admin_client.get("/api/admin/problems").json()["problems"]
    imported = [p for p in admin_problems if p["slug"].endswith(suffix)]
    assert len(imported) == 2
    for p in imported:
        admin_client.post(f"/api/admin/problems/{p['id']}/publish",
                          json={"is_published": True})

    code = "import sys\na, b = map(int, sys.stdin.read().split())\nprint(a * b)\n"
    submit = student_client.post("/api/submit", json={
        "problem_slug": f"multiply-two-numbers-{suffix}",
        "language": "python", "code": code}).json()
    assert submit["verdict"] == "Accepted"
    assert submit["passed"] == submit["total"] == 4
    for t in submit["tests"][2:]:
        assert t["input"] is None and t["expected"] is None

    # Re-importing the same slugs is skipped, not duplicated.
    again = admin_client.post("/api/admin/import/confirm", json={
        "problems": body["problems"], "publish": True})
    assert again.json()["created_count"] == 0
    assert again.json()["skipped_count"] == 2

    # Cleanup so the bank stays tidy.
    for p in imported:
        admin_client.delete(f"/api/admin/problems/{p['id']}")
