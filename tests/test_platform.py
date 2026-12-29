"""Auth, admin CRUD, persistence, profile/leaderboard, role enforcement."""
import uuid

PY_SUM = "import sys\na, b = map(int, sys.stdin.read().split())\nprint(a + b)\n"


def _unique(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _problem_payload(slug):
    return {
        "title": "Triple the Number",
        "slug": slug,
        "statement": "Read one integer and print it multiplied by three.",
        "input_format": "One integer n.",
        "output_format": "Print 3 * n.",
        "constraints": ["-10^9 <= n <= 10^9"],
        "examples": [{"input": "4", "output": "12", "explanation": "4 * 3 = 12"}],
        "difficulty": "Easy",
        "tags": ["Math", "Basics"],
        "starter_code": {},
        "time_limit_ms": 2000,
        "is_published": True,
        "test_cases": [
            {"input": "4", "output": "12", "is_visible": True},
            {"input": "0", "output": "0", "is_visible": True},
            {"input": "-5", "output": "-15", "is_visible": False},
            {"input": "1000000", "output": "3000000", "is_visible": False},
            {"input": "7", "output": "21", "is_visible": False},
        ],
    }


def test_register_login_logout_flow(client):
    username = _unique("coder")
    r = client.post("/api/auth/register", json={
        "username": username, "email": f"{username}@example.com",
        "password": "Secret@123", "display_name": "Test Coder"})
    assert r.status_code == 201, r.text
    assert r.json()["user"]["role"] == "student"
    assert client.get("/api/auth/me").json()["user"]["username"] == username

    dup = client.post("/api/auth/register", json={
        "username": username, "email": f"{username}@example.com",
        "password": "Secret@123"})
    assert dup.status_code == 409

    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").json()["user"] is None

    bad = client.post("/api/auth/login", json={
        "identifier": f"{username}@example.com", "password": "wrong-password"})
    assert bad.status_code == 401

    ok = client.post("/api/auth/login", json={
        "identifier": username, "password": "Secret@123"})
    assert ok.status_code == 200
    assert ok.json()["user"]["username"] == username


def test_passwords_are_hashed_not_stored_plain(client):
    from app import db
    with db.connect() as conn:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE email = 'admin@codearena.local'"
        ).fetchone()
    assert row["password_hash"].startswith("pbkdf2_sha256$")
    assert "Admin@123" not in row["password_hash"]


def test_student_cannot_access_admin_apis(student_client, client):
    assert student_client.get("/api/admin/stats").status_code == 403
    assert student_client.get("/api/admin/problems").status_code == 403
    assert student_client.post("/api/admin/problems",
                               json=_problem_payload(_unique("x"))).status_code == 403
    assert student_client.get("/api/admin/import/template").status_code == 403
    assert client.get("/api/admin/stats").status_code == 401


