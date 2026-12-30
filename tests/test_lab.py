"""CodeArena v13 lab layer: graphs, security scan, notebook, packages,
SQLite playground, Python->JS transpile and concurrency tracer."""

from __future__ import annotations

import importlib.util
import shutil
import uuid

import pytest
from fastapi.testclient import TestClient

from app import lab as lab_mod
from app.main import app

needs_node = pytest.mark.skipif(shutil.which("node") is None,
                                reason="node not available")


@pytest.fixture()
def lab_client():
    """Fresh user per test: lab execution endpoints share the judge
    rate limiter (30/min per user) and db/packages state is per-user,
    so tests must not share one account."""
    tag = uuid.uuid4().hex[:12]
    with TestClient(app) as c:
        r = c.post("/api/auth/register", json={
            "username": f"lab_{tag}",
            "email": f"lab_{tag}@example.com",
            "password": "Lab@12345",
        })
        assert r.status_code == 201, r.text
        yield c


def test_health_version_13(client):
    body = client.get("/api/health").json()
    assert body["version"] == "13.0.0"


def test_lab_requires_login(client):
    for path, payload in (
            ("/api/lab/graphs", {"code": "x = 1", "language": "python"}),
            ("/api/lab/scan", {"code": "x = 1", "language": "python"}),
            ("/api/lab/notebook/run", {"cells": [{"id": "a", "code": "1"}]}),
            ("/api/lab/packages", {"action": "list"}),
            ("/api/lab/db", {"sql": "SELECT 1", "reset": True}),
            ("/api/lab/transpile", {"code": "print(1)", "stdin": ""}),
            ("/api/lab/concurrency", {"code": "print(1)", "stdin": ""})):
        assert client.post(path, json=payload).status_code == 401, path


# ---------------------------------------------------------------- graphs

