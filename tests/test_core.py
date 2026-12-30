"""CodeArena v11 core layer tests (app/core.py).

Every endpoint in the contract is covered. GitHub import is
monkeypatched (no network), and GEMINI_API_KEY is removed so analyze
is deterministically rule-based. Each test registers a fresh user so
the shared judge rate limiter never leaks between tests.
"""

import secrets

import pytest
from fastapi.testclient import TestClient

from app import core as core_mod
from app.main import app


@pytest.fixture(autouse=True)
def _no_gemini(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


def _fresh_client():
    c = TestClient(app)
    suffix = secrets.token_hex(4)
    r = c.post("/api/auth/register", json={
        "username": f"core_{suffix}",
        "email": f"core_{suffix}@example.com",
        "password": "CoreTest@123",
        "display_name": "Core Tester"})
    assert r.status_code == 201, r.text
    return c


@pytest.fixture()
def core_client():
    with _fresh_client() as c:
        yield c


# ---------------------------------------------------------------- health

def test_health_version_and_features(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == "11.0.0"
    for feature in ("core-trace-breakpoints", "flowchart",
                    "code-fingerprint", "ask-your-code", "benchmark",
                    "multi-file-projects", "share-embed",
                    "github-import", "export", "code-movie",
                    "structure-inspector"):
        assert feature in body["features"]


def test_core_requires_auth(client):
    r = client.post("/api/core/trace", json={"code": "x = 1"})
    assert r.status_code == 401
    r = client.get("/api/core/projects")
    assert r.status_code == 401


# ----------------------------------------------------------------- trace

def test_trace_breakpoints_and_changes(core_client):
    code = "x = 1\nx = x + 2\nprint(x)\n"
    r = core_client.post("/api/core/trace", json={
        "code": code, "stdin": "", "breakpoints": [2]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["exit_ok"] is True
    assert body["output"].strip() == "3"
    assert body["breakpoint_hits"], "line 2 par hit hona chahiye"
    for idx in body["breakpoint_hits"]:
        assert body["steps"][idx]["line"] == 2
    x_changes = [c for c in body["changes"] if c["var"] == "x"]
    assert x_changes[0]["old_repr"] is None
    assert x_changes[0]["new_repr"] == "1"
    assert any(c["old_repr"] == "1" and c["new_repr"] == "3"
               and c["line"] == 2 for c in x_changes)


def test_trace_python_only(core_client):
    r = core_client.post("/api/core/trace", json={
        "code": "int main() {}", "language": "cpp"})
    assert r.status_code == 422
    assert "Python" in r.json()["detail"]


# ------------------------------------------------------------- flowchart

def test_flowchart_kinds_and_edges(core_client):
    code = ("n = int(input())\n"
            "total = 0\n"
            "for i in range(n):\n"
            "    if i % 2 == 0:\n"
            "        total += i\n"
            "print(total)\n")
    r = core_client.post("/api/core/flowchart", json={"code": code})
    assert r.status_code == 200, r.text
    body = r.json()
    kinds = [n["kind"] for n in body["nodes"]]
    assert kinds[0] == "start" and kinds[-1] == "end"
    assert "loop" in kinds and "decision" in kinds and "io" in kinds
    labels = {e["label"] for e in body["edges"]}
    assert "yes" in labels and "no" in labels and "back" in labels
    node_ids = {n["id"] for n in body["nodes"]}
    for e in body["edges"]:
        assert e["from"] in node_ids and e["to"] in node_ids


def test_flowchart_syntax_error_422(core_client):
    r = core_client.post("/api/core/flowchart",
                         json={"code": "def broken(:\n"})
    assert r.status_code == 422


# --------------------------------------------------------------- analyze

TWO_POINTER_CODE = (
    "def two_sum(arr, target):\n"
    "    left = 0\n"
    "    right = len(arr) - 1\n"
    "    while left < right:\n"
    "        s = arr[left] + arr[right]\n"
    "        if s == target:\n"
    "            return [left, right]\n"
    "        elif s < target:\n"
    "            left += 1\n"
    "        else:\n"
    "            right -= 1\n"
    "    return []\n")


def test_analyze_fingerprint_explain_symbols(core_client):
    r = core_client.post("/api/core/analyze", json={
        "code": TWO_POINTER_CODE, "language": "python"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["engine"] == "rule-based"
    patterns = body["fingerprint"]["patterns"]
    names = [p["name"] for p in patterns]
    assert "two pointers" in names
    tp = patterns[names.index("two pointers")]
    assert 0 < tp["confidence"] <= 1 and tp["evidence"]
    assert body["fingerprint"]["suggestion"]
    assert body["explain"], "line-by-line Hinglish explain chahiye"
    assert all(e["text"] for e in body["explain"])
    assert any(s["name"] == "two_sum" and s["kind"] == "function"
               for s in body["symbols"])


def test_analyze_review_and_lint(core_client):
    code = ("def f(items=[]):\n"
            "    if items == None:\n"
            "        return 0\n"
            "    return len(items)  # " + "x" * 90 + "\n")
    r = core_client.post("/api/core/analyze", json={
        "code": code, "language": "python"})
    assert r.status_code == 200, r.text
    body = r.json()
    titles = [x["title"] for x in body["review"]]
    assert any("Mutable default" in t for t in titles)
    assert any("None" in x["message"] for x in body["lint"])
    assert any("100" in x["message"] for x in body["lint"])


def test_analyze_syntax_error_is_honest(core_client):
    r = core_client.post("/api/core/analyze", json={
        "code": "def broken(:\n", "language": "python"})
    assert r.status_code == 200
    body = r.json()
    assert body["engine"] == "rule-based"
    assert any(x["severity"] == "error" for x in body["lint"])


# ------------------------------------------------------------------- ask

def test_ask_variable_evidence(core_client):
    code = "x = 1\nx = x + 2\nx = x * 10\nprint(x)\n"
    r = core_client.post("/api/core/ask", json={
        "code": code, "stdin": "", "question": "x ki value kab badli?"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["variable"] == "x"
    assert "30" in body["answer"]
    assert any(e["old_repr"] == "3" and e["new_repr"] == "30"
               for e in body["evidence"])


def test_ask_unknown_variable_says_so(core_client):
    r = core_client.post("/api/core/ask", json={
        "code": "x = 1\nprint(x)\n", "stdin": "",
        "question": "zebra kab badla?"})
    assert r.status_code == 200
    body = r.json()
    assert body["variable"] is None
    assert body["evidence"] == []
    assert "x" in body["answer"]  # available variables listed


# ------------------------------------------------------------- benchmark

SUM_A = ("import sys\ndata = list(map(int, sys.stdin.read().split()))\n"
         "print(sum(data[1:]))\n")
SUM_B = ("import sys\ndata = list(map(int, sys.stdin.read().split()))\n"
         "total = 0\nfor v in data[1:]:\n    total += v\nprint(total)\n")


def test_benchmark_same_input_both(core_client):
    r = core_client.post("/api/core/benchmark", json={
        "code_a": SUM_A, "code_b": SUM_B, "language": "python",
        "sizes": [10, 50], "generator": "numbers"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [x["size"] for x in body["results"]] == [10, 50]
    for res in body["results"]:
        assert res["a"]["ok"] and res["b"]["ok"]
        assert res["a"]["output_preview"] == res["b"]["output_preview"]
        assert res["winner"] in ("a", "b", "tie")
        assert isinstance(res["a"]["ms"], int)
    assert body["note"]


def test_benchmark_string_generator_and_caps(core_client):
    code = "s = input()\nprint(len(s))\n"
    r = core_client.post("/api/core/benchmark", json={
        "code_a": code, "code_b": code, "language": "python",
        "sizes": [5, 999999999], "generator": "string"})
    assert r.status_code == 200, r.text
    sizes = [x["size"] for x in r.json()["results"]]
    assert sizes[0] == 5 and sizes[1] == 200000  # capped, not rejected


def test_benchmark_bad_generator_422(core_client):
    r = core_client.post("/api/core/benchmark", json={
        "code_a": SUM_A, "code_b": SUM_B, "sizes": [10],
        "generator": "random-ish"})
    assert r.status_code == 422


# --------------------------------------------------------------- project

PROJECT_FILES = [
    {"name": "main.py",
     "content": "from helper import double\nprint(double(21))\n"},
    {"name": "helper.py", "content": "def double(n):\n    return n * 2\n"},
]


def test_project_run_multi_file_import(core_client):
    r = core_client.post("/api/core/project/run", json={
        "files": PROJECT_FILES, "entry": "main.py", "stdin": ""})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["exit_ok"] is True
    assert body["output"].strip() == "42"
    assert body["error"] == ""


def test_project_run_rejects_traversal(core_client):
    r = core_client.post("/api/core/project/run", json={
        "files": [{"name": "../evil.py", "content": "print(1)"}],
        "entry": "../evil.py", "stdin": ""})
    assert r.status_code == 422
    r = core_client.post("/api/core/project/run", json={
        "files": [{"name": "run.sh", "content": "echo hi"}],
        "entry": "run.sh", "stdin": ""})
    assert r.status_code == 422


def test_project_save_list_get_owner_only(core_client):
    r = core_client.post("/api/core/project/save", json={
        "name": "Mera Project", "files": PROJECT_FILES,
        "entry": "main.py"})
    assert r.status_code == 200, r.text
    project_id = r.json()["id"]

    r = core_client.get("/api/core/projects")
    assert r.status_code == 200
    mine = [p for p in r.json()["projects"] if p["id"] == project_id]
    assert mine and mine[0]["file_count"] == 2
    assert mine[0]["name"] == "Mera Project"

    r = core_client.get(f"/api/core/projects/{project_id}")
    assert r.status_code == 200
    project = r.json()["project"]
    assert project["entry"] == "main.py"
    assert {f["name"] for f in project["files"]} == {
        "main.py", "helper.py"}

    with _fresh_client() as other:
        r = other.get(f"/api/core/projects/{project_id}")
        assert r.status_code == 404  # owner-only, existence not leaked


# ----------------------------------------------------------------- share

def test_share_public_get_and_embed_xss_safe(core_client, client):
    code = "x = '<script>alert(1)</script>'\nprint(x)\n"
    r = core_client.post("/api/core/share", json={
        "code": code, "language": "python", "title": "Mera <b>code</b>"})
    assert r.status_code == 200, r.text
    body = r.json()
    share_id = body["id"]
    assert len(share_id) >= 16  # unguessable token
    assert body["url_path"] == f"#/share/{share_id}"
    assert body["embed_path"] == f"/embed/share/{share_id}"

    # Public: plain client has no session cookie.
    r = client.get(f"/api/core/share/{share_id}")
    assert r.status_code == 200
    share = r.json()["share"]
    assert share["code"] == code and share["language"] == "python"
    assert share["created_at"]

    r = client.get(f"/embed/share/{share_id}")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "<script>alert(1)</script>" not in r.text
    assert "&lt;script&gt;" in r.text
    assert "Open in CodeArena" in r.text

    assert client.get("/api/core/share/nonexistenttoken123").status_code \
        == 404
    assert client.get("/embed/share/nonexistenttoken123").status_code \
        == 404


# ---------------------------------------------------------------- github

def test_github_import_blob_to_raw(core_client, monkeypatch):
    seen = {}

    def fake_fetch(url):
        seen["url"] = url
        return b"print('hello')\n"

    monkeypatch.setattr(core_mod, "_fetch_github", fake_fetch)
    r = core_client.post("/api/core/github/import", json={
        "url": "https://github.com/yash2595/compiler/blob/main/"
               "solution.py"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert seen["url"] == ("https://raw.githubusercontent.com/yash2595/"
                           "compiler/main/solution.py")
    assert body["filename"] == "solution.py"
    assert body["code"] == "print('hello')\n"
    assert body["language_guess"] == "python"


def test_github_import_ssrf_guard(core_client, monkeypatch):
    monkeypatch.setattr(core_mod, "_fetch_github",
                        lambda url: b"should never be fetched")
    for bad in ("https://evil.example.com/x.py",
                "https://github.com/yash2595/compiler",  # not a blob
                "http://github.com/a/b/blob/main/x.py",  # not https
                "https://raw.githubusercontent.com.evil.com/a/b/c/x.py"):
        r = core_client.post("/api/core/github/import",
                             json={"url": bad})
        assert r.status_code == 422, bad


def test_github_import_size_cap(core_client, monkeypatch):
    monkeypatch.setattr(core_mod, "_fetch_github",
                        lambda url: b"x" * (core_mod.GITHUB_CAP_BYTES + 1))
    r = core_client.post("/api/core/github/import", json={
        "url": "https://raw.githubusercontent.com/a/b/main/big.py"})
    assert r.status_code == 422


# ---------------------------------------------------------------- export

def test_export_extensions(core_client):
    cases = [("python", "", "solution.py"),
             ("cpp", "my answer.cpp", "my_answer.cpp"),
             ("javascript", "app.py", "app.js"),  # extension corrected
             ("java", "", "Main.java"),
             ("c", "../../etc/passwd", "passwd.c")]
    for language, filename, expected in cases:
        r = core_client.post("/api/core/export", json={
            "code": "code here", "language": language,
            "filename": filename})
        assert r.status_code == 200, r.text
        assert r.json() == {"filename": expected,
                            "content": "code here"}


# ----------------------------------------------------------------- movie

def test_movie_self_contained_and_escaped(core_client):
    code = "x = '</script><script>alert(1)</script>'\nprint(x)\n"
    r = core_client.post("/api/core/movie", json={
        "code": code, "stdin": "", "title": "Meri Movie"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["filename"] == "meri-movie-movie.html"
    page = body["html"]
    assert "alert(1)</script>" not in page.replace(
        "\\u003c/script\\u003e", "")
    assert "&lt;/script&gt;" in page or "\\u003c/script" in page
    assert 'src="http' not in page and "href=\"http" not in page
    assert "STEPS" in page and "Play" in page


# --------------------------------------------------------------- inspect

INSPECT_CODE = (
    "class Node:\n"
    "    def __init__(self, val, nxt=None):\n"
    "        self.val = val\n"
    "        self.next = nxt\n"
    "    def __repr__(self):\n"
    "        return f'{self.val} -> {self.next}' if self.next "
    "else str(self.val)\n"
    "head = Node(1, Node(2, Node(3)))\n"
    "nums = [10, 20, 30]\n"
    "alias = nums\n"
    "counts = {'a': 1, 'b': 2}\n"
    "print(head, nums)\n")


def test_inspect_structures_and_memory(core_client):
    r = core_client.post("/api/core/inspect", json={
        "code": INSPECT_CODE, "stdin": ""})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["exit_ok"] is True
    last = body["steps"][-1]
    kinds = {s["var"]: s["kind"] for s in last["structures"]}
    assert kinds.get("nums") == "list"
    assert kinds.get("counts") == "dict"
    assert kinds.get("head") == "linked-list"
    head = [s for s in last["structures"] if s["var"] == "head"][0]
    assert head["confidence"] in ("medium", "low")
    assert head["render"]["nodes"][:3] == ["1", "2", "3"]
    memory = last["memory"]
    assert memory["stack"] and memory["stack"][-1]["func"] == "<module>"
    heap_vars = {h["var"]: h for h in memory["heap"]}
    assert "nums" in heap_vars
    assert set(heap_vars["nums"]["refs"]) >= {"nums", "alias"}
