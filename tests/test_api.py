PY_SUM = "import sys\na, b = map(int, sys.stdin.read().split())\nprint(a + b)\n"


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert {l["key"] for l in body["languages"]} == {
        "python", "javascript", "cpp", "c", "java"}
    assert body["published_problems"] >= 10


def test_problems_list_and_detail_hide_hidden_tests(client):
    r = client.get("/api/problems")
    assert r.status_code == 200
    assert len(r.json()["problems"]) >= 10

    r = client.get("/api/problems/sum-of-two")
    assert r.status_code == 200
    problem = r.json()["problem"]
    assert "hidden_tests" not in problem
    assert problem["visible_tests"]
    assert problem["hidden_test_count"] == 3


def test_unknown_problem_404(client):
    assert client.get("/api/problems/nope").status_code == 404


def test_run_and_submit_require_login(client):
    payload = {"problem_slug": "sum-of-two", "language": "python", "code": PY_SUM}
    assert client.post("/api/run", json=payload).status_code == 401
    assert client.post("/api/submit", json=payload).status_code == 401
    assert client.post("/api/custom", json={
        "language": "python", "code": PY_SUM, "stdin": "1 2"}).status_code == 401


def test_run_and_submit_accepted(student_client):
    payload = {"problem_slug": "sum-of-two", "language": "python", "code": PY_SUM}
    run = student_client.post("/api/run", json=payload).json()
    assert run["verdict"] == "Accepted"
    assert run["passed"] == run["total"] == 2

    submit = student_client.post("/api/submit", json=payload).json()
    assert submit["verdict"] == "Accepted"
    assert submit["passed"] == submit["total"] == 5
    assert submit["submission_id"]
    for t in submit["tests"][2:]:
        assert t["input"] is None and t["expected"] is None and t["actual"] is None


def test_submit_wrong_answer(student_client):
    payload = {"problem_slug": "sum-of-two", "language": "python", "code": "print(1)\n"}
    body = student_client.post("/api/submit", json=payload).json()
    assert body["verdict"] == "Wrong Answer"


def test_custom_run(student_client):
    body = student_client.post("/api/custom", json={
        "language": "python", "code": PY_SUM, "stdin": "7 8"}).json()
    assert body["status"] == "ok"
    assert body["stdout"].strip() == "15"


def test_ui_and_embed_load(client):
    for path in ("/", "/embed"):
        r = client.get(path)
        assert r.status_code == 200
        assert "CodeArena" in r.text
        assert "frame-ancestors" in r.headers.get("content-security-policy", "")
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200
