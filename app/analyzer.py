"""Static code analyzer for CodeArena v6 (practice help only).

``analyze(code, language)`` estimates time/space complexity and gives
code-quality suggestions WITHOUT running the code.

* Python is analysed properly with :mod:`ast`: effective loop-nesting
  depth (constant-bounded loops do not count), recursion shape
  (branching vs halving vs memoised), sorting / binary-search /
  two-pointer / stack / queue / DP patterns, data structures used,
  and quality checks (unused variables, magic numbers, long
  functions, deep nesting, bare ``except``, naming, mutable defaults,
  ``eval``...).
* Other languages get an honest heuristic estimate from brace/loop
  nesting, recursion and sort detection, labelled as an estimate with
  low confidence.

Complexity is always an *estimate* — static analysis cannot know the
input distribution — so the result carries ``reasoning`` lines the
student can sanity-check, plus ``confidence``.
"""

from __future__ import annotations

import ast
import re
from typing import Any

_ALIASES = {
    "py": "python", "python3": "python", "python": "python",
    "js": "javascript", "node": "javascript", "javascript": "javascript",
    "c++": "cpp", "cpp": "cpp", "cxx": "cpp",
    "c": "c", "java": "java",
}

# Rank lets us pick the dominant term when several patterns coexist.
_RANK = {
    "O(1)": 0, "O(log n)": 1, "O(n)": 2, "O(n log n)": 3,
    "O(n^2)": 4, "O(n^2 log n)": 4.5, "O(n^3)": 5, "O(2^n)": 7,
}


def _rank(label: str) -> float:
    if label in _RANK:
        return _RANK[label]
    match = re.fullmatch(r"O\(n\^(\d+)\)", label)
    if match:
        return 2 + int(match.group(1))  # n^2 -> 4, n^3 -> 5, n^4 -> 6
    return 2


def _loop_label(depth: int) -> str:
    if depth <= 0:
        return "O(1)"
    if depth == 1:
        return "O(n)"
    return f"O(n^{depth})"


def normalize_language(language: str | None, code: str = "") -> str:
    lang = (language or "auto").strip().lower()
    if lang in _ALIASES:
        return _ALIASES[lang]
    if lang == "auto":
        from . import detect as detect_mod
        detection = detect_mod.detect_language(code)
        if detection.language in _ALIASES:
            return _ALIASES[detection.language]
        return "python"
    return lang


def analyze(code: str, language: str = "auto") -> dict[str, Any]:
    lang = normalize_language(language, code)
    if lang == "python":
        return _analyze_python(code)
    return _analyze_heuristic(code, lang)


# --------------------------------------------------------------------------
# Python (AST)
# --------------------------------------------------------------------------

def _is_constant(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant)


def _loop_is_constant_bounded(node: ast.For) -> bool:
    """for i in range(10) / for x in [1,2,3] / for c in 'abc' — the
    trip count does not grow with the input size."""
    it = node.iter
    if isinstance(it, (ast.List, ast.Tuple, ast.Set)):
        return all(_is_constant(elt) for elt in it.elts)
    if isinstance(it, ast.Constant) and isinstance(it.value, (str, bytes)):
        return True
    if isinstance(it, ast.Call) and isinstance(it.func, ast.Name) \
            and it.func.id == "range":
        return bool(it.args) and all(_is_constant(a) for a in it.args)
    return False


def _is_binary_search_loop(node: ast.While) -> bool:
    """while lo <= hi: mid = (lo + hi) // 2 ... — halving search."""
    for child in ast.walk(node):
        if isinstance(child, ast.BinOp) and isinstance(
                child.op, (ast.FloorDiv, ast.Div, ast.RShift)):
            right = child.right
            if isinstance(right, ast.Constant) and right.value in (1, 2):
                left_names = {n.id for n in ast.walk(child.left)
                              if isinstance(n, ast.Name)}
                if len(left_names) >= 2 or "mid" in str(
                        getattr(child, "_mid_hint", "")):
                    return True
                # (lo + hi) // 2 shape: left is an Add of two names.
                if isinstance(child.left, ast.BinOp) and isinstance(
                        child.left.op, ast.Add):
                    return True
    return False


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _arg_halves(call: ast.Call) -> bool:
    for arg in list(call.args) + [kw.value for kw in call.keywords]:
        for child in ast.walk(arg):
            if isinstance(child, ast.BinOp) and isinstance(
                    child.op, (ast.FloorDiv, ast.Div, ast.RShift)) \
                    and isinstance(child.right, ast.Constant) \
                    and child.right.value in (1, 2):
                return True
            if isinstance(child, ast.Name) and child.id in (
                    "mid", "middle", "pivot"):
                return True
    return False


