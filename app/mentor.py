"""Hinglish graduated mentor hints for CodeArena v6 (practice only).

Rule-based by default: the verdict / error type / failing visible
test decides the category, and each category has three graduated
levels — Level 1 direction, Level 2 stronger nudge, Level 3
near-approach. A hint NEVER contains the full solution or solution
code; the student still has to write it.

If ``GEMINI_API_KEY`` is set in the server environment, one Gemini
REST call is tried first (8s timeout, prompt explicitly forbids
giving the solution/code) and any failure — network, quota, bad
response, or a response containing a code block — falls back to the
rule-based hint. The ``source`` field always says honestly which one
produced the hint ("gemini" or "rules"). Only the student's own code
and the failing *visible* test they sent are ever included in the
prompt; hidden test data is never read here.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

MAX_LEVEL = 3
_GEMINI_TIMEOUT = 8.0
_DEFAULT_MODEL = "gemini-2.0-flash"


def _clip(text: Any, cap: int = 300) -> str:
    value = "" if text is None else str(text)
    return value[:cap]


# --------------------------------------------------------------------------
# Error explanations (Hinglish, 3 levels each)
# --------------------------------------------------------------------------

_ERROR_HINTS: dict[str, tuple[str, list[str]]] = {
    "IndexError": ("Index out of range hai", [
        "Dekho, tum list/string ke us index ko access kar rahe ho jo "
        "exist hi nahi karta. Agar length n hai toh valid index sirf "
        "0 se n-1 tak hote hain. Pehle ye check karo ki error wali "
        "line par index ki value kya ban rahi hai — dry-run karke "
        "dekho, turant pakad me aayega.",
        "Aksar ye galti loop me hoti hai: range n+1 tak chala diya, ya "
        "i+1 / i-1 access karte time boundary check nahi lagaya. "
        "Jahan bhi index+1 ya index-1 use ho raha hai, wahan pehle "
        "socho — pehle aur aakhri element par kya hoga?",
        "Fix ka approach ye hai: access se pehle condition lagao ki "
        "index 0 se bada ya barabar aur length se chhota ho. Loop ki "
        "range ko length ke hisaab se rakho, aur khaali list (n=0) "
        "wala case alag se test karo — wahi sabse zyada miss hota hai.",
    ]),
    "KeyError": ("Dictionary me ye key hai hi nahi", [
        "Tum dictionary se wo key nikaal rahe ho jo usme daali hi nahi "
        "gayi. Pehle print karke dekho ki dictionary me asal me kaun "
        "si keys hain, aur tum maang kaun si rahe ho — spelling ya "
        "type (string vs int) ka farak bhi ho sakta hai.",
        "Agar key kabhi ho sakti hai kabhi nahi, toh seedha access "
        "risky hai. Pehle check karo ki key maujood hai ya nahi, "
        "nahi hai toh default value use karo.",
        "Approach: counting/lookup wale problems me pehle key ko "
        "default value ke saath daalo, phir use karo. Dictionary ka "
        "get wala tareeka default value de deta hai bina crash kiye — "
        "wahi yahan kaam aayega.",
    ]),
    "TypeError": ("Type mismatch ho raha hai", [
        "Do alag type ki cheezein jodne/ghataane ki koshish ho rahi "
        "hai — jaise string aur number. Input hamesha string me aata "
        "hai; jab tak use number me convert nahi karoge, uspar maths "
        "nahi hoga. Error message me dono type likhe hote hain, use "
        "dhyaan se padho.",
        "Check karo: input split karne ke baad har piece string hota "
        "hai. Jahan number chahiye wahan int ya float me badlo, aur "
        "jahan string chahiye wahan number ko string banao. List aur "
        "number ko jodna bhi yahi error deta hai.",
        "Approach: input lete hi sahi type me convert kar lo — ek hi "
        "jagah, saaf tareeke se. Phir poori logic me type fix rahega "
        "aur ye error dobara nahi aayega. Function ko galat number "
        "of arguments diye hon toh wo bhi TypeError hi deta hai, wo "
        "bhi check kar lena.",
    ]),
    "ValueError": ("Value convert nahi ho pa rahi", [
        "Koi string number me convert nahi ho pa rahi — matlab usme "
        "number ke alawa kuch aur hai, ya wo khaali hai. Input ka "
        "format dobara padho: kitni lines, kitne numbers, beech me "
        "comma ya space? Tumhara parsing usi format se match karna "
        "chahiye.",
        "Aksar pehli line me count (n) hota hai aur tum use bhi data "
        "samajh lete ho, ya khaali line aa jaati hai. Input ko split "
        "karke tokens ki list banao aur print karke dekho asal me "
        "kya-kya aaya hai.",
        "Approach: poora input ek saath padho, whitespace par split "
        "karo, phir zaroorat ke hisaab se numbers nikaalo. Agar input "
        "khaali ho sakta hai toh us case ko pehle handle karo, warna "
        "conversion wahi phatega.",
    ]),
    "NameError": ("Ye naam define hi nahi hua", [
        "Tum ek aise variable/function ko use kar rahe ho jo abhi "
        "bana hi nahi hai. Ya toh spelling galat hai (capital/small "
        "letter ka farak bhi chalta nahi), ya variable kisi if/loop "
        "ke andar bana tha aur bahar use ho raha hai.",
        "Check karo ki variable har raaste par banta hai ya nahi. "
        "Agar wo sirf if ke andar banta hai aur if false ho gaya, toh "
        "bahar wo exist hi nahi karega. Loop kabhi chala hi na ho "
        "toh bhi yahi hota hai.",
        "Approach: variable ko pehle ek default value ke saath bana "
        "lo (jaise 0 ya khaali list), phir conditions me use badlo. "
        "Isse har case me naam exist karega.",
    ]),
    "ZeroDivisionError": ("Zero se divide kar rahe ho", [
        "Kahin denominator zero ban raha hai. Socho kis input par "
        "neeche wali value zero ho sakti hai — khaali list ki length, "
        "do barabar numbers ka difference, ya count jo kabhi badha "
        "hi nahi.",
        "Division/modulo se pehle denominator ko print karke dekho "
        "chhote inputs par. Edge case aksar n=0 ya saare elements "
        "ek jaise hone par aata hai.",
        "Approach: divide karne se pehle check lagao — agar "
        "denominator zero hai toh us case ka jawab alag se do "
        "(problem statement me dekho wahan kya expected hai).",
    ]),
    "AttributeError": ("Is object par ye method hai hi nahi", [
        "Tum kisi value par wo method/attribute use kar rahe ho jo "
        "us type par hota hi nahi — jaise number par split, ya list "
        "par upper. Pehle check karo variable me asal me hai kya, "
        "uski type print karke dekho.",
        "Aksar variable beech me overwrite ho jaata hai: pehle list "
        "thi, phir usi naam par number assign kar diya. Naam alag-"
        "alag rakho taaki confusion na ho.",
        "Approach: error wali line se pehle variable ki type aur "
        "value dono check karo. Method sahi type par hi chalega — "
        "string ke methods string par, list ke list par.",
    ]),
    "RecursionError": ("Recursion ruk hi nahi rahi", [
        "Tumhara function khud ko baar-baar bula raha hai aur base "
        "case tak pahunch hi nahi raha, isliye stack bhar gaya. "
        "Base case ki condition aur har call me value kam ho rahi "
        "hai ya nahi — ye do cheezein check karo.",
        "Agar n har call me ghat nahi raha (jaise galti se n+1 bhej "
        "diya), ya base case sirf ek khaas value par hai jo skip ho "
        "jaati hai (jaise n seedha 1 se -1 chala gaya), toh recursion "
        "kabhi nahi rukegi.",
        "Approach: base case ko sabse pehle likho aur use aisa banao "
        "ki har raasta wahi pahunche (n chhota ya barabar wali "
        "condition). Bade n ke liye recursion ki jagah loop/DP "
        "zyada safe rehta hai.",
    ]),
    "EOFError": ("Input khatam ho gaya, tum aur maang rahe ho", [
        "Program jitna input maang raha hai, utna diya hi nahi gaya. "
        "Ya toh tum zyada lines padh rahe ho, ya test input ka "
        "format tumhari ummeed se alag hai.",
        "Problem ke input format ko phir padho: pehli line me count "
        "hai kya? Uske baad exactly utni hi lines/numbers hain? "
        "Count se zyada baar input lene ki koshish yahi error deti hai.",
        "Approach: poora input ek baar me padh lo aur tokens me "
        "tod lo. Phir jitne tokens asal me hain, unhi par kaam "
        "karo — input khatam hone par crash nahi hoga.",
    ]),
    "MemoryError": ("Memory zyada use ho gayi", [
        "Tum bahut badi list/structure bana rahe ho jo memory me "
        "fit nahi ho rahi. Constraints dekho — n kitna bada ho "
        "sakta hai? n ke hisaab se 2-D table banana aksar yahi "
        "karta hai.",
        "Check karo kahin galti se bahut badi range ki list toh "
        "nahi ban rahi, ya string baar-baar jod-jod kar huge toh "
        "nahi ho rahi.",
        "Approach: sirf utna hi store karo jitna zaroori hai. DP me "
        "poori table ki jagah pichli row se kaam chal sakta hai; "
        "counting me poori list ki jagah dictionary kaafi hoti hai.",
    ]),
    "SyntaxError": ("Syntax me gadbad hai", [
        "Code chala hi nahi — likhne me hi galti hai. Error wali "
        "line aur usse just pehle wali line dekho: bracket band "
        "karna bhool gaye, colon (:) miss hai, ya indentation "
        "idhar-udhar hai — yahi teen sabse common hain.",
        "Python me indentation hi block banata hai. If/for/def ke "
        "baad colon, aur andar ki lines ek jitni andar — ye check "
        "karo. Quotes bhi jode me band hone chahiye.",
        "Approach: error line ko upar se neeche padho aur har "
        "bracket ka joda milao. Chhota hissa alag karke chalao, "
        "galti turant dikhegi.",
    ]),
    "ImportError": ("Import fail ho raha hai", [
        "Jo module/function import kar rahe ho wo mil nahi raha. "
        "Naam ki spelling check karo, aur ye bhi ki wo cheez usi "
        "module me hai jahan se import kar rahe ho.",
        "Judge par sirf standard library available hoti hai — "
        "bahar ke packages (numpy, pandas waghera) aksar nahi milte. "
        "Solution ko standard library se hi likho.",
        "Approach: sirf wahi import karo jo sach me chahiye, sahi "
        "naam ke saath. Agar kaam bina import ke ho sakta hai toh "
        "wo sabse safe hai.",
    ]),
}

_ERROR_HINTS["IndentationError"] = _ERROR_HINTS["SyntaxError"]
_ERROR_HINTS["TabError"] = _ERROR_HINTS["SyntaxError"]
_ERROR_HINTS["ModuleNotFoundError"] = _ERROR_HINTS["ImportError"]
_ERROR_HINTS["OverflowError"] = _ERROR_HINTS["MemoryError"]


def _detect_error_type(error_type: str, error_message: str) -> str:
    name = (error_type or "").strip().split(".")[-1]
    if name in _ERROR_HINTS:
        return name
    message = (error_message or "").lower()
    patterns = [
        ("indexerror", "IndexError"), ("list index out of range", "IndexError"),
        ("string index out of range", "IndexError"),
        ("keyerror", "KeyError"),
        ("zerodivision", "ZeroDivisionError"),
        ("division by zero", "ZeroDivisionError"),
        ("modulo by zero", "ZeroDivisionError"),
        ("nameerror", "NameError"), ("is not defined", "NameError"),
        ("typeerror", "TypeError"), ("unsupported operand", "TypeError"),
        ("valueerror", "ValueError"),
        ("invalid literal for int", "ValueError"),
        ("attributeerror", "AttributeError"),
        ("has no attribute", "AttributeError"),
        ("recursionerror", "RecursionError"),
        ("maximum recursion", "RecursionError"),
        ("eoferror", "EOFError"), ("eof when reading", "EOFError"),
        ("memoryerror", "MemoryError"),
        ("syntaxerror", "SyntaxError"), ("invalid syntax", "SyntaxError"),
        ("indentationerror", "IndentationError"),
        ("modulenotfound", "ImportError"), ("no module named", "ImportError"),
    ]
    for needle, detected in patterns:
        if needle in message or needle in name.lower():
            return detected
    return name


# --------------------------------------------------------------------------
# Wrong-answer pattern analysis (visible test only)
# --------------------------------------------------------------------------

def _numbers(text: str) -> list[float] | None:
    tokens = text.split()
    if not tokens:
        return None
    try:
        return [float(t) for t in tokens]
    except ValueError:
        return None


def _wa_hint(failing: dict | None) -> tuple[str, list[str]]:
    expected = _clip((failing or {}).get("expected"), 2000)
    actual = _clip((failing or {}).get("actual"), 2000)
    given_input = _clip((failing or {}).get("input"), 500)

    if failing and actual.strip() == "" and expected.strip() != "":
        return ("Kuch print hi nahi ho raha", [
            "Tumhara program kuch output hi nahi de raha. Ya toh print "
            "wali line tak code pahunch hi nahi raha (condition kabhi "
            "true nahi ho rahi / loop chala hi nahi), ya tum answer "
            "calculate karke print karna bhool gaye ho.",
            "Dry-run karke dekho ki print wali line execute hoti bhi "
            "hai ya nahi. Agar function answer return kar raha hai toh "
            "use print bhi karna padega — sirf return karne se judge "
            "ko kuch nahi milta.",
            "Approach: har raaste par (if/else dono me) output print "
            "ho, ye pakka karo. Khaali input ya n=0 par bhi kuch na "
            "kuch print hona chahiye agar problem aisa kehta hai.",
        ])

    if expected and actual and expected.strip().lower() == \
            actual.strip().lower() and expected.strip() != actual.strip():
        return ("Jawab sahi, format/case galat hai", [
            "Tumhara jawab lagbhag sahi hai, bas format match nahi ho "
            "raha — capital/small letter ya extra space ka farak lag "
            "raha hai. Judge exact match karta hai: YES aur Yes alag "
            "hain.",
            "Problem statement me output ka exact format dekho: har "
            "jawab nayi line par hai ya space se alag? Capital letters "
            "me hai ya small me? Waisa hi print karo.",
            "Approach: output ko bilkul statement jaisa banao — case, "
            "spaces aur line breaks sab. Debug wale extra print hata "
            "do, wo bhi format bigaad dete hain.",
        ])

    exp_tokens, act_tokens = expected.split(), actual.split()
    if exp_tokens and act_tokens and sorted(exp_tokens) == \
            sorted(act_tokens) and exp_tokens != act_tokens:
        return ("Jawab sahi hai, order galat hai", [
            "Wahi numbers/words aa rahe hain jo expected hain, bas "
            "order alag hai. Matlab logic sahi hai, bas sequence "
            "ulta ya galat direction me hai.",
            "Check karo: ascending chahiye tha aur tum descending de "
            "rahe ho? Ya indices ka order ulta hai (pehle bada, phir "
            "chhota)? Statement me order ki shart phir padho.",
            "Approach: print karne se pehle result ko required order "
            "me sort/arrange karo. Agar do indices dene hain toh "
            "chhota pehle wala rule aksar hota hai — confirm kar lo.",
        ])

    exp_nums, act_nums = _numbers(expected), _numbers(actual)
    if exp_nums and act_nums and len(exp_nums) == len(act_nums):
        diffs = [e - a for e, a in zip(exp_nums, act_nums)]
        if all(abs(d) == 1 for d in diffs):
            return ("Ek ka farak hai — off-by-one lagta hai", [
                "Har jawab exactly 1 se idhar-udhar hai. Ye classic "
                "off-by-one hai: loop ek baar kam ya zyada chal raha "
                "hai, ya counting 0 se shuru honi thi aur 1 se ho "
                "rahi hai (ya ulta).",
                "Range ki boundary check karo: n tak jaana hai toh "
                "range n ko include karta hai ya nahi? Index 0-based "
                "hai ya 1-based — problem kya maang raha hai?",
                "Approach: sabse chhote input (n=1) par haath se "
                "dry-run karo aur dekho loop kitni baar chala. Wahi "
                "ek ka farak wahi pakda jayega.",
            ])
        if all(e == -a for e, a in zip(exp_nums, act_nums)) and \
                any(e != 0 for e in exp_nums):
            return ("Sign ulta aa raha hai", [
                "Jawab ka size sahi hai, bas minus/plus ulta hai. "
                "Subtraction ka order ulta ho gaya lagta hai — a-b "
                "ki jagah b-a ho raha hai.",
                "Check karo kis me se kisko ghataana tha. Negative "
                "numbers wale case me bhi yahi hota hai jab absolute "
                "value lena bhool jaate hain.",
                "Approach: statement ke example par apna formula "
                "haath se lagao aur sign match karo. Agar sirf "
                "distance/difference chahiye toh absolute value ka "
                "socho.",
            ])

    if exp_tokens and act_tokens and len(act_tokens) < len(exp_tokens):
        return ("Output kam aa raha hai", [
            "Expected se kam cheezein print ho rahi hain — loop jaldi "
            "ruk raha hai ya kuch cases miss ho rahe hain. Break wali "
            "condition kahin zyada jaldi toh nahi lag rahi?",
            "Check karo loop poori range par chal raha hai ya nahi, "
            "aur har iteration me print/append ho raha hai ya sirf "
            "kuch conditions me.",
            "Approach: pehle bina condition ke saara output banao, "
            "phir filter lagao. Count match karna sabse pehla check "
            "rakho — kitni lines expected, kitni aayi.",
        ])

    if exp_tokens and act_tokens and len(act_tokens) > len(exp_tokens):
        return ("Output zyada aa raha hai", [
            "Expected se zyada print ho raha hai. Kahin debug print "
            "toh nahi reh gaya? Ya loop ek-do baar extra chal raha "
            "hai, ya input ka count (n) bhi answer me print ho gaya?",
            "Apne saare print statements gin lo — judge ko sirf final "
            "answer chahiye, beech ki values nahi. Extra line bhi "
            "Wrong Answer kar deti hai.",
            "Approach: sirf ek jagah se final output print karo. "
            "Debug ke liye print lagaye the toh submit se pehle "
            "saare hata do.",
        ])

    empty_note = ""
    if given_input.strip() in ("", "0"):
        empty_note = (" Dhyaan do, failing input khaali/zero jaisa "
                      "hai — edge case hi pakda gaya hai.")
    return ("Logic kisi case me galat hai", [
        "Visible test par jawab match nahi ho raha." + empty_note +
        " Pehle usi input ko haath se solve karo, phir apne code ko "
        "dry-run karke dekho ki tumhari values kahan alag hone "
        "lagti hain — wahi line galat hai.",
        "Edge cases socho: khaali input, ek hi element, saare "
        "elements ek jaise, negative numbers, pehle se sorted / "
        "ulte sorted. Inme se koi ek aksar miss hota hai. Apne code "
        "ko in sab par chalakar dekho.",
        "Approach: problem ko chhote example par brute-force tareeke "
        "se socho, phir apni logic ko usse compare karo. Jahan "
        "farq aaye, wahi condition ya boundary fix karni hai. "
        "Statement ek baar phir padho — kabhi-kabhi shart hi ulta "
        "samajh lete hain.",
    ])


# --------------------------------------------------------------------------
# Tag-based approach hints (stuck / level-3 flavour)
# --------------------------------------------------------------------------

_TAG_APPROACH: list[tuple[tuple[str, ...], str]] = [
    (("hash", "map", "dictionary"),
     "Hash map ka socho: jo cheez baar-baar dhoondh rahe ho, use ek "
     "baar dictionary me daal lo, phir har lookup turant ho jayega. "
     "Nested loop ki jagah ek hi pass lagega."),
    (("two pointer", "two-pointer"),
     "Two pointers ka socho: ek shuru me, ek aakhir me, aur "
     "condition ke hisaab se beech ki taraf badho. Sorted array par "
     "ye nested loop ko ek pass me badal deta hai."),
    (("binary search",),
     "Binary search ka socho: jawab ek range me hai aur condition "
     "monotonic hai (ek point ke baad hamesha true/false), toh beech "
     "se check karke aadha hissa kaat-te jao."),
    (("dp", "dynamic programming"),
     "DP ka socho: bade jawab ko chhote jawabon se banao aur har "
     "chhota jawab ek baar calculate karke store kar lo. Pehle "
     "recurrence likho — dp[i] kis-kis par depend karta hai — phir "
     "table bharo."),
    (("stack",),
     "Stack ka socho: jo cheez sabse baad me aayi, wahi sabse pehle "
     "resolve hoti hai (brackets, next greater element jaisi "
     "problems). Push/pop ka order hi clue hai."),
    (("bfs", "graph", "tree"),
     "Graph traversal ka socho: BFS sabse chhota raasta deta hai "
     "jab har step ki cost barabar ho; DFS poori gehrai explore "
     "karta hai. Visited set rakhna mat bhoolna, warna cycle me "
     "phas jaoge."),
    (("sorting", "sort"),
     "Pehle sort karne ka socho: sorted data me paas-paas wale "
     "elements compare karna, duplicates pakadna aur two pointers "
     "— sab aasan ho jaata hai. O(n log n) aksar O(n^2) se behtar hai."),
    (("greedy",),
     "Greedy ka socho: har step par usi waqt ka sabse achha faisla "
     "lo — lekin pehle ek counterexample dhoondhne ki koshish karo. "
     "Agar nahi mila, toh greedy sahi hone ke chances zyada hain."),
    (("sliding window", "window"),
     "Sliding window ka socho: ek window rakho jo aage badhti hai, "
     "andar aane wale ko jodo aur bahar jaane wale ko ghatao — har "
     "baar poori subarray dobara ginne ki zaroorat nahi."),
    (("prefix",),
     "Prefix sum ka socho: pehle cumulative sum ki list banao, phir "
     "kisi bhi range ka sum ek subtraction me mil jayega."),
    (("math", "number"),
     "Maths ka pattern dhoondho: chhote n ke jawab haath se nikalo "
     "aur sequence dekho — aksar seedha formula ban jaata hai, loop "
     "ki zaroorat hi nahi padti."),
    (("string",),
     "String ko ek-ek character par process karo. Count karna hai "
     "toh frequency dictionary, compare karna hai toh two pointers "
     "— pehle ye decide karo ki ek pass me kya-kya yaad rakhna hai."),
    (("array", "list"),
     "Array par ek hi pass me kaam karne ka socho: chalte-chalte "
     "kya yaad rakhna hai (max, count, last seen) — wahi variable "
     "bana lo. Nested loop tabhi lagao jab sach me har jodi dekhni ho."),
]


def _tag_approach(tags: list[str]) -> str | None:
    lowered = [str(t).lower() for t in tags or []]
    for needles, text in _TAG_APPROACH:
        if any(needle in tag for tag in lowered for needle in needles):
            return text
    return None


def _stuck_hint(tags: list[str], title: str) -> tuple[str, list[str]]:
    approach = _tag_approach(tags)
    level3 = approach or (
        "Approach aise banao: pehle brute-force socho (sabse seedha "
        "tareeka, chahe slow ho), use chhote example par sahi karo, "
        "phir dekho kahan kaam repeat ho raha hai — wahi hissa "
        "dictionary, sorting ya ek extra variable se tez hoga.")
    name = f" '{title}'" if title else ""
    return ("Shuruaat kahan se karein", [
        f"Problem{name} ko pehle apne shabdon me samjho: input kya "
        "hai, output kya chahiye, aur example me jawab aisa kyun "
        "aaya. Example ko haath se solve karna hi aadhi problem hai.",
        "Constraints dekho — n kitna bada hai, wahi batayega ki "
        "kitna slow solution chalega. Chhota n hai toh seedha "
        "nested loop bhi chalega; bada n hai toh ek pass wala "
        "tareeka sochna padega.",
        level3,
    ])


# --------------------------------------------------------------------------
# Main entry
# --------------------------------------------------------------------------

def _rule_hint(*, verdict: str, error_type: str, error_message: str,
               failing: dict | None, tags: list[str],
               problem_title: str) -> tuple[str, list[str]]:
    detected = _detect_error_type(error_type, error_message)
    verdict_key = (verdict or "").strip().lower()

    if "accepted" in verdict_key:
        return ("Accepted — badhai ho!", [
            "Solution chal gaya! Ab ek kadam aage: kya ye aur tez ho "
            "sakta hai? Analyze karke complexity dekho aur editorial "
            "se compare karo.",
            "Edge cases tumne handle kar liye — ab wahi problem bina "
            "dekhe dobara likhne ki koshish karo, ya usi pattern ki "
            "ek aur problem uthao. Pattern yaad rakhna hi asli jeet hai.",
            _tag_approach(tags) or (
                "Is problem ka pattern note kar lo: kaun si trick "
                "kaam aayi? Agli baar waisa hi sawaal dikhe toh "
                "pehchan turant ho jayegi."),
        ])


    if detected in _ERROR_HINTS and (
            error_type or error_message
            or "error" in verdict_key or "compile" in verdict_key):
        title, levels = _ERROR_HINTS[detected]
        if error_message and _clip(error_message, 120) not in levels[0]:
            levels = [levels[0] + f" (Error: {_clip(error_message, 120)})",
                      levels[1], levels[2]]
        return title, levels

    if "time limit" in verdict_key or verdict_key == "tle":
        approach = _tag_approach(tags)
        return ("Solution slow hai — TLE", [
            "Jawab sahi disha me hai lekin time zyada lag raha hai. "
            "Constraints me n dekho aur apni complexity ginno: nested "
            "loop hai toh n bada hote hi phatega. Analyze wala button "
            "dabakar apni complexity check karo.",
            "Sabse mehenga hissa dhoondho: loop ke andar baar-baar "
            "wahi kaam toh nahi ho raha? List me 'in' check, baar-"
            "baar sort, ya string jodna — ye chhupay hue slow kaam "
            "hain. Set/dictionary lookup list se kahin tez hota hai.",
            approach or (
                "Approach: ek loop kam karne ka tareeka dhoondho — "
                "hash map se lookup, pehle sort karke two pointers, "
                "ya prefix sum se range queries. Ek level kam hote "
                "hi TLE aksar khatam ho jaata hai."),
        ])

    if "memory" in verdict_key:
        return _ERROR_HINTS["MemoryError"]

    if "compile" in verdict_key:
        return _ERROR_HINTS["SyntaxError"]

    if "runtime" in verdict_key or "error" in verdict_key:
        return ("Program crash ho raha hai", [
            "Program beech me ruk gaya. Error message ki aakhri line "
            "padho — wahi asli wajah hai, aur line number bhi wahi "
            "milta hai. Us line par kaun si value aisi ho sakti hai "
            "jo crash kare?",
            "Aksar wajah ye hoti hain: index boundary ke bahar, zero "
            "se divide, khaali list par pehla element, ya input "
            "format ka mismatch. Chhote aur edge inputs par chalakar "
            "dekho crash kahan hota hai.",
            "Approach: crash wali line se pehle values check karo "
            "(dry-run best hai) aur us case ko alag se handle karo. "
            "Khaali/ek element wala input sabse pehle test karo.",
        ])

    if "wrong" in verdict_key or failing:
        title, levels = _wa_hint(failing)
        approach = _tag_approach(tags)
        if approach and "Approach:" in levels[2]:
            levels = [levels[0], levels[1],
                      levels[2] + " " + approach]
        return title, levels

    return _stuck_hint(tags, problem_title)


def _gemini_hint(*, code: str, language: str, problem_title: str,
                 tags: list[str], verdict: str, error_type: str,
                 error_message: str, failing: dict | None,
                 level: int) -> str | None:
    """Try Gemini; return hint text or None on ANY failure."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    model = os.environ.get("GEMINI_MODEL", _DEFAULT_MODEL).strip() \
        or _DEFAULT_MODEL
    failing_text = ""
    if failing:
        failing_text = (
            f"\nFailing visible test input: {_clip(failing.get('input'))}"
            f"\nExpected: {_clip(failing.get('expected'))}"
            f"\nStudent output: {_clip(failing.get('actual'))}")
    prompt = (
        "Tum CodeArena ke Hinglish coding mentor ho. Student ko ek "
        f"graduated hint do, level {level} of 3 "
        "(1 = sirf direction, 2 = stronger nudge, "
        "3 = near-approach lekin solution nahi).\n"
        "Rules: Roman Hinglish me jawab do, 3-5 lines. "
        "Poora solution ya solution code KABHI mat do, code block mat "
        "likho. Sirf hint do taaki student khud likh sake.\n"
        f"Problem: {_clip(problem_title, 120) or 'unknown'} "
        f"(tags: {', '.join(tags or []) or 'none'})\n"
        f"Language: {language or 'python'}\n"
        f"Verdict: {verdict or 'not submitted yet'}\n"
        f"Error: {error_type} {_clip(error_message)}"
        f"{failing_text}\n"
        f"Student code:\n{_clip(code, 4000)}"
    )
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": 400},
    }).encode("utf-8")
    request = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent",
        data=payload,
        headers={"Content-Type": "application/json",
                 "x-goog-api-key": api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(
                request, timeout=_GEMINI_TIMEOUT) as response:
            data = json.loads(response.read().decode("utf-8"))
        parts = data["candidates"][0]["content"]["parts"]
        text = "".join(part.get("text", "") for part in parts).strip()
    except Exception:
        return None
    if not text or "```" in text:
        return None
    return text[:1200]


def mentor_hint(*, code: str = "", language: str = "",
                problem_title: str = "", tags: list[str] | None = None,
                verdict: str = "", error_type: str = "",
                error_message: str = "", failing: dict | None = None,
                level: int = 1) -> dict[str, Any]:
    """Return {hint, title, level, max_level, source}."""
    level = max(1, min(MAX_LEVEL, int(level or 1)))
    tags = list(tags or [])
    title, levels = _rule_hint(
        verdict=verdict, error_type=error_type,
        error_message=error_message, failing=failing, tags=tags,
        problem_title=problem_title)
    gemini_text = _gemini_hint(
        code=code, language=language, problem_title=problem_title,
        tags=tags, verdict=verdict, error_type=error_type,
        error_message=error_message, failing=failing, level=level)
    if gemini_text:
        return {"hint": gemini_text, "title": title, "level": level,
                "max_level": MAX_LEVEL, "source": "gemini"}
    return {"hint": levels[level - 1], "title": title, "level": level,
            "max_level": MAX_LEVEL, "source": "rules"}


