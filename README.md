# Compiler (CodeArena) — Professional Online Judge Platform

A full LeetCode-style coding platform built end to end: paste code in any
of five languages and CodeArena **auto-detects the language**, runs it
**live in a real terminal** (output streams as the program prints), reports
**proper errors with the exact line highlighted**, and judges it on visible
+ hidden tests. Plus an **Admin Studio** for problems/test cases, **PDF
bulk import** with review-before-publish, profiles, streaks, a leaderboard,
**timed contests** with penalty scoring, frozen leaderboard and Elo-style
rating, **editorials + progressive hints**, per-problem **discussion**,
**runtime percentile** ("beats X%") with a distribution chart, study plans,
and a server-to-server judge API so the platform can be integrated into
**MyLAT** (Core PHP 8.2 + MySQL) without MyLAT ever executing candidate code.

**v14 Studio tools (backend):** mutation testing (Python AST mutants —
operator/compare/constant/and-or/+= swaps, max 12 — run only against the
student's own visible tests, never hidden ones; score = killed/total),
runtime heatmap (generated inputs, sizes 10–5000 × sorted/reverse/random/
duplicates/negative-mix, Python/JS/C/C++, 2s per cell), semantic diff of
two solutions (loop depth, recursion, data structures, closed-form vs
loop, sorting, two-pointer, complexity estimate — Hinglish differences),
live complexity meter (fast static time/space estimate with good/warn/bad
level and Hinglish reasons, nothing executes), and auto edge-case tests
(empty/zero/single/duplicates/negatives/large values actually run, with
crashes/timeouts returned as counterexamples). Keyboard heatmap is
frontend-local by design — no backend endpoint. All endpoints require
login; executing ones share the judge rate limiter and sandbox.

**v12 Compiler Engine:** Studio gains an Engine tab — real assembly view
(C/C++ gcc/g++ -S Intel syntax with DWARF source-line→instruction mapping,
Python dis bytecode, JS V8 Ignition bytecode, Java javap), optimization
ladder (-O0..-O3 compile/run time, binary size, instruction count compared),
AddressSanitizer+UBSan runs with parsed leak/overflow/UB findings,
coverage heatmap + profiler (Python settrace+cProfile, C/C++ gcov),
WebAssembly compilation via clang wasm32 (pure functions export and run
in the browser), and a judge-engine panel (sandbox rlimits, hash-based
compile cache with hit/miss stats, queue limits; admin sees queue stats).
WASM is nostdlib — printf/cin programs honestly fail with a pure-function
hint. Sanitizer/coverage limits are stated in the UI, never faked.
**v11 Compiler Core Studio:** the workspace gains a Studio tab with a
real Python debugger (gutter breakpoints, continue/step-over/step-in,
watch table, call stack), time-travel execution scrubbing with a
variable-change timeline, live AST flowchart, data-structure detection
(list/dict/set/linked-list/tree/graph visuals) with a stack/heap memory
map, Hinglish line-by-line explain + code review + algorithm
fingerprint + lint markers, ask-your-code questions answered from trace
evidence, two-solution performance benchmark on generated large inputs,
multi-file Python projects (run/save/load), share links + embed page,
GitHub public-file import, solution export, execution-movie HTML export,
and Monaco IntelliSense (snippets, keywords, user symbols, hover docs).
Debugger/trace/flowchart/inspect are Python-only and say so in the UI;
explain/review/fingerprint are rule-based (Gemini only optionally
enhances the suggestion when GEMINI_API_KEY is configured).
**v10.2 Syntax palette:** Stripe-classy gradient + frosted glass UI in
compiler syntax colors (navy/electric-blue/cyan/violet).
**v9 Liquid Arena Glass:** bold creative glassmorphism — deep ink-teal
scene with floating glass orbs/shards and mouse parallax, specular-rim
liquid glass material with chromatic fringe, huge overlapping display
typography (outline / solid / emerald), tilted live terminal with floating
glass chips, bento Crazy-Modes grid with tilt + light-tracking cards,
liquid gloss-sweep buttons and a floating dock nav with sliding pill.
Editor stays solid dark for readability.
**v7 Crazy Modes:** thirteen
practice modes — Ghost Race (race your recorded past best / anonymized top
solver), Reverse Engineering + Code Golf (mystery-rule inference tested on
unseen inputs, shortest-code scoring vs par), Bug Hunt (28 machine-verified
injected-bug challenges), Break My Code (reference-verified edge-case
attacks with counterexamples), Algorithm Visualizer Arena (bubble/quick/
merge sort, binary search, BFS/DFS/Dijkstra with live counters), Hinglish
Interview Simulator (phased mock interview + scorecard), Weakness Radar
(topic strength + 7-day personal plan), Verified Skill Certificate
(proctored-contest pass → QR-verifiable, SHA-256 tamper-evident certificate
with public verify page), Classroom Live (teacher room, live student grid,
stuck detection), Code Translate (Python ↔ C++/Java, line-mapped, run-
verified), Submission Replay (submission-history frames), 8-player
Tournament knockout bracket, and a Problem Generator (template-generated,
reference-verified before publishing). Hidden tests never appear in the
student UI; help modes are practice-only; contest proctoring stays fixed
always-on.

**v5 Integrity Engine:** always-on contest proctoring (see below).

**v6 practice layer (backend):** visual Python dry-run, static code
analyzer, Hinglish graduated mentor hints, daily problem, XP/levels,
activity feed and 1v1 battles (see "Practice API (v6)" below).

**v4 platform layer:** 60-problem bank (50 new original problems, every
expected output verified by running reference solutions), contest mode with
server-side time enforcement, editorial/hints, discussion with upvotes and
moderation, runtime percentile + peak-memory reporting, topic/company tags,
curated study plans, token-similarity plagiarism flags, profile heatmap /
badges / topic chart / rating, admin analytics + CSV export, and a Docker
sandbox deployment path.

**Stack:** Python 3.12 · FastAPI · SQLite · vanilla JS SPA · Monaco editor +
xterm.js (both vendored locally — the workspace works fully offline, no CDN
dependency) · Server-Sent Events streaming · pypdf + reportlab for PDF
import. No frontend build step.

<!-- Screenshots: add docs/screenshots/home.png, workspace.png, admin.png,
     import-preview.png before publishing. -->

## Quick start

```bash
cd personal-compiler
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m app.seed            # demo accounts + 60 problems + study plans + demo contests
uvicorn app.main:app --reload --port 8000
# open http://127.0.0.1:8000
```

The server also auto-seeds on startup, so `uvicorn` alone is enough for a
first run. `python -m app.seed --reset` wipes and reseeds the database.

### Demo accounts (local only — change before any real deployment)

| Role    | Email                    | Password     |
|---------|--------------------------|--------------|
| Admin   | `admin@codearena.local`  | `Admin@123`  |
| Student | `student@codearena.local`| `Student@123`|

## What students get

- **Problem bank** with search, difficulty and tag filters, solved/attempted
  status, acceptance rate and submission counts.
- **Auto language detection**: paste Python, JavaScript, Java, C++ or C —
  the editor shows `Detected: Python 3 · 99%`, syntax highlighting switches
  automatically, and the backend re-detects on run (source of truth).
  Manual override always available; ambiguous snippets ask you to pick.
- **Workspace**: resizable split panes — statement | Monaco editor |
  bottom panel with **Test Cases / Terminal / Result / Submissions** tabs.
  Editor settings (font size, tab size, dark/light), fullscreen, reset,
  format, practice timer, autosaved drafts per problem/language,
  `Ctrl+Enter` run, `Ctrl+Shift+Enter` submit.
- **Live terminal** (xterm.js): compile steps (`$ g++ -O2 -std=c++17 …`),
  output streamed line-by-line over SSE while the program runs, type stdin
  directly into the terminal during a custom run, **Stop** button kills the
  process, exit code + runtime shown at the end.
- **Proper errors**: compile/runtime errors parsed into type, message and
  line number (Python traceback, JS stack, gcc/g++, Java), friendly summary
  card, click to jump to the highlighted line in the editor — raw output
  stays in the terminal.
- **Test-case panel**: every visible test with input/expected, live
  pending → running → passed/failed status per test, expected-vs-actual
  diff on failure, add your own custom tests. Hidden tests appear as
  locked cards with pass/fail ticks on submit; their data never leaves the
  server.
- **Run** judges visible + custom tests. **Submit** judges visible +
  hidden; hidden inputs/outputs are redacted in every response and stream.
- **Profile**: solved by difficulty, acceptance rate, day streak, recent
  submissions. **Leaderboard** ranked by distinct problems solved.
- **Contests**: join timed rounds, live countdown, per-problem points,
  penalty = solve minute + N per wrong submission, live leaderboard with
  per-problem cells, optional leaderboard freeze, final results and
  Elo-style rating updates. The **server clock** enforces start/end —
  late submissions are rejected with 409.
- **Hints + Editorial** tabs in the workspace: hints unlock one by one
  (tracked per user); the editorial (approach, complexity, reference
  solution) unlocks after an Accepted submission, or on demand with a
  warning.
- **Discussion** tab per problem: threads, replies, upvotes,
  markdown-lite, author/admin moderation.
- **Runtime percentile**: on Accepted, "beats X% of N Accepted
  submissions" computed from real submission data, with a 10-bucket
  distribution chart and peak memory (child RSS) where measurable.
- **Study plans** (30-Day Arena, Interview Core Patterns, DP Bootcamp)
  with progress from your Accepted submissions; problem list filters by
  topic **and** company-style tag.
- **Profile extras**: 365-day activity heatmap, 9 badges, solved-by-topic
  chart, contest rating + history.
- Languages: **Python 3, JavaScript (Node), C++17, C11, Java** — toolchain
  auto-detection disables any language whose compiler is missing, with a
  clear "Language Unavailable" verdict instead of a crash.
- Verdicts: `Accepted`, `Wrong Answer`, `Runtime Error`, `Compile Error`,
  `Time Limit Exceeded`, `Language Unavailable`, with passed/total and
  runtime in milliseconds.

## What admins get (Admin Studio)

- **Dashboard**: problems, test cases, students, submissions, acceptance
  rate, verdict breakdown, recent submissions.
- **Problem editor**: title, slug, difficulty, tags, statement
  (markdown-ish), input/output format, constraints, examples, per-language
  starter code, per-problem time limit, publish/draft toggle — and a
  dynamic test-case builder: add/remove rows, each with input, expected
  output and a **Visible/Hidden** toggle. Aim for 4–5+ tests per problem.
- **PDF import**: upload a templated PDF containing many problems and all
  their test cases (each marked `Visibility: visible|hidden`), review the
  parsed preview, edit/fix anything, then confirm as drafts or published.
  Nothing is ever blindly published. A ready-to-import sample is at
  [`docs/codearena-import-template.pdf`](docs/codearena-import-template.pdf)
  and downloadable from the Import page.
- **Users** list with solved/submission counts.
- **Contests**: create timed contests (window, penalty, freeze, problem
  set with points), delete, watch participation.
- **Analytics**: per-problem acceptance, contest participation,
  submissions by language, **similarity flags** (token n-gram Jaccard
  ≥ 0.85 between different users' Accepted contest solutions — renaming
  variables does not defeat it), and **submissions CSV export**.
- **Editorial editor API**: `PUT /api/admin/problems/{id}/editorial`
  sets approach, complexity, reference solutions, hints, company tags.

### PDF template format

```text
=== PROBLEM ===
Title: Multiply Two Numbers
Slug: multiply-two-numbers
Difficulty: Easy
Tags: Math, Basics
Time Limit (ms): 2000
Statement:
Read two integers and print their product.
Input Format:
A single line containing two space-separated integers a and b.
Output Format:
Print a * b as a single integer.
Constraints:
- -10^6 <= a, b <= 10^6
Example:
Input:
4 5
Output:
20
Explanation:
4 * 5 = 20.
Test Case:
Visibility: visible
Input:
4 5
Output:
20
Test Case:
Visibility: hidden
Input:
1000000 1000000
Output:
1000000000000
=== END PROBLEM ===
```

Repeat the block for every problem. Markers are case-insensitive, `Slug`
is optional (auto-generated from the title), and parse problems are
reported per problem in the preview with clear error messages. PDFs are
capped at 10 MB, admin-only, and treated as plain text data — nothing in a
PDF is ever executed. Scanned/image PDFs are rejected with an explanation.

## Architecture

```text
Browser (SPA: home / problems / workspace / admin / profile / leaderboard)
   │  session cookie (HttpOnly)            MyLAT (PHP 8.2 + MySQL)
   ▼                                            │  X-API-Key, server-to-server
┌───────────────────────────────────────────────────────────────┐
│ FastAPI app (app/main.py)                                     │
│  auth · problems · judge endpoints · admin · PDF import       │
│  ┌─────────────┐  ┌──────────────┐  ┌───────────────────────┐ │
│  │ app/auth.py │  │ app/judge.py │  │ app/pdf_import.py     │ │
│  │ PBKDF2 +    │  │ subprocess   │  │ pypdf parse +         │ │
│  │ sessions    │  │ execution    │  │ reportlab template    │ │
│  └─────────────┘  └──────────────┘  └───────────────────────┘ │
│  app/db.py — SQLite (users, sessions, problems, test_cases,   │
│              submissions)                                     │
└───────────────────────────────────────────────────────────────┘
```

| Module | Responsibility |
|---|---|
| `app/main.py` | REST API, auth guards, admin CRUD, PDF import endpoints, UI serving |
| `app/judge.py` | Execution engine: compile/run, timeouts, output caps, verdicts, hidden-test redaction |
| `app/detect.py` | Heuristic language detector (weighted syntax signals, confidence, ambiguous handling) |
| `app/errors.py` | Structured error parsers: Python, JavaScript, gcc/g++, Java |
| `app/streaming.py` | Live executions: async subprocess streaming over SSE, interactive stdin, stop/kill, per-user concurrency + rate limits |
| `app/db.py` | SQLite schema + serialization (hidden tests only serialized for admins/judge) |
| `app/auth.py` | PBKDF2-HMAC-SHA256 password hashing, hashed opaque session tokens |
| `app/pdf_import.py` | Template parser, error reporting, sample PDF generation |
| `app/seed.py` | Idempotent seeding: demo accounts + 60 problems + plans + demo contests |
| `app/platform.py` | v4 platform: contests/rating, editorial/hints, discussion, percentile, study plans, similarity, analytics |
| `app/v6.py` | v6 practice router: dry-run, analyzer, mentor, daily, XP, activity, 1v1 battles |
| `app/tracer.py` | Visual dry-run: sandboxed `sys.settrace` runner, step/locals/stack capture |
| `app/analyzer.py` | Static complexity + quality analysis (AST for Python, heuristic estimate otherwise) |
| `app/mentor.py` | Hinglish graduated hints (rule-based; optional Gemini with honest fallback) |
| `app/security.py` | Production-mode check, batch-judge + failed-login rate/concurrency limiters, CSV formula-injection escaping |
| `app/bank.py` | 50 original bank problems with verified tests, editorials, hints |
| `app/editorials.py` | Editorials/hints for the original 10 problems |
| `app/problems.py` | Seed problem bank (original statements, stdin→stdout contract) |
| `app/static/` | SPA frontend (no build step) |
| `mylat-integration/` | PHP 8.2 client, MySQL schema, integration guide |

### Database schema

- `users(id, username, email, display_name, password_hash, role, created_at)`
- `sessions(token_hash, user_id, created_at, expires_at)`
- `problems(id, slug, title, statement, input_format, output_format,
  constraints_json, examples_json, difficulty, tags_json, starter_code_json,
  time_limit_ms, is_published, created_by, created_at, updated_at)`
- `test_cases(id, problem_id, input, expected_output, is_visible, sort_order)`
- `submissions(id, user_id, problem_id, language, code, verdict, passed,
  total, runtime_ms, memory_kb, source, contest_id, created_at)` — `source`
  is `web`, `api` (MyLAT), `contest` or `battle`.
- v4 tables: `editorials`, `hints`, `hint_unlocks`, `discussion_posts`,
  `discussion_votes`, `contests`, `contest_problems`,
  `contest_participants`, `study_plans`, `study_plan_items`,
  `similarity_flags`, `rating_history`; `users.rating` (default 1500),
  `problems.company_tags_json`. Migrations apply automatically to
  pre-v4 databases.
- v6 tables: `battles(id, code UNIQUE, problem_id, host_id, guest_id,
  status, duration_sec, started_at, ends_at, winner_id, created_at)` and
  `battle_players(battle_id, user_id, passed, verdict, submissions,
  finished_at)` — `passed` is a count only; hidden test data is never
  stored in or returned from battle rows. Created automatically by
  `init_db()` on existing databases (no migration step needed).

### Auth and roles

- Register/login/logout with an HttpOnly, SameSite=Lax session cookie
  (7 days). Passwords: PBKDF2-HMAC-SHA256, 240k iterations, per-user salt.
  Only SHA-256 hashes of session tokens are stored.
- Roles: `student` and `admin`. Admin APIs always require an admin session.
- Judge endpoints (`/api/run`, `/api/submit`, `/api/custom`) accept either a
  logged-in session **or** a valid `X-API-Key` (MyLAT server-to-server).
  An API key is **not** an admin credential.

## Judge design and security model

- Every submission compiles/runs in a fresh temp directory via `subprocess`
  (never `shell=True`), with a hard per-test wall-clock timeout (per-problem
  `time_limit_ms`, default 2000 ms), a 64 KB output cap and a 100 KB code cap.
  Output is drained with the cap applied **while the program runs** (excess
  is discarded, never buffered), in both the batch judge and the streaming
  engine (256 KB sink/emit cap there).
- **Scrubbed environment:** executed code only ever sees `PATH`,
  `HOME=<workdir>`, `LANG=C.UTF-8` and `TMPDIR=<workdir>` — server secrets
  (`CODEARENA_API_KEY`, cloud credentials, …) are never inherited.
- **Process-group kill:** each compile/run child starts its own session;
  timeout and the Stop button SIGKILL the whole process group, so children
  spawned by student code cannot outlive the run.
- **POSIX rlimits** (`preexec_fn`): CPU seconds, address space (512 MB for
  Python/C/C++; 2 GB for Node and 4 GB for the JVM, whose runtimes reserve
  gigabytes of *virtual* space before user code runs), file-size cap,
  core dumps off, and a generous per-UID process cap for non-root.
- Hidden-test redaction is enforced in the judge itself: input/expected/
  actual are only included for the first `reveal_count` (visible) tests.
  In streaming test/submit mode **neither stdout nor stderr is streamed**
  (a program could echo the hidden input it was fed to stderr); visible-test
  details arrive in the `test_result` event.
- **Admission control:** streaming executions and the batch endpoints
  (`/api/run`, `/api/submit`, `/api/custom`, contest submit) share **one**
  limiter bucket — 30 runs/minute and 2 concurrent per user (per IP for
  API-key callers; a MyLAT exam server calling for many candidates shares
  that IP bucket, so raise `CODEARENA_RATE_LIMIT` /
  `CODEARENA_MAX_CONCURRENT` for such a deployment), then `429`. Failed logins are throttled at 10/minute/IP
  (successful logins don't count, so a classroom NAT can't lock itself out).
- **Contest/problem visibility:** unpublished contests and draft problems
  are a plain `404` for non-admins on every endpoint (join, leaderboard,
  submit, proctoring, hints, editorial, discussion, percentile). The
  leaderboard freeze applies to the board inside the contest-submit
  response too, not just the leaderboard endpoint. Upcoming contests mask
  problem titles **and slugs** (`locked-1`, …) in list/detail/join
  responses. Note the problem statement itself is public practice content —
  masking hides the contest linkage; for a contest that must stay secret,
  keep its problems as **drafts** until it starts (joined students can
  still submit them inside the contest, but cannot practise beforehand).
- **Production mode:** set `CODEARENA_ENV=production` on Render / any HTTPS
  deployment (there is no `render.yaml` in this copy — add the variable in
  the Render service env, or in `render.yaml` in the deployed repo copy).
  It disables `/docs`, `/redoc` and `/openapi.json`, sets the `Secure`
  flag on the session cookie and sends HSTS. `Referrer-Policy` and
  `X-Content-Type-Options: nosniff` are always sent. CSP stays
  `frame-ancestors *` with deliberately no `X-Frame-Options`, because
  `/embed` must be iframable by MyLAT; restrict `frame-ancestors` to the
  MyLAT origin if the embed gets a single fixed host.
- Admin CSV export escapes spreadsheet formula injection (cells starting
  with `=`, `+`, `-` or `@` are quote-prefixed), and the `X-API-Key`
  check uses `hmac.compare_digest`.
- **Honest limitation:** in subprocess mode the **network cannot be
  blocked** and the filesystem is the host's. Subprocess isolation is
  suitable for local use, a classroom, or a single-tenant judge service.
  It is **not** a production sandbox for arbitrary public code execution.
  **Docker mode is the isolation path** (below): per-run containers with
  `--network none` and CPU/memory/pids caps, or delegate execution to
  Judge0 — the API surface stays the same. The judge must always run as a
  separate service from any app that holds user data (that is exactly why
  MyLAT calls it over HTTP).

### Docker sandbox deployment

```bash
docker compose up --build     # http://127.0.0.1:8000
```

`Dockerfile` builds one image with FastAPI + all five toolchains
(Python, Node, gcc/g++, JDK), running as a non-root user.
`docker-compose.yml` caps the judge container (2 CPU, 1 GB, pids 512,
read-only root, tmpfs /tmp, `no-new-privileges`, DB on a volume).
Two sandbox modes via `CODEARENA_SANDBOX`:

- `subprocess` (default): code runs as a subprocess inside the capped
  container — the container is the isolation boundary.
- `docker`: every run additionally spawns a throwaway container
  (`--network none`, 256 MB, 1 CPU, pids 128, read-only root). Needs the
  Docker socket mount (commented in compose; socket access is
  root-equivalent on the host — only on hosts you control). In this mode
  the container limits replace the subprocess rlimits (which would
  otherwise apply to the docker CLI client); the scrubbed environment
  and process-group kill still apply.

Honest status: Docker was not available on the build machine, so the
image/compose are config-validated (YAML parses, limits reviewed) but
**not live-verified**. Verify with `docker compose up --build` and
`/api/health` on your machine.

## MyLAT integration

See [`mylat-integration/INTEGRATION.md`](mylat-integration/INTEGRATION.md):
dependency-free PHP 8.2 `JudgeClient`, a `coding_submissions` MySQL schema,
an example exam page, and deployment notes (judge on a VPS/Docker, MyLAT
stays where it is). Set `CODEARENA_API_KEY` on the judge and pass the same
key from PHP. `/embed` serves the UI for iframe embedding.

## Configuration

Copy `.env.example` and export what you need:

| Variable | Purpose |
|---|---|
| `CODEARENA_ENV` | Set to `production` on Render/HTTPS: disables `/docs` + OpenAPI, Secure cookie, HSTS (leave unset for local dev) |
| `CODEARENA_API_KEY` | Enables X-API-Key judge access for MyLAT |
| `CODEARENA_DB_PATH` | SQLite file location (default `./codearena.db`) |
| `CODEARENA_TIME_LIMIT` | Default per-test limit in seconds (default 2) |
| `CODEARENA_MAX_CONCURRENT` | Max simultaneous executions per user (default 2) |
| `CODEARENA_RATE_LIMIT` | Max execution starts per user per minute, streaming + batch (default 30) |
| `CODEARENA_LOGIN_RATE_LIMIT` | Max failed logins per IP per minute (default 10) |
| `CODEARENA_SANDBOX` | `subprocess` (default) or `docker` per-run containers |
| `CODEARENA_SANDBOX_IMAGE` / `_MEMORY` / `_CPUS` | Sandbox image and limits |
| `GEMINI_API_KEY` | Optional: enables Gemini mentor hints (rule-based fallback on any failure; never required) |
| `GEMINI_MODEL` | Optional Gemini model override for mentor hints (default `gemini-2.0-flash`) |

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -q
```

**161 tests** (160 passing + 1 Java-toolchain test skipped on machines
without a JDK) cover judge verdicts in Python/JavaScript/C++/C, hidden-test
redaction, auth flows, role enforcement, admin problem CRUD with
publish/unpublish, submission persistence, profile/leaderboard stats, the
full PDF import path (template generation → parse → preview → confirm →
student solves with hidden tests enforced), **language detection for all
5 languages + ambiguous snippets, structured error parsing per language,
and the streaming execution API** (chunked output events, compile steps,
interactive stdin, stop-kills-infinite-loop, ownership, concurrency limit),
**and the v4 platform**: contest lifecycle + server-side time enforcement,
penalty scoring, rating finalization (idempotent), progressive hint
unlock, editorial gating, discussion CRUD/upvote/moderation, percentile
math, 50-problem bank integrity with reference solutions Accepted through
the judge, similarity flagging of renamed copies, study plans, profile
extras and admin analytics/CSV, **contest proctoring** (consent, event
severity/locking, admin report), and **security regressions**
(`tests/test_security_fixes.py`: env scrubbing, process-group kill,
rlimits, hidden-test stderr streaming, freeze/unpublished/upcoming/draft
visibility, rate + concurrency limits, output-flood caps, production
docs/cookie/headers, CSV formula injection), **and the v6 practice
layer** (`tests/test_v6.py`: tracer steps/stack/exception/step-cap/
timeout-partial-trace, analyzer complexity cases, mentor levels with no
solution code and Gemini fallback, daily determinism/rotation, XP math,
battle lifecycle/expiry/rematch, hidden-test non-leakage in battles).

### Streaming / detection API

| Endpoint | Purpose |
|---|---|
| `POST /api/detect` | `{code}` → detected language, confidence, per-language scores, signals |
| `POST /api/executions` | Start a live execution (`mode: custom|tests|submit`, `language: "auto"` allowed) |
| `GET /api/executions/{id}/events` | SSE stream: `command`, `stdout`, `stderr`, `test_start`, `test_result`, `compile_error`, `runtime_error`, `exit` |
| `POST /api/executions/{id}/stdin` | Type stdin into a running custom execution |
| `POST /api/executions/{id}/stop` | Kill a running execution |
| `GET /api/health` | Status, version, features, limits, toolchain versions per language |

`/api/run`, `/api/submit`, `/api/custom` also accept `language: "auto"` and
return the detection result alongside structured `errors`.

### Platform API (v4)

| Endpoint | Purpose |
|---|---|
| `GET /api/contests` · `GET /api/contests/{id}` | Contest list/detail (problems locked pre-start) |
| `POST /api/contests/{id}/join` | Register for a contest |
| `POST /api/contests/{id}/submit` | Contest submission (time-enforced, scored) |
| `GET /api/contests/{id}/leaderboard` | Live/frozen/final board; finalizes rating after end |
| `POST /api/admin/contests` · `DELETE /api/admin/contests/{id}` | Admin contest management |
| `GET /api/problems/{slug}/hints` · `POST …/hints/{id}/unlock` | Progressive hints |
| `GET /api/problems/{slug}/editorial?reveal=true` | Editorial (solve-gated) |
| `GET/POST /api/problems/{slug}/discussion` | Threads + replies |
| `POST /api/discussion/{id}/vote` · `DELETE /api/discussion/{id}` | Upvote toggle, moderation |
| `GET /api/problems/{slug}/percentile?runtime_ms=` | Beats-% + distribution |
| `GET /api/study-plans` · `GET /api/tags` | Plans with progress, topic/company tags |
| `GET /api/profile/extras` | Heatmap, badges, topics, rating |
| `GET /api/admin/analytics` · `GET /api/admin/submissions.csv` | Analytics + export |
| `GET /api/admin/similarity-flags` | Plagiarism flags |

### Practice API (v6)

Practice help only — contests stay locked/proctored exactly as in v5, and
hidden tests never appear in any v6 response (battle judging runs with
`reveal_count=0`; only the passed **count** is returned). All endpoints
require login except `GET /api/daily` and `GET /api/activity`.

| Endpoint | Purpose |
|---|---|
| `POST /api/dry-run` | `{code, stdin, problem_slug, language}` → visual trace (Python only, else 422): up to 600 steps `{i, line, event, func, locals, stack, stdout_so_far}`, plus `truncated`, `error`, `output`, `exit_ok`. Sandboxed subprocess (scrubbed env, rlimits, process-group kill), 5s timeout, partial steps returned on timeout. Rate-limited like the judge. |
| `POST /api/analyze` | `{code, language, problem_slug}` → estimated time/space complexity with `reasoning`, loop depth, recursion, patterns, data structures, quality score 0–100 + suggestions, plus `editorial_complexity` and a `comparison` note. Python via AST; other languages are an honest heuristic estimate (`confidence: "low"`). |
| `POST /api/mentor` | `{code, language, problem_slug, verdict, error_type, error_message, failing, level}` → Hinglish graduated hint (levels 1–3, never the solution/code) with honest `source`: `"rules"`, or `"gemini"` only when `GEMINI_API_KEY` is set and the call succeeds. |
| `GET /api/daily` | Deterministic daily problem (SHA-256 of the UTC date over published slugs): `{date, problem, solved_by_me, xp_reward: 50}`. Public; `solved_by_me` is false when logged out. |
| `GET /api/me/xp` | XP recomputed from submissions/battles (no stored counter): first Accepted per problem Easy 100 / Medium 200 / Hard 350, +50 per distinct date the daily problem was accepted that date, +150 per battle win, current-streak bonus 10/day capped at 300. Levels 1–10 (Novice → CodeArena God) with `next_level_xp` and `progress_pct`. |
| `GET /api/activity?limit=15` | Recent Accepted submissions (username/display name, problem, difficulty, time). Public, limit clamped to 50. |
| `POST /api/battles` | `{problem_slug?, duration_sec}` → create a waiting battle with a 6-character join code (random published problem if slug omitted; duration clamped 120–1800s). |
| `POST /api/battles/join` | `{code}` → join as guest; battle goes active and the clock starts. 404 unknown code, 409 own/full/finished battle. |
| `GET /api/battles/{id}` | Battle state for the two players (403 for anyone else); auto-finishes past `ends_at` (Accepted first, else more passed, else draw). |
| `POST /api/battles/{id}/submit` | `{code, language}` → judged on visible + hidden tests, returns `{battle, result: {verdict, passed, runtime_ms}}` only. First Accepted wins immediately. Recorded as a normal submission (`source='battle'`), so XP/activity/solved state include it. |
| `POST /api/battles/{id}/rematch` | Finished battle + participant → new waiting battle, same problem/duration, caller hosts. |

Honest limits: dry-run is Python-only and traces at most 600 steps (the
program itself still runs to completion/timeout, so `output` is real);
analyzer complexity is a static estimate, not a proof; mentor hints are
rule-based unless a Gemini key is configured; battle state is
request/response only (no websocket push — clients poll
`GET /api/battles/{id}`); XP's streak component reflects the current
streak, so it can go down when a streak breaks.

## Roadmap

- PostgreSQL option + horizontal judge workers with a queue
- Judge0-style multi-host execution pool
- Contest clarifications + virtual contests

## 2-minute demo script

1. **Home** — "Paste code in any of five languages; it detects, runs live,
   and judges." Log in as the demo student.
2. **Sum of Two Numbers** — paste a C++ solution without touching the
   language selector: pill flips to `Detected: C++17 · 99%`, highlighting
   switches. Hit **Run**: test cards animate pending → running → passed,
   terminal shows `$ g++ -O2 -std=c++17 …` then per-test results.
3. **Break it** — introduce a compile error, Run: error card shows type +
   line, click it and the editor jumps to the highlighted line.
4. **Live terminal** — Custom run a program that prints with delays and
   asks for input; output streams line-by-line, type the answer into the
   terminal, then run an infinite loop and hit **Stop**.
5. **Submit** — Accepted 5/5, hidden tests shown as locked ticks.
6. **Admin Studio** — dashboard, create a problem with visible/hidden
   tests, then PDF import: upload the sample template, review the preview,
   confirm. Close with the MyLAT judge-API story.
7. **Platform layer (v4)** — open **Contests**: Weekly Arena is live with a
   countdown; join, submit, watch score + penalty land on the leaderboard.
   Back in a problem, unlock a **Hint**, read the **Editorial** after
   solving, post in **Discussion**. Submit shows **beats X%** with the
   distribution chart. Finish on **Profile**: heatmap, badges, rating.

## Resume bullets

- Built **CodeArena**, a full online judge platform (Python/FastAPI +
  SQLite + Monaco/xterm SPA): **auto language detection** across 5
  languages, **live streaming terminal** over SSE with interactive stdin
  and process stop, **structured error reporting** with editor line
  markers, visible/hidden test judging with per-test live status, auth
  with roles, profiles, streaks and a leaderboard.
- Designed an **Admin Studio** with a dynamic test-case builder and
  **PDF bulk import** (templated parsing with visibility markers,
  review-before-publish preview, draft/publish control).
- Architected the judge as an isolated microservice (subprocess execution,
  hard timeouts, output caps, hidden-test redaction, API-key auth) and
  shipped a dependency-free **PHP client + MySQL schema** to integrate it
  into a PHP assessment platform (MyLAT) without executing candidate code
  in the web process.
- Built the **contest + learning platform layer**: timed contests with
  server-side time enforcement, penalty scoring, frozen leaderboards and
  Elo-style rating; editorials with progressive hints; discussion with
  upvotes/moderation; runtime-percentile analytics; study plans;
  token-similarity plagiarism detection; admin analytics with CSV export;
  and a 60-problem original bank with machine-verified test data.
  Containerised with Docker Compose resource limits and an optional
  per-run container sandbox (no network, CPU/memory/pids caps).
- Built the **Integrity Engine**: always-on contest proctoring with
  mandatory camera/mic/identity/fullscreen pre-check, multi-signal
  on-device detection (face, voice, tab/fullscreen, clipboard, typing
  behaviour), an explainable 0–100 integrity score with episode
  aggregation/escalation/decay, anti-tamper rotating-nonce heartbeats,
  live admin monitoring with warn/message/lock actions, and exportable
  post-contest integrity reports.

## Integrity Engine — always-on contest proctoring (v5)

Proctoring is **fixed, not optional**: every contest is proctored in
enforce mode. There is no admin toggle to disable it and no monitor-only
path; admins may only tune the warning-episode limit. Practice solving
is never proctored.

- **Mandatory pre-check, no pass no entry:** camera + microphone,
  identity snapshot (captured and hashed on the device, never uploaded),
  fullscreen, and rules consent. The contest submission box stays hidden
  until the pre-check passes, and the server independently refuses
  submissions without it.
- **Multi-signal detection, on-device:** face presence / multiple faces /
  face-away and gaze-away episodes (FaceDetector where available),
  voice and loud-noise episodes from mic level (no audio stored), tab
  switch, window blur, fullscreen exit, copy/paste/cut (blocked),
  right-click, devtools/print/screenshot shortcuts, idle, second
  display, split-screen resize, VM/automation hints, and typing-behaviour
  signals (paste-like bursts, large code chunks, superhuman keystroke
  rate — AI-paste signatures). Only events leave the device.
- **Explainable integrity score (0–100):** weighted episodes with
  in-episode diminishing surcharge, repeat-episode escalation
  (1x/1.5x/2x…), and 45-minute half-life decay. Bands Clean / Watch /
  Flagged / Locked. Auto-lock below 50 or at the warning-episode limit.
  Every lost point traces to a named episode — admin and student both
  see *why*.
- **Anti-tamper heartbeat:** rotating nonce (replay flagged), monotonic
  sequence numbers (gaps flagged), server-side silence detection
  (client killed/disabled flagged), clock-skew check.
- **Live admin monitoring:** flagged-first dashboard auto-refreshing
  every 5s — score, band, episodes, current problem, heartbeat age,
  last event — with warn / message / lock / unlock actions delivered to
  the student on the next heartbeat, an evidence timeline, the score
  breakdown, and exportable post-contest integrity reports (CSV/JSON)
  cross-checked with code-similarity flags and a verdict recommendation.

Honest limits: browser proctoring is a strong deterrent and evidence
trail, not a guarantee — a second device, a spoofed camera feed, or a
modified browser can evade parts of it. Face/gaze signals depend on the
browser FaceDetector API and degrade gracefully without it. For
high-stakes exams, pair it with human invigilation.