class _PythonWalk(ast.NodeVisitor):
    def __init__(self) -> None:
        self.max_loop_depth = 0
        self.loop_count = 0
        self.max_block_depth = 0
        self.sort_in_loop_depth: int | None = None
        self.has_sort = False
        self.has_binary_search = False
        self.has_linear_builtin = False
        self.data_structures: set[str] = set()
        self.patterns: set[str] = set()
        self.functions: dict[str, ast.FunctionDef] = {}
        self.recursive: dict[str, list[ast.Call]] = {}
        self.memoised: set[str] = set()
        self.builds_collection_in_loop = False
        self.builds_2d = False
        self._loop_depth = 0
        self._block_depth = 0
        self._append_targets: set[str] = set()
        self._pop_targets: set[str] = set()
        self._popleft = False
        self._names: set[str] = set()

    # -- helpers ------------------------------------------------------
    def _enter_loop(self, node: ast.AST, counted: bool) -> None:
        self.loop_count += 1
        if counted:
            self._loop_depth += 1
            self.max_loop_depth = max(self.max_loop_depth, self._loop_depth)
        self.generic_visit(node)
        if counted:
            self._loop_depth -= 1

    def _enter_block(self, node: ast.AST) -> None:
        self._block_depth += 1
        self.max_block_depth = max(self.max_block_depth, self._block_depth)
        self.generic_visit(node)
        self._block_depth -= 1

    # -- visitors -----------------------------------------------------
    def visit_For(self, node: ast.For) -> None:
        self._block_depth += 1
        self.max_block_depth = max(self.max_block_depth, self._block_depth)
        self._enter_loop(node, not _loop_is_constant_bounded(node))
        self._block_depth -= 1

    visit_AsyncFor = visit_For

    def visit_While(self, node: ast.While) -> None:
        self._block_depth += 1
        self.max_block_depth = max(self.max_block_depth, self._block_depth)
        if _is_binary_search_loop(node):
            self.has_binary_search = True
            self.patterns.add("binary search")
            self.loop_count += 1
            self.generic_visit(node)
        else:
            self._enter_loop(node, True)
        self._block_depth -= 1

    def _visit_comprehension(self, node: ast.AST) -> None:
        generators = getattr(node, "generators", [])
        counted = sum(1 for g in generators
                      if not (isinstance(g.iter, ast.Call)
                              and _call_name(g.iter) == "range"
                              and g.iter.args
                              and all(_is_constant(a) for a in g.iter.args)))
        self.loop_count += len(generators)
        if counted:
            self._loop_depth += counted
            self.max_loop_depth = max(self.max_loop_depth, self._loop_depth)
            if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp)):
                self.builds_collection_in_loop = True
                if isinstance(getattr(node, "elt", None),
                              (ast.ListComp, ast.List)):
                    self.builds_2d = True
        self.generic_visit(node)
        if counted:
            self._loop_depth -= counted

    visit_ListComp = _visit_comprehension
    visit_SetComp = _visit_comprehension
    visit_DictComp = _visit_comprehension
    visit_GeneratorExp = _visit_comprehension

    def visit_If(self, node: ast.If) -> None:
        self._enter_block(node)

    def visit_Try(self, node: ast.Try) -> None:
        self._enter_block(node)

    visit_TryStar = visit_Try

    def visit_With(self, node: ast.With) -> None:
        self._enter_block(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.functions[node.name] = node
        for deco in node.decorator_list:
            name = _call_name(deco) if isinstance(deco, ast.Call) else (
                deco.id if isinstance(deco, ast.Name) else
                deco.attr if isinstance(deco, ast.Attribute) else "")
            if name in ("lru_cache", "cache", "memoize"):
                self.memoised.add(node.name)
                self.patterns.add("memoization")
        self.generic_visit(node)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node: ast.Call) -> None:
        name = _call_name(node)
        if name in ("sort", "sorted"):
            self.has_sort = True
            self.patterns.add("sorting")
            if self._loop_depth > 0 and self.sort_in_loop_depth is None:
                self.sort_in_loop_depth = self._loop_depth
        if name in ("bisect", "bisect_left", "bisect_right"):
            self.has_binary_search = True
            self.patterns.add("binary search")
        if name in ("sum", "min", "max", "any", "all", "count", "index",
                    "join") and node.args and not _is_constant(node.args[0]):
            # A single linear scan hidden inside a builtin.
            if self._loop_depth == 0:
                self.has_linear_builtin = True
        if name == "append" and isinstance(node.func, ast.Attribute) \
                and isinstance(node.func.value, ast.Name):
            self._append_targets.add(node.func.value.id)
            if self._loop_depth > 0:
                self.builds_collection_in_loop = True
                if node.args and isinstance(node.args[0],
                                            (ast.List, ast.ListComp)):
                    self.builds_2d = True
        if name == "pop" and isinstance(node.func, ast.Attribute) \
                and isinstance(node.func.value, ast.Name):
            self._pop_targets.add(node.func.value.id)
        if name == "popleft":
            self._popleft = True
            self.patterns.add("queue / BFS")
            self.data_structures.add("queue (deque)")
        if name == "deque":
            self.data_structures.add("queue (deque)")
        if name in ("heappush", "heappop", "heapify"):
            self.data_structures.add("heap")
            self.patterns.add("heap")
        if name == "Counter":
            self.data_structures.add("Counter (hash map)")
        if name == "defaultdict":
            self.data_structures.add("defaultdict (hash map)")
        if name in ("list", "dict", "set", "tuple"):
            self.data_structures.add(name)
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        self._names.add(node.id)
        if node.id in ("dp", "memo", "cache_table"):
            self.patterns.add("dynamic programming")
        if node.id.startswith("prefix"):
            self.patterns.add("prefix sum")
        if node.id in ("window", "window_sum"):
            self.patterns.add("sliding window")
        self.generic_visit(node)

    def visit_List(self, node: ast.List) -> None:
        self.data_structures.add("list")
        self.generic_visit(node)

    def visit_Dict(self, node: ast.Dict) -> None:
        self.data_structures.add("dict (hash map)")
        self.generic_visit(node)

    def visit_Set(self, node: ast.Set) -> None:
        self.data_structures.add("set")
        self.generic_visit(node)

    def visit_Tuple(self, node: ast.Tuple) -> None:
        self.data_structures.add("tuple")
        self.generic_visit(node)

    def finish(self) -> None:
        # Recursion: self-calls inside each defined function.
        for fname, fnode in self.functions.items():
            calls = [n for n in ast.walk(fnode)
                     if isinstance(n, ast.Call)
                     and isinstance(n.func, ast.Name)
                     and n.func.id == fname]
            # Nested function definitions with the same name would
            # double-count; acceptable for an estimate.
            if calls:
                self.recursive[fname] = calls
                self.patterns.add("recursion")
        if self._append_targets & self._pop_targets:
            self.patterns.add("stack")
            self.data_structures.add("stack (list)")
        if self.max_loop_depth >= 2:
            self.patterns.add("nested loops")
        if {"left", "right"} <= self._names or {"lo", "hi"} <= self._names \
                or {"low", "high"} <= self._names:
            if not self.has_binary_search:
                self.patterns.add("two pointers")
        if "visited" in self._names:
            self.patterns.add("graph traversal (visited set)")
            self.data_structures.add("set")


