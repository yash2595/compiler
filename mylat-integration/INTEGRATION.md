# Integrating CodeArena into MyLAT

MyLAT is Core PHP 8.2 + MySQL + vanilla JS. CodeArena is a separate
Python/FastAPI **judge microservice**. MyLAT calls it server-to-server;
MyLAT itself never executes candidate code. That separation is deliberate:
running untrusted code inside the PHP web process would put the whole
MyLAT application, its database credentials and its files one exploit away
from a candidate's submission.

## Architecture

```
Candidate browser
      |
      v
MyLAT (PHP 8.2 + MySQL, existing hosting)
  - login, exam flow, candidate identity
  - stores submissions/results in coding_submissions table
      |
      |  HTTPS + X-API-Key header (server-to-server, JudgeClient.php)
      v
CodeArena judge (FastAPI, separate VPS / Docker container)
  - problem bank, visible + hidden tests
  - compiles/runs code in subprocess with timeout + output cap
  - returns verdict, passed/total, runtime — hidden test data never leaves
```

## Steps

1. **Deploy the judge separately** (see README "Deployment"). A small VPS
   or a Docker container is enough. It needs `python3`, `node`, `gcc`,
   `g++` and optionally a JDK for Java. Shared PHP hosting cannot run it —
   and should not: it needs process execution and isolation.
2. **Set a shared secret** on the judge:
   `CODEARENA_API_KEY=<long-random-string>` in its environment. Every
   `/api/*` call except `/api/health` then requires the `X-API-Key` header.
3. **Copy `JudgeClient.php`** into MyLAT (e.g. `includes/JudgeClient.php`).
   It has no dependencies beyond cURL.
4. **Create the results table** in the MyLAT database:
   `mysql mylat_db < schema.sql`
5. **Wire the exam page** following `example.php`: read candidate id from
   the MyLAT session, call `$judge->submit(...)`, then INSERT the verdict
   row with PDO. Never trust a verdict sent from the browser — always
   judge server-side and store what the judge returned.
6. **Configure MyLAT** with `CODEARENA_JUDGE_URL` and `CODEARENA_API_KEY`
   in server config/environment, not in committed code.

## Two integration styles

- **API style (recommended for exams):** MyLAT renders its own problem
  page (statement from `$judge->problem($slug)`) and posts code to its own
  PHP endpoint, which calls the judge. Full control over exam rules,
  timers and proctoring.
- **Embed style (practice / quick launch):** iframe the judge UI:
  `<iframe src="https://judge.example.com/embed" ...></iframe>`.
  The judge sends `Content-Security-Policy: frame-ancestors *`, so framing
  is allowed. Note the embedded UI judges and shows verdicts but does not
  write to MyLAT's database — use API style when results must be recorded
  against a candidate.

## API summary

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Liveness + available language toolchains |
| `GET /api/problems` | Problem list (slug, title, difficulty, tags) |
| `GET /api/problems/{slug}` | Statement, examples, visible tests |
| `POST /api/run` | Judge against visible tests (practice) |
| `POST /api/submit` | Judge against visible + hidden tests (exam) |
| `POST /api/custom` | Run once with custom stdin |

Verdicts: `Accepted`, `Wrong Answer`, `Runtime Error`, `Compile Error`,
`Time Limit Exceeded`, `Language Unavailable`.

## Operational notes

- Put the judge behind HTTPS and restrict it by firewall/API key so only
  MyLAT can call it. Candidates should never reach the judge API directly
  in exam mode.
- Run the judge container with CPU/memory limits and no network egress;
  the in-process timeout/output caps are a second line of defence, not a
  sandbox by themselves.
- Adding a problem = one entry in `app/problems.py` on the judge; MyLAT
  picks it up automatically through `/api/problems`.

## Platform update (v2)

CodeArena is now a full platform (accounts, Admin Studio, PDF import,
profiles, leaderboard) — the judge API above is unchanged, so this PHP
client keeps working as-is. Notes for exam integration:

- Judge endpoints accept either a browser session or your `X-API-Key`;
  API-key submissions are stored with `source = 'api'` and no CodeArena
  user, so MyLAT candidate identity stays in MyLAT's own tables
  (`schema.sql`).
- An API key is **not** an admin credential: admin/problem-management and
  PDF-import endpoints always require an admin login session.
- Problems and test cases can now be managed from the CodeArena Admin
  Studio (including bulk PDF import with visible/hidden test cases), so
  MyLAT automatically sees newly published problems via `GET /api/problems`.
- Per-problem time limits set in the Admin Studio are enforced by the judge.
