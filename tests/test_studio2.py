"""CodeArena v14 studio2 backend: mutation testing, runtime heatmap,
semantic diff, live complexity meter and auto edge-case tests."""

from __future__ import annotations

import shutil
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app

needs_node = pytest.mark.skipif(shutil.which("node") is None,
                                reason="node not available")
needs_gpp = pytest.mark.skipif(shutil.which("g++") is None,
                               reason="g++ not available")


@pytest.fixture()
def studio_client():
    """Fresh user per test: execution endpoints share the judge rate
    limiter (30/min per user), so tests must not share one account."""
    tag = uuid.uuid4().hex[:12]
    with TestClient(app) as c:
        r = c.post("/api/auth/register", json={
            "username": f"studio_{tag}",
            "email": f"studio_{tag}@example.com",
            "password": "Studio@12345",
        })
        assert r.status_code == 201, r.text
        yield c


def test_health_version_14_and_features(client):
    body = client.get("/api/health").json()
    assert body["version"] == "14.0.0"
    for feature in ("mutation-testing", "runtime-heatmap",
                    "semantic-diff", "complexity-meter",
                    "auto-edge-tests"):
        assert feature in body["features"], feature


def test_studio2_requires_login(client):
    for path, payload in (
            ("/api/studio2/mutation",
             {"code": "print(1)", "language": "python",
              "tests": [{"stdin": "", "expected": "1"}]}),
            ("/api/studio2/heatmap",
             {"code": "print(1)", "language": "python"}),
            ("/api/studio2/semantic-diff",
             {"code_a": "print(1)", "code_b": "print(2)",
              "language": "python"}),
            ("/api/studio2/complexity",
             {"code": "print(1)", "language": "python"}),
            ("/api/studio2/autotests",
             {"code": "print(1)", "language": "python"})):
        assert client.post(path, json=payload).status_code == 401, path


# ---------------------------------------------------------------- mutation

_MUTATION_CODE = "n = int(input())\nprint(n * 2 + 1)\n"
# Sites: n*2 -> n/2, +1 -> -1, constant 2 -> 3/1, constant 1 -> 2/0.
# Total exactly 6 mutants.


