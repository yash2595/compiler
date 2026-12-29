"""Original 50-problem question bank for CodeArena v4.

All problems are original, use a stdin -> stdout contract, and carry
generic company tags, hints and an editorial with a verified Python
reference solution. Hidden tests are never exposed through the API.
"""

from __future__ import annotations

from .problems import STARTERS


def _p(slug, title, difficulty, tags, statement, input_format, output_format,
       constraints, examples, visible, hidden,
       company_tags=None, editorial=None, hints=None):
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
        "company_tags": company_tags or [],
        "editorial": editorial or {},
        "hints": hints or [],
    }


BANK_PROBLEMS = [
    _p(
        'second-largest-distinct',
        'Second Largest Distinct Value',
        'Easy',
        ['Arrays'],
        ('Given an array of integers, find the second largest distinct value in it. If the array contains '
 'fewer than two distinct values, print -1.'),
        'First line: n. Second line: n space-separated integers.',
        'Print the second largest distinct value, or -1.',
        ['1 <= n <= 100000', '-10^9 <= values <= 10^9'],
        [{'explanation': 'Distinct values are 10, 8, 5, 3, so the second largest is 8.',
  'input': '5\n10 5 10 8 3',
  'output': '8'}],
        [{'input': '5\n10 5 10 8 3', 'output': '8'}, {'input': '3\n7 7 7', 'output': '-1'}],
        [{'input': '1\n42', 'output': '-1'},
 {'input': '4\n-1 -2 -3 -4', 'output': '-2'},
 {'input': '6\n1 2 3 4 5 6', 'output': '5'},
 {'input': '5\n100 99 100 99 98', 'output': '99'}],
        company_tags=['Product', 'Service'],
        editorial={'approach': 'Scan the array once while remembering the largest and second largest distinct values '
             'seen so far. When a value beats the largest, the old largest becomes the second '
             'largest. When a value sits strictly between them, it becomes the new second largest. '
             'If no second distinct value was ever found, the answer is -1.',
 'complexity': 'Time O(n), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    a=d[1:1+d[0]]\n'
                         '    top=second=None\n'
                         '    for x in a:\n'
                         '        if top is None or x>top:\n'
                         '            second=top; top=x\n'
                         '        elif x<top and (second is None or x>second):\n'
                         '            second=x\n'
                         '    print(second if second is not None else -1)\n'
                         'solve()\n'}},
        hints=['Think about what happens when the maximum value appears more than once.',
 'Keep track of the largest and second largest distinct values in one pass, updating both '
 'carefully.'],
    ),
    _p(
        'missing-number-in-range',
        'The Missing Number',
        'Easy',
        ['Arrays', 'Math'],
        ('An array contains n distinct integers, each between 0 and n inclusive, so exactly one value in '
 'that range is missing. Print the missing value.'),
        'First line: n. Second line: n space-separated distinct integers.',
        'Print the one value from 0..n that does not appear.',
        ['1 <= n <= 100000'],
        [{'explanation': 'The range 0..3 sums to 6 and the array sums to 4, so 2 is missing.',
  'input': '3\n3 0 1',
  'output': '2'}],
        [{'input': '3\n3 0 1', 'output': '2'}, {'input': '1\n0', 'output': '1'}],
        [{'input': '1\n1', 'output': '0'},
 {'input': '4\n0 1 2 3', 'output': '4'},
 {'input': '5\n5 4 3 2 0', 'output': '1'},
 {'input': '6\n6 5 4 3 2 1', 'output': '0'}],
        company_tags=['Service', 'Startup'],
        editorial={'approach': 'The complete range 0 through n has a known total, n*(n+1)//2. The array holds every '
             'value except one, so its sum falls short of that total by exactly the missing value. '
             'Subtracting the array sum from the expected total therefore reveals the answer in '
             'one pass.',
 'complexity': 'Time O(n), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n=d[0]; a=d[1:1+n]\n'
                         '    print(n*(n+1)//2-sum(a))\n'
                         'solve()\n'}},
        hints=['Compare what the numbers should add up to with what they actually add up to.',
 'The sum 0+1+...+n is n*(n+1)//2; subtract the array sum.'],
    ),
    _p(
        'rotate-array-right',
        'Rotate the Array Right',
        'Easy',
        ['Arrays'],
        ('Rotate an array to the right by k positions: each element moves k places towards the end, and '
 'elements that fall off the end wrap around to the front. Print the rotated array.'),
        'First line: n k. Second line: n space-separated integers.',
        'Print the rotated array as space-separated integers.',
        ['1 <= n <= 100000', '0 <= k <= 10^9'],
        [{'explanation': 'The last two values 4 and 5 move to the front.',
  'input': '5 2\n1 2 3 4 5',
  'output': '4 5 1 2 3'}],
        [{'input': '5 2\n1 2 3 4 5', 'output': '4 5 1 2 3'}, {'input': '3 0\n7 8 9', 'output': '7 8 9'}],
        [{'input': '4 4\n1 2 3 4', 'output': '1 2 3 4'},
 {'input': '4 6\n1 2 3 4', 'output': '3 4 1 2'},
 {'input': '1 100\n9', 'output': '9'},
 {'input': '6 1\n10 20 30 40 50 60', 'output': '60 10 20 30 40 50'}],
        company_tags=['Product', 'E-commerce'],
        editorial={'approach': 'First reduce k modulo n, because every full rotation returns the array to itself. '
             'After that, the final k elements move to the front in their original order, followed '
             'by the remaining n-k elements. Slicing the array at position n-k and joining the two '
             'parts gives the result directly.',
 'complexity': 'Time O(n), Space O(n)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n,k=d[0],d[1]; a=d[2:2+n]\n'
                         '    if n==0: print(); return\n'
                         '    k%=n\n'
                         '    r=a[n-k:]+a[:n-k] if k else a\n'
                         "    print(' '.join(map(str,r)))\n"
                         'solve()\n'}},
        hints=['Rotating by n positions changes nothing, so k can be reduced first.',
 'The last k elements become the front of the result.'],
    ),
    _p(
        'anagram-check',
        'Are They Anagrams?',
        'Easy',
        ['Strings', 'Hash Map'],
        ('Given two words made of lowercase English letters, decide whether one is a rearrangement of the '
 'letters of the other. Print YES if they use exactly the same letters with the same counts, '
 'otherwise print NO.'),
        'First line: first word. Second line: second word.',
        'Print YES or NO.',
        ['1 <= length of each word <= 100000'],
        [{'explanation': 'Both words use the same letters the same number of times.',
  'input': 'listen\nsilent',
  'output': 'YES'}],
        [{'input': 'listen\nsilent', 'output': 'YES'}, {'input': 'hello\nworld', 'output': 'NO'}],
        [{'input': 'a\na', 'output': 'YES'},
 {'input': 'ab\nba', 'output': 'YES'},
 {'input': 'aab\naba', 'output': 'YES'},
 {'input': 'abc\nab', 'output': 'NO'}],
        company_tags=['Startup', 'Service'],
        editorial={'approach': 'Anagrams must contain every letter the same number of times. Count the letters of '
             'the first word in a frequency table, then walk through the second word decrementing '
             'counts. If any count would go negative, or the lengths differ, the words are not '
             'anagrams; otherwise they are.',
 'complexity': 'Time O(n), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'from collections import Counter\n'
                         'def solve():\n'
                         '    lines=[l.strip() for l in sys.stdin.read().splitlines() if '
                         "l.strip()!='']\n"
                         "    if len(lines)<2: print('NO'); return\n"
                         "    print('YES' if Counter(lines[0])==Counter(lines[1]) else 'NO')\n"
                         'solve()\n'}},
        hints=['Two rearrangements must have the same length and the same letter counts.',
 'Count letters in the first word, then subtract letters of the second.'],
    ),
    _p(
        'first-non-repeating-character',
        'First Lonely Character',
        'Easy',
        ['Strings', 'Hash Map'],
        ('Given a string of lowercase English letters, find the first character that appears exactly once '
 'in the whole string. Print that character, or -1 if every character repeats.'),
        'A single line containing the string.',
        'Print the first character occurring exactly once, or -1.',
        ['1 <= length <= 100000'],
        [{'explanation': 'a, b and d repeat; c appears once and comes before any other single character.',
  'input': 'aabbcdd',
  'output': 'c'}],
        [{'input': 'aabbcdd', 'output': 'c'}, {'input': 'aabb', 'output': '-1'}],
        [{'input': 'z', 'output': 'z'},
 {'input': 'abacabad', 'output': 'c'},
 {'input': 'aaaa', 'output': '-1'},
 {'input': 'leetcode', 'output': 'l'}],
        company_tags=['Product', 'Startup'],
        editorial={'approach': 'First count how often every character occurs in the string. Then scan the string '
             'again from left to right and return the first character whose total count is exactly '
             'one. If the second scan finds nothing, print -1.',
 'complexity': 'Time O(n), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'from collections import Counter\n'
                         'def solve():\n'
                         '    s=sys.stdin.read().strip()\n'
                         '    c=Counter(s)\n'
                         '    for ch in s:\n'
                         '        if c[ch]==1:\n'
                         '            print(ch); return\n'
                         '    print(-1)\n'
                         'solve()\n'}},
        hints=["You need to know each character's total count before deciding.",
 'Count all characters first, then scan again from the left.'],
    ),
    _p(
        'merge-two-sorted-arrays',
        'Merge Two Sorted Lists',
        'Easy',
        ['Arrays', 'Two Pointers'],
        ('Two arrays are each sorted in non-decreasing order. Merge them into a single sorted array '
 'containing all elements of both, keeping duplicates.'),
        'First line: n. Second line: n integers. Third line: m. Fourth line: m integers.',
        'Print the merged sorted array as space-separated integers.',
        ['1 <= n, m <= 100000'],
        [{'explanation': 'Interleaving the two sorted lists in order gives 1 2 3 4 5 6.',
  'input': '3\n1 3 5\n3\n2 4 6',
  'output': '1 2 3 4 5 6'}],
        [{'input': '3\n1 3 5\n3\n2 4 6', 'output': '1 2 3 4 5 6'},
 {'input': '2\n1 2\n1\n3', 'output': '1 2 3'}],
        [{'input': '1\n5\n1\n5', 'output': '5 5'},
 {'input': '4\n-3 -1 0 10\n3\n-2 0 7', 'output': '-3 -2 -1 0 0 7 10'},
 {'input': '3\n1 1 1\n3\n1 1 1', 'output': '1 1 1 1 1 1'},
 {'input': '2\n100 200\n3\n1 2 3', 'output': '1 2 3 100 200'}],
        company_tags=['Product', 'Service'],
        editorial={'approach': 'Keep a pointer at the front of each array. Repeatedly append the smaller of the two '
             'pointed-at values and advance that pointer, which is safe because both arrays are '
             'already sorted. When one array runs out, append whatever remains of the other.',
 'complexity': 'Time O(n + m), Space O(n + m)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n=d[0]; a=d[1:1+n]; m=d[1+n]; b=d[2+n:2+n+m]\n'
                         '    i=j=0; out=[]\n'
                         '    while i<n and j<m:\n'
                         '        if a[i]<=b[j]: out.append(a[i]); i+=1\n'
                         '        else: out.append(b[j]); j+=1\n'
                         '    out+=a[i:]; out+=b[j:]\n'
                         "    print(' '.join(map(str,out)))\n"
                         'solve()\n'}},
        hints=['Always take the smaller of the two front elements next.',
 'Use one pointer per array and advance the pointer you took from.'],
    ),
    _p(
        'count-primes-up-to-n',
        'Count the Primes',
        'Easy',
        ['Math'],
        ('Given n, count how many prime numbers are less than or equal to n. A prime is an integer greater '
 'than 1 whose only divisors are 1 and itself.'),
        'A single integer n.',
        'Print the count of primes up to n.',
        ['0 <= n <= 1000000'],
        [{'explanation': 'The primes up to 10 are 2, 3, 5 and 7.', 'input': '10', 'output': '4'}],
        [{'input': '10', 'output': '4'}, {'input': '1', 'output': '0'}],
        [{'input': '0', 'output': '0'},
 {'input': '2', 'output': '1'},
 {'input': '100', 'output': '25'},
 {'input': '1000', 'output': '168'}],
        company_tags=['Service', 'Fintech'],
        editorial={'approach': 'Use the sieve of Eratosthenes: assume every number from 2 to n is prime, then for '
             'each prime found, cross out its multiples starting from its square. Numbers never '
             'crossed out are exactly the primes. Counting them at the end gives the answer, and '
             'the sieve is fast enough for n up to a million.',
 'complexity': 'Time O(n log log n), Space O(n)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    data=sys.stdin.read().split()\n'
                         '    if not data: return\n'
                         '    n=int(data[0])\n'
                         '    if n<2: print(0); return\n'
                         "    sieve=bytearray(b'\\x01')*(n+1)\n"
                         "    sieve[0:2]=b'\\x00\\x00'\n"
                         '    i=2\n'
                         '    while i*i<=n:\n'
                         '        if sieve[i]:\n'
                         '            step=i; start=i*i\n'
                         "            sieve[start:n+1:step]=b'\\x00'*(((n-start)//step)+1)\n"
                         '        i+=1\n'
                         '    print(sum(sieve))\n'
                         'solve()\n'}},
        hints=['Checking every number by trial division is too slow for large n.',
 'Cross out multiples of each prime you find, starting from its square.'],
    ),
    _p(
        'gcd-and-lcm',
        'GCD and LCM',
        'Easy',
        ['Math'],
        ('Given two positive integers, print their greatest common divisor followed by their least common '
 'multiple, separated by a space.'),
        'A single line containing two positive integers a and b.',
        'Print the GCD and LCM separated by a space.',
        ['1 <= a, b <= 10^9'],
        [{'explanation': 'The GCD of 12 and 18 is 6, and their LCM is 36.',
  'input': '12 18',
  'output': '6 36'}],
        [{'input': '12 18', 'output': '6 36'}, {'input': '7 5', 'output': '1 35'}],
        [{'input': '1 1', 'output': '1 1'},
 {'input': '100 10', 'output': '10 100'},
 {'input': '999999937 2', 'output': '1 1999999874'},
 {'input': '48 36', 'output': '12 144'}],
        company_tags=['Service', 'Fintech'],
        editorial={'approach': "Euclid's algorithm repeatedly replaces the larger number by the remainder of "
             'dividing the two, until the remainder is zero; the last non-zero value is the GCD. '
             'The LCM is then a divided by the GCD, multiplied by b, which avoids overflow in '
             'fixed-width languages. Print both values.',
 'complexity': 'Time O(log(min(a, b))), Space O(1)',
 'reference': {'python': 'import sys, math\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if len(d)<2: return\n'
                         '    a,b=d[0],d[1]; g=math.gcd(a,b)\n'
                         '    print(g, a//g*b)\n'
                         'solve()\n'}},
        hints=['Repeated remainders shrink the problem quickly.',
 'Once you have the GCD, the LCM follows from a*b divided by it.'],
    ),
    _p(
        'reverse-integer-digits',
        'Flip the Number',
        'Easy',
        ['Math'],
        ('Given an integer, reverse the order of its decimal digits. A leading minus sign stays at the '
 'front, and zeros that end up at the front after reversing are dropped.'),
        'A single integer.',
        'Print the reversed integer.',
        ['-10^18 <= value <= 10^18'],
        [{'explanation': 'Reversing the digits of 12345 gives 54321.', 'input': '12345', 'output': '54321'}],
        [{'input': '12345', 'output': '54321'}, {'input': '-1200', 'output': '-21'}],
        [{'input': '0', 'output': '0'},
 {'input': '7', 'output': '7'},
 {'input': '1000000', 'output': '1'},
 {'input': '-987654321', 'output': '-123456789'}],
        company_tags=['Startup', 'Service'],
        editorial={'approach': 'Remember the sign and work with the absolute value. Repeatedly take the last digit '
             'with modulo 10 and append it to the answer by multiplying the answer by ten and '
             'adding the digit, then drop that digit with integer division. Reapply the sign at '
             'the end; leading zeros disappear naturally because they contribute nothing to the '
             'numeric value.',
 'complexity': 'Time O(d) where d is the number of digits, Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    s=sys.stdin.read().strip()\n'
                         '    if not s: return\n'
                         '    x=int(s); sign=-1 if x<0 else 1; x=abs(x); r=0\n'
                         '    while x:\n'
                         '        r=r*10+x%10; x//=10\n'
                         '    print(sign*r)\n'
                         'solve()\n'}},
        hints=['Handle the sign separately from the digits.',
 'Peel digits off the end with modulo 10 and build the answer up.'],
    ),
    _p(
        'most-frequent-value',
        'The Popular Value',
        'Easy',
        ['Arrays', 'Hash Map'],
        ('Given an array of integers, find the value that appears most often. If several values share the '
 'highest frequency, print the smallest such value.'),
        'First line: n. Second line: n space-separated integers.',
        'Print the most frequent value, breaking ties by smallest value.',
        ['1 <= n <= 100000'],
        [{'explanation': '2 appears three times, more than any other value.',
  'input': '7\n1 2 2 3 3 3 2',
  'output': '2'}],
        [{'input': '7\n1 2 2 3 3 3 2', 'output': '2'}, {'input': '4\n5 5 9 9', 'output': '5'}],
        [{'input': '1\n-3', 'output': '-3'},
 {'input': '6\n4 4 4 1 1 1', 'output': '1'},
 {'input': '5\n10 20 30 40 50', 'output': '10'},
 {'input': '8\n-1 -1 2 2 2 -1 3 3', 'output': '-1'}],
        company_tags=['E-commerce', 'Product'],
        editorial={'approach': 'Build a frequency map of the array in one pass. Then find the highest frequency and, '
             'among all values reaching it, choose the smallest, which makes the answer unique. '
             'Comparing pairs of (frequency, negative value) or scanning sorted keys both enforce '
             'the tie rule cleanly.',
 'complexity': 'Time O(n), Space O(n)',
 'reference': {'python': 'import sys\n'
                         'from collections import Counter\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    a=d[1:1+d[0]]; c=Counter(a)\n'
                         '    best=max(c.values())\n'
                         '    print(min(v for v,f in c.items() if f==best))\n'
                         'solve()\n'}},
        hints=['Count occurrences of each distinct value first.',
 'Among values with the maximum count, the tie rule picks the smallest.'],
    ),
    _p(
        'dedupe-sorted-array',
        'Remove Sorted Duplicates',
        'Easy',
        ['Arrays', 'Two Pointers'],
        'An array is sorted in non-decreasing order. Print each distinct value once, in increasing order.',
        'First line: n. Second line: n space-separated integers in non-decreasing order.',
        'Print the distinct values as space-separated integers.',
        ['1 <= n <= 100000'],
        [{'explanation': 'Duplicates of 1 and 2 collapse, leaving 1 2 3 4.',
  'input': '6\n1 1 2 2 3 4',
  'output': '1 2 3 4'}],
        [{'input': '6\n1 1 2 2 3 4', 'output': '1 2 3 4'}, {'input': '3\n5 5 5', 'output': '5'}],
        [{'input': '1\n9', 'output': '9'},
 {'input': '5\n-2 -2 0 0 7', 'output': '-2 0 7'},
 {'input': '4\n1 2 3 4', 'output': '1 2 3 4'},
 {'input': '7\n0 0 0 1 1 2 2', 'output': '0 1 2'}],
        company_tags=['Product', 'Service'],
        editorial={'approach': 'Because the array is sorted, equal values form contiguous runs. Walk through it once '
             'and keep a value only when it differs from the value before it, always keeping the '
             'first element. The kept values are exactly the distinct values in order.',
 'complexity': 'Time O(n), Space O(n)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    a=d[1:1+d[0]]; out=[]\n'
                         '    for x in a:\n'
                         '        if not out or out[-1]!=x: out.append(x)\n'
                         "    print(' '.join(map(str,out)))\n"
                         'solve()\n'}},
        hints=['In a sorted array, duplicates always sit next to each other.',
 'Keep a value only when it differs from the previous one.'],
    ),
    _p(
        'longest-common-prefix',
        'Common Beginning',
        'Easy',
        ['Strings'],
        ('Given a list of lowercase words, find the longest string that is a prefix of every word. If '
 'there is no common prefix, print NONE.'),
        'First line: n. Next n lines: one word per line.',
        'Print the longest common prefix, or NONE if it is empty.',
        ['1 <= n <= 1000', '1 <= word length <= 1000'],
        [{'explanation': 'All three words start with fl, and no longer prefix is shared.',
  'input': '3\nflower\nflow\nflight',
  'output': 'fl'}],
        [{'input': '3\nflower\nflow\nflight', 'output': 'fl'},
 {'input': '2\ndog\nracecar', 'output': 'NONE'}],
        [{'input': '1\nhello', 'output': 'hello'},
 {'input': '3\nabc\nabd\nab', 'output': 'ab'},
 {'input': '2\na\na', 'output': 'a'},
 {'input': '4\ninterview\ninternet\ninternal\ninterval', 'output': 'inter'}],
        company_tags=['Product', 'Startup'],
        editorial={'approach': 'Take the shortest word as the upper bound for the answer. Compare characters '
             'position by position across all words, extending the prefix while every word agrees '
             'at that position. The first disagreement, or the end of the shortest word, ends the '
             'prefix; print NONE if nothing matched.',
 'complexity': 'Time O(total characters), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    lines=[l.strip() for l in sys.stdin.read().splitlines() if '
                         "l.strip()!='']\n"
                         '    if not lines: return\n'
                         '    n=int(lines[0]); words=lines[1:1+n]\n'
                         "    if not words: print('NONE'); return\n"
                         '    pref=words[0]\n'
                         '    for w in words[1:]:\n'
                         '        i=0\n'
                         '        while i<len(pref) and i<len(w) and pref[i]==w[i]: i+=1\n'
                         '        pref=pref[:i]\n'
                         '        if not pref: break\n'
                         "    print(pref if pref else 'NONE')\n"
                         'solve()\n'}},
        hints=['The answer can never be longer than the shortest word.',
 'Compare characters column by column and stop at the first mismatch.'],
    ),
    _p(
        'binary-search-first-index',
        'Find It Fast',
        'Easy',
        ['Binary Search', 'Arrays'],
        ('An array is sorted in non-decreasing order and may contain duplicates. Given a target value, '
 'print the smallest index where it occurs, or -1 if it is absent. Indices are 0-based. Your '
 'solution should run in logarithmic time.'),
        'First line: n. Second line: n sorted integers. Third line: target.',
        'Print the first index of the target, or -1.',
        ['1 <= n <= 100000'],
        [{'explanation': 'The value 2 first occurs at index 1.',
  'input': '6\n1 2 2 2 3 4\n2',
  'output': '1'}],
        [{'input': '6\n1 2 2 2 3 4\n2', 'output': '1'}, {'input': '3\n10 20 30\n25', 'output': '-1'}],
        [{'input': '1\n5\n5', 'output': '0'},
 {'input': '5\n1 2 3 4 5\n5', 'output': '4'},
 {'input': '5\n1 2 3 4 5\n1', 'output': '0'},
 {'input': '4\n7 7 7 7\n7', 'output': '0'}],
        company_tags=['Product', 'Fintech'],
        editorial={'approach': 'Binary search keeps a candidate interval and compares its midpoint with the target. '
             'If the midpoint value is smaller, discard the left half; if larger, discard the '
             'right half. On a match, record the index but continue searching the left half, '
             'because an earlier duplicate may exist.',
 'complexity': 'Time O(log n), Space O(1)',
 'reference': {'python': 'import sys, bisect\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n=d[0]; a=d[1:1+n]; t=d[1+n]\n'
                         '    i=bisect.bisect_left(a,t)\n'
                         '    print(i if i<n and a[i]==t else -1)\n'
                         'solve()\n'}},
        hints=['Halve the search range each step instead of scanning.',
 'When you find the target, keep searching to the left for an earlier copy.'],
    ),
    _p(
        'best-single-trade',
        'Best Day to Sell',
        'Easy',
        ['Arrays', 'Greedy'],
        ('You are given daily prices of a stock. You may buy once and sell once on a later day, or make no '
 'trade at all. Print the maximum profit you can achieve.'),
        'First line: n. Second line: n space-separated prices.',
        'Print the maximum profit, which is at least 0.',
        ['1 <= n <= 100000', '0 <= prices <= 10^9'],
        [{'explanation': 'Buy at 1 and sell at 6 for a profit of 5.',
  'input': '6\n7 1 5 3 6 4',
  'output': '5'}],
        [{'input': '6\n7 1 5 3 6 4', 'output': '5'}, {'input': '5\n7 6 4 3 1', 'output': '0'}],
        [{'input': '1\n10', 'output': '0'},
 {'input': '2\n1 100', 'output': '99'},
 {'input': '5\n2 4 1 7 3', 'output': '6'},
 {'input': '6\n3 3 3 3 3 3', 'output': '0'}],
        company_tags=['Fintech', 'Product'],
        editorial={'approach': 'Scan the prices once, remembering the cheapest price seen so far. Selling today '
             "after buying at that cheapest earlier price gives today's best possible profit, so "
             'update the overall maximum with that difference. Choosing to make no trade keeps the '
             'answer at least zero.',
 'complexity': 'Time O(n), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    a=d[1:1+d[0]]; low=None; best=0\n'
                         '    for x in a:\n'
                         '        if low is None or x<low: low=x\n'
                         '        best=max(best,x-low)\n'
                         '    print(best)\n'
                         'solve()\n'}},
        hints=['For each day, the best buy price is the cheapest price before it.',
 'Track the minimum price so far and the best profit seen.'],
    ),
    _p(
        'move-zeroes-to-end',
        'Zeroes to the Back',
        'Easy',
        ['Arrays', 'Two Pointers'],
        ('Move every zero in an array to the end while keeping the relative order of the non-zero elements '
 'unchanged. Print the resulting array.'),
        'First line: n. Second line: n space-separated integers.',
        'Print the rearranged array.',
        ['1 <= n <= 100000'],
        [{'explanation': 'Non-zero values 1, 3, 12 keep their order and the two zeroes move to the end.',
  'input': '5\n0 1 0 3 12',
  'output': '1 3 12 0 0'}],
        [{'input': '5\n0 1 0 3 12', 'output': '1 3 12 0 0'}, {'input': '3\n0 0 0', 'output': '0 0 0'}],
        [{'input': '1\n0', 'output': '0'},
 {'input': '4\n1 2 3 4', 'output': '1 2 3 4'},
 {'input': '6\n0 0 5 0 6 0', 'output': '5 6 0 0 0 0'},
 {'input': '5\n-1 0 -2 0 3', 'output': '-1 -2 3 0 0'}],
        company_tags=['Service', 'E-commerce'],
        editorial={'approach': 'Make one pass collecting every non-zero value in its original order, counting the '
             'zeroes along the way. Append that many zeroes to the end of the collected list. This '
             'preserves the order of non-zero elements and places all zeroes at the back.',
 'complexity': 'Time O(n), Space O(n)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    a=d[1:1+d[0]]\n'
                         '    nz=[x for x in a if x!=0]\n'
                         "    print(' '.join(map(str,nz+[0]*(len(a)-len(nz)))))\n"
                         'solve()\n'}},
        hints=['Collect the non-zero values first, in order.',
 'Then append as many zeroes as the array originally had.'],
    ),
    _p(
        'count-distinct-values',
        'How Many Different?',
        'Easy',
        ['Arrays', 'Hash Map'],
        'Given an array of integers, print how many distinct values it contains.',
        'First line: n. Second line: n space-separated integers.',
        'Print the number of distinct values.',
        ['1 <= n <= 100000'],
        [{'explanation': 'The distinct values are 1, 2 and 3.', 'input': '6\n1 2 2 3 3 3', 'output': '3'}],
        [{'input': '6\n1 2 2 3 3 3', 'output': '3'}, {'input': '4\n7 7 7 7', 'output': '1'}],
        [{'input': '1\n0', 'output': '1'},
 {'input': '5\n-1 0 1 -1 0', 'output': '3'},
 {'input': '3\n10 20 30', 'output': '3'},
 {'input': '8\n5 4 3 2 1 5 4 3', 'output': '5'}],
        company_tags=['Service', 'Startup'],
        editorial={'approach': 'Insert every value into a hash set, which automatically discards duplicates. The '
             'size of the set afterwards is exactly the number of distinct values. This needs one '
             'pass and works for negative values too.',
 'complexity': 'Time O(n), Space O(n)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    print(len(set(d[1:1+d[0]])))\n'
                         'solve()\n'}},
        hints=['Duplicates should only be counted once.', 'A set remembers every value it has already seen.'],
    ),
    _p(
        'is-array-sorted',
        'Already in Order?',
        'Easy',
        ['Arrays'],
        ('Decide whether an array is sorted in non-decreasing order, meaning each element is less than or '
 'equal to the next one. Print YES or NO.'),
        'First line: n. Second line: n space-separated integers.',
        'Print YES if sorted in non-decreasing order, otherwise NO.',
        ['1 <= n <= 100000'],
        [{'explanation': 'Each element is less than or equal to the next.',
  'input': '5\n1 2 2 4 9',
  'output': 'YES'}],
        [{'input': '5\n1 2 2 4 9', 'output': 'YES'}, {'input': '4\n1 3 2 4', 'output': 'NO'}],
        [{'input': '1\n5', 'output': 'YES'},
 {'input': '3\n3 2 1', 'output': 'NO'},
 {'input': '4\n-5 -1 0 0', 'output': 'YES'},
 {'input': '2\n2 2', 'output': 'YES'}],
        company_tags=['Service', 'Startup'],
        editorial={'approach': 'Compare each element with the one after it. If any element is greater than its '
             'successor, the array is not in non-decreasing order. If every neighbouring pair '
             'passes, transitivity guarantees the whole array is sorted.',
 'complexity': 'Time O(n), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    a=d[1:1+d[0]]\n'
                         "    print('YES' if all(a[i]<=a[i+1] for i in range(len(a)-1)) else "
                         "'NO')\n"
                         'solve()\n'}},
        hints=['Only neighbouring pairs need to be checked.', 'One drop anywhere makes the whole array unsorted.'],
    ),
    _p(
        'caesar-shift-text',
        'Secret Shift',
        'Easy',
        ['Strings'],
        ('Shift every letter in a line of text forward by k positions in the alphabet, wrapping from z '
 'back to a. Letter case is preserved and every non-letter character stays unchanged.'),
        'First line: integer k. Second line: the text (may contain spaces).',
        'Print the shifted text.',
        ['0 <= k <= 10^9', '1 <= text length <= 10000'],
        [{'explanation': 'Each letter moves three places forward, so H becomes K.',
  'input': '3\nHello, World!',
  'output': 'Khoor, Zruog!'}],
        [{'input': '3\nHello, World!', 'output': 'Khoor, Zruog!'},
 {'input': '0\nabc XYZ', 'output': 'abc XYZ'}],
        [{'input': '26\nTest', 'output': 'Test'},
 {'input': '1\nzZ', 'output': 'aA'},
 {'input': '13\nHello', 'output': 'Uryyb'},
 {'input': '5\na b c!', 'output': 'f g h!'}],
        company_tags=['Startup', 'Service'],
        editorial={'approach': 'Reduce k modulo 26, since a full alphabet cycle is the identity. For each character, '
             'if it is a lowercase letter shift it within a to z, and if uppercase shift it within '
             'A to Z, wrapping with modulo arithmetic. All other characters are copied unchanged.',
 'complexity': 'Time O(n), Space O(n)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    lines=sys.stdin.read().splitlines()\n'
                         '    if not lines: return\n'
                         '    k=int(lines[0].strip())%26\n'
                         "    text=lines[1] if len(lines)>1 else ''\n"
                         '    out=[]\n'
                         '    for ch in text:\n'
                         "        if 'a'<=ch<='z': out.append(chr((ord(ch)-97+k)%26+97))\n"
                         "        elif 'A'<=ch<='Z': out.append(chr((ord(ch)-65+k)%26+65))\n"
                         '        else: out.append(ch)\n'
                         "    print(''.join(out))\n"
                         'solve()\n'}},
        hints=['Shifting by 26 changes nothing, so reduce k first.',
 'Handle uppercase and lowercase letters with their own starting points.'],
    ),
    _p(
        'largest-row-sum',
        'Richest Row',
        'Easy',
        ['Arrays'],
        'Given a grid of integers, find the largest sum of any single row and print that sum.',
        'First line: rows cols. Next rows lines: cols space-separated integers each.',
        'Print the maximum row sum.',
        ['1 <= rows, cols <= 1000'],
        [{'explanation': 'Row sums are 6, 15 and 24, so the largest is 24.',
  'input': '3 3\n1 2 3\n4 5 6\n7 8 9',
  'output': '24'}],
        [{'input': '3 3\n1 2 3\n4 5 6\n7 8 9', 'output': '24'},
 {'input': '2 2\n-5 -1\n-2 -2', 'output': '-4'}],
        [{'input': '1 1\n42', 'output': '42'},
 {'input': '2 3\n10 0 0\n1 1 1', 'output': '10'},
 {'input': '3 2\n-1 -2\n-3 -4\n-5 -6', 'output': '-3'},
 {'input': '2 4\n1 1 1 1\n2 2 2 2', 'output': '8'}],
        company_tags=['E-commerce', 'Service'],
        editorial={'approach': 'Sum each row of the grid and track the largest total encountered. Initialise the '
             "best value with the first row's sum rather than zero, because all entries may be "
             'negative. After processing every row, print the best total.',
 'complexity': 'Time O(rows * cols), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    r,c=d[0],d[1]; vals=d[2:]\n'
                         '    best=None\n'
                         '    for i in range(r):\n'
                         '        s=sum(vals[i*c:(i+1)*c])\n'
                         '        if best is None or s>best: best=s\n'
                         '    print(best)\n'
                         'solve()\n'}},
        hints=["Compute each row's total separately.",
 'Keep the best total seen so far, starting from the first row.'],
    ),
    _p(
        'common-values-two-arrays',
        'Shared Values',
        'Easy',
        ['Arrays', 'Hash Map', 'Two Pointers'],
        ('Given two arrays, print the distinct values that appear in both, in increasing order. If there '
 'is no such value, print -1.'),
        'First line: n. Second line: n integers. Third line: m. Fourth line: m integers.',
        'Print the common distinct values in increasing order, or -1 if none.',
        ['1 <= n, m <= 100000'],
        [{'explanation': '2 and 4 appear in both arrays.',
  'input': '5\n1 2 2 3 4\n4\n2 4 4 6',
  'output': '2 4'}],
        [{'input': '5\n1 2 2 3 4\n4\n2 4 4 6', 'output': '2 4'},
 {'input': '3\n1 2 3\n2\n8 9', 'output': '-1'}],
        [{'input': '1\n5\n1\n5', 'output': '5'},
 {'input': '4\n-1 0 1 2\n4\n2 1 0 -1', 'output': '-1 0 1 2'},
 {'input': '3\n10 20 30\n3\n30 10 99', 'output': '10 30'},
 {'input': '2\n1 1\n2\n2 2', 'output': '-1'}],
        company_tags=['E-commerce', 'Product'],
        editorial={'approach': 'Build a set from each array so duplicates vanish and membership tests are constant '
             'time. Intersect the two sets to keep only values present in both, then sort the '
             'result for the required increasing order. Print -1 when the intersection is empty.',
 'complexity': 'Time O(n + m + k log k), Space O(n + m)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n=d[0]; a=set(d[1:1+n]); m=d[1+n]; b=set(d[2+n:2+n+m])\n'
                         '    common=sorted(a&b)\n'
                         "    print(' '.join(map(str,common)) if common else -1)\n"
                         'solve()\n'}},
        hints=['Membership in the second array is the key question for each value.',
 'Sets remove duplicates and make membership checks fast.'],
    ),
    _p(
        'longest-unique-substring',
        'Longest Stretch Without Repeats',
        'Medium',
        ['Strings', 'Hash Map', 'Two Pointers'],
        ('Given a string of lowercase letters, find the length of the longest contiguous substring in '
 'which no character repeats.'),
        'A single line containing the string.',
        'Print the length of the longest repeat-free substring.',
        ['1 <= length <= 100000'],
        [{'explanation': 'The substring abc has length 3 and no repeat-free substring is longer.',
  'input': 'abcabcbb',
  'output': '3'}],
        [{'input': 'abcabcbb', 'output': '3'}, {'input': 'bbbbb', 'output': '1'}],
        [{'input': 'a', 'output': '1'},
 {'input': 'pwwkew', 'output': '3'},
 {'input': 'abcdef', 'output': '6'},
 {'input': 'abba', 'output': '2'}],
        company_tags=['Product', 'Startup'],
        editorial={'approach': 'Slide a window over the string while remembering the last position of each '
             'character. If the current character was last seen inside the window, move the left '
             'edge to just after that previous occurrence so the window is repeat-free again. The '
             'window length after each step is a candidate answer, and the maximum over all steps '
             'is the result.',
 'complexity': 'Time O(n), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    s=sys.stdin.read().strip()\n'
                         '    last={}; left=0; best=0\n'
                         '    for i,ch in enumerate(s):\n'
                         '        if ch in last and last[ch]>=left:\n'
                         '            left=last[ch]+1\n'
                         '        last[ch]=i\n'
                         '        best=max(best,i-left+1)\n'
                         '    print(best)\n'
                         'solve()\n'}},
        hints=['Maintain a window that never contains a duplicate.',
 'When a character repeats, jump the left edge past its previous occurrence.'],
    ),
    _p(
        'container-most-water',
        'Widest Water Tank',
        'Medium',
        ['Arrays', 'Two Pointers', 'Greedy'],
        ('An array gives the heights of vertical walls standing at positions 0 to n-1. Choose two walls to '
 'form a container; the water it holds is limited by the shorter wall and equals that height '
 'multiplied by the distance between the walls. Print the maximum amount of water any pair can '
 'hold.'),
        'First line: n. Second line: n space-separated heights.',
        'Print the maximum water amount.',
        ['2 <= n <= 100000', '0 <= heights <= 10^9'],
        [{'explanation': 'Walls of height 8 and 7 at distance 7 hold 49 units.',
  'input': '9\n1 8 6 2 5 4 8 3 7',
  'output': '49'}],
        [{'input': '9\n1 8 6 2 5 4 8 3 7', 'output': '49'}, {'input': '2\n1 1', 'output': '1'}],
        [{'input': '5\n4 3 2 1 4', 'output': '16'},
 {'input': '3\n1 2 1', 'output': '2'},
 {'input': '6\n2 3 4 5 18 17', 'output': '17'},
 {'input': '4\n0 0 0 0', 'output': '0'}],
        company_tags=['Product', 'E-commerce'],
        editorial={'approach': 'Place pointers at both ends, giving the widest container, and record its area. The '
             'shorter wall limits the height, so moving that pointer inward is the only move that '
             'might find a taller limiting wall; moving the taller wall only shrinks the width. '
             'Repeat until the pointers meet, keeping the best area seen.',
 'complexity': 'Time O(n), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    a=d[1:1+d[0]]; i=0; j=len(a)-1; best=0\n'
                         '    while i<j:\n'
                         '        best=max(best,min(a[i],a[j])*(j-i))\n'
                         '        if a[i]<=a[j]: i+=1\n'
                         '        else: j-=1\n'
                         '    print(best)\n'
                         'solve()\n'}},
        hints=['Start with the widest possible pair of walls.',
 'Moving the taller wall inward can never help; move the shorter one.'],
    ),
    _p(
        'count-zero-sum-triplets',
        'Triplets That Cancel Out',
        'Medium',
        ['Arrays', 'Two Pointers', 'Sorting'],
        ('Count the number of index triplets i < j < k such that the three values at those positions sum '
 'to zero. Triplets are distinguished by their indices, so equal values at different positions '
 'count separately.'),
        'First line: n. Second line: n space-separated integers.',
        'Print the number of triplets whose values sum to zero.',
        ['3 <= n <= 2000', '-10^9 <= values <= 10^9'],
        [{'explanation': 'The triplets are (-1,0,1) using either -1, and (-1,-1,2): three in total.',
  'input': '6\n-1 0 1 2 -1 -4',
  'output': '3'}],
        [{'input': '6\n-1 0 1 2 -1 -4', 'output': '3'}, {'input': '3\n0 0 0', 'output': '1'}],
        [{'input': '4\n0 0 0 0', 'output': '4'},
 {'input': '5\n1 2 3 4 5', 'output': '0'},
 {'input': '6\n-2 -1 0 1 2 3', 'output': '3'},
 {'input': '7\n-1 -1 0 0 1 1 2', 'output': '9'}],
        company_tags=['Fintech', 'Product'],
        editorial={'approach': 'Sort the array, which does not change how many index triplets sum to zero. For each '
             'position as the first element, search the rest with two pointers moving towards each '
             'other for pairs summing to the negation of that element. When a pair matches, count '
             'whole runs of equal values at once so duplicates are counted correctly without '
             'enumerating every triplet.',
 'complexity': 'Time O(n^2), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    a=sorted(d[1:1+d[0]]); n=len(a); total=0\n'
                         '    for i in range(n-2):\n'
                         '        lo,hi=i+1,n-1; target=-a[i]\n'
                         '        while lo<hi:\n'
                         '            s=a[lo]+a[hi]\n'
                         '            if s<target: lo+=1\n'
                         '            elif s>target: hi-=1\n'
                         '            else:\n'
                         '                if a[lo]==a[hi]:\n'
                         '                    cnt=hi-lo+1; total+=cnt*(cnt-1)//2; break\n'
                         '                cl=1\n'
                         '                while lo+cl<hi and a[lo+cl]==a[lo]: cl+=1\n'
                         '                ch=1\n'
                         '                while hi-ch>lo and a[hi-ch]==a[hi]: ch+=1\n'
                         '                total+=cl*ch; lo+=cl; hi-=ch\n'
                         '    print(total)\n'
                         'solve()\n'}},
        hints=['Sorting makes it easy to hunt for pairs with a given sum.',
 'Fix the first element, then use two pointers for the remaining pair.'],
    ),
    _p(
        'coin-change-minimum',
        'Fewest Coins',
        'Medium',
        ['DP'],
        ('You have unlimited coins of given denominations. Print the smallest number of coins needed to '
 'make exactly the target amount, or -1 if it cannot be formed.'),
        'First line: n amount, where n is the number of denominations. Second line: n coin values.',
        'Print the minimum number of coins, or -1.',
        ['1 <= n <= 100', '0 <= amount <= 10000', '1 <= coin values <= 10000'],
        [{'explanation': '11 can be formed as 5 + 5 + 1 using three coins.',
  'input': '3 11\n1 2 5',
  'output': '3'}],
        [{'input': '3 11\n1 2 5', 'output': '3'}, {'input': '1 3\n2', 'output': '-1'}],
        [{'input': '3 0\n1 2 5', 'output': '0'},
 {'input': '2 7\n3 4', 'output': '2'},
 {'input': '4 27\n1 5 10 25', 'output': '3'},
 {'input': '3 6\n2 3 4', 'output': '2'}],
        company_tags=['Fintech', 'E-commerce'],
        editorial={'approach': 'Let dp[x] be the fewest coins that make amount x, with dp[0] = 0 and everything else '
             'initially impossible. For each amount from 1 upwards, try every coin not exceeding '
             'it and combine that coin with the optimal answer for the remainder. If dp[amount] '
             'stays impossible, print -1.',
 'complexity': 'Time O(n * amount), Space O(amount)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n,amount=d[0],d[1]; coins=d[2:2+n]\n'
                         '    INF=10**9; dp=[INF]*(amount+1); dp[0]=0\n'
                         '    for x in range(1,amount+1):\n'
                         '        for c in coins:\n'
                         '            if c<=x and dp[x-c]+1<dp[x]: dp[x]=dp[x-c]+1\n'
                         '    print(dp[amount] if dp[amount]<INF else -1)\n'
                         'solve()\n'}},
        hints=['Build answers for smaller amounts before larger ones.',
 'The best way to make x uses one coin plus the best way to make the rest.'],
    ),
    _p(
        'min-cost-climbing-stairs',
        'Cheapest Way Up',
        'Medium',
        ['DP'],
        ('Each step of a staircase has a cost to step on it. You may start on step 0 or step 1, and from '
 'any step you may climb one or two steps. Print the minimum total cost to reach beyond the top '
 'step. The cost of a step is paid when you step on it.'),
        'First line: n. Second line: n space-separated costs.',
        'Print the minimum total cost to get past the top.',
        ['2 <= n <= 100000', '0 <= costs <= 1000'],
        [{'explanation': 'Start on step 1 paying 15, then jump straight past the top.',
  'input': '3\n10 15 20',
  'output': '15'}],
        [{'input': '3\n10 15 20', 'output': '15'},
 {'input': '10\n1 100 1 1 1 100 1 1 100 1', 'output': '6'}],
        [{'input': '2\n5 7', 'output': '5'},
 {'input': '4\n0 0 0 0', 'output': '0'},
 {'input': '5\n5 1 5 1 5', 'output': '2'},
 {'input': '6\n10 20 30 40 50 60', 'output': '90'}],
        company_tags=['Startup', 'Product'],
        editorial={'approach': 'Let dp[i] be the cheapest cost to stand on step i: its own cost plus the cheaper of '
             'dp[i-1] and dp[i-2], with the first two steps costing just themselves since you may '
             'start there. The finish is one or two steps past the last step, so the answer is the '
             'cheaper of the final two dp values. Only the last two values are needed, giving '
             'constant extra space.',
 'complexity': 'Time O(n), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    a=d[1:1+d[0]]\n'
                         '    if len(a)==1: print(a[0]); return\n'
                         '    prev2,prev1=a[0],a[1]\n'
                         '    for x in a[2:]:\n'
                         '        prev2,prev1=prev1,x+min(prev1,prev2)\n'
                         '    print(min(prev1,prev2))\n'
                         'solve()\n'}},
        hints=['The cheapest way to reach a step comes from one or two steps below.',
 'Keep only the last two answers as you climb.'],
    ),
    _p(
        'longest-increasing-subsequence',
        'Longest Rising Run',
        'Medium',
        ['DP', 'Binary Search'],
        ('Given an array, find the length of the longest subsequence (not necessarily contiguous) whose '
 'values are strictly increasing.'),
        'First line: n. Second line: n space-separated integers.',
        'Print the length of the longest strictly increasing subsequence.',
        ['1 <= n <= 100000'],
        [{'explanation': 'One longest subsequence is 2, 3, 7, 101 with length 4.',
  'input': '8\n10 9 2 5 3 7 101 18',
  'output': '4'}],
        [{'input': '8\n10 9 2 5 3 7 101 18', 'output': '4'}, {'input': '6\n0 1 0 3 2 3', 'output': '4'}],
        [{'input': '1\n7', 'output': '1'},
 {'input': '5\n5 4 3 2 1', 'output': '1'},
 {'input': '6\n1 2 3 4 5 6', 'output': '6'},
 {'input': '7\n3 1 2 1 8 5 6', 'output': '4'}],
        company_tags=['Product', 'Fintech'],
        editorial={'approach': 'Maintain an array tails where tails[l] is the smallest possible last value of an '
             'increasing subsequence of length l+1. For each value, binary search for the first '
             'tail greater than or equal to it and replace that entry, or append if it extends '
             'every length. The final size of tails is the answer, because a smaller tail is '
             'always at least as good for future extensions.',
 'complexity': 'Time O(n log n), Space O(n)',
 'reference': {'python': 'import sys, bisect\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    a=d[1:1+d[0]]; tails=[]\n'
                         '    for x in a:\n'
                         '        i=bisect.bisect_left(tails,x)\n'
                         '        if i==len(tails): tails.append(x)\n'
                         '        else: tails[i]=x\n'
                         '    print(len(tails))\n'
                         'solve()\n'}},
        hints=['For each possible length, remember the smallest possible ending value.',
 'Binary search finds where each new value extends or improves a length.'],
    ),
    _p(
        'knapsack-max-value',
        'Pack the Bag',
        'Medium',
        ['DP'],
        ('You have a bag with a weight capacity and a set of items, each with a weight and a value. Each '
 'item can be taken at most once. Print the maximum total value that fits within the capacity.'),
        'First line: n capacity. Second line: n weights. Third line: n values.',
        'Print the maximum total value.',
        ['1 <= n <= 200', '0 <= capacity <= 10000'],
        [{'explanation': 'Taking the items of weight 2 and 3 gives value 7, the best fit.',
  'input': '3 5\n2 3 4\n3 4 5',
  'output': '7'}],
        [{'input': '3 5\n2 3 4\n3 4 5', 'output': '7'}, {'input': '2 1\n2 3\n10 20', 'output': '0'}],
        [{'input': '1 10\n5\n7', 'output': '7'},
 {'input': '4 10\n2 3 4 5\n3 4 5 6', 'output': '13'},
 {'input': '3 0\n1 1 1\n5 5 5', 'output': '0'},
 {'input': '5 15\n1 2 3 4 5\n10 20 30 40 50', 'output': '150'}],
        company_tags=['E-commerce', 'Startup'],
        editorial={'approach': 'Let dp[c] be the best value achievable with capacity c using the items considered so '
             'far. For each item, update dp from high capacity to low: taking the item gives '
             'dp[c-weight] + value, and backwards order guarantees the item is not reused within '
             'its own update. The answer is dp[capacity] after all items.',
 'complexity': 'Time O(n * capacity), Space O(capacity)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n,cap=d[0],d[1]; w=d[2:2+n]; v=d[2+n:2+2*n]\n'
                         '    dp=[0]*(cap+1)\n'
                         '    for i in range(n):\n'
                         '        for c in range(cap,w[i]-1,-1):\n'
                         '            cand=dp[c-w[i]]+v[i]\n'
                         '            if cand>dp[c]: dp[c]=cand\n'
                         '    print(dp[cap])\n'
                         'solve()\n'}},
        hints=['Decide item by item whether taking it beats leaving it.',
 'Process capacities backwards so each item is used at most once.'],
    ),
    _p(
        'edit-distance-words',
        'Fix the Word',
        'Medium',
        ['DP', 'Strings'],
        ('Given two lowercase words, print the minimum number of single-character edits (insert a '
 'character, delete a character, or replace a character) needed to turn the first word into the '
 'second.'),
        'First line: first word. Second line: second word.',
        'Print the minimum number of edits.',
        ['1 <= word lengths <= 500'],
        [{'explanation': 'horse becomes rorse, then rose, then ros: three edits.',
  'input': 'horse\nros',
  'output': '3'}],
        [{'input': 'horse\nros', 'output': '3'}, {'input': 'abc\nabc', 'output': '0'}],
        [{'input': 'a\nb', 'output': '1'},
 {'input': 'kitten\nsitting', 'output': '3'},
 {'input': 'flaw\nlawn', 'output': '2'},
 {'input': 'abc\ndef', 'output': '3'}],
        company_tags=['Product', 'Startup'],
        editorial={'approach': 'Let dp[i][j] be the edit distance between the first i characters of one word and the '
             'first j of the other. If the last characters match, the distance equals '
             'dp[i-1][j-1]; otherwise it is one plus the cheapest of deleting, inserting, or '
             'replacing. Filling the table row by row, keeping only the previous row, gives the '
             'answer in the final cell.',
 'complexity': 'Time O(n * m), Space O(m)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    lines=[l.strip() for l in sys.stdin.read().splitlines() if '
                         "l.strip()!='']\n"
                         '    if len(lines)<2: print(0); return\n'
                         '    a,b=lines[0],lines[1]\n'
                         '    prev=list(range(len(b)+1))\n'
                         '    for i,ca in enumerate(a,1):\n'
                         '        cur=[i]+[0]*len(b)\n'
                         '        for j,cb in enumerate(b,1):\n'
                         '            cur[j]=prev[j-1] if ca==cb else '
                         '1+min(prev[j],cur[j-1],prev[j-1])\n'
                         '        prev=cur\n'
                         '    print(prev[len(b)])\n'
                         'solve()\n'}},
        hints=['Compare prefixes of the two words and build up.',
 'Matching last characters need no edit; otherwise try all three operations.'],
    ),
    _p(
        'count-islands-grid',
        'Count the Islands',
        'Medium',
        ['Graphs', 'DFS', 'BFS'],
        ('A grid contains 1 for land and 0 for water. Land cells connected up, down, left or right form '
 'one island. Print how many islands the grid contains.'),
        'First line: rows cols. Next rows lines: strings of 0 and 1 characters of length cols.',
        'Print the number of islands.',
        ['1 <= rows, cols <= 300'],
        [{'explanation': 'All the land is connected into a single island.',
  'input': '4 5\n11110\n11010\n11000\n00000',
  'output': '1'}],
        [{'input': '4 5\n11110\n11010\n11000\n00000', 'output': '1'},
 {'input': '3 3\n101\n010\n101', 'output': '5'}],
        [{'input': '1 1\n0', 'output': '0'},
 {'input': '1 1\n1', 'output': '1'},
 {'input': '3 4\n1100\n1100\n0011', 'output': '2'},
 {'input': '2 5\n10001\n10001', 'output': '2'}],
        company_tags=['Product', 'E-commerce'],
        editorial={'approach': 'Scan every cell; when an unvisited land cell is found, it begins a new island, so '
             'increment the count and flood-fill from it with DFS or BFS, marking all connected '
             'land as visited. Water and visited cells are skipped. Each cell is processed a '
             'constant number of times, so the scan is linear in the grid size.',
 'complexity': 'Time O(rows * cols), Space O(rows * cols)',
 'reference': {'python': 'import sys\n'
                         'sys.setrecursionlimit(1000000)\n'
                         'def solve():\n'
                         '    lines=sys.stdin.read().splitlines()\n'
                         '    if not lines: return\n'
                         '    r,c=map(int,lines[0].split())\n'
                         '    grid=[list(lines[1+i].strip()) for i in range(r)]\n'
                         '    count=0\n'
                         '    for i in range(r):\n'
                         '        for j in range(c):\n'
                         "            if grid[i][j]=='1':\n"
                         '                count+=1\n'
                         "                stack=[(i,j)]; grid[i][j]='0'\n"
                         '                while stack:\n'
                         '                    x,y=stack.pop()\n'
                         '                    for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):\n'
                         '                        nx,ny=x+dx,y+dy\n'
                         "                        if 0<=nx<r and 0<=ny<c and grid[nx][ny]=='1':\n"
                         "                            grid[nx][ny]='0'; stack.append((nx,ny))\n"
                         '    print(count)\n'
                         'solve()\n'}},
        hints=['Every unvisited land cell starts a new island.',
 'Flood-fill from it to mark the whole island as visited.'],
    ),
    _p(
        'course-order-possible',
        'Can Every Course Be Taken?',
        'Medium',
        ['Graphs', 'DFS'],
        ('There are n courses numbered 0 to n-1 and m requirements. Each requirement u v means course u '
 'must be completed before course v. Print YES if an ordering of all courses respecting every '
 'requirement exists, otherwise print NO.'),
        'First line: n m. Next m lines: u v meaning u before v.',
        'Print YES if a valid ordering exists, otherwise NO.',
        ['1 <= n <= 100000', '0 <= m <= 200000'],
        [{'explanation': 'Take course 0 first, then course 1.', 'input': '2 1\n0 1', 'output': 'YES'}],
        [{'input': '2 1\n0 1', 'output': 'YES'}, {'input': '2 2\n0 1\n1 0', 'output': 'NO'}],
        [{'input': '1 0', 'output': 'YES'},
 {'input': '4 3\n0 1\n1 2\n2 3', 'output': 'YES'},
 {'input': '3 3\n0 1\n1 2\n2 0', 'output': 'NO'},
 {'input': '5 4\n0 2\n1 2\n2 3\n2 4', 'output': 'YES'}],
        company_tags=['Startup', 'Product'],
        editorial={'approach': "Model the requirements as directed edges and compute each course's indegree, the "
             'number of unmet prerequisites. Repeatedly remove a course with indegree zero, '
             "reducing its successors' indegrees, as in Kahn's algorithm. If every course gets "
             'removed, a valid order exists; any leftover courses are trapped in a cycle.',
 'complexity': 'Time O(n + m), Space O(n + m)',
 'reference': {'python': 'import sys\n'
                         'from collections import deque\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n,m=d[0],d[1]; vals=d[2:]\n'
                         '    adj=[[] for _ in range(n)]; indeg=[0]*n\n'
                         '    for i in range(m):\n'
                         '        u,v=vals[2*i],vals[2*i+1]\n'
                         '        adj[u].append(v); indeg[v]+=1\n'
                         '    q=deque(i for i in range(n) if indeg[i]==0); done=0\n'
                         '    while q:\n'
                         '        u=q.popleft(); done+=1\n'
                         '        for v in adj[u]:\n'
                         '            indeg[v]-=1\n'
                         '            if indeg[v]==0: q.append(v)\n'
                         "    print('YES' if done==n else 'NO')\n"
                         'solve()\n'}},
        hints=['A valid ordering exists exactly when the requirements contain no cycle.',
 'Repeatedly take a course whose requirements are all already satisfied.'],
    ),
    _p(
        'kth-largest-element',
        'K-th Biggest',
        'Medium',
        ['Heap', 'Sorting', 'Arrays'],
        ('Given an array and a value k, print the k-th largest element, counting duplicates separately. '
 'For example, in [5, 5, 1] the 2nd largest is 5.'),
        'First line: n k. Second line: n space-separated integers.',
        'Print the k-th largest element.',
        ['1 <= k <= n <= 100000'],
        [{'explanation': 'Sorted descending the array is 6, 5, 4, 3, 2, 1, so the 2nd largest is 5.',
  'input': '6 2\n3 2 1 5 6 4',
  'output': '5'}],
        [{'input': '6 2\n3 2 1 5 6 4', 'output': '5'}, {'input': '3 2\n5 5 1', 'output': '5'}],
        [{'input': '1 1\n9', 'output': '9'},
 {'input': '5 5\n5 4 3 2 1', 'output': '1'},
 {'input': '5 1\n5 4 3 2 1', 'output': '5'},
 {'input': '7 3\n7 10 4 3 20 15 1', 'output': '10'}],
        company_tags=['Product', 'Fintech'],
        editorial={'approach': 'Keep a min-heap holding the k largest values seen so far. Push each new value, and '
             'whenever the heap grows beyond k, pop its smallest element. At the end the heap '
             'contains exactly the top k values, and its minimum is the k-th largest.',
 'complexity': 'Time O(n log k), Space O(k)',
 'reference': {'python': 'import sys, heapq\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n,k=d[0],d[1]; a=d[2:2+n]\n'
                         '    heap=[]\n'
                         '    for x in a:\n'
                         '        heapq.heappush(heap,x)\n'
                         '        if len(heap)>k: heapq.heappop(heap)\n'
                         '    print(heap[0])\n'
                         'solve()\n'}},
        hints=['You only need to remember the k largest values seen so far.',
 'A min-heap of size k keeps the smallest of them on top.'],
    ),
    _p(
        'top-k-frequent-values',
        'Most Frequent First',
        'Medium',
        ['Hash Map', 'Heap', 'Sorting'],
        ('Given an array and a value k, print the k most frequent distinct values. Order them by '
 'decreasing frequency, breaking ties by smaller value first. The array contains at least k '
 'distinct values.'),
        'First line: n k. Second line: n space-separated integers.',
        'Print k values separated by spaces, in the order described.',
        ['1 <= k <= n <= 100000'],
        [{'explanation': '1 appears three times and 2 appears twice, so they come first.',
  'input': '6 2\n1 1 1 2 2 3',
  'output': '1 2'}],
        [{'input': '6 2\n1 1 1 2 2 3', 'output': '1 2'}, {'input': '5 2\n4 4 5 5 6', 'output': '4 5'}],
        [{'input': '3 1\n9 9 9', 'output': '9'},
 {'input': '6 3\n3 3 2 2 1 1', 'output': '1 2 3'},
 {'input': '4 4\n40 30 20 10', 'output': '10 20 30 40'},
 {'input': '8 2\n-1 -1 -1 2 2 3 3 3', 'output': '-1 3'}],
        company_tags=['E-commerce', 'Product'],
        editorial={'approach': 'Count how often each distinct value occurs with a hash map. Then order the distinct '
             'values by decreasing frequency, using the value itself as the tie-breaker so the '
             'output is fully determined. Print the first k values in that order.',
 'complexity': 'Time O(n + d log d) where d is the number of distinct values, Space O(n)',
 'reference': {'python': 'import sys\n'
                         'from collections import Counter\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n,k=d[0],d[1]; a=d[2:2+n]\n'
                         '    c=Counter(a)\n'
                         '    ranked=sorted(c.items(),key=lambda kv:(-kv[1],kv[0]))\n'
                         "    print(' '.join(str(v) for v,_ in ranked[:k]))\n"
                         'solve()\n'}},
        hints=['Count frequencies before ranking anything.',
 'Sort distinct values by frequency descending, then value ascending.'],
    ),
    _p(
        'daily-temperature-waits',
        'Warmer Days Ahead',
        'Medium',
        ['Stack', 'Arrays'],
        ('Given daily temperatures, for each day print how many days you must wait until a strictly warmer '
 'day. If no warmer day ever comes, print 0 for that day.'),
        'First line: n. Second line: n space-separated temperatures.',
        'Print n integers separated by spaces: the waiting time for each day.',
        ['1 <= n <= 100000'],
        [{'explanation': 'The first day waits one day for 74, and so on.',
  'input': '8\n73 74 75 71 69 72 76 73',
  'output': '1 1 4 2 1 1 0 0'}],
        [{'input': '8\n73 74 75 71 69 72 76 73', 'output': '1 1 4 2 1 1 0 0'},
 {'input': '4\n30 40 50 60', 'output': '1 1 1 0'}],
        [{'input': '1\n25', 'output': '0'},
 {'input': '4\n60 50 40 30', 'output': '0 0 0 0'},
 {'input': '5\n70 70 70 71 70', 'output': '3 2 1 0 0'},
 {'input': '6\n1 3 2 4 3 5', 'output': '1 2 1 2 1 0'}],
        company_tags=['Startup', 'Product'],
        editorial={'approach': 'Scan the days while keeping a stack of indices whose temperatures are decreasing and '
             "still unresolved. When today's temperature is warmer than the day on top of the "
             "stack, that day's wait ends today, so pop it and record the distance. Push today and "
             'continue; days left on the stack at the end get zero.',
 'complexity': 'Time O(n), Space O(n)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    a=d[1:1+d[0]]; ans=[0]*len(a); stack=[]\n'
                         '    for i,x in enumerate(a):\n'
                         '        while stack and a[stack[-1]]<x:\n'
                         '            j=stack.pop(); ans[j]=i-j\n'
                         '        stack.append(i)\n'
                         "    print(' '.join(map(str,ans)))\n"
                         'solve()\n'}},
        hints=['Days still waiting for warmth can be kept in a stack.',
 'A new warmer day resolves every cooler day waiting on the stack.'],
    ),
    _p(
        'sliding-window-maximum',
        'Window Peaks',
        'Medium',
        ['Queue', 'Arrays', 'Heap'],
        ('Given an array and a window size k, consider every contiguous window of k elements as it slides '
 'from left to right. Print the maximum element of each window, in order.'),
        'First line: n k. Second line: n space-separated integers.',
        "Print n-k+1 integers separated by spaces: each window's maximum.",
        ['1 <= k <= n <= 100000'],
        [{'explanation': 'Window maximums are 3, 3, 5, 5, 6, 7.',
  'input': '8 3\n1 3 -1 -3 5 3 6 7',
  'output': '3 3 5 5 6 7'}],
        [{'input': '8 3\n1 3 -1 -3 5 3 6 7', 'output': '3 3 5 5 6 7'},
 {'input': '4 1\n9 2 7 4', 'output': '9 2 7 4'}],
        [{'input': '5 5\n1 2 3 4 5', 'output': '5'},
 {'input': '6 2\n5 4 3 2 1 0', 'output': '5 4 3 2 1'},
 {'input': '5 3\n2 2 2 2 2', 'output': '2 2 2'},
 {'input': '7 4\n10 1 1 1 1 1 20', 'output': '10 1 1 20'}],
        company_tags=['Product', 'Fintech'],
        editorial={'approach': 'Maintain a deque of indices whose values are decreasing, so its front always holds '
             "the current window's maximum. Before adding a new element, drop smaller elements "
             'from the back since they can never win while the new element is present, and drop '
             'the front if it has slid out of the window. Once the first full window forms, record '
             'the front value at each step.',
 'complexity': 'Time O(n), Space O(k)',
 'reference': {'python': 'import sys\n'
                         'from collections import deque\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n,k=d[0],d[1]; a=d[2:2+n]\n'
                         '    dq=deque(); out=[]\n'
                         '    for i,x in enumerate(a):\n'
                         '        while dq and dq[0]<=i-k: dq.popleft()\n'
                         '        while dq and a[dq[-1]]<=x: dq.pop()\n'
                         '        dq.append(i)\n'
                         '        if i>=k-1: out.append(a[dq[0]])\n'
                         "    print(' '.join(map(str,out)))\n"
                         'solve()\n'}},
        hints=['Smaller elements behind a bigger one can never become a window maximum.',
 'Keep candidate indices in a deque with decreasing values.'],
    ),
    _p(
        'search-rotated-array',
        'Search the Rotated Array',
        'Medium',
        ['Binary Search', 'Arrays'],
        ('A strictly increasing array was rotated at some unknown pivot, so it consists of two increasing '
 'runs. Given such an array and a target, print the index of the target or -1 if it is absent. '
 'Indices are 0-based and all values are distinct.'),
        'First line: n. Second line: n space-separated integers. Third line: target.',
        'Print the index of the target, or -1.',
        ['1 <= n <= 100000'],
        [{'explanation': 'The value 0 sits at index 4.', 'input': '7\n4 5 6 7 0 1 2\n0', 'output': '4'}],
        [{'input': '7\n4 5 6 7 0 1 2\n0', 'output': '4'}, {'input': '5\n1 2 3 4 5\n6', 'output': '-1'}],
        [{'input': '1\n1\n1', 'output': '0'},
 {'input': '6\n6 1 2 3 4 5\n6', 'output': '0'},
 {'input': '6\n6 1 2 3 4 5\n5', 'output': '5'},
 {'input': '8\n30 40 50 10 20 25 27 29\n27', 'output': '6'}],
        company_tags=['Product', 'Service'],
        editorial={'approach': 'Binary search still works because in any interval, at least one half is sorted. '
             'Compare the midpoint with the ends to identify the sorted half, then check whether '
             "the target falls within that half's value range. If it does, search there; otherwise "
             'search the other half, halving the range each step.',
 'complexity': 'Time O(log n), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n=d[0]; a=d[1:1+n]; t=d[1+n]\n'
                         '    lo,hi=0,n-1\n'
                         '    while lo<=hi:\n'
                         '        mid=(lo+hi)//2\n'
                         '        if a[mid]==t: print(mid); return\n'
                         '        if a[lo]<=a[mid]:\n'
                         '            if a[lo]<=t<a[mid]: hi=mid-1\n'
                         '            else: lo=mid+1\n'
                         '        else:\n'
                         '            if a[mid]<t<=a[hi]: lo=mid+1\n'
                         '            else: hi=mid-1\n'
                         '    print(-1)\n'
                         'solve()\n'}},
        hints=['At least one half of any search range is still perfectly sorted.',
 'Check whether the target lies inside the sorted half to decide where to go.'],
    ),
    _p(
        'merge-overlapping-intervals',
        'Merge the Bookings',
        'Medium',
        ['Greedy', 'Sorting', 'Arrays'],
        ('Given a set of intervals [start, end] with start <= end, merge all overlapping or touching '
 'intervals into disjoint intervals. Print the merged intervals in increasing order of start, one '
 'per line as start end.'),
        'First line: n. Next n lines: start end.',
        'Print each merged interval on its own line as start end.',
        ['1 <= n <= 100000'],
        [{'explanation': 'The first two intervals overlap and merge into 1 6.',
  'input': '4\n1 3\n2 6\n8 10\n15 18',
  'output': '1 6\n8 10\n15 18'}],
        [{'input': '4\n1 3\n2 6\n8 10\n15 18', 'output': '1 6\n8 10\n15 18'},
 {'input': '2\n1 4\n4 5', 'output': '1 5'}],
        [{'input': '1\n5 5', 'output': '5 5'},
 {'input': '3\n5 7\n1 2\n2 4', 'output': '1 4\n5 7'},
 {'input': '4\n1 10\n2 3\n4 5\n11 12', 'output': '1 10\n11 12'},
 {'input': '5\n0 2\n3 5\n4 6\n7 8\n8 9', 'output': '0 2\n3 6\n7 9'}],
        company_tags=['E-commerce', 'Startup'],
        editorial={'approach': 'Sort the intervals by start, then sweep through them keeping one current merged '
             'interval. If the next interval starts at or before the current end, it overlaps or '
             'touches, so extend the current end to the larger of the two. Otherwise the current '
             'interval is finished and a new one begins.',
 'complexity': 'Time O(n log n), Space O(n)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n=d[0]; vals=d[1:]\n'
                         '    iv=sorted((vals[2*i],vals[2*i+1]) for i in range(n))\n'
                         '    merged=[]\n'
                         '    for s,e in iv:\n'
                         '        if merged and s<=merged[-1][1]:\n'
                         '            if e>merged[-1][1]: merged[-1][1]=e\n'
                         '        else:\n'
                         '            merged.append([s,e])\n'
                         "    print('\\n'.join(f'{s} {e}' for s,e in merged))\n"
                         'solve()\n'}},
        hints=['Sorting by start brings overlapping intervals next to each other.',
 'Extend the current interval whenever the next one starts inside it.'],
    ),
    _p(
        'minimum-jumps-to-end',
        'Fewest Leaps',
        'Medium',
        ['Greedy', 'Arrays', 'BFS'],
        ('You stand at index 0 of an array. From index i you may jump forward to any index up to i + a[i]. '
 'Print the minimum number of jumps needed to reach the last index, or -1 if it is unreachable.'),
        'First line: n. Second line: n space-separated non-negative integers.',
        'Print the minimum number of jumps, or -1.',
        ['1 <= n <= 100000'],
        [{'explanation': 'Jump from index 0 to 1, then from 1 to the end: two jumps.',
  'input': '5\n2 3 1 1 4',
  'output': '2'}],
        [{'input': '5\n2 3 1 1 4', 'output': '2'}, {'input': '3\n1 0 1', 'output': '-1'}],
        [{'input': '1\n0', 'output': '0'},
 {'input': '5\n3 2 1 0 4', 'output': '-1'},
 {'input': '6\n2 3 0 1 4 1', 'output': '3'},
 {'input': '4\n1 1 1 1', 'output': '3'}],
        company_tags=['Startup', 'Product'],
        editorial={'approach': 'Sweep left to right tracking the farthest index reachable with the jumps used so far '
             'and the farthest reachable with one extra jump. When the sweep passes the current '
             "jump's boundary, spend another jump and extend the boundary. If the boundary stops "
             'growing before the end, the last index is unreachable.',
 'complexity': 'Time O(n), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    a=d[1:1+d[0]]; n=len(a)\n'
                         '    if n<=1: print(0); return\n'
                         '    jumps=0; cur_end=0; far=0\n'
                         '    for i in range(n-1):\n'
                         '        far=max(far,i+a[i])\n'
                         '        if i==cur_end:\n'
                         '            jumps+=1; cur_end=far\n'
                         '            if cur_end>=n-1: print(jumps); return\n'
                         '            if cur_end<=i: print(-1); return\n'
                         '    print(jumps if cur_end>=n-1 else -1)\n'
                         'solve()\n'}},
        hints=['Think level by level: how far can one more jump reach?',
 "Track the farthest reach within the current jump's range."],
    ),
    _p(
        'binary-tree-max-depth',
        'How Deep Is the Tree?',
        'Medium',
        ['Trees', 'BFS', 'DFS'],
        ('A binary tree is given in level order as space-separated integers, where -1 marks a missing node '
 'and children of missing nodes are not listed. Print the maximum depth of the tree: the number of '
 'nodes on the longest path from the root down to a leaf. An empty tree (just -1) has depth 0.'),
        'A single line of space-separated integers in level order, with -1 for missing nodes.',
        'Print the maximum depth.',
        ['1 <= number of tokens <= 100000'],
        [{'explanation': 'The longest root-to-leaf path has three nodes.',
  'input': '3 9 20 -1 -1 15 7',
  'output': '3'}],
        [{'input': '3 9 20 -1 -1 15 7', 'output': '3'}, {'input': '-1', 'output': '0'}],
        [{'input': '1', 'output': '1'},
 {'input': '1 2 -1 3', 'output': '3'},
 {'input': '1 2 3 4 5 6 7', 'output': '3'},
 {'input': '1 -1 2 -1 3', 'output': '3'}],
        company_tags=['Product', 'Service'],
        editorial={'approach': 'First rebuild the tree from the level-order tokens using a queue: each non-missing '
             'node consumes the next two tokens as its children. Then a depth-first search '
             "computes each node's depth as one plus the larger of its children's depths, with "
             "missing nodes contributing zero. The root's value is the answer.",
 'complexity': 'Time O(n), Space O(n)',
 'reference': {'python': 'import sys\n'
                         'sys.setrecursionlimit(1000000)\n'
                         'from collections import deque\n'
                         'def solve():\n'
                         '    toks=list(map(int,sys.stdin.read().split()))\n'
                         '    if not toks or toks[0]==-1: print(0); return\n'
                         '    nodes=[[toks[0],None,None]]; q=deque([0]); i=1\n'
                         '    while q and i<len(toks):\n'
                         '        idx=q.popleft()\n'
                         '        for side in (1,2):\n'
                         '            if i>=len(toks): break\n'
                         '            val=toks[i]; i+=1\n'
                         '            if val!=-1:\n'
                         '                nodes.append([val,None,None])\n'
                         '                nodes[idx][side]=len(nodes)-1\n'
                         '                q.append(len(nodes)-1)\n'
                         '    def depth(idx):\n'
                         '        if idx is None: return 0\n'
                         '        return 1+max(depth(nodes[idx][1]),depth(nodes[idx][2]))\n'
                         '    print(depth(0))\n'
                         'solve()\n'}},
        hints=['Rebuild the tree level by level from the token stream.',
 "Depth-first search returns one plus the deeper child's depth."],
    ),
    _p(
        'linked-list-has-cycle',
        'Loop in the Chain?',
        'Medium',
        ['Linked List', 'Hash Map'],
        ('A linked list has n nodes numbered 0 to n-1, starting at node 0. You are given, for each node, '
 'the index of the next node, or -1 if it points nowhere. Print YES if following next pointers '
 'from the start eventually revisits a node, otherwise print NO.'),
        'First line: n. Second line: n integers, the next index of each node or -1.',
        'Print YES if there is a cycle reachable from node 0, otherwise NO.',
        ['1 <= n <= 100000'],
        [{'explanation': 'Following the pointers revisits node 1, so there is a cycle.',
  'input': '4\n1 2 3 1',
  'output': 'YES'}],
        [{'input': '4\n1 2 3 1', 'output': 'YES'}, {'input': '3\n1 2 -1', 'output': 'NO'}],
        [{'input': '1\n-1', 'output': 'NO'},
 {'input': '1\n0', 'output': 'YES'},
 {'input': '5\n1 2 3 4 2', 'output': 'YES'},
 {'input': '4\n1 2 -1 0', 'output': 'NO'}],
        company_tags=['Product', 'Service'],
        editorial={'approach': 'Follow next pointers from node 0, recording each visited node in a set. If the walk '
             'reaches -1, the list ends and there is no cycle. If it arrives at a node already in '
             'the set, the pointers loop, so print YES.',
 'complexity': 'Time O(n), Space O(n)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n=d[0]; nxt=d[1:1+n]\n'
                         '    seen=set(); cur=0\n'
                         '    while cur!=-1:\n'
                         "        if cur in seen: print('YES'); return\n"
                         '        seen.add(cur); cur=nxt[cur]\n'
                         "    print('NO')\n"
                         'solve()\n'}},
        hints=['Walk the chain and remember every node you have visited.',
 'Meeting a node twice means the chain loops forever.'],
    ),
    _p(
        'subarrays-sum-to-k',
        'Subarrays Hitting the Target',
        'Medium',
        ['Arrays', 'Hash Map'],
        ('Given an array of integers (which may be negative) and a target k, count the contiguous '
 'subarrays whose elements sum to exactly k.'),
        'First line: n k. Second line: n space-separated integers.',
        'Print the number of subarrays summing to k.',
        ['1 <= n <= 100000'],
        [{'explanation': 'The first two and last two elements each sum to 2.',
  'input': '3 2\n1 1 1',
  'output': '2'}],
        [{'input': '3 2\n1 1 1', 'output': '2'}, {'input': '3 3\n1 2 3', 'output': '2'}],
        [{'input': '1 0\n0', 'output': '1'},
 {'input': '5 0\n1 -1 1 -1 1', 'output': '6'},
 {'input': '4 6\n1 2 3 4', 'output': '1'},
 {'input': '6 5\n5 5 5 5 5 5', 'output': '6'}],
        company_tags=['Fintech', 'Product'],
        editorial={'approach': 'Track the running prefix sum and a frequency map of prefix sums seen so far, seeded '
             'with zero occurring once. A subarray ending at the current position sums to k '
             'exactly when an earlier prefix sum equals the current sum minus k, so add that '
             'frequency to the answer. Then record the current prefix sum and move on.',
 'complexity': 'Time O(n), Space O(n)',
 'reference': {'python': 'import sys\n'
                         'from collections import Counter\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n,k=d[0],d[1]; a=d[2:2+n]\n'
                         '    freq=Counter({0:1}); s=0; total=0\n'
                         '    for x in a:\n'
                         '        s+=x; total+=freq[s-k]; freq[s]+=1\n'
                         '    print(total)\n'
                         'solve()\n'}},
        hints=['A subarray sum is the difference of two prefix sums.',
 'Count how often each earlier prefix sum equals current sum minus k.'],
    ),
    _p(
        'median-two-sorted-arrays',
        'Median of Two Sorted Arrays',
        'Hard',
        ['Binary Search', 'Arrays'],
        ('Two arrays are each sorted in non-decreasing order. Find the median of all their elements '
 'combined. If the median is a whole number print it as an integer; if it falls halfway between '
 'two integers print it with one decimal place, for example 2.5.'),
        'First line: n. Second line: n sorted integers. Third line: m. Fourth line: m sorted integers.',
        'Print the median as an integer or with exactly one decimal place (.5).',
        ['1 <= n, m <= 100000'],
        [{'explanation': 'Combined sorted values are 1, 2, 3, so the median is 2.',
  'input': '2\n1 3\n1\n2',
  'output': '2'}],
        [{'input': '2\n1 3\n1\n2', 'output': '2'}, {'input': '2\n1 2\n2\n3 4', 'output': '2.5'}],
        [{'input': '1\n5\n1\n5', 'output': '5'},
 {'input': '3\n1 2 3\n3\n4 5 6', 'output': '3.5'},
 {'input': '1\n-10\n2\n0 10', 'output': '0'},
 {'input': '4\n1 3 5 7\n4\n2 4 6 8', 'output': '4.5'}],
        company_tags=['Product', 'Fintech'],
        editorial={'approach': 'Binary search a split point in the smaller array, taking the complementary number of '
             'elements from the other array so the left halves together hold half of all elements. '
             'The split is correct when the largest left element of each array is at most the '
             'smallest right element of the other. The median then comes from the boundary values: '
             'the maximum of the left side for odd totals, or the average of the two middle values '
             'for even totals.',
 'complexity': 'Time O(log(min(n, m))), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n=d[0]; a=d[1:1+n]; m=d[1+n]; b=d[2+n:2+n+m]\n'
                         '    if n>m:\n'
                         '        a,b=b,a; n,m=m,n\n'
                         '    total=n+m; half=(total+1)//2\n'
                         '    lo,hi=0,n\n'
                         '    while lo<=hi:\n'
                         '        i=(lo+hi)//2; j=half-i\n'
                         "        a_left=a[i-1] if i>0 else float('-inf')\n"
                         "        a_right=a[i] if i<n else float('inf')\n"
                         "        b_left=b[j-1] if j>0 else float('-inf')\n"
                         "        b_right=b[j] if j<m else float('inf')\n"
                         '        if a_left<=b_right and b_left<=a_right:\n'
                         '            if total%2==1:\n'
                         '                print(max(a_left,b_left))\n'
                         '            else:\n'
                         '                s=max(a_left,b_left)+min(a_right,b_right)\n'
                         "                print(s//2 if s%2==0 else f'{s/2:.1f}')\n"
                         '            return\n'
                         '        elif a_left>b_right:\n'
                         '            hi=i-1\n'
                         '        else:\n'
                         '            lo=i+1\n'
                         'solve()\n'}},
        hints=['Binary search how many elements to take from the first array.',
 'A correct split has every left element at most every right element.'],
    ),
    _p(
        'trapping-rain-water',
        'Rain Between Walls',
        'Hard',
        ['Arrays', 'Two Pointers', 'Stack'],
        ('An array gives the heights of bars of width 1. After rain, water collects in the dips between '
 'bars; the water level above a bar is limited by the shorter of the tallest bar to its left and '
 'the tallest bar to its right. Print the total units of trapped water.'),
        'First line: n. Second line: n space-separated heights.',
        'Print the total trapped water.',
        ['1 <= n <= 100000', '0 <= heights <= 10^9'],
        [{'explanation': 'The dips between the bars hold six units in total.',
  'input': '12\n0 1 0 2 1 0 1 3 2 1 2 1',
  'output': '6'}],
        [{'input': '12\n0 1 0 2 1 0 1 3 2 1 2 1', 'output': '6'},
 {'input': '6\n4 2 0 3 2 5', 'output': '9'}],
        [{'input': '1\n5', 'output': '0'},
 {'input': '3\n3 0 3', 'output': '3'},
 {'input': '5\n1 2 3 4 5', 'output': '0'},
 {'input': '7\n5 4 3 2 1 2 3', 'output': '4'}],
        company_tags=['Product', 'E-commerce'],
        editorial={'approach': 'Move pointers inward from both ends while tracking the tallest bar seen from each '
             'side. The side with the smaller running maximum is the limiting wall for its pointer '
             'position, so the water there is that maximum minus the bar height, and that pointer '
             'can safely advance. Adding the contribution of every position gives the total '
             'trapped water.',
 'complexity': 'Time O(n), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    a=d[1:1+d[0]]\n'
                         '    i,j=0,len(a)-1; left_max=right_max=0; total=0\n'
                         '    while i<j:\n'
                         '        if a[i]<=a[j]:\n'
                         '            left_max=max(left_max,a[i]); total+=left_max-a[i]; i+=1\n'
                         '        else:\n'
                         '            right_max=max(right_max,a[j]); total+=right_max-a[j]; j-=1\n'
                         '    print(total)\n'
                         'solve()\n'}},
        hints=['Water above a position depends on the tallest wall on each side.',
 'Two pointers with running maximums settle one side at a time.'],
    ),
    _p(
        'word-ladder-steps',
        'Word Ladder',
        'Hard',
        ['BFS', 'Graphs', 'Strings'],
        ('You are given a start word, an end word, and a dictionary of words, all of the same length and '
 'made of lowercase letters. In one step you may change exactly one letter of the current word, '
 'and every intermediate word must be in the dictionary. The end word must also be in the '
 'dictionary to be reachable. Print the number of words in the shortest transformation sequence '
 'including both the start and end words, or 0 if no sequence exists.'),
        'First line: start word. Second line: end word. Third line: n. Next n lines: dictionary words.',
        'Print the length of the shortest sequence, or 0.',
        ['1 <= n <= 5000', '1 <= word length <= 10'],
        [{'explanation': 'hit, hot, dot, dog, cog is a shortest sequence of five words.',
  'input': 'hit\ncog\n6\nhot\ndot\ndog\nlot\nlog\ncog',
  'output': '5'}],
        [{'input': 'hit\ncog\n6\nhot\ndot\ndog\nlot\nlog\ncog', 'output': '5'},
 {'input': 'hit\ncog\n5\nhot\ndot\ndog\nlot\nlog', 'output': '0'}],
        [{'input': 'a\nc\n3\na\nb\nc', 'output': '2'},
 {'input': 'cat\ndog\n4\ncat\ncot\ndot\ndog', 'output': '4'},
 {'input': 'same\nsame\n1\nsame', 'output': '1'},
 {'input': 'abc\nxyz\n2\nabc\nxyz', 'output': '0'}],
        company_tags=['Product', 'Startup'],
        editorial={'approach': 'Treat words as graph nodes connected when they differ in exactly one letter. '
             'Breadth-first search from the start word explores sequences in increasing length, so '
             'the first time the end word is reached the distance is minimal. Generating '
             'neighbours by trying every letter at every position and checking dictionary '
             'membership avoids building the whole graph.',
 'complexity': 'Time O(n * L * 26) where L is word length, Space O(n)',
 'reference': {'python': 'import sys\n'
                         'from collections import deque\n'
                         'def solve():\n'
                         '    lines=[l.strip() for l in sys.stdin.read().splitlines() if '
                         "l.strip()!='']\n"
                         '    if len(lines)<3: print(0); return\n'
                         '    start,end=lines[0],lines[1]; n=int(lines[2])\n'
                         '    words=set(lines[3:3+n])\n'
                         '    if end not in words: print(0); return\n'
                         '    if start==end: print(1); return\n'
                         '    q=deque([(start,1)]); seen={start}\n'
                         '    while q:\n'
                         '        word,dist=q.popleft()\n'
                         '        for i in range(len(word)):\n'
                         "            for ch in 'abcdefghijklmnopqrstuvwxyz':\n"
                         '                nxt=word[:i]+ch+word[i+1:]\n'
                         '                if nxt==end: print(dist+1); return\n'
                         '                if nxt in words and nxt not in seen:\n'
                         '                    seen.add(nxt); q.append((nxt,dist+1))\n'
                         '    print(0)\n'
                         'solve()\n'}},
        hints=['Each word is a node and one-letter changes are edges.',
 'Breadth-first search finds the shortest sequence first.'],
    ),
    _p(
        'dijkstra-shortest-distances',
        'Cheapest Routes From Home',
        'Hard',
        ['Graphs', 'Heap', 'BFS'],
        ('An undirected weighted graph has n nodes numbered 0 to n-1 and m edges with positive weights. '
 'Given a source node, print the shortest distance from the source to every node in order 0 to '
 'n-1, using -1 for unreachable nodes.'),
        'First line: n m source. Next m lines: u v w, an undirected edge between u and v with weight w.',
        'Print n distances separated by spaces.',
        ['1 <= n <= 100000', '0 <= m <= 200000', '1 <= w <= 10^9'],
        [{'explanation': 'Distances from node 0 are 0, 1, 3 and 4.',
  'input': '4 4 0\n0 1 1\n1 2 2\n0 2 4\n2 3 1',
  'output': '0 1 3 4'}],
        [{'input': '4 4 0\n0 1 1\n1 2 2\n0 2 4\n2 3 1', 'output': '0 1 3 4'},
 {'input': '3 1 0\n0 1 5', 'output': '0 5 -1'}],
        [{'input': '1 0 0', 'output': '0'},
 {'input': '5 6 0\n0 1 10\n0 2 3\n2 1 1\n1 3 2\n2 3 8\n3 4 7', 'output': '0 4 3 6 13'},
 {'input': '4 3 2\n0 1 1\n1 2 1\n2 3 1', 'output': '2 1 0 1'},
 {'input': '6 5 5\n0 1 2\n1 2 2\n2 3 2\n3 4 2\n4 5 2', 'output': '10 8 6 4 2 0'}],
        company_tags=['Product', 'E-commerce'],
        editorial={'approach': "Dijkstra's algorithm keeps tentative distances and repeatedly settles the unsettled "
             'node with the smallest tentative distance, which is final because all weights are '
             'positive. A min-heap supplies that node, and relaxing its edges may improve '
             "neighbours' distances. Entries left in the heap with outdated larger distances are "
             'ignored when popped.',
 'complexity': 'Time O((n + m) log n), Space O(n + m)',
 'reference': {'python': 'import sys, heapq\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n,m,src=d[0],d[1],d[2]; vals=d[3:]\n'
                         '    adj=[[] for _ in range(n)]\n'
                         '    for i in range(m):\n'
                         '        u,v,w=vals[3*i],vals[3*i+1],vals[3*i+2]\n'
                         '        adj[u].append((v,w)); adj[v].append((u,w))\n'
                         "    INF=float('inf'); dist=[INF]*n; dist[src]=0\n"
                         '    heap=[(0,src)]\n'
                         '    while heap:\n'
                         '        du,u=heapq.heappop(heap)\n'
                         '        if du>dist[u]: continue\n'
                         '        for v,w in adj[u]:\n'
                         '            if du+w<dist[v]:\n'
                         '                dist[v]=du+w; heapq.heappush(heap,(dist[v],v))\n'
                         "    print(' '.join(str(x) if x<INF else '-1' for x in dist))\n"
                         'solve()\n'}},
        hints=['Always expand the closest unsettled node next.',
 'A priority queue gives that node efficiently; stale entries can be skipped.'],
    ),
    _p(
        'longest-palindromic-substring-length',
        'Longest Mirror Stretch',
        'Hard',
        ['Strings', 'DP', 'Two Pointers'],
        ('Given a string of lowercase letters, print the length of the longest contiguous substring that '
 'reads the same forwards and backwards.'),
        'A single line containing the string.',
        'Print the length of the longest palindromic substring.',
        ['1 <= length <= 5000'],
        [{'explanation': 'bab and aba are palindromes of length 3, and none is longer.',
  'input': 'babad',
  'output': '3'}],
        [{'input': 'babad', 'output': '3'}, {'input': 'cbbd', 'output': '2'}],
        [{'input': 'a', 'output': '1'},
 {'input': 'ab', 'output': '1'},
 {'input': 'racecar', 'output': '7'},
 {'input': 'abcdef', 'output': '1'}],
        company_tags=['Product', 'Startup'],
        editorial={'approach': 'Every palindrome is centred either on a single character (odd length) or between two '
             'characters (even length). For each of the 2n-1 possible centres, expand outwards '
             'while the characters at both ends match, tracking the widest span found. The maximum '
             'span over all centres is the answer.',
 'complexity': 'Time O(n^2), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    s=sys.stdin.read().strip(); n=len(s); best=0\n'
                         '    def expand(lo,hi):\n'
                         '        while lo>=0 and hi<n and s[lo]==s[hi]:\n'
                         '            lo-=1; hi+=1\n'
                         '        return hi-lo-1\n'
                         '    for i in range(n):\n'
                         '        best=max(best,expand(i,i),expand(i,i+1))\n'
                         '    print(best)\n'
                         'solve()\n'}},
        hints=['Every palindrome has a centre, either a character or a gap.',
 'Expand around each centre while the ends keep matching.'],
    ),
    _p(
        'wildcard-pattern-match',
        'Wildcard Match',
        'Hard',
        ['DP', 'Strings'],
        ('A pattern may contain lowercase letters, question marks and stars. A question mark matches '
 'exactly one character, and a star matches any sequence of characters, including an empty one. '
 'Decide whether the pattern matches the whole text, which consists of lowercase letters. Print '
 'YES or NO.'),
        'First line: pattern. Second line: text.',
        'Print YES if the pattern matches the entire text, otherwise NO.',
        ['0 <= pattern length <= 500', '0 <= text length <= 500'],
        [{'explanation': 'The star matches the middle b.', 'input': 'a*c\nabc', 'output': 'YES'}],
        [{'input': 'a*c\nabc', 'output': 'YES'}, {'input': 'a?c\nac', 'output': 'NO'}],
        [{'input': '*\nanything', 'output': 'YES'},
 {'input': 'a*b\nb', 'output': 'NO'},
 {'input': '?bc\nabc', 'output': 'YES'},
 {'input': '*a*b*\nxaaybz', 'output': 'YES'}],
        company_tags=['Product', 'Service'],
        editorial={'approach': 'Let dp[i][j] say whether the first i pattern characters match the first j text '
             'characters. A letter or question mark needs dp[i-1][j-1] and a matching character, '
             'while a star either matches nothing, giving dp[i-1][j], or consumes one more text '
             'character, giving dp[i][j-1]. Filling the table row by row leaves the answer in the '
             'final cell.',
 'complexity': 'Time O(p * t), Space O(t)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    lines=sys.stdin.read().splitlines()\n'
                         "    pat=lines[0].strip() if lines else ''\n"
                         "    text=lines[1].strip() if len(lines)>1 else ''\n"
                         '    prev=[False]*(len(text)+1); prev[0]=True\n'
                         '    for i,pc in enumerate(pat,1):\n'
                         '        cur=[False]*(len(text)+1)\n'
                         "        cur[0]=prev[0] and pc=='*'\n"
                         '        for j,tc in enumerate(text,1):\n'
                         "            if pc=='*': cur[j]=prev[j] or cur[j-1]\n"
                         "            elif pc=='?' or pc==tc: cur[j]=prev[j-1]\n"
                         '        prev=cur\n'
                         "    print('YES' if prev[len(text)] else 'NO')\n"
                         'solve()\n'}},
        hints=['Compare prefixes of pattern and text and build up.',
 'A star can match nothing, or consume one more character and stay.'],
    ),
    _p(
        'binary-tree-diameter',
        'Widest Path in the Tree',
        'Hard',
        ['Trees', 'DFS'],
        ('A binary tree is given in level order as space-separated integers, where -1 marks a missing node '
 'and children of missing nodes are not listed. Print the diameter of the tree: the number of '
 'edges on the longest path between any two nodes. An empty tree or a single node has diameter 0.'),
        'A single line of space-separated integers in level order, with -1 for missing nodes.',
        'Print the diameter measured in edges.',
        ['1 <= number of tokens <= 100000'],
        [{'explanation': 'The path 4-2-1-3 (or 5-2-1-3) has three edges.',
  'input': '1 2 3 4 5',
  'output': '3'}],
        [{'input': '1 2 3 4 5', 'output': '3'}, {'input': '1', 'output': '0'}],
        [{'input': '-1', 'output': '0'},
 {'input': '1 2 -1 3 -1 4', 'output': '3'},
 {'input': '1 2 3', 'output': '2'},
 {'input': '1 2 3 4 5 6 7', 'output': '4'}],
        company_tags=['Product', 'Service'],
        editorial={'approach': 'Rebuild the tree from the level-order tokens with a queue. Then run a depth-first '
             "search that returns each subtree's height; at every node, the path through it has "
             'length left height plus right height, which is a candidate diameter. Keeping the '
             'maximum candidate over all nodes gives the answer in a single traversal.',
 'complexity': 'Time O(n), Space O(n)',
 'reference': {'python': 'import sys\n'
                         'sys.setrecursionlimit(1000000)\n'
                         'from collections import deque\n'
                         'def solve():\n'
                         '    toks=list(map(int,sys.stdin.read().split()))\n'
                         '    if not toks or toks[0]==-1: print(0); return\n'
                         '    nodes=[[toks[0],None,None]]; q=deque([0]); i=1\n'
                         '    while q and i<len(toks):\n'
                         '        idx=q.popleft()\n'
                         '        for side in (1,2):\n'
                         '            if i>=len(toks): break\n'
                         '            val=toks[i]; i+=1\n'
                         '            if val!=-1:\n'
                         '                nodes.append([val,None,None])\n'
                         '                nodes[idx][side]=len(nodes)-1\n'
                         '                q.append(len(nodes)-1)\n'
                         '    best=[0]\n'
                         '    def height(idx):\n'
                         '        if idx is None: return 0\n'
                         '        lh=height(nodes[idx][1]); rh=height(nodes[idx][2])\n'
                         '        best[0]=max(best[0],lh+rh)\n'
                         '        return 1+max(lh,rh)\n'
                         '    height(0)\n'
                         '    print(best[0])\n'
                         'solve()\n'}},
        hints=['The longest path through a node joins its two deepest subtrees.',
 'One DFS can return heights while updating the best diameter.'],
    ),
    _p(
        'minimum-window-substring-length',
        'Smallest Covering Window',
        'Hard',
        ['Strings', 'Hash Map', 'Two Pointers'],
        ('Given two strings of lowercase letters, s and t, find the length of the shortest substring of s '
 'that contains every character of t at least as many times as it appears in t. Print that length, '
 'or 0 if no such substring exists.'),
        'First line: s. Second line: t.',
        'Print the minimum window length, or 0.',
        ['1 <= length of s <= 100000', '1 <= length of t <= 100000'],
        [{'explanation': 'The substring banc covers a, b and c in four characters.',
  'input': 'adobecodebanc\nabc',
  'output': '4'}],
        [{'input': 'adobecodebanc\nabc', 'output': '4'}, {'input': 'a\na', 'output': '1'}],
        [{'input': 'a\naa', 'output': '0'},
 {'input': 'ab\nb', 'output': '1'},
 {'input': 'aaabbbccc\nabc', 'output': '5'},
 {'input': 'xyz\nw', 'output': '0'}],
        company_tags=['Product', 'E-commerce'],
        editorial={'approach': 'Count the characters t requires, then slide a window over s: expand the right edge, '
             'decreasing the missing count whenever a needed character arrives. Once nothing is '
             'missing, shrink from the left while coverage holds, recording the window length at '
             'each valid state. The smallest recorded length is the answer, or zero if the window '
             'never covered t.',
 'complexity': 'Time O(|s| + |t|), Space O(1)',
 'reference': {'python': 'import sys\n'
                         'from collections import Counter\n'
                         'def solve():\n'
                         '    lines=[l.strip() for l in sys.stdin.read().splitlines() if '
                         "l.strip()!='']\n"
                         '    if len(lines)<2: print(0); return\n'
                         '    s,t=lines[0],lines[1]\n'
                         '    need=Counter(t); missing=len(t); left=0; best=None\n'
                         '    for right,ch in enumerate(s):\n'
                         '        if need[ch]>0: missing-=1\n'
                         '        need[ch]-=1\n'
                         '        while missing==0:\n'
                         '            length=right-left+1\n'
                         '            if best is None or length<best: best=length\n'
                         '            need[s[left]]+=1\n'
                         '            if need[s[left]]>0: missing+=1\n'
                         '            left+=1\n'
                         '    print(best if best is not None else 0)\n'
                         'solve()\n'}},
        hints=['Grow a window until it covers t, then shrink it from the left.',
 'Track how many required characters are still missing.'],
    ),
    _p(
        'largest-rectangle-histogram',
        'Biggest Rectangle in the Skyline',
        'Hard',
        ['Stack', 'Arrays'],
        ('An array gives the heights of adjacent bars of width 1. Print the area of the largest rectangle '
 'that fits entirely within the skyline formed by the bars.'),
        'First line: n. Second line: n space-separated heights.',
        'Print the maximum rectangle area.',
        ['1 <= n <= 100000', '0 <= heights <= 10^9'],
        [{'explanation': 'Bars of height 5 and 6 form a rectangle of height 5 and width 2.',
  'input': '6\n2 1 5 6 2 3',
  'output': '10'}],
        [{'input': '6\n2 1 5 6 2 3', 'output': '10'}, {'input': '2\n2 4', 'output': '4'}],
        [{'input': '1\n7', 'output': '7'},
 {'input': '5\n1 2 3 4 5', 'output': '9'},
 {'input': '4\n5 5 5 5', 'output': '20'},
 {'input': '6\n6 2 5 4 5 1', 'output': '12'}],
        company_tags=['Product', 'Fintech'],
        editorial={'approach': 'Sweep the bars while keeping a stack of indices with increasing heights, plus a '
             'sentinel zero bar at the end. When a shorter bar arrives, taller bars are popped: '
             "each popped bar's rectangle stretches from the new stack top to the current "
             'position, so its area can be computed exactly. The maximum over all popped bars is '
             'the largest rectangle.',
 'complexity': 'Time O(n), Space O(n)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    a=d[1:1+d[0]]+[0]; stack=[]; best=0\n'
                         '    for i,x in enumerate(a):\n'
                         '        while stack and a[stack[-1]]>x:\n'
                         '            h=a[stack.pop()]\n'
                         '            left=stack[-1] if stack else -1\n'
                         '            best=max(best,h*(i-left-1))\n'
                         '        stack.append(i)\n'
                         '    print(best)\n'
                         'solve()\n'}},
        hints=['For each bar, find how far its height can stretch left and right.',
 'A stack of increasing heights reveals those boundaries in one pass.'],
    ),
    _p(
        'minimum-spanning-tree-weight',
        'Cheapest Network',
        'Hard',
        ['Graphs', 'Greedy', 'Sorting'],
        ('An undirected weighted graph has n nodes numbered 0 to n-1 and m edges. Print the total weight '
 'of a minimum spanning tree: a cheapest set of edges connecting all nodes. If the graph is not '
 'connected, print -1.'),
        'First line: n m. Next m lines: u v w, an undirected edge between u and v with weight w.',
        'Print the minimum spanning tree weight, or -1 if disconnected.',
        ['1 <= n <= 100000', '0 <= m <= 200000'],
        [{'explanation': 'Edges of weight 1, 2 and 3 connect all four nodes.',
  'input': '4 5\n0 1 1\n1 2 2\n2 3 3\n0 3 4\n0 2 5',
  'output': '6'}],
        [{'input': '4 5\n0 1 1\n1 2 2\n2 3 3\n0 3 4\n0 2 5', 'output': '6'},
 {'input': '3 1\n0 1 7', 'output': '-1'}],
        [{'input': '1 0', 'output': '0'},
 {'input': '3 3\n0 1 5\n1 2 5\n0 2 5', 'output': '10'},
 {'input': '5 7\n0 1 2\n0 2 3\n1 2 1\n1 3 4\n2 3 5\n3 4 6\n2 4 7', 'output': '13'},
 {'input': '4 6\n0 1 10\n0 2 6\n0 3 5\n1 3 15\n2 3 4\n1 2 1', 'output': '10'}],
        company_tags=['Startup', 'Product'],
        editorial={'approach': "Kruskal's algorithm sorts all edges by weight and considers them cheapest first. An "
             'edge is added to the tree only when its endpoints lie in different components, which '
             'union-find with path compression and union by size tests efficiently; otherwise it '
             'would form a cycle. If fewer than n-1 edges are added, the graph is disconnected.',
 'complexity': 'Time O(m log m), Space O(n + m)',
 'reference': {'python': 'import sys\n'
                         'def solve():\n'
                         '    d=list(map(int,sys.stdin.read().split()))\n'
                         '    if not d: return\n'
                         '    n,m=d[0],d[1]; vals=d[2:]\n'
                         '    edges=[]\n'
                         '    for i in range(m):\n'
                         '        edges.append((vals[3*i+2],vals[3*i],vals[3*i+1]))\n'
                         '    edges.sort()\n'
                         '    parent=list(range(n)); size=[1]*n\n'
                         '    def find(x):\n'
                         '        while parent[x]!=x:\n'
                         '            parent[x]=parent[parent[x]]; x=parent[x]\n'
                         '        return x\n'
                         '    total=0; taken=0\n'
                         '    for w,u,v in edges:\n'
                         '        ru,rv=find(u),find(v)\n'
                         '        if ru!=rv:\n'
                         '            if size[ru]<size[rv]: ru,rv=rv,ru\n'
                         '            parent[rv]=ru; size[ru]+=size[rv]\n'
                         '            total+=w; taken+=1\n'
                         '    print(total if taken==n-1 else -1)\n'
                         'solve()\n'}},
        hints=['Consider edges from cheapest to most expensive.',
 'Add an edge only if it joins two separate components; union-find tracks them.'],
    ),
]

BANK_BY_SLUG = {p["slug"]: p for p in BANK_PROBLEMS}
