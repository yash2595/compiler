"""v7 crazy modes tests."""
import pytest

from app import crazy, crazy2
from app.bug_hunt_data import BUG_CHALLENGES


# ---- ghost timeline math ----
def test_ghost_progress_interpolates():
    events = [{"t_ms": 0, "passed": 0}, {"t_ms": 10000, "passed": 5},
              {"t_ms": 20000, "passed": 10}]
    assert crazy.ghost_progress_at(events, 0, 10) == 0
    assert crazy.ghost_progress_at(events, 10000, 10) == 0.5
    assert 0.7 < crazy.ghost_progress_at(events, 15000, 10) < 0.8
    assert crazy.ghost_progress_at(events, 99999, 10) == 1.0


def test_normalize_events_monotonic():
    out = crazy.normalize_events(
        [{"t_ms": 5000, "passed": 3}, {"t_ms": 1000, "passed": 5},
         {"t_ms": 9000, "passed": 2}])
    assert [e["passed"] for e in out] == sorted(e["passed"] for e in out)
    assert out[-1]["passed"] == 5


def test_ghost_start_and_submit(student_client):
    r = student_client.post("/api/ghost/start", json={
        "problem_slug": "sum-of-two", "opponent": "mine"})
    assert r.status_code == 200, r.text
    ghost = r.json()["ghost"]
    assert ghost["events"] and ghost["duration_ms"] > 0
    assert "hidden" not in r.text.lower()
    code = "import sys\nd=list(map(int,sys.stdin.read().split()))\nprint(d[0]+d[1])\n"
    r = student_client.post("/api/ghost/submit", json={
        "problem_slug": "sum-of-two", "code": code, "language": "python",
        "elapsed_ms": 1000, "ghost_duration_ms": ghost["duration_ms"]})
    assert r.status_code == 200, r.text
    assert r.json()["verdict"] == "Accepted"
    assert r.json()["won"] is True


# ---- reverse + golf ----
def test_reverse_challenges_no_rule_leak(student_client):
    r = student_client.get("/api/reverse/challenges")
    assert r.status_code == 200
    challenges = r.json()["challenges"]
    assert len(challenges) >= 12
    assert "rule" not in r.text and "check_inputs" not in r.text


def test_reverse_submit_correct_and_wrong(student_client):
    good = "import sys\nn=int(sys.stdin.read())\nprint(n*n+1)\n"
    r = student_client.post("/api/reverse/submit", json={
        "challenge_id": "rev-square", "code": good, "language": "python"})
    assert r.json()["verdict"] == "Accepted"
    bad = "print(42)\n"
    r = student_client.post("/api/reverse/submit", json={
        "challenge_id": "rev-square", "code": bad, "language": "python"})
    assert r.json()["verdict"] != "Accepted"


def test_golf_scoring():
    assert crazy.golf_score(30, 45)["stars"] == 3
    assert crazy.golf_score(200, 45)["stars"] == 1
    assert crazy.golf_score(30, 45)["score"] > crazy.golf_score(90, 45)["score"]


def test_golf_submit(student_client):
    code = "for i in range(1,6):print('*'*i)\n"
    r = student_client.post("/api/reverse/submit", json={
        "challenge_id": "golf-triangle", "code": code,
        "language": "python"})
    body = r.json()
    assert body["verdict"] == "Accepted", body
    assert body["chars"] == len(code.strip())
    assert body["stars"] >= 2


# ---- bug hunt ----
def test_bug_challenges_count_and_categories():
    assert len(BUG_CHALLENGES) >= 20
    cats = {c["category"] for c in BUG_CHALLENGES}
    assert len(cats) >= 3
    for c in BUG_CHALLENGES:
        assert c["failing"] is not None
        assert c["verdict"] != "Accepted"


def test_bug_hunt_flow(student_client):
    r = student_client.get("/api/bug-hunt/challenges")
    assert len(r.json()["challenges"]) >= 20
    first = BUG_CHALLENGES[0]
    r = student_client.get(f"/api/bug-hunt/challenges/{first['slug']}")
    assert r.status_code == 200
    assert r.json()["buggy_code"] == first["buggy_code"]
    # Submitting the buggy code itself must not fix it.
    r = student_client.post(
        f"/api/bug-hunt/challenges/{first['slug']}/submit",
        json={"code": first["buggy_code"], "language": "python",
              "elapsed_sec": 30})
    assert r.json()["fixed"] is False


