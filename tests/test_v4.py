"""CodeArena v4 tests: contests, editorial/hints, discussion, percentile,
50-problem bank integrity, similarity, rating, study plans, analytics."""

import uuid
from datetime import datetime, timedelta, timezone

from app.bank import BANK_PROBLEMS
from app.judge import judge
from app.platform import compute_badges, similarity, tokenize

UTC = timezone.utc


def _fmt(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _register(client, prefix="u"):
    suffix = uuid.uuid4().hex[:8]
    r = client.post("/api/auth/register", json={
        "username": f"{prefix}{suffix}", "email": f"{prefix}{suffix}@test.local",
        "password": "Password@123", "display_name": f"{prefix} {suffix}"})
    assert r.status_code == 201, r.text
    return r.json()["user"]


def _make_contest(admin_client, starts_delta_min=-5, ends_delta_min=60,
                  problems=None, freeze=0):
    now = datetime.now(UTC).replace(tzinfo=None)
    slug = "contest-" + uuid.uuid4().hex[:8]
    r = admin_client.post("/api/admin/contests", json={
        "title": "Test Contest", "slug": slug, "description": "d",
        "starts_at": _fmt(now + timedelta(minutes=starts_delta_min)),
        "ends_at": _fmt(now + timedelta(minutes=ends_delta_min)),
        "penalty_minutes": 10, "freeze_minutes": freeze,
        "problems": problems or [{"slug": "sum-of-two", "points": 100},
                                 {"slug": "count-vowels", "points": 100}]})
    assert r.status_code == 201, r.text
    return r.json()["contest"]



def _consent(client, contest_id):
    r = client.post(f"/api/contests/{contest_id}/proctor/consent",
                    json={"precheck": {"camera": True, "mic": True, "fullscreen": True, "identity": True, "consent": True}})
    assert r.status_code == 200, r.text
    return r.json()


SUM_OK = "import sys\na,b=map(int,sys.stdin.read().split())\nprint(a+b)\n"
SUM_WRONG = "print(0)\n"


# -- bank integrity ---------------------------------------------------------

def test_bank_has_50_problems_with_mix():
    assert len(BANK_PROBLEMS) == 50
    from collections import Counter
    counts = Counter(p["difficulty"] for p in BANK_PROBLEMS)
    assert counts["Easy"] >= 15 and counts["Medium"] >= 15 and counts["Hard"] >= 8
    slugs = [p["slug"] for p in BANK_PROBLEMS]
    assert len(set(slugs)) == 50
    for p in BANK_PROBLEMS:
        assert len(p["visible_tests"]) == 2
        assert 3 <= len(p["hidden_tests"]) <= 5
        assert p["editorial"]["approach"] and p["editorial"]["complexity"]
        assert len(p["hints"]) == 2
        assert set(p["starter_code"]) == {"python", "javascript", "cpp", "c", "java"}


def test_bank_reference_solutions_accepted_sample():
    sample = ([p for p in BANK_PROBLEMS if p["difficulty"] == "Easy"][:3]
              + [p for p in BANK_PROBLEMS if p["difficulty"] == "Medium"][:3]
              + [p for p in BANK_PROBLEMS if p["difficulty"] == "Hard"][:2])
    for p in sample:
        tests = p["visible_tests"] + p["hidden_tests"]
        result = judge("python", p["editorial"]["reference"]["python"], tests,
                       reveal_count=len(p["visible_tests"]))
        assert result.verdict == "Accepted", (p["slug"], result.verdict)
        assert result.passed == result.total == len(tests)


def test_seeded_arena_has_60_problems(client):
    body = client.get("/api/problems").json()
    assert len(body["problems"]) >= 60
    tags = client.get("/api/tags").json()
    assert tags["topics"] and tags["company_tags"]


# -- contests ---------------------------------------------------------------

def test_contest_lifecycle_and_leaderboard(admin_client, client):
    contest = _make_contest(admin_client)
    assert contest["status"] == "running"
    _register(client, "alice")
    assert client.post(f"/api/contests/{contest['id']}/join").status_code == 200
    _consent(client, contest["id"])
    # wrong first (penalty), then correct
    r = client.post(f"/api/contests/{contest['id']}/submit", json={
        "problem_slug": "sum-of-two", "language": "python", "code": SUM_WRONG})
    assert r.status_code == 200 and r.json()["verdict"] == "Wrong Answer"
    r = client.post(f"/api/contests/{contest['id']}/submit", json={
        "problem_slug": "sum-of-two", "language": "auto", "code": SUM_OK})
    body = r.json()
    assert body["verdict"] == "Accepted" and body["passed"] == body["total"]
    board = body["leaderboard"]
    me = [e for e in board if e["score"] == 100]
    assert me and me[0]["solved"] == 1
    entry = me[0]["problems"]["sum-of-two"]
    assert entry["status"] == "solved" and entry["wrong_before_solve"] == 1
    # penalty = solve minute + 10 for the wrong attempt
    assert entry["penalty"] == entry["solve_minutes"] + 10
    assert me[0]["penalty"] == entry["penalty"]


def test_contest_time_enforcement(admin_client, client):
    upcoming = _make_contest(admin_client, starts_delta_min=60, ends_delta_min=180)
    ended = _make_contest(admin_client, starts_delta_min=-180, ends_delta_min=-60)
    _register(client, "bob")
    assert client.post(f"/api/contests/{upcoming['id']}/join").status_code == 200
    r = client.post(f"/api/contests/{upcoming['id']}/submit", json={
        "problem_slug": "sum-of-two", "language": "python", "code": SUM_OK})
    assert r.status_code == 409  # not started
    r = client.post(f"/api/contests/{ended['id']}/join")
    assert r.status_code == 409  # already ended
    r = client.post(f"/api/contests/{ended['id']}/submit", json={
        "problem_slug": "sum-of-two", "language": "python", "code": SUM_OK})
    assert r.status_code == 409  # server-side end enforcement


def test_contest_requires_join_and_membership(admin_client, client):
    contest = _make_contest(admin_client)
    _register(client, "carol")
    r = client.post(f"/api/contests/{contest['id']}/submit", json={
        "problem_slug": "sum-of-two", "language": "python", "code": SUM_OK})
    assert r.status_code == 403  # not joined
    client.post(f"/api/contests/{contest['id']}/join")
    _consent(client, contest["id"])
    r = client.post(f"/api/contests/{contest['id']}/submit", json={
        "problem_slug": "fizzbuzz-range", "language": "python", "code": SUM_OK})
    assert r.status_code == 422  # not in contest


def test_contest_rating_finalizes_after_end(admin_client, client):
    from fastapi.testclient import TestClient
    from app.main import app
    contest = _make_contest(admin_client, starts_delta_min=-120, ends_delta_min=30)
    with TestClient(app) as winner, TestClient(app) as loser:
        _register(winner, "win")
        _register(loser, "lose")
        for c in (winner, loser):
            c.post(f"/api/contests/{contest['id']}/join")
            _consent(c, contest["id"])
        winner.post(f"/api/contests/{contest['id']}/submit", json={
            "problem_slug": "sum-of-two", "language": "python", "code": SUM_OK})
        # Move the contest into the past directly (server clock authority).
        from app import db
        past = _fmt(datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=1))
        with db.connect() as conn:
            conn.execute("UPDATE contests SET ends_at = ? WHERE id = ?",
                         (past, contest["id"]))
        board = winner.get(f"/api/contests/{contest['id']}/leaderboard").json()
        assert board["status"] == "ended"
        ratings = {e["username"]: e["rating"] for e in board["leaderboard"]}
        assert max(ratings.values()) > 1500 > min(ratings.values())
        # Idempotent: second fetch does not re-apply rating.
        board2 = winner.get(f"/api/contests/{contest['id']}/leaderboard").json()
        assert {e["username"]: e["rating"] for e in board2["leaderboard"]} == ratings
        extras = winner.get("/api/profile/extras").json()
        assert extras["rating"] > 1500 and extras["rating_history"]