def _quality_python(tree: ast.Module, code: str,
                    walk: _PythonWalk) -> tuple[int, list[str]]:
    score = 100
    suggestions: list[str] = []

    def deduct(points: int, message: str) -> None:
        nonlocal score
        score -= points
        if message not in suggestions:
            suggestions.append(message)

    # Bare except / eval / star import / global / mutable default / == None
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            deduct(10, "Bare 'except:' catches everything including "
                       "KeyboardInterrupt — catch the specific exception "
                       "you expect (e.g. 'except ValueError:').")
        elif isinstance(node, ast.Call) and _call_name(node) in (
                "eval", "exec"):
            deduct(15, "Avoid eval()/exec() on input — it is unsafe and "
                       "usually replaceable with int()/split() parsing.")
        elif isinstance(node, ast.ImportFrom) and any(
                a.name == "*" for a in node.names):
            deduct(5, "Star imports ('from x import *') hide where names "
                      "come from — import names explicitly.")
        elif isinstance(node, ast.Global):
            deduct(5, "Using 'global' makes state hard to follow — pass "
                      "values as parameters and return results instead.")
        elif isinstance(node, ast.Compare) and any(
                isinstance(op, (ast.Eq, ast.NotEq)) for op in node.ops) \
                and any(isinstance(c, ast.Constant) and c.value is None
                        for c in [node.left, *node.comparators]):
            deduct(5, "Compare with None using 'is None' / 'is not None', "
                      "not '== None'.")

    for fname, fnode in walk.functions.items():
        length = (fnode.end_lineno or fnode.lineno) - fnode.lineno + 1
        if length > 50:
            deduct(10, f"Function '{fname}' is {length} lines — split it "
                       "into smaller helper functions.")
        elif length > 30:
            deduct(5, f"Function '{fname}' is {length} lines — consider "
                      "splitting it into smaller helpers.")
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", fname):
            deduct(3, f"Function name '{fname}' should be snake_case "
                      "(e.g. 'two_sum').")
        for default in list(fnode.args.defaults) + [
                d for d in fnode.args.kw_defaults if d is not None]:
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                deduct(10, f"Mutable default argument in '{fname}' is "
                           "shared between calls — use None and create "
                           "the collection inside the function.")

    if walk.max_block_depth > 3:
        deduct(min(16, (walk.max_block_depth - 3) * 8),
               f"Nesting is {walk.max_block_depth} levels deep — extract "
               "the inner block into a helper or use early 'continue' / "
               "'return' to flatten it.")

    # Unused variables (assigned but never loaded).
    assigned: set[str] = set()
    loaded: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Store):
                assigned.add(node.id)
            elif isinstance(node.ctx, ast.Load):
                loaded.add(node.id)
        elif isinstance(node, ast.arg):
            assigned.add(node.arg)
    unused = sorted(n for n in assigned - loaded
                    if not n.startswith("_") and n not in walk.functions)
    if unused:
        deduct(min(15, 5 * len(unused)),
               "Unused variable(s): " + ", ".join(unused[:6]) +
               " — remove them or check for a typo in the name you "
               "actually use.")

    # Magic numbers (outside -1/0/1/2).
    magic = [n.value for n in ast.walk(tree)
             if isinstance(n, ast.Constant)
             and isinstance(n.value, (int, float))
             and not isinstance(n.value, bool)
             and n.value not in (-1, 0, 1, 2)]
    if len(magic) > 2:
        deduct(min(10, 2 * len(magic)),
               f"{len(magic)} magic numbers in the code — give important "
               "constants a name (e.g. MOD = 10**9 + 7) so the intent "
               "is clear.")

    # Confusing single-letter names l / O / I.
    confusing = sorted({n.id for n in ast.walk(tree)
                        if isinstance(n, ast.Name)
                        and n.id in ("l", "O", "I")})
    if confusing:
        deduct(3, "Variable name(s) " + ", ".join(confusing) +
               " look like digits in many fonts — rename them.")

    lines = [ln for ln in code.splitlines() if ln.strip()]
    if not walk.functions and len(lines) > 60:
        deduct(5, "Long script with no functions — breaking the logic "
                  "into named functions makes it easier to test and reuse.")

    # String concatenation inside a loop.
    for node in ast.walk(tree):
        if isinstance(node, (ast.For, ast.While)):
            for child in ast.walk(node):
                if isinstance(child, ast.AugAssign) and isinstance(
                        child.op, ast.Add) and isinstance(
                        child.value, (ast.Constant, ast.JoinedStr)):
                    deduct(5, "Building a string with '+=' inside a loop "
                              "copies it every time — collect pieces in a "
                              "list and ''.join() them at the end.")
                    break

    return max(0, min(100, score)), suggestions


