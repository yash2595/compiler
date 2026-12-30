"""CodeArena v12 engine layer: assembly/bytecode view, optimization
lab, sanitizers, profiler/coverage, WASM export, engine status and
the judge compile cache."""

from __future__ import annotations

import base64
import shutil
import uuid

import pytest
from fastapi.testclient import TestClient

from app import judge
from app.main import app

needs_gcc = pytest.mark.skipif(shutil.which("gcc") is None,
                               reason="gcc not available")
needs_node = pytest.mark.skipif(shutil.which("node") is None,
                                reason="node not available")
needs_clang = pytest.mark.skipif(shutil.which("clang") is None,
                                 reason="clang not available")

C_PROGRAM = (
    "#include <stdio.h>\n"
    "int add(int a, int b) {\n"
    "    return a + b;\n"
    "}\n"
    "int main() {\n"
    "    int s = 0;\n"
    "    for (int i = 0; i < 3; i++) s += add(i, 1);\n"
    "    printf(\"%d\\n\", s);\n"
    "    return 0;\n"
    "}\n"
)


@pytest.fixture()
def engine_client():
    """Fresh user per test: engine calls share the judge rate limiter
    (30/min per user), so tests must not share one bucket."""
    tag = uuid.uuid4().hex[:12]
    with TestClient(app) as c:
        r = c.post("/api/auth/register", json={
            "username": f"engine_{tag}",
            "email": f"engine_{tag}@example.com",
            "password": "Engine@123",
        })
        assert r.status_code == 201, r.text
        yield c


def test_health_version_and_engine_features(client):
    body = client.get("/api/health").json()
    assert body["version"] == "12.0.0"
    for feature in ("assembly-bytecode-view", "optimization-lab",
                    "sanitizers-asan-ubsan", "profiler-coverage",
                    "wasm-export", "compile-cache", "engine-status"):
        assert feature in body["features"]


def test_engine_requires_login(client):
    for path, payload in (
            ("/api/engine/assembly", {"code": "x = 1", "language": "python"}),
            ("/api/engine/optimize", {"code": "x = 1", "language": "python"}),
            ("/api/engine/sanitize", {"code": "x = 1", "language": "python"}),
            ("/api/engine/profile", {"code": "x = 1", "language": "python"}),
            ("/api/engine/wasm", {"code": "int f(){}", "language": "c"})):
        assert client.post(path, json=payload).status_code == 401, path
    assert client.get("/api/engine/status").status_code == 401


def test_unknown_language_and_bad_opt_are_422(engine_client):
    r = engine_client.post("/api/engine/assembly",
                           json={"code": "x", "language": "rust"})
    assert r.status_code == 422
    r = engine_client.post("/api/engine/assembly", json={
        "code": C_PROGRAM, "language": "c", "opt": "O9"})
    assert r.status_code == 422