# -- editorial + hints -------------------------------------------------------

def test_hints_progressive_unlock(client):
    _register(client, "hint")
    body = client.get("/api/problems/two-sum-indices/hints").json()
    assert body["total"] == 2
    assert all(h["text"] is None for h in body["hints"])  # locked text hidden
    second = body["hints"][1]
    r = client.post(f"/api/problems/two-sum-indices/hints/{second['id']}/unlock")
    assert r.status_code == 409  # must unlock in order
    first = body["hints"][0]
    r = client.post(f"/api/problems/two-sum-indices/hints/{first['id']}/unlock")
    assert r.status_code == 200 and r.json()["hint"]["text"]
    r = client.post(f"/api/problems/two-sum-indices/hints/{second['id']}/unlock")
    assert r.status_code == 200


def test_editorial_locked_until_solve_or_reveal(client):
    _register(client, "ed")
    body = client.get("/api/problems/max-subarray/editorial").json()
    assert body["editorial"] is None and body["locked"] is True
    body = client.get("/api/problems/max-subarray/editorial?reveal=true").json()
    assert body["editorial"]["approach"] and body["editorial"]["reference"]["python"]
    # Solve it, then editorial opens without reveal.
    code = ("import sys\nd=list(map(int,sys.stdin.read().split()))\n"
            "a=d[1:1+d[0]]\nbest=cur=a[0]\n"
            "for x in a[1:]:\n cur=max(x,cur+x); best=max(best,cur)\nprint(best)\n")
    r = client.post("/api/submit", json={
        "problem_slug": "max-subarray", "language": "python", "code": code})
    assert r.json()["verdict"] == "Accepted"
    body = client.get("/api/problems/max-subarray/editorial").json()
    assert body["solved"] is True and body["editorial"]