def _analyze_python(code: str) -> dict[str, Any]:
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return {
            "language": "python",
            "estimated": True,
            "confidence": "low",
            "time_complexity": "unknown",
            "space_complexity": "unknown",
            "reasoning": ["Code does not parse, so complexity cannot be "
                          "estimated yet."],
            "loop_nesting_depth": 0,
            "recursion": False,
            "recursive_functions": [],
            "patterns": [],
            "data_structures": [],
            "quality_score": 0,
            "suggestions": [
                f"Fix the syntax error first"
                + (f" (line {exc.lineno})" if exc.lineno else "")
                + f": {exc.msg}."],
            "syntax_error": {"message": exc.msg, "line": exc.lineno},
            "metrics": {"lines": len(code.splitlines()), "functions": 0,
                        "max_nesting_depth": 0},
        }

    walk = _PythonWalk()
    walk.visit(tree)
    walk.finish()

    reasoning: list[str] = []
    candidates: list[str] = []

    if walk.max_loop_depth:
        label = _loop_label(walk.max_loop_depth)
        candidates.append(label)
        reasoning.append(
            f"Deepest loop nesting is {walk.max_loop_depth} level(s) "
            f"over input-sized data → {label}.")
    if walk.has_sort:
        if walk.sort_in_loop_depth:
            candidates.append("O(n^2 log n)")
            reasoning.append(
                "Sorting inside a loop repeats an O(n log n) sort for "
                "every element → O(n^2 log n). Move the sort outside "
                "the loop if you can.")
        else:
            candidates.append("O(n log n)")
            reasoning.append(
                "Built-in sort (sorted()/.sort()) costs O(n log n).")
    if walk.has_binary_search:
        candidates.append("O(log n)")
        reasoning.append(
            "Binary-search halving pattern detected → O(log n) steps.")
    if walk.has_linear_builtin and not walk.max_loop_depth:
        candidates.append("O(n)")
        reasoning.append(
            "A linear-scan builtin (sum/min/max/count/join…) walks the "
            "whole input once → O(n).")

    recursion_space = "O(1)"
    for fname, calls in walk.recursive.items():
        halving = any(_arg_halves(c) for c in calls)
        if fname in walk.memoised:
            candidates.append("O(n)")
            recursion_space = "O(n)"
            reasoning.append(
                f"'{fname}' is recursive but memoised, so each distinct "
                "state is computed once → about O(n) states.")
        elif len(calls) >= 2 and halving:
            label = "O(n log n)" if (walk.max_loop_depth
                                     or walk.builds_collection_in_loop) \
                else "O(n)"
            candidates.append(label)
            recursion_space = "O(log n)"
            reasoning.append(
                f"'{fname}' splits the problem in half and recurses on "
                f"both halves (divide and conquer) → {label}.")
        elif len(calls) >= 2:
            candidates.append("O(2^n)")
            recursion_space = "O(n)"
            reasoning.append(
                f"'{fname}' calls itself {len(calls)} times per call "
                "without memoisation — the call tree doubles each "
                "level → O(2^n). Memoisation or DP would fix this.")
        elif halving:
            candidates.append("O(log n)")
            recursion_space = "O(log n)"
            reasoning.append(
                f"'{fname}' recurses on half the input each time "
                "→ O(log n) depth.")
        else:
            candidates.append("O(n)")
            recursion_space = "O(n)"
            reasoning.append(
                f"'{fname}' recurses once per element/step → O(n) calls.")

    if not candidates:
        candidates.append("O(1)")
        reasoning.append(
            "No input-sized loops, sorting or recursion found — the work "
            "does not grow with the input → O(1).")

    time_complexity = max(candidates, key=_rank)

    if walk.builds_2d:
        space = "O(n^2)"
        reasoning.append("A 2-D structure sized by the input is built "
                         "→ O(n^2) space.")
    elif walk.builds_collection_in_loop:
        space = "O(n)"
        reasoning.append("A collection grows with the input (append / "
                         "comprehension) → O(n) space.")
    else:
        space = recursion_space
        if recursion_space != "O(1)":
            reasoning.append(
                f"Recursion call stack uses {recursion_space} space.")
        else:
            reasoning.append("Only a fixed number of variables are kept "
                             "→ O(1) extra space.")

    quality, suggestions = _quality_python(tree, code, walk)
    if time_complexity == "O(2^n)":
        suggestions.insert(
            0, "Exponential recursion will TLE on bigger inputs — add "
               "memoisation (@lru_cache) or convert it to a DP loop.")
    elif _rank(time_complexity) >= 4 and "sorting" not in walk.patterns:
        suggestions.insert(
            0, f"{time_complexity} may TLE on large inputs — check if a "
               "hash map, sorting first, or two pointers can remove one "
               "loop level.")

    return {
        "language": "python",
        "estimated": True,
        "confidence": "medium",
        "time_complexity": time_complexity,
        "space_complexity": space,
        "reasoning": reasoning,
        "loop_nesting_depth": walk.max_loop_depth,
        "recursion": bool(walk.recursive),
        "recursive_functions": sorted(walk.recursive),
        "patterns": sorted(walk.patterns),
        "data_structures": sorted(walk.data_structures),
        "quality_score": quality,
        "suggestions": suggestions,
        "syntax_error": None,
        "metrics": {
            "lines": len(code.splitlines()),
            "functions": len(walk.functions),
            "loops": walk.loop_count,
            "max_nesting_depth": walk.max_block_depth,
        },
    }


