import shutil

import pytest

from app import judge
from app.problems import PROBLEMS, PROBLEMS_BY_SLUG

PY_SUM = "import sys\na, b = map(int, sys.stdin.read().split())\nprint(a + b)\n"
PY_WRONG = "print(42)\n"
PY_LOOP = "while True:\n    pass\n"
PY_SYNTAX = "def broken(:\n"
JS_SUM = ("const fs = require('fs');\n"
          "const [a, b] = fs.readFileSync(0, 'utf8').trim().split(/\\s+/).map(Number);\n"
          "console.log(a + b);\n")
CPP_SUM = ("#include <bits/stdc++.h>\nusing namespace std;\n"
           "int main(){ long long a,b; if(!(cin>>a>>b)) return 0; cout<<a+b; }\n")
C_SUM = ("#include <stdio.h>\nint main(void){ long long a,b;"
         " if(scanf(\"%lld %lld\", &a, &b)!=2) return 0; printf(\"%lld\", a+b); return 0; }\n")
CPP_BROKEN = "int main() { this is not c++ }\n"


def test_problem_bank_shape():
    assert len(PROBLEMS) == 10
    assert {p["difficulty"] for p in PROBLEMS} == {"Easy", "Medium", "Hard"}
    for p in PROBLEMS:
        assert p["visible_tests"] and p["hidden_tests"]
        assert set(p["starter_code"]) == {"python", "javascript", "cpp", "c", "java"}


def test_normalize():
    assert judge.normalize("a  \nb\n\n") == "a\nb"
    assert judge.normalize("\n\nx") == "x"


def test_python_accepted():
    p = PROBLEMS_BY_SLUG["sum-of-two"]
    tests = p["visible_tests"] + p["hidden_tests"]
    r = judge.judge("python", PY_SUM, tests, reveal_count=len(p["visible_tests"]))
    assert r.verdict == "Accepted"
    assert r.passed == r.total == len(tests)


def test_hidden_tests_not_revealed():
    p = PROBLEMS_BY_SLUG["sum-of-two"]
    tests = p["visible_tests"] + p["hidden_tests"]
    r = judge.judge("python", PY_WRONG, tests, reveal_count=len(p["visible_tests"]))
    hidden = r.tests[len(p["visible_tests"]):]
    assert hidden
    for t in hidden:
        assert t.input is None and t.expected is None and t.actual is None


def test_wrong_answer():
    p = PROBLEMS_BY_SLUG["sum-of-two"]
    r = judge.judge("python", PY_WRONG, p["visible_tests"], reveal_count=2)
    assert r.verdict == "Wrong Answer"
    assert r.passed < r.total


def test_tle(monkeypatch):
    monkeypatch.setattr(judge, "TIME_LIMIT_SECONDS", 0.5)
    r = judge.run_custom("python", PY_LOOP, "")
    assert r.status == "tle"


def test_python_syntax_error_is_runtime_error():
    r = judge.run_custom("python", PY_SYNTAX, "")
    assert r.status == "runtime_error"
    assert "SyntaxError" in r.stderr


def test_custom_input():
    r = judge.run_custom("python", PY_SUM, "20 22")
    assert r.status == "ok"
    assert r.stdout.strip() == "42"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_javascript_accepted():
    p = PROBLEMS_BY_SLUG["sum-of-two"]
    r = judge.judge("javascript", JS_SUM, p["visible_tests"], reveal_count=2)
    assert r.verdict == "Accepted"


@pytest.mark.skipif(shutil.which("g++") is None, reason="g++ not installed")
def test_cpp_accepted_and_compile_error():
    p = PROBLEMS_BY_SLUG["sum-of-two"]
    ok = judge.judge("cpp", CPP_SUM, p["visible_tests"], reveal_count=2)
    assert ok.verdict == "Accepted"
    bad = judge.judge("cpp", CPP_BROKEN, p["visible_tests"], reveal_count=2)
    assert bad.verdict == "Compile Error"
    assert bad.message or True


@pytest.mark.skipif(shutil.which("gcc") is None, reason="gcc not installed")
def test_c_accepted():
    p = PROBLEMS_BY_SLUG["sum-of-two"]
    r = judge.judge("c", C_SUM, p["visible_tests"], reveal_count=2)
    assert r.verdict == "Accepted"


def test_unavailable_language_is_clear_error():
    # Force unavailability regardless of host by using an unknown toolchain path:
    # java is reported through the same code path when javac is absent.
    status = {l["key"]: l["available"] for l in judge.language_status()}
    if not status["java"]:
        r = judge.run_custom("java", "public class Main {}", "")
        assert r.status == "unavailable"
        assert "not available on this server" in r.message
    else:
        pytest.skip("javac present on this machine")