def test_admin_editorial_roundtrip(admin_client, client):
    problems = admin_client.get("/api/admin/problems").json()["problems"]
    pid = next(p["id"] for p in problems if p["slug"] == "sum-of-two")
    r = admin_client.put(f"/api/admin/problems/{pid}/editorial", json={
        "approach": "Add them.", "complexity": "Time O(1)",
        "reference": {"python": SUM_OK}, "hints": ["h1", "h2"],
        "company_tags": ["Product"]})
    assert r.status_code == 200
    got = admin_client.get(f"/api/admin/problems/{pid}/editorial").json()["editorial"]
    assert got["approach"] == "Add them." and got["hints"] == ["h1", "h2"]
    assert got["company_tags"] == ["Product"]


# -- discussion --------------------------------------------------------------

def test_discussion_crud_upvote_moderation(client, admin_client):
    from fastapi.testclient import TestClient
    from app.main import app
    _register(client, "poster")
    r = client.post("/api/problems/sum-of-two/discussion", json={
        "title": "64-bit?", "body": "Use **long long** in C++."})
    assert r.status_code == 201, r.text
    post_id = r.json()["post"]["id"]
    r = client.post("/api/problems/sum-of-two/discussion", json={
        "body": "Yes, sum can overflow int.", "parent_id": post_id})
    assert r.status_code == 201
    threads = client.get("/api/problems/sum-of-two/discussion").json()["threads"]
    thread = next(t for t in threads if t["id"] == post_id)
    assert len(thread["replies"]) == 1
    # Upvote toggles.
    r = client.post(f"/api/discussion/{post_id}/vote")
    assert r.json() == {"post_id": post_id, "votes": 1, "voted": True}
    r = client.post(f"/api/discussion/{post_id}/vote")
    assert r.json()["votes"] == 0 and r.json()["voted"] is False
    # Another user cannot delete; admin can.
    with TestClient(app) as other:
        _register(other, "other")
        assert other.delete(f"/api/discussion/{post_id}").status_code == 403
    assert admin_client.delete(f"/api/discussion/{post_id}").status_code == 200
    threads = client.get("/api/problems/sum-of-two/discussion").json()["threads"]
    assert all(t["id"] != post_id for t in threads)


# -- percentile --------------------------------------------------------------