# --------------------------------------------------------------------------
# Other languages (heuristic)
# --------------------------------------------------------------------------

_DS_KEYWORDS = [
    (r"\bunordered_map\b|\bHashMap\b|\bMap\s*<|\bnew Map\b", "hash map"),
    (r"\bunordered_set\b|\bHashSet\b|\bnew Set\b|\bset\s*<", "set"),
    (r"\bvector\s*<|\bArrayList\b|\bList\s*<", "dynamic array (list)"),
    (r"\bpriority_queue\b|\bPriorityQueue\b", "heap"),
    (r"\bdeque\b|\bArrayDeque\b|\bqueue\s*<|\bQueue\b", "queue"),
    (r"\bstack\s*<|\bStack\b", "stack"),
    (r"\bmap\s*<|\bTreeMap\b", "ordered map"),
    (r"\[\s*\]\s*\[", "2-D array"),
]


def _strip_strings_comments(code: str) -> str:
    code = re.sub(r"/\*.*?\*/", " ", code, flags=re.S)
    code = re.sub(r"//[^\n]*", " ", code)
    code = re.sub(r'"(?:\\.|[^"\\])*"', '""', code)
    code = re.sub(r"'(?:\\.|[^'\\])'", "''", code)
    return code


def _heuristic_loop_depth(clean: str) -> int:
    """Track brace blocks; a '{' right after for/while opens a loop
    block. Single-statement loops without braces are under-counted —
    that is why this is labelled an estimate."""
    stack: list[bool] = []
    pending_loop = False
    max_depth = 0
    for token in re.finditer(r"\b(for|while)\b|[{}]", clean):
        text = token.group(0)
        if text in ("for", "while"):
            pending_loop = True
        elif text == "{":
            stack.append(pending_loop)
            pending_loop = False
            max_depth = max(max_depth, sum(stack))
        else:  # }
            if stack:
                stack.pop()
    return max_depth