@needs_gcc
def test_c_assembly_mapping(engine_client):
    r = engine_client.post("/api/engine/assembly", json={
        "code": C_PROGRAM, "language": "c", "opt": "O0"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["language"] == "c"
    assert body["kind"] == "assembly"
    assert body["error"] is None
    assert ".intel_syntax" in body["assembly"]
    assert "add:" in body["assembly"]
    assert body["instruction_count"] > 0
    assert body["mapping"], "source->assembly mapping must not be empty"
    by_line = {m["source_line"]: m for m in body["mapping"]}
    # return a + b;  and the loop line both produce instructions at O0.
    assert by_line[3]["assembly"]
    assert by_line[7]["assembly"]
    assert "return a + b" in by_line[3]["source"]
    total_mapped = sum(len(m["assembly"]) for m in body["mapping"])
    assert 0 < total_mapped <= body["instruction_count"]


@needs_gcc
def test_c_assembly_compile_error_is_honest(engine_client):
    body = engine_client.post("/api/engine/assembly", json={
        "code": "int main( { return 0; }", "language": "c"}).json()
    assert body["error"]
    assert body["assembly"] == ""
    assert body["mapping"] == []


def test_python_bytecode_mapping(engine_client):
    body = engine_client.post("/api/engine/assembly", json={
        "code": "x = 1\ny = x + 2\nprint(y)\n",
        "language": "python"}).json()
    assert body["kind"] == "bytecode"
    assert body["error"] is None
    assert body["instruction_count"] > 0
    by_line = {m["source_line"]: m["assembly"] for m in body["mapping"]}
    assert any("LOAD_CONST" in insn for insn in by_line[1])
    assert any("BINARY_OP" in insn for insn in by_line[2])
    assert any("CALL" in insn for insn in by_line[3])


@needs_node
def test_javascript_bytecode(engine_client):
    body = engine_client.post("/api/engine/assembly", json={
        "code": "function add(a, b) { return a + b; }\n"
                "console.log(add(2, 3));\n",
        "language": "javascript"}).json()
    assert body["kind"] == "bytecode"
    assert body["error"] is None
    assert body["instruction_count"] > 0
    assert body["mapping"]
    assert "lazily" in body["note"]  # honest about inner functions


def test_java_assembly_honest_either_way(engine_client):
    body = engine_client.post("/api/engine/assembly", json={
        "code": "public class Main {\n"
                "    public static void main(String[] args) {\n"
                "        System.out.println(42);\n"
                "    }\n"
                "}\n",
        "language": "java"}).json()
    assert body["kind"] == "bytecode"
    if shutil.which("javac") is None:
        assert body["error"]  # honest unavailable, no fake bytecode
        assert body["assembly"] == ""
    else:
        assert body["error"] is None
        assert body["instruction_count"] > 0
        assert body["mapping"]


@needs_gcc
def test_optimize_c_four_levels(engine_client):
    body = engine_client.post("/api/engine/optimize", json={
        "code": C_PROGRAM, "language": "c", "stdin": ""}).json()
    assert [level["level"] for level in body["levels"]] == \
        ["O0", "O1", "O2", "O3"]
    for level in body["levels"]:
        assert level["error"] is None, level
        assert level["binary_bytes"] > 0
        assert level["instructions"] > 0
        assert level["compile_ms"] >= 0
        assert level["run_ms"] >= 0
        assert level["stdout"] == "6\n"
    # Optimisation must not grow the instruction count here.
    assert body["levels"][-1]["instructions"] <= \
        body["levels"][0]["instructions"]
    assert "O0" in body["summary"] and "O3" in body["summary"]


def test_optimize_python_normal_vs_dash_o(engine_client):
    body = engine_client.post("/api/engine/optimize", json={
        "code": "assert 1 == 2, 'galat'\nprint('done')\n",
        "language": "python", "stdin": ""}).json()
    assert len(body["levels"]) == 2
    normal, dash_o = body["levels"]
    assert normal["level"] == "normal"
    assert normal["error"] and normal["stdout"] == ""
    assert dash_o["error"] is None
    assert dash_o["stdout"] == "done\n"  # assert stripped by -O
    assert dash_o["instructions"] < normal["instructions"]
    assert dash_o["binary_bytes"] < normal["binary_bytes"]


@needs_node
def test_optimize_javascript_single_honest_level(engine_client):
    body = engine_client.post("/api/engine/optimize", json={
        "code": "console.log(6 * 7);", "language": "javascript",
        "stdin": ""}).json()
    assert len(body["levels"]) == 1
    assert body["levels"][0]["stdout"] == "42\n"
    assert "JIT" in body["levels"][0]["level"]


@needs_gcc
def test_sanitize_catches_heap_overflow(engine_client):
    code = ("#include <stdlib.h>\n"
            "#include <string.h>\n"
            "int main() {\n"
            "    char *p = malloc(4);\n"
            "    strcpy(p, \"hello world overflow\");\n"
            "    return p[0];\n"
            "}\n")
    body = engine_client.post("/api/engine/sanitize", json={
        "code": code, "language": "c", "stdin": ""}).json()
    assert body["clean"] is False
    kinds = {(f["kind"], f["line"]) for f in body["findings"]}
    assert ("heap-buffer-overflow", 5) in kinds


@needs_gcc
def test_sanitize_catches_leak(engine_client):
    code = ("#include <stdlib.h>\n"
            "int main() {\n"
            "    char *p = malloc(100);\n"
            "    p[0] = 1;\n"
            "    return 0;\n"
            "}\n")
    body = engine_client.post("/api/engine/sanitize", json={
        "code": code, "language": "c", "stdin": ""}).json()
    assert body["clean"] is False
    kinds = {(f["kind"], f["line"]) for f in body["findings"]}
    assert ("memory-leak", 3) in kinds


@needs_gcc
def test_sanitize_catches_undefined_behavior(engine_client):
    code = ("int main() {\n"
            "    int x = 2147483647;\n"
            "    return x + 1;\n"
            "}\n")
    body = engine_client.post("/api/engine/sanitize", json={
        "code": code, "language": "c", "stdin": ""}).json()
    assert body["clean"] is False
    assert any(f["kind"] == "undefined-behavior" and f["line"] == 3
               for f in body["findings"])


@needs_gcc
def test_sanitize_clean_c_code(engine_client):
    code = ("#include <stdio.h>\n"
            "#include <stdlib.h>\n"
            "int main() {\n"
            "    char *p = malloc(8);\n"
            "    p[0] = 'x';\n"
            "    printf(\"ok\\n\");\n"
            "    free(p);\n"
            "    return 0;\n"
            "}\n")
    body = engine_client.post("/api/engine/sanitize", json={
        "code": code, "language": "c", "stdin": ""}).json()
    assert body["clean"] is True
    assert body["findings"] == []
    assert body["exit_code"] == 0
    assert body["stdout"] == "ok\n"


def test_sanitize_python_warning_and_clean(engine_client):
    body = engine_client.post("/api/engine/sanitize", json={
        "code": "import warnings\nwarnings.warn('dhyan do')\nprint('hi')\n",
        "language": "python", "stdin": ""}).json()
    assert body["clean"] is False
    assert any(f["kind"] == "UserWarning" and f["line"] == 2
               for f in body["findings"])
    assert "tracemalloc" in body["note"]

    body = engine_client.post("/api/engine/sanitize", json={
        "code": "print('hi')\n", "language": "python",
        "stdin": ""}).json()
    assert body["clean"] is True
    assert body["findings"] == []
    assert body["exit_code"] == 0


def test_profile_python_coverage_and_top_functions(engine_client):
    code = ("def add(a, b):\n"
            "    return a + b\n"
            "\n"
            "total = 0\n"
            "for i in range(3):\n"
            "    total += add(i, 1)\n"
            "print(total)\n")
    body = engine_client.post("/api/engine/profile", json={
        "code": code, "language": "python", "stdin": ""}).json()
    assert body["error"] is None
    assert body["stdout"] == "6\n"
    hits = {entry["line"]: entry["hits"] for entry in body["coverage"]}
    assert hits[2] == 3   # return a + b, once per call
    assert hits[5] == 4   # for line: 3 iterations + final check
    assert hits[6] == 3
    assert body["coverage_pct"] == 100.0
    assert body["covered_lines"] == body["executable_lines"]
    add_fn = next(f for f in body["top_functions"] if f["name"] == "add")
    assert add_fn["calls"] == 3
    assert add_fn["total_ms"] >= add_fn["self_ms"] >= 0


@needs_gcc
def test_profile_c_gcov_coverage(engine_client):
    code = ("#include <stdio.h>\n"
            "int main() {\n"
            "    int s = 0;\n"
            "    for (int i = 0; i < 3; i++) {\n"
            "        s += i;\n"
            "    }\n"
            "    if (s > 100) {\n"
            "        printf(\"bada\\n\");\n"
            "    }\n"
            "    printf(\"%d\\n\", s);\n"
            "    return 0;\n"
            "}\n")
    body = engine_client.post("/api/engine/profile", json={
        "code": code, "language": "c", "stdin": ""}).json()
    assert body["error"] is None
    assert body["stdout"] == "3\n"
    hits = {entry["line"]: entry["hits"] for entry in body["coverage"]}
    assert hits[5] == 3   # loop body
    assert hits[8] == 0   # never-taken branch
    assert body["executable_lines"] == 8
    assert body["covered_lines"] == 7
    assert body["coverage_pct"] == 87.5
    assert body["top_functions"] == []  # honest: no gprof


@needs_clang
def test_wasm_c_exports(engine_client):
    body = engine_client.post("/api/engine/wasm", json={
        "code": "int add(int a, int b) { return a + b; }\n"
                "int mul(int a, int b) { return a * b; }\n",
        "language": "c"}).json()
    assert body["available"] is True
    assert body["error"] is None
    assert body["wasm_bytes"] > 0
    assert "add" in body["exports"]
    assert "mul" in body["exports"]
    raw = base64.b64decode(body["wasm_base64"])
    assert raw[:4] == b"\x00asm"
    assert len(raw) == body["wasm_bytes"]


@needs_clang
def test_wasm_cpp_extern_c(engine_client):
    body = engine_client.post("/api/engine/wasm", json={
        "code": 'extern "C" int add(int a, int b) { return a + b; }\n',
        "language": "cpp"}).json()
    assert body["available"] is True
    assert "add" in body["exports"]


def test_wasm_python_honest_unavailable(engine_client):
    body = engine_client.post("/api/engine/wasm", json={
        "code": "print(1)", "language": "python"}).json()
    assert body["available"] is False
    assert body["wasm_base64"] is None
    assert body["wasm_bytes"] == 0
    assert body["exports"] == []


@needs_gcc
def test_compile_cache_second_run_hits(engine_client):
    # Unique code => guaranteed miss first, hit second.
    code = (f"// {uuid.uuid4().hex}\n"
            "#include <stdio.h>\n"
            "int main() { printf(\"cache\\n\"); return 0; }\n")
    before = judge.cache_stats()
    first = judge.run_custom("c", code, "")
    second = judge.run_custom("c", code, "")
    after = judge.cache_stats()
    assert first.status == second.status == "ok"
    assert first.stdout == second.stdout == "cache\n"
    assert first.cache_hit is False
    assert second.cache_hit is True
    assert after["misses"] == before["misses"] + 1
    assert after["hits"] == before["hits"] + 1
    assert after["entries"] >= 1
    assert after["bytes"] > 0
    assert after["max_entries"] == 64

    # The HTTP custom-run surface exposes cache_hit too.
    body = engine_client.post("/api/custom", json={
        "language": "c", "code": code, "stdin": ""}).json()
    assert body["cache_hit"] is True


def test_engine_status_shape_student(engine_client):
    body = engine_client.get("/api/engine/status").json()
    sandbox = body["sandbox"]
    assert sandbox["mode"] in ("subprocess", "docker")
    assert sandbox["network_blocked"] is (sandbox["mode"] == "docker")
    assert sandbox["env_scrubbed"] is True
    assert sandbox["process_group_kill"] is True
    rlimits = sandbox["rlimits"]
    assert rlimits["cpu_s"] > 0
    assert rlimits["memory_mb"]["python"] == 512
    assert rlimits["output_cap_bytes"] == 64 * 1024
    assert rlimits["file_size_mb"] == 16
    assert rlimits["nproc"] == 1024
    cache = body["cache"]
    assert set(cache) == {"hits", "misses", "entries", "bytes",
                          "max_entries"}
    assert cache["max_entries"] == 64
    limits = body["limits"]
    assert limits["time_limit_s"] > 0
    assert limits["compile_timeout_s"] == 15.0
    assert limits["output_cap_bytes"] == 64 * 1024
    assert limits["code_cap_bytes"] == 100 * 1024
    keys = [t["key"] for t in body["toolchains"]]
    for key in ("python", "javascript", "cpp", "c", "java", "clang"):
        assert key in keys
    assert body["admin"] is None


def test_engine_status_admin_queue(admin_client):
    body = admin_client.get("/api/engine/status").json()
    admin = body["admin"]
    assert admin is not None
    queue = admin["queue"]
    assert queue["rate_limit_per_minute"] == 30
    assert queue["max_concurrent_per_user"] == 2
    assert queue["active_buckets"] >= 0
    assert queue["active_executions"] >= 0
    assert admin["cache"]["max_entries"] == 64