def test_mutation_weak_tests_let_mutants_survive(studio_client):
    # Only n=0: constant 2->3 and 2->1 both still print 1, so exactly
    # 2 of 6 mutants survive.
    r = studio_client.post("/api/studio2/mutation", json={
        "code": _MUTATION_CODE, "language": "python",
        "tests": [{"stdin": "0\n", "expected": "1"}]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["error"] is None
    assert body["original_passed"] == 1
    assert body["total"] == 6
    assert body["killed"] == 4
    assert body["score_pct"] == 66.7
    survived = [m for m in body["mutants"] if m["status"] == "survived"]
    assert len(survived) == 2
    assert all(m["kind"] == "constant" for m in survived)
    assert all(m["line"] == 2 for m in body["mutants"])
    assert "hidden" in body["note"]


def test_mutation_strong_tests_kill_everything(studio_client):
    r = studio_client.post("/api/studio2/mutation", json={
        "code": _MUTATION_CODE, "language": "python",
        "tests": [{"stdin": "0\n", "expected": "1"},
                  {"stdin": "3\n", "expected": "7"}]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["error"] is None
    assert body["original_passed"] == 2
    assert body["total"] == 6
    assert body["killed"] == 6
    assert body["score_pct"] == 100.0
    assert all(m["status"] == "killed" for m in body["mutants"])


def test_mutation_compare_boolop_augassign_kinds(studio_client):
    code = ("n = int(input())\n"
            "total = 0\n"
            "for i in range(n):\n"
            "    total += i\n"
            "if total >= 10 and n > 0:\n"
            "    print(total)\n"
            "else:\n"
            "    print(-1)\n")
    r = studio_client.post("/api/studio2/mutation", json={
        "code": code, "language": "python",
        "tests": [{"stdin": "5\n", "expected": "10"},
                  {"stdin": "2\n", "expected": "-1"}]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["error"] is None
    assert body["original_passed"] == 2
    assert 0 < body["total"] <= 12
    kinds = {m["kind"] for m in body["mutants"]}
    assert {"compare", "boolop", "augassign"} <= kinds
    assert body["killed"] + sum(
        1 for m in body["mutants"] if m["status"] == "survived"
    ) == body["total"]


def test_mutation_non_python_and_unpassed_original(studio_client):
    r = studio_client.post("/api/studio2/mutation", json={
        "code": "console.log(1)", "language": "javascript",
        "tests": [{"stdin": "", "expected": "1"}]})
    body = r.json()
    assert body["total"] == 0 and body["mutants"] == []
    assert "Python" in body["error"]

    r = studio_client.post("/api/studio2/mutation", json={
        "code": "print(42)", "language": "python",
        "tests": [{"stdin": "", "expected": "1"}]})
    body = r.json()
    assert body["original_passed"] == 0
    assert body["total"] == 0
    assert body["error"]


# ----------------------------------------------------------------- heatmap

_SUM_PY = ("import sys\n"
           "data = list(map(int, sys.stdin.read().split()))\n"
           "print(sum(data[1:]))\n")


def test_heatmap_cells_shape_python(studio_client):
    r = studio_client.post("/api/studio2/heatmap", json={
        "code": _SUM_PY, "language": "python"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["error"] is None
    assert body["sizes"] == [10, 100, 1000, 5000]
    assert body["types"] == ["sorted", "reverse", "random",
                             "duplicates", "negative_mix"]
    assert len(body["cells"]) == 20
    assert {(c["size"], c["type"]) for c in body["cells"]} == {
        (s, t) for s in body["sizes"] for t in body["types"]}
    assert all(c["status"] == "ok" for c in body["cells"])
    assert all(isinstance(c["ms"], int) and c["ms"] >= 0
               for c in body["cells"])
    assert body["slowest"] is not None
    assert body["slowest"]["ms"] == max(c["ms"] for c in body["cells"])
    assert "pehli line n" in body["note"]


def test_heatmap_timeout_skips_bigger_sizes(studio_client, monkeypatch):
    # Quadratic bubble sort with a shrunk cell timeout (production
    # stays 2s): n=10/100 fine, n=1000+ blows the timeout in Python;
    # bigger same-type cells are skipped, not run.
    from app import studio2 as studio2_mod
    monkeypatch.setattr(studio2_mod, "HEATMAP_CELL_TIMEOUT", 0.3)
    code = ("import sys\n"
            "data = list(map(int, sys.stdin.read().split()))\n"
            "a = data[1:]\n"
            "for i in range(len(a)):\n"
            "    for j in range(len(a) - 1):\n"
            "        if a[j] > a[j + 1]:\n"
            "            a[j], a[j + 1] = a[j + 1], a[j]\n"
            "print(a[0] if a else 0)\n")
    r = studio_client.post("/api/studio2/heatmap", json={
        "code": code, "language": "python"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["error"] is None
    cells = {(c["size"], c["type"]): c for c in body["cells"]}
    assert cells[(10, "reverse")]["status"] == "ok"
    assert cells[(5000, "reverse")]["status"] == "timeout"
    assert any(c["status"] == "timeout" for c in body["cells"])


@needs_node
def test_heatmap_javascript(studio_client):
    code = ("const data = require('fs').readFileSync(0, 'utf8')"
            ".trim().split(/\\s+/).map(Number);\n"
            "console.log(data.slice(1).reduce((a, b) => a + b, 0));\n")
    r = studio_client.post("/api/studio2/heatmap", json={
        "code": code, "language": "javascript"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["error"] is None
    assert len(body["cells"]) == 20
    assert all(c["status"] == "ok" for c in body["cells"])


@needs_gpp
def test_heatmap_cpp_and_java_rejected(studio_client):
    code = ("#include <bits/stdc++.h>\nusing namespace std;\n"
            "int main(){int n; if(!(cin>>n)) return 0; long long s=0,x;"
            " for(int i=0;i<n;i++){cin>>x;s+=x;} cout<<s;}\n")
    r = studio_client.post("/api/studio2/heatmap", json={
        "code": code, "language": "cpp"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["error"] is None
    assert all(c["status"] == "ok" for c in body["cells"])

    r = studio_client.post("/api/studio2/heatmap", json={
        "code": "class Main {}", "language": "java"})
    assert r.json()["error"]


# ------------------------------------------------------------ semantic diff

def test_semantic_diff_loop_vs_formula(studio_client):
    loop_code = ("n = int(input())\n"
                 "total = 0\n"
                 "for i in range(1, n + 1):\n"
                 "    total += i\n"
                 "print(total)\n")
    formula_code = ("n = int(input())\n"
                    "print(n * (n + 1) // 2)\n")
    r = studio_client.post("/api/studio2/semantic-diff", json={
        "code_a": loop_code, "code_b": formula_code,
        "language": "python"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["error"] is None
    assert body["a"]["loop_depth"] >= 1
    assert body["a"]["closed_form"] is False
    assert body["b"]["loop_depth"] == 0
    assert body["b"]["closed_form"] is True
    assert body["a"]["time_complexity"] == "O(n)"
    assert body["b"]["time_complexity"] == "O(1)"
    joined = " ".join(body["differences"]).lower()
    assert "formula" in joined
    assert "loop" in joined
    assert body["verdict"].startswith("B zyada efficient")


def test_semantic_diff_identical_code(studio_client):
    code = "n = int(input())\nprint(n * 2)\n"
    r = studio_client.post("/api/studio2/semantic-diff", json={
        "code_a": code, "code_b": code, "language": "python"})
    body = r.json()
    assert body["error"] is None
    assert len(body["differences"]) == 1
    assert "ek jaisa" in body["differences"][0]


# --------------------------------------------------------------- complexity

def test_complexity_nested_loop_warns(studio_client):
    code = ("n = int(input())\n"
            "a = list(map(int, input().split()))\n"
            "pairs = 0\n"
            "for i in range(n):\n"
            "    for j in range(n):\n"
            "        if a[i] + a[j] == 10:\n"
            "            pairs += 1\n"
            "print(pairs)\n")
    r = studio_client.post("/api/studio2/complexity", json={
        "code": code, "language": "python"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["error"] is None
    assert body["time_complexity"] == "O(n^2)"
    assert body["level"] == "warn"
    assert body["features"]["loop_depth"] == 2
    assert any("depth 2" in reason for reason in body["reasons"])


def test_complexity_formula_good_and_exponential_bad(studio_client):
    r = studio_client.post("/api/studio2/complexity", json={
        "code": "n = int(input())\nprint(n * (n + 1) // 2)\n",
        "language": "python"})
    body = r.json()
    assert body["time_complexity"] == "O(1)"
    assert body["level"] == "good"
    assert body["features"]["closed_form"] is True

    fib = ("def fib(n):\n"
           "    if n < 2:\n"
           "        return n\n"
           "    return fib(n - 1) + fib(n - 2)\n"
           "print(fib(int(input())))\n")
    r = studio_client.post("/api/studio2/complexity", json={
        "code": fib, "language": "python"})
    body = r.json()
    assert body["time_complexity"] == "O(2^n)"
    assert body["level"] == "bad"
    assert body["features"]["recursion"] is True
    assert body["features"]["recursion_branching"] == 2


# ---------------------------------------------------------------- autotests

def test_autotests_counterexample_crash(studio_client):
    # Prints arr[0] unconditionally: zero_n / empty input crash.
    code = ("n = int(input())\n"
            "arr = list(map(int, input().split()))\n"
            "print(arr[0])\n")
    r = studio_client.post("/api/studio2/autotests", json={
        "code": code, "language": "python"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["error"] is None
    names = {t["name"] for t in body["tests"]}
    assert {"empty_input", "zero_n", "single_element", "duplicates",
            "negatives", "large_values"} <= names
    by_name = {t["name"]: t for t in body["tests"]}
    assert by_name["single_element"]["status"] == "ok"
    assert by_name["single_element"]["output"].strip() == "42"
    counter = {c["name"]: c for c in body["counterexamples"]}
    assert "zero_n" in counter
    assert counter["zero_n"]["status"] == "error"
    assert "Crash" in counter["zero_n"]["reason"]
    assert "Format guess" in body["note"]


def test_autotests_robust_code_no_crash_counterexample(studio_client):
    code = ("import sys\n"
            "data = list(map(int, sys.stdin.read().split()))\n"
            "print(sum(data[1:]) if len(data) > 1 else 0)\n")
    r = studio_client.post("/api/studio2/autotests", json={
        "code": code, "language": "python"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["error"] is None
    assert all(t["status"] == "ok" for t in body["tests"])
    assert body["counterexamples"] == []