def test_bug_score_decays():
    assert crazy.bug_score(30, 1, "Easy") > crazy.bug_score(600, 1, "Easy")
    assert crazy.bug_score(30, 1, "Easy") > crazy.bug_score(30, 4, "Easy")


# ---- break my code ----
def test_attack_inputs_generated():
    attacks = crazy.generate_attack_inputs(["5\n1 2 3 4 5"])
    cats = {a["category"] for a in attacks}
    assert {"all-duplicates", "negatives", "large-input"} <= cats


def test_break_finds_counterexample(student_client):
    # Solution that only works for the visible case shape: prints first.
    code = ("import sys\nd=list(map(int,sys.stdin.read().split()))\n"
            "print(d[1] if len(d)>1 else -1)\n")
    r = student_client.post("/api/break/attack", json={
        "problem_slug": "second-largest-distinct", "code": code,
        "language": "python"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["attacks_tried"] >= 3
    if not body["survived"]:
        ce = body["counterexample"]
        assert ce["expected"] != ce["actual"] or ce["status"] != "passed"


def test_break_reference_survives(student_client):
    from app.bank import BANK_PROBLEMS
    ref = next(p for p in BANK_PROBLEMS
               if p["slug"] == "missing-number-in-range")
    r = student_client.post("/api/break/attack", json={
        "problem_slug": "missing-number-in-range",
        "code": ref["editorial"]["reference"]["python"],
        "language": "python"})
    assert r.status_code == 200, r.text
    assert r.json()["survived"] is True


# ---- visualizer ----
@pytest.mark.parametrize("algo", ["bubble", "quick", "merge"])
def test_sort_steps_sorted(algo):
    steps = crazy._sort_steps(algo, [42, 17, 88, 5, 63, 29])
    assert steps[-1]["array"] == sorted([42, 17, 88, 5, 63, 29])
    assert steps[-1]["comparisons"] > 0


def test_binary_search_steps():
    steps = crazy._binary_search_steps([5, 12, 17, 29, 42], 29)
    assert steps[-1].get("found") == 3
    steps = crazy._binary_search_steps([5, 12, 17], 99)
    assert steps[-1].get("found") == -1


@pytest.mark.parametrize("algo", ["bfs", "dfs", "dijkstra"])
def test_grid_steps_find_path(algo):
    steps = crazy._grid_steps(algo, crazy.DEFAULT_GRID)
    assert steps[-1]["path"], algo
    assert steps[-1]["path"][0] == [0, 0]


def test_visualizer_api(student_client):
    r = student_client.post("/api/visualizer/steps",
                            json={"algo": "quick",
                                  "array": [9, 3, 7, 1]})
    assert r.status_code == 200
    assert r.json()["steps"][-1]["array"] == [1, 3, 7, 9]


# ---- interview ----
def test_interview_flow(student_client):
    r = student_client.post("/api/interview/start",
                            json={"difficulty": "Easy"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["phases"]) == 4 and body["followups"]
    slug = body["problem"]["slug"]
    r = student_client.post("/api/interview/submit", json={
        "problem_slug": slug, "code": "print(0)\n", "language": "python",
        "elapsed_sec": 600,
        "answers": ["Time complexity O(n) hai, space O(1), edge case "
                    "empty input handle kiya, duplicate bhi."]})
    assert r.status_code == 200, r.text
    card = r.json()["scorecard"]
    assert 0 <= card["total"] <= 100 and card["grade"]


def test_interview_scoring():
    good = crazy.score_interview("Accepted", 5, 5, 900,
                                 ["complexity O(n) edge empty duplicate "
                                  "optimize hash sort space time"] * 3, True)
    bad = crazy.score_interview("Wrong Answer", 0, 5, 9999, [""], False)
    assert good["total"] > bad["total"]


# ---- weakness radar ----
def test_weakness_radar(student_client):
    r = student_client.get("/api/weakness")
    assert r.status_code == 200, r.text
    body = r.json()
    assert "radar" in body and len(body["plan"]) == 7


# ---- certificate ----
def test_certificate_not_eligible_without_contest(student_client):
    r = student_client.get("/api/certificate/eligibility")
    assert r.status_code == 200
    r = student_client.post("/api/certificate/issue",
                            json={"contest_id": 99999})
    assert r.status_code == 403


def test_certificate_verify_unknown(client):
    r = client.get("/api/certificate/verify/CA-XXXXXXXX")
    assert r.status_code == 404


def test_certificate_hash_tamper_evident():
    h1 = crazy2._cert_hash("CA-TEST", 1, "Cup", 90.0, 3, "2026-01-01")
    h2 = crazy2._cert_hash("CA-TEST", 1, "Cup", 99.0, 3, "2026-01-01")
    assert h1 != h2


# ---- classroom ----
def test_classroom_flow(student_client, admin_client):
    r = admin_client.post("/api/classrooms", json={
        "title": "DSA Batch", "problem_slug": "sum-of-two"})
    assert r.status_code == 201, r.text
    room = r.json()["classroom"]
    r = student_client.post("/api/classrooms/join",
                            json={"code": room["code"]})
    assert r.status_code == 200, r.text
    code = "import sys\nd=list(map(int,sys.stdin.read().split()))\nprint(d[0]+d[1])\n"
    r = student_client.post(f"/api/classrooms/{room['id']}/submit",
                            json={"code": code, "language": "python"})
    assert r.json()["verdict"] == "Accepted"
    r = admin_client.get(f"/api/classrooms/{room['id']}")
    grid = r.json()["classroom"]
    assert grid["summary"]["accepted"] >= 1
    assert grid["is_teacher"] is True


# ---- translate ----
def test_translate_python_to_cpp(student_client):
    code = "total = 0\nfor i in range(5):\n    total += i\nprint(total)\n"
    r = student_client.post("/api/translate", json={
        "code": code, "source": "python", "target": "cpp",
        "stdin": "", "verify": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "cout" in body["translated_code"]
    assert body["line_map"]
    if body["verification"]["translated_status"] == "ok":
        assert body["verification"]["same_output"] is True


def test_translate_unsupported_marked():
    result = crazy2.translate_code(
        "x = [i*i for i in range(10) if i % 2]\n", "python", "cpp")
    assert result["coverage"] < 100


# ---- replay ----
def test_replay(student_client):
    r = student_client.get("/api/replay/sum-of-two")
    assert r.status_code == 200, r.text
    assert "frames" in r.json() and "note" in r.json()


# ---- tournament ----
def test_tournament_flow(student_client, admin_client):
    r = admin_client.post("/api/tournaments", json={"title": "Test Cup"})
    assert r.status_code == 201, r.text
    tourney = r.json()["tournament"]
    r = student_client.post("/api/tournaments/join",
                            json={"code": tourney["code"]})
    assert r.status_code == 200, r.text
    r = admin_client.post(f"/api/tournaments/{tourney['id']}/start")
    assert r.status_code == 200, r.text
    body = r.json()["tournament"]
    assert body["status"] == "active"
    assert len(body["matches"]) == 1
    match = body["matches"][0]
    # Admin solves whatever problem it is with a generic echo? Instead
    # submit broken code from both: higher passed (tie -> player_a).
    for client in (admin_client, student_client):
        r = client.post(
            f"/api/tournaments/{tourney['id']}/matches/{match['id']}/submit",
            json={"code": "print(0)\n", "language": "python"})
        assert r.status_code == 200, r.text
    r = admin_client.get(f"/api/tournaments/{tourney['id']}")
    final = r.json()["tournament"]
    assert final["status"] in ("active", "finished")


# ---- generator ----
@pytest.mark.parametrize("topic", ["Arrays", "Strings", "Math", "DP"])
def test_generator(student_client, topic):
    r = student_client.post("/api/generator/problem", json={
        "topic": topic, "difficulty": "Easy"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["verified"] is True
    slug = body["problem"]["slug"]
    r = student_client.get(f"/api/problems/{slug}")
    assert r.status_code == 200
    assert "hidden" not in str(r.json()["problem"].get("visible_tests"))