def test_admin_create_publish_solve_delete_cycle(admin_client, student_client, client):
    slug = _unique("triple")
    created = admin_client.post("/api/admin/problems", json=_problem_payload(slug))
    assert created.status_code == 201, created.text
    problem = created.json()["problem"]
    assert problem["test_count"] == 5
    assert problem["visible_test_count"] == 2
    assert problem["hidden_test_count"] == 3
    pid = problem["id"]

    # Duplicate slug rejected.
    assert admin_client.post("/api/admin/problems",
                             json=_problem_payload(slug)).status_code == 409

    # Student sees it, runs visible, submits against all 5.
    assert client.get(f"/api/problems/{slug}").status_code == 200
    code = "import sys\nprint(int(sys.stdin.read().strip()) * 3)\n"
    run = student_client.post("/api/run", json={
        "problem_slug": slug, "language": "python", "code": code}).json()
    assert run["verdict"] == "Accepted" and run["total"] == 2
    submit = student_client.post("/api/submit", json={
        "problem_slug": slug, "language": "python", "code": code}).json()
    assert submit["verdict"] == "Accepted"
    assert submit["passed"] == submit["total"] == 5
    for t in submit["tests"][2:]:
        assert t["input"] is None and t["expected"] is None

    # A solution that only passes visible tests fails on hidden ones.
    cheat = student_client.post("/api/submit", json={
        "problem_slug": slug, "language": "python",
        "code": "import sys\nn = int(sys.stdin.read().strip())\n"
                "print({4: 12, 0: 0}.get(n, 0))\n"}).json()
    assert cheat["verdict"] == "Wrong Answer"
    assert cheat["passed"] == 2

    # Unpublish hides it from students; republish restores.
    admin_client.post(f"/api/admin/problems/{pid}/publish",
                      json={"is_published": False})
    assert client.get(f"/api/problems/{slug}").status_code == 404
    admin_client.post(f"/api/admin/problems/{pid}/publish",
                      json={"is_published": True})
    assert client.get(f"/api/problems/{slug}").status_code == 200

    # Edit: change a hidden test, verify via admin detail.
    payload = _problem_payload(slug)
    payload["test_cases"][2] = {"input": "-2", "output": "-6", "is_visible": False}
    updated = admin_client.put(f"/api/admin/problems/{pid}", json=payload)
    assert updated.status_code == 200
    detail = admin_client.get(f"/api/admin/problems/{pid}").json()["problem"]
    hidden_inputs = [t["input"] for t in detail["hidden_tests"]]
    assert "-2" in hidden_inputs and "-5" not in hidden_inputs

    # Delete removes it everywhere.
    assert admin_client.delete(f"/api/admin/problems/{pid}").status_code == 200
    assert client.get(f"/api/problems/{slug}").status_code == 404
    assert admin_client.get(f"/api/admin/problems/{pid}").status_code == 404


def test_admin_problem_validation(admin_client):
    payload = _problem_payload(_unique("bad"))
    payload["test_cases"] = [{"input": "1", "output": "3", "is_visible": False}]
    assert admin_client.post("/api/admin/problems", json=payload).status_code == 422
    payload = _problem_payload("Bad Slug!")
    assert admin_client.post("/api/admin/problems", json=payload).status_code == 422


def test_submissions_persist_and_profile_stats(student_client):
    before = student_client.get("/api/profile/me").json()
    student_client.post("/api/submit", json={
        "problem_slug": "sum-of-two", "language": "python", "code": PY_SUM})
    after = student_client.get("/api/profile/me").json()
    assert after["submissions_total"] == before["submissions_total"] + 1
    assert after["solved_total"] >= 1
    assert after["solved"]["Easy"] >= 1
    assert after["recent_submissions"][0]["verdict"] == "Accepted"

    subs = student_client.get("/api/submissions?problem_slug=sum-of-two").json()
    assert subs["submissions"]
    detail = student_client.get(
        f"/api/submissions/{subs['submissions'][0]['id']}").json()
    assert detail["submission"]["code"] == PY_SUM


def test_leaderboard_and_admin_dashboard(admin_client, student_client):
    student_client.post("/api/submit", json={
        "problem_slug": "sum-of-two", "language": "python", "code": PY_SUM})
    board = student_client.get("/api/leaderboard").json()["leaderboard"]
    assert board
    assert board[0]["solved"] >= 1
    assert any(e["username"] == "student" for e in board)

    stats = admin_client.get("/api/admin/stats").json()
    assert stats["problems_total"] >= 10
    assert stats["submissions_total"] >= 1
    assert stats["acceptance_rate"] is not None
    assert stats["recent_submissions"]

    users = admin_client.get("/api/admin/users").json()["users"]
    assert {u["role"] for u in users} == {"admin", "student"}


def test_problem_filters(client):
    easy = client.get("/api/problems?difficulty=Easy").json()["problems"]
    assert easy and all(p["difficulty"] == "Easy" for p in easy)
    search = client.get("/api/problems?search=fibonacci").json()["problems"]
    assert [p["slug"] for p in search] == ["fibonacci-nth"]
    tagged = client.get("/api/problems?tag=Strings").json()["problems"]
    assert tagged and all("Strings" in p["tags"] for p in tagged)


def test_seed_is_idempotent():
    from app import db
    from app.seed import seed
    first = seed()
    second = seed()
    assert first["problems"] == second["problems"]
    assert second["problems_inserted"] == 0
    with db.connect() as conn:
        assert conn.execute(
            "SELECT COUNT(*) c FROM users WHERE role = 'admin'").fetchone()["c"] == 1