def _heuristic_recursion(clean: str, language: str) -> list[str]:
    names: set[str] = set()
    if language == "javascript":
        names.update(re.findall(r"function\s+([A-Za-z_$][\w$]*)\s*\(", clean))
        names.update(re.findall(
            r"(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
            r"(?:function|\([^)]*\)\s*=>)", clean))
    else:
        # type name(params) {   — excludes control keywords.
        for match in re.finditer(
                r"\b(?:[\w:<>\[\]]+\s+)+([A-Za-z_]\w*)\s*\([^;{}]*\)"
                r"\s*(?:const\s*)?\{", clean):
            if match.group(1) not in ("if", "while", "for", "switch",
                                      "catch", "main"):
                names.add(match.group(1))
    recursive = []
    for name in names:
        calls = len(re.findall(rf"\b{re.escape(name)}\s*\(", clean))
        if calls >= 2:  # definition + at least one call
            recursive.append(name)
    return sorted(recursive)


def _analyze_heuristic(code: str, language: str) -> dict[str, Any]:
    clean = _strip_strings_comments(code)
    reasoning = [
        f"Heuristic estimate for {language}: based on loop/brace "
        "nesting, recursion and sort detection only — treat it as a "
        "rough guide, not a proof."]
    candidates: list[str] = []
    patterns: set[str] = set()

    depth = _heuristic_loop_depth(clean)
    loop_count = len(re.findall(r"\b(for|while)\b", clean))
    if depth:
        candidates.append(_loop_label(depth))
        reasoning.append(
            f"Deepest loop nesting looks like {depth} level(s) "
            f"→ {_loop_label(depth)}.")
        if depth >= 2:
            patterns.add("nested loops")

    has_sort = bool(re.search(
        r"\bstd::sort\b|\bsort\s*\(|\bArrays\.sort\b|"
        r"\bCollections\.sort\b|\.sort\s*\(|\bqsort\s*\(", clean))
    if has_sort:
        candidates.append("O(n log n)")
        patterns.add("sorting")
        reasoning.append("Library sort detected → O(n log n).")

    has_binary = bool(re.search(
        r"\bbinarySearch\b|\bbinary_search\b|"
        r"\(\s*\w+\s*\+\s*\w+\s*\)\s*/\s*2|\bmid\s*=", clean))
    if has_binary:
        candidates.append("O(log n)")
        patterns.add("binary search")
        reasoning.append("Mid-point halving pattern detected "
                         "→ O(log n) for that search.")

    recursive = _heuristic_recursion(clean, language)
    space = "O(1)"
    if recursive:
        patterns.add("recursion")
        space = "O(n)"
        # Branching recursion: a recursive function calling itself
        # 3+ times in total (definition + 2 calls) with no halving.
        branching = any(
            len(re.findall(rf"\b{re.escape(name)}\s*\(", clean)) >= 3
            for name in recursive)
        halving = bool(re.search(r"/\s*2\b|>>\s*1\b", clean))
        if branching and not halving:
            candidates.append("O(2^n)")
            reasoning.append(
                f"Recursive function(s) {', '.join(recursive)} call "
                "themselves more than once — possibly exponential "
                "O(2^n) without memoisation.")
        elif halving:
            candidates.append("O(log n)")
            reasoning.append(
                f"Recursive function(s) {', '.join(recursive)} appear "
                "to halve the input → about O(log n) depth.")
        else:
            candidates.append("O(n)")
            reasoning.append(
                f"Recursive function(s) {', '.join(recursive)} → about "
                "O(n) calls.")
        reasoning.append("Recursion call stack → O(n) space (estimate).")

    data_structures = sorted({label for pattern, label in _DS_KEYWORDS
                              if re.search(pattern, clean)})
    if "2-D array" in data_structures:
        space = "O(n^2)"
        reasoning.append("A 2-D array is allocated → O(n^2) space "
                         "(estimate).")
    elif any(label in data_structures for label in (
            "hash map", "set", "dynamic array (list)")) and space == "O(1)":
        space = "O(n)"
        reasoning.append("A collection sized by the input is used "
                         "→ O(n) space (estimate).")

    if not candidates:
        candidates.append("O(1)")
        reasoning.append("No loops, sorting or recursion detected "
                         "→ O(1) (estimate).")

    # Quality heuristics.
    score = 100
    suggestions: list[str] = []
    magic = [m for m in re.findall(r"\b\d{2,}\b", clean)
             if m not in ("10", "100")]
    if len(magic) > 3:
        score -= min(10, len(magic))
        suggestions.append(
            f"{len(magic)} magic numbers — name important constants "
            "(e.g. const int MOD = 1000000007;).")
    brace_depth = 0
    max_brace = 0
    for ch in clean:
        if ch == "{":
            brace_depth += 1
            max_brace = max(max_brace, brace_depth)
        elif ch == "}":
            brace_depth = max(0, brace_depth - 1)
    if max_brace > 5:
        score -= 10
        suggestions.append(
            f"Brace nesting reaches {max_brace} levels — extract helper "
            "functions or use early returns/continues to flatten it.")
    if re.search(r"\bgoto\b", clean):
        score -= 10
        suggestions.append("Avoid 'goto' — structured loops/returns are "
                           "easier to follow.")
    lines = [ln for ln in code.splitlines() if ln.strip()]
    if len(lines) > 120:
        score -= 5
        suggestions.append("This is a long single block — splitting it "
                           "into named helper functions helps readability.")
    if depth >= 2:
        suggestions.append(
            f"{_loop_label(depth)} from nested loops may TLE on large "
            "inputs — check if a hash map or sorting first removes one "
            "loop level.")

    return {
        "language": language,
        "estimated": True,
        "confidence": "low",
        "time_complexity": max(candidates, key=_rank),
        "space_complexity": space,
        "reasoning": reasoning,
        "loop_nesting_depth": depth,
        "recursion": bool(recursive),
        "recursive_functions": recursive,
        "patterns": sorted(patterns),
        "data_structures": data_structures,
        "quality_score": max(0, min(100, score)),
        "suggestions": suggestions,
        "syntax_error": None,
        "metrics": {"lines": len(code.splitlines()),
                    "functions": len(recursive), "loops": loop_count,
                    "max_nesting_depth": max_brace},
    }
