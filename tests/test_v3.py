"""CodeArena v3: auto language detection, structured errors,
live streaming terminal executions (SSE), stop, rate/concurrency limits."""

import json
import threading
import time

import pytest

from app.detect import detect_language
from app.errors import parse_errors

SAMPLES = {
    "python": ("import sys\n\ndef solve():\n    a, b = map(int, input().split())\n"
               "    print(a + b)\n\nif __name__ == '__main__':\n    solve()\n"),
    "javascript": ("const fs = require('fs');\nconst data = fs.readFileSync(0, 'utf8');\n"
                   "const [a, b] = data.split(' ').map(Number);\nconsole.log(a + b);\n"),
    "java": ("import java.util.*;\npublic class Main {\n"
             "    public static void main(String[] args) {\n"
             "        Scanner sc = new Scanner(System.in);\n"
             "        System.out.println(sc.nextInt() + sc.nextInt());\n    }\n}\n"),
    "cpp": ("#include <bits/stdc++.h>\nusing namespace std;\n"
            "int main() { long long a, b; cin >> a >> b; cout << a + b; }\n"),
    "c": ("#include <stdio.h>\nint main(void) { long long a, b;\n"
          "    scanf(\"%lld %lld\", &a, &b); printf(\"%lld\", a + b); return 0; }\n"),
}
PY_SUM = "a, b = map(int, input().split())\nprint(a + b)\n"


# ---------------------------------------------------------------- detection
@pytest.mark.parametrize("language,code", SAMPLES.items())
def test_detect_each_language(language, code):
    result = detect_language(code)
    assert result.language == language, result.as_dict()
    assert result.confidence >= 0.7
    assert result.signals


def test_detect_ambiguous_snippet_is_graceful():
    for code in ("", "x = 1\n", "hello world\n"):
        result = detect_language(code)
        assert result.language is None
        assert result.ambiguous is True


def test_detect_api(student_client):
    r = student_client.post("/api/detect", json={"code": SAMPLES["cpp"]})
    assert r.status_code == 200
    detection = r.json()["detection"]
    assert detection["language"] == "cpp"
    assert detection["confidence"] > 0.7
    assert detection["scores"]["cpp"] > detection["scores"]["c"]


def test_auto_language_run_and_submit(student_client):
    # Language left on "auto" with Python code: backend detects + judges.
    run = student_client.post("/api/run", json={
        "problem_slug": "sum-of-two", "language": "auto", "code": PY_SUM}).json()
    assert run["verdict"] == "Accepted"
    assert run["detection"]["language"] == "python"
    assert run["language"] == "python"
    submit = student_client.post("/api/submit", json={
        "problem_slug": "sum-of-two", "language": "auto",
        "code": SAMPLES["javascript"]}).json()
    assert submit["verdict"] == "Accepted"
    assert submit["detection"]["language"] == "javascript"


def test_auto_language_ambiguous_rejected_clearly(student_client):
    r = student_client.post("/api/run", json={
        "problem_slug": "sum-of-two", "language": "auto", "code": "x = 1\n"})
    assert r.status_code == 422
    assert "detect" in r.json()["detail"].lower()


# ------------------------------------------------------------------- errors
def test_parse_python_errors():
    stderr = ('Traceback (most recent call last):\n'
              '  File "solution.py", line 3, in <module>\n'
              "NameError: name 'total' is not defined\n")
    (err,) = parse_errors("python", stderr)
    assert err["type"] == "NameError" and err["line"] == 3
    assert "never defined" in err["summary"]


def test_parse_javascript_errors():
    stderr = ("/tmp/x/solution.js:2\nconsole.log(total);\n^\n\n"
              "ReferenceError: total is not defined\n")
    (err,) = parse_errors("javascript", stderr)
    assert err["type"] == "ReferenceError" and err["line"] == 2


