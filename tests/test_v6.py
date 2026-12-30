"""CodeArena v6 backend tests: tracer, analyzer, mentor, daily/XP,
activity and 1v1 battles. Hidden test data must never leak."""

import json
import urllib.error
import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import db, mentor as mentor_mod
from app.analyzer import analyze
from app.main import app
from app.mentor import mentor_hint
from app.tracer import MAX_STEPS, trace_code
from app.v6 import level_for_xp, pick_daily_slug

SUM_OK = "import sys\na,b=map(int,sys.stdin.read().split())\nprint(a+b)\n"


def _fresh_client(prefix="v6"):
    suffix = uuid.uuid4().hex[:10]
    client = TestClient(app)
    r = client.post("/api/auth/register", json={
        "username": f"{prefix}{suffix}",
        "email": f"{prefix}{suffix}@test.local",
        "password": "Password@123",
        "display_name": f"{prefix} {suffix}"})
    assert r.status_code == 201, r.text
    return client, r.json()["user"]


@pytest.fixture(autouse=True)
def _no_gemini(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


# ---------------------------------------------------------------------------
# Tracer
# ---------------------------------------------------------------------------

def test_tracer_loop_variables_change():
    result = trace_code(
        "x = 0\nfor i in range(3):\n    x += i\nprint(x)\n")
    assert result["exit_ok"] is True
    assert result["error"] is None
    assert result["output"] == "3\n"
    assert result["truncated"] is False
    x_values = [s["locals"]["x"]["value"] for s in result["steps"]
                if "x" in s["locals"]]
    assert x_values[0] == 0 and 1 in x_values and x_values[-1] == 3
    assert result["steps"][-1]["stdout_so_far"] == "3\n"
    assert all(s["event"] in ("call", "line", "return", "exception")
               for s in result["steps"])


def test_tracer_function_call_stack_and_return():
    result = trace_code(
        "def double(n):\n    return n * 2\nprint(double(21))\n")
    call_steps = [s for s in result["steps"]
                  if s["func"] == "double" and s["event"] == "call"]
    assert call_steps, result["steps"]
    assert call_steps[0]["stack"] == ["<module>", "double"]
    assert call_steps[0]["locals"]["n"]["value"] == 21
    returns = [s for s in result["steps"]
               if s["func"] == "double" and s["event"] == "return"]
    assert returns and returns[0]["return_value"] == 42


def test_tracer_exception_reported_with_line():
    result = trace_code("a = [1, 2]\nprint(a[5])\n")
    assert result["exit_ok"] is False
    assert result["error"]["type"] == "IndexError"
    assert result["error"]["line"] == 2
    assert any(s["event"] == "exception" for s in result["steps"])


def test_tracer_step_cap_truncates_but_program_finishes():
    result = trace_code("for i in range(1000):\n    pass\nprint('done')\n")
    assert len(result["steps"]) == MAX_STEPS
    assert result["truncated"] is True
    assert result["exit_ok"] is True
    assert result["output"] == "done\n"


def test_tracer_stdin_and_serialization():
    result = trace_code(
        "n = int(input())\n"
        "data = {'n': n, 'items': [1, 2, 3], 'pair': (4, 5)}\n"
        "print(n + 1)\n", stdin="41\n")
    assert result["exit_ok"] is True
    assert result["output"] == "42\n"
    snapshots = [s["locals"]["data"]["value"] for s in result["steps"]
                 if "data" in s["locals"]
                 and "value" in s["locals"]["data"]]
    assert snapshots
    assert snapshots[-1]["n"] == 41
    assert snapshots[-1]["items"] == [1, 2, 3]
    assert snapshots[-1]["pair"] == [4, 5]  # tuple serialised as list


def test_tracer_infinite_loop_timeout_returns_partial_steps():
    result = trace_code("x = 0\nwhile True:\n    x += 1\n", timeout=1.0)
    assert result["exit_ok"] is False
    assert result["truncated"] is True
    assert result["error"]["type"] == "TimeoutError"
    assert 0 < len(result["steps"]) <= MAX_STEPS


def test_tracer_syntax_error():
    result = trace_code("def broken(:\n")
    assert result["exit_ok"] is False
    assert result["error"]["type"] == "SyntaxError"
    assert result["error"]["line"] == 1
    assert result["steps"] == []


def test_dry_run_endpoint_login_and_python_only(client, student_client):
    r = client.post("/api/dry-run", json={"code": "print(1)\n"})
    assert r.status_code == 401
    r = student_client.post("/api/dry-run", json={
        "code": "int main() { return 0; }", "language": "cpp"})
    assert r.status_code == 422
    assert "Python" in r.json()["detail"]
    # Demo student works end to end.
    r = student_client.post("/api/dry-run", json={
        "code": "n = int(input())\nprint(n * n)\n", "stdin": "9\n",
        "problem_slug": "sum-of-two"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["output"] == "81\n"
    assert body["steps"] and body["exit_ok"] is True


# ---------------------------------------------------------------------------
# Analyzer
# ---------------------------------------------------------------------------

def test_analyzer_nested_loop_quadratic():
    result = analyze(
        "for i in range(len(arr)):\n"
        "    for j in range(len(arr)):\n"
        "        print(i, j)\n", "python")
    assert result["time_complexity"] == "O(n^2)"
    assert result["loop_nesting_depth"] == 2
    assert "nested loops" in result["patterns"]
    assert result["reasoning"]


def test_analyzer_sort_is_n_log_n():
    result = analyze("arr = [3, 1, 2]\narr.sort()\nprint(arr)\n",
                     "python")
    assert result["time_complexity"] == "O(n log n)"
    assert "sorting" in result["patterns"]


def test_analyzer_recursion_and_memoization():
    fib = ("def fib(n):\n    if n < 2:\n        return n\n"
           "    return fib(n - 1) + fib(n - 2)\n")
    result = analyze(fib, "python")
    assert result["recursion"] is True
    assert result["recursive_functions"] == ["fib"]
    assert result["time_complexity"] == "O(2^n)"

    memo = "from functools import lru_cache\n@lru_cache(None)\n" + fib
    result = analyze(memo, "python")
    assert result["time_complexity"] == "O(n)"
    assert "memoization" in result["patterns"]


def test_analyzer_binary_search_log_n():
    result = analyze(
        "def bs(a, t):\n    lo, hi = 0, len(a) - 1\n"
        "    while lo <= hi:\n        mid = (lo + hi) // 2\n"
        "        if a[mid] == t:\n            return mid\n"
        "        elif a[mid] < t:\n            lo = mid + 1\n"
        "        else:\n            hi = mid - 1\n    return -1\n",
        "python")
    assert result["time_complexity"] == "O(log n)"
    assert "binary search" in result["patterns"]


def test_analyzer_quality_suggestions():
    result = analyze(
        "def BadName(x):\n    unused_var = 42\n"
        "    try:\n        y = 1000 + 2000 + 3000 + 4000\n"
        "    except:\n        pass\n    return x\n", "python")
    assert result["quality_score"] < 100
    joined = " ".join(result["suggestions"]).lower()
    assert "bare" in joined
    assert "unused" in joined
    assert "magic" in joined


def test_analyzer_other_language_is_honest_estimate():
    result = analyze(
        "#include <bits/stdc++.h>\nusing namespace std;\n"
        "int main() { int n; cin >> n; vector<int> a(n);\n"
        "  for (int i = 0; i < n; i++) {\n"
        "    for (int j = 0; j < n; j++) { cout << a[i] + a[j]; }\n"
        "  }\n}\n", "cpp")
    assert result["time_complexity"] == "O(n^2)"
    assert result["estimated"] is True
    assert result["confidence"] == "low"
    assert any("estimate" in line.lower()
               for line in result["reasoning"])


def test_analyzer_syntax_error_is_reported_not_raised():
    result = analyze("def broken(:\n", "python")
    assert result["time_complexity"] == "unknown"
    assert result["syntax_error"]["line"] == 1
    assert result["quality_score"] == 0


def test_analyze_endpoint_editorial_comparison(student_client):
    r = student_client.post("/api/analyze", json={
        "code": "a, b = map(int, input().split())\nprint(a + b)\n",
        "language": "python", "problem_slug": "sum-of-two"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "O(1)" in body["editorial_complexity"]
    assert "editorial" in body["comparison"].lower()
    r = student_client.post("/api/analyze", json={
        "code": "print(1)\n", "problem_slug": "no-such-problem"})
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# Mentor
# ---------------------------------------------------------------------------

def test_mentor_levels_graduated_no_solution_code():
    hints = [mentor_hint(error_type="IndexError",
                         error_message="list index out of range",
                         level=level) for level in (1, 2, 3)]
    assert [h["level"] for h in hints] == [1, 2, 3]
    assert all(h["max_level"] == 3 for h in hints)
    assert all(h["source"] == "rules" for h in hints)
    assert len({h["hint"] for h in hints}) == 3  # graduated, distinct
    for hint in hints:
        assert "```" not in hint["hint"]
        assert "def " not in hint["hint"]
    assert "index" in hints[0]["hint"].lower()


def test_mentor_wrong_answer_patterns():
    off_by_one = mentor_hint(
        verdict="Wrong Answer",
        failing={"input": "5", "expected": "15", "actual": "14"},
        level=1)
    assert "off-by-one" in off_by_one["title"]

    fmt = mentor_hint(
        verdict="Wrong Answer",
        failing={"input": "x", "expected": "YES", "actual": "Yes"},
        level=1)
    assert "format" in fmt["title"].lower()

    order = mentor_hint(
        verdict="Wrong Answer",
        failing={"input": "x", "expected": "1 2 3", "actual": "3 2 1"},
        level=1)
    assert "order" in order["title"].lower()

    empty = mentor_hint(
        verdict="Wrong Answer",
        failing={"input": "5", "expected": "25", "actual": ""},
        level=1)
    assert "print" in empty["title"].lower()


def test_mentor_tle_and_stuck_use_tags():
    tle = mentor_hint(verdict="Time Limit Exceeded",
                      tags=["Hash Map"], level=3)
    assert "TLE" in tle["title"]
    assert "dictionary" in tle["hint"].lower() \
        or "hash" in tle["hint"].lower()

    stuck = mentor_hint(tags=["Dynamic Programming"],
                        problem_title="Climbing Stairs", level=3)
    assert "DP" in stuck["hint"]


def test_mentor_gemini_fallback_and_success(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")

    def _boom(*args, **kwargs):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(mentor_mod.urllib.request, "urlopen", _boom)
    result = mentor_hint(error_type="KeyError", level=1)
    assert result["source"] == "rules"  # honest fallback

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps({"candidates": [{"content": {
                "parts": [{"text": "Dekho, key pehle check karo."}]}}]}
            ).encode()

    monkeypatch.setattr(mentor_mod.urllib.request, "urlopen",
                        lambda *a, **k: _Resp())
    result = mentor_hint(error_type="KeyError", level=1)
    assert result["source"] == "gemini"
    assert "key" in result["hint"].lower()


def test_mentor_endpoint(student_client):
    r = student_client.post("/api/mentor", json={
        "verdict": "Wrong Answer", "problem_slug": "sum-of-two",
        "failing": {"input": "3 5", "expected": "8", "actual": "7"},
        "level": 9})  # clamped to 3
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["level"] == 3 and body["max_level"] == 3
    assert body["source"] == "rules"
    assert body["hint"]


# ---------------------------------------------------------------------------
# Daily + XP + activity
# ---------------------------------------------------------------------------

def test_daily_pick_deterministic_and_rotates():
    slugs = [f"problem-{i}" for i in range(60)]
    assert pick_daily_slug(slugs, "2026-12-30") == \
        pick_daily_slug(list(reversed(slugs)), "2026-12-30")
    picked = {pick_daily_slug(
        slugs, (date(2026, 1, 1) + timedelta(days=i)).isoformat())
        for i in range(60)}
    assert len(picked) > 5  # rotates across dates


def test_daily_endpoint_public_and_deterministic(client):
    first = client.get("/api/daily")
    second = client.get("/api/daily")
    assert first.status_code == 200
    assert first.json()["problem"]["slug"] == \
        second.json()["problem"]["slug"]
    body = first.json()
    assert body["xp_reward"] == 50
    assert body["solved_by_me"] is False
    assert body["problem"]["difficulty"] in ("Easy", "Medium", "Hard")


def test_xp_levels_thresholds():
    assert level_for_xp(0)[:3] == (1, "Novice", 300)
    assert level_for_xp(300)[0] == 2
    assert level_for_xp(18000) == (10, "CodeArena God", None, 100.0)
    assert level_for_xp(150)[3] == 50.0


def test_xp_solve_gives_xp():
    client, _user = _fresh_client("xp")
    with client:
        body = client.get("/api/me/xp").json()
        assert body["xp"] == 0 and body["level"] == 1
        r = client.post("/api/submit", json={
            "problem_slug": "sum-of-two", "language": "python",
            "code": SUM_OK})
        assert r.status_code == 200, r.text
        assert r.json()["verdict"] == "Accepted"
        body = client.get("/api/me/xp").json()
        assert body["breakdown"]["solves"] == 100  # Easy first solve
        assert body["breakdown"]["streak"] == 10
        assert body["streak_days"] == 1
        assert body["xp"] == sum(body["breakdown"].values())
        # Re-solving the same problem does not double-count.
        client.post("/api/submit", json={
            "problem_slug": "sum-of-two", "language": "python",
            "code": SUM_OK})
        assert client.get("/api/me/xp").json()["breakdown"]["solves"] \
            == 100


def test_xp_daily_bonus_and_solved_flag():
    client, user = _fresh_client("daily")
    with client:
        daily = client.get("/api/daily").json()
        assert daily["solved_by_me"] is False
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO submissions (user_id, problem_id, language,"
                " code, verdict, passed, total, runtime_ms, source) "
                "VALUES (?, ?, 'python', 'x', 'Accepted', 1, 1, 1, "
                "'web')", (user["id"], daily["problem"]["id"]))
        assert client.get("/api/daily").json()["solved_by_me"] is True
        body = client.get("/api/me/xp").json()
        assert body["breakdown"]["daily"] == 50
        assert body["counts"]["daily_days"] == 1


def test_activity_feed_public(client):
    host, _ = _fresh_client("act")
    with host:
        r = host.post("/api/submit", json={
            "problem_slug": "sum-of-two", "language": "python",
            "code": SUM_OK})
        assert r.json()["verdict"] == "Accepted"
    r = client.get("/api/activity", params={"limit": 5})
    assert r.status_code == 200
    activity = r.json()["activity"]
    assert activity
    assert activity[0]["problem_slug"] == "sum-of-two"
    assert activity[0]["username"]
    assert "email" not in activity[0]


# ---------------------------------------------------------------------------
# Battles
# ---------------------------------------------------------------------------

def test_battle_lifecycle_and_hidden_not_leaked():
    host, host_user = _fresh_client("host")
    guest, guest_user = _fresh_client("guest")
    third, _ = _fresh_client("third")
    with host, guest, third:
        # Duration is clamped to 120..1800.
        r = host.post("/api/battles", json={
            "problem_slug": "sum-of-two", "duration_sec": 10})
        assert r.json()["battle"]["duration_sec"] == 120

        r = host.post("/api/battles", json={
            "problem_slug": "sum-of-two", "duration_sec": 600})
        assert r.status_code == 201, r.text
        battle = r.json()["battle"]
        assert battle["status"] == "waiting"
        assert battle["problem"]["slug"] == "sum-of-two"
        battle_id, code = battle["id"], battle["code"]

        assert guest.post("/api/battles/join",
                          json={"code": "ZZZZZZ"}).status_code == 404
        assert host.post("/api/battles/join",
                         json={"code": code}).status_code == 409
        # Cannot submit before the opponent joins.
        assert host.post(f"/api/battles/{battle_id}/submit", json={
            "code": SUM_OK, "language": "python"}).status_code == 409

        r = guest.post("/api/battles/join", json={"code": code.lower()})
        assert r.status_code == 200, r.text
        joined = r.json()["battle"]
        assert joined["status"] == "active"
        assert 0 < joined["seconds_left"] <= 600
        assert len(joined["players"]) == 2
        # Re-join is idempotent for the guest; a third player is full.
        assert guest.post("/api/battles/join",
                          json={"code": code}).status_code == 200
        assert third.post("/api/battles/join",
                          json={"code": code}).status_code == 409
        assert third.get(f"/api/battles/{battle_id}").status_code == 403

        # Wrong submission: passed COUNT only, no hidden data anywhere.
        r = guest.post(f"/api/battles/{battle_id}/submit", json={
            "code": "print(0)\n", "language": "python"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert set(body["result"]) == {"verdict", "passed", "runtime_ms"}
        assert body["result"]["verdict"] == "Wrong Answer"
        assert body["battle"]["status"] == "active"
        raw = r.text
        assert "1000000000" not in raw       # hidden input
        assert "2000000000" not in raw       # hidden expected output
        assert "hidden" not in raw.lower()
        assert "total" not in body["result"]

        # Host accepts first -> finished, host wins, battle XP counts.
        r = host.post(f"/api/battles/{battle_id}/submit", json={
            "code": SUM_OK, "language": "python"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["result"]["verdict"] == "Accepted"
        assert body["battle"]["status"] == "finished"
        assert body["battle"]["winner_id"] == host_user["id"]
        assert guest.post(f"/api/battles/{battle_id}/submit", json={
            "code": SUM_OK, "language": "python"}).status_code == 409
        assert host.get("/api/me/xp").json()["breakdown"]["battles"] \
            == 150

        # Rematch: new waiting battle, same problem/duration, guest hosts.
        r = guest.post(f"/api/battles/{battle_id}/rematch")
        assert r.status_code == 201, r.text
        rematch = r.json()["battle"]
        assert rematch["status"] == "waiting"
        assert rematch["host_id"] == guest_user["id"]
        assert rematch["problem"]["slug"] == "sum-of-two"
        assert rematch["duration_sec"] == 600
        assert rematch["code"] != code
        # Rematch of a non-finished battle is rejected.
        assert guest.post(
            f"/api/battles/{rematch['id']}/rematch").status_code == 409


def test_battle_expiry_winner_by_passed_and_draw():
    host, _host_user = _fresh_client("exphost")
    guest, guest_user = _fresh_client("expguest")
    with host, guest:
        battle = host.post("/api/battles", json={
            "problem_slug": "sum-of-two",
            "duration_sec": 600}).json()["battle"]
        guest.post("/api/battles/join", json={"code": battle["code"]})
        # Guest passes the 0+0 hidden case with print(0); host idle.
        guest.post(f"/api/battles/{battle['id']}/submit", json={
            "code": "print(0)\n", "language": "python"})
        with db.connect() as conn:
            conn.execute(
                "UPDATE battles SET ends_at = '2000-01-01 00:00:00' "
                "WHERE id = ?", (battle["id"],))
        body = host.get(f"/api/battles/{battle['id']}").json()["battle"]
        assert body["status"] == "finished"
        assert body["winner_id"] == guest_user["id"]
        assert body["seconds_left"] == 0

        # Draw: nobody passes anything before expiry.
        battle2 = host.post("/api/battles", json={
            "problem_slug": "sum-of-two",
            "duration_sec": 600}).json()["battle"]
        guest.post("/api/battles/join", json={"code": battle2["code"]})
        with db.connect() as conn:
            conn.execute(
                "UPDATE battles SET ends_at = '2000-01-01 00:00:00' "
                "WHERE id = ?", (battle2["id"],))
        body = host.get(f"/api/battles/{battle2['id']}").json()["battle"]
        assert body["status"] == "finished"
        assert body["winner_id"] is None
        assert body["is_draw"] is True


def test_battle_random_problem_and_login_required(client):
    assert client.post("/api/battles", json={}).status_code == 401
    host, _ = _fresh_client("rand")
    with host:
        r = host.post("/api/battles", json={"duration_sec": 99999})
        assert r.status_code == 201, r.text
        battle = r.json()["battle"]
        assert battle["duration_sec"] == 1800  # clamped
        assert battle["problem"]["slug"]
        r = host.post("/api/battles",
                      json={"problem_slug": "no-such-problem"})
        assert r.status_code == 404


def test_health_reports_v6_features(client):
    health = client.get("/api/health").json()
    assert health["version"] == "10.0.0"
    for feature in ("visual-dry-run", "code-analyzer", "hinglish-mentor",
                    "daily-problem", "xp-levels", "activity-feed",
                    "1v1-battles"):
        assert feature in health["features"]
