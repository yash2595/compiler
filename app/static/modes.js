"use strict";
/* CodeArena v9 Crazy Modes — ghost race, reverse+golf, bug hunt,
   break-my-code, visualizer, interview, weakness radar, certificate,
   classroom, translate, replay, tournament, generator. */

const MODES = [
  { route: "#/ghost", icon: "flame", name: "Ghost Race", tag: "Apne past best se race",
    desc: "Tera purana best run ghost bankar saamne daudta hai. Use hara, naya ghost bana." },
  { route: "#/reverse", icon: "spark", name: "Reverse + Golf", tag: "Rule guess karo, chhota code likho",
    desc: "Input-output dekhkar mystery rule pakdo, phir sabse chhote code me target output lao." },
  { route: "#/bug-hunt", icon: "target", name: "Bug Hunt", tag: "Bug pakdo, timer ke saath",
    desc: "Buggy code diya hai, failing test diya hai. Bug dhoondho, fix karo, score kamao." },
  { route: "#/break", icon: "bolt", name: "Break My Code", tag: "System tumhara code todega",
    desc: "Edge-case attacks tumhare solution par — duplicates, negatives, overflow, bada input." },
  { route: "#/visualizer", icon: "chart", name: "Visualizer Arena", tag: "Algorithm aankhon ke saamne",
    desc: "Sorting, binary search, BFS/DFS, Dijkstra — har step animated, counters live." },
  { route: "#/interview", icon: "users", name: "Interview Simulator", tag: "Mock interview, Hinglish me",
    desc: "Samjho → approach → code → test. Follow-up sawal aur scorecard ke saath." },
  { route: "#/weakness", icon: "gauge", name: "Weakness Radar", tag: "Kamzori kahan hai, plan kya hai",
    desc: "Topic-wise strength radar aur tumhare liye 7-day personal practice plan." },
  { route: "#/certificate", icon: "shield", name: "Verified Certificate", tag: "Proctored pass = QR certificate",
    desc: "Proctored contest pass karo, QR-verifiable certificate pao jise koi bhi check kar sake." },
  { route: "#/classroom", icon: "layers", name: "Classroom Live", tag: "Teacher room, live grid",
    desc: "Room code se class join karo. Teacher ko har student ki progress live dikhti hai." },
  { route: "#/translate", icon: "terminal", name: "Code Translate", tag: "Python ↔ C++ / Java",
    desc: "Line-by-line mapped translation, har line ki explanation, run karke verify bhi." },
  { route: "#/replay", icon: "play", name: "Submission Replay", tag: "Apni journey dobara dekho",
    desc: "Har submission par code kaise badla — verdicts ke saath frame-by-frame replay." },
  { route: "#/tournament", icon: "trophy", name: "Tournament", tag: "8-player knockout bracket",
    desc: "Bracket banao, doston ko bulao, knockout matches jeetkar champion bano." },
  { route: "#/generator", icon: "spark", name: "Problem Generator", tag: "Naya problem, turant",
    desc: "Topic + difficulty chuno — verified reference solution ke saath naya problem taiyaar." },
];

