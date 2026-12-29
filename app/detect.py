"""Automatic programming-language detection for CodeArena.

The student can paste code in any supported language; the platform works
out which language it is instead of forcing a manual selection first.

Detection is a transparent heuristic scorer: every language accumulates
points from weighted pattern matches (includes, keywords, syntax shapes),
negative patterns subtract points, and the winner's share of the total
positive score becomes the confidence. This is deliberately explainable —
the API returns the per-language scores and the signals that fired, which
is exactly what you want to show in an interview/demo.

Supported: python, javascript, java, cpp, c.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

LABELS = {
    "python": "Python 3",
    "javascript": "JavaScript (Node)",
    "java": "Java",
    "cpp": "C++17",
    "c": "C11",
}

# (regex, weight, human-readable signal name)
_RULES: dict[str, list[tuple[str, float, str]]] = {
    "python": [
        (r"^\s*def\s+\w+\s*\(", 6, "def function definition"),
        (r"^\s*import\s+(sys|os|math|collections|itertools|heapq|re)\b", 5, "python import"),
        (r"^\s*from\s+[\w.]+\s+import\s+", 5, "from-import"),
        (r"\bprint\s*\(", 3, "print() call"),
        (r"\binput\s*\(", 3, "input() call"),
        (r"if\s+__name__\s*==\s*['\"]__main__['\"]", 8, "__main__ guard"),
        (r"^\s*class\s+\w+(\s*\([^)]*\))?\s*:\s*$", 5, "class with colon"),
        (r"\b(self|None|True|False|elif|lambda)\b", 3, "python keyword"),
        (r"^\s*(for|while|if|elif|else|try|except|with)\b.*:\s*$", 3, "colon block header"),
        (r"\bsys\.stdin\b", 6, "sys.stdin"),
        (r"\blen\s*\(|\brange\s*\(|\bmap\s*\(|\blist\s*\(", 2, "python builtin"),
        (r"#.*$", 0.5, "hash comment"),
        # negative signals
        (r"#include\s*<", -10, "C/C++ include"),
        (r"\bconsole\.log\s*\(", -8, "console.log"),
        (r"\bpublic\s+(static\s+)?(class|void)\b", -10, "java declaration"),
        (r";\s*$", -0.4, "semicolon line ending"),
        (r"\{\s*$", -0.6, "brace block opening"),
    ],
    "javascript": [
        (r"\bconsole\.log\s*\(", 8, "console.log"),
        (r"\b(const|let|var)\s+\w+\s*=", 5, "const/let declaration"),
        (r"\bfunction\s+\w*\s*\(", 5, "function declaration"),
        (r"=>", 4, "arrow function"),
        (r"\brequire\s*\(\s*['\"]", 6, "require()"),
        (r"\bprocess\.(stdin|stdout|argv)\b", 7, "process stdio"),
        (r"\bfs\.readFileSync\s*\(", 7, "fs.readFileSync"),
        (r"^\s*import\s+.*\s+from\s+['\"]", 5, "ES module import"),
        (r"\bmodule\.exports\b", 6, "module.exports"),
        (r"\b(Math|JSON|Array|Object|String|Number)\.", 2, "JS builtin object"),
        (r"===|!==", 3, "strict equality"),
        (r"\bundefined\b|\bnull\b", 1.5, "JS literal"),
        (r"#include\s*<", -10, "C/C++ include"),
        (r"^\s*def\s+\w+\s*\(", -8, "python def"),
        (r"\bpublic\s+static\s+void\s+main\b", -10, "java main"),
        (r"\bstd::", -8, "std:: namespace"),
        (r"\bprintf\s*\(", -5, "printf"),
    ],
    "java": [
        (r"\bpublic\s+class\s+\w+", 9, "public class"),
        (r"\bpublic\s+static\s+void\s+main\s*\(\s*String", 10, "java main method"),
        (r"^\s*import\s+java\.", 9, "java.* import"),
        (r"\bSystem\.(out|in)\b", 8, "System.out/in"),
        (r"\bScanner\s+\w+\s*=\s*new\s+Scanner\b", 8, "Scanner"),
        (r"\bnew\s+(ArrayList|HashMap|HashSet|StringBuilder|BufferedReader)\b", 6, "java collection"),
        (r"\b(String|int|long|double|boolean|char)\[\]\s+\w+", 4, "java array declaration"),
        (r"\bthrows\s+\w+", 4, "throws clause"),
        (r"\b(private|protected|public)\s+(static\s+)?(final\s+)?[\w<>\[\]]+\s+\w+\s*\(", 4, "java method"),
        (r"#include\s*<", -10, "C/C++ include"),
        (r"\bconsole\.log\s*\(", -8, "console.log"),
        (r"^\s*def\s+\w+\s*\(", -8, "python def"),
        (r"\bstd::", -8, "std:: namespace"),
        (r"\bprintf\s*\(", -5, "printf"),
    ],
    "cpp": [
        (r"#include\s*<\s*bits/stdc\+\+\.h\s*>", 10, "bits/stdc++.h"),
        (r"#include\s*<\s*(iostream|vector|string|algorithm|map|set|queue|stack|unordered_map)\s*>", 8, "C++ header"),
        (r"\bstd::", 7, "std:: namespace"),
        (r"\busing\s+namespace\s+std\s*;", 9, "using namespace std"),
        (r"\b(cin|cout|cerr)\s*(>>|<<)", 8, "cin/cout stream"),
        (r"\bvector\s*<", 6, "std::vector"),
        (r"\btemplate\s*<", 5, "template"),
        (r"\bclass\s+\w+\s*(\{|:\s*public)", 4, "C++ class"),
        (r"\bauto\s+\w+\s*=", 3, "auto variable"),
        (r"\bnullptr\b", 5, "nullptr"),
        (r"\bprintf\s*\(", -2, "printf (more C-like)"),
        (r"#include\s*<\s*(stdio|stdlib|string)\.h\s*>", -4, "C header"),
        (r"\bconsole\.log\s*\(", -8, "console.log"),
        (r"\bpublic\s+class\b", -9, "java class"),
        (r"^\s*def\s+\w+\s*\(", -8, "python def"),
    ],
    "c": [
        (r"#include\s*<\s*(stdio|stdlib|string|math|ctype)\.h\s*>", 9, "C header"),
        (r"\bprintf\s*\(", 7, "printf"),
        (r"\bscanf\s*\(", 8, "scanf"),
        (r"\b(malloc|calloc|realloc|free)\s*\(", 6, "manual memory"),
        (r"\bint\s+main\s*\(\s*(void)?\s*\)", 5, "C main"),
        (r"\bstruct\s+\w+\s*\{", 4, "struct"),
        (r"\b(char|int|float|double|long)\s+\*?\w+\s*(\[[^\]]*\])?\s*;", 3, "C declaration"),
        (r"\bNULL\b", 3, "NULL"),
        (r"#include\s*<\s*bits/stdc\+\+\.h\s*>", -10, "bits header"),
        (r"\bstd::|using\s+namespace\s+std", -10, "C++ namespace"),
        (r"\b(cin|cout)\s*(>>|<<)", -10, "C++ streams"),
        (r"\bclass\s+\w+", -6, "class keyword"),
        (r"\bconsole\.log\s*\(", -8, "console.log"),
        (r"\bpublic\s+class\b", -9, "java class"),
        (r"^\s*def\s+\w+\s*\(", -8, "python def"),
    ],
}

_COMPILED: dict[str, list[tuple[re.Pattern, float, str]]] = {
    lang: [(re.compile(pat, re.MULTILINE), w, name) for pat, w, name in rules]
    for lang, rules in _RULES.items()
}


@dataclass
class Detection:
    language: str | None          # winning key, None when too ambiguous/empty
    label: str | None
    confidence: float              # 0..1
    scores: dict[str, float] = field(default_factory=dict)
    signals: list[str] = field(default_factory=list)  # why the winner won
    ambiguous: bool = False

    def as_dict(self) -> dict:
        return {
            "language": self.language,
            "label": self.label,
            "confidence": round(self.confidence, 3),
            "scores": {k: round(v, 2) for k, v in self.scores.items()},
            "signals": self.signals,
            "ambiguous": self.ambiguous,
        }


def detect_language(code: str) -> Detection:
    """Score `code` against every supported language and pick a winner.

    Returns language=None (ambiguous=True) for empty/trivial snippets where
    no language earns a meaningful score — callers then keep the user's
    manual selection instead of guessing wrong.
    """
    code = code or ""
    stripped = code.strip()
    scores: dict[str, float] = {}
    fired: dict[str, list[str]] = {}
    for lang, rules in _COMPILED.items():
        total = 0.0
        names: list[str] = []
        for pattern, weight, name in rules:
            hits = len(pattern.findall(code))
            if hits:
                # Diminishing returns: repeated print() shouldn't drown
                # a single decisive signal like #include <bits/...>.
                total += weight * (1 + 0.25 * min(hits - 1, 4))
                if weight > 0:
                    names.append(name)
        scores[lang] = round(total, 2)
        fired[lang] = names

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    best_lang, best_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0

    if not stripped or best_score < 3:
        return Detection(None, None, 0.0, scores, [], ambiguous=True)

    positive_total = sum(max(s, 0.0) for s in scores.values()) or 1.0
    share = max(best_score, 0.0) / positive_total
    margin = (best_score - max(second_score, 0.0)) / max(best_score, 1.0)
    confidence = round(min(0.99, 0.55 * share + 0.45 * max(margin, 0.0) + 0.15), 3)
    ambiguous = confidence < 0.45
    return Detection(
        language=None if ambiguous else best_lang,
        label=None if ambiguous else LABELS[best_lang],
        confidence=confidence,
        scores=scores,
        signals=fired[best_lang][:6],
        ambiguous=ambiguous,
    )
