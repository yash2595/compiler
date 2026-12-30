"""Security regression tests for the audit fixes:

sandbox env scrubbing / process-group kill / rlimits, hidden-test
stderr streaming leak, contest freeze + unpublished + upcoming
masking, draft-problem leaks, batch + login rate limits, output
flood caps, production docs/cookie/headers, CSV formula injection,
API-key comparison, Python SyntaxError verdict, segfault error
entry, and runtime-percentile self-exclusion.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import db, judge, security, streaming
from app.main import app

UTC = timezone.utc

def _consent(client, contest_id):
    r = client.post(f"/api/contests/{contest_id}/proctor/consent",
                    json={"precheck": {"camera": True, "mic": True, "fullscreen": True, "identity": True, "consent": True}})
    assert r.status_code == 200, r.text
    return r.json()


SUM_OK = "import sys\na,b=map(int,sys.stdin.read().split())\nprint(a+b)\n"


def _fmt(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _register(client, prefix="sec"):
    suffix = uuid.uuid4().hex[:8]
    r = client.post("/api/auth/register", json={
        "username": f"{prefix}{suffix}",
        "email": f"{prefix}{suffix}@test.local",
        "password": "Password@123", "display_name": f"{prefix} {suffix}"})
    assert r.status_code == 201, r.text
    return r.json()["user"]


def _make_contest(admin_client, starts_delta_min=-5, ends_delta_min=60,
                  problems=None, freeze=0, is_published=True, **extra):
    now = datetime.now(UTC).replace(tzinfo=None)
    payload = {
        "title": "Security Test Contest",
        "slug": "sec-contest-" + uuid.uuid4().hex[:8],
        "description": "d",
        "starts_at": _fmt(now + timedelta(minutes=starts_delta_min)),
        "ends_at": _fmt(now + timedelta(minutes=ends_delta_min)),
        "penalty_minutes": 10, "freeze_minutes": freeze,
        "is_published": is_published,
        "problems": problems or [{"slug": "sum-of-two", "points": 100}],
    }
    payload.update(extra)
    r = admin_client.post("/api/admin/contests", json=payload)
    assert r.status_code == 201, r.text
    return r.json()["contest"]


def _collect_events(client, execution_id):
    events = []
    with client.stream("GET", f"/api/executions/{execution_id}/events") as resp:
        assert resp.status_code == 200
        for line in resp.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


def _make_problem(admin_client, is_published, title="Draft Secret Problem"):
    slug = "sec-problem-" + uuid.uuid4().hex[:8]
    r = admin_client.post("/api/admin/problems", json={
        "title": title, "slug": slug,
        "statement": "Read two integers and print their sum.",
        "difficulty": "Easy", "tags": ["math"], "is_published": is_published,
        "test_cases": [
            {"input": "3 5", "output": "8", "is_visible": True},
            {"input": "10 20", "output": "30", "is_visible": False},
        ]})
    assert r.status_code == 201, r.text
    return r.json()["problem"]


# ----------------------------------------------------------------------
# 1. Sandbox hardening
# ----------------------------------------------------------------------

def test_executed_code_env_is_scrubbed(monkeypatch):
    monkeypatch.setenv("CODEARENA_SECRET_TEST", "super-secret-value")
    monkeypatch.setenv("CODEARENA_API_KEY", "another-secret")
    code = ("import os, json\n"
            "print(json.dumps(dict(os.environ), sort_keys=True))\n")
    result = judge.run_custom("python", code, "")
    assert result.status == "ok", result.stderr
    env = json.loads(result.stdout)
    assert set(env) == {"PATH", "HOME", "LANG", "TMPDIR"}
    assert "super-secret-value" not in result.stdout
    assert "another-secret" not in result.stdout
    assert env["HOME"] == env["TMPDIR"]
    assert env["HOME"] != os.path.expanduser("~")


def test_streaming_code_env_is_scrubbed(student_client, monkeypatch):
    monkeypatch.setenv("CODEARENA_SECRET_TEST", "stream-secret-value")
    created = student_client.post("/api/executions", json={
        "mode": "custom", "language": "python",
        "code": "import os\nprint(os.environ.get('CODEARENA_SECRET_TEST'))\n"
                "print(sorted(os.environ))\n"})
    assert created.status_code == 201, created.text
    events = _collect_events(student_client, created.json()["execution_id"])
    out = "".join(e["data"] for e in events if e["type"] == "stdout")
    assert "stream-secret-value" not in out
    assert "None" in out
    assert "'HOME'" in out and "'CODEARENA_SECRET_TEST'" not in out


def test_timeout_kills_whole_process_group(tmp_path):
    marker = tmp_path / "child-survived.txt"
    code = (
        "import subprocess, sys, time\n"
        "marker = sys.stdin.read().strip()\n"
        "subprocess.Popen([sys.executable, '-c',\n"
        "    'import time,sys; time.sleep(0.8); "
        "open(sys.argv[1], \"w\").write(\"x\")', marker])\n"
        "while True:\n    time.sleep(0.05)\n")
    result = judge.run_custom("python", code, str(marker), time_limit=0.3)
    assert result.status == "tle"
    time.sleep(1.2)
    assert not marker.exists(), "spawned child outlived the timeout kill"


def test_rlimits_memory_and_file_size():
    mem = judge.run_custom(
        "python",
        "try:\n    x = bytearray(700 * 1024 * 1024)\n    print('allocated')\n"
        "except MemoryError:\n    print('blocked')\n", "")
    assert "allocated" not in mem.stdout
    assert "blocked" in mem.stdout or mem.status == "runtime_error"

    fsize = judge.run_custom(
        "python",
        "try:\n"
        "    with open('big.bin', 'wb') as fh:\n"
        "        for _ in range(24):\n            fh.write(b'x' * 1024 * 1024)\n"
        "    print('wrote')\n"
        "except OSError:\n    print('blocked')\n", "")
    assert "wrote" not in fsize.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_node_still_works_under_rlimits():
    result = judge.run_custom(
        "javascript",
        "const fs=require('fs');const [a,b]=fs.readFileSync(0,'utf8')"
        ".trim().split(/\\s+/).map(Number);console.log(a+b);", "20 22")
    assert result.status == "ok" and result.stdout.strip() == "42", result.stderr


@pytest.mark.skipif(shutil.which("g++") is None, reason="g++ not installed")
def test_cpp_compile_and_run_under_rlimits():
    result = judge.judge(
        "cpp",
        "#include <bits/stdc++.h>\nusing namespace std;\n"
        "int main(){long long a,b;if(!(cin>>a>>b))return 0;cout<<a+b;}",
        [{"input": "2 3", "output": "5"}], reveal_count=1)
    assert result.verdict == "Accepted", result.message


@pytest.mark.skipif(shutil.which("javac") is None, reason="javac not installed")
def test_java_still_works_under_rlimits():
    result = judge.run_custom(
        "java",
        "import java.util.*;\npublic class Main{public static void main"
        "(String[] args){Scanner sc=new Scanner(System.in);"
        "System.out.println(sc.nextLong()+sc.nextLong());}}", "20 22")
    assert result.status == "ok" and result.stdout.strip() == "42", result.stderr


# ----------------------------------------------------------------------
# 2. Hidden-test streaming leak (stderr AND stdout)
# ----------------------------------------------------------------------

def test_streaming_submit_never_streams_hidden_output(student_client):
    code = ("import sys\n"
            "data = sys.stdin.read()\n"
            "print('STDERR-LEAK:' + data, file=sys.stderr)\n"
            "print('STDOUT-LEAK:' + data)\n"
            "a, b = map(int, data.split())\n"
            "print(a + b)\n")
    created = student_client.post("/api/executions", json={
        "mode": "submit", "language": "python",
        "problem_slug": "sum-of-two", "code": code})
    assert created.status_code == 201, created.text
    events = _collect_events(student_client, created.json()["execution_id"])
    # No raw output events at all in test/submit mode.
    assert not [e for e in events if e["type"] in ("stdout", "stderr")]
    blob = json.dumps(events)
    # Hidden inputs never appear; the leak marker only shows for the
    # two visible tests (whose stderr is legitimately revealed).
    assert "1000000000 1000000000" not in blob
    assert "-7 -8" not in blob
    assert blob.count("STDERR-LEAK") == 2
    assert blob.count("STDOUT-LEAK") == 2
    hidden = [e for e in events
              if e["type"] == "test_result" and not e["visible"]]
    assert hidden and all("stderr" not in e and "actual" not in e
                          for e in hidden)


# ----------------------------------------------------------------------
# 3 + 4 + 6. Contests: freeze, unpublished, upcoming masking
# ----------------------------------------------------------------------

def test_contest_submit_response_respects_freeze(admin_client, client):
    contest = _make_contest(admin_client, starts_delta_min=-120,
                            ends_delta_min=10, freeze=30)
    user = _register(client, "freeze")
    assert client.post(f"/api/contests/{contest['id']}/join").status_code == 200
    _consent(client, contest["id"])
    r = client.post(f"/api/contests/{contest['id']}/submit", json={
        "problem_slug": "sum-of-two", "language": "python", "code": SUM_OK})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["verdict"] == "Accepted"
    assert body["frozen"] is True
    mine = [e for e in body["leaderboard"] if e["user_id"] == user["id"]]
    assert mine and mine[0]["score"] == 0 and mine[0]["solved"] == 0, \
        "submit response board bypassed the freeze"
    board = client.get(f"/api/contests/{contest['id']}/leaderboard").json()
    assert board["frozen"] is True
    assert [e for e in board["leaderboard"]
            if e["user_id"] == user["id"]][0]["score"] == 0
    admin_board = admin_client.get(
        f"/api/contests/{contest['id']}/leaderboard").json()
    assert admin_board["frozen"] is False
    assert [e for e in admin_board["leaderboard"]
            if e["user_id"] == user["id"]][0]["score"] == 100


def test_unpublished_contest_404_for_non_admin(admin_client, client):
    contest = _make_contest(admin_client, is_published=False,
                            proctoring_enabled=True)
    _register(client, "unpub")
    cid = contest["id"]
    assert client.get(f"/api/contests/{cid}").status_code == 404
    assert client.post(f"/api/contests/{cid}/join").status_code == 404
    assert client.get(f"/api/contests/{cid}/leaderboard").status_code == 404
    assert client.post(f"/api/contests/{cid}/submit", json={
        "problem_slug": "sum-of-two", "language": "python",
        "code": SUM_OK}).status_code == 404
    assert client.get(f"/api/contests/{cid}/proctor/status").status_code == 404
    assert client.post(f"/api/contests/{cid}/proctor/consent",
                       json={"precheck": {}}).status_code == 404
    assert client.post(f"/api/contests/{cid}/proctor/events", json={
        "event_type": "heartbeat"}).status_code == 404
    listed = client.get("/api/contests").json()["contests"]
    assert cid not in [c["id"] for c in listed]
    # Admin still sees and manages it.
    assert admin_client.get(f"/api/contests/{cid}").status_code == 200
    assert admin_client.get(
        f"/api/contests/{cid}/leaderboard").status_code == 200


def test_upcoming_contest_masks_titles_and_slugs(admin_client, client):
    contest = _make_contest(
        admin_client, starts_delta_min=60, ends_delta_min=180,
        problems=[{"slug": "sum-of-two", "points": 100},
                  {"slug": "count-vowels", "points": 200}])
    _register(client, "upcoming")
    detail = client.get(f"/api/contests/{contest['id']}")
    assert detail.status_code == 200
    problems = detail.json()["contest"]["problems"]
    assert [p["slug"] for p in problems] == ["locked-1", "locked-2"]
    assert all(p["title"] == "Locked until contest starts" for p in problems)
    assert "sum-of-two" not in detail.text
    assert "count-vowels" not in detail.text
    assert "Sum of Two" not in detail.text

    listed = client.get("/api/contests").json()["contests"]
    mine = [c for c in listed if c["id"] == contest["id"]][0]
    assert [p["slug"] for p in mine["problems"]] == ["locked-1", "locked-2"]

    joined = client.post(f"/api/contests/{contest['id']}/join")
    assert joined.status_code == 200
    assert "sum-of-two" not in joined.text
    assert [p["slug"] for p in joined.json()["contest"]["problems"]] == \
        ["locked-1", "locked-2"]

    admin_detail = admin_client.get(f"/api/contests/{contest['id']}").json()
    assert [p["slug"] for p in admin_detail["contest"]["problems"]] == \
        ["sum-of-two", "count-vowels"]


# ----------------------------------------------------------------------
# 5. Draft problem leaks
# ----------------------------------------------------------------------

def test_draft_problem_hidden_everywhere(admin_client, client):
    problem = _make_problem(admin_client, is_published=False)
    slug, pid = problem["slug"], problem["id"]
    try:
        r = admin_client.put(f"/api/admin/problems/{pid}/editorial", json={
            "approach": "secret approach", "complexity": "O(1)",
            "reference": {}, "hints": ["secret hint"], "company_tags": []})
        assert r.status_code == 200, r.text

        _register(client, "draft")
        assert client.get(f"/api/problems/{slug}").status_code == 404
        assert client.get(f"/api/problems/{slug}/hints").status_code == 404
        assert client.post(
            f"/api/problems/{slug}/hints/1/unlock").status_code == 404
        assert client.get(
            f"/api/problems/{slug}/editorial?reveal=true").status_code == 404
        assert client.get(f"/api/problems/{slug}/discussion").status_code == 404
        assert client.post(f"/api/problems/{slug}/discussion", json={
            "title": "x", "body": "y"}).status_code == 404
        assert client.get(
            f"/api/problems/{slug}/percentile?runtime_ms=10").status_code == 404
        assert client.post("/api/run", json={
            "problem_slug": slug, "language": "python",
            "code": SUM_OK}).status_code == 404
        assert client.post("/api/submit", json={
            "problem_slug": slug, "language": "python",
            "code": SUM_OK}).status_code == 404
        assert client.post("/api/executions", json={
            "mode": "tests", "language": "python", "problem_slug": slug,
            "code": SUM_OK}).status_code == 404
        listed = client.get("/api/problems").json()["problems"]
        assert slug not in [p["slug"] for p in listed]

        # Admin preview still works on every surface.
        assert admin_client.get(f"/api/problems/{slug}").status_code == 200
        hints = admin_client.get(f"/api/problems/{slug}/hints")
        assert hints.status_code == 200 and hints.json()["total"] == 1
        assert admin_client.get(
            f"/api/problems/{slug}/editorial").status_code == 200
        assert admin_client.get(
            f"/api/problems/{slug}/discussion").status_code == 200
        assert admin_client.get(
            f"/api/problems/{slug}/percentile?runtime_ms=10").status_code == 200
    finally:
        admin_client.delete(f"/api/admin/problems/{pid}")


def test_draft_contest_problem_submittable_inside_contest(admin_client, client):
    """Admins may keep contest problems as drafts so students cannot
    practise them beforehand; joined students can still submit."""
    problem = _make_problem(admin_client, is_published=False)
    contest = _make_contest(
        admin_client, problems=[{"slug": problem["slug"], "points": 100}])
    try:
        _register(client, "draftcontest")
        assert client.get(
            f"/api/problems/{problem['slug']}").status_code == 404
        assert client.post(
            f"/api/contests/{contest['id']}/join").status_code == 200
        _consent(client, contest["id"])
        r = client.post(f"/api/contests/{contest['id']}/submit", json={
            "problem_slug": problem["slug"], "language": "python",
            "code": SUM_OK})
        assert r.status_code == 200 and r.json()["verdict"] == "Accepted", r.text
    finally:
        admin_client.delete(f"/api/admin/contests/{contest['id']}")
        admin_client.delete(f"/api/admin/problems/{problem['id']}")


# ----------------------------------------------------------------------
# 7. Rate / concurrency limits
# ----------------------------------------------------------------------

def test_batch_judge_rate_limit(client, monkeypatch):
    _register(client, "ratelimit")
    monkeypatch.setattr(security, "BATCH_RATE_LIMIT_PER_MINUTE", 3)
    security.judge_limiter.clear()
    try:
        for _ in range(3):
            r = client.post("/api/custom", json={
                "language": "python", "code": "print(1)\n"})
            assert r.status_code == 200, r.text
        r = client.post("/api/custom", json={
            "language": "python", "code": "print(1)\n"})
        assert r.status_code == 429
        # Contest/run/submit share the same limiter.
        r = client.post("/api/run", json={
            "problem_slug": "sum-of-two", "language": "python", "code": SUM_OK})
        assert r.status_code == 429
    finally:
        security.judge_limiter.clear()


def test_batch_and_streaming_share_rate_bucket(client, monkeypatch):
    """Alternating batch/streaming must not double the cap."""
    _register(client, "sharedbucket")
    monkeypatch.setattr(security, "BATCH_RATE_LIMIT_PER_MINUTE", 2)
    security.judge_limiter.clear()
    try:
        for _ in range(2):
            r = client.post("/api/custom", json={
                "language": "python", "code": "print(1)\n"})
            assert r.status_code == 200, r.text
        r = client.post("/api/executions", json={
            "mode": "custom", "language": "python", "code": "print(1)\n"})
        assert r.status_code == 429
    finally:
        security.judge_limiter.clear()


def test_batch_judge_concurrency_cap(client):
    _register(client, "concurrency")
    cookie = client.cookies.get("codearena_session")
    assert cookie
    barrier = threading.Barrier(3)
    statuses = []

    def worker():
        c = TestClient(app)
        barrier.wait(timeout=10)
        r = c.post("/api/custom",
                   headers={"Cookie": f"codearena_session={cookie}"},
                   json={"language": "python",
                         "code": "import time\ntime.sleep(1.2)\nprint('done')\n"})
        statuses.append(r.status_code)

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(statuses) == [200, 200, 429]


def test_login_failure_rate_limit(client):
    security.login_limiter.clear()
    try:
        for _ in range(10):
            r = client.post("/api/auth/login", json={
                "identifier": "no-such-user@test.local",
                "password": "wrong-password"})
            assert r.status_code == 401, r.text
        r = client.post("/api/auth/login", json={
            "identifier": "no-such-user@test.local",
            "password": "wrong-password"})
        assert r.status_code == 429
    finally:
        security.login_limiter.clear()


# ----------------------------------------------------------------------
# 8. Output flood caps
# ----------------------------------------------------------------------

def test_judge_output_flood_is_capped_while_reading():
    out = judge.run_custom("python", "print('x' * 500000)\n", "")
    assert out.status == "ok"
    assert len(out.stdout) <= judge.OUTPUT_CAP_BYTES + 32
    assert "truncated" in out.stdout

    err = judge.run_custom(
        "python",
        "import sys\nsys.stderr.write('y' * 500000)\nprint('ok')\n", "")
    assert err.status == "ok" and err.stdout.strip() == "ok"
    assert len(err.stderr) <= judge.OUTPUT_CAP_BYTES + 32

    loop = judge.run_custom(
        "python", "while True:\n    print('z' * 1000)\n", "", time_limit=0.5)
    assert loop.status == "tle"
    assert len(loop.stdout) <= judge.OUTPUT_CAP_BYTES + 32


def test_streaming_sink_and_emit_caps():
    import asyncio

    async def run_pump(emit_output):
        reader = asyncio.StreamReader(limit=4 * 1024 * 1024)
        reader.feed_data(b"x" * 1_000_000)
        reader.feed_eof()
        execution = streaming.Execution(
            id="t", owner="1", mode="custom", language="python", code="")
        sink, budget = [], [streaming.STREAM_OUTPUT_CAP]
        await streaming._pump(reader, execution, "stdout", sink, budget,
                              emit_output=emit_output)
        emitted = sum(len(e.get("data", "")) for e in execution.events)
        return sink, emitted

    sink, emitted = asyncio.run(run_pump(True))
    assert sum(len(part) for part in sink) <= \
        streaming.STREAM_OUTPUT_CAP + 32
    assert emitted <= streaming.STREAM_OUTPUT_CAP + 64

    sink, emitted = asyncio.run(run_pump(False))
    assert emitted == 0
    assert sum(len(part) for part in sink) <= \
        streaming.STREAM_OUTPUT_CAP + 32


# ----------------------------------------------------------------------
# 9 + 10. Production docs, cookie, headers
# ----------------------------------------------------------------------

def test_production_disables_docs(tmp_path):
    env = {**os.environ, "CODEARENA_ENV": "production",
           "CODEARENA_DB_PATH": str(tmp_path / "prod.db")}
    script = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "with TestClient(app) as c:\n"
        "    print(c.get('/docs').status_code,"
        " c.get('/redoc').status_code,"
        " c.get('/openapi.json').status_code,"
        " c.get('/api/health').status_code)\n")
    proc = subprocess.run([sys.executable, "-c", script],
                          capture_output=True, text=True, timeout=120,
                          env=env, cwd=os.getcwd())
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip().splitlines()[-1] == "404 404 404 200"


def test_docs_available_outside_production(client):
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_production_cookie_secure_and_headers(client, monkeypatch):
    monkeypatch.setenv("CODEARENA_ENV", "production")
    r = client.post("/api/auth/login", json={
        "identifier": "student@codearena.local", "password": "Student@123"})
    assert r.status_code == 200, r.text
    cookie = r.headers.get("set-cookie", "")
    assert "secure" in cookie.lower()
    assert "httponly" in cookie.lower()
    assert r.headers["strict-transport-security"].startswith("max-age=")
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert r.headers["x-content-type-options"] == "nosniff"
    # Embed (MyLAT iframe) must keep working: frame-ancestors *, and
    # deliberately no X-Frame-Options.
    assert r.headers["content-security-policy"] == "frame-ancestors *"
    assert "x-frame-options" not in r.headers


def test_security_headers_outside_production(client):
    r = client.get("/api/health")
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "strict-transport-security" not in r.headers


# ----------------------------------------------------------------------
# 11. CSV formula injection
# ----------------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [
    ("=2+5", "'=2+5"), ("+cmd", "'+cmd"), ("-cmd", "'-cmd"),
    ("@cmd", "'@cmd"), ("  =cmd", "'  =cmd"), ("\t=cmd", "'\t=cmd"),
    ("normal", "normal"), ("a=b", "a=b"), ("", ""),
    (-5, -5), (0, 0), (None, None),
])
def test_csv_safe_cell(value, expected):
    assert security.csv_safe_cell(value) == expected


def test_admin_csv_escapes_formula_cells(admin_client):
    suffix = uuid.uuid4().hex[:8]
    with db.connect() as conn:
        problem_id = conn.execute(
            "SELECT id FROM problems WHERE slug = 'sum-of-two'"
        ).fetchone()["id"]
        cur = conn.execute(
            "INSERT INTO users (username, email, display_name,"
            " password_hash, role) VALUES (?, ?, '', 'x', 'student')",
            (f"=evil{suffix}", f"evil{suffix}@test.local"))
        user_id = cur.lastrowid
        cur = conn.execute(
            "INSERT INTO submissions (user_id, problem_id, language, code,"
            " verdict, passed, total, runtime_ms, source)"
            " VALUES (?, ?, 'python', 'print(1)', 'Accepted', 1, 1, 1, 'web')",
            (user_id, problem_id))
        submission_id = cur.lastrowid
    try:
        r = admin_client.get("/api/admin/submissions.csv")
        assert r.status_code == 200
        assert f"'=evil{suffix}" in r.text
        assert f",=evil{suffix}," not in r.text
    finally:
        with db.connect() as conn:
            conn.execute("DELETE FROM submissions WHERE id = ?",
                         (submission_id,))
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))


# ----------------------------------------------------------------------
# 12. Minor: API key, syntax verdict, segfault, percentile exclusion
# ----------------------------------------------------------------------

def test_api_key_checked(client, monkeypatch):
    import app.main as main_mod
    monkeypatch.setattr(main_mod, "API_KEY", "test-secret-key")
    wrong = client.post("/api/custom",
                        headers={"X-API-Key": "test-secret-kez"},
                        json={"language": "python", "code": "print(7)\n"})
    assert wrong.status_code == 401
    right = client.post("/api/custom",
                        headers={"X-API-Key": "test-secret-key"},
                        json={"language": "python", "code": "print(7)\n"})
    assert right.status_code == 200, right.text
    assert right.json()["stdout"].strip() == "7"


def test_python_syntax_error_verdict_is_compile_error(student_client):
    result = judge.judge("python", "def broken(:\n",
                         [{"input": "", "output": ""}], reveal_count=0)
    assert result.verdict == "Compile Error"
    assert result.errors and result.errors[0]["type"] == "SyntaxError"

    created = student_client.post("/api/executions", json={
        "mode": "custom", "language": "python", "code": "def broken(:\n"})
    assert created.status_code == 201, created.text
    events = _collect_events(student_client, created.json()["execution_id"])
    assert events[-1]["result"]["verdict"] == "Compile Error"


@pytest.mark.skipif(shutil.which("gcc") is None, reason="gcc not installed")
def test_c_segfault_produces_error_entry():
    result = judge.run_custom(
        "c", "int main(void){volatile int *p=0;*p=1;return 0;}\n", "")
    assert result.status == "runtime_error"
    assert result.errors, "signal death must produce an error entry"
    assert result.errors[0]["type"] == "SegmentationFault"
    assert "SIGSEGV" in result.stderr


def test_percentile_excludes_current_submission(student_client):
    first = student_client.post("/api/submit", json={
        "problem_slug": "sum-of-two", "language": "python", "code": SUM_OK})
    assert first.status_code == 200 and first.json()["verdict"] == "Accepted"
    sample = student_client.get(
        "/api/problems/sum-of-two/percentile?runtime_ms=0").json()["percentile"]
    assert sample and sample["sample_size"] >= 1
    second = student_client.post("/api/submit", json={
        "problem_slug": "sum-of-two", "language": "python", "code": SUM_OK})
    assert second.status_code == 200, second.text
    pct = second.json()["percentile"]
    assert pct is not None
    assert pct["sample_size"] == sample["sample_size"], \
        "current submission must not be compared against itself"