def test_percentile_math(client):
    _register(client, "pct")
    r = client.post("/api/submit", json={
        "problem_slug": "sum-of-two", "language": "python", "code": SUM_OK})
    body = r.json()
    assert body["verdict"] == "Accepted"
    pct = body["percentile"]
    assert pct is not None and pct["sample_size"] >= 1
    assert 0 <= pct["beats_percent"] <= 100
    assert len(pct["distribution"]) == 10
    assert sum(pct["distribution"]) == pct["sample_size"]
    # A runtime of 0 beats (almost) everyone; huge runtime beats nobody.
    fast = client.get("/api/problems/sum-of-two/percentile?runtime_ms=0").json()
    slow = client.get(
        "/api/problems/sum-of-two/percentile?runtime_ms=999999").json()
    assert fast["percentile"]["beats_percent"] >= slow["percentile"]["beats_percent"]
    assert slow["percentile"]["beats_percent"] == 0


# -- similarity --------------------------------------------------------------

def test_similarity_detects_renamed_copy():
    original = ("import sys\ndef solve():\n    data=list(map(int,sys.stdin.read().split()))\n"
                "    total=0\n    for value in data:\n        total+=value\n"
                "    print(total)\nsolve()\n")
    renamed = ("import sys\ndef main():\n    nums=list(map(int,sys.stdin.read().split()))\n"
               "    acc=0\n    for item in nums:\n        acc+=item\n"
               "    print(acc)\nmain()\n")
    different = ("import sys\nprint(sum(map(int,sys.stdin.read().split())))\n")
    assert similarity(original, renamed) >= 0.85
    assert similarity(original, different) < 0.85
    assert "ID" in tokenize("my_variable = 42")


def test_similarity_flag_in_contest(admin_client):
    from fastapi.testclient import TestClient
    from app.main import app
    contest = _make_contest(admin_client)
    code_a = ("import sys\ndef solve():\n    data=sys.stdin.read().split()\n"
              "    first=int(data[0]); second=int(data[1])\n"
              "    result=first+second\n    print(result)\nsolve()\n")
    code_b = ("import sys\ndef main():\n    parts=sys.stdin.read().split()\n"
              "    alpha=int(parts[0]); beta=int(parts[1])\n"
              "    answer=alpha+beta\n    print(answer)\nmain()\n")
    with TestClient(app) as a, TestClient(app) as b:
        _register(a, "sim1")
        _register(b, "sim2")
        for c, code in ((a, code_a), (b, code_b)):
            c.post(f"/api/contests/{contest['id']}/join")
            _consent(c, contest["id"])
            r = c.post(f"/api/contests/{contest['id']}/submit", json={
                "problem_slug": "sum-of-two", "language": "python", "code": code})
            assert r.json()["verdict"] == "Accepted"
    flags = admin_client.get(
        f"/api/admin/similarity-flags?contest_id={contest['id']}").json()
    assert flags["flags"], "near-identical solutions must be flagged"
    assert flags["flags"][0]["similarity"] >= flags["threshold"]


# -- study plans, profile extras, analytics ----------------------------------

def test_study_plans_with_progress(client):
    _register(client, "plan")
    plans = client.get("/api/study-plans").json()["study_plans"]
    assert len(plans) >= 3
    assert all(p["total"] > 0 for p in plans)
    assert any(p["slug"] == "30-day-arena" for p in plans)


def test_profile_extras_and_badges(client):
    _register(client, "prof")
    client.post("/api/submit", json={
        "problem_slug": "sum-of-two", "language": "python", "code": SUM_OK})
    extras = client.get("/api/profile/extras").json()
    assert extras["rating"] == 1500
    assert extras["heatmap"] and sum(extras["heatmap"].values()) >= 1
    assert any(t["topic"] == "Math" for t in extras["solved_by_topic"])
    earned = {b["key"] for b in extras["badges"] if b["earned"]}
    assert "first-solve" in earned
    badges = compute_badges(60, 30, 3, 1, 6, 120)
    assert all(b["earned"] for b in badges)


def test_admin_analytics_and_csv(admin_client, student_client):
    data = admin_client.get("/api/admin/analytics").json()
    assert len(data["per_problem"]) >= 60
    assert "contests" in data and "by_language" in data
    r = admin_client.get("/api/admin/submissions.csv")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert r.text.splitlines()[0].startswith("id,created_at,username")
    assert student_client.get("/api/admin/analytics").status_code == 403
    assert student_client.get("/api/admin/submissions.csv").status_code == 403