def test_graphs_python_recursion_and_cfg(lab_client):
    code = ("def fact(n):\n"
            "    if n <= 1:\n"
            "        return 1\n"
            "    return n * fact(n - 1)\n"
            "\n"
            "print(fact(5))\n")
    r = lab_client.post("/api/lab/graphs",
                        json={"code": code, "language": "python"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["error"] is None
    assert body["language"] == "python"
    nodes = {n["id"]: n for n in body["call_graph"]["nodes"]}
    fact_id = next(nid for nid, n in nodes.items()
                   if n["label"] == "fact" and n["kind"] == "function")
    edges = {(e["from"], e["to"], e["label"])
             for e in body["call_graph"]["edges"]}
    assert (fact_id, fact_id, "recursion") in edges
    assert ("module", fact_id, "calls") in edges
    cfg_labels = {e["label"] for e in body["cfg"]["edges"]}
    assert "true" in cfg_labels and "false" in cfg_labels
    assert any(n["kind"] == "if" for n in body["cfg"]["nodes"])


def test_graphs_python_loop_back_edge(lab_client):
    code = ("total = 0\n"
            "for i in range(3):\n"
            "    total += i\n"
            "print(total)\n")
    body = lab_client.post(
        "/api/lab/graphs", json={"code": code, "language": "python"}).json()
    assert body["error"] is None
    loop_nodes = [n for n in body["cfg"]["nodes"] if n["kind"] == "loop"]
    assert len(loop_nodes) == 1
    loop_id = loop_nodes[0]["id"]
    assert any(e["to"] == loop_id and e["label"] == "loop"
               for e in body["cfg"]["edges"])
    assert any(e["from"] == loop_id and e["label"] == "false"
               for e in body["cfg"]["edges"])


def test_graphs_cpp_heuristic_and_syntax_error(lab_client):
    code = ("int add(int a, int b) {\n"
            "    return a + b;\n"
            "}\n"
            "int main() {\n"
            "    return add(1, 2);\n"
            "}\n")
    body = lab_client.post(
        "/api/lab/graphs", json={"code": code, "language": "cpp"}).json()
    assert body["error"] is None
    assert "heuristic" in body["note"]
    labels = {n["id"]: n["label"] for n in body["call_graph"]["nodes"]}
    assert any(labels[e["from"]] == "main" and labels[e["to"]] == "add"
               for e in body["call_graph"]["edges"])

    bad = lab_client.post(
        "/api/lab/graphs",
        json={"code": "def broken(:\n", "language": "python"}).json()
    assert bad["error"] is not None
    assert "SyntaxError" in bad["error"]
    assert bad["call_graph"] == {"nodes": [], "edges": []}


# ------------------------------------------------------------------ scan

def test_scan_eval_is_high(lab_client):
    body = lab_client.post(
        "/api/lab/scan",
        json={"code": "x = eval('1 + 1')\n", "language": "python"}).json()
    assert body["score"] == 75
    assert len(body["findings"]) == 1
    finding = body["findings"][0]
    assert finding["rule"] == "eval-exec"
    assert finding["severity"] == "high"
    assert finding["line"] == 1


def test_scan_clean_code_scores_100(lab_client):
    code = ("def add(a, b):\n"
            "    return a + b\n"
            "\n"
            "print(add(2, 3))\n")
    body = lab_client.post(
        "/api/lab/scan", json={"code": code, "language": "python"}).json()
    assert body["score"] == 100
    assert body["findings"] == []


def test_scan_python_rule_battery(lab_client):
    code = ("import hashlib\n"
            "password = 'hunter2secret'\n"
            "h = hashlib.md5(b'x')\n"
            "def collect(items=[]):\n"
            "    return items\n"
            "try:\n"
            "    collect()\n"
            "except:\n"
            "    pass\n"
            "q = f'SELECT * FROM users WHERE id = {uid}'\n")
    body = lab_client.post(
        "/api/lab/scan", json={"code": code, "language": "python"}).json()
    rules = {f["rule"] for f in body["findings"]}
    assert rules == {"hardcoded-secret", "weak-hash",
                     "mutable-default-arg", "bare-except", "sql-injection"}
    # 25 + 25 (high) + 10 + 10 (medium) + 3 (low) = 73 penalty
    assert body["score"] == 27


def test_scan_c_and_js_patterns(lab_client):
    c_code = ("#include <string.h>\n"
              "#include <stdlib.h>\n"
              "int main() {\n"
              "    char buf[8];\n"
              "    strcpy(buf, input);\n"
              "    printf(buf);\n"
              "    char *p = malloc(16);\n"
              "    return 0;\n"
              "}\n")
    body = lab_client.post(
        "/api/lab/scan", json={"code": c_code, "language": "c"}).json()
    rules = {f["rule"] for f in body["findings"]}
    assert {"unsafe-string-function", "format-string",
            "possible-memory-leak"} <= rules
    assert body["score"] < 100

    js_code = ("const el = document.getElementById('x');\n"
               "el.innerHTML = '<b>' + userInput + '</b>';\n"
               "eval(userInput);\n")
    body = lab_client.post(
        "/api/lab/scan",
        json={"code": js_code, "language": "javascript"}).json()
    rules = {f["rule"] for f in body["findings"]}
    assert rules == {"innerhtml-xss", "eval-exec"}
    assert body["score"] == 50


# -------------------------------------------------------------- notebook

def test_notebook_variable_persists_and_result(lab_client):
    r = lab_client.post("/api/lab/notebook/run", json={"cells": [
        {"id": "a", "code": "x = 5"},
        {"id": "b", "code": "print(x + 1)"},
        {"id": "c", "code": "x * 2"},
    ]})
    assert r.status_code == 200, r.text
    body = r.json()
    cells = {c["id"]: c for c in body["cells"]}
    assert cells["a"]["error"] is None
    assert cells["b"]["output"] == "6\n"
    assert cells["c"]["result"] == "10"
    variables = {v["name"]: v for v in body["variables"]}
    assert variables["x"] == {"name": "x", "type": "int", "repr": "5"}
    assert "replay" in body["note"]


def test_notebook_error_cell_does_not_stop_rest(lab_client):
    body = lab_client.post("/api/lab/notebook/run", json={"cells": [
        {"id": "a", "code": "1 / 0"},
        {"id": "b", "code": "print('still alive')"},
    ]}).json()
    cells = {c["id"]: c for c in body["cells"]}
    assert "ZeroDivisionError" in cells["a"]["error"]
    assert cells["b"]["output"] == "still alive\n"
    assert cells["b"]["error"] is None


def test_notebook_cell_cap(lab_client):
    cells = [{"id": str(i), "code": "pass"} for i in range(21)]
    r = lab_client.post("/api/lab/notebook/run", json={"cells": cells})
    assert r.status_code == 422


# -------------------------------------------------------------- packages

def test_packages_list_and_disallowed(lab_client):
    body = lab_client.post("/api/lab/packages",
                           json={"action": "list"}).json()
    names = [p["name"] for p in body["packages"]]
    assert names == ["tabulate", "humanize", "colorama",
                     "python-dateutil", "more-itertools"]
    assert all(p["installed"] is False and p["version"] is None
               for p in body["packages"])
    assert all(p["description"] for p in body["packages"])

    r = lab_client.post("/api/lab/packages",
                        json={"action": "install", "package": "requests"})
    assert r.status_code == 422
    r = lab_client.post("/api/lab/packages",
                        json={"action": "test", "package": "os"})
    assert r.status_code == 422
    r = lab_client.post("/api/lab/packages", json={"action": "uninstall"})
    assert r.status_code == 422


def test_packages_test_import_with_installed_stub(lab_client, tmp_path,
                                                  monkeypatch):
    """Deterministic (no network): a stub tabulate in the per-user
    target dir proves list/version/test-import wiring exactly."""
    target = tmp_path / "pkgs"
    target.mkdir()
    (target / "tabulate.py").write_text(
        "__version__ = '0.9.0'\n"
        "def tabulate(rows):\n"
        "    return ' | '.join(str(c) for c in rows[0])\n")
    dist_info = target / "tabulate-0.9.0.dist-info"
    dist_info.mkdir()
    (dist_info / "METADATA").write_text("Name: tabulate\nVersion: 0.9.0\n")
    monkeypatch.setattr(lab_mod, "_pkg_target", lambda user_id: target)

    body = lab_client.post("/api/lab/packages",
                           json={"action": "list"}).json()
    tabulate = next(p for p in body["packages"] if p["name"] == "tabulate")
    assert tabulate["installed"] is True
    assert tabulate["version"] == "0.9.0"

    body = lab_client.post("/api/lab/packages", json={
        "action": "test", "package": "tabulate",
        "code": "print(tabulate.tabulate([[1, 2]]))"}).json()
    assert body["ok"] is True
    assert body["error"] is None
    assert "tabulate 0.9.0" in body["output"]
    assert "1 | 2" in body["output"]

    # Already-installed install is a no-network success.
    body = lab_client.post("/api/lab/packages", json={
        "action": "install", "package": "tabulate"}).json()
    assert body["installed"] is True
    assert body["version"] == "0.9.0"
    assert body["error"] is None


def test_packages_test_not_installed_is_honest(lab_client, tmp_path,
                                               monkeypatch):
    if importlib.util.find_spec("humanize") is not None:
        pytest.skip("humanize present system-wide in this environment")
    monkeypatch.setattr(lab_mod, "_pkg_target",
                        lambda user_id: tmp_path / "empty")
    body = lab_client.post("/api/lab/packages", json={
        "action": "test", "package": "humanize"}).json()
    assert body["ok"] is False
    assert "install" in body["error"]


# -------------------------------------------------------------------- db

def test_db_reset_sample_select_and_plan(lab_client):
    body = lab_client.post("/api/lab/db", json={
        "sql": "SELECT name, marks FROM students "
               "ORDER BY marks DESC LIMIT 2",
        "reset": True}).json()
    assert body["error"] is None
    assert body["columns"] == ["name", "marks"]
    assert body["rows"] == [["Sana", 95], ["Asha", 92]]
    assert body["rowcount"] == 2
    assert body["plan"] and all(isinstance(p, str) for p in body["plan"])
    tables = [s["table"] for s in body["schema"]]
    assert tables == ["courses", "enrollments", "students"]
    students = next(s for s in body["schema"] if s["table"] == "students")
    assert [c["name"] for c in students["columns"]] == \
        ["id", "name", "city", "marks"]


def test_db_insert_multiple_statements_and_reset(lab_client):
    lab_client.post("/api/lab/db", json={"sql": "", "reset": True})
    body = lab_client.post("/api/lab/db", json={
        "sql": "INSERT INTO students (id, name, city, marks) "
               "VALUES (6, 'Dev', 'Delhi', 71); "
               "SELECT COUNT(*) FROM students"}).json()
    assert body["error"] is None
    assert body["rows"] == [[6]]

    body = lab_client.post("/api/lab/db", json={
        "sql": "CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT); "
               "INSERT INTO notes (body) VALUES ('hello'); "
               "SELECT body FROM notes"}).json()
    assert body["rows"] == [["hello"]]
    assert "notes" in [s["table"] for s in body["schema"]]

    body = lab_client.post("/api/lab/db", json={
        "sql": "SELECT COUNT(*) FROM students", "reset": True}).json()
    assert body["rows"] == [[5]]
    assert "notes" not in [s["table"] for s in body["schema"]]


def test_db_blocked_and_sql_error(lab_client):
    lab_client.post("/api/lab/db", json={"sql": "", "reset": True})
    body = lab_client.post("/api/lab/db", json={
        "sql": "ATTACH 'other.db' AS other"}).json()
    assert body["error"] is not None
    assert body["rows"] == []

    body = lab_client.post("/api/lab/db", json={
        "sql": "PRAGMA writable_schema = 1"}).json()
    assert body["error"] is not None

    body = lab_client.post("/api/lab/db", json={
        "sql": "SELECT * FROM no_such_table"}).json()
    assert body["error"] is not None
    assert "no_such_table" in body["error"]
    # Schema still reported after an error.
    assert "students" in [s["table"] for s in body["schema"]]


# ------------------------------------------------------------- transpile

@needs_node
def test_transpile_match_true(lab_client):
    code = ("def add(a, b):\n"
            "    return a + b\n"
            "\n"
            "total = 0\n"
            "for i in range(5):\n"
            "    total += add(i, 1)\n"
            "print(total)\n"
            "print(f'total={total}')\n"
            "if total > 10:\n"
            "    print('bada')\n"
            "else:\n"
            "    print('chhota')\n")
    body = lab_client.post("/api/lab/transpile",
                           json={"code": code, "stdin": ""}).json()
    assert body["error"] is None
    assert body["coverage_pct"] == 100.0
    assert body["unsupported"] == []
    assert body["python_output"] == "15\ntotal=15\nbada\n"
    assert body["js_output"] == "15\ntotal=15\nbada\n"
    assert body["match"] is True
    assert "function add" in body["javascript"]


@needs_node
def test_transpile_input_from_stdin(lab_client):
    code = ("name = input()\n"
            "age = int(input())\n"
            "print('Hello', name, age + 1)\n")
    body = lab_client.post("/api/lab/transpile", json={
        "code": code, "stdin": "Yash\n21\n"}).json()
    assert body["error"] is None
    assert body["python_output"] == "Hello Yash 22\n"
    assert body["js_output"] == "Hello Yash 22\n"
    assert body["match"] is True


@needs_node
def test_transpile_unsupported_construct_listed(lab_client):
    code = ("class Foo:\n"
            "    pass\n"
            "print(1)\n")
    body = lab_client.post("/api/lab/transpile",
                           json={"code": code, "stdin": ""}).json()
    assert body["unsupported"] == [{"line": 1, "construct": "ClassDef"}]
    assert body["coverage_pct"] < 100.0
    assert body["python_output"] == "1\n"
    assert body["js_output"] == "1\n"


# ----------------------------------------------------------- concurrency

def test_concurrency_two_threads_and_race(lab_client):
    code = ("import threading, time\n"
            "counter = 0\n"
            "def worker():\n"
            "    global counter\n"
            "    for _ in range(3):\n"
            "        counter += 1\n"
            "        time.sleep(0.01)\n"
            "t1 = threading.Thread(target=worker, name='Worker-1')\n"
            "t2 = threading.Thread(target=worker, name='Worker-2')\n"
            "t1.start(); t2.start()\n"
            "t1.join(); t2.join()\n"
            "print(counter)\n")
    body = lab_client.post("/api/lab/concurrency",
                           json={"code": code, "stdin": ""}).json()
    assert body["error"] is None
    names = {t["name"] for t in body["threads"]}
    assert {"Worker-1", "Worker-2"} <= names
    starts = [e for e in body["events"] if e["event"] == "thread_start"]
    ends = [e for e in body["events"] if e["event"] == "thread_end"]
    assert len(starts) == 2
    assert len(ends) == 2
    assert all(isinstance(e["t_ms"], int) for e in body["events"])
    assert len(body["races"]) == 1
    race = body["races"][0]
    assert race["variable"] == "counter"
    assert race["threads"] == ["Worker-1", "Worker-2"]
    assert body["output"].strip() == "6"


def test_concurrency_lock_means_no_race(lab_client):
    code = ("import threading, time\n"
            "counter = 0\n"
            "lock = threading.Lock()\n"
            "def worker():\n"
            "    global counter\n"
            "    for _ in range(3):\n"
            "        with lock:\n"
            "            counter += 1\n"
            "        time.sleep(0.01)\n"
            "threads = [threading.Thread(target=worker, name=f'W{i}')\n"
            "           for i in range(2)]\n"
            "for t in threads: t.start()\n"
            "for t in threads: t.join()\n"
            "print(counter)\n")
    body = lab_client.post("/api/lab/concurrency",
                           json={"code": code, "stdin": ""}).json()
    assert body["error"] is None
    assert body["races"] == []
    assert body["output"].strip() == "6"


def test_concurrency_syntax_error(lab_client):
    body = lab_client.post("/api/lab/concurrency",
                           json={"code": "def broken(:\n",
                                 "stdin": ""}).json()
    assert body["error"] is not None
    assert body["threads"] == []
    assert body["events"] == []