function modeHead(eyebrow, title, sub) {
  return `<div class="mode-head reveal">
    <a href="#/crazy" class="back-link">← Crazy Modes</a>
    <div class="page-eyebrow">${esc(eyebrow)}</div>
    <h1>${esc(title)}</h1><p>${esc(sub)}</p></div>`;
}
function editorHtml(id, initial = "", rows = 14) {
  return `<div class="mode-editor-wrap">
    <pre class="mode-gutter" id="${id}Gutter">1</pre>
    <textarea id="${id}" class="mode-editor" rows="${rows}" spellcheck="false"
      aria-label="Code editor">${esc(initial)}</textarea></div>`;
}
function wireEditor(id) {
  const ed = document.getElementById(id);
  const gutter = document.getElementById(id + "Gutter");
  if (!ed || !gutter) return ed;
  const sync = () => {
    const n = ed.value.split("\n").length;
    gutter.textContent = Array.from({ length: n }, (_, i) => i + 1).join("\n");
    gutter.scrollTop = ed.scrollTop;
  };
  ed.addEventListener("input", sync);
  ed.addEventListener("scroll", sync);
  ed.addEventListener("keydown", e => {
    if (e.key === "Tab") {
      e.preventDefault();
      const { selectionStart: a, selectionEnd: b } = ed;
      ed.setRangeText("    ", a, b, "end");
      sync();
    }
  });
  sync();
  return ed;
}
function langSelectHtml(id, selected = "python") {
  return `<select class="input mode-lang" id="${id}" aria-label="Language">
    ${Object.entries(LANG_LABELS).map(([k, v]) =>
      `<option value="${k}" ${k === selected ? "selected" : ""}>${v}</option>`).join("")}
  </select>`;
}
function fmtClock(ms) {
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
async function problemOptions(selectedSlug = "") {
  const { problems } = await api("/api/problems");
  return problems.map(p =>
    `<option value="${esc(p.slug)}" ${p.slug === selectedSlug ? "selected" : ""}>
      ${esc(p.title)} · ${esc(p.difficulty)}</option>`).join("");
}
function resultBanner(html, ok) {
  return `<div class="mode-result ${ok ? "ok" : "bad"}">${html}</div>`;
}

/* ---------------- hub + home section ---------------- */
function modeCardsHtml(limit) {
  return `<div class="mode-grid">${MODES.slice(0, limit || MODES.length)
    .map((m, i) => `
    <a class="mode-card reveal ${i % 7 === 0 ? "bento-wide" : i % 7 === 3 ? "bento-tall" : ""}" href="${m.route}" style="animation-delay:${i * 45}ms">
      <span class="mode-num" aria-hidden="true">${String(i + 1).padStart(2, "0")}</span>
      <span class="mode-card-icon">${icon(m.icon, 22)}</span>
      <strong>${esc(m.name)}</strong>
      <span class="mode-card-tag">${esc(m.tag)}</span>
      <p>${esc(m.desc)}</p>
      <span class="mode-card-cta">Khelo →</span>
    </a>`).join("")}</div>`;
}
async function viewCrazyHub() {
  appEl.className = "app";
  appEl.innerHTML = `
  <div class="mode-hero reveal">
    <div class="page-eyebrow">CodeArena v9 · Liquid Arena</div>
    <h1>Crazy Modes</h1>
    <p>Normal compiler to har jagah hai. Yahan ghost se race hai, bug hunt hai,
       system tumhara code todne aata hai, aur interviewer Hinglish me sawal
       poochta hai. Jo mode dil kare, wahi khelo.</p>
  </div>
  ${modeCardsHtml()}`;
}
function homeSection() {
  const slot = document.getElementById("homeCrazy");
  if (!slot) return;
  slot.innerHTML = `
  <section class="home-crazy">
    <div class="section-head"><div>
      <div class="page-eyebrow">Crazy Modes</div>
      <h2>Ye compiler sirf compiler nahi hai</h2></div>
      <a href="#/crazy">Saare modes →</a></div>
    ${modeCardsHtml(6)}
  </section>`;
}

/* ---------------- ghost race ---------------- */
async function viewGhost() {
  appEl.className = "app wide";
  if (!requireLogin("#/ghost")) return;
  loading("Ghost ko bulaya ja raha hai…");
  let options = "";
  try { options = await problemOptions("sum-of-two"); } catch (e) { toast(e.message, true); }
  appEl.innerHTML = `
  ${modeHead("Ghost Race", "Apne ghost ko harao",
    "Ghost tumhare past best ki recorded pace par daudta hai. Usse pehle Accepted lao — jeet tumhari, aur ye run naya ghost ban jayega.")}
  <div class="mode-toolbar card">
    <label class="field"><span>Problem</span>
      <select class="input" id="ghostProblem">${options}</select></label>
    <label class="field"><span>Ghost</span>
      <select class="input" id="ghostOpponent">
        <option value="mine">Mera past best</option>
        <option value="top">Arena Ghost (top solver, anonymized)</option>
      </select></label>
    <button class="btn btn-primary btn-lg" id="ghostStart">${icon("flame", 16)} Race shuru karo</button>
  </div>
  <div id="ghostArena"></div>`;
  let timer = null;
  document.getElementById("ghostStart").onclick = async () => {
    const slug = document.getElementById("ghostProblem").value;
    const opponent = document.getElementById("ghostOpponent").value;
    let data;
    try {
      data = await api("/api/ghost/start", { method: "POST",
        body: JSON.stringify({ problem_slug: slug, opponent }) });
    } catch (e) { toast(e.message, true); return; }
    const { problem, ghost } = data;
    const arena = document.getElementById("ghostArena");
    arena.innerHTML = `
    <div class="ghost-track card">
      <div class="ghost-lane">
        <span class="ghost-name">${icon("flame", 15)} ${esc(ghost.label)}</span>
        <div class="ghost-bar ghost-bar-ghost"><i id="ghostFill"></i>
          <span class="ghost-runner" id="ghostRunner"></span></div>
        <span class="ghost-time">${fmtClock(ghost.duration_ms)}</span>
      </div>
      <div class="ghost-lane">
        <span class="ghost-name">${icon("bolt", 15)} Tum</span>
        <div class="ghost-bar ghost-bar-you"><i id="youFill"></i>
          <span class="ghost-runner you" id="youRunner"></span></div>
        <span class="ghost-time" id="youClock">0:00</span>
      </div>
      <div class="muted small">Ghost source: ${esc(ghost.source)} ·
        finish line = Accepted submission</div>
    </div>
    <div class="grid-2 mode-split">
      <section class="card">
        <h2>${esc(problem.title)} ${badge(problem.difficulty)}</h2>
        <div class="statement-body">${renderMarkdown(problem.statement || "")}</div>
        ${(problem.examples || []).slice(0, 2).map((ex, i) => `
          <h3>Example ${i + 1}</h3>
          <div class="example-box"><span class="ex-label">Input</span>${esc(ex.input)}</div>
          <div class="example-box"><span class="ex-label">Output</span>${esc(ex.output)}</div>`).join("")}
      </section>
      <section class="card">
        <div class="mode-editor-head">${langSelectHtml("ghostLang")}
          <button class="btn btn-primary" id="ghostSubmit">${icon("bolt", 15)} Submit — finish line</button>
        </div>
        ${editorHtml("ghostCode", problem.starter_code?.python || "", 16)}
        <div id="ghostResult"></div>
      </section>
    </div>`;
    wireEditor("ghostCode");
    const started = Date.now();
    clearInterval(timer);
    timer = setInterval(() => {
      if (!document.getElementById("ghostFill")) { clearInterval(timer); return; }
      const elapsed = Date.now() - started;
      const events = ghost.events;
      let passed = 0;
      for (let i = 0; i < events.length; i++) {
        if (elapsed >= events[i].t_ms) passed = events[i].passed;
        else {
          const prev = i ? events[i - 1] : { t_ms: 0, passed: 0 };
          const span = Math.max(1, events[i].t_ms - prev.t_ms);
          passed = prev.passed + (events[i].passed - prev.passed) *
            ((elapsed - prev.t_ms) / span);
          break;
        }
      }
      const pct = Math.min(100, ghost.total ? passed / ghost.total * 100 : 0);
      document.getElementById("ghostFill").style.width = pct + "%";
      document.getElementById("ghostRunner").style.left = pct + "%";
      document.getElementById("youClock").textContent = fmtClock(elapsed);
    }, 100);
    document.getElementById("ghostSubmit").onclick = async ev => {
      const btn = ev.currentTarget;
      btn.disabled = true;
      try {
        const res = await api("/api/ghost/submit", { method: "POST",
          body: JSON.stringify({
            problem_slug: slug,
            code: document.getElementById("ghostCode").value,
            language: document.getElementById("ghostLang").value,
            elapsed_ms: Date.now() - started,
            ghost_duration_ms: ghost.duration_ms }) });
        const pct = res.total ? res.passed / res.total * 100 : 0;
        document.getElementById("youFill").style.width = pct + "%";
        document.getElementById("youRunner").style.left = pct + "%";
        document.getElementById("ghostResult").innerHTML = resultBanner(
          `<strong>${esc(res.verdict)}</strong> · ${res.passed}/${res.total} passed ·
           tumhara time ${fmtClock(res.elapsed_ms)} vs ghost ${fmtClock(ghost.duration_ms)}<br>
           ${esc(res.message)}`, res.won || res.verdict === "Accepted");
        if (res.won) { celebrate(); clearInterval(timer); }
      } catch (e) { toast(e.message, true); }
      btn.disabled = false;
    };
  };
}

/* ---------------- reverse + golf ---------------- */
async function viewReverse() {
  appEl.className = "app wide";
  if (!requireLogin("#/reverse")) return;
  loading("Mystery rules load ho rahe hain…");
  let challenges = [];
  try { challenges = (await api("/api/reverse/challenges")).challenges; }
  catch (e) { toast(e.message, true); }
  appEl.innerHTML = `
  ${modeHead("Reverse Engineering + Code Golf", "Rule guess karo, chhota likho",
    "Reverse me input-output pairs dekhkar mystery rule pakdo — unseen inputs par test hoga. Golf me target output sabse kam characters me lao.")}
  <div class="mode-chips" id="reverseChips">
    ${challenges.map((c, i) => `<button class="mode-chip ${i === 0 ? "active" : ""}"
      data-id="${esc(c.id)}">${c.kind === "golf" ? "Golf" : "Reverse"} · ${esc(c.title)}</button>`).join("")}
  </div>
  <div id="reverseBody"></div>`;
  const render = c => {
    const body = document.getElementById("reverseBody");
    body.innerHTML = `
    <div class="grid-2 mode-split">
      <section class="card">
        <h2>${esc(c.title)} ${badge(c.difficulty)}</h2>
        ${c.kind === "reverse" ? `
          <p class="muted">Ye pairs dekho — rule kya hai? Tumhara code unseen
             inputs par bhi test hoga, hardcode nahi chalega.</p>
          <table class="mode-table"><thead><tr><th>Input</th><th>Output</th></tr></thead>
          <tbody>${c.pairs.map(p => `<tr><td><code>${esc(p.input)}</code></td>
            <td><code>${esc(p.output)}</code></td></tr>`).join("")}</tbody></table>
          <p class="mode-hint">${icon("spark", 14)} Hint: ${esc(c.hint)}</p>`
        : `
          <p class="muted">${esc(c.brief)} Par: <strong>${c.par} characters</strong>.
             Code jitna chhota, score utna bada.</p>
          <h3>Target output</h3>
          <pre class="mode-pre">${esc(c.target)}</pre>`}
      </section>
      <section class="card">
        <div class="mode-editor-head">${langSelectHtml("reverseLang")}
          <span class="muted small" id="reverseChars">0 chars</span>
          <button class="btn btn-primary" id="reverseSubmit">${icon("bolt", 15)} Check karo</button>
        </div>
        ${editorHtml("reverseCode", c.kind === "reverse"
          ? "import sys\n# mystery rule yahan likho\ndata = sys.stdin.read().strip()\nprint(data)\n"
          : "# sabse chhota code likho\n", 14)}
        <div id="reverseResult"></div>
      </section>
    </div>`;
    const ed = wireEditor("reverseCode");
    const count = () => {
      document.getElementById("reverseChars").textContent =
        ed.value.trim().length + " chars" +
        (c.kind === "golf" ? ` / par ${c.par}` : "");
    };
    ed.addEventListener("input", count); count();
    document.getElementById("reverseSubmit").onclick = async ev => {
      ev.currentTarget.disabled = true;
      try {
        const res = await api("/api/reverse/submit", { method: "POST",
          body: JSON.stringify({ challenge_id: c.id, code: ed.value,
            language: document.getElementById("reverseLang").value }) });
        const stars = res.stars ? "★".repeat(res.stars) + "☆".repeat(3 - res.stars) : "";
        document.getElementById("reverseResult").innerHTML = resultBanner(
          `<strong>${esc(res.verdict)}</strong> · ${res.passed}/${res.total} cases ·
           ${res.chars} chars ${stars ? `· <span class="mode-stars">${stars}</span>` : ""}
           ${res.score ? `· score ${res.score}` : ""}` +
          (res.verdict !== "Accepted" ? `<br><span class="muted">Failing case:
            input <code>${esc(res.tests.find(t => t.status !== "passed")?.input || "")}</code>,
            expected <code>${esc(res.tests.find(t => t.status !== "passed")?.expected || "")}</code>,
            tumhara <code>${esc(res.tests.find(t => t.status !== "passed")?.actual || "")}</code></span>` : ""),
          res.verdict === "Accepted");
        if (res.verdict === "Accepted") celebrate();
      } catch (e) { toast(e.message, true); }
      ev.currentTarget.disabled = false;
    };
  };
  $$("#reverseChips .mode-chip").forEach(chip => {
    chip.onclick = () => {
      $$("#reverseChips .mode-chip").forEach(x => x.classList.remove("active"));
      chip.classList.add("active");
      render(challenges.find(c => c.id === chip.dataset.id));
    };
  });
  if (challenges.length) render(challenges[0]);
}

/* ---------------- bug hunt ---------------- */
async function viewBugHunt() {
  appEl.className = "app wide";
  if (!requireLogin("#/bug-hunt")) return;
  loading("Bugs chhupaye ja rahe hain…");
  let challenges = [];
  try { challenges = (await api("/api/bug-hunt/challenges")).challenges; }
  catch (e) { toast(e.message, true); }
  appEl.innerHTML = `
  ${modeHead("Bug Hunt", "Bug pakdo, fix karo",
    "Har challenge me ek asli bug chhupa hai — off-by-one, wrong operator, edge case. Timer chalega, attempts ginne jayenge, score time aur attempts par milega.")}
  <div class="mode-grid mode-grid-small">
    ${challenges.map(c => `
      <button class="mode-card bug-card" data-id="${esc(c.id)}">
        <strong>${esc(c.title)}</strong>
        <span class="mode-card-tag">${esc(c.category)} · ${esc(c.difficulty)}</span>
        ${c.solved_by_me ? `<span class="badge badge-xp">${icon("check", 12)} Solved</span>` : ""}
      </button>`).join("")}
  </div>
  <div id="bugBody"></div>`;
  $$(".bug-card").forEach(card => {
    card.onclick = async () => {
      let c;
      try { c = await api(`/api/bug-hunt/challenges/${encodeURIComponent(card.dataset.id)}`); }
      catch (e) { toast(e.message, true); return; }
      const started = Date.now();
      const body = document.getElementById("bugBody");
      body.innerHTML = `
      <div class="grid-2 mode-split" id="bugArena">
        <section class="card">
          <h2>${esc(c.title)} ${badge(c.difficulty)}</h2>
          <span class="mode-card-tag">Bug type: ${esc(c.category)}</span>
          <div class="statement-body">${renderMarkdown(c.statement || "")}</div>
          <h3>Failing case</h3>
          <div class="example-box"><span class="ex-label">Input</span>${esc(c.failing?.input || "")}</div>
          <div class="example-box"><span class="ex-label">Expected</span>${esc(c.failing?.expected || "")}</div>
          <div class="example-box bad"><span class="ex-label">Buggy output</span>${esc(c.failing?.actual || "(crash)")}</div>
          <div class="ghost-time" id="bugClock">0:00</div>
        </section>
        <section class="card">
          <div class="mode-editor-head">
            <span class="muted small">Python · buggy code — fix karo</span>
            <button class="btn btn-primary" id="bugSubmit">${icon("target", 15)} Fix submit karo</button>
          </div>
          ${editorHtml("bugCode", c.buggy_code, 18)}
          <div id="bugResult"></div>
        </section>
      </div>`;
      wireEditor("bugCode");
      body.scrollIntoView({ behavior: "smooth" });
      const clock = setInterval(() => {
        const el = document.getElementById("bugClock");
        if (!el) { clearInterval(clock); return; }
        el.textContent = fmtClock(Date.now() - started);
      }, 500);
      document.getElementById("bugSubmit").onclick = async ev => {
        ev.currentTarget.disabled = true;
        try {
          const res = await api(
            `/api/bug-hunt/challenges/${encodeURIComponent(c.id)}/submit`,
            { method: "POST", body: JSON.stringify({
              code: document.getElementById("bugCode").value,
              language: "python",
              elapsed_sec: Math.floor((Date.now() - started) / 1000) }) });
          document.getElementById("bugResult").innerHTML = resultBanner(
            `<strong>${esc(res.verdict)}</strong> · ${res.passed}/${res.total} ·
             attempts ${res.attempts}${res.fixed ? ` · score <strong>${res.score}</strong>` : ""}
             <br>${esc(res.message)}`, res.fixed);
          if (res.fixed) { celebrate(); clearInterval(clock); }
        } catch (e) { toast(e.message, true); }
        ev.currentTarget.disabled = false;
      };
    };
  });
}

/* ---------------- break my code ---------------- */
async function viewBreak() {
  appEl.className = "app wide";
  if (!requireLogin("#/break")) return;
  loading("Attack arsenal taiyaar ho raha hai…");
  let problems = [];
  try { problems = (await api("/api/break/problems")).problems; }
  catch (e) { toast(e.message, true); }
  appEl.innerHTML = `
  ${modeHead("Break My Code", "System tumhara code todega",
    "Duplicates, negatives, overflow, reverse-sorted, bada input — har attack reference solution se verify hota hai. Jo case todega, wahi counterexample dikhega.")}
  <div class="grid-2 mode-split">
    <section class="card">
      <label class="field"><span>Problem (reference-verified)</span>
        <select class="input" id="breakProblem">
          ${problems.map(p => `<option value="${esc(p.slug)}">${esc(p.title)} · ${esc(p.difficulty)}</option>`).join("")}
        </select></label>
      <div class="mode-editor-head">${langSelectHtml("breakLang")}
        <button class="btn btn-primary" id="breakBtn">${icon("bolt", 15)} Attack chalao</button>
      </div>
      ${editorHtml("breakCode", "import sys\n# apna solution yahan paste karo\nd = list(map(int, sys.stdin.read().split()))\nprint(d)\n", 16)}
    </section>
    <section class="card" id="breakResult">
      <h2>Attack report</h2>
      <p class="muted">Solution paste karke attack chalao. Har edge case ka
         result yahan aayega — survived ya toota, saboot ke saath.</p>
    </section>
  </div>`;
  wireEditor("breakCode");
  document.getElementById("breakBtn").onclick = async ev => {
    ev.currentTarget.disabled = true;
    ev.currentTarget.innerHTML = '<span class="spinner"></span> Attack chal raha hai…';
    try {
      const res = await api("/api/break/attack", { method: "POST",
        body: JSON.stringify({
          problem_slug: document.getElementById("breakProblem").value,
          code: document.getElementById("breakCode").value,
          language: document.getElementById("breakLang").value }) });
      document.getElementById("breakResult").innerHTML = `
        <h2>${res.survived ? "Code survived" : "Code toot gaya"}</h2>
        ${resultBanner(`<strong>${esc(res.message)}</strong><br>
          ${res.passed}/${res.attacks_tried} attacks survived`, res.survived)}
        ${res.counterexample ? `
          <h3>Counterexample — ${esc(res.counterexample.category)}</h3>
          <div class="example-box"><span class="ex-label">Input</span>${esc(res.counterexample.input)}</div>
          <div class="example-box"><span class="ex-label">Expected</span>${esc(res.counterexample.expected)}</div>
          <div class="example-box bad"><span class="ex-label">Tumhara output</span>${esc(res.counterexample.actual || "(crash / no output)")}</div>` : ""}
        <table class="mode-table"><thead><tr><th>Attack</th><th>Result</th></tr></thead>
        <tbody>${res.attacks.map(a => `<tr>
          <td>${esc(a.category)}</td>
          <td>${a.status === "passed"
            ? `<span class="verdict verdict-Accepted">survived</span>`
            : `<span class="verdict verdict-Wrong">${esc(a.status)}</span>`}</td>
        </tr>`).join("")}</tbody></table>`;
      if (res.survived) celebrate();
    } catch (e) { toast(e.message, true); }
    ev.currentTarget.disabled = false;
    ev.currentTarget.innerHTML = `${icon("bolt", 15)} Attack chalao`;
  };
}

/* ---------------- visualizer arena ---------------- */
async function viewVisualizer() {
  appEl.className = "app wide";
  if (!requireLogin("#/visualizer")) return;
  const algos = [
    ["bubble", "Bubble Sort"], ["quick", "Quick Sort"], ["merge", "Merge Sort"],
    ["binary-search", "Binary Search"], ["bfs", "BFS Pathfinding"],
    ["dfs", "DFS Pathfinding"], ["dijkstra", "Dijkstra"]];
  appEl.innerHTML = `
  ${modeHead("Algorithm Visualizer Arena", "Algorithm aankhon ke saamne",
    "Har comparison, har swap, har cell — step-by-step animated. Apna input do, speed badlo, timeline scrub karo.")}
  <div class="mode-chips" id="vizChips">
    ${algos.map(([id, name], i) => `<button class="mode-chip ${i === 1 ? "active" : ""}"
      data-algo="${id}">${name}</button>`).join("")}
  </div>
  <div class="mode-toolbar card">
    <label class="field grow"><span>Array (comma-separated)</span>
      <input class="input" id="vizArray" value="42, 17, 88, 5, 63, 29, 71, 12, 54, 36"></label>
    <label class="field"><span>Target (binary search)</span>
      <input class="input" id="vizTarget" type="number" value="42"></label>
    <button class="btn btn-primary" id="vizLoad">${icon("play", 15)} Visualize</button>
  </div>
  <section class="card viz-stage-card">
    <div class="viz-head">
      <strong id="vizTitle">Quick Sort</strong>
      <span class="mode-card-tag" id="vizComplexity"></span>
      <span class="viz-counters" id="vizCounters"></span>
    </div>
    <div class="viz-stage" id="vizStage"></div>
    <p class="viz-note" id="vizNote">Visualize dabao — animation shuru hoga.</p>
    <div class="viz-controls">
      <button class="btn btn-sm" id="vizPrev">${icon("prev", 14)}</button>
      <button class="btn btn-primary btn-sm" id="vizPlay">${icon("play", 14)} Play</button>
      <button class="btn btn-sm" id="vizNext">${icon("next", 14)}</button>
      <input type="range" id="vizScrub" min="0" max="0" value="0" class="viz-scrub">
      <label class="muted small">Speed
        <select class="input mode-lang" id="vizSpeed">
          <option value="900">Slow</option>
          <option value="450" selected>Normal</option>
          <option value="150">Fast</option>
          <option value="40">Turbo</option>
        </select></label>
      <span class="muted small" id="vizStepLabel"></span>
    </div>
  </section>`;
  let steps = [], idx = 0, playing = null, algo = "quick";
  const stage = document.getElementById("vizStage");
  const renderStep = () => {
    if (!steps.length) return;
    const step = steps[idx];
    document.getElementById("vizNote").textContent = step.note;
    document.getElementById("vizCounters").textContent =
      `comparisons ${step.comparisons ?? 0} · swaps ${step.swaps ?? 0}`;
    document.getElementById("vizStepLabel").textContent =
      `step ${idx + 1} / ${steps.length}`;
    document.getElementById("vizScrub").value = idx;
    if (step.array) {
      const max = Math.max(...step.array.map(Math.abs), 1);
      stage.innerHTML = `<div class="viz-bars">${step.array.map((v, i) => `
        <div class="viz-bar-wrap">
          <div class="viz-bar ${step.highlight?.includes(i) ? "hot" : ""}
            ${step.sorted?.includes(i) ? "done" : ""}
            ${step.found === i ? "found" : ""}"
            style="height:${Math.max(6, Math.abs(v) / max * 100)}%">
            <span>${v}</span></div>
          <small>${i}</small>
        </div>`).join("")}</div>`;
    } else if (step.grid) {
      const visited = new Set((step.visited || []).map(c => c.join(",")));
      const frontier = new Set((step.frontier || []).map(c => c.join(",")));
      const path = new Set((step.path || []).map(c => c.join(",")));
      stage.innerHTML = `<div class="viz-grid" style="grid-template-columns:repeat(${step.grid[0].length}, 1fr)">
        ${step.grid.map((row, r) => [...row].map((cell, c) => {
          const key = `${r},${c}`;
          const cls = cell === "#" ? "wall" : cell === "S" ? "start"
            : cell === "G" ? "goal" : path.has(key) ? "path"
            : frontier.has(key) ? "frontier" : visited.has(key) ? "visited" : "";
          return `<div class="viz-cell ${cls}">${cell === "S" || cell === "G" ? cell : ""}</div>`;
        }).join("")).join("")}</div>`;
    }
  };
  const stopPlay = () => {
    clearInterval(playing); playing = null;
    document.getElementById("vizPlay").innerHTML = `${icon("play", 14)} Play`;
  };
  const load = async () => {
    stopPlay();
    const arr = document.getElementById("vizArray").value
      .split(/[,\s]+/).filter(Boolean).map(Number)
      .filter(n => Number.isFinite(n)).slice(0, 24);
    try {
      const res = await api("/api/visualizer/steps", { method: "POST",
        body: JSON.stringify({ algo, array: arr,
          target: Number(document.getElementById("vizTarget").value) }) });
      steps = res.steps; idx = 0;
      document.getElementById("vizTitle").textContent = res.name;
      document.getElementById("vizComplexity").textContent = res.complexity;
      document.getElementById("vizScrub").max = steps.length - 1;
      renderStep();
    } catch (e) { toast(e.message, true); }
  };
  $$("#vizChips .mode-chip").forEach(chip => {
    chip.onclick = () => {
      $$("#vizChips .mode-chip").forEach(x => x.classList.remove("active"));
      chip.classList.add("active");
      algo = chip.dataset.algo;
      load();
    };
  });
  document.getElementById("vizLoad").onclick = load;
  document.getElementById("vizPrev").onclick = () => {
    stopPlay(); idx = Math.max(0, idx - 1); renderStep();
  };
  document.getElementById("vizNext").onclick = () => {
    stopPlay(); idx = Math.min(steps.length - 1, idx + 1); renderStep();
  };
  document.getElementById("vizScrub").oninput = e => {
    stopPlay(); idx = Number(e.target.value); renderStep();
  };
  document.getElementById("vizPlay").onclick = ev => {
    if (playing) { stopPlay(); return; }
    if (idx >= steps.length - 1) idx = 0;
    ev.currentTarget.innerHTML = `${icon("pause", 14)} Pause`;
    playing = setInterval(() => {
      if (!document.getElementById("vizStage")) { stopPlay(); return; }
      idx++;
      if (idx >= steps.length - 1) { idx = steps.length - 1; renderStep(); stopPlay(); return; }
      renderStep();
    }, Number(document.getElementById("vizSpeed").value));
  };
  document.getElementById("vizSpeed").onchange = () => {
    if (playing) { stopPlay(); document.getElementById("vizPlay").click(); }
  };
  load();
}

/* ---------------- interview simulator ---------------- */
async function viewInterview() {
  appEl.className = "app wide";
  if (!requireLogin("#/interview")) return;
  appEl.innerHTML = `
  ${modeHead("Interview Simulator", "Mock interview, Hinglish me",
    "Interviewer phases me chalega: samjho, approach, code, test. Phir follow-up sawal aur poora scorecard — hire ya no-hire, saboot ke saath.")}
  <div class="mode-toolbar card">
    <label class="field"><span>Difficulty</span>
      <select class="input" id="interviewDiff">
        <option value="">Koi bhi</option><option>Easy</option>
        <option selected>Medium</option><option>Hard</option>
      </select></label>
    <button class="btn btn-primary btn-lg" id="interviewStart">
      ${icon("users", 16)} Interview shuru karo</button>
  </div>
  <div id="interviewBody"></div>`;
  document.getElementById("interviewStart").onclick = async () => {
    let data;
    try {
      data = await api("/api/interview/start", { method: "POST",
        body: JSON.stringify({
          difficulty: document.getElementById("interviewDiff").value }) });
    } catch (e) { toast(e.message, true); return; }
    const { problem, phases, followups } = data;
    const started = Date.now();
    let phaseIdx = 0;
    const body = document.getElementById("interviewBody");
    body.innerHTML = `
    <div class="interview-phases">
      ${phases.map((p, i) => `<button class="interview-phase ${i === 0 ? "active" : ""}"
        data-i="${i}"><strong>${esc(p.label)}</strong><small>${p.minutes} min</small></button>`).join("")}
      <span class="ghost-time" id="interviewClock">0:00</span>
    </div>
    <div class="card interview-prompt" id="interviewPrompt"></div>
    <div class="grid-2 mode-split">
      <section class="card">
        <h2>${esc(problem.title)} ${badge(problem.difficulty)}</h2>
        <div class="mode-chips">${problem.tags.map(t =>
          `<span class="mode-chip static">${esc(t)}</span>`).join("")}</div>
        <div class="statement-body">${renderMarkdown(problem.statement || "")}</div>
        ${(problem.examples || []).slice(0, 2).map((ex, i) => `
          <h3>Example ${i + 1}</h3>
          <div class="example-box"><span class="ex-label">Input</span>${esc(ex.input)}</div>
          <div class="example-box"><span class="ex-label">Output</span>${esc(ex.output)}</div>`).join("")}
        <h3>Interviewer ke follow-up sawal</h3>
        ${followups.map((q, i) => `
          <label class="field"><span>${i + 1}. ${esc(q)}</span>
            <textarea class="input prose interview-answer" rows="2"
              placeholder="Apna jawab yahan likho — soch samajh kar"></textarea></label>`).join("")}
      </section>
      <section class="card">
        <div class="mode-editor-head">${langSelectHtml("interviewLang")}
          <button class="btn btn-primary" id="interviewSubmit">
            ${icon("check", 15)} Interview submit karo</button>
        </div>
        ${editorHtml("interviewCode", problem.starter_code?.python || "", 20)}
        <div id="interviewResult"></div>
      </section>
    </div>`;
    wireEditor("interviewCode");
    const showPhase = () => {
      $$(".interview-phase").forEach((el, i) =>
        el.classList.toggle("active", i === phaseIdx));
      document.getElementById("interviewPrompt").innerHTML =
        `<strong>Interviewer:</strong> ${esc(phases[phaseIdx].prompt)}`;
    };
    $$(".interview-phase").forEach(el => {
      el.onclick = () => { phaseIdx = Number(el.dataset.i); showPhase(); };
    });
    showPhase();
    const clock = setInterval(() => {
      const el = document.getElementById("interviewClock");
      if (!el) { clearInterval(clock); return; }
      el.textContent = fmtClock(Date.now() - started);
    }, 500);
    document.getElementById("interviewSubmit").onclick = async ev => {
      ev.currentTarget.disabled = true;
      try {
        const res = await api("/api/interview/submit", { method: "POST",
          body: JSON.stringify({
            problem_slug: problem.slug,
            code: document.getElementById("interviewCode").value,
            language: document.getElementById("interviewLang").value,
            elapsed_sec: Math.floor((Date.now() - started) / 1000),
            answers: $$(".interview-answer").map(a => a.value) }) });
        const card = res.scorecard;
        const bar = (label, value, max) => `
          <div class="score-row"><span>${label}</span>
            <div class="ghost-bar"><i style="width:${value / max * 100}%"></i></div>
            <strong>${value}/${max}</strong></div>`;
        document.getElementById("interviewResult").innerHTML = `
          ${resultBanner(`<strong>${esc(res.verdict)}</strong> ·
            ${res.passed}/${res.total} passed · complexity
            ${esc(res.analysis.time_complexity || "?")} ·
            quality ${res.analysis.quality_score ?? "?"}/100`,
            res.verdict === "Accepted")}
          <div class="scorecard">
            <div class="scorecard-head">
              <span class="scorecard-total">${card.total}</span>
              <span class="scorecard-grade">${esc(card.grade)}</span>
            </div>
            ${bar("Correctness", card.correctness, 50)}
            ${bar("Speed", card.speed, 15)}
            ${bar("Communication", card.communication, 20)}
            ${bar("Complexity", card.complexity, 15)}
            <p class="muted">${esc(res.feedback)}</p>
          </div>`;
        if (card.total >= 70) celebrate();
        clearInterval(clock);
      } catch (e) { toast(e.message, true); }
      ev.currentTarget.disabled = false;
    };
  };
}

/* ---------------- weakness radar ---------------- */
async function viewWeakness() {
  appEl.className = "app wide";
  if (!requireLogin("#/weakness")) return;
  loading("Tumhari submissions ka radar ban raha hai…");
  let data;
  try { data = await api("/api/weakness"); }
  catch (e) { toast(e.message, true); return; }
  const radar = data.radar.slice(0, 8);
  let svg = "";
  if (radar.length >= 3) {
    const cx = 160, cy = 150, R = 105;
    const point = (i, frac) => {
      const angle = -Math.PI / 2 + i * 2 * Math.PI / radar.length;
      return [cx + R * frac * Math.cos(angle), cy + R * frac * Math.sin(angle)];
    };
    const ring = frac => radar.map((_, i) => point(i, frac).join(",")).join(" ");
    svg = `<svg class="radar-svg" viewBox="0 0 320 300" role="img"
      aria-label="Topic strength radar">
      ${[0.25, 0.5, 0.75, 1].map(f =>
        `<polygon points="${ring(f)}" class="radar-ring"/>`).join("")}
      ${radar.map((_, i) => {
        const [x, y] = point(i, 1);
        return `<line x1="${cx}" y1="${cy}" x2="${x}" y2="${y}" class="radar-axis"/>`;
      }).join("")}
      <polygon points="${radar.map((r, i) =>
        point(i, Math.max(0.04, r.strength / 100)).join(",")).join(" ")}"
        class="radar-shape"/>
      ${radar.map((r, i) => {
        const [x, y] = point(i, 1.18);
        return `<text x="${x}" y="${y}" class="radar-label"
          text-anchor="middle">${esc(r.topic)} ${r.strength}%</text>`;
      }).join("")}
    </svg>`;
  }
  appEl.innerHTML = `
  ${modeHead("Weakness Radar", "Kamzori kahan hai, plan kya hai",
    "Tumhari har submission topic-wise ginni gayi hai. Radar jahan andar dhansa hai, wahi kamzori hai — neeche 7-day plan usi ko theek karega.")}
  ${resultBanner(esc(data.message), data.weakest.length === 0)}
  <div class="grid-2 mode-split">
    <section class="card">
      <h2>Topic strength radar</h2>
      ${svg || '<p class="muted">Radar ke liye kam se kam 3 topics me submissions chahiye.</p>'}
      <table class="mode-table"><thead><tr><th>Topic</th><th>Solved</th>
        <th>Acceptance</th><th>Strength</th></tr></thead>
      <tbody>${data.radar.map(r => `<tr>
        <td>${esc(r.topic)}</td>
        <td>${r.problems_solved}/${r.problems_attempted}</td>
        <td>${r.acceptance_rate}%</td>
        <td><div class="ghost-bar mini"><i style="width:${r.strength}%"></i></div>
            ${r.strength}%</td></tr>`).join("") ||
        '<tr><td colspan="4" class="muted">Abhi koi submission nahi.</td></tr>'}
      </tbody></table>
    </section>
    <section class="card">
      <h2>7-day personal plan</h2>
      ${data.plan.map(day => `
        <div class="weakness-day">
          <strong>Day ${day.day}</strong>
          <span class="mode-card-tag">Focus: ${esc(day.focus)}</span>
          ${day.problems.length ? day.problems.map(p => `
            <a class="feat-row" href="#/problem/${esc(p.slug)}">
              <span class="feat-title">${esc(p.title)}
                <small>${esc(p.tags.join(" · "))}</small></span>
              ${badge(p.difficulty)}</a>`).join("")
            : '<p class="muted small">Revision / rest day</p>'}
        </div>`).join("")}
    </section>
  </div>`;
}

/* ---------------- verified certificate ---------------- */
function certificateHtml(cert) {
  return `<div class="certificate">
    <div class="certificate-seal">${icon("shield", 30)}</div>
    <div class="page-eyebrow">CodeArena Verified Skill Certificate</div>
    <h2>${esc(cert.holder)}</h2>
    <p>ne proctored contest <strong>${esc(cert.contest_title)}</strong> pass kiya</p>
    <div class="certificate-stats">
      <span>Integrity score<strong>${cert.integrity_score}</strong></span>
      <span>Problems solved<strong>${cert.solved}</strong></span>
      <span>Issued<strong>${esc(cert.issued_at)}</strong></span>
    </div>
    <div class="certificate-qr">${cert.qr_svg || ""}</div>
    <div class="muted small">Certificate ${esc(cert.code)} ·
      verify: <a href="#/verify/${esc(cert.code)}">${esc(cert.verify_url)}</a></div>
    <div class="muted small mono">SHA-256 ${esc((cert.hash || "").slice(0, 32))}…</div>
    <div class="${cert.valid ? "verdict verdict-Accepted" : "verdict verdict-Wrong"}">
      ${cert.valid ? "✓ Tamper-evident hash valid" : "✗ Hash mismatch"}</div>
  </div>`;
}
async function viewCertificate() {
  appEl.className = "app";
  if (!requireLogin("#/certificate")) return;
  loading("Eligibility check ho rahi hai…");
  let data;
  try { data = await api("/api/certificate/eligibility"); }
  catch (e) { toast(e.message, true); return; }
  appEl.innerHTML = `
  ${modeHead("Verified Skill Certificate", "Proctored pass, QR proof",
    "Certificate sirf asli proctored contest pass par milta hai — integrity score 70+, kam se kam 1 Accepted, bina lock hue. QR scan karke koi bhi verify kar sakta hai.")}
  <section class="card">
    <h2>Tumhare proctored contests</h2>
    ${data.contests.length ? data.contests.map(c => `
      <div class="feat-row static">
        <span class="feat-title">${esc(c.contest_title)}
          <small>integrity ${c.integrity_score} · solved ${c.solved}
            ${c.locked ? "· locked" : ""}</small></span>
        ${c.eligible
          ? `<button class="btn btn-primary btn-sm cert-issue"
               data-id="${c.contest_id}">Certificate issue karo</button>`
          : `<span class="muted small">${esc(c.reason || "Not eligible")}</span>`}
      </div>`).join("")
      : `<p class="muted">Abhi koi proctored contest attempt nahi hai.
           <a href="#/contests">Contest join karo</a> — camera + fullscreen
           proctoring ke saath pass karo, certificate yahin milega.</p>`}
  </section>
  <div id="certSlot">
    ${data.certificates.length ? `<section class="card">
      <h2>Mere certificates</h2>
      ${data.certificates.map(c => `
        <div class="feat-row static">
          <span class="feat-title">${esc(c.contest_title)}
            <small>${esc(c.code)} · integrity ${c.integrity_score} ·
              ${esc(c.issued_at)}</small></span>
          <a class="btn btn-sm" href="#/verify/${esc(c.code)}">Verify page</a>
        </div>`).join("")}</section>` : ""}
  </div>`;
  $$(".cert-issue").forEach(btn => {
    btn.onclick = async () => {
      btn.disabled = true;
      try {
        const res = await api("/api/certificate/issue", { method: "POST",
          body: JSON.stringify({ contest_id: Number(btn.dataset.id) }) });
        document.getElementById("certSlot").innerHTML =
          certificateHtml(res.certificate);
        celebrate();
      } catch (e) { toast(e.message, true); btn.disabled = false; }
    };
  });
}
async function viewVerify(code) {
  appEl.className = "app";
  loading("Certificate verify ho raha hai…");
  try {
    const { certificate } = await api(
      `/api/certificate/verify/${encodeURIComponent(code)}`);
    appEl.innerHTML = `
    ${modeHead("Public Verification", "Certificate check",
      "Ye page bina login ke khulta hai — QR scan karne wala yahin aata hai.")}
    ${certificateHtml(certificate)}`;
  } catch (e) {
    appEl.innerHTML = `
    ${modeHead("Public Verification", "Certificate nahi mila", "")}
    ${resultBanner(esc(e.message), false)}`;
  }
}

/* ---------------- classroom live ---------------- */
async function viewClassroom() {
  appEl.className = "app wide";
  if (!requireLogin("#/classroom")) return;
  let options = "";
  try { options = await problemOptions("sum-of-two"); } catch { /* offline */ }
  appEl.innerHTML = `
  ${modeHead("Classroom Live", "Teacher room, live grid",
    "Teacher room banata hai, students code se join karte hain. Har student ki progress, stuck detection ke saath, teacher ko live dikhti hai.")}
  <div class="grid-2 mode-split">
    <section class="card">
      <h2>Teacher — room banao</h2>
      <label class="field"><span>Class title</span>
        <input class="input" id="classTitle" value="DSA Live Class"></label>
      <label class="field"><span>Problem</span>
        <select class="input" id="classProblem">${options}</select></label>
      <button class="btn btn-primary" id="classCreate">
        ${icon("layers", 15)} Room banao</button>
    </section>
    <section class="card">
      <h2>Student — join karo</h2>
      <label class="field"><span>Room code</span>
        <input class="input battle-code-input" id="classJoinCode"
          placeholder="e.g. ARENA7" autocomplete="off"></label>
      <button class="btn" id="classJoin">${icon("play", 15)} Class join karo</button>
    </section>
  </div>
  <div id="classBody"></div>`;
  let poll = null;
  const renderRoom = room => {
    const body = document.getElementById("classBody");
    body.innerHTML = `
    <section class="card">
      <div class="section-head"><div>
        <h2>${esc(room.title)}</h2>
        <p>Room code <strong class="mono">${esc(room.code)}</strong> ·
           Problem: ${room.problem
             ? `<a href="#/problem/${esc(room.problem.slug)}">${esc(room.problem.title)}</a>`
             : "set nahi hai"} ·
           ${room.summary.students} students ·
           ${room.summary.accepted} accepted ·
           ${room.summary.stuck} stuck</p></div>
        <span class="battle-live-chip"><span class="pulse-dot"></span> Live</span>
      </div>
      ${room.is_teacher ? `
        <div class="mode-toolbar inline">
          <select class="input" id="classSetProblem">${options}</select>
          <button class="btn btn-sm" id="classSetBtn">Problem badlo (progress reset)</button>
        </div>` : ""}
      <div class="class-grid">
        ${room.members.map(m => `
          <div class="class-student ${m.verdict === "Accepted" ? "done" : ""}
            ${m.stuck ? "stuck" : ""}">
            <span class="avatar">${esc(m.display_name[0].toUpperCase())}</span>
            <strong>${esc(m.display_name)}${m.is_me ? " (tum)" : ""}</strong>
            <span class="muted small">${m.passed} passed · ${m.submissions} submits</span>
            <span class="${m.verdict ? verdictClass(m.verdict) : "muted small"}">
              ${esc(m.verdict || "coding…")}</span>
            ${m.stuck ? `<span class="badge badge-stuck">Stuck — help chahiye</span>` : ""}
          </div>`).join("") ||
          '<p class="muted">Abhi koi student join nahi hua. Room code share karo.</p>'}
      </div>
      ${!room.is_teacher ? `
        <h3>Apna solution submit karo</h3>
        <div class="mode-editor-head">${langSelectHtml("classLang")}
          <button class="btn btn-primary" id="classSubmit">
            ${icon("bolt", 15)} Submit</button></div>
        ${editorHtml("classCode", "import sys\n# class problem ka solution\nd = list(map(int, sys.stdin.read().split()))\nprint(d)\n", 12)}
        <div id="classResult"></div>` : ""}
    </section>`;
    if (room.is_teacher) {
      document.getElementById("classSetBtn").onclick = async () => {
        try {
          const res = await api(`/api/classrooms/${room.id}/problem`,
            { method: "POST", body: JSON.stringify({
              problem_slug: document.getElementById("classSetProblem").value }) });
          renderRoom(res.classroom);
          toast("Problem badal gaya, progress reset.");
        } catch (e) { toast(e.message, true); }
      };
    } else {
      wireEditor("classCode");
      document.getElementById("classSubmit").onclick = async ev => {
        ev.currentTarget.disabled = true;
        try {
          const res = await api(`/api/classrooms/${room.id}/submit`,
            { method: "POST", body: JSON.stringify({
              code: document.getElementById("classCode").value,
              language: document.getElementById("classLang").value }) });
          renderRoom(res.classroom);
          toast(`${res.verdict} — ${res.passed}/${res.total} passed`);
          if (res.verdict === "Accepted") celebrate();
        } catch (e) { toast(e.message, true); }
        ev.currentTarget.disabled = false;
      };
    }
  };
  const startPoll = roomId => {
    clearInterval(poll);
    poll = setInterval(async () => {
      if (!document.getElementById("classBody") ||
          !location.hash.startsWith("#/classroom")) {
        clearInterval(poll); return;
      }
      // Don't clobber a student mid-typing.
      if (document.activeElement?.id === "classCode") return;
      try {
        const res = await api(`/api/classrooms/${roomId}`);
        renderRoom(res.classroom);
      } catch { /* keep polling */ }
    }, 4000);
  };
  document.getElementById("classCreate").onclick = async () => {
    try {
      const res = await api("/api/classrooms", { method: "POST",
        body: JSON.stringify({
          title: document.getElementById("classTitle").value,
          problem_slug: document.getElementById("classProblem").value }) });
      renderRoom(res.classroom);
      startPoll(res.classroom.id);
      toast(`Room ban gaya — code ${res.classroom.code} students ko do.`);
    } catch (e) { toast(e.message, true); }
  };
  document.getElementById("classJoin").onclick = async () => {
    try {
      const res = await api("/api/classrooms/join", { method: "POST",
        body: JSON.stringify({
          code: document.getElementById("classJoinCode").value }) });
      renderRoom(res.classroom);
      startPoll(res.classroom.id);
    } catch (e) { toast(e.message, true); }
  };
}

/* ---------------- code translate ---------------- */
async function viewTranslate() {
  appEl.className = "app wide";
  if (!requireLogin("#/translate")) return;
  appEl.innerHTML = `
  ${modeHead("Code Translate", "Python ↔ C++ / Java",
    "Rule/template-based translation — har line ka mapping aur explanation milega. Jo line samajh nahi aayi, wo TODO mark hogi, chhupaya nahi jayega. Translated code run karke output verify bhi hoga.")}
  <div class="mode-toolbar card">
    <label class="field"><span>From</span>
      <select class="input" id="trSource">
        <option value="python">Python</option><option value="cpp">C++</option>
        <option value="java">Java</option></select></label>
    <label class="field"><span>To</span>
      <select class="input" id="trTarget">
        <option value="cpp">C++</option><option value="java">Java</option>
        <option value="python">Python</option></select></label>
    <label class="field grow"><span>Test stdin (verify ke liye)</span>
      <input class="input" id="trStdin" placeholder="e.g. 3 5"></label>
    <button class="btn btn-primary btn-lg" id="trBtn">
      ${icon("terminal", 15)} Translate + verify</button>
  </div>
  <div class="grid-2 mode-split">
    <section class="card"><h2>Original code</h2>
      ${editorHtml("trCode", "total = 0\nfor i in range(1, 6):\n    total += i\nprint(total)\n", 16)}
    </section>
    <section class="card" id="trResult">
      <h2>Translated code</h2>
      <p class="muted">Translate dabao — line-by-line mapping aur run
         verification yahan aayega.</p>
    </section>
  </div>`;
  wireEditor("trCode");
  document.getElementById("trBtn").onclick = async ev => {
    ev.currentTarget.disabled = true;
    try {
      const res = await api("/api/translate", { method: "POST",
        body: JSON.stringify({
          code: document.getElementById("trCode").value,
          source: document.getElementById("trSource").value,
          target: document.getElementById("trTarget").value,
          stdin: document.getElementById("trStdin").value,
          verify: true }) });
      const v = res.verification;
      document.getElementById("trResult").innerHTML = `
        <h2>Translated code <span class="mode-card-tag">
          ${res.coverage}% lines mapped</span></h2>
        <pre class="mode-pre">${esc(res.translated_code)}</pre>
        ${v ? resultBanner(v.same_output
          ? `<strong>Verified:</strong> dono ka output same hai —
             <code>${esc(v.original_output)}</code>`
          : `<strong>Output match nahi hua.</strong> Original:
             <code>${esc(v.original_output || v.original_status)}</code> ·
             Translated: <code>${esc(v.translated_output || v.translated_status)}</code>
             ${v.translated_stderr ? `<br><span class="muted">${esc(v.translated_stderr)}</span>` : ""}`,
          v.same_output) : ""}
        <p class="muted small">${esc(res.note)}</p>
        <table class="mode-table"><thead><tr><th>#</th><th>Original</th>
          <th>Translated</th><th>Kyun</th></tr></thead>
        <tbody>${res.line_map.map(m => `<tr>
          <td>${m.line}</td><td><code>${esc(m.source.trim())}</code></td>
          <td><code>${esc(m.translated)}</code></td>
          <td class="muted">${esc(m.note)}</td></tr>`).join("")}</tbody></table>`;
    } catch (e) { toast(e.message, true); }
    ev.currentTarget.disabled = false;
  };
}

/* ---------------- submission replay ---------------- */
async function viewReplay() {
  appEl.className = "app wide";
  if (!requireLogin("#/replay")) return;
  let options = "";
  try { options = await problemOptions("sum-of-two"); } catch { /* offline */ }
  appEl.innerHTML = `
  ${modeHead("Submission Replay", "Apni journey dobara dekho",
    "Typing timeline record nahi hoti — ye tumhari submission history ka replay hai. Har submit par code kaise badla, verdict kya aaya, frame-by-frame.")}
  <div class="mode-toolbar card">
    <label class="field grow"><span>Problem</span>
      <select class="input" id="replayProblem">${options}</select></label>
    <button class="btn btn-primary" id="replayLoad">${icon("play", 15)} Replay load karo</button>
  </div>
  <div id="replayBody"></div>`;
  document.getElementById("replayLoad").onclick = async () => {
    const slug = document.getElementById("replayProblem").value;
    let data;
    try { data = await api(`/api/replay/${encodeURIComponent(slug)}`); }
    catch (e) { toast(e.message, true); return; }
    const body = document.getElementById("replayBody");
    if (!data.frames.length) {
      body.innerHTML = resultBanner(
        `Is problem par abhi koi submission nahi hai. ` +
        `<a href="#/problem/${esc(slug)}">Pehle solve karo</a>, phir replay dekho.`,
        false);
      return;
    }
    let idx = 0, playing = null;
    body.innerHTML = `
    <section class="card">
      <div class="viz-head"><strong>${esc(data.problem.title)}</strong>
        <span class="muted small">${esc(data.note)}</span></div>
      <div class="replay-timeline">
        ${data.frames.map((f, i) => `
          <button class="replay-dot ${f.verdict === "Accepted" ? "ok" : "bad"}"
            data-i="${i}" title="${esc(f.verdict)}"></button>`).join("")}
      </div>
      <div id="replayFrame"></div>
      <div class="viz-controls">
        <button class="btn btn-sm" id="replayPrev">${icon("prev", 14)}</button>
        <button class="btn btn-primary btn-sm" id="replayPlay">${icon("play", 14)} Play</button>
        <button class="btn btn-sm" id="replayNext">${icon("next", 14)}</button>
        <input type="range" id="replayScrub" class="viz-scrub"
          min="0" max="${data.frames.length - 1}" value="0">
        <span class="muted small" id="replayLabel"></span>
      </div>
    </section>`;
    const render = () => {
      const f = data.frames[idx];
      document.getElementById("replayLabel").textContent =
        `submission ${idx + 1} / ${data.frames.length}`;
      document.getElementById("replayScrub").value = idx;
      $$(".replay-dot").forEach((d, i) =>
        d.classList.toggle("active", i === idx));
      document.getElementById("replayFrame").innerHTML = `
        <div class="replay-meta">
          <span class="${verdictClass(f.verdict)}">${esc(f.verdict)}</span>
          <span>${f.passed}/${f.total} passed</span>
          <span>${esc(f.language)}</span>
          <span>${f.runtime_ms} ms</span>
          <span class="muted">${esc(fmtDate(f.created_at))} · via ${esc(f.source)}</span>
          <span class="mode-card-tag">+${f.lines_added} / −${f.lines_removed} lines</span>
        </div>
        <pre class="mode-pre replay-code">${esc(f.code)}</pre>`;
    };
    const stop = () => {
      clearInterval(playing); playing = null;
      document.getElementById("replayPlay").innerHTML =
        `${icon("play", 14)} Play`;
    };
    $$(".replay-dot").forEach(d => {
      d.onclick = () => { stop(); idx = Number(d.dataset.i); render(); };
    });
    document.getElementById("replayPrev").onclick = () => {
      stop(); idx = Math.max(0, idx - 1); render();
    };
    document.getElementById("replayNext").onclick = () => {
      stop(); idx = Math.min(data.frames.length - 1, idx + 1); render();
    };
    document.getElementById("replayScrub").oninput = e => {
      stop(); idx = Number(e.target.value); render();
    };
    document.getElementById("replayPlay").onclick = ev => {
      if (playing) { stop(); return; }
      if (idx >= data.frames.length - 1) idx = 0;
      ev.currentTarget.innerHTML = `${icon("pause", 14)} Pause`;
      playing = setInterval(() => {
        if (!document.getElementById("replayFrame")) { stop(); return; }
        idx++;
        if (idx >= data.frames.length - 1) {
          idx = data.frames.length - 1; render(); stop(); return;
        }
        render();
      }, 1600);
    };
    render();
  };
}

/* ---------------- tournament bracket ---------------- */
async function viewTournament() {
  appEl.className = "app wide";
  if (!requireLogin("#/tournament")) return;
  appEl.innerHTML = `
  ${modeHead("Tournament", "8-player knockout bracket",
    "Bracket banao, 7 doston ko code bhejo, host start karega. Har match me same problem — pehle Accepted ya zyada passed wala aage. Champion ek hi hoga.")}
  <div class="grid-2 mode-split">
    <section class="card">
      <h2>Naya tournament</h2>
      <label class="field"><span>Title</span>
        <input class="input" id="tourneyTitle" value="Arena Cup"></label>
      <button class="btn btn-primary" id="tourneyCreate">
        ${icon("trophy", 15)} Bracket banao</button>
    </section>
    <section class="card">
      <h2>Code se join karo</h2>
      <label class="field"><span>Tournament code</span>
        <input class="input battle-code-input" id="tourneyJoinCode"
          placeholder="e.g. CUP123" autocomplete="off"></label>
      <button class="btn" id="tourneyJoin">${icon("play", 15)} Join karo</button>
    </section>
  </div>
  <div id="tourneyBody"></div>`;
  let poll = null, currentId = null;
  const render = t => {
    currentId = t.id;
    const rounds = {};
    t.matches.forEach(m => { (rounds[m.round] ||= []).push(m); });
    const roundName = r => {
      const total = Math.max(...Object.keys(rounds).map(Number), 1);
      return r === total && t.matches.filter(m => m.round === r).length === 1
        ? "Final" : `Round ${r}`;
    };
    document.getElementById("tourneyBody").innerHTML = `
    <section class="card">
      <div class="section-head"><div>
        <h2>${esc(t.title)}</h2>
        <p>Code <strong class="mono">${esc(t.code)}</strong> ·
           ${t.players.length}/8 players · status ${esc(t.status)}
           ${t.champion ? `· Champion: <strong>${esc(t.champion)}</strong>` : ""}</p></div>
        ${t.is_host && t.status === "waiting"
          ? `<button class="btn btn-primary" id="tourneyStart">
               ${icon("play", 15)} Tournament start karo</button>` : ""}
      </div>
      <div class="mode-chips">
        ${t.players.map(p => `<span class="mode-chip static
          ${p.eliminated ? "eliminated" : ""}">
          #${p.seed} ${esc(p.display_name)}${p.is_me ? " (tum)" : ""}</span>`).join("")}
      </div>
      ${Object.keys(rounds).length ? `
      <div class="bracket">
        ${Object.entries(rounds).map(([round, matches]) => `
          <div class="bracket-round">
            <h3>${roundName(Number(round))}</h3>
            ${matches.map(m => `
              <div class="bracket-match ${m.status}">
                <div class="bracket-player ${m.winner && m.winner === m.player_a ? "winner" : ""}">
                  <span>${esc(m.player_a || "bye")}</span><strong>${m.passed_a}</strong></div>
                <div class="bracket-player ${m.winner && m.winner === m.player_b ? "winner" : ""}">
                  <span>${esc(m.player_b || "bye")}</span><strong>${m.passed_b}</strong></div>
                <div class="muted small">${m.problem_title
                  ? `<a href="#/problem/${esc(m.problem_slug)}">${esc(m.problem_title)}</a>`
                  : ""} · ${esc(m.status)}</div>
                ${m.i_play && m.status === "active" ? `
                  <button class="btn btn-primary btn-sm tourney-play"
                    data-match="${m.id}">${icon("bolt", 13)} Match khelo</button>` : ""}
              </div>`).join("")}
          </div>`).join("")}
      </div>` : '<p class="muted">Players join karein, phir host start karega. 2, 4 ya 8 players par bracket saaf banta hai; beech ki sankhya par byes milte hain.</p>'}
      <div id="tourneyPlaySlot"></div>
    </section>`;
    const startBtn = document.getElementById("tourneyStart");
    if (startBtn) startBtn.onclick = async () => {
      try {
        const res = await api(`/api/tournaments/${t.id}/start`,
          { method: "POST" });
        render(res.tournament);
      } catch (e) { toast(e.message, true); }
    };
    $$(".tourney-play").forEach(btn => {
      btn.onclick = () => {
        const slot = document.getElementById("tourneyPlaySlot");
        slot.innerHTML = `
          <h3>Match solution</h3>
          <div class="mode-editor-head">${langSelectHtml("tourneyLang")}
            <button class="btn btn-primary" id="tourneySubmit">
              ${icon("bolt", 15)} Submit</button></div>
          ${editorHtml("tourneyCode", "import sys\n# match jeetna hai\nd = list(map(int, sys.stdin.read().split()))\nprint(d)\n", 14)}
          <div id="tourneyResult"></div>`;
        wireEditor("tourneyCode");
        slot.scrollIntoView({ behavior: "smooth" });
        document.getElementById("tourneySubmit").onclick = async ev => {
          ev.currentTarget.disabled = true;
          try {
            const res = await api(
              `/api/tournaments/${t.id}/matches/${btn.dataset.match}/submit`,
              { method: "POST", body: JSON.stringify({
                code: document.getElementById("tourneyCode").value,
                language: document.getElementById("tourneyLang").value }) });
            toast(`${res.verdict} — ${res.passed}/${res.total} passed`);
            render(res.tournament);
            if (res.tournament.champion) celebrate();
          } catch (e) { toast(e.message, true); }
          ev.currentTarget.disabled = false;
        };
      };
    });
  };
  const startPoll = () => {
    clearInterval(poll);
    poll = setInterval(async () => {
      if (!currentId || !location.hash.startsWith("#/tournament") ||
          document.activeElement?.id === "tourneyCode") {
        if (!location.hash.startsWith("#/tournament")) clearInterval(poll);
        return;
      }
      try {
        const res = await api(`/api/tournaments/${currentId}`);
        render(res.tournament);
      } catch { /* keep polling */ }
    }, 5000);
  };
  document.getElementById("tourneyCreate").onclick = async () => {
    try {
      const res = await api("/api/tournaments", { method: "POST",
        body: JSON.stringify({
          title: document.getElementById("tourneyTitle").value }) });
      render(res.tournament); startPoll();
      toast(`Bracket ban gaya — code ${res.tournament.code} share karo.`);
    } catch (e) { toast(e.message, true); }
  };
  document.getElementById("tourneyJoin").onclick = async () => {
    try {
      const res = await api("/api/tournaments/join", { method: "POST",
        body: JSON.stringify({
          code: document.getElementById("tourneyJoinCode").value }) });
      render(res.tournament); startPoll();
    } catch (e) { toast(e.message, true); }
  };
}

/* ---------------- problem generator ---------------- */
async function viewGenerator() {
  appEl.className = "app";
  if (!requireLogin("#/generator")) return;
  appEl.innerHTML = `
  ${modeHead("Problem Generator", "Naya problem, turant",
    "Topic aur difficulty chuno — template se naya problem banta hai, reference solution saare tests par verify hota hai, tabhi publish hota hai. Blind publish kabhi nahi.")}
  <section class="card">
    <div class="mode-toolbar inline">
      <label class="field"><span>Topic</span>
        <select class="input" id="genTopic">
          <option>Arrays</option><option>Strings</option>
          <option>Math</option><option>DP</option></select></label>
      <label class="field"><span>Difficulty</span>
        <select class="input" id="genDiff">
          <option>Easy</option><option>Medium</option>
          <option>Hard</option></select></label>
      <button class="btn btn-primary btn-lg" id="genBtn">
        ${icon("spark", 16)} Problem banao</button>
    </div>
    <div id="genResult"></div>
  </section>`;
  document.getElementById("genBtn").onclick = async ev => {
    ev.currentTarget.disabled = true;
    ev.currentTarget.innerHTML = '<span class="spinner"></span> Ban raha hai, verify ho raha hai…';
    try {
      const res = await api("/api/generator/problem", { method: "POST",
        body: JSON.stringify({
          topic: document.getElementById("genTopic").value,
          difficulty: document.getElementById("genDiff").value }) });
      const p = res.problem;
      document.getElementById("genResult").innerHTML = `
        ${resultBanner(`<strong>${esc(res.message)}</strong>`, true)}
        <h2>${esc(p.title)} ${badge(p.difficulty)}
          <span class="mode-card-tag">${esc(p.topic)} · Generated</span></h2>
        <div class="statement-body">${renderMarkdown(p.statement)}</div>
        <div class="example-box"><span class="ex-label">Example input</span>${esc(p.example.input)}</div>
        <div class="example-box"><span class="ex-label">Example output</span>${esc(p.example.output)}</div>
        <a class="btn btn-primary btn-lg" href="#/problem/${esc(p.slug)}">
          ${icon("play", 15)} Ab solve karo</a>`;
      celebrate();
    } catch (e) { toast(e.message, true); }
    ev.currentTarget.disabled = false;
    ev.currentTarget.innerHTML = `${icon("spark", 16)} Problem banao`;
  };
}

/* ---------------- router ---------------- */
window.CrazyModes = {
  homeSection,
  async route(hash) {
    const verifyMatch = hash.match(/^#\/verify\/(.+)$/);
    if (hash === "#/crazy") await viewCrazyHub();
    else if (hash === "#/ghost") await viewGhost();
    else if (hash === "#/reverse") await viewReverse();
    else if (hash === "#/bug-hunt") await viewBugHunt();
    else if (hash === "#/break") await viewBreak();
    else if (hash === "#/visualizer") await viewVisualizer();
    else if (hash === "#/interview") await viewInterview();
    else if (hash === "#/weakness") await viewWeakness();
    else if (hash === "#/certificate") await viewCertificate();
    else if (verifyMatch) await viewVerify(decodeURIComponent(verifyMatch[1]));
    else if (hash === "#/classroom") await viewClassroom();
    else if (hash === "#/translate") await viewTranslate();
    else if (hash === "#/replay") await viewReplay();
    else if (hash === "#/tournament") await viewTournament();
    else if (hash === "#/generator") await viewGenerator();
    else return false;
    return true;
  },
};
