"""Problem bank for CodeArena.

All problems are original and use a stdin -> stdout contract so every
supported language is judged uniformly. Hidden tests are never exposed
through the API; only visible tests are returned to clients.
"""

from __future__ import annotations

STARTERS = {
    "python": "import sys\n\ndef solve() -> None:\n    data = sys.stdin.read()\n    # TODO: write your solution here\n    print(data.strip())\n\nif __name__ == \"__main__\":\n    solve()\n",
    "javascript": "const fs = require('fs');\n\nfunction solve() {\n  const data = fs.readFileSync(0, 'utf8');\n  // TODO: write your solution here\n  process.stdout.write(data.trim());\n}\n\nsolve();\n",
    "cpp": "#include <bits/stdc++.h>\nusing namespace std;\n\nint main() {\n    ios::sync_with_stdio(false);\n    cin.tie(nullptr);\n    // TODO: write your solution here\n    return 0;\n}\n",
    "c": "#include <stdio.h>\n\nint main(void) {\n    // TODO: write your solution here\n    return 0;\n}\n",
    "java": "import java.util.*;\nimport java.io.*;\n\npublic class Main {\n    public static void main(String[] args) throws Exception {\n        Scanner sc = new Scanner(System.in);\n        // TODO: write your solution here\n    }\n}\n",
}


def _p(slug, title, difficulty, tags, statement, input_format, output_format,
       constraints, examples, visible, hidden):
    return {
        "slug": slug,
        "title": title,
        "difficulty": difficulty,
        "tags": tags,
        "statement": statement,
        "input_format": input_format,
        "output_format": output_format,
        "constraints": constraints,
        "examples": examples,
        "visible_tests": visible,
        "hidden_tests": hidden,
        "starter_code": STARTERS,
    }