def test_parse_gcc_errors():
    stderr = ("solution.cpp:4:5: error: 'total' was not declared in this scope\n"
              "solution.cpp:5:1: error: expected ';' before '}' token\n")
    errors = parse_errors("cpp", stderr)
    assert len(errors) == 2
    assert errors[0]["line"] == 4 and errors[0]["column"] == 5
    assert errors[0]["type"] == "CompileError"


def test_parse_java_errors():
    compile_err = parse_errors("java", "Main.java:4: error: ';' expected\n")
    assert compile_err[0]["line"] == 4
    runtime = parse_errors(
        "java",
        'Exception in thread "main" java.lang.NullPointerException: boom\n'
        "\tat Main.main(Main.java:6)\n")
    assert runtime[0]["type"] == "NullPointerException"
    assert runtime[0]["line"] == 6


def test_structured_errors_in_judge_response(student_client):
    body = student_client.post("/api/custom", json={
        "language": "python", "code": "print(undefined_name)\n",
        "stdin": ""}).json()
    assert body["status"] == "runtime_error"
    assert body["errors"][0]["type"] == "NameError"
    assert body["errors"][0]["line"] == 1


def test_cpp_compile_error_has_line(student_client):
    body = student_client.post("/api/custom", json={
        "language": "cpp",
        "code": "#include <bits/stdc++.h>\nusing namespace std;\n"
                "int main() { cout << missing; }\n",
        "stdin": ""}).json()
    assert body["status"] == "compile_error"
    assert body["errors"] and body["errors"][0]["line"] == 3


# ---------------------------------------------------------------- streaming
def _collect_events(client, execution_id):
    events = []
    with client.stream("GET", f"/api/executions/{execution_id}/events") as resp:
        assert resp.status_code == 200
        for line in resp.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


def test_streaming_custom_output_in_chunks(student_client):
    code = ("import time\nfor i in range(3):\n"
            "    print('line', i, flush=True)\n    time.sleep(0.15)\n")
    created = student_client.post("/api/executions", json={
        "mode": "custom", "language": "auto", "code": code})
    assert created.status_code == 201, created.text
    assert created.json()["language"] == "python"
    events = _collect_events(student_client, created.json()["execution_id"])
    types = [e["type"] for e in events]
    assert types[0] == "command"
    assert "$ python3 solution.py" in events[0]["data"]
    stdout_chunks = [e["data"] for e in events if e["type"] == "stdout"]
    # Output streamed as separate chunks, not one blob at the end.
    assert len(stdout_chunks) >= 3
    assert "".join(stdout_chunks) == "line 0\nline 1\nline 2\n"
    assert types[-1] == "exit"
    assert events[-1]["result"]["verdict"] == "OK"
    assert events[-1]["result"]["exit_code"] == 0


def test_streaming_compile_steps_and_error(student_client):
    code = ("#include <bits/stdc++.h>\nusing namespace std;\n"
            "int main() { cout << not_declared; }\n")
    created = student_client.post("/api/executions", json={
        "mode": "custom", "language": "cpp", "code": code}).json()
    events = _collect_events(student_client, created["execution_id"])
    commands = [e["data"] for e in events if e["type"] == "command"]
    assert any("g++" in c for c in commands)
    compile_errors = [e for e in events if e["type"] == "compile_error"]
    assert compile_errors and compile_errors[0]["errors"][0]["line"] == 3
    assert events[-1]["result"]["verdict"] == "Compile Error"


def test_streaming_tests_live_events_and_hidden_redaction(student_client):
    created = student_client.post("/api/executions", json={
        "mode": "submit", "language": "auto", "problem_slug": "sum-of-two",
        "code": PY_SUM}).json()
    events = _collect_events(student_client, created["execution_id"])
    starts = [e for e in events if e["type"] == "test_start"]
    results = [e for e in events if e["type"] == "test_result"]
    assert len(starts) == len(results) == 5
    assert all(r["status"] == "passed" for r in results)
    hidden = [r for r in results if not r["visible"]]
    assert len(hidden) == 3
    assert all("input" not in r and "expected" not in r for r in hidden)
    visible = [r for r in results if r["visible"]]
    assert visible[0]["input"] == "3 5" and visible[0]["actual"].strip() == "8"
    final = events[-1]["result"]
    assert final["verdict"] == "Accepted" and final["passed"] == 5
    assert final["submission_id"]


