"""Editorials + hints for the original 10 seed problems (v4).

Bank problems carry their own editorial/hints inside app/bank.py.
Reference solutions are runnable stdin -> stdout Python.
"""

EDITORIALS = {
    "sum-of-two": {
        "approach": "Read the whole input, split it into tokens, convert the first two to integers and print their sum. Python integers are arbitrary precision, so the 10^9 bounds need no special handling; in C++/Java use 64-bit types.",
        "complexity": "Time O(1), Space O(1)",
        "reference": {"python": "import sys\n\ndata = sys.stdin.read().split()\na, b = int(data[0]), int(data[1])\nprint(a + b)\n"},
        "hints": ["The input is just two integers on one line.",
                  "Split the input on whitespace and add the two numbers. Watch the range: the sum can exceed 32-bit int."],
        "company_tags": ["Service"],
    },
    "reverse-string": {
        "approach": "Read the entire line exactly as typed (spaces matter), then output its characters in reverse order. In Python slicing with step -1 does this; in other languages swap characters from both ends with two pointers.",
        "complexity": "Time O(n), Space O(n)",
        "reference": {"python": "import sys\n\nline = sys.stdin.read().rstrip('\\n')\nprint(line[::-1])\n"},
        "hints": ["Do not split on whitespace — spaces are part of the text.",
                  "Two pointers from both ends, swapping as they move inward, reverses in place."],
        "company_tags": ["Service"],
    },
    "fizzbuzz-range": {
        "approach": "Loop from 1 to n. Check divisibility by 15 first (both 3 and 5), then by 3, then by 5, otherwise print the number. Order of checks is the whole trick.",
        "complexity": "Time O(n), Space O(1)",
        "reference": {"python": "import sys\n\nn = int(sys.stdin.read().split()[0])\nout = []\nfor i in range(1, n + 1):\n    if i % 15 == 0:\n        out.append('FizzBuzz')\n    elif i % 3 == 0:\n        out.append('Fizz')\n    elif i % 5 == 0:\n        out.append('Buzz')\n    else:\n        out.append(str(i))\nprint('\\n'.join(out))\n"},
        "hints": ["Multiples of both 3 and 5 are multiples of 15.",
                  "Check the combined case before the individual ones, or 15 will print Fizz."],
        "company_tags": ["Service", "Startup"],
    },
    "count-vowels": {
        "approach": "Scan the line once and count characters whose lowercase form is in the set {a, e, i, o, u}. A set lookup keeps it O(1) per character.",
        "complexity": "Time O(n), Space O(1)",
        "reference": {"python": "import sys\n\nline = sys.stdin.read()\nprint(sum(1 for ch in line if ch.lower() in 'aeiou'))\n"},
        "hints": ["Case does not matter — normalise each character first.",
                  "One pass with a vowel set is enough; no need to split into words."],
        "company_tags": ["Service"],
    },
    "palindrome-check": {
        "approach": "Filter the line down to letters and digits, lowercase everything, then compare the cleaned string with its reverse. Two pointers on the original string avoid building the copy.",
        "complexity": "Time O(n), Space O(n)",
        "reference": {"python": "import sys\n\nline = sys.stdin.read()\ncleaned = ''.join(ch.lower() for ch in line if ch.isalnum())\nprint('YES' if cleaned == cleaned[::-1] else 'NO')\n"},
        "hints": ["Punctuation and spaces are ignored; case is ignored.",
                  "Clean first, then the check is just string == reversed string."],
        "company_tags": ["Product", "Service"],
    },
    "two-sum-indices": {
        "approach": "One pass with a hash map from value to its earliest index. For each element x at index i, check whether target - x was already seen; if yes, that stored index and i are the answer. This avoids the O(n^2) double loop.",
        "complexity": "Time O(n), Space O(n)",
        "reference": {"python": "import sys\n\ndata = list(map(int, sys.stdin.read().split()))\nn, arr, target = data[0], data[1:1 + data[0]], data[1 + data[0]]\nseen = {}\nfor i, x in enumerate(arr):\n    if target - x in seen:\n        print(seen[target - x], i)\n        break\n    seen.setdefault(x, i)\n"},
        "hints": ["For each number, you only need to know if its complement appeared before.",
                  "A hash map from value to index turns the search into O(1) per element."],
        "company_tags": ["Product", "E-commerce"],
    },
    "fibonacci-nth": {
        "approach": "Iterate keeping only the last two values. Recursion without memoisation is exponential; the two-variable loop is linear and uses constant space. F(90) fits in a signed 64-bit integer.",
        "complexity": "Time O(n), Space O(1)",
        "reference": {"python": "import sys\n\nn = int(sys.stdin.read().split()[0])\na, b = 0, 1\nfor _ in range(n):\n    a, b = b, a + b\nprint(a)\n"},
        "hints": ["You never need more than the previous two values.",
                  "Swap a, b = b, a + b exactly n times, starting from (0, 1)."],
        "company_tags": ["Product", "Fintech"],
    },
    "max-subarray": {
        "approach": "Kadane's algorithm: track the best sum of a subarray ending at the current position — either extend the previous streak or restart at the current element. The maximum over all positions is the answer. Works with all-negative arrays because we restart rather than reset to zero.",
        "complexity": "Time O(n), Space O(1)",
        "reference": {"python": "import sys\n\ndata = list(map(int, sys.stdin.read().split()))\narr = data[1:1 + data[0]]\nbest = cur = arr[0]\nfor x in arr[1:]:\n    cur = max(x, cur + x)\n    best = max(best, cur)\nprint(best)\n"},
        "hints": ["At each element decide: extend the current streak or start fresh here.",
                  "cur = max(x, cur + x); answer is the max cur ever seen. Initialise with arr[0], not 0."],
        "company_tags": ["Product", "E-commerce"],
    },
    "balanced-brackets": {
        "approach": "Push opening brackets onto a stack. On a closing bracket, the stack top must be its matching opener — pop it; any mismatch (or empty stack) means unbalanced. At the end the stack must be empty.",
        "complexity": "Time O(n), Space O(n)",
        "reference": {"python": "import sys\n\nline = sys.stdin.read().strip()\npairs = {')': '(', ']': '[', '}': '{'}\nstack = []\nok = True\nfor ch in line:\n    if ch in '([{':\n        stack.append(ch)\n    elif ch in pairs:\n        if not stack or stack.pop() != pairs[ch]:\n            ok = False\n            break\nprint('YES' if ok and not stack else 'NO')\n"},
        "hints": ["The most recent opener must be the first to close — that is a stack.",
                  "Empty stack at a closing bracket, a mismatched top, or leftovers at the end all mean NO."],
        "company_tags": ["Product", "Startup"],
    },
    "grid-shortest-path": {
        "approach": "Breadth-first search from (0,0) over free cells, since every step costs 1. The first time BFS reaches the target, the distance is minimal. Mark visited when enqueueing to avoid duplicates; if the queue empties first, print -1.",
        "complexity": "Time O(rows*cols), Space O(rows*cols)",
        "reference": {"python": "import sys\nfrom collections import deque\n\ndata = sys.stdin.read().split()\nrows, cols = int(data[0]), int(data[1])\ngrid = data[2:2 + rows]\ndist = [[-1] * cols for _ in range(rows)]\ndist[0][0] = 0\nq = deque([(0, 0)])\nwhile q:\n    r, c = q.popleft()\n    for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):\n        nr, nc = r + dr, c + dc\n        if 0 <= nr < rows and 0 <= nc < cols and grid[nr][nc] == '.' and dist[nr][nc] == -1:\n            dist[nr][nc] = dist[r][c] + 1\n            q.append((nr, nc))\nprint(dist[rows - 1][cols - 1])\n"},
        "hints": ["Every step costs the same, so explore in widening rings from the start.",
                  "BFS with a distance grid; mark visited on enqueue, not on dequeue."],
        "company_tags": ["Product", "E-commerce"],
    },
}