PROBLEMS = [
    _p(
        "sum-of-two", "Sum of Two Numbers", "Easy", ["Math", "Basics"],
        "Read two integers and print their sum.",
        "A single line containing two space-separated integers a and b.",
        "Print a + b as a single integer.",
        ["-10^9 <= a, b <= 10^9"],
        [{"input": "3 5", "output": "8", "explanation": "3 + 5 = 8."}],
        [{"input": "3 5", "output": "8"}, {"input": "-4 10", "output": "6"}],
        [{"input": "0 0", "output": "0"}, {"input": "1000000000 1000000000", "output": "2000000000"},
         {"input": "-7 -8", "output": "-15"}],
    ),
    _p(
        "reverse-string", "Reverse the Line", "Easy", ["Strings"],
        "Read one full line of text and print it reversed, character by character. "
        "Spaces inside the line are part of the text and must be preserved in reverse order.",
        "A single line of text (may contain spaces).",
        "Print the reversed line.",
        ["1 <= length of line <= 1000"],
        [{"input": "hello world", "output": "dlrow olleh"}],
        [{"input": "hello world", "output": "dlrow olleh"}, {"input": "abc", "output": "cba"}],
        [{"input": "a", "output": "a"}, {"input": "CodeArena", "output": "anerAedoC"},
         {"input": "12345", "output": "54321"}],
    ),
    _p(
        "fizzbuzz-range", "FizzBuzz Range", "Easy", ["Loops", "Math"],
        "Given n, print the numbers from 1 to n, one per line. Replace multiples of 3 with "
        "\"Fizz\", multiples of 5 with \"Buzz\", and multiples of both with \"FizzBuzz\".",
        "A single integer n.",
        "n lines as described.",
        ["1 <= n <= 1000"],
        [{"input": "5", "output": "1\n2\nFizz\n4\nBuzz"}],
        [{"input": "5", "output": "1\n2\nFizz\n4\nBuzz"},
         {"input": "3", "output": "1\n2\nFizz"}],
        [{"input": "1", "output": "1"},
         {"input": "15", "output": "1\n2\nFizz\n4\nBuzz\nFizz\n7\n8\nFizz\nBuzz\n11\nFizz\n13\n14\nFizzBuzz"}],
    ),
    _p(
        "count-vowels", "Count the Vowels", "Easy", ["Strings"],
        "Read one full line of text and count how many vowels (a, e, i, o, u, either case) it contains.",
        "A single line of text.",
        "Print the vowel count as an integer.",
        ["1 <= length of line <= 10000"],
        [{"input": "CodeArena", "output": "5", "explanation": "o, e, A, e, a = 5 vowels."}],
        [{"input": "CodeArena", "output": "5"}, {"input": "xyz", "output": "0"}],
        [{"input": "AEIOU", "output": "5"}, {"input": "Programming is fun", "output": "5"}],
    ),
    _p(
        "palindrome-check", "Palindrome Check", "Easy", ["Strings", "Two Pointers"],
        "Read one line of text. Ignoring letter case and keeping only letters and digits, "
        "decide whether it reads the same forwards and backwards. Print YES or NO.",
        "A single line of text.",
        "Print YES if it is a palindrome under the rules above, otherwise NO.",
        ["1 <= length of line <= 10000"],
        [{"input": "Race car", "output": "YES", "explanation": "\"racecar\" reversed is \"racecar\"."}],
        [{"input": "Race car", "output": "YES"}, {"input": "hello", "output": "NO"}],
        [{"input": "A man, a plan, a canal: Panama", "output": "YES"},
         {"input": "12321", "output": "YES"}, {"input": "1231", "output": "NO"}],
    ),
    _p(
        "two-sum-indices", "Pair That Adds Up", "Medium", ["Arrays", "Hash Map"],
        "Given an array and a target, find the two distinct positions whose values add up to the "
        "target. Exactly one such pair exists. Print the smaller index first, then the larger, "
        "using 0-based indexing.",
        "First line: n (array size). Second line: n space-separated integers. Third line: target.",
        "Print the two indices separated by a space.",
        ["2 <= n <= 100000", "-10^9 <= values, target <= 10^9"],
        [{"input": "4\n2 7 11 15\n9", "output": "0 1", "explanation": "2 + 7 = 9."}],
        [{"input": "4\n2 7 11 15\n9", "output": "0 1"},
         {"input": "3\n3 2 4\n6", "output": "1 2"}],
        [{"input": "2\n3 3\n6", "output": "0 1"},
         {"input": "5\n-1 -2 -3 -4 -5\n-8", "output": "2 4"},
         {"input": "6\n10 20 30 40 50 60\n110", "output": "4 5"}],
    ),
    _p(
        "fibonacci-nth", "The Nth Fibonacci", "Medium", ["DP", "Math"],
        "Print the nth Fibonacci number, where F(0) = 0 and F(1) = 1. The answer can be large, "
        "so use 64-bit integers.",
        "A single integer n.",
        "Print F(n).",
        ["0 <= n <= 90"],
        [{"input": "10", "output": "55"}],
        [{"input": "10", "output": "55"}, {"input": "0", "output": "0"}],
        [{"input": "1", "output": "1"}, {"input": "50", "output": "12586269025"},
         {"input": "90", "output": "2880067194370816120"}],
    ),
    _p(
        "max-subarray", "Best Streak", "Medium", ["Arrays", "DP"],
        "Given an array of integers (which may be negative), find the largest possible sum of a "
        "non-empty contiguous subarray and print that sum.",
        "First line: n. Second line: n space-separated integers.",
        "Print the maximum subarray sum.",
        ["1 <= n <= 100000", "-10^4 <= values <= 10^4"],
        [{"input": "9\n-2 1 -3 4 -1 2 1 -5 4", "output": "6",
          "explanation": "Subarray [4, -1, 2, 1] sums to 6."}],
        [{"input": "9\n-2 1 -3 4 -1 2 1 -5 4", "output": "6"},
         {"input": "1\n-5", "output": "-5"}],
        [{"input": "5\n5 4 -1 7 8", "output": "23"},
         {"input": "3\n-3 -2 -1", "output": "-1"},
         {"input": "6\n2 -1 2 -1 2 -1", "output": "4"}],
    ),
    _p(
        "balanced-brackets", "Balanced Brackets", "Medium", ["Stack", "Strings"],
        "Read one line containing only the characters ( ) [ ] { }. Decide whether every opening "
        "bracket is closed by the same type in the correct order. Print YES or NO. An empty line "
        "is balanced.",
        "A single line of bracket characters (may be empty).",
        "Print YES if balanced, otherwise NO.",
        ["0 <= length <= 10000"],
        [{"input": "{[()]}", "output": "YES"}],
        [{"input": "{[()]}", "output": "YES"}, {"input": "(]", "output": "NO"}],
        [{"input": "(((", "output": "NO"}, {"input": "()[]{}", "output": "YES"},
         {"input": "([)]", "output": "NO"}],
    ),
    _p(
        "grid-shortest-path", "Escape the Grid", "Hard", ["BFS", "Graphs"],
        "You are given a grid of '.' (free) and '#' (wall). You start at the top-left cell (0,0) "
        "and must reach the bottom-right cell. In one step you may move up, down, left or right "
        "into a free cell. Print the minimum number of steps, or -1 if the target is unreachable. "
        "The start and target cells are always free.",
        "First line: rows cols. Next rows lines: strings of '.' and '#' of length cols.",
        "Print the minimum steps, or -1.",
        ["1 <= rows, cols <= 200"],
        [{"input": "3 3\n...\n##.\n...", "output": "4",
          "explanation": "Right, right, down, down."}],
        [{"input": "3 3\n...\n##.\n...", "output": "4"},
         {"input": "2 2\n.#\n#.", "output": "-1"}],
        [{"input": "1 1\n.", "output": "0"},
         {"input": "3 4\n....\n.##.\n....", "output": "5"},
         {"input": "4 4\n....\n####\n....\n....", "output": "-1"}],
    ),
]

PROBLEMS_BY_SLUG = {p["slug"]: p for p in PROBLEMS}


def public_problem(p: dict) -> dict:
    """Problem view safe to send to clients (no hidden tests)."""
    return {k: v for k, v in p.items() if k != "hidden_tests"}


def problem_summary(p: dict) -> dict:
    return {
        "slug": p["slug"],
        "title": p["title"],
        "difficulty": p["difficulty"],
        "tags": p["tags"],
    }