def test_streaming_wrong_answer_diff_data(student_client):
    created = student_client.post("/api/executions", json={
        "mode": "tests", "language": "python", "problem_slug": "sum-of-two",
        "code": "print(0)\n",
        "custom_tests": [{"input": "2 3", "output": "5", "is_visible": True}],
    }).json()
    events = _collect_events(student_client, created["execution_id"])
    results = [e for e in events if e["type"] == "test_result"]
    assert len(results) == 3  # 2 visible + 1 custom
    assert all(r["status"] == "failed" for r in results)
    assert results[-1]["expected"] == "5"
    assert results[-1]["actual"].strip() == "0"
    assert events[-1]["result"]["verdict"] == "Wrong Answer"


def test_streaming_interactive_stdin(student_client):
    code = "name = input('name? ')\nprint('hello', name, flush=True)\n"
    created = student_client.post("/api/executions", json={
        "mode": "custom", "language": "python", "code": code,
        "interactive": True}).json()
    eid = created["execution_id"]

    def typer():
        time.sleep(0.6)
        student_client.post(f"/api/executions/{eid}/stdin",
                            json={"data": "Yash\n", "eof": True})

    threading.Thread(target=typer, daemon=True).start()
    events = _collect_events(student_client, eid)
    out = "".join(e["data"] for e in events if e["type"] == "stdout")
    assert "name? " in out and "hello Yash" in out
    assert events[-1]["result"]["verdict"] == "OK"


def test_streaming_stop_kills_infinite_loop(student_client):
    code = "import time\nprint('start', flush=True)\nwhile True:\n    time.sleep(0.05)\n"
    created = student_client.post("/api/executions", json={
        "mode": "custom", "language": "python", "code": code}).json()
    eid = created["execution_id"]

    def stopper():
        time.sleep(0.8)
        student_client.post(f"/api/executions/{eid}/stop")

    threading.Thread(target=stopper, daemon=True).start()
    started = time.time()
    events = _collect_events(student_client, eid)
    elapsed = time.time() - started
    assert elapsed < 8  # killed, did not wait for the 15s custom timeout
    assert events[-1]["result"]["verdict"] == "Stopped"
    assert events[-1]["status"] == "stopped"


def test_execution_ownership_and_auth(student_client, admin_client, client):
    created = student_client.post("/api/executions", json={
        "mode": "custom", "language": "python", "code": "print(1)\n"}).json()
    eid = created["execution_id"]
    # Another user cannot read or stop someone else's execution.
    assert admin_client.get(f"/api/executions/{eid}/events").status_code == 404
    assert admin_client.post(f"/api/executions/{eid}/stop").status_code == 404
    # Anonymous cannot create executions or detect.
    assert client.post("/api/executions", json={
        "mode": "custom", "language": "python", "code": "print(1)"}
    ).status_code == 401
    assert client.post("/api/detect", json={"code": "print(1)"}).status_code == 401
    _collect_events(student_client, eid)


def test_concurrency_limit(student_client):
    code = "import time\ntime.sleep(3)\nprint('done')\n"
    created = []
    for _ in range(2):
        r = student_client.post("/api/executions", json={
            "mode": "custom", "language": "python", "code": code})
        assert r.status_code == 201, r.text
        created.append(r.json()["execution_id"])
    third = student_client.post("/api/executions", json={
        "mode": "custom", "language": "python", "code": code})
    assert third.status_code == 429
    for eid in created:
        student_client.post(f"/api/executions/{eid}/stop")
        _collect_events(student_client, eid)


def test_health_reports_toolchain_versions(client):
    health = client.get("/api/health").json()
    assert health["version"] == "11.0.0"
    assert "live-terminal-sse" in health["features"]
    python = next(l for l in health["languages"] if l["key"] == "python")
    assert python["available"] is True
    assert python["version"] and "Python" in python["version"]
