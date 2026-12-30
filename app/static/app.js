"use strict";
/* CodeArena SPA — hash routing, session auth, Monaco workspace, admin studio. */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const appEl = $("#app");

const state = {
  user: null,
  languages: [],
  editor: null,          // Monaco instance or null (fallback textarea)
  monacoReady: false,
  currentProblem: null,
  currentLanguage: localStorage.getItem("ca-language") || "python",
};

const LANG_LABELS = { python: "Python 3", javascript: "JavaScript (Node)",
  cpp: "C++17", c: "C11", java: "Java" };
const MONACO_LANG = { python: "python", javascript: "javascript", cpp: "cpp",
  c: "c", java: "java" };

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function toast(message, isError = false) {
  const el = document.createElement("div");
  el.className = "toast" + (isError ? " error" : "");
  el.innerHTML = icon(isError ? "bolt" : "check", 16) + `<span>${esc(message)}</span>`;
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), 4200);
}
async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    credentials: "same-origin",
    ...options,
  });
  let body = null;
  try { body = await res.json(); } catch { /* non-JSON */ }
  if (!res.ok) {
    const detail = body?.detail;
    const message = Array.isArray(detail)
      ? detail.map(d => d.msg).join("; ")
      : (detail || `Request failed (${res.status})`);
    const err = new Error(message);
    err.status = res.status;
    throw err;
  }
  return body;
}
function badge(difficulty) {
  return `<span class="badge badge-${esc(difficulty)}">${esc(difficulty)}</span>`;
}
function verdictClass(v) { return "verdict verdict-" + String(v).split(" ")[0]; }
function fmtDate(s) {
  if (!s) return "—";
  const d = new Date(s.replace(" ", "T") + "Z");
  return isNaN(d) ? s : d.toLocaleString(undefined,
    { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
function renderMarkdown(text) {
  // Minimal, safe markdown-ish rendering (escape first, then format).
  let html = esc(text);
  html = html.replace(/`([^`]+)`/g, "<code>$1</code>")
             .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  return html.split(/\n{2,}/).map(block => {
    const lines = block.split("\n");
    if (lines.every(l => /^\s*[-*]\s+/.test(l))) {
      return "<ul>" + lines.map(l =>
        `<li>${l.replace(/^\s*[-*]\s+/, "")}</li>`).join("") + "</ul>";
    }
    if (/^#{1,3}\s/.test(lines[0])) {
      const level = lines[0].match(/^#+/)[0].length + 2;
      return `<h${level}>${lines[0].replace(/^#+\s*/, "")}</h${level}>` +
        (lines.length > 1 ? `<p>${lines.slice(1).join("<br>")}</p>` : "");
    }
    return `<p>${lines.join("<br>")}</p>`;
  }).join("");
}
function loading(label = "Loading…") {
  appEl.innerHTML = `<div class="skeleton-wrap" aria-label="${esc(label)}">
    <div class="sk sk-title"></div><div class="sk sk-line w60"></div>
    <div class="sk-grid"><div class="sk sk-card"></div><div class="sk sk-card"></div>
    <div class="sk sk-card"></div></div><div class="sk sk-block"></div></div>`;
}
const ICONS = {
  terminal:'<path d="M4 17l6-6-6-6M12 19h8"/>',
  shield:'<path d="M12 3l7 3v5c0 5-3.5 8-7 10-3.5-2-7-5-7-10V6l7-3z"/><path d="M9 12l2 2 4-4"/>',
  chart:'<path d="M4 20V10M10 20V4M16 20v-8M22 20H2"/>',
  trophy:'<path d="M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0V4z"/><path d="M7 6H4a1 1 0 0 0-1 1c0 2 1.5 3.5 4 3.5M17 6h3a1 1 0 0 1 1 1c0 2-1.5 3.5-4 3.5"/>',
  bolt:'<path d="M13 2L4 14h6l-1 8 9-12h-6l1-8z"/>',
  check:'<path d="M4 12.5l5 5L20 6.5"/>',
  play:'<path d="M7 4.5v15l13-7.5-13-7.5z"/>',
  flame:'<path d="M12 3c1 3-2 4.5-2 7a2 2 0 0 0 4 0c0-1-.5-1.8-.5-1.8S16 10 16 13a4.5 4.5 0 0 1-9 0c0-4 4-6 5-10z"/>',
  target:'<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.2" fill="currentColor"/>',
  layers:'<path d="M12 3l9 5-9 5-9-5 9-5z"/><path d="M3 13l9 5 9-5"/>',
};
function icon(name, size = 18) {
  return `<svg class="ic" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"
    aria-hidden="true">${ICONS[name] || ""}</svg>`;
}
function celebrate() {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const c = document.createElement("canvas"); c.className = "confetti-canvas";
  document.body.appendChild(c);
  const ctx = c.getContext("2d");
  c.width = innerWidth; c.height = innerHeight;
  const colors = ["#2ee6a8", "#7dd3fc", "#fbbf24", "#e6ebf2", "#a78bfa"];
  const parts = Array.from({ length: 110 }, () => ({
    x: innerWidth / 2 + (Math.random() - .5) * 420, y: innerHeight * .32,
    vx: (Math.random() - .5) * 11, vy: -(4 + Math.random() * 8),
    w: 5 + Math.random() * 6, h: 3 + Math.random() * 5,
    r: Math.random() * Math.PI, vr: (Math.random() - .5) * .3,
    col: colors[Math.floor(Math.random() * colors.length)] }));
  let t = 0;
  (function frame() {
    ctx.clearRect(0, 0, c.width, c.height); t++;
    for (const q of parts) {
      q.x += q.vx; q.y += q.vy; q.vy += .32; q.vx *= .99; q.r += q.vr;
      ctx.save(); ctx.translate(q.x, q.y); ctx.rotate(q.r);
      ctx.globalAlpha = Math.max(0, 1 - t / 95); ctx.fillStyle = q.col;
      ctx.fillRect(-q.w / 2, -q.h / 2, q.w, q.h); ctx.restore();
    }
    if (t < 100) requestAnimationFrame(frame); else c.remove();
  })();
}
function animateCounts(root = document) {
  $$("[data-count]", root).forEach(el => {
    const target = Number(el.dataset.count); if (!isFinite(target)) return;
    const t0 = performance.now();
    (function tick(now) {
      const k = Math.min(1, (now - t0) / 900);
      el.textContent = Math.round(target * (1 - Math.pow(1 - k, 3)));
      if (k < 1) requestAnimationFrame(tick);
    })(t0);
  });
}
function requireLogin(next) {
  if (state.user) return true;
  toast("Log in to continue.", true);
  location.hash = "#/login?next=" + encodeURIComponent(next || location.hash);
  return false;
}

/* ---------------- header / session ---------------- */
function renderAuthArea() {
  const area = $("#authArea");
  $("#navAdmin").hidden = !(state.user && state.user.role === "admin");
  if (!state.user) {
    area.innerHTML = `<a class="btn btn-ghost btn-sm" href="#/login">Log in</a>
      <a class="btn btn-primary btn-sm" href="#/register">Sign up</a>`;
    return;
  }
  const u = state.user;
  area.innerHTML = `
    <a class="user-chip" href="#/profile">
      <span class="avatar">${esc((u.display_name || u.username)[0].toUpperCase())}</span>
      ${esc(u.display_name || u.username)}
      ${u.role === "admin" ? '<span class="role-badge">Admin</span>' : ""}
    </a>
    <button class="btn btn-ghost btn-sm" id="logoutBtn">Log out</button>`;
  $("#logoutBtn").onclick = async () => {
    await api("/api/auth/logout", { method: "POST" }).catch(() => {});
    state.user = null;
    renderAuthArea();
    toast("Logged out. See you in the arena.");
    location.hash = "#/";
    route();
  };
}
async function refreshSession() {
  try {
    const [me, health] = await Promise.all([api("/api/auth/me"), api("/api/health")]);
    state.user = me.user;
    state.languages = health.languages;
    const st = $("#serverStatus");
    st.className = "server-status ok";
    st.innerHTML = `<span class="dot"></span>judge online · ${health.published_problems} problems`;
  } catch {
    const st = $("#serverStatus");
    st.className = "server-status down";
    st.innerHTML = `<span class="dot"></span>judge offline`;
  }
  renderAuthArea();
}

/* ---------------- home ---------------- */
async function viewHome() {
  appEl.className = "app";
  loading();
  let problems = [], board = [], health = null, contests = [];
  try {
    [health, { problems }, { leaderboard: board }, { contests }] = await Promise.all([
      api("/api/health"), api("/api/problems"), api("/api/leaderboard?limit=5"),
      api("/api/contests").catch(() => ({ contests: [] }))]);
  } catch (e) { toast(e.message, true); }
  const byDiff = d => problems.filter(p => p.difficulty === d).length;
  const solved = problems.filter(p => p.user_status === "solved").length;
  const liveContest = contests.find(c => c.status === "running") ||
    contests.find(c => c.status === "upcoming");
  const feat = (ic, title, body) => `
    <div class="card feature-card reveal"><span class="feature-icon">${icon(ic, 22)}</span>
      <h3>${title}</h3><p>${body}</p></div>`;
  appEl.innerHTML = `
  <section class="hero">
    <div class="hero-glow" aria-hidden="true"></div>
    <div class="hero-copy">
      <div class="hero-eyebrow"><span class="pulse-dot"></span> Live judge · ${problems.length} problems · 5 languages</div>
      <h1>Practice. Submit.<br><em>Prove it.</em></h1>
      <p>Paste code in any language — CodeArena detects it, runs it live in a
         real terminal, and judges every submission on the server.
         No setup. No excuses. Every verdict is earned.</p>
      <div class="hero-actions">
        <a class="btn btn-primary btn-lg" href="#/problems">${icon("play", 16)} Start solving</a>
        ${state.user
          ? `<a class="btn btn-lg" href="#/contests">${icon("trophy", 16)} Enter a contest</a>`
          : `<a class="btn btn-lg" href="#/register">Create free account</a>`}
      </div>
      <div class="hero-trust">
        <span>${icon("check", 14)} Auto language detection</span>
        <span>${icon("check", 14)} Live streaming terminal</span>
        <span>${icon("check", 14)} Contests with rating</span>
      </div>
    </div>
    <div class="hero-terminal" aria-hidden="true">
      <div class="term-head"><span class="term-dots"><i></i><i></i><i></i></span>
        <span class="term-title">codearena — judge terminal</span>
        <span class="term-live">LIVE</span></div>
      <div class="term-body" id="heroTerm"></div>
    </div>
  </section>

  ${liveContest ? `<a class="contest-banner reveal" href="#/contest/${liveContest.id}">
      <span class="cb-icon">${icon("trophy", 24)}</span>
      <span class="cb-text"><strong>${esc(liveContest.title)}</strong>
        <small>${liveContest.status === "running" ? "Running now — leaderboard is live"
          : "Starting soon — register your spot"}</small></span>
      <span class="cb-cta">${liveContest.status === "running" ? "Join contest" : "View contest"} →</span>
    </a>` : ""}

  <div class="stat-grid">
    <div class="stat-card reveal"><div class="num" data-count="${problems.length}">0</div>
      <div class="label">Published problems</div>
      <div class="diff-bar"><i class="db-easy" style="width:${problems.length ? byDiff("Easy") / problems.length * 100 : 0}%"></i><i class="db-med" style="width:${problems.length ? byDiff("Medium") / problems.length * 100 : 0}%"></i><i class="db-hard" style="width:${problems.length ? byDiff("Hard") / problems.length * 100 : 0}%"></i></div>
      <div class="label small">${byDiff("Easy")} Easy · ${byDiff("Medium")} Medium · ${byDiff("Hard")} Hard</div></div>
    <div class="stat-card reveal"><div class="num">5</div><div class="label">Languages judged</div>
      <div class="lang-pills">${["Python", "JavaScript", "C++", "C", "Java"].map(l => `<span>${l}</span>`).join("")}</div></div>
    <div class="stat-card reveal"><div class="num" data-count="${solved}">0</div>
      <div class="label">${state.user ? "Solved by you" : "Your solved count"}</div>
      <div class="label small">${state.user ? "Keep the streak alive" : "Log in to track progress"}</div></div>
    <div class="stat-card reveal"><div class="num" data-count="${board.reduce((a, b) => a + b.solved, 0)}">0</div>
      <div class="label">Community solves</div>
      <div class="label small">Across all coders</div></div>
  </div>

  <div class="feature-grid">
    ${feat("terminal", "Live terminal, real errors",
      "Code streams into a real terminal as it runs — compile steps, output line by line, type stdin while it runs, stop it anytime. Errors return with type, message and the exact line highlighted.")}
    ${feat("bolt", "Detected, not selected",
      "Paste Python, C++, Java, JavaScript or C — the judge recognises the language from your code and switches highlighting instantly. Zero configuration.")}
    ${feat("chart", "Progress that shows",
      "Runtime percentile, streaks, heatmap, badges, contest rating and a live leaderboard — your practice, measured like a sport.")}
  </div>

  <div class="grid-2">
    <section class="card reveal">
      <div class="section-head"><h2>Featured problems</h2><a href="#/problems">View all →</a></div>
      ${problems.slice(0, 5).map(p => `
        <a class="feat-row" href="#/problem/${esc(p.slug)}">
          <span class="status-orb ${p.user_status || "none"}">${p.user_status === "solved" ? icon("check", 13) : ""}</span>
          <span class="feat-title">${esc(p.title)}<small>${esc(p.tags.slice(0, 2).join(" · "))}</small></span>
          ${badge(p.difficulty)}
        </a>`).join("") || '<p class="empty-state">No problems yet.</p>'}
    </section>
    <section class="card reveal">
      <div class="section-head"><h2>Top solvers</h2><a href="#/leaderboard">Leaderboard →</a></div>
      ${board.length ? board.map(e => `
        <div class="feat-row static">
          <span class="rank-orb rank-${e.rank}">${e.rank}</span>
          <span class="feat-title">${esc(e.display_name)}<small>${e.submissions} submissions</small></span>
          <span class="solved-count">${e.solved} solved</span>
        </div>`).join("") : '<p class="empty-state">No solvers yet — be the first.</p>'}
    </section>
  </div>`;
  animateCounts(appEl);
  // Animated hero terminal: types a real judge session, loops.
  const term = $("#heroTerm");
  if (term) {
    const lines = [
      ['<span class="t-dim">$</span> <span class="t-cmd">g++ -O2 -std=c++17 -o solution solution.cpp</span>', 500],
      ['<span class="t-dim">$</span> <span class="t-cmd">./solution</span>', 420],
      ['<span class="t-out">8</span>', 650],
      ['<span class="t-ok">✓ Accepted</span> <span class="t-dim">· 42 ms · beats 91% of submissions</span>', 800],
      ['<span class="t-detect">language auto-detected · C++17 · 99% confidence</span>', 700],
      ['<span class="t-dim">runtime percentile updated · streak +1 day</span>', 1500],
    ];
    let alive = true;
    const obs = new MutationObserver(() => { if (!document.contains(term)) { alive = false; obs.disconnect(); } });
    obs.observe(document.body, { childList: true, subtree: true });
    (async () => {
      while (alive && document.contains(term)) {
        term.innerHTML = "";
        for (const [html, wait] of lines) {
          if (!alive || !document.contains(term)) return;
          const div = document.createElement("div");
          div.className = "term-line"; div.innerHTML = html;
          term.appendChild(div);
          await new Promise(r => setTimeout(r, wait));
        }
        const cur = document.createElement("div");
        cur.className = "term-line"; cur.innerHTML = '<span class="t-dim">$</span> <span class="term-caret"></span>';
        term.appendChild(cur);
        await new Promise(r => setTimeout(r, 2600));
      }
    })();
  }
}

/* ---------------- problems list ---------------- */
async function viewProblems() {
  appEl.className = "app";
  loading("Loading problems…");
  let data;
  try { data = await api("/api/problems"); }
  catch (e) { appEl.innerHTML = `<div class="form-error">${esc(e.message)}</div>`; return; }
  const all = data.problems;
  const solvedCount = all.filter(p => p.user_status === "solved").length;
  appEl.innerHTML = `
    <div class="section-head"><div><div class="page-eyebrow">Problem set</div><h1>Problems</h1>
      <p>${all.length} published · solve in Python, JavaScript, C++, C or Java</p></div>
      ${state.user ? `<div class="solved-ring-wrap">
        <svg class="solved-ring" viewBox="0 0 64 64"><circle cx="32" cy="32" r="27" class="ring-track"/>
        <circle cx="32" cy="32" r="27" class="ring-fill" stroke-dasharray="${all.length ? solvedCount / all.length * 169.6 : 0} 169.6"/></svg>
        <span class="ring-center"><strong>${solvedCount}</strong><small>/ ${all.length}</small></span>
        <span class="ring-label">solved</span></div>` : ""}</div>
    <div class="toolbar">
      <input class="input search" id="probSearch" type="search"
             placeholder="Search by title, slug or tag…">
      ${["All", "Easy", "Medium", "Hard"].map((d, i) =>
        `<button class="chip ${i === 0 ? "active" : ""}" data-diff="${d}">${d}</button>`).join("")}
      <select class="input" id="tagFilter">
        <option value="">All topics</option>
        ${data.tags.map(t => `<option>${esc(t)}</option>`).join("")}
      </select>
      <select class="input" id="companyFilter">
        <option value="">All company tags</option>
        ${[...new Set(all.flatMap(p => p.company_tags || []))].sort()
          .map(t => `<option>${esc(t)}</option>`).join("")}
      </select>
    </div>
    <section class="card" style="padding:6px 10px">
      <table class="data"><thead><tr>
        <th style="width:44px">Status</th><th>Title</th><th>Difficulty</th>
        <th>Tags</th><th>Acceptance</th><th>Submissions</th>
      </tr></thead><tbody id="probRows"></tbody></table>
      <div id="probEmpty" class="empty-state" hidden>No problems match your filters.</div>
    </section>`;
  let diff = "All";
  const render = () => {
    const q = $("#probSearch").value.toLowerCase();
    const tag = $("#tagFilter").value;
    const company = $("#companyFilter").value;
    const rows = all.filter(p =>
      (diff === "All" || p.difficulty === diff) &&
      (!tag || p.tags.includes(tag)) &&
      (!company || (p.company_tags || []).includes(company)) &&
      (!q || (p.title + " " + p.slug + " " + p.tags.join(" ")).toLowerCase().includes(q)));
    $("#probRows").innerHTML = rows.map((p, i) => `<tr class="prob-row" style="animation-delay:${Math.min(i, 14) * 28}ms">
      <td title="${p.user_status || "not attempted"}">
        <span class="status-orb ${p.user_status || "none"}">${p.user_status === "solved" ? icon("check", 13) : p.user_status === "attempted" ? '<i class="half-dot"></i>' : ""}</span></td>
      <td><a class="prob-title" href="#/problem/${esc(p.slug)}">${esc(p.title)}</a>
          <div class="prob-slug">${esc(p.slug)}</div></td>
      <td>${badge(p.difficulty)}</td>
      <td><span class="tag-cloud">${p.tags.map(t => `<span class="badge badge-tag">${esc(t)}</span>`).join(" ")}
          ${(p.company_tags || []).map(t => `<span class="badge badge-company">${esc(t)}</span>`).join(" ")}</span></td>
      <td>${p.acceptance_rate === null ? '<span class="muted">—</span>' :
        `<span class="acc-cell"><span class="acc-bar"><i style="width:${p.acceptance_rate}%"></i></span>${p.acceptance_rate}%</span>`}</td>
      <td class="muted">${p.submissions}</td></tr>`).join("");
    $("#probEmpty").hidden = rows.length > 0;
  };
  $("#probSearch").oninput = render;
  $("#tagFilter").onchange = render;
  $("#companyFilter").onchange = render;
  $$("[data-diff]").forEach(btn => btn.onclick = () => {
    diff = btn.dataset.diff;
    $$("[data-diff]").forEach(b => b.classList.toggle("active", b === btn));
    render();
  });
  render();
}

/* ---------------- auth views ---------------- */
function viewAuth(mode) {
  appEl.className = "app";
  const isLogin = mode === "login";
  const next = new URLSearchParams(location.hash.split("?")[1] || "").get("next");
  appEl.innerHTML = `
  <div class="auth-wrap"><section class="card">
    <h1>${isLogin ? "Welcome back" : "Join CodeArena"}</h1>
    <p class="sub">${isLogin ? "Log in to run code, submit solutions and track progress."
                             : "Create your account and start solving in under a minute."}</p>
    <div id="authError"></div>
    <form id="authForm">
      ${isLogin ? "" : `
      <div class="field"><label>Display name</label>
        <input class="input" name="display_name" autocomplete="name" placeholder="Your name"></div>
      <div class="field"><label>Username</label>
        <input class="input" name="username" required minlength="3" autocomplete="username" placeholder="e.g. yash_codes"></div>`}
      <div class="field"><label>${isLogin ? "Email or username" : "Email"}</label>
        <input class="input" name="${isLogin ? "identifier" : "email"}" required
               autocomplete="${isLogin ? "username" : "email"}"
               placeholder="${isLogin ? "you@example.com" : "you@example.com"}"></div>
      <div class="field"><label>Password</label>
        <input class="input" name="password" type="password" required minlength="${isLogin ? 1 : 8}"
               autocomplete="${isLogin ? "current-password" : "new-password"}"
               placeholder="${isLogin ? "Your password" : "At least 8 characters"}"></div>
      <button class="btn btn-primary" style="width:100%" id="authSubmit">
        ${isLogin ? "Log in" : "Create account"}</button>
    </form>
    <p style="color:var(--muted);margin-top:16px">${isLogin
      ? `New here? <a href="#/register">Create an account</a>`
      : `Already registered? <a href="#/login">Log in</a>`}</p>
    ${isLogin ? `<div class="demo-box"><strong>Just looking around?</strong><br>
      Demo account — <code>student@codearena.local</code> / <code>Student@123</code><br>
      <button type="button" class="btn" id="demoLogin" style="margin-top:10px">Try demo account</button></div>` : ""}
  </section></div>`;
  $("#authForm").onsubmit = async ev => {
    ev.preventDefault();
    const btn = $("#authSubmit");
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span> Please wait…';
    const payload = Object.fromEntries(new FormData(ev.target).entries());
    try {
      const { user } = await api(`/api/auth/${isLogin ? "login" : "register"}`,
        { method: "POST", body: JSON.stringify(payload) });
      state.user = user;
      renderAuthArea();
      toast(`Welcome${isLogin ? " back" : ""}, ${user.display_name}!`);
      location.hash = next ? decodeURIComponent(next) : "#/problems";
      route();
    } catch (e) {
      $("#authError").innerHTML = `<div class="form-error">${esc(e.message)}</div>`;
      btn.disabled = false;
      btn.textContent = isLogin ? "Log in" : "Create account";
    }
  };
  const demoBtn = $("#demoLogin");
  if (demoBtn) demoBtn.onclick = async () => {
    demoBtn.disabled = true;
    demoBtn.innerHTML = '<span class="spinner"></span> Signing in…';
    try {
      const { user } = await api("/api/auth/login", { method: "POST",
        body: JSON.stringify({ identifier: "student@codearena.local",
                               password: "Student@123" }) });
      state.user = user;
      renderAuthArea();
      toast(`Welcome, ${user.display_name}! You are in the demo account.`);
      location.hash = next ? decodeURIComponent(next) : "#/problems";
      route();
    } catch (e) {
      $("#authError").innerHTML = `<div class="form-error">${esc(e.message)}</div>`;
      demoBtn.disabled = false;
      demoBtn.textContent = "Try demo account";
    }
  };
}

/* ---------------- problem workspace (v3) ----------------
   Auto language detection, live streaming terminal (SSE + xterm.js),
   structured errors with editor markers, test-case panel with live
   per-test status, resizable split panes, editor settings. */

function codeStorageKey(slug, lang) { return `ca-code:${slug}:${lang}`; }
function getCode() {
  return state.editor ? state.editor.getValue() : $("#fallbackEditor").value;
}
function setCode(value) {
  if (state.editor) state.editor.setValue(value);
  else $("#fallbackEditor").value = value;
}

/* Client-side mirror of app/detect.py for instant feedback while typing.
   The backend detector is the source of truth when code actually runs. */
const DETECT_RULES = {
  python: [[/^\s*def\s+\w+\s*\(/m, 6], [/^\s*(import|from)\s+[\w.]+/m, 4],
    [/\bprint\s*\(/, 3], [/\binput\s*\(/, 3], [/__main__/, 8],
    [/\b(self|None|True|False|elif|lambda)\b/, 3], [/\bsys\.stdin\b/, 6],
    [/#include\s*</, -10], [/console\.log/, -8], [/public\s+(static\s+)?class/, -10]],
  javascript: [[/console\.log\s*\(/, 8], [/\b(const|let|var)\s+\w+\s*=/, 5],
    [/\bfunction\s+\w*\s*\(/, 5], [/=>/, 4], [/require\s*\(\s*['"]/, 6],
    [/process\.(stdin|stdout)/, 7], [/readFileSync/, 7],
    [/#include\s*</, -10], [/^\s*def\s+\w+\s*\(/m, -8], [/std::/, -8]],
  java: [[/public\s+class\s+\w+/, 9], [/public\s+static\s+void\s+main/, 10],
    [/import\s+java\./, 9], [/System\.(out|in)/, 8], [/Scanner\s+\w+\s*=\s*new/, 8],
    [/#include\s*</, -10], [/console\.log/, -8], [/std::/, -8]],
  cpp: [[/#include\s*<\s*bits\/stdc\+\+\.h\s*>/, 10],
    [/#include\s*<\s*(iostream|vector|string|algorithm|map|set|queue)\s*>/, 8],
    [/std::/, 7], [/using\s+namespace\s+std/, 9], [/(cin|cout)\s*(>>|<<)/, 8],
    [/vector\s*</, 6], [/printf\s*\(/, -2], [/console\.log/, -8],
    [/public\s+class/, -9]],
  c: [[/#include\s*<\s*(stdio|stdlib|string|math)\.h\s*>/, 9],
    [/printf\s*\(/, 7], [/scanf\s*\(/, 8], [/(malloc|calloc|free)\s*\(/, 6],
    [/int\s+main\s*\(\s*(void)?\s*\)/, 5],
    [/bits\/stdc\+\+/, -10], [/std::|using\s+namespace/, -10],
    [/(cin|cout)\s*(>>|<<)/, -10], [/console\.log/, -8], [/public\s+class/, -9]],
};
function detectClient(code) {
  const scores = {};
  for (const [lang, rules] of Object.entries(DETECT_RULES)) {
    scores[lang] = rules.reduce((sum, [re, w]) => sum + (re.test(code) ? w : 0), 0);
  }
  const ranked = Object.entries(scores).sort((a, b) => b[1] - a[1]);
  const [best, bestScore] = ranked[0];
  const second = Math.max(ranked[1]?.[1] ?? 0, 0);
  if (!code.trim() || bestScore < 3) return { language: null, confidence: 0, scores };
  const positive = Object.values(scores).reduce((s, v) => s + Math.max(v, 0), 0) || 1;
  const confidence = Math.min(0.99,
    0.55 * (bestScore / positive) + 0.45 * ((bestScore - second) / bestScore) + 0.15);
  return { language: confidence < 0.45 ? null : best, confidence, scores };
}

const ws = {  // workspace runtime state
  mode: localStorage.getItem("ca-language-mode") || "auto",  // auto | manual
  manualLanguage: localStorage.getItem("ca-language") || "python",
  detected: null, confidence: 0,
  executionId: null, eventSource: null, running: false,
  terminal: null, termFallback: false, stdinBuffer: "",
  customTests: [], testStates: {}, timerId: null, timerSec: 0, timerOn: false,
  settings: JSON.parse(localStorage.getItem("ca-editor-settings") ||
    '{"fontSize":14,"tabSize":4,"theme":"dark"}'),
};
function effectiveLanguage() {
  return ws.mode === "auto" && ws.detected ? ws.detected : ws.manualLanguage;
}

function applyEditorSettings() {
  document.body.classList.toggle("light-theme", ws.settings.theme === "light");
  if (state.editor && window.monaco) {
    state.editor.updateOptions({ fontSize: ws.settings.fontSize,
      tabSize: ws.settings.tabSize });
    monaco.editor.setTheme(ws.settings.theme === "light" ? "vs" : "codearena-dark");
  }
  const fb = $("#fallbackEditor");
  if (fb) { fb.style.fontSize = ws.settings.fontSize + "px"; }
  localStorage.setItem("ca-editor-settings", JSON.stringify(ws.settings));
}

function initEditor(initialCode, language, onChange) {
  const fallback = $("#fallbackEditor");
  fallback.value = initialCode;
  const mount = () => {
    if (!window.monaco) { fallback.hidden = false; return; }
    monaco.editor.defineTheme("codearena-dark", {
      base: "vs-dark", inherit: true,
      rules: [
        { token: "comment", foreground: "66738a", fontStyle: "italic" },
        { token: "keyword", foreground: "7ee2c0" },
        { token: "string", foreground: "e8c07d" },
        { token: "number", foreground: "f0a35e" },
        { token: "type", foreground: "7dd3fc" },
        { token: "function", foreground: "a5d6ff" },
        { token: "variable", foreground: "d6deeb" },
        { token: "operator", foreground: "89ddff" },
      ],
      colors: {
        "editor.background": "#0a0f18",
        "editor.foreground": "#d6deeb",
        "editorLineNumber.foreground": "#3d4a61",
        "editorLineNumber.activeForeground": "#98a4b5",
        "editor.lineHighlightBackground": "#101a2a",
        "editor.lineHighlightBorder": "#16233a",
        "editorCursor.foreground": "#2fbf8f",
        "editor.selectionBackground": "#264f78",
        "editorIndentGuide.background1": "#1a222e",
        "editorWidget.background": "#12171f",
        "editorWidget.border": "#232c3a",
      },
    });
    state.editor = monaco.editor.create($("#monacoEditor"), {
      value: initialCode,
      language: MONACO_LANG[language] || "plaintext",
      theme: ws.settings.theme === "light" ? "vs" : "codearena-dark",
      fontFamily: "'JetBrains Mono', Consolas, monospace",
      fontSize: ws.settings.fontSize, lineHeight: 21,
      minimap: { enabled: false }, automaticLayout: true,
      scrollBeyondLastLine: false, padding: { top: 14 },
      tabSize: ws.settings.tabSize, wordWrap: "on",
      renderLineHighlight: "all", smoothScrolling: true,
      cursorBlinking: "smooth", bracketPairColorization: { enabled: true },
    });
    fallback.hidden = true;
    state.editor.onDidChangeModelContent(() => onChange(state.editor.getValue()));
    state.editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter,
      () => $("#runBtn")?.click());
    state.editor.addCommand(
      monaco.KeyMod.CtrlCmd | monaco.KeyMod.Shift | monaco.KeyCode.Enter,
      () => $("#submitBtn")?.click());
  };
  if (state.monacoReady) { mount(); return; }
  if (window.require) {
    require.config({ paths: { vs: "/static/vendor/monaco/vs" } });
    require(["vs/editor/editor.main"], () => { state.monacoReady = true; mount(); },
      () => { fallback.hidden = false; });
    setTimeout(() => { if (!state.editor) fallback.hidden = false; }, 6000);
  } else {
    fallback.hidden = false;
  }
}

function setEditorLanguage(lang) {
  if (state.editor && window.monaco) {
    monaco.editor.setModelLanguage(state.editor.getModel(),
      MONACO_LANG[lang] || "plaintext");
  }
}
function clearErrorMarkers() {
  if (state.editor && window.monaco) {
    monaco.editor.setModelMarkers(state.editor.getModel(), "codearena", []);
    if (ws._decorations) ws._decorations = state.editor.deltaDecorations(ws._decorations, []);
  }
}
function showErrorMarkers(errors) {
  clearErrorMarkers();
  if (!errors?.length || !state.editor || !window.monaco) return;
  const model = state.editor.getModel();
  const markers = errors.filter(e => e.line).map(e => ({
    severity: monaco.MarkerSeverity.Error,
    message: `${e.type}: ${e.message}`,
    startLineNumber: Math.min(e.line, model.getLineCount()),
    startColumn: e.column || 1,
    endLineNumber: Math.min(e.line, model.getLineCount()),
    endColumn: model.getLineMaxColumn(Math.min(e.line, model.getLineCount())),
  }));
  monaco.editor.setModelMarkers(model, "codearena", markers);
  ws._decorations = state.editor.deltaDecorations([], markers.map(m => ({
    range: new monaco.Range(m.startLineNumber, 1, m.endLineNumber, 1),
    options: { isWholeLine: true, className: "error-line-decoration",
      glyphMarginClassName: "error-glyph" },
  })));
}
function jumpToLine(line) {
  if (!line) return;
  if (state.editor) {
    state.editor.revealLineInCenter(line);
    state.editor.setPosition({ lineNumber: line, column: 1 });
    state.editor.focus();
  } else {
    const fb = $("#fallbackEditor");
    const lines = fb.value.split("\n").slice(0, line - 1);
    const pos = lines.join("\n").length + (lines.length ? 1 : 0);
    fb.focus(); fb.setSelectionRange(pos, pos);
  }
}

/* ---------- terminal (xterm.js with plain fallback) ---------- */
function initTerminal() {
  const mountEl = $("#terminalMount");
  ws.terminal = null; ws.termFallback = false; ws.stdinBuffer = "";
  if (window.Terminal) {
    const term = new Terminal({
      fontFamily: "'JetBrains Mono', Consolas, monospace", fontSize: 13,
      cursorBlink: true, convertEol: true, scrollback: 4000,
      theme: ws.settings.theme === "light"
        ? { background: "#f6f8fa", foreground: "#1f2328", cursor: "#1f2328" }
        : { background: "#0b0f16", foreground: "#d6deeb", cursor: "#34d399",
            selectionBackground: "#264f78" },
    });
    term.open(mountEl);
    ws.terminal = term;
    term.writeln("\x1b[90mCodeArena terminal — Run executes here live. " +
      "During a custom run, type input and press Enter.\x1b[0m");
    term.onData(data => {
      if (!ws.running || !ws.executionId) return;
      for (const ch of data) {
        if (ch === "\r" || ch === "\n") {
          term.write("\r\n");
          const line = ws.stdinBuffer + "\n";
          ws.stdinBuffer = "";
          api(`/api/executions/${ws.executionId}/stdin`,
            { method: "POST", body: JSON.stringify({ data: line }) }).catch(() => {});
        } else if (ch === "\x7f") {
          if (ws.stdinBuffer) { ws.stdinBuffer = ws.stdinBuffer.slice(0, -1); term.write("\b \b"); }
        } else if (ch === "\x03") {  // Ctrl+C
          term.write("^C\r\n"); stopExecution();
        } else if (ch >= " ") {
          ws.stdinBuffer += ch; term.write(ch);
        }
      }
    });
  } else {
    ws.termFallback = true;
    mountEl.innerHTML = '<pre id="terminalFallback" class="terminal-fallback"></pre>';
    termWrite("CodeArena terminal (fallback mode)\n", "dim");
  }
}
function termWrite(text, kind = "") {
  if (ws.terminal) {
    const color = { cmd: "\x1b[36m", err: "\x1b[31m", ok: "\x1b[32m",
      dim: "\x1b[90m", warn: "\x1b[33m" }[kind] || "";
    ws.terminal.write(color + String(text).replace(/\n/g, "\r\n") +
      (color ? "\x1b[0m" : ""));
  } else {
    const el = $("#terminalFallback");
    if (el) { el.textContent += text; el.scrollTop = el.scrollHeight; }
  }
}
function termClear() {
  if (ws.terminal) ws.terminal.clear();
  const el = $("#terminalFallback");
  if (el) el.textContent = "";
}

/* ---------- test-case panel ---------- */
function diffHtml(expected, actual) {
  const exp = String(expected ?? "").replace(/\r\n/g, "\n").split("\n");
  const act = String(actual ?? "").replace(/\r\n/g, "\n").split("\n");
  const rows = [];
  for (let i = 0; i < Math.max(exp.length, act.length); i++) {
    const e = exp[i] ?? "", a = act[i] ?? "";
    const same = e.trimEnd() === a.trimEnd();
    rows.push(`<div class="diff-row ${same ? "" : "diff-bad"}">
      <span class="diff-ln">${i + 1}</span>
      <span class="diff-exp">${esc(e) || "&nbsp;"}</span>
      <span class="diff-act">${esc(a) || "&nbsp;"}</span></div>`);
  }
  return `<div class="diff-box"><div class="diff-head"><span></span>
    <span>Expected</span><span>Your output</span></div>${rows.join("")}</div>`;
}
function testCardHtml(t, index, kind) {
  const st = ws.testStates[`${kind}-${index}`] || {};
  const status = st.status || "pending";
  const icon = { pending: "○", running: "◐", passed: "✓", failed: "✗",
    runtime_error: "✗", tle: "◷", stopped: "■" }[status] || "○";
  return `<div class="tc-card tc-${status}" id="tc-${kind}-${index}">
    <div class="tc-head">
      <span class="tc-status-icon">${icon}</span>
      <strong>${kind === "custom" ? "Custom" : "Test"} ${index + 1}</strong>
      ${kind === "custom" ? '<span class="badge badge-company">custom</span>' : ""}
      <span class="tc-meta">${st.runtime_ms != null ? st.runtime_ms + " ms" : status}</span>
      ${kind === "custom" ? `<button class="icon-btn" data-del-custom="${index}"
        title="Remove custom test">✕</button>` : ""}
    </div>
    ${`<div class="io-grid">
           <div><div class="io-label">Input</div><pre>${esc(t.input)}</pre></div>
           <div><div class="io-label">Expected</div><pre>${esc(t.output)}</pre></div>
         </div>
         ${st.actual != null && status !== "passed"
           ? `<div class="io-label">Diff</div>${diffHtml(t.output, st.actual)}` : ""}
         ${st.actual != null && status === "passed"
           ? `<div class="io-label">Your output</div><pre>${esc(st.actual)}</pre>` : ""}
         ${st.stderr ? `<div class="io-label">Stderr</div><pre class="stderr-pre">${esc(st.stderr)}</pre>` : ""}`}
  </div>`;
}
function renderTestPanel(problem) {
  const box = $("#tab-tests");
  if (!box) return;
  const visible = problem.visible_tests || [];
  box.innerHTML = `
    <div class="tc-toolbar">
      <span>${visible.length} test case${visible.length === 1 ? "" : "s"}${ws.customTests.length ? ` · ${ws.customTests.length} custom` : ""}</span>
      <button class="btn btn-ghost btn-sm" id="addCustomTest">+ Custom test</button>
    </div>
    <div id="customTestForm" hidden>
      <div class="io-grid">
        <div class="field"><label>Input</label>
          <textarea class="input" id="ctInput" rows="3" spellcheck="false"></textarea></div>
        <div class="field"><label>Expected output</label>
          <textarea class="input" id="ctOutput" rows="3" spellcheck="false"></textarea></div>
      </div>
      <button class="btn btn-primary btn-sm" id="saveCustomTest">Add test case</button>
    </div>
    ${visible.map((t, i) => testCardHtml(t, i, "visible")).join("")}
    ${ws.customTests.map((t, i) => testCardHtml(t, i, "custom")).join("")}`;
  $("#addCustomTest").onclick = () => { $("#customTestForm").hidden = false; };
  $("#saveCustomTest").onclick = () => {
    ws.customTests.push({ input: $("#ctInput").value, output: $("#ctOutput").value });
    localStorage.setItem(`ca-custom-tests:${problem.slug}`,
      JSON.stringify(ws.customTests));
    renderTestPanel(problem);
  };
  $$("[data-del-custom]").forEach(btn => btn.onclick = () => {
    ws.customTests.splice(Number(btn.dataset.delCustom), 1);
    localStorage.setItem(`ca-custom-tests:${problem.slug}`,
      JSON.stringify(ws.customTests));
    renderTestPanel(problem);
  });
}

/* ---------- result / errors ---------- */
function errorsHtml(errors) {
  if (!errors?.length) return "";
  return `<div class="error-list">${errors.map(e => `
    <button class="error-card" data-jump-line="${e.line || ""}">
      <span class="error-type">${esc(e.type)}</span>
      ${e.line ? `<span class="error-line-no">line ${e.line}${e.column ? ":" + e.column : ""}</span>` : ""}
      <span class="error-msg">${esc(e.message)}</span>
      <span class="error-summary">${esc(e.summary || "")}</span>
    </button>`).join("")}</div>`;
}
function wireErrorJumps(root = document) {
  $$("[data-jump-line]", root).forEach(el => el.onclick = () =>
    jumpToLine(Number(el.dataset.jumpLine)));
}
function renderResult(result, mode) {
  const box = $("#tab-result");
  if (!box) return;
  const verdict = result.verdict || "—";
  const accepted = verdict === "Accepted" || verdict === "OK";
  box.innerHTML = `
    <div class="result-summary ${accepted ? "result-accepted" : "result-failed"}">
      <span class="verdict-orb">${icon(accepted ? "check" : "bolt", 22)}</span>
      <span class="result-main">
        <span class="big ${verdictClass(verdict)}">${esc(verdict)}</span>
        <span class="result-sub">${accepted
          ? "Your solution passed the judge. Beautifully done."
          : mode === "submit" ? "Not quite — check the test cases and try again."
          : "See the failing test case below."}</span>
      </span>
      <span class="result-stats">
        <span><strong>${result.runtime_ms ?? 0} ms</strong><small>runtime</small></span>
        ${result.memory_kb ? `<span><strong>${(result.memory_kb / 1024).toFixed(1)} MB</strong><small>peak memory</small></span>` : ""}
      </span>
      ${result.message ? `<span class="warn-text">${esc(result.message)}</span>` : ""}
    </div>
    ${errorsHtml(result.errors)}
    ${percentileHtml(result.percentile)}
    <p class="muted small">Full output is in the Terminal tab.
    Per-test detail is in the Test Cases tab.</p>`;
  wireErrorJumps(box);
  if (accepted && mode === "submit") celebrate();
}

/* ---------- execution streaming ---------- */
function setRunningUI(running) {
  ws.running = running;
  const stop = $("#stopBtn");
  if (stop) stop.hidden = !running;
  ["#runBtn", "#submitBtn", "#customRunBtn"].forEach(sel => {
    const b = $(sel); if (b) b.disabled = running;
  });
}
async function stopExecution() {
  if (!ws.executionId) return;
  termWrite("\n[stopping…]\n", "warn");
  await api(`/api/executions/${ws.executionId}/stop`, { method: "POST" })
    .catch(() => {});
}
function switchBottomTab(name) {
  $$("[data-btab]").forEach(t => t.classList.toggle("active", t.dataset.btab === name));
  ["tests", "terminal", "result", "subs"].forEach(n => {
    const el = $(`#tab-${n}`); if (el) el.hidden = n !== name;
  });
  if (name === "terminal" && ws.terminal) ws.terminal.focus();
}

async function startExecution(mode, problem) {
  if (!requireLogin("#/problem/" + problem.slug)) return;
  if (ws.running) { toast("A run is already in progress — stop it first.", true); return; }
  clearErrorMarkers();
  const code = getCode();
  const language = ws.mode === "auto" ? "auto" : ws.manualLanguage;
  const body = { mode, language, code, problem_slug: problem.slug };
  if (mode === "custom") {
    body.stdin = $("#customStdin")?.value || "";
    body.interactive = !body.stdin;   // no preset input -> type in terminal
  }
  if (mode === "tests") {
    body.custom_tests = ws.customTests.map(t =>
      ({ input: t.input, output: t.output, is_visible: true }));
    ws.testStates = {};
    renderTestPanel(problem);
  }
  if (mode === "submit") { ws.testStates = {}; renderTestPanel(problem); }

  let created;
  try {
    created = await api("/api/executions", { method: "POST", body: JSON.stringify(body) });
  } catch (e) {
    switchBottomTab("result");
    $("#tab-result").innerHTML = `<div class="form-error">${esc(e.message)}</div>`;
    return;
  }
  ws.executionId = created.execution_id;
  if (created.detection?.language) {
    ws.detected = created.detection.language;
    ws.confidence = created.detection.confidence;
    updateDetectionPill();
    setEditorLanguage(ws.detected);
  }
  setRunningUI(true);
  switchBottomTab(mode === "custom" ? "terminal" : "tests");
  termWrite(`\n— ${mode === "submit" ? "Submit" : mode === "tests" ? "Run tests" : "Custom run"}` +
    ` · ${LANG_LABELS[created.language] || created.language} —\n`, "dim");

  const visibleCount = (problem.visible_tests || []).length;
  const source = new EventSource(created.events_url);
  ws.eventSource = source;
  const finish = (result) => {
    source.close(); ws.eventSource = null; ws.executionId = null;
    setRunningUI(false);
    if (result) {
      renderResult(result, mode);
      if (result.errors?.length) showErrorMarkers(result.errors);
      if (mode === "submit") {
        toast(result.verdict === "Accepted"
          ? `Accepted in ${result.runtime_ms} ms.`
          : `${result.verdict} — review the test cases and retry.`,
          result.verdict !== "Accepted");
        switchBottomTab("result");
      }
    }
  };
  const on = (type, fn) => source.addEventListener(type, ev => {
    try { fn(JSON.parse(ev.data)); } catch { /* keep stream alive */ }
  });
  on("command", e => termWrite(e.data, "cmd"));
  on("stdout", e => termWrite(e.data));
  on("stderr", e => termWrite(e.data, "err"));
  on("notice", e => termWrite(e.data, "dim"));
  on("error", e => { termWrite((e.message || "Execution error") + "\n", "err"); });
  on("compile_error", e => {
    termWrite("Compilation failed.\n", "err");
    showErrorMarkers(e.errors);
    switchBottomTab("result");
    renderResult({ verdict: "Compile Error", errors: e.errors,
      runtime_ms: 0, total: null }, mode);
  });
  on("runtime_error", e => {
    showErrorMarkers(e.errors);
    termWrite((e.errors?.[0]?.summary || "Runtime error") + "\n", "err");
  });
  on("test_start", e => {
    if (!e.visible) return;  // server-side tests never surface in the UI
    const kind = e.index <= visibleCount ? "visible" : "custom";
    const idx = e.index > visibleCount ? e.index - visibleCount - 1 : e.index - 1;
    ws.testStates[`${kind}-${idx}`] = { status: "running" };
    renderTestPanel(problem);
    termWrite(`Test ${e.index} running…\n`, "dim");
  });
  on("test_result", e => {
    if (!e.visible) return;
    const kind = e.index <= visibleCount ? "visible" : "custom";
    const idx = e.index > visibleCount ? e.index - visibleCount - 1 : e.index - 1;
    ws.testStates[`${kind}-${idx}`] = {
      status: e.status, runtime_ms: e.runtime_ms,
      actual: e.actual, stderr: e.stderr };
    renderTestPanel(problem);
    const mark = e.status === "passed" ? "✓" : "✗";
    termWrite(`${mark} Test ${e.index} ${e.status.replace("_", " ")} · ${e.runtime_ms} ms\n`,
      e.status === "passed" ? "ok" : "err");
    if (e.errors?.length) showErrorMarkers(e.errors);
  });
  on("exit", e => {
    const r = e.result || {};
    termWrite(`— finished · ${r.verdict || e.status} · ${e.runtime_ms} ms —\n`,
      r.verdict === "Accepted" || r.verdict === "OK" ? "ok" : "warn");
    finish(r);
  });
  source.onerror = () => {
    if (ws.running) { /* server closed after exit, or transient */ }
  };
}

function updateDetectionPill() {
  const pill = $("#detectPill");
  if (!pill) return;
  if (ws.mode !== "auto") {
    pill.textContent = `Manual · ${LANG_LABELS[ws.manualLanguage]}`;
    pill.className = "detect-pill manual";
    return;
  }
  if (ws.detected) {
    pill.textContent = `Detected: ${LANG_LABELS[ws.detected]} · ` +
      `${Math.round(ws.confidence * 100)}%`;
    pill.className = "detect-pill detected";
  } else {
    pill.textContent = "Auto-detect: write or paste code…";
    pill.className = "detect-pill waiting";
  }
}

/* ---------- workspace view ---------- */
async function viewProblem(slug) {
  appEl.className = "app wide";
  loading("Loading problem…");
  let problem;
  try { ({ problem } = await api(`/api/problems/${encodeURIComponent(slug)}`)); }
  catch (e) {
    appEl.innerHTML = `<div class="form-error">${esc(e.message)}</div>
      <a class="btn" href="#/problems">← Back to problems</a>`;
    return;
  }
  state.currentProblem = problem;
  if (!state.languages.length) await refreshSession();
  ws.customTests = JSON.parse(
    localStorage.getItem(`ca-custom-tests:${slug}`) || "[]");
  ws.testStates = {};
  const starter = lang => problem.starter_code?.[lang] || "";
  const initialLang = ws.mode === "auto" ? ws.manualLanguage : ws.manualLanguage;
  const saved = localStorage.getItem(codeStorageKey(slug, initialLang));
  const initialCode = saved ?? starter(initialLang);
  const detection = detectClient(initialCode);
  ws.detected = detection.language; ws.confidence = detection.confidence;

  const langOptions = [`<option value="auto" ${ws.mode === "auto" ? "selected" : ""}>
      Auto-detect language</option>`]
    .concat(Object.keys(LANG_LABELS).map(key => {
      const info = state.languages.find(l => l.key === key);
      const available = !info || info.available;
      return `<option value="${key}" ${available ? "" : "disabled"}
        ${ws.mode === "manual" && key === ws.manualLanguage ? "selected" : ""}>
        ${LANG_LABELS[key]}${available ? "" : " (unavailable)"}</option>`;
    })).join("");

  appEl.innerHTML = `
  <div class="ws-topbar">
    <a href="#/problems" class="back-link">← All problems</a>
    <span class="ws-title">${esc(problem.title)}</span>
    ${badge(problem.difficulty)}
    <span class="timer-box" title="Practice timer">
      <span id="timerText">00:00</span>
      <button class="icon-btn" id="timerToggle" title="Start/pause timer">▶</button>
      <button class="icon-btn" id="timerReset" title="Reset timer">↺</button>
    </span>
  </div>
  <div class="workspace-v3" id="workspaceV3">
    <section class="pane statement-pane" id="statementPane">
      <div class="pane-head">
        <button class="tab active" data-ptab="desc">Description</button>
        <button class="tab" data-ptab="hints">Hints</button>
        <button class="tab" data-ptab="editorial">Editorial</button>
        <button class="tab" data-ptab="discussion">Discussion</button>
        <button class="tab" data-ptab="subs">Submissions</button>
      </div>
      <div class="pane-body" id="ptab-desc">
        <h1>${esc(problem.title)}</h1>
        <div class="meta">
          ${badge(problem.difficulty)}
          ${problem.tags.map(t => `<span class="badge badge-tag">${esc(t)}</span>`).join("")}
          ${(problem.company_tags || []).map(t =>
            `<span class="badge badge-company">${esc(t)}</span>`).join("")}
          <span class="badge badge-tag">${problem.time_limit_ms} ms limit</span>
          ${problem.user_status === "solved" ? '<span class="badge badge-visible">✓ Solved</span>' : ""}
          ${problem.acceptance_rate !== null
            ? `<span class="badge badge-tag">${problem.acceptance_rate}% acceptance</span>` : ""}
        </div>
        ${renderMarkdown(problem.statement)}
        ${problem.input_format ? `<h3>Input format</h3>${renderMarkdown(problem.input_format)}` : ""}
        ${problem.output_format ? `<h3>Output format</h3>${renderMarkdown(problem.output_format)}` : ""}
        ${problem.examples.map((ex, i) => `
          <h3>Example ${i + 1}</h3>
          <div class="example-box"><span class="ex-label">Input</span>${esc(ex.input)}</div>
          <div class="example-box"><span class="ex-label">Output</span>${esc(ex.output)}</div>
          ${ex.explanation ? `<p class="muted">${esc(ex.explanation)}</p>` : ""}`).join("")}
        ${problem.constraints.length ? `<h3>Constraints</h3>
          <ul>${problem.constraints.map(c => `<li><code>${esc(c)}</code></li>`).join("")}</ul>` : ""}
      </div>
      <div class="pane-body" id="ptab-hints" hidden>
        <div class="empty-state">Loading hints…</div></div>
      <div class="pane-body" id="ptab-editorial" hidden>
        <div class="empty-state">Loading editorial…</div></div>
      <div class="pane-body" id="ptab-discussion" hidden>
        <div class="empty-state">Loading discussion…</div></div>
      <div class="pane-body" id="ptab-subs" hidden>
        <div class="empty-state">Loading submissions…</div></div>
    </section>

    <div class="splitter splitter-v" id="splitterV" title="Drag to resize"></div>

    <section class="pane editor-pane" id="editorPane">
      <div class="editor-toolbar">
        <select id="languageSelect" aria-label="Language">${langOptions}</select>
        <span id="detectPill" class="detect-pill waiting"></span>
        <span class="toolbar-spacer"></span>
        <button class="icon-btn" id="formatBtn" title="Format code">Format</button>
        <button class="icon-btn" id="resetCode" title="Reset to starter code">Reset</button>
        <div class="settings-wrap">
          <button class="icon-btn" id="settingsBtn" title="Editor settings">Settings</button>
          <div class="settings-pop" id="settingsPop" hidden>
            <label>Font size <span id="fontSizeVal">${ws.settings.fontSize}</span>
              <input type="range" id="fontSizeRange" min="11" max="22"
                value="${ws.settings.fontSize}"></label>
            <label>Tab size
              <select id="tabSizeSelect">
                ${[2, 4, 8].map(n => `<option ${n === ws.settings.tabSize ? "selected" : ""}>${n}</option>`).join("")}
              </select></label>
            <label>Theme
              <select id="themeSelect">
                <option value="dark" ${ws.settings.theme === "dark" ? "selected" : ""}>Dark</option>
                <option value="light" ${ws.settings.theme === "light" ? "selected" : ""}>Light</option>
              </select></label>
          </div>
        </div>
        <button class="icon-btn" id="fullscreenBtn" title="Fullscreen workspace">⛶</button>
        <button class="btn btn-stop" id="stopBtn" hidden>■ Stop</button>
        <button class="btn btn-run" id="runBtn" title="Run test cases (Ctrl+Enter)">${icon("play", 14)} Run</button>
        <button class="btn btn-submit" id="submitBtn"
          title="Submit your solution (Ctrl+Shift+Enter)">Submit</button>
      </div>
      <div class="editor-wrap">
        <div id="monacoEditor"></div>
        <textarea id="fallbackEditor" spellcheck="false" hidden
          aria-label="Code editor"></textarea>
      </div>
      <div class="splitter splitter-h" id="splitterH" title="Drag to resize"></div>
      <div class="bottom-panel" id="bottomPanel">
        <div class="pane-head bottom-tabs">
          <button class="tab active" data-btab="tests">Test Cases</button>
          <button class="tab" data-btab="terminal">Terminal</button>
          <button class="tab" data-btab="result">Result</button>
          <button class="tab" data-btab="subs">Submissions</button>
          <span class="toolbar-spacer"></span>
          <span class="shortcut-hint">Ctrl+Enter run · Ctrl+Shift+Enter submit</span>
        </div>
        <div class="bottom-body" id="tab-tests"></div>
        <div class="bottom-body terminal-body" id="tab-terminal" hidden>
          <div class="terminal-actions">
            <span class="muted small">Custom run: preset input below, or leave
              empty and type directly in the terminal.</span>
            <button class="btn btn-ghost btn-sm" id="termClearBtn">Clear</button>
            <button class="btn btn-run btn-sm" id="customRunBtn">▶ Custom run</button>
          </div>
          <textarea class="input custom-stdin" id="customStdin" rows="2"
            spellcheck="false" placeholder="Preset stdin (optional)…"></textarea>
          <div id="terminalMount" class="terminal-mount"></div>
        </div>
        <div class="bottom-body" id="tab-result" hidden>
          <div class="result-empty">${icon("target", 30)}
            <strong>Your verdict will appear here</strong>
            <span>Run the test cases, or Submit when you are confident.</span></div>
        </div>
        <div class="bottom-body" id="tab-subs" hidden>
          <div class="empty-state">Loading submissions…</div></div>
      </div>
    </section>
  </div>`;

  state.editor = null;
  applyEditorSettings();
  renderTestPanel(problem);
  initTerminal();
  updateDetectionPill();

  let detectTimer = null;
  const onCodeChange = (code) => {
    localStorage.setItem(codeStorageKey(slug, effectiveLanguage()), code);
    clearTimeout(detectTimer);
    detectTimer = setTimeout(() => {
      if (ws.mode !== "auto") return;
      const d = detectClient(code);
      if (d.language && d.language !== ws.detected) {
        ws.detected = d.language; ws.confidence = d.confidence;
        setEditorLanguage(d.language);
      } else if (d.language) {
        ws.confidence = d.confidence;
      }
      updateDetectionPill();
    }, 350);
  };
  initEditor(initialCode, ws.detected || initialLang, onCodeChange);
  $("#fallbackEditor").addEventListener("input", ev => onCodeChange(ev.target.value));
  $("#fallbackEditor").addEventListener("keydown", ev => {
    if ((ev.ctrlKey || ev.metaKey) && ev.key === "Enter") {
      ev.preventDefault();
      (ev.shiftKey ? $("#submitBtn") : $("#runBtn"))?.click();
    }
  });

  /* statement tabs + submissions (shared loader) */
  async function loadSubmissions(box) {
    if (!state.user) {
      box.innerHTML = `<p class="empty-state">Log in to see your submissions.<br><br>
        <a class="btn btn-primary btn-sm" href="#/login">Log in</a></p>`;
      return;
    }
    try {
      const { submissions } = await api(
        `/api/submissions?problem_slug=${encodeURIComponent(slug)}`);
      box.innerHTML = submissions.length ? `
        <table class="data"><thead><tr><th>Verdict</th><th>Language</th>
          <th>Runtime</th><th>When</th></tr></thead>
        <tbody>${submissions.map(s => `<tr>
          <td class="${verdictClass(s.verdict)}">${esc(s.verdict)}</td>
          <td>${esc(LANG_LABELS[s.language] || s.language)}</td>
          <td>${s.runtime_ms} ms</td>
          <td class="muted">${fmtDate(s.created_at)}</td></tr>`).join("")}
        </tbody></table>`
        : '<p class="empty-state">No submissions for this problem yet.</p>';
    } catch (e) { box.innerHTML = `<div class="form-error">${esc(e.message)}</div>`; }
  }
  $$("[data-ptab]").forEach(tab => tab.onclick = () => {
    $$("[data-ptab]").forEach(t => t.classList.toggle("active", t === tab));
    ["desc", "hints", "editorial", "discussion", "subs"].forEach(name => {
      const el = $("#ptab-" + name);
      if (el) el.hidden = tab.dataset.ptab !== name;
    });
    if (tab.dataset.ptab === "subs") loadSubmissions($("#ptab-subs"));
    if (tab.dataset.ptab === "hints") loadHints(slug, $("#ptab-hints"));
    if (tab.dataset.ptab === "editorial") loadEditorial(slug, $("#ptab-editorial"));
    if (tab.dataset.ptab === "discussion") loadDiscussion(slug, $("#ptab-discussion"));
  });
  $$("[data-btab]").forEach(tab => tab.onclick = () => {
    switchBottomTab(tab.dataset.btab);
    if (tab.dataset.btab === "subs") loadSubmissions($("#tab-subs"));
  });

  /* language mode */
  $("#languageSelect").onchange = ev => {
    const value = ev.target.value;
    localStorage.setItem(codeStorageKey(slug, effectiveLanguage()), getCode());
    if (value === "auto") {
      ws.mode = "auto";
      const d = detectClient(getCode());
      ws.detected = d.language; ws.confidence = d.confidence;
      if (d.language) setEditorLanguage(d.language);
    } else {
      ws.mode = "manual";
      ws.manualLanguage = value;
      localStorage.setItem("ca-language", value);
      const code = localStorage.getItem(codeStorageKey(slug, value)) ?? starter(value);
      setCode(code);
      setEditorLanguage(value);
      clearErrorMarkers();
    }
    localStorage.setItem("ca-language-mode", ws.mode);
    updateDetectionPill();
  };
  $("#resetCode").onclick = () => {
    const lang = effectiveLanguage();
    setCode(starter(lang));
    localStorage.removeItem(codeStorageKey(slug, lang));
    clearErrorMarkers();
    toast("Starter code restored.");
  };
  $("#formatBtn").onclick = () => {
    if (state.editor) {
      state.editor.getAction("editor.action.formatDocument")?.run();
    } else toast("Formatting needs the Monaco editor.", true);
  };

  /* settings popover */
  $("#settingsBtn").onclick = () => { $("#settingsPop").hidden = !$("#settingsPop").hidden; };
  document.addEventListener("click", ev => {
    const pop = $("#settingsPop");
    if (pop && !pop.hidden && !ev.target.closest(".settings-wrap")) pop.hidden = true;
  });
  $("#fontSizeRange").oninput = ev => {
    ws.settings.fontSize = Number(ev.target.value);
    $("#fontSizeVal").textContent = ev.target.value;
    applyEditorSettings();
  };
  $("#tabSizeSelect").onchange = ev => {
    ws.settings.tabSize = Number(ev.target.value); applyEditorSettings();
  };
  $("#themeSelect").onchange = ev => {
    ws.settings.theme = ev.target.value; applyEditorSettings(); initTerminal();
  };
  $("#fullscreenBtn").onclick = () => {
    const el = $("#workspaceV3");
    if (document.fullscreenElement) document.exitFullscreen();
    else el.requestFullscreen?.();
  };

  /* timer */
  const fmtTimer = () => {
    const m = String(Math.floor(ws.timerSec / 60)).padStart(2, "0");
    const s = String(ws.timerSec % 60).padStart(2, "0");
    $("#timerText").textContent = `${m}:${s}`;
  };
  ws.timerSec = 0; ws.timerOn = false; fmtTimer();
  $("#timerToggle").onclick = ev => {
    ws.timerOn = !ws.timerOn;
    ev.target.textContent = ws.timerOn ? "⏸" : "▶";
    clearInterval(ws.timerId);
    if (ws.timerOn) ws.timerId = setInterval(() => { ws.timerSec++; fmtTimer(); }, 1000);
  };
  $("#timerReset").onclick = () => { ws.timerSec = 0; fmtTimer(); };

  /* resizable splitters */
  function dragSplitter(el, onMove) {
    el.addEventListener("mousedown", ev => {
      ev.preventDefault();
      const move = e2 => onMove(e2);
      const up = () => {
        document.removeEventListener("mousemove", move);
        document.removeEventListener("mouseup", up);
        document.body.classList.remove("dragging");
      };
      document.body.classList.add("dragging");
      document.addEventListener("mousemove", move);
      document.addEventListener("mouseup", up);
    });
  }
  dragSplitter($("#splitterV"), ev => {
    const wrap = $("#workspaceV3").getBoundingClientRect();
    const pct = Math.min(65, Math.max(22, (ev.clientX - wrap.left) / wrap.width * 100));
    $("#statementPane").style.flex = `0 0 ${pct}%`;
  });
  dragSplitter($("#splitterH"), ev => {
    const pane = $("#editorPane").getBoundingClientRect();
    const h = Math.min(pane.height - 180, Math.max(140, pane.bottom - ev.clientY));
    $("#bottomPanel").style.height = h + "px";
  });

  /* run actions */
  $("#runBtn").onclick = () => startExecution("tests", problem);
  $("#submitBtn").onclick = () => startExecution("submit", problem);
  $("#customRunBtn").onclick = () => startExecution("custom", problem);
  $("#stopBtn").onclick = stopExecution;
  $("#termClearBtn").onclick = termClear;
}

/* ---------------- profile & leaderboard ---------------- */
async function viewProfile() {
  appEl.className = "app";
  if (!requireLogin("#/profile")) return;
  loading("Loading profile…");
  let p, extras = null;
  try { [p, extras] = await Promise.all([
    api("/api/profile/me"), api("/api/profile/extras").catch(() => null)]); }
  catch (e) { appEl.innerHTML = `<div class="form-error">${esc(e.message)}</div>`; return; }
  const bar = (label, solved, total, color) => `
    <div style="margin-bottom:16px">
      <div style="display:flex;justify-content:space-between">
        <strong style="color:${color}">${label}</strong>
        <span style="color:var(--muted)">${solved} / ${total} solved</span></div>
      <div class="progress-track"><div class="progress-fill"
        style="width:${total ? Math.round(solved * 100 / total) : 0}%;background:${color}"></div></div>
    </div>`;
  appEl.innerHTML = `
  <section class="card profile-head">
    <span class="avatar">${esc((p.user.display_name || p.user.username)[0].toUpperCase())}</span>
    <div>
      <h1 style="font-size:26px">${esc(p.user.display_name)}
        ${p.user.role === "admin" ? '<span class="role-badge">Admin</span>' : ""}</h1>
      <div style="color:var(--muted)">@${esc(p.user.username)} · ${esc(p.user.email)}
        · joined ${fmtDate(p.user.created_at)}</div>
    </div>
    <div style="margin-left:auto;text-align:right">
      <div style="font-size:30px;font-weight:800">${p.solved_total}</div>
      <div style="color:var(--muted);font-size:13px">problems solved</div>
    </div>
  </section>
  <div class="stat-grid">
    <div class="stat-card"><div class="num">${p.submissions_total}</div><div class="label">Total submissions</div></div>
    <div class="stat-card"><div class="num">${p.acceptance_rate === null ? "—" : p.acceptance_rate + "%"}</div><div class="label">Acceptance rate</div></div>
    <div class="stat-card streak-card"><div class="num">${icon("flame", 26)} ${p.streak_days}</div><div class="label">Day streak</div></div>
    <div class="stat-card"><div class="num">${p.active_days}</div><div class="label">Active days</div></div>
  </div>
  <div class="grid-2">
    <section class="card"><h2 style="margin-bottom:18px">Solved by difficulty</h2>
      ${bar("Easy", p.solved.Easy, p.problems_total.Easy, "var(--easy)")}
      ${bar("Medium", p.solved.Medium, p.problems_total.Medium, "var(--medium)")}
      ${bar("Hard", p.solved.Hard, p.problems_total.Hard, "var(--hard)")}
      <a class="btn btn-primary btn-sm" href="#/problems">Solve more →</a>
    </section>
    <section class="card"><h2 style="margin-bottom:14px">Recent submissions</h2>
      ${p.recent_submissions.length ? `<table class="data"><thead><tr>
        <th>Problem</th><th>Verdict</th><th>When</th></tr></thead>
        <tbody>${p.recent_submissions.map(s => `<tr>
          <td><a href="#/problem/${esc(s.problem_slug)}" style="color:var(--text);font-weight:650">${esc(s.problem_title)}</a></td>
          <td class="${verdictClass(s.verdict)}">${esc(s.verdict)}</td>
          <td style="color:var(--muted)">${fmtDate(s.created_at)}</td></tr>`).join("")}
        </tbody></table>`
      : '<p class="empty-state">No submissions yet. Your first Accepted is waiting.</p>'}
    </section>
  </div>
  ${extras ? profileExtrasHtml(extras) : ""}`;
}

function profileExtrasHtml(x) {
  const today = new Date();
  const cells = [];
  for (let i = 364; i >= 0; i--) {
    const d = new Date(today.getTime() - i * 86400000);
    const key = d.toISOString().slice(0, 10);
    const count = x.heatmap[key] || 0;
    const level = count === 0 ? 0 : count < 3 ? 1 : count < 6 ? 2 : count < 10 ? 3 : 4;
    cells.push(`<span class="heat-cell heat-${level}" title="${key}: ${count} submissions"></span>`);
  }
  const maxTopic = Math.max(...x.solved_by_topic.map(t => t.solved), 1);
  return `
  <div class="stat-grid">
    <div class="stat-card"><div class="num">${x.rating}</div><div class="label">Contest rating</div></div>
    <div class="stat-card"><div class="num">${x.contests_played}</div><div class="label">Contests played</div></div>
    <div class="stat-card"><div class="num">${x.contest_wins}</div><div class="label">Contest wins</div></div>
    <div class="stat-card"><div class="num">${x.badges.filter(b => b.earned).length}/${x.badges.length}</div>
      <div class="label">Badges earned</div></div>
  </div>
  <section class="card" style="margin-bottom:18px">
    <h2 style="margin-bottom:6px">Activity — last 365 days</h2>
    <p class="muted small">${x.active_days} active days · current streak ${x.streak_days} day(s)</p>
    <div class="heatmap">${cells.join("")}</div>
  </section>
  <div class="grid-2">
    <section class="card"><h2 style="margin-bottom:16px">Solved by topic</h2>
      ${x.solved_by_topic.length ? x.solved_by_topic.map(t => `
        <div class="topic-row"><span>${esc(t.topic)}</span>
          <div class="progress-track" style="flex:1"><div class="progress-fill"
            style="width:${Math.round(t.solved * 100 / maxTopic)}%;background:var(--accent)"></div></div>
          <strong>${t.solved}</strong></div>`).join("")
        : '<p class="empty-state">Solve a problem to start your topic chart.</p>'}
    </section>
    <section class="card"><h2 style="margin-bottom:16px">Badges</h2>
      <div class="badge-grid">
      ${x.badges.map(b => `
        <div class="badge-card ${b.earned ? "earned" : "locked"}" title="${esc(b.description)}">
          <div class="badge-medal">${icon(b.earned ? "trophy" : "target", 30)}</div>
          <strong>${esc(b.name)}</strong>
          <div class="muted small">${esc(b.description)}</div>
        </div>`).join("")}
      </div>
      ${x.rating_history.length ? `<h3 style="margin-top:18px">Rating history</h3>
        ${x.rating_history.map(r => `<div class="muted small">
          ${esc(r.title || "Contest")}: ${r.old_rating} → <strong>${r.new_rating}</strong>
          · ${fmtDate(r.created_at)}</div>`).join("")}` : ""}
    </section>
  </div>`;
}

async function viewLeaderboard() {
  appEl.className = "app";
  loading("Loading leaderboard…");
  let board = [];
  try { ({ leaderboard: board } = await api("/api/leaderboard?limit=100")); }
  catch (e) { toast(e.message, true); }
  appEl.innerHTML = `
  <div class="section-head"><div><h1>Leaderboard</h1>
    <p>Ranked by distinct problems solved, then accepted submissions.</p></div></div>
  <section class="card" style="padding:6px 10px">
    ${board.length ? `<table class="data"><thead><tr><th>Rank</th><th>Solver</th>
      <th>Solved</th><th>Accepted</th><th>Submissions</th><th>Last active</th></tr></thead>
      <tbody>${board.map(e => `<tr ${state.user && e.username === state.user.username
          ? 'style="background:rgba(52,211,153,.07)"' : ""}>
        <td class="rank-medal">${e.rank <= 3 ? "#" + e.rank : "#" + e.rank}</td>
        <td><strong>${esc(e.display_name)}</strong>
            <span style="color:var(--faint)">@${esc(e.username)}</span></td>
        <td><strong>${e.solved}</strong></td><td>${e.accepted}</td>
        <td>${e.submissions}</td>
        <td style="color:var(--muted)">${fmtDate(e.last_active)}</td></tr>`).join("")}
      </tbody></table>`
    : '<p class="empty-state">No solvers yet.</p>'}
  </section>`;
}

/* ---------------- admin ---------------- */
function adminShell(active, inner) {
  const links = [["dashboard", "#/admin", "Dashboard"],
                 ["problems", "#/admin/problems", "Problems"],
                 ["new", "#/admin/problems/new", "＋ New problem"],
                 ["import", "#/admin/import", "Import PDF"],
                 ["contests", "#/admin/contests", "Contests"],
                 ["analytics", "#/admin/analytics", "Analytics"],
                 ["users", "#/admin/users", "Users"]];
  return `
  <div class="section-head"><div><h1>Admin Studio</h1>
    <p>Create problems, manage test cases, import from PDF, watch the arena.</p></div></div>
  <nav class="admin-nav">${links.map(([key, href, label]) =>
    `<a href="${href}" class="${key === active ? "active" : ""}">${label}</a>`).join("")}</nav>
  ${inner}`;
}
function guardAdmin() {
  if (!state.user) { requireLogin(location.hash); return false; }
  if (state.user.role !== "admin") {
    appEl.innerHTML = `<div class="form-error">Admin access required.
      Log in with an admin account to open the studio.</div>
      <a class="btn" href="#/problems">← Back to problems</a>`;
    return false;
  }
  return true;
}
function submissionsTable(submissions, showUser = true) {
  if (!submissions.length) return '<p class="empty-state">No submissions yet.</p>';
  return `<table class="data"><thead><tr>${showUser ? "<th>User</th>" : ""}
    <th>Problem</th><th>Verdict</th><th>Language</th><th>Tests</th>
    <th>Runtime</th><th>When</th></tr></thead><tbody>
    ${submissions.map(s => `<tr>
      ${showUser ? `<td>${esc(s.username || "(API)")}</td>` : ""}
      <td><a href="#/problem/${esc(s.problem_slug)}" style="color:var(--text);font-weight:650">${esc(s.problem_title)}</a></td>
      <td class="${verdictClass(s.verdict)}">${esc(s.verdict)}</td>
      <td>${esc(LANG_LABELS[s.language] || s.language)}</td>
      <td>${s.passed}/${s.total}</td><td>${s.runtime_ms} ms</td>
      <td style="color:var(--muted)">${fmtDate(s.created_at)}</td></tr>`).join("")}
    </tbody></table>`;
}

async function viewAdminDashboard() {
  appEl.className = "app";
  if (!guardAdmin()) return;
  loading("Loading dashboard…");
  let s;
  try { s = await api("/api/admin/stats"); }
  catch (e) { appEl.innerHTML = `<div class="form-error">${esc(e.message)}</div>`; return; }
  appEl.innerHTML = adminShell("dashboard", `
  <div class="stat-grid">
    <div class="stat-card"><div class="num">${s.problems_total}</div>
      <div class="label">Problems (${s.problems_published} published)</div></div>
    <div class="stat-card"><div class="num">${s.test_cases_total}</div>
      <div class="label">Test cases in the bank</div></div>
    <div class="stat-card"><div class="num">${s.students_total}</div>
      <div class="label">Registered students</div></div>
    <div class="stat-card"><div class="num">${s.acceptance_rate === null ? "—" : s.acceptance_rate + "%"}</div>
      <div class="label">Acceptance (${s.accepted_total}/${s.submissions_total} submissions)</div></div>
  </div>
  <div class="grid-2">
    <section class="card"><h2 style="margin-bottom:14px">Verdict breakdown</h2>
      ${s.by_verdict.length ? s.by_verdict.map(v => `
        <div style="display:flex;justify-content:space-between;padding:9px 0;border-bottom:1px solid var(--border-soft)">
          <span class="${verdictClass(v.verdict)}">${esc(v.verdict)}</span>
          <strong>${v.count}</strong></div>`).join("")
      : '<p class="empty-state">No submissions yet.</p>'}
      <div style="margin-top:18px;display:flex;gap:10px;flex-wrap:wrap">
        <a class="btn btn-primary btn-sm" href="#/admin/problems/new">＋ Create problem</a>
        <a class="btn btn-sm" href="#/admin/import">Import from PDF</a>
      </div>
    </section>
    <section class="card"><h2 style="margin-bottom:14px">Recent submissions</h2>
      ${submissionsTable(s.recent_submissions)}</section>
  </div>`);
}

async function viewAdminProblems() {
  appEl.className = "app";
  if (!guardAdmin()) return;
  loading("Loading problems…");
  let problems = [];
  try { ({ problems } = await api("/api/admin/problems")); }
  catch (e) { appEl.innerHTML = `<div class="form-error">${esc(e.message)}</div>`; return; }
  appEl.innerHTML = adminShell("problems", `
  <section class="card" style="padding:6px 10px">
    <table class="data"><thead><tr><th>Title</th><th>Difficulty</th><th>Tests</th>
      <th>Status</th><th>Acceptance</th><th style="text-align:right">Actions</th></tr></thead>
    <tbody>${problems.map(p => `<tr>
      <td><a href="#/problem/${esc(p.slug)}" style="color:var(--text);font-weight:650">${esc(p.title)}</a>
          <div style="color:var(--faint);font-size:12.5px">${esc(p.slug)}</div></td>
      <td>${badge(p.difficulty)}</td>
      <td>${p.visible_test_count} visible · ${p.hidden_test_count} hidden</td>
      <td>${p.is_published ? '<span class="badge badge-live">Published</span>'
                            : '<span class="badge badge-draft">Draft</span>'}</td>
      <td>${p.acceptance_rate === null ? "—" : p.acceptance_rate + "%"} (${p.submissions})</td>
      <td style="text-align:right;white-space:nowrap">
        <button class="btn btn-sm" data-publish="${p.id}" data-state="${p.is_published}">
          ${p.is_published ? "Unpublish" : "Publish"}</button>
        <a class="btn btn-sm" href="#/admin/problems/edit/${p.id}">Edit</a>
        <button class="btn btn-sm btn-danger" data-delete="${p.id}"
          data-title="${esc(p.title)}">Delete</button>
      </td></tr>`).join("")}</tbody></table>
    ${problems.length ? "" : '<p class="empty-state">No problems yet. Create one or import a PDF.</p>'}
  </section>`);
  $$("[data-publish]").forEach(btn => btn.onclick = async () => {
    const publish = btn.dataset.state !== "true";
    try {
      await api(`/api/admin/problems/${btn.dataset.publish}/publish`,
        { method: "POST", body: JSON.stringify({ is_published: publish }) });
      toast(publish ? "Problem published — students can see it now."
                    : "Problem moved to draft.");
      viewAdminProblems();
    } catch (e) { toast(e.message, true); }
  });
  $$("[data-delete]").forEach(btn => btn.onclick = async () => {
    if (!confirm(`Delete "${btn.dataset.title}" and all its test cases and submissions?`)) return;
    try {
      await api(`/api/admin/problems/${btn.dataset.delete}`, { method: "DELETE" });
      toast("Problem deleted.");
      viewAdminProblems();
    } catch (e) { toast(e.message, true); }
  });
}

async function viewAdminUsers() {
  appEl.className = "app";
  if (!guardAdmin()) return;
  loading("Loading users…");
  let users = [];
  try { ({ users } = await api("/api/admin/users")); }
  catch (e) { appEl.innerHTML = `<div class="form-error">${esc(e.message)}</div>`; return; }
  appEl.innerHTML = adminShell("users", `
  <section class="card" style="padding:6px 10px">
    <table class="data"><thead><tr><th>User</th><th>Email</th><th>Role</th>
      <th>Solved</th><th>Submissions</th><th>Joined</th></tr></thead>
    <tbody>${users.map(u => `<tr>
      <td><strong>${esc(u.display_name)}</strong> <span style="color:var(--faint)">@${esc(u.username)}</span></td>
      <td>${esc(u.email)}</td>
      <td>${u.role === "admin" ? '<span class="role-badge">Admin</span>' : "Student"}</td>
      <td>${u.solved}</td><td>${u.submissions}</td>
      <td style="color:var(--muted)">${fmtDate(u.created_at)}</td></tr>`).join("")}
    </tbody></table></section>`);
}

/* ---------- admin problem editor (create / edit / import-fix) ---------- */
function testCaseCard(tc, index) {
  return `<div class="testcase-card" data-tc>
    <div class="tc-head"><strong>Test case ${index + 1}</strong>
      <span class="badge ${tc.is_visible ? "badge-visible" : "badge-hidden"}" data-tc-badge>
        ${tc.is_visible ? "Visible to students" : "Hidden"}</span>
      <label class="switch"><input type="checkbox" data-tc-visible
        ${tc.is_visible ? "checked" : ""}> Visible</label>
      <button type="button" class="btn btn-sm btn-danger" data-tc-remove>Remove</button>
    </div>
    <div class="grid-2">
      <div class="field" style="margin:0"><label>Input (stdin)</label>
        <textarea class="input" data-tc-input rows="3" spellcheck="false">${esc(tc.input)}</textarea></div>
      <div class="field" style="margin:0"><label>Expected output</label>
        <textarea class="input" data-tc-output rows="3" spellcheck="false">${esc(tc.output)}</textarea></div>
    </div></div>`;
}
function exampleCard(ex, index) {
  return `<div class="testcase-card" data-ex>
    <div class="tc-head"><strong>Example ${index + 1}</strong>
      <button type="button" class="btn btn-sm btn-danger" data-ex-remove>Remove</button></div>
    <div class="grid-2">
      <div class="field"><label>Input</label>
        <textarea class="input" data-ex-input rows="2" spellcheck="false">${esc(ex.input)}</textarea></div>
      <div class="field"><label>Output</label>
        <textarea class="input" data-ex-output rows="2" spellcheck="false">${esc(ex.output)}</textarea></div>
    </div>
    <div class="field" style="margin:0"><label>Explanation (optional)</label>
      <input class="input" data-ex-explanation value="${esc(ex.explanation || "")}"></div>
  </div>`;
}
function wireDynamicCards(root) {
  const refresh = () => {
    $$("[data-tc]", root).forEach((card, i) => {
      card.querySelector(".tc-head strong").textContent = `Test case ${i + 1}`;
      const visible = card.querySelector("[data-tc-visible]").checked;
      const badgeEl = card.querySelector("[data-tc-badge]");
      badgeEl.className = "badge " + (visible ? "badge-visible" : "badge-hidden");
      badgeEl.textContent = visible ? "Visible to students" : "Hidden";
    });
    $$("[data-ex]", root).forEach((card, i) =>
      card.querySelector(".tc-head strong").textContent = `Example ${i + 1}`);
  };
  root.addEventListener("click", ev => {
    const tcRemove = ev.target.closest("[data-tc-remove]");
    const exRemove = ev.target.closest("[data-ex-remove]");
    if (tcRemove) { tcRemove.closest("[data-tc]").remove(); refresh(); }
    if (exRemove) { exRemove.closest("[data-ex]").remove(); refresh(); }
  });
  root.addEventListener("change", ev => {
    if (ev.target.matches("[data-tc-visible]")) refresh();
  });
  refresh();
  return refresh;
}
function collectProblemForm(root) {
  const val = sel => root.querySelector(sel)?.value.trim() ?? "";
  return {
    title: val("[name=title]"),
    slug: val("[name=slug]"),
    difficulty: val("[name=difficulty]"),
    tags: val("[name=tags]").split(",").map(t => t.trim()).filter(Boolean),
    statement: val("[name=statement]"),
    input_format: val("[name=input_format]"),
    output_format: val("[name=output_format]"),
    constraints: val("[name=constraints]").split("\n").map(c => c.trim()).filter(Boolean),
    time_limit_ms: parseInt(val("[name=time_limit_ms]") || "2000", 10),
    is_published: root.querySelector("[name=is_published]")?.checked ?? true,
    examples: $$("[data-ex]", root).map(card => ({
      input: card.querySelector("[data-ex-input]").value,
      output: card.querySelector("[data-ex-output]").value,
      explanation: card.querySelector("[data-ex-explanation]").value.trim(),
    })),
    starter_code: Object.fromEntries(Object.keys(LANG_LABELS).map(lang =>
      [lang, root.querySelector(`[name=starter_${lang}]`)?.value ?? ""])),
    test_cases: $$("[data-tc]", root).map(card => ({
      input: card.querySelector("[data-tc-input]").value,
      output: card.querySelector("[data-tc-output]").value,
      is_visible: card.querySelector("[data-tc-visible]").checked,
    })),
  };
}
function problemFormHtml(p) {
  const tests = p.test_cases?.length ? p.test_cases
    : [...(p.visible_tests || []).map(t => ({ ...t, is_visible: true })),
       ...(p.hidden_tests || []).map(t => ({ ...t, is_visible: false }))];
  const starter = p.starter_code || {};
  return `
  <form data-problem-form>
    <div class="grid-2">
      <div class="field"><label>Title *</label>
        <input class="input" name="title" required value="${esc(p.title || "")}"
               placeholder="e.g. Sum of Two Numbers"></div>
      <div class="field"><label>Slug * <span class="hint">(URL id, lowercase-hyphens)</span></label>
        <input class="input" name="slug" required value="${esc(p.slug || "")}"
               placeholder="sum-of-two"></div>
    </div>
    <div class="grid-3">
      <div class="field"><label>Difficulty</label>
        <select class="input" name="difficulty">
          ${["Easy", "Medium", "Hard"].map(d =>
            `<option ${p.difficulty === d ? "selected" : ""}>${d}</option>`).join("")}
        </select></div>
      <div class="field"><label>Tags <span class="hint">(comma separated)</span></label>
        <input class="input" name="tags" value="${esc((p.tags || []).join(", "))}"
               placeholder="Arrays, DP"></div>
      <div class="field"><label>Time limit per test (ms)</label>
        <input class="input" name="time_limit_ms" type="number" min="250" max="10000"
               step="250" value="${p.time_limit_ms || 2000}"></div>
    </div>
    <div class="field"><label>Statement * <span class="hint">(supports **bold**, \`code\`, - lists)</span></label>
      <textarea class="input prose" name="statement" rows="6" required
        placeholder="Describe the problem clearly…">${esc(p.statement || "")}</textarea></div>
    <div class="grid-2">
      <div class="field"><label>Input format</label>
        <textarea class="input prose" name="input_format" rows="3">${esc(p.input_format || "")}</textarea></div>
      <div class="field"><label>Output format</label>
        <textarea class="input prose" name="output_format" rows="3">${esc(p.output_format || "")}</textarea></div>
    </div>
    <div class="field"><label>Constraints <span class="hint">(one per line)</span></label>
      <textarea class="input" name="constraints" rows="3"
        placeholder="1 &lt;= n &lt;= 100000">${esc((p.constraints || []).join("\n"))}</textarea></div>

    <h3 style="margin:22px 0 12px">Examples <span style="color:var(--faint);font-weight:600;font-size:13px">(shown in the statement)</span></h3>
    <div data-examples>${(p.examples || []).map(exampleCard).join("")}</div>
    <button type="button" class="btn btn-sm" data-add-example>＋ Add example</button>

    <h3 style="margin:26px 0 6px">Test cases *</h3>
    <p style="color:var(--muted);margin:0 0 14px">Visible tests are shown to students
       and used by <strong>Run</strong>. Hidden tests only judge <strong>Submit</strong>
       and never leave the server. Aim for 4–5+ tests with a mix of both.</p>
    <div data-testcases>${tests.map(testCaseCard).join("")}</div>
    <div style="display:flex;gap:10px;flex-wrap:wrap">
      <button type="button" class="btn btn-sm" data-add-visible>＋ Add visible test</button>
      <button type="button" class="btn btn-sm" data-add-hidden>＋ Add hidden test</button>
    </div>

    <h3 style="margin:26px 0 12px">Starter code <span style="color:var(--faint);font-weight:600;font-size:13px">(blank = platform default)</span></h3>
    <div class="grid-2">
      ${Object.keys(LANG_LABELS).map(lang => `
      <div class="field"><label>${LANG_LABELS[lang]}</label>
        <textarea class="input" name="starter_${lang}" rows="5" spellcheck="false"
          placeholder="Default starter will be used">${esc(starter[lang] || "")}</textarea></div>`).join("")}
    </div>
    <label class="switch" style="margin:8px 0 4px">
      <input type="checkbox" name="is_published" ${p.is_published === false ? "" : "checked"}>
      Published <span style="color:var(--faint);font-weight:500">(students can see and solve it)</span>
    </label>
  </form>`;
}
function wireProblemForm(root) {
  const refresh = wireDynamicCards(root);
  root.querySelector("[data-add-example]").onclick = () => {
    root.querySelector("[data-examples]").insertAdjacentHTML("beforeend",
      exampleCard({ input: "", output: "", explanation: "" },
                  $$("[data-ex]", root).length));
    refresh();
  };
  const addTest = visible => () => {
    root.querySelector("[data-testcases]").insertAdjacentHTML("beforeend",
      testCaseCard({ input: "", output: "", is_visible: visible },
                   $$("[data-tc]", root).length));
    refresh();
  };
  root.querySelector("[data-add-visible]").onclick = addTest(true);
  root.querySelector("[data-add-hidden]").onclick = addTest(false);
  const titleInput = root.querySelector("[name=title]");
  const slugInput = root.querySelector("[name=slug]");
  titleInput?.addEventListener("input", () => {
    if (!slugInput.dataset.touched) {
      slugInput.value = titleInput.value.toLowerCase()
        .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    }
  });
  slugInput?.addEventListener("input", () => slugInput.dataset.touched = "1");
}

async function viewAdminProblemForm(problemId) {
  appEl.className = "app";
  if (!guardAdmin()) return;
  const isNew = !problemId;
  let problem = {
    title: "", slug: "", difficulty: "Easy", tags: [], statement: "",
    input_format: "", output_format: "", constraints: [],
    examples: [{ input: "", output: "", explanation: "" }],
    starter_code: {}, time_limit_ms: 2000, is_published: true,
    test_cases: [
      { input: "", output: "", is_visible: true },
      { input: "", output: "", is_visible: true },
      { input: "", output: "", is_visible: false },
      { input: "", output: "", is_visible: false },
      { input: "", output: "", is_visible: false },
    ],
  };
  if (!isNew) {
    loading("Loading problem…");
    try { ({ problem } = await api(`/api/admin/problems/${problemId}`)); }
    catch (e) { appEl.innerHTML = `<div class="form-error">${esc(e.message)}</div>`; return; }
  }
  appEl.innerHTML = adminShell(isNew ? "new" : "problems", `
  <section class="card">
    <h2 style="margin-bottom:4px">${isNew ? "Create a problem" : "Edit: " + esc(problem.title)}</h2>
    <p style="color:var(--muted);margin:0 0 20px">Students see the statement, examples
       and visible tests. Hidden tests judge submissions silently.</p>
    <div id="formError"></div>
    ${problemFormHtml(problem)}
    <div style="display:flex;gap:11px;margin-top:22px;flex-wrap:wrap">
      <button class="btn btn-primary" id="saveProblem">
        ${isNew ? "Create problem" : "Save changes"}</button>
      <a class="btn" href="#/admin/problems">Cancel</a>
    </div>
  </section>`);
  wireProblemForm(appEl);
  $("#saveProblem").onclick = async () => {
    const payload = collectProblemForm(appEl);
    const btn = $("#saveProblem");
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span> Saving…';
    try {
      const { problem: saved } = await api(
        isNew ? "/api/admin/problems" : `/api/admin/problems/${problemId}`,
        { method: isNew ? "POST" : "PUT", body: JSON.stringify(payload) });
      toast(`"${saved.title}" ${isNew ? "created" : "updated"} — ` +
            `${saved.test_count} test cases (${saved.visible_test_count} visible, ` +
            `${saved.hidden_test_count} hidden).`);
      location.hash = "#/admin/problems";
    } catch (e) {
      $("#formError").innerHTML = `<div class="form-error">${esc(e.message)}</div>`;
      window.scrollTo({ top: 0, behavior: "smooth" });
      btn.disabled = false;
      btn.textContent = isNew ? "Create problem" : "Save changes";
    }
  };
}

/* ---------- admin PDF import ---------- */
async function viewAdminImport() {
  appEl.className = "app";
  if (!guardAdmin()) return;
  loading("Loading import studio…");
  let template = "";
  try { ({ template } = await api("/api/admin/import/template")); }
  catch (e) { toast(e.message, true); }
  appEl.innerHTML = adminShell("import", `
  <div class="grid-2" style="align-items:start">
    <section class="card">
      <h2 style="margin-bottom:6px">Import problems from PDF</h2>
      <p style="color:var(--muted);margin:0 0 18px">Upload a PDF in the CodeArena
        template format — many problems in one file, each test case marked
        <strong>Visibility: visible</strong> or <strong>hidden</strong>.
        You will review and fix everything in a preview before anything is created.</p>
      <div class="dropzone" id="dropzone" tabindex="0" role="button"
           aria-label="Upload PDF">
        <span class="dz-icon">PDF</span>
        <strong>Drop your PDF here</strong> or click to choose<br>
        <span style="color:var(--faint);font-size:13px">Text-based PDF · max 10 MB · admin only</span>
        <input type="file" id="pdfFile" accept="application/pdf,.pdf" hidden>
      </div>
      <div id="importStatus" style="margin-top:16px"></div>
      <div style="display:flex;gap:10px;margin-top:18px;flex-wrap:wrap">
        <a class="btn btn-primary btn-sm" href="/api/admin/import/template.pdf">
          Download sample template PDF</a>
        <span style="color:var(--muted);font-size:13.5px;align-self:center">
          Demo: download it, upload it back, watch 2 problems appear.</span>
      </div>
    </section>
    <section class="card">
      <h2 style="margin-bottom:6px">Template format</h2>
      <p style="color:var(--muted);margin:0 0 14px">Markers are case-insensitive.
        Repeat the block for every problem.</p>
      <pre class="template-pre">${esc(template)}</pre>
    </section>
  </div>
  <div id="importPreview" style="margin-top:22px"></div>`);

  const dropzone = $("#dropzone");
  const fileInput = $("#pdfFile");
  dropzone.onclick = () => fileInput.click();
  dropzone.onkeydown = e => { if (e.key === "Enter") fileInput.click(); };
  ["dragover", "dragenter"].forEach(ev => dropzone.addEventListener(ev, e => {
    e.preventDefault(); dropzone.classList.add("drag");
  }));
  ["dragleave", "drop"].forEach(ev => dropzone.addEventListener(ev, e => {
    e.preventDefault(); dropzone.classList.remove("drag");
  }));
  dropzone.addEventListener("drop", e => {
    const file = e.dataTransfer.files[0];
    if (file) uploadPdf(file);
  });
  fileInput.onchange = () => { if (fileInput.files[0]) uploadPdf(fileInput.files[0]); };

  async function uploadPdf(file) {
    const status = $("#importStatus");
    status.innerHTML = `<p style="color:var(--muted)"><span class="spinner"></span>
      Parsing <strong>${esc(file.name)}</strong>…</p>`;
    $("#importPreview").innerHTML = "";
    const form = new FormData();
    form.append("file", file);
    try {
      const res = await fetch("/api/admin/import/pdf", {
        method: "POST", body: form, credentials: "same-origin" });
      const body = await res.json().catch(() => null);
      if (!res.ok) throw new Error(body?.detail || `Upload failed (${res.status})`);
      status.innerHTML = "";
      renderImportPreview(body);
    } catch (e) {
      status.innerHTML = `<div class="form-error">${esc(e.message)}</div>`;
    }
  }

  function renderImportPreview(result) {
    const box = $("#importPreview");
    const problems = result.problems || [];
    if (!problems.length) {
      box.innerHTML = `<div class="form-error">${esc((result.errors || []).join(" ")
        || "No problems could be parsed from that PDF.")}</div>`;
      return;
    }
    box.innerHTML = `
    <section class="card">
      <h2 style="margin-bottom:6px">Preview — review before importing</h2>
      <p style="color:var(--muted);margin:0 0 16px">
        Parsed <strong>${problems.length}</strong> problem(s) from
        <strong>${esc(result.filename || "PDF")}</strong>.
        Edit anything below, then confirm. Nothing exists in the arena yet.</p>
      ${(result.warnings || []).map(w =>
        `<div class="warning-box">⚠ ${esc(w)}</div>`).join("")}
      <div id="previewProblems">
      ${problems.map((p, i) => `
        <div class="import-problem ${p._errors?.length ? "has-errors" : ""}" data-import-problem>
          <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:6px">
            <strong style="font-size:16px">${i + 1}. ${esc(p.title || "(untitled)")}</strong>
            ${badge(p.difficulty)}
            <span class="badge badge-visible">Visible · ${p.test_cases.filter(t => t.is_visible).length} visible</span>
            <span class="badge badge-hidden">Hidden · ${p.test_cases.filter(t => !t.is_visible).length} hidden</span>
            <label class="switch" style="margin-left:auto">
              <input type="checkbox" data-import-include checked> Include</label>
          </div>
          ${p._errors?.length
            ? `<ul class="error-list">${p._errors.map(e => `<li>${esc(e)}</li>`).join("")}</ul>`
            : '<p style="color:var(--accent);font-weight:650;margin:4px 0">✓ Parsed cleanly</p>'}
          <details ${p._errors?.length ? "open" : ""}>
            <summary style="cursor:pointer;font-weight:700;color:var(--muted);padding:8px 0">
              Review / edit this problem</summary>
            ${problemFormHtml({ ...p, is_published: false })}
          </details>
        </div>`).join("")}
      </div>
      <div id="confirmError"></div>
      <div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-top:18px">
        <label class="switch"><input type="checkbox" id="importPublish">
          Publish immediately <span style="color:var(--faint);font-weight:500">
          (unchecked = save as drafts)</span></label>
        <button class="btn btn-primary" id="confirmImport" style="margin-left:auto">
          Confirm import</button>
      </div>
    </section>`;
    $$("[data-import-problem]", box).forEach(card => wireProblemForm(card));
    $("#confirmImport").onclick = async () => {
      const selected = $$("[data-import-problem]", box)
        .filter(card => card.querySelector("[data-import-include]").checked)
        .map(card => collectProblemForm(card));
      if (!selected.length) { toast("Select at least one problem.", true); return; }
      const btn = $("#confirmImport");
      btn.disabled = true;
      btn.innerHTML = '<span class="spinner"></span> Importing…';
      try {
        const res = await api("/api/admin/import/confirm", {
          method: "POST",
          body: JSON.stringify({ problems: selected,
                                 publish: $("#importPublish").checked }) });
        toast(`Imported ${res.created_count} problem(s)` +
              (res.skipped_count ? `, skipped ${res.skipped_count} (slug exists)` : "") + ".");
        location.hash = "#/admin/problems";
      } catch (e) {
        $("#confirmError").innerHTML = `<div class="form-error">${esc(e.message)}</div>`;
        btn.disabled = false;
        btn.textContent = "Confirm import";
      }
    };
    box.scrollIntoView({ behavior: "smooth" });
  }
}


/* ---------------- v4: contests, study plans, discussion, profile+ ---------------- */

function fmtCountdown(ms) {
  if (ms <= 0) return "00:00:00";
  const s = Math.floor(ms / 1000);
  const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600),
        m = Math.floor(s % 3600 / 60), sec = s % 60;
  const pad = n => String(n).padStart(2, "0");
  return (d ? d + "d " : "") + pad(h) + ":" + pad(m) + ":" + pad(sec);
}
function utcMs(iso) { return new Date(iso.replace(" ", "T") + "Z").getTime(); }
function contestStatusBadge(c) {
  const map = { running: ["badge-visible", "LIVE"], upcoming: ["badge-tag", "Upcoming"],
                ended: ["badge-hidden", "Ended"] };
  const [cls, label] = map[c.status] || ["badge-tag", c.status];
  return `<span class="badge ${cls}">${label}</span>`;
}

async function viewContests() {
  appEl.className = "app";
  loading("Loading contests…");
  let contests = [];
  try { ({ contests } = await api("/api/contests")); }
  catch (e) { appEl.innerHTML = `<div class="form-error">${esc(e.message)}</div>`; return; }
  appEl.innerHTML = `
  <div class="section-head"><div><h1>Contests</h1>
    <p>Timed rounds with penalty scoring, live leaderboard, rating and the always-on Integrity Engine.
       Server clock decides — submissions after the end are rejected.</p></div>
    ${state.user?.role === "admin"
      ? '<a class="btn btn-primary" href="#/admin/contests">Create contest</a>' : ""}</div>
  <div class="grid-2">
  ${contests.map(c => `
    <section class="card contest-card">
      <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
        <h2 style="font-size:20px">${esc(c.title)}</h2>${contestStatusBadge(c)}
        ${c.joined ? '<span class="badge badge-visible">Joined</span>' : ""}
        <span class="badge badge-tag">Integrity Engine</span>
      </div>
      <p class="muted">${esc(c.description)}</p>
      <div class="contest-meta">
        <span>${c.problems.length} problems</span>
        <span>${c.duration_minutes} minutes</span>
        <span>+${c.penalty_minutes} min penalty / wrong submission</span>
        ${c.freeze_minutes ? `<span>board freezes last ${c.freeze_minutes} min</span>` : ""}
        <span>${c.participants} participants</span>
      </div>
      <div class="contest-when muted small">
        ${fmtDate(c.starts_at)} → ${fmtDate(c.ends_at)}
        ${c.status !== "ended"
          ? `· <span data-countdown="${c.status === "upcoming" ? c.starts_at : c.ends_at}">
               ${c.status === "upcoming" ? "starts in" : "ends in"} …</span>` : ""}
      </div>
      <a class="btn btn-primary btn-sm" href="#/contest/${c.id}">
        ${c.status === "ended" ? "View results" : c.joined ? "Enter contest" : "View contest"}</a>
    </section>`).join("") || '<p class="empty-state">No contests yet.</p>'}
  </div>`;
  const tick = () => $$("[data-countdown]").forEach(el => {
    const target = utcMs(el.dataset.countdown);
    el.textContent = el.textContent.replace(/…|[\dd: ]+$/,
      " " + fmtCountdown(target - Date.now()));
  });
  tick();
  const timer = setInterval(() => {
    if (!document.body.contains(appEl) || !location.hash.startsWith("#/contests")) {
      clearInterval(timer); return;
    }
    tick();
  }, 1000);
}

function contestBoardHtml(board, contest) {
  if (!board.length) return '<p class="empty-state">No participants yet. Be the first to join.</p>';
  const slugs = contest.problems.map(p => p.slug);
  return `<table class="data contest-board"><thead><tr>
    <th>Rank</th><th>Participant</th><th>Score</th><th>Penalty</th><th>Solved</th>
    ${contest.problems.map((p, i) => `<th title="${esc(p.title)}">${String.fromCharCode(65 + i)}
      <span class="muted small">${p.points}</span></th>`).join("")}
    </tr></thead><tbody>
    ${board.map(e => `<tr ${state.user && e.username === state.user.username
        ? 'style="background:rgba(52,211,153,.07)"' : ""}>
      <td class="rank-medal">#${e.rank}</td>
      <td><strong>${esc(e.display_name)}</strong>
          <span style="color:var(--faint)">@${esc(e.username)}</span>
          <div class="muted small">rating ${e.rating}</div></td>
      <td><strong>${e.score}</strong></td><td>${e.penalty} min</td>
      <td>${e.solved}/${slugs.length}</td>
      ${slugs.map(slug => {
        const p = e.problems[slug] || {};
        const cls = p.status === "solved" ? "cell-solved"
          : p.status === "attempted" ? "cell-attempted" : "cell-none";
        const label = p.status === "solved"
          ? `+${p.points}<div class="small">${p.solve_minutes} min${p.wrong_before_solve ? ` · ${p.wrong_before_solve} wrong` : ""}</div>`
          : p.attempts ? `${p.attempts} attempt${p.attempts > 1 ? "s" : ""}` : "—";
        return `<td class="${cls}">${label}</td>`;
      }).join("")}
    </tr>`).join("")}
  </tbody></table>`;
}

async function viewContest(id) {
  appEl.className = "app";
  loading("Loading contest…");
  let contest, boardData;
  try {
    [{ contest }, boardData] = await Promise.all([
      api(`/api/contests/${id}`), api(`/api/contests/${id}/leaderboard`)]);
  } catch (e) { appEl.innerHTML = `<div class="form-error">${esc(e.message)}</div>`; return; }
  const board = boardData.leaderboard;
  appEl.innerHTML = `
  <a href="#/contests" class="back-link">← All contests</a>
  <div class="section-head" style="margin-top:10px"><div>
    <h1>${esc(contest.title)} ${contestStatusBadge(contest)}</h1>
    <p>${esc(contest.description)}</p></div>
    <div class="contest-clock card">
      <div class="muted small">${contest.status === "upcoming" ? "Starts in"
        : contest.status === "running" ? "Time remaining" : "Contest ended"}</div>
      <div class="clock-num" id="contestClock">--:--:--</div>
      <div class="muted small">${fmtDate(contest.starts_at)} → ${fmtDate(contest.ends_at)}</div>
    </div></div>
  <div id="proctorSlot"></div>
  ${boardData.frozen ? '<div class="warning-box">Leaderboard is frozen for the final stretch. Final results appear when the contest ends.</div>' : ""}
  <div class="grid-2 contest-layout">
    <section class="card">
      <h2 style="margin-bottom:12px">Problems</h2>
      ${contest.problems.map((p, i) => `
        <div class="contest-problem">
          <span class="prob-letter">${String.fromCharCode(65 + i)}</span>
          <div style="flex:1">
            ${contest.status === "upcoming" && state.user?.role !== "admin"
              ? `<strong>${esc(p.title)}</strong>`
              : `<a href="#/problem/${esc(p.slug)}" style="color:var(--text);font-weight:650">${esc(p.title)}</a>`}
            <div class="muted small">${p.points} points</div>
          </div>${badge(p.difficulty)}
        </div>`).join("")}
      <div style="margin-top:16px;display:flex;gap:10px;flex-wrap:wrap">
        ${!contest.joined && contest.status !== "ended"
          ? '<button class="btn btn-primary" id="joinContestBtn">Join contest</button>' : ""}
        ${contest.joined && contest.status === "running"
          ? '<span class="badge badge-visible">You are in — open a problem and submit from the contest box below.</span>' : ""}
      </div>
      ${contest.joined && contest.status === "running" ? `
      <div class="contest-submit" id="contestSubmitBox" style="display:none">
        <h3>Contest submission</h3>
        <p class="muted small">Pick a problem, paste your code (language auto-detected),
          submit. Score and penalty update live on the leaderboard.</p>
        <label class="field"><span>Problem</span>
          <select class="input" id="csProblem">
            ${contest.problems.map((p, i) =>
              `<option value="${esc(p.slug)}">${String.fromCharCode(65 + i)} · ${esc(p.title)} (${p.points} pts)</option>`).join("")}
          </select></label>
        <label class="field"><span>Code</span>
          <textarea class="input code-input" id="csCode" rows="12" spellcheck="false"
            placeholder="Paste your solution here…"></textarea></label>
        <button class="btn btn-submit" id="csSubmit">Submit to contest</button>
        <div id="csResult" style="margin-top:12px"></div>
      </div>` : ""}
    </section>
    <section class="card" style="padding:14px 16px">
      <h2 style="margin-bottom:6px">${contest.status === "ended" ? "Final results" : "Live leaderboard"}</h2>
      <p class="muted small">Score first; penalty = solve minute + ${contest.penalty_minutes} per wrong submission before the solve.</p>
      <div id="contestBoard">${contestBoardHtml(board, contest)}</div>
    </section>
  </div>`;
  proctorInit(contest);
  const clockEl = $("#contestClock");
  const target = contest.status === "upcoming" ? utcMs(contest.starts_at)
    : utcMs(contest.ends_at);
  const tickClock = () => {
    if (!document.body.contains(clockEl)) return;
    clockEl.textContent = contest.status === "ended" ? "00:00:00"
      : fmtCountdown(target - Date.now());
  };
  tickClock();
  const timer = setInterval(() => {
    if (!location.hash.startsWith("#/contest/")) { clearInterval(timer); return; }
    tickClock();
  }, 1000);
  const joinBtn = $("#joinContestBtn");
  if (joinBtn) joinBtn.onclick = async () => {
    if (!requireLogin(location.hash)) return;
    try {
      await api(`/api/contests/${id}/join`, { method: "POST" });
      toast("Joined. Good luck in the arena.");
      route();
    } catch (e) { toast(e.message, true); }
  };
  const submitBtn = $("#csSubmit");
  if (submitBtn) submitBtn.onclick = async () => {
    const code = $("#csCode").value;
    if (!code.trim()) { toast("Paste your code first.", true); return; }
    submitBtn.disabled = true;
    submitBtn.innerHTML = '<span class="spinner"></span> Judging…';
    try {
      const res = await api(`/api/contests/${id}/submit`, {
        method: "POST",
        body: JSON.stringify({ problem_slug: $("#csProblem").value,
                               language: "auto", code }) });
      $("#csResult").innerHTML = `
        <div class="result-summary">
          <span class="big ${verdictClass(res.verdict)}">
            ${res.verdict === "Accepted" ? "✓" : "✗"} ${esc(res.verdict)}</span>
          <span class="muted">${res.runtime_ms} ms</span>
          ${res.percentile ? `<span class="badge badge-visible">beats ${res.percentile.beats_percent}%</span>` : ""}
        </div>${errorsHtml(res.errors)}`;
      wireErrorJumps($("#csResult"));
      $("#contestBoard").innerHTML = contestBoardHtml(res.leaderboard, contest);
      toast(res.verdict === "Accepted" ? "Accepted — score updated." : res.verdict,
            res.verdict !== "Accepted");
    } catch (e) {
      $("#csResult").innerHTML = `<div class="form-error">${esc(e.message)}</div>`;
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Submit to contest";
    }
  };
}

async function viewStudyPlans() {
  appEl.className = "app";
  loading("Loading study plans…");
  let plans = [];
  try { ({ study_plans: plans } = await api("/api/study-plans")); }
  catch (e) { appEl.innerHTML = `<div class="form-error">${esc(e.message)}</div>`; return; }
  appEl.innerHTML = `
  <div class="section-head"><div><h1>Study Plans</h1>
    <p>Curated tracks with progress tracked from your Accepted submissions.</p></div></div>
  ${plans.map(plan => `
  <section class="card" style="margin-bottom:18px">
    <div style="display:flex;gap:14px;align-items:baseline;flex-wrap:wrap">
      <h2>${esc(plan.title)}</h2>
      <span class="badge badge-tag">${plan.days} days</span>
      <span class="muted">${plan.solved}/${plan.total} solved</span>
    </div>
    <p class="muted">${esc(plan.description)}</p>
    <div class="progress-track"><div class="progress-fill"
      style="width:${plan.total ? Math.round(plan.solved * 100 / plan.total) : 0}%;background:var(--accent)"></div></div>
    <div class="plan-items">
      ${plan.items.map(item => `
        <a class="plan-item ${item.solved ? "done" : ""}" href="#/problem/${esc(item.slug)}">
          <span class="plan-day">Day ${item.day}</span>
          <span class="plan-title">${item.solved ? "✓ " : ""}${esc(item.title)}</span>
          ${badge(item.difficulty)}
        </a>`).join("")}
    </div>
  </section>`).join("") || '<p class="empty-state">No study plans yet.</p>'}`;
}

/* ---- problem pane tabs: hints / editorial / discussion ---- */

async function loadHints(slug, box) {
  if (!state.user) {
    box.innerHTML = `<p class="empty-state">Log in to unlock hints.<br><br>
      <a class="btn btn-primary btn-sm" href="#/login">Log in</a></p>`;
    return;
  }
  try {
    const { hints } = await api(`/api/problems/${encodeURIComponent(slug)}/hints`);
    if (!hints.length) {
      box.innerHTML = '<p class="empty-state">No hints for this problem yet.</p>';
      return;
    }
    box.innerHTML = `<h3>Hints</h3><p class="muted small">Unlock one at a time.
      Trying first is where the learning is.</p>` + hints.map((h, i) => `
      <div class="hint-card">
        <strong>Hint ${i + 1}</strong>
        ${h.unlocked ? `<p>${esc(h.text)}</p>`
          : `<button class="btn btn-ghost btn-sm" data-unlock-hint="${h.id}">Unlock hint ${i + 1}</button>`}
      </div>`).join("");
    $$("[data-unlock-hint]", box).forEach(btn => btn.onclick = async () => {
      try {
        await api(`/api/problems/${encodeURIComponent(slug)}/hints/${btn.dataset.unlockHint}/unlock`,
                  { method: "POST" });
        loadHints(slug, box);
      } catch (e) { toast(e.message, true); }
    });
  } catch (e) { box.innerHTML = `<div class="form-error">${esc(e.message)}</div>`; }
}

async function loadEditorial(slug, box, reveal = false) {
  if (!state.user) {
    box.innerHTML = `<p class="empty-state">Log in to read the editorial.<br><br>
      <a class="btn btn-primary btn-sm" href="#/login">Log in</a></p>`;
    return;
  }
  try {
    const data = await api(
      `/api/problems/${encodeURIComponent(slug)}/editorial${reveal ? "?reveal=true" : ""}`);
    if (!data.editorial && data.locked) {
      box.innerHTML = `<h3>Editorial</h3>
        <p class="muted">${esc(data.message)}</p>
        <button class="btn btn-ghost" id="revealEditorial">Reveal editorial anyway</button>`;
      $("#revealEditorial", box).onclick = () => loadEditorial(slug, box, true);
      return;
    }
    if (!data.editorial) {
      box.innerHTML = '<p class="empty-state">No editorial for this problem yet.</p>';
      return;
    }
    const ed = data.editorial;
    const refs = Object.entries(ed.reference || {});
    box.innerHTML = `<h3>Editorial</h3>
      ${data.solved ? '<span class="badge badge-visible">Unlocked by your Accepted submission</span>' : ""}
      <div class="editorial-body">${renderMarkdown(ed.approach)}</div>
      ${ed.complexity ? `<p><strong>Complexity:</strong> <code>${esc(ed.complexity)}</code></p>` : ""}
      ${refs.map(([lang, code]) => `
        <h4>Reference solution · ${esc(LANG_LABELS[lang] || lang)}</h4>
        <pre class="code-block">${esc(code)}</pre>`).join("")}`;
  } catch (e) { box.innerHTML = `<div class="form-error">${esc(e.message)}</div>`; }
}

function discussionPostHtml(post, slug) {
  const mine = state.user && post.user_id === state.user.id;
  const canDelete = mine || state.user?.role === "admin";
  return `<div class="disc-post" data-post="${post.id}">
    <div class="disc-head">
      <span class="avatar">${esc((post.display_name || post.username || "?")[0].toUpperCase())}</span>
      <strong>${esc(post.display_name || post.username)}</strong>
      <span class="muted small">@${esc(post.username)} · ${fmtDate(post.created_at)}</span>
      <span style="margin-left:auto;display:flex;gap:6px;align-items:center">
        <button class="btn btn-ghost btn-sm vote-btn ${post.voted ? "voted" : ""}"
          data-vote="${post.id}" title="Upvote">▲ ${post.votes}</button>
        ${!post.parent_id ? `<button class="btn btn-ghost btn-sm" data-reply="${post.id}">Reply</button>` : ""}
        ${canDelete ? `<button class="btn btn-ghost btn-sm" data-delete-post="${post.id}">Delete</button>` : ""}
      </span>
    </div>
    ${post.title ? `<div class="disc-title">${esc(post.title)}</div>` : ""}
    <div class="disc-body">${renderMarkdown(post.body)}</div>
    <div class="disc-replies">
      ${(post.replies || []).map(r => discussionPostHtml(r, slug)).join("")}
    </div>
    <div class="reply-box" id="reply-${post.id}" hidden>
      <textarea class="input" rows="3" placeholder="Write a reply… markdown-lite supported"></textarea>
      <button class="btn btn-primary btn-sm" data-send-reply="${post.id}">Post reply</button>
    </div>
  </div>`;
}

async function loadDiscussion(slug, box) {
  try {
    const { threads } = await api(
      `/api/problems/${encodeURIComponent(slug)}/discussion`);
    box.innerHTML = `<h3>Discussion</h3>
      ${state.user ? `
      <div class="disc-new">
        <input class="input" id="discTitle" placeholder="Thread title (optional)">
        <textarea class="input" id="discBody" rows="3"
          placeholder="Share an approach, ask a doubt… **bold**, \`code\` and lists work."></textarea>
        <button class="btn btn-primary btn-sm" id="discPost">Post thread</button>
      </div>` : `<p class="muted">Log in to join the discussion.
        <a href="#/login">Log in</a></p>`}
      <div id="discThreads">
        ${threads.length ? threads.map(t => discussionPostHtml(t, slug)).join("")
          : '<p class="empty-state">No threads yet. Start the first one.</p>'}
      </div>`;
    const postBtn = $("#discPost", box);
    if (postBtn) postBtn.onclick = async () => {
      const body = $("#discBody", box).value.trim();
      if (!body) { toast("Write something first.", true); return; }
      try {
        await api(`/api/problems/${encodeURIComponent(slug)}/discussion`, {
          method: "POST",
          body: JSON.stringify({ title: $("#discTitle", box).value, body }) });
        loadDiscussion(slug, box);
      } catch (e) { toast(e.message, true); }
    };
    $$("[data-vote]", box).forEach(btn => btn.onclick = async () => {
      if (!requireLogin(location.hash)) return;
      try {
        const res = await api(`/api/discussion/${btn.dataset.vote}/vote`,
                              { method: "POST" });
        btn.textContent = "▲ " + res.votes;
        btn.classList.toggle("voted", res.voted);
      } catch (e) { toast(e.message, true); }
    });
    $$("[data-reply]", box).forEach(btn => btn.onclick = () => {
      const rb = $(`#reply-${btn.dataset.reply}`, box);
      if (rb) rb.hidden = !rb.hidden;
    });
    $$("[data-send-reply]", box).forEach(btn => btn.onclick = async () => {
      const rb = $(`#reply-${btn.dataset.sendReply}`, box);
      const body = rb.querySelector("textarea").value.trim();
      if (!body) { toast("Write a reply first.", true); return; }
      try {
        await api(`/api/problems/${encodeURIComponent(slug)}/discussion`, {
          method: "POST",
          body: JSON.stringify({ body, parent_id: Number(btn.dataset.sendReply) }) });
        loadDiscussion(slug, box);
      } catch (e) { toast(e.message, true); }
    });
    $$("[data-delete-post]", box).forEach(btn => btn.onclick = async () => {
      if (!confirm("Delete this post?")) return;
      try {
        await api(`/api/discussion/${btn.dataset.deletePost}`, { method: "DELETE" });
        loadDiscussion(slug, box);
      } catch (e) { toast(e.message, true); }
    });
  } catch (e) { box.innerHTML = `<div class="form-error">${esc(e.message)}</div>`; }
}

/* ---- percentile chart in result panel ---- */
function percentileHtml(p) {
  if (!p) return "";
  const max = Math.max(...p.distribution, 1);
  return `<div class="percentile-box">
    <div><strong>Beats ${p.beats_percent}%</strong> of ${p.sample_size}
      Accepted submission${p.sample_size > 1 ? "s" : ""}
      <span class="muted small">(fastest ${p.fastest_ms} ms · slowest ${p.slowest_ms} ms)</span></div>
    <div class="dist-chart" title="Runtime distribution of Accepted submissions">
      ${p.distribution.map((count, i) => `
        <div class="dist-bar ${i === p.your_bucket ? "you" : ""}"
             style="height:${Math.max(8, Math.round(count * 100 / max))}%"
             title="${count} submissions"></div>`).join("")}
    </div>
    <div class="muted small">Highlighted bar = your runtime bucket.</div>
  </div>`;
}

/* ---- admin v4: contests, analytics, similarity ---- */

async function viewAdminContests() {
  appEl.className = "app";
  if (!guardAdmin()) return;
  loading("Loading contests…");
  let contests = [], problems = [];
  try {
    [{ contests }, { problems }] = await Promise.all([
      api("/api/contests"), api("/api/admin/problems")]);
  } catch (e) { toast(e.message, true); }
  const toLocalInput = d => {
    const pad = n => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  };
  const now = new Date();
  appEl.innerHTML = adminShell("contests", `
  <div class="grid-2">
    <section class="card">
      <h2 style="margin-bottom:14px">Create contest</h2>
      <form id="contestForm">
        <label class="field"><span>Title</span>
          <input class="input" name="title" required placeholder="Weekly Arena #2"></label>
        <label class="field"><span>Slug</span>
          <input class="input" name="slug" required placeholder="weekly-arena-2"></label>
        <label class="field"><span>Description</span>
          <textarea class="input" name="description" rows="2"></textarea></label>
        <div class="grid-2">
          <label class="field"><span>Starts (your time)</span>
            <input class="input" type="datetime-local" name="starts_at"
              value="${toLocalInput(now)}" required></label>
          <label class="field"><span>Ends (your time)</span>
            <input class="input" type="datetime-local" name="ends_at"
              value="${toLocalInput(new Date(now.getTime() + 2 * 3600 * 1000))}" required></label>
        </div>
        <div class="grid-2">
          <label class="field"><span>Penalty minutes / wrong submission</span>
            <input class="input" type="number" name="penalty_minutes" value="10" min="0" max="120"></label>
          <label class="field"><span>Leaderboard freeze (last N minutes)</span>
            <input class="input" type="number" name="freeze_minutes" value="0" min="0" max="1440"></label>
        </div>
        <label class="field"><span>Problems (Ctrl/Cmd-click for several)</span>
          <select class="input" name="problems" multiple size="8" required>
            ${problems.filter(p => p.is_published).map(p =>
              `<option value="${esc(p.slug)}">${esc(p.title)} · ${esc(p.difficulty)}</option>`).join("")}
          </select>
          <span class="hint">Points are set by difficulty: Easy 100, Medium 200, Hard 300.</span></label>
        <fieldset class="proctor-fieldset"><legend>Integrity Engine — always-on</legend>
          <p class="muted small">Every contest is proctored. Camera, mic, identity
          snapshot and fullscreen are mandatory, copy/paste is blocked, and the
          integrity score auto-locks below 50. This cannot be disabled.
          You may only tune the warning-episode limit.</p>
          <label class="field"><span>Max warning episodes before lock</span>
            <input class="input" type="number" name="proctor_max_warnings" value="3" min="1" max="20"></label>
        </fieldset>
        <button class="btn btn-primary" type="submit">Create contest</button>
        <div id="contestFormError" style="margin-top:10px"></div>
      </form>
    </section>
    <section class="card">
      <h2 style="margin-bottom:14px">All contests</h2>
      ${contests.length ? contests.map(c => `
        <div class="contest-problem">
          <div style="flex:1">
            <a href="#/contest/${c.id}" style="color:var(--text);font-weight:650">${esc(c.title)}</a>
            <div class="muted small">${fmtDate(c.starts_at)} → ${fmtDate(c.ends_at)}
              · ${c.participants} participants · ${c.problems.length} problems</div>
          </div>${contestStatusBadge(c)}
          <a class="btn btn-sm" href="#/admin/contests/${c.id}/proctor">Integrity monitor</a>
          <button class="btn btn-danger btn-sm" data-delete-contest="${c.id}">Delete</button>
        </div>`).join("") : '<p class="empty-state">No contests yet.</p>'}
    </section>
  </div>`);
  $("#contestForm").onsubmit = async ev => {
    ev.preventDefault();
    const form = new FormData(ev.target);
    const selected = [...ev.target.querySelector("[name=problems]").selectedOptions]
      .map(o => o.value);
    if (!selected.length) { toast("Pick at least one problem.", true); return; }
    const pointsFor = slug => {
      const p = problems.find(x => x.slug === slug);
      return { Easy: 100, Medium: 200, Hard: 300 }[p?.difficulty] || 100;
    };
    const toUtc = v => new Date(v).toISOString().slice(0, 19).replace("T", " ");
    try {
      await api("/api/admin/contests", { method: "POST", body: JSON.stringify({
        title: form.get("title"), slug: form.get("slug"),
        description: form.get("description"),
        starts_at: toUtc(form.get("starts_at")), ends_at: toUtc(form.get("ends_at")),
        penalty_minutes: Number(form.get("penalty_minutes")),
        freeze_minutes: Number(form.get("freeze_minutes")),
        problems: selected.map(slug => ({ slug, points: pointsFor(slug) })),
        proctor_max_warnings: Number(form.get("proctor_max_warnings")),
      }) });
      toast("Contest created.");
      route();
    } catch (e) {
      $("#contestFormError").innerHTML = `<div class="form-error">${esc(e.message)}</div>`;
    }
  };
  $$("[data-delete-contest]").forEach(btn => btn.onclick = async () => {
    if (!confirm("Delete this contest?")) return;
    try {
      await api(`/api/admin/contests/${btn.dataset.deleteContest}`, { method: "DELETE" });
      route();
    } catch (e) { toast(e.message, true); }
  });
}

async function viewAdminAnalytics() {
  appEl.className = "app";
  if (!guardAdmin()) return;
  loading("Loading analytics…");
  let data, flags;
  try {
    [data, flags] = await Promise.all([
      api("/api/admin/analytics"), api("/api/admin/similarity-flags")]);
  } catch (e) { appEl.innerHTML = adminShell("analytics",
    `<div class="form-error">${esc(e.message)}</div>`); return; }
  appEl.innerHTML = adminShell("analytics", `
  <div class="stat-grid">
    <div class="stat-card"><div class="num">${data.per_problem.length}</div>
      <div class="label">Problems tracked</div></div>
    <div class="stat-card"><div class="num">${data.contests.length}</div>
      <div class="label">Contests</div></div>
    <div class="stat-card"><div class="num">${data.similarity_flags}</div>
      <div class="label">Similarity flags</div></div>
    <div class="stat-card"><div class="num">${data.by_language[0]?.language || "—"}</div>
      <div class="label">Most used language</div></div>
  </div>
  <p><a class="btn btn-primary btn-sm" href="/api/admin/submissions.csv">
    Download submissions CSV</a></p>
  <section class="card" style="margin-bottom:18px">
    <h2 style="margin-bottom:12px">Contest participation</h2>
    ${data.contests.length ? `<table class="data"><thead><tr><th>Contest</th>
      <th>Status</th><th>Participants</th><th>Submissions</th><th>Window</th></tr></thead>
      <tbody>${data.contests.map(c => `<tr>
        <td><a href="#/contest/${c.id}" style="color:var(--text);font-weight:650">${esc(c.title)}</a></td>
        <td>${esc(c.status)}</td><td>${c.participants}</td>
        <td>${c.contest_submissions}</td>
        <td class="muted">${fmtDate(c.starts_at)} → ${fmtDate(c.ends_at)}</td></tr>`).join("")}
      </tbody></table>` : '<p class="empty-state">No contests yet.</p>'}
  </section>
  <section class="card" style="margin-bottom:18px">
    <h2 style="margin-bottom:12px">Similarity flags
      <span class="muted small">(token similarity ≥ ${flags.threshold} between different users in a contest)</span></h2>
    ${flags.flags.length ? `<table class="data"><thead><tr><th>Similarity</th>
      <th>Users</th><th>Problem</th><th>Contest</th><th>Submissions</th></tr></thead>
      <tbody>${flags.flags.map(f => `<tr>
        <td><strong>${Math.round(f.similarity * 100)}%</strong></td>
        <td>${esc(f.user_a || "?")} ↔ ${esc(f.user_b || "?")}</td>
        <td>${esc(f.title)}</td><td>${esc(f.contest_title || "—")}</td>
        <td class="muted">#${f.submission_a} / #${f.submission_b}</td></tr>`).join("")}
      </tbody></table>`
      : '<p class="empty-state">No near-identical contest solutions flagged.</p>'}
  </section>
  <section class="card">
    <h2 style="margin-bottom:12px">Per-problem acceptance</h2>
    <table class="data"><thead><tr><th>Problem</th><th>Difficulty</th>
      <th>Submissions</th><th>Accepted</th><th>Acceptance</th><th>Solvers</th></tr></thead>
    <tbody>${data.per_problem.map(p => `<tr>
      <td><a href="#/problem/${esc(p.slug)}" style="color:var(--text);font-weight:650">${esc(p.title)}</a></td>
      <td>${badge(p.difficulty)}</td><td>${p.submissions}</td><td>${p.accepted}</td>
      <td>${p.acceptance_rate === null ? "—" : p.acceptance_rate + "%"}</td>
      <td>${p.solvers}</td></tr>`).join("")}</tbody></table>
  </section>`);
}


/* ---------------- Integrity Engine (always-on proctoring) ----------------
   Every contest is proctored. No admin toggle, no monitor mode.
   Detection runs on this device; only events leave it — never video
   or audio. Server computes the explainable integrity score. */
const proctor = { contestId: null, config: null, warnings: 0, episodes: 0,
  score: 100, band: "Clean", locked: false, cleanups: [], lastSent: {},
  stream: null, audioCtx: null, idleTimer: null, faceTimer: null,
  heartbeat: null, started: false, seq: 0, nonce: null,
  signals: { camera: false, mic: false, fullscreen: false },
  identityHash: "", baseWidth: 0, keyTimes: [], lastCodeLen: 0 };
function proctorStop() {
  proctor.cleanups.forEach(fn => { try { fn(); } catch {} });
  proctor.cleanups = [];
  clearInterval(proctor.heartbeat); clearInterval(proctor.faceTimer);
  clearTimeout(proctor.idleTimer);
  if (proctor.stream) { proctor.stream.getTracks().forEach(t => t.stop()); proctor.stream = null; }
  if (proctor.audioCtx) { proctor.audioCtx.close().catch(() => {}); proctor.audioCtx = null; }
  document.querySelector("#proctorCam")?.remove();
  proctor.started = false; proctor.contestId = null; proctor.nonce = null;
}
window.addEventListener("hashchange", () => {
  if (proctor.started && !location.hash.startsWith("#/contest/")) proctorStop();
});
function bandClass(band) {
  return { Clean: "band-clean", Watch: "band-watch",
           Flagged: "band-flagged", Locked: "band-locked" }[band] || "";
}
function proctorBannerHtml() {
  const c = proctor.config || {};
  const dot = (on, label) =>
    `<span class="signal-dot ${on ? "on" : "off"}" title="${label}"></span>${label}`;
  return `<div class="proctor-banner ${proctor.locked ? "locked" : ""}" id="proctorBanner">
    ${icon("shield", 20)}
    <div style="flex:1;min-width:220px">
      <strong>${proctor.locked ? "Locked by Integrity Engine" : "Integrity Engine active"}</strong>
      <span class="muted"> · always-on proctoring · warnings
      <strong>${proctor.episodes}/${c.max_warnings ?? 3}</strong> episodes</span>
      <div class="signal-row">${dot(proctor.signals.camera, "Camera")}
        ${dot(proctor.signals.mic, "Mic")}${dot(proctor.signals.fullscreen, "Fullscreen")}
        <span class="muted small">video/audio never leave this device</span></div>
      <div class="integrity-meter" title="Your integrity score — every point is explainable">
        <div class="integrity-fill ${bandClass(proctor.band)}"
             style="width:${Math.max(0, Math.min(100, proctor.score))}%"></div>
      </div>
    </div>
    <div class="integrity-score ${bandClass(proctor.band)}">
      <div class="num">${Math.round(proctor.score)}</div>
      <div class="label">${esc(proctor.band)}</div>
    </div>
    ${!document.fullscreenElement && !proctor.locked
      ? '<button class="btn btn-primary btn-sm" id="proctorFsBtn">Re-enter fullscreen</button>' : ""}
  </div>`;
}
function proctorRevealContest() {
  const box = $("#contestSubmitBox"); if (box) box.style.display = "";
}
function proctorRefreshBanner() {
  proctor.signals.fullscreen = !!document.fullscreenElement;
  const el = $("#proctorBanner");
  if (el) { el.outerHTML = proctorBannerHtml(); wireProctorFsBtn(); }
  if (proctor.locked) {
    const btn = $("#csSubmit");
    if (btn) { btn.disabled = true; btn.textContent = "Locked by Integrity Engine"; }
  }
}
function wireProctorFsBtn() {
  const b = $("#proctorFsBtn");
  if (b) b.onclick = () => document.documentElement.requestFullscreen?.().catch(() => {});
}
function proctorApplyState(res) {
  if (typeof res.warning_count === "number") proctor.warnings = res.warning_count;
  if (typeof res.warning_episodes === "number") proctor.episodes = res.warning_episodes;
  if (typeof res.integrity_score === "number") proctor.score = res.integrity_score;
  if (res.band) proctor.band = res.band;
  if (res.locked) proctor.locked = true;
  (res.messages || []).forEach(m =>
    toast((m.kind === "warning" ? "Admin warning: " : "Admin: ") + m.body,
          m.kind !== "unlock"));
}
async function proctorSend(eventType, detail = "", meta = {}) {
  if (!proctor.contestId) return;
  const now = Date.now();
  if (now - (proctor.lastSent[eventType] || 0) < 4000) return;
  proctor.lastSent[eventType] = now;
  try {
    const res = await api(`/api/contests/${proctor.contestId}/proctor/events`, {
      method: "POST",
      body: JSON.stringify({ event_type: eventType, detail, meta,
        client_ts: new Date().toISOString().slice(0, 19).replace("T", " ") }) });
    proctorApplyState(res);
    if (res.severity === "warning") {
      toast(proctor.locked
        ? "Integrity Engine locked this contest. " + (res.lock_reason || "")
        : `Warning: ${res.label || eventType.replaceAll("_", " ")} · integrity ${Math.round(proctor.score)} (${proctor.band})`,
        true);
    }
    proctorRefreshBanner();
  } catch { /* never break the contest UI on a proctor ping */ }
}
async function proctorHeartbeat() {
  if (!proctor.contestId || !proctor.nonce) return;
  proctor.seq += 1;
  try {
    const res = await api(`/api/contests/${proctor.contestId}/proctor/heartbeat`, {
      method: "POST",
      body: JSON.stringify({ seq: proctor.seq, nonce: proctor.nonce,
        client_ts: new Date().toISOString().slice(0, 19).replace("T", " "),
        current_problem: $("#csProblem")?.value || "",
        signals: { ...proctor.signals,
                   fullscreen: !!document.fullscreenElement } }) });
    proctor.nonce = res.next_nonce;
    proctorApplyState(res);
    proctorRefreshBanner();
  } catch { /* server gap-detection flags silence; keep trying */ }
}
function proctorOn(target, type, fn, opts) {
  target.addEventListener(type, fn, opts);
  proctor.cleanups.push(() => target.removeEventListener(type, fn, opts));
}
async function proctorStartMedia() {
  try {
    proctor.stream = await navigator.mediaDevices.getUserMedia(
      { video: { width: { ideal: 640 } }, audio: true });
  } catch { return false; }
  proctor.signals.camera = proctor.stream.getVideoTracks().length > 0;
  proctor.signals.mic = proctor.stream.getAudioTracks().length > 0;
  const video = document.createElement("video");
  video.id = "proctorCam"; video.autoplay = true; video.muted = true;
  video.playsInline = true; video.srcObject = proctor.stream;
  video.title = "Integrity Engine camera — stays on this device";
  document.body.appendChild(video);
  proctor.stream.getVideoTracks().forEach(t =>
    t.addEventListener("ended", () => {
      proctor.signals.camera = false;
      proctorSend("camera_off", "camera track ended"); proctorRefreshBanner();
    }));
  proctor.stream.getAudioTracks().forEach(t =>
    t.addEventListener("ended", () => {
      proctor.signals.mic = false;
      proctorSend("mic_off", "mic track ended"); proctorRefreshBanner();
    }));
  proctorStartFaceWatch(video);
  proctorStartVoiceWatch();
  return proctor.signals.camera && proctor.signals.mic;
}
function proctorStartFaceWatch(video) {
  if (!("FaceDetector" in window)) return;  // honest fallback: presence via track only
  const detector = new window.FaceDetector({ fastMode: true });
  let missing = 0, away = 0, baseCx = null, baseCy = null;
  proctor.faceTimer = setInterval(async () => {
    try {
      const faces = await detector.detect(video);
      if (faces.length === 0) {
        away = 0;
        if (++missing >= 3) { proctorSend("face_missing", "no face for ~15s"); missing = 0; }
        return;
      }
      missing = 0;
      if (faces.length > 1) proctorSend("multiple_faces", faces.length + " faces");
      const box = faces[0].boundingBox;
      const cx = (box.x + box.width / 2) / (video.videoWidth || 640);
      const cy = (box.y + box.height / 2) / (video.videoHeight || 480);
      if (baseCx === null) { baseCx = cx; baseCy = cy; }
      // Sustained head/face displacement = looking away (proxy, labelled as such).
      if (Math.abs(cx - baseCx) > 0.28 || cy - baseCy > 0.30) {
        if (++away >= 3) {
          proctorSend(Math.abs(cx - baseCx) > 0.28 ? "face_away" : "gaze_away",
                      "sustained face displacement");
          away = 0;
        }
      } else away = 0;
    } catch {}
  }, 5000);
}
function proctorStartVoiceWatch() {
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC || !proctor.stream) return;
    proctor.audioCtx = new AC();
    const src = proctor.audioCtx.createMediaStreamSource(proctor.stream);
    const analyser = proctor.audioCtx.createAnalyser();
    analyser.fftSize = 512;
    src.connect(analyser);
    const data = new Uint8Array(analyser.frequencyBinCount);
    let voiceStreak = 0, loudStreak = 0;
    const timer = setInterval(() => {
      if (!proctor.started && !proctor.contestId) { clearInterval(timer); return; }
      analyser.getByteTimeDomainData(data);
      let sum = 0;
      for (const v of data) sum += (v - 128) * (v - 128);
      const rms = Math.sqrt(sum / data.length) / 128;   // 0..1 level, no audio stored
      if (rms > 0.35) { if (++loudStreak >= 3) { proctorSend("loud_noise", "sustained loud level"); loudStreak = 0; } }
      else loudStreak = 0;
      if (rms > 0.12 && rms <= 0.35) {
        if (++voiceStreak >= 6) { proctorSend("voice_detected", "sustained voice-level sound"); voiceStreak = 0; }
      } else voiceStreak = 0;
    }, 1000);
    proctor.cleanups.push(() => clearInterval(timer));
  } catch {}
}
function proctorCaptureIdentity() {
  const video = document.querySelector("#proctorCam");
  if (!video || !video.videoWidth) return "";
  const canvas = document.createElement("canvas");
  canvas.width = 160; canvas.height = 120;
  canvas.getContext("2d").drawImage(video, 0, 0, 160, 120);
  const px = canvas.getContext("2d").getImageData(0, 0, 160, 120).data;
  let hash = 0, bright = 0;
  for (let i = 0; i < px.length; i += 16) {
    hash = ((hash << 5) - hash + px[i] + px[i + 1] + px[i + 2]) | 0;
    bright += px[i];
  }
  if (bright / (px.length / 16) < 8) return "";   // covered/black camera
  const thumb = document.querySelector("#pcIdentityThumb");
  if (thumb) { thumb.src = canvas.toDataURL("image/jpeg", 0.7); thumb.style.display = "block"; }
  return "id-" + (hash >>> 0).toString(16);        // hash only leaves device
}
function proctorStartGuards() {
  if (proctor.started) return;
  proctor.started = true;
  proctor.baseWidth = window.innerWidth;
  proctorOn(document, "visibilitychange", () => {
    if (document.hidden) proctorSend("tab_switch", "tab hidden");
  });
  let blurAt = 0;
  proctorOn(window, "blur", () => {
    if (document.hidden) return;
    const now = Date.now(); if (now - blurAt < 5000) return; blurAt = now;
    proctorSend("window_blur", "window lost focus");
  });
  proctorOn(document, "fullscreenchange", () => {
    if (!document.fullscreenElement && proctor.started)
      proctorSend("fullscreen_exit", "left fullscreen");
    setTimeout(proctorRefreshBanner, 50);
  });
  const clip = type => e => { e.preventDefault(); proctorSend(type, "blocked"); };
  proctorOn(document, "copy", clip("copy"));
  proctorOn(document, "paste", clip("paste"));
  proctorOn(document, "cut", clip("cut"));
  proctorOn(document, "contextmenu", e => {
    e.preventDefault(); proctorSend("right_click", "blocked");
  });
  proctorOn(window, "beforeprint", () => proctorSend("print_attempt", ""));
  proctorOn(document, "keydown", e => {
    const k = (e.key || "").toLowerCase();
    if (e.key === "F12" || ((e.ctrlKey || e.metaKey) && e.shiftKey && ["i", "j", "c"].includes(k))
        || ((e.ctrlKey || e.metaKey) && k === "u"))
      proctorSend("devtools_shortcut", e.key);
    if ((e.ctrlKey || e.metaKey) && k === "p") proctorSend("print_attempt", "ctrl+p");
    if (e.key === "PrintScreen") proctorSend("screenshot_attempt", "PrintScreen");
    proctorTypingSignal(e);
    proctorResetIdle();
  });
  proctorOn(document, "mousemove", () => proctorResetIdle());
  let resizeTimer = null;
  proctorOn(window, "resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      const w = window.innerWidth;
      if (proctor.baseWidth && w < proctor.baseWidth * 0.62)
        proctorSend("split_screen", `width ${proctor.baseWidth} -> ${w}`);
      else proctorSend("window_resize", `width ${w}`);
      proctor.baseWidth = Math.max(proctor.baseWidth, w);
    }, 600);
  });
  // Typing-behaviour watch on the contest code box (AI-paste signatures).
  const codeBox = $("#csCode");
  if (codeBox) {
    proctor.lastCodeLen = codeBox.value.length;
    proctorOn(codeBox, "input", () => {
      const len = codeBox.value.length;
      const delta = len - proctor.lastCodeLen;
      proctor.lastCodeLen = len;
      if (delta > 400) proctorSend("code_chunk", delta + " chars at once");
      else if (delta > 120) proctorSend("typing_burst", delta + " chars at once");
    });
  }
  if (window.screen && window.screen.isExtended)
    proctorSend("multi_monitor", "extended display detected");
  if (navigator.webdriver)
    proctorSend("vm_hint", "webdriver automation flag present");
  proctorResetIdle();
  proctorHeartbeat();
  proctor.heartbeat = setInterval(proctorHeartbeat, 20000);
}
function proctorTypingSignal(e) {
  if (!e.key || e.key.length !== 1) return;
  const now = performance.now();
  proctor.keyTimes.push(now);
  proctor.keyTimes = proctor.keyTimes.filter(t => now - t < 3000);
  if (proctor.keyTimes.length >= 40) {
    const span = proctor.keyTimes[proctor.keyTimes.length - 1] - proctor.keyTimes[0];
    if (span / proctor.keyTimes.length < 28)   // >35 chars/sec sustained
      proctorSend("inhuman_typing", "sustained superhuman keystroke rate");
    proctor.keyTimes = [];
  }
}
function proctorResetIdle() {
  clearTimeout(proctor.idleTimer);
  proctor.idleTimer = setTimeout(
    () => proctorSend("idle", "no activity for 120s"), 120000);
}
async function proctorInit(contest) {
  const cfg = contest.proctoring || {};
  if (state.user?.role === "admin") { proctorRevealContest(); return; }
  const slot = $("#proctorSlot");
  if (!slot) return;
  if (contest.status !== "running" || !contest.joined) {
    slot.innerHTML = `<div class="warning-box">${icon("shield", 16)}
      <strong>Integrity Engine</strong> — every contest is proctored, always.
      Camera, mic, identity snapshot and fullscreen are mandatory;
      copy/paste is blocked; integrity score below ${cfg.lock_score ?? 50}
      or ${cfg.max_warnings ?? 3} warning episodes locks the contest.
      Video/audio never leave your device — only events are recorded.</div>`;
    return;
  }
  proctor.contestId = contest.id; proctor.config = cfg;
  let status = null;
  try { status = await api(`/api/contests/${contest.id}/proctor/status`); } catch {}
  if (status) proctorApplyState(status);
  if (status?.consented) {
    slot.innerHTML = proctorBannerHtml(); wireProctorFsBtn();
    // Rejoin: media + guards restart; fresh consent refreshes the nonce.
    const mediaOk = await proctorStartMedia();
    if (mediaOk) {
      try {
        const res = await api(`/api/contests/${contest.id}/proctor/consent`, {
          method: "POST", body: JSON.stringify({ precheck: {
            camera: true, mic: true, identity: true, consent: true,
            fullscreen: !!document.fullscreenElement || true,
            rejoin: true } }) });
        proctor.nonce = res.heartbeat_nonce; proctor.seq = 0;
        proctorApplyState(res);
      } catch {}
    }
    proctorStartGuards(); proctorRevealContest(); proctorRefreshBanner();
    return;
  }
  // ---- mandatory pre-check: no pass, no entry ----
  const checks = { camera: false, mic: false, fullscreen: false,
                   identity: false, consent: false };
  slot.innerHTML = `<section class="card proctor-precheck">
    <div class="precheck-head">${icon("shield", 26)}
      <div><h2>Integrity Engine pre-check</h2>
      <p class="muted">Proctoring is <strong>always-on</strong> for every contest.
      Complete all checks to enter. Camera and mic stay on this device —
      only events and your integrity score reach the server.</p></div>
      <div class="integrity-score band-clean"><div class="num">100</div>
      <div class="label">Clean</div></div>
    </div>
    <div class="proctor-checks">
      <div class="proctor-check" id="pcMedia"><span><strong>1 · Camera + microphone</strong>
        <span class="muted small"> face presence + voice detection, on-device</span></span>
        <button class="btn btn-sm" id="pcMediaBtn">Allow camera + mic</button></div>
      <div class="proctor-check" id="pcIdentity"><span><strong>2 · Identity snapshot</strong>
        <span class="muted small"> captured and hashed on this device, never uploaded</span></span>
        <span style="display:flex;gap:10px;align-items:center">
        <img id="pcIdentityThumb" alt="" style="display:none;width:64px;border-radius:8px">
        <button class="btn btn-sm" id="pcIdentityBtn" disabled>Capture</button></span></div>
      <div class="proctor-check" id="pcFs"><span><strong>3 · Fullscreen</strong>
        <span class="muted small"> leaving fullscreen is a warning</span></span>
        <button class="btn btn-sm" id="pcFsBtn">Enter fullscreen</button></div>
      <label class="proctor-check"><span><strong>4 · Rules</strong>
        <span class="muted small"> no tab switch, no copy/paste, no second display,
        no help from anyone. ${cfg.max_warnings ?? 3} warning episodes or score
        below ${cfg.lock_score ?? 50} locks the contest.</span></span>
        <input type="checkbox" id="pcConsent"></label>
    </div>
    <button class="btn btn-primary" id="pcStart" disabled>Enter proctored contest</button>
    <div id="pcError" style="margin-top:10px"></div>
  </section>`;
  const refresh = () => {
    $("#pcStart").disabled = !(checks.camera && checks.mic &&
      checks.fullscreen && checks.identity && checks.consent);
  };
  $("#pcMediaBtn").onclick = async ev => {
    ev.target.disabled = true; ev.target.textContent = "Checking…";
    const ok = await proctorStartMedia();
    checks.camera = proctor.signals.camera; checks.mic = proctor.signals.mic;
    $("#pcMedia").classList.toggle("ok", ok);
    ev.target.textContent = ok
      ? ("FaceDetector" in window ? "Camera + mic OK · face check on" : "Camera + mic OK")
      : "Denied — retry";
    ev.target.disabled = ok;
    $("#pcIdentityBtn").disabled = !ok;
    if (!ok) $("#pcError").innerHTML =
      '<div class="form-error">Camera and microphone are mandatory. Allow both to continue.</div>';
    refresh();
  };
  $("#pcIdentityBtn").onclick = () => {
    proctor.identityHash = proctorCaptureIdentity();
    checks.identity = !!proctor.identityHash;
    $("#pcIdentity").classList.toggle("ok", checks.identity);
    $("#pcError").innerHTML = checks.identity ? ""
      : '<div class="form-error">Snapshot too dark — face the camera in good light and retry.</div>';
    refresh();
  };
  $("#pcFsBtn").onclick = async ev => {
    try { await document.documentElement.requestFullscreen(); } catch {}
    checks.fullscreen = !!document.fullscreenElement;
    proctor.signals.fullscreen = checks.fullscreen;
    $("#pcFs").classList.toggle("ok", checks.fullscreen);
    ev.target.textContent = checks.fullscreen ? "Fullscreen OK" : "Enter fullscreen";
    refresh();
  };
  $("#pcConsent").onchange = e => { checks.consent = e.target.checked; refresh(); };
  $("#pcStart").onclick = async () => {
    try {
      const res = await api(`/api/contests/${contest.id}/proctor/consent`, {
        method: "POST", body: JSON.stringify({ precheck: {
          camera: checks.camera, mic: checks.mic,
          fullscreen: checks.fullscreen, identity: checks.identity,
          consent: checks.consent, identity_hash: proctor.identityHash,
          face_detector: "FaceDetector" in window,
          multi_monitor: !!(window.screen && window.screen.isExtended),
          webdriver: !!navigator.webdriver } }) });
      proctor.nonce = res.heartbeat_nonce; proctor.seq = 0;
      proctorApplyState(res);
      slot.innerHTML = proctorBannerHtml(); wireProctorFsBtn();
      proctorStartGuards(); proctorRevealContest(); proctorRefreshBanner();
      toast("Integrity Engine active. Good luck.");
    } catch (e) {
      $("#pcError").innerHTML = `<div class="form-error">${esc(e.message)}</div>`;
    }
  };
  refresh();
}
async function viewAdminProctorReport(id) {
  appEl.className = "app";
  if (!guardAdmin()) return;
  loading("Loading Integrity Engine monitor…");
  let selectedUser = null;
  const render = async () => {
    let live, report;
    try {
      [live, report] = await Promise.all([
        api(`/api/admin/contests/${id}/integrity-live`),
        api(`/api/admin/contests/${id}/proctor-report`)]);
    } catch (e) {
      appEl.innerHTML = adminShell("contests",
        `<div class="form-error">${esc(e.message)}</div>`); return;
    }
    const students = live.students || [];
    const sel = students.find(s => s.user_id === selectedUser) || students[0];
    const events = (report.events || []).filter(
      e => !sel || e.user_id === sel.user_id);
    appEl.innerHTML = adminShell("contests", `
    <a href="#/admin/contests" class="back-link">← Contests</a>
    <div class="section-head" style="margin-top:10px"><div>
      <h1>${icon("shield", 24)} Integrity Engine — live monitor</h1>
      <p class="muted">${esc(live.contest.title)} · ${esc(live.contest.status)} ·
      always-on proctoring · auto-refresh 5s · updated ${esc(live.server_now)} UTC</p></div>
      <div style="display:flex;gap:8px">
        <a class="btn btn-sm" href="/api/admin/contests/${id}/integrity-report?format=csv">Export CSV</a>
        <a class="btn btn-sm" href="/api/admin/contests/${id}/integrity-report" target="_blank" rel="noopener">Export JSON</a>
      </div></div>
    <div class="stat-grid">
      <div class="stat-card"><div class="num">${live.summary.students}</div><div class="label">Students</div></div>
      <div class="stat-card"><div class="num">${live.summary.clean}</div><div class="label">Clean</div></div>
      <div class="stat-card"><div class="num">${live.summary.watch}</div><div class="label">Watch</div></div>
      <div class="stat-card"><div class="num">${live.summary.flagged}</div><div class="label">Flagged</div></div>
      <div class="stat-card"><div class="num">${live.summary.locked}</div><div class="label">Locked</div></div>
      <div class="stat-card"><div class="num">${live.summary.heartbeat_stale}</div><div class="label">Heartbeat stale</div></div>
    </div>
    <section class="card" style="margin-bottom:18px"><h2>Contestants — flagged first</h2>
    ${students.length ? `<table class="data"><thead><tr><th>Student</th><th>Integrity</th>
      <th>Band</th><th>Episodes</th><th>Problem</th><th>Heartbeat</th><th>Last event</th><th></th></tr></thead><tbody>
      ${students.map(s => `<tr data-student="${s.user_id}" style="cursor:pointer;${sel && s.user_id === sel.user_id ? "background:rgba(52,211,153,.07)" : ""}">
        <td><strong>${esc(s.display_name)}</strong> <span class="muted">@${esc(s.username)}</span>
          <div class="muted small">solved ${s.solved} · similarity flags ${s.similarity_flags}</div></td>
        <td><div class="integrity-meter mini"><div class="integrity-fill ${bandClass(s.band)}"
          style="width:${s.integrity_score}%"></div></div>
          <strong>${Math.round(s.integrity_score)}</strong></td>
        <td><span class="badge ${s.band === "Clean" ? "badge-visible" : s.band === "Locked" ? "badge-hidden" : "badge-tag"}">${esc(s.band)}</span></td>
        <td>${s.warning_episodes}/${s.max_warnings}</td>
        <td class="muted">${esc(s.current_problem || "—")}</td>
        <td class="${s.heartbeat_stale ? "verdict-wa" : "muted"}">${s.heartbeat_age_seconds === null ? "never" : s.heartbeat_age_seconds + "s ago"}</td>
        <td class="muted small">${s.last_event ? esc(s.last_event.event_type) : "—"}</td>
        <td><button class="btn btn-sm" data-act="warn" data-user="${s.user_id}">Warn</button>
            <button class="btn btn-sm" data-act="message" data-user="${s.user_id}">Message</button>
            ${s.locked
              ? `<button class="btn btn-sm" data-act="unlock" data-user="${s.user_id}">Unlock</button>`
              : `<button class="btn btn-danger btn-sm" data-act="lock" data-user="${s.user_id}">Lock</button>`}</td>
        </tr>`).join("")}
      </tbody></table>` : '<p class="empty-state">No contestants yet.</p>'}</section>
    ${sel ? `<div class="grid-2">
      <section class="card"><h2>Why ${Math.round(sel.integrity_score)}? — ${esc(sel.display_name)}</h2>
        <p class="muted small">${esc(sel.recommendation)}</p>
        ${sel.score_breakdown.length ? `<table class="data"><thead><tr><th>Episode</th><th>Count</th><th>Points</th></tr></thead><tbody>
          ${sel.score_breakdown.map(ep => `<tr><td>${esc(ep.label)}
            <div class="muted small">${esc(ep.first_at)} UTC · repeat #${ep.repeat_index} · decay ${ep.decay_factor}</div></td>
            <td>${ep.count}</td><td>-${ep.points}</td></tr>`).join("")}
          </tbody></table>` : '<p class="empty-state">No deductions. Clean run.</p>'}
        <p class="muted small">Typing signals: bursts ${sel.typing_summary.typing_burst} ·
          inhuman ${sel.typing_summary.inhuman_typing} · chunks ${sel.typing_summary.code_chunk} ·
          paste ${sel.typing_summary.paste}</p></section>
      <section class="card"><h2>Evidence timeline</h2>
        ${events.length ? `<table class="data"><thead><tr><th>Time</th><th>Event</th><th>Detail</th></tr></thead><tbody>
          ${events.slice(0, 80).map(e => `<tr><td class="muted small">${fmtDate(e.created_at)}</td>
            <td>${esc(e.event_type)} <span class="muted small">${esc(e.severity)}</span></td>
            <td class="muted">${esc(e.detail || "")}</td></tr>`).join("")}
          </tbody></table>` : '<p class="empty-state">No events.</p>'}</section>
    </div>` : ""}`);
    $$("[data-student]").forEach(row => row.onclick = ev => {
      if (ev.target.closest("[data-act]")) return;
      selectedUser = Number(row.dataset.student); render();
    });
    $$("[data-act]").forEach(btn => btn.onclick = async () => {
      const action = btn.dataset.act;
      let body = "";
      if (action === "message" || action === "warn")
        body = prompt(action === "warn" ? "Warning text:" : "Message to student:") || "";
      if (action === "message" && !body) return;
      try {
        await api(`/api/admin/contests/${id}/proctor/${btn.dataset.user}/action`,
          { method: "POST", body: JSON.stringify({ action, body }) });
        toast("Done: " + action); render();
      } catch (e) { toast(e.message, true); }
    });
  };
  await render();
  const timer = setInterval(() => {
    if (!location.hash.startsWith(`#/admin/contests/${id}/proctor`)) {
      clearInterval(timer); return;
    }
    render();
  }, 5000);
}

/* ---------------- router ---------------- */
function setActiveNav() {
  const hash = location.hash || "#/";
  const key = hash.startsWith("#/admin") ? "admin"
    : hash.startsWith("#/contest") ? "contests"
    : hash.startsWith("#/study-plans") ? "plans"
    : hash.startsWith("#/problems") || hash.startsWith("#/problem/") ? "problems"
    : hash.startsWith("#/leaderboard") ? "leaderboard"
    : (hash === "#/" || hash === "#") ? "home" : "";
  $$("#mainNav a").forEach(a => a.classList.toggle("active", a.dataset.nav === key));
}
async function route() {
  setActiveNav();
  const hash = (location.hash || "#/").split("?")[0];
  const problemMatch = hash.match(/^#\/problem\/(.+)$/);
  const editMatch = hash.match(/^#\/admin\/problems\/edit\/(\d+)$/);
  try {
    if (hash === "#/" || hash === "#") await viewHome();
    else if (hash === "#/problems") await viewProblems();
    else if (problemMatch) await viewProblem(decodeURIComponent(problemMatch[1]));
    else if (hash === "#/login") viewAuth("login");
    else if (hash === "#/register") viewAuth("register");
    else if (hash === "#/profile") await viewProfile();
    else if (hash === "#/leaderboard") await viewLeaderboard();
    else if (hash === "#/contests") await viewContests();
    else if (hash.match(/^#\/contest\/(\d+)$/))
      await viewContest(hash.match(/^#\/contest\/(\d+)$/)[1]);
    else if (hash === "#/study-plans") await viewStudyPlans();
    else if (hash.match(/^#\/admin\/contests\/(\d+)\/proctor$/))
      await viewAdminProctorReport(hash.match(/^#\/admin\/contests\/(\d+)\/proctor$/)[1]);
    else if (hash === "#/admin/contests") await viewAdminContests();
    else if (hash === "#/admin/analytics") await viewAdminAnalytics();
    else if (hash === "#/admin") await viewAdminDashboard();
    else if (hash === "#/admin/problems") await viewAdminProblems();
    else if (hash === "#/admin/problems/new") await viewAdminProblemForm(null);
    else if (editMatch) await viewAdminProblemForm(editMatch[1]);
    else if (hash === "#/admin/import") await viewAdminImport();
    else if (hash === "#/admin/users") await viewAdminUsers();
    else {
      appEl.innerHTML = `<div class="empty-state"><h1>404</h1>
        <p>That page is not in the arena.</p>
        <a class="btn btn-primary" href="#/">Go home</a></div>`;
    }
  } catch (e) {
    appEl.innerHTML = `<div class="form-error">${esc(e.message)}</div>`;
  }
  window.scrollTo({ top: 0 });
}
window.addEventListener("hashchange", route);
refreshSession().then(route);
