"use strict";
/* ==========================================================================
   CodeArena v13 — LAB panel (frontend only)
   Studio > Engine group > Lab. 7 tool: Graphs (call graph + CFG) ·
   Code Scan · Notebook · Packages · SQL DB · Py→JS Transpile · Threads.
   Backend: /api/lab/* (contract fixed, dusra agent bana raha hai) — har
   response defensively normalise hota hai, backend na ho (404) to honest
   error dikhta hai, panel kabhi tootta nahi, kuch fake nahi.
   Design: v10.2 Syntax palette + Stripe + frosted glass (lab.css),
   core/engine wali hi spacing scale. Green bilkul nahi.
   Uses app.js globals: getCode, effectiveLanguage, api, esc, toast,
   jumpToLine (core.js/engine.js wala hi pattern). Hidden tests kabhi
   nahi maange jaate — stdin sirf student ka apna #customStdin hai.
   ========================================================================== */
(function () {

const TOOLS = [
  ["graphs", "Graphs"],
  ["scan", "Code Scan"],
  ["notebook", "Notebook"],
  ["packages", "Packages"],
  ["db", "SQL DB"],
  ["transpile", "Py → JS"],
  ["concurrency", "Threads"],
  /* v14 studio2.js wale tool — render CodeArenaStudio2 ko delegate hota hai */
  ["mutation", "Mutation"],
  ["heatmap", "Heatmap"],
  ["semdiff", "Semantic Diff"],
  ["autotest", "Auto Tests"],
  ["typing", "Typing"],
];
const STUDIO2_TOOLS = ["mutation", "heatmap", "semdiff", "autotest", "typing"];
const LANG_LABELS = { python: "Python 3", javascript: "JavaScript (Node)",
  cpp: "C++17", c: "C11", java: "Java" };

/* Module state — panel dobara render ho to inputs/results bache rahein. */
const L = {
  panel: null, tool: "graphs",
  graphMode: "call",            // "call" | "cfg"
  results: {},                  // tool id -> last response
  errors: {},                   // tool id -> error message
  cells: null,                  // notebook cells [{id, code}]
  cellSeq: 0,
  sql: "SELECT name FROM sqlite_master WHERE type = 'table';",
  pkgBusy: {},                  // package name -> "install" | "test"
  pkgMsg: {},                   // package name -> {ok, text}
  pkgLoaded: false,
};

/* ---------------- small helpers (core.js wale pattern par) -------------- */
const escHtml = s => (typeof esc === "function" ? esc(s) : String(s ?? ""));
const q = (sel, root) => (root || L.panel || document).querySelector(sel);
const qa = (sel, root) => [...(root || L.panel || document).querySelectorAll(sel)];
function lang() { try { return effectiveLanguage(); } catch { return "python"; } }
function code() { try { return getCode(); } catch { return ""; } }
function stdinValue() { return document.querySelector("#customStdin")?.value || ""; }
function post(path, body) {
  return api(path, { method: "POST", body: JSON.stringify(body) });
}
function busy(btn, label) {
  if (!btn) return () => {};
  const old = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner"></span> ${escHtml(label)}`;
  return () => { btn.disabled = false; btn.innerHTML = old; };
}
function errHtml(e, what) {
  const hint = e && e.status === 404
    ? " Backend ka /api/lab/* endpoint abhi live nahi lag raha (404) —" +
      " backend ready hote hi ye tool bina change ke chalega."
    : "";
  return `<div class="lab-err"><b>${escHtml(what)} nahi ho paya:</b> ` +
    `${escHtml(e?.message || e)}${escHtml(hint)}</div>`;
}
function noteHtml(note) {
  return note ? `<p class="lab-note"><b>Note:</b> ${escHtml(note)}</p>` : "";
}
function emptyHtml(text) { return `<div class="lab-empty">${escHtml(text)}</div>`; }
function jump(line) {
  if (line && typeof jumpToLine === "function") jumpToLine(Number(line));
}
function preHtml(text, cls = "") {
  return `<pre class="lab-pre ${cls}">${escHtml(text ?? "")}</pre>`;
}

/* ---------------- shell ---------------- */
function render(panel) {
  if (!panel) return;
  L.panel = panel;
  if (!L.cells) {
    L.cells = [
      { id: "c" + (++L.cellSeq), code: "nums = [3, 1, 4, 1, 5, 9]\nprint('total =', sum(nums))" },
      { id: "c" + (++L.cellSeq), code: "nums.sort()\nnums" },
    ];
  }
  panel.innerHTML = `
    <div class="lab-head">
      <div>
        <p class="lab-eyebrow">Studio · Lab</p>
        <h3 class="lab-title">Code <span class="grad">Lab</span></h3>
        <p class="lab-sub">Editor ke code par baarah prayog — graph banao, scan
          karo, notebook chalao, package test karo, SQL ghumao, Python ko
          JavaScript me badlo, threads ki race pakdo, mutation se test parakho,
          heatmap se slow jagah dhoondho aur typing rhythm dekho.</p>
      </div>
      <span class="lab-lang-badge">${escHtml(LANG_LABELS[lang()] || lang())}</span>
    </div>
    <div class="lab-tools" role="tablist" aria-label="Lab tools">
      ${TOOLS.map(([id, label]) =>
        `<button class="lab-tool ${id === L.tool ? "active" : ""}"
           data-lab-tool="${id}" role="tab">${label}</button>`).join("")}
    </div>
    ${TOOLS.map(([id]) =>
      `<section class="lab-section" id="lab-sec-${id}"
         ${id === L.tool ? "" : "hidden"}></section>`).join("")}`;
  qa("[data-lab-tool]").forEach(b => b.onclick = () => showTool(b.dataset.labTool));
  renderGraphs(); renderScan(); renderNotebook(); renderPackages();
  renderDb(); renderTranspile(); renderConcurrency();
  STUDIO2_TOOLS.forEach(renderStudio2);
  if (L.tool === "packages" && !L.pkgLoaded) loadPackages();
}
function showTool(id) {
  L.tool = id;
  qa("[data-lab-tool]").forEach(b =>
    b.classList.toggle("active", b.dataset.labTool === id));
  TOOLS.forEach(([name]) => {
    const s = q("#lab-sec-" + name);
    if (s) s.hidden = name !== id;
  });
  if (id === "packages" && !L.pkgLoaded) loadPackages();
  if (STUDIO2_TOOLS.includes(id)) renderStudio2(id);
}
function renderStudio2(id) {
  const sec = q("#lab-sec-" + id);
  if (!sec) return;
  if (window.CodeArenaStudio2 &&
      typeof window.CodeArenaStudio2.renderTool === "function") {
    window.CodeArenaStudio2.renderTool(id, sec);
  } else {
    sec.innerHTML = emptyHtml(
      "Studio2 panel load nahi hua — page refresh karke dekho.");
  }
}
function toolShell(id, intro, controls, body) {
  return `<p class="lab-intro">${intro}</p>
    <div class="lab-controls">${controls}</div>
    <div id="lab-out-${id}">${body}</div>`;
}
async function runTool(id, btn, label, fn, rerender) {
  const done = busy(btn, label);
  try {
    L.results[id] = await fn();
    L.errors[id] = null;
  } catch (e) {
    L.errors[id] = e;
  } finally {
    done();
    rerender();
  }
}

/* ==========================================================================
   1. GRAPHS — call graph + CFG, SVG render, node click = editor line jump
   ========================================================================== */
function renderGraphs() {
  const sec = q("#lab-sec-graphs");
  if (!sec) return;
  const res = L.results.graphs;
  sec.innerHTML = toolShell("graphs",
    "Kaun kisko call karta hai (Call Graph) aur code ka flow kahan-kahan " +
    "mudta hai (CFG) — dono tasveer me. Node par click karo, editor usi line par jayega.",
    `<button class="btn btn-primary btn-sm" id="labGraphsBtn">Graph banao</button>
     <span class="lab-seg" role="tablist" aria-label="Graph type">
       <button class="lab-seg-btn ${L.graphMode === "call" ? "active" : ""}"
         data-graph-mode="call">Call Graph</button>
       <button class="lab-seg-btn ${L.graphMode === "cfg" ? "active" : ""}"
         data-graph-mode="cfg">CFG</button>
     </span>`,
    L.errors.graphs ? errHtml(L.errors.graphs, "Graph")
      : res ? graphsHtml(res)
      : emptyHtml("“Graph banao” dabao — editor ke current code ka graph yahin banega."));
  q("#labGraphsBtn").onclick = ev => runTool("graphs", ev.currentTarget, "Graph ban raha hai…",
    () => post("/api/lab/graphs", { code: code(), language: lang() }), renderGraphs);
  qa("[data-graph-mode]", sec).forEach(b => b.onclick = () => {
    L.graphMode = b.dataset.graphMode; renderGraphs();
  });
  qa(".lab-node", sec).forEach(n => n.onclick = () => jump(n.dataset.line));
}
function graphsHtml(res) {
  const g = (L.graphMode === "call" ? res.call_graph : res.cfg) || {};
  const nodes = Array.isArray(g.nodes) ? g.nodes : [];
  const edges = Array.isArray(g.edges) ? g.edges : [];
  let html = "";
  if (res.error) html += `<div class="lab-err">${escHtml(res.error)}</div>`;
  if (!nodes.length) {
    html += emptyHtml(L.graphMode === "call"
      ? "Call graph khaali hai — code me koi function call nahi mila."
      : "CFG khaali hai — is code me flow blocks nahi bane.");
  } else {
    html += `<div class="lab-graph-wrap">${graphSvg(nodes, edges)}</div>
      <p class="lab-note">${nodes.length} node · ${edges.length} edge — ` +
      `node par click karne se editor us line par jump karega (jahan line hai).</p>`;
  }
  return html + noteHtml(res.note);
}
function graphSvg(nodes, edges) {
  const byId = new Map(nodes.map(n => [String(n.id), n]));
  const kids = new Map(), indeg = new Map(nodes.map(n => [String(n.id), 0]));
  edges.forEach(e => {
    const f = String(e.from), t = String(e.to);
    if (!byId.has(f) || !byId.has(t)) return;
    if (!kids.has(f)) kids.set(f, []);
    kids.get(f).push(t);
    indeg.set(t, indeg.get(t) + 1);
  });
  /* layered layout: BFS depth = row, row ke andar order = column */
  const depth = new Map();
  let frontier = nodes.filter(n => indeg.get(String(n.id)) === 0)
    .map(n => String(n.id));
  if (!frontier.length) frontier = [String(nodes[0].id)];
  frontier.forEach(id => depth.set(id, 0));
  for (let d = 0; frontier.length && d < 40; d++) {
    const next = [];
    frontier.forEach(id => (kids.get(id) || []).forEach(k => {
      if (!depth.has(k)) { depth.set(k, d + 1); next.push(k); }
    }));
    frontier = next;
  }
  nodes.forEach(n => { if (!depth.has(String(n.id))) depth.set(String(n.id), 0); });
  const rows = new Map();
  nodes.forEach(n => {
    const d = depth.get(String(n.id));
    if (!rows.has(d)) rows.set(d, []);
    rows.get(d).push(n);
  });
  const NW = 156, NH = 40, GX = 34, GY = 58, PAD = 18;
  const maxCols = Math.max(...[...rows.values()].map(r => r.length));
  const maxRow = Math.max(...rows.keys());
  const W = PAD * 2 + maxCols * NW + (maxCols - 1) * GX;
  const H = PAD * 2 + (maxRow + 1) * NH + maxRow * GY;
  const pos = new Map();
  rows.forEach((row, d) => {
    const rowW = row.length * NW + (row.length - 1) * GX;
    row.forEach((n, i) => pos.set(String(n.id), {
      x: (W - rowW) / 2 + i * (NW + GX), y: PAD + d * (NH + GY),
    }));
  });
  const KIND = { function: "#1d6ff2", method: "#1d6ff2", class: "#7c3aed",
    module: "#0a2540", condition: "#d97706", branch: "#d97706",
    loop: "#06b6d4", return: "#0891b2", block: "#425466" };
  const edgeSvg = edges.map(e => {
    const a = pos.get(String(e.from)), b = pos.get(String(e.to));
    if (!a || !b) return "";
    const x1 = a.x + NW / 2, y1 = a.y + NH, x2 = b.x + NW / 2, y2 = b.y;
    const my = (y1 + y2) / 2;
    const label = e.label
      ? `<text class="lab-edge-label" x="${(x1 + x2) / 2 + 6}" y="${my}">${escHtml(e.label)}</text>`
      : "";
    return `<path class="lab-edge" marker-end="url(#labArrow)"
      d="M ${x1} ${y1} C ${x1} ${my}, ${x2} ${my}, ${x2} ${y2 - 3}"/>${label}`;
  }).join("");
  const nodeSvg = nodes.map(n => {
    const p = pos.get(String(n.id));
    const color = KIND[String(n.kind || "").toLowerCase()] || "#425466";
    const label = String(n.label ?? n.id);
    const short = label.length > 20 ? label.slice(0, 19) + "…" : label;
    const sub = [n.kind, n.line ? "line " + n.line : ""].filter(Boolean).join(" · ");
    return `<g class="lab-node" data-line="${escHtml(n.line ?? "")}"
        transform="translate(${p.x},${p.y})">
      <rect width="${NW}" height="${NH}" rx="11" fill="rgba(255,255,255,.92)"
        stroke="${color}" stroke-width="1.6"/>
      <rect width="5" height="${NH}" rx="2.5" fill="${color}"/>
      <text class="lab-node-label" x="${NW / 2 + 3}" y="${sub ? 18 : 25}"
        text-anchor="middle">${escHtml(short)}</text>
      ${sub ? `<text class="lab-node-sub" x="${NW / 2 + 3}" y="32"
        text-anchor="middle">${escHtml(sub)}</text>` : ""}
      <title>${escHtml(label)}${n.line ? " — line " + escHtml(n.line) : ""}</title>
    </g>`;
  }).join("");
  return `<svg class="lab-graph" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}"
      role="img" aria-label="Code graph">
    <defs><marker id="labArrow" viewBox="0 0 10 10" refX="8" refY="5"
      markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="rgba(10,37,64,.55)"/></marker></defs>
    ${edgeSvg}${nodeSvg}</svg>`;
}

/* ==========================================================================
   2. CODE SCAN — score ring + severity findings, click = line jump
   ========================================================================== */
function renderScan() {
  const sec = q("#lab-sec-scan");
  if (!sec) return;
  const res = L.results.scan;
  sec.innerHTML = toolShell("scan",
    "Code ki sehat ka report card — score ke saath har dikkat, uski line aur " +
    "sudhaar ka sujhaav. Finding par click karo, editor wahi line dikhayega.",
    `<button class="btn btn-primary btn-sm" id="labScanBtn">Scan karo</button>`,
    L.errors.scan ? errHtml(L.errors.scan, "Scan")
      : res ? scanHtml(res)
      : emptyHtml("“Scan karo” dabao — editor ke current code ki jaanch hogi."));
  q("#labScanBtn").onclick = ev => runTool("scan", ev.currentTarget, "Scan ho raha hai…",
    () => post("/api/lab/scan", { code: code(), language: lang() }), renderScan);
  qa(".lab-finding", sec).forEach(f => f.onclick = () => jump(f.dataset.line));
}
function scanHtml(res) {
  const findings = Array.isArray(res.findings) ? res.findings : [];
  const score = typeof res.score === "number" ? Math.max(0, Math.min(100, res.score)) : null;
  const sevCount = s => findings.filter(f =>
    String(f.severity || "").toLowerCase() === s).length;
  let html = `<div class="lab-card lab-scan-top">`;
  if (score !== null) {
    const R = 34, C = 2 * Math.PI * R;
    const color = score >= 80 ? "#06b6d4" : score >= 50 ? "#d97706" : "#e11d48";
    html += `<div class="lab-ring">
      <svg width="88" height="88" viewBox="0 0 88 88">
        <circle cx="44" cy="44" r="${R}" fill="none" stroke="rgba(10,37,64,.10)" stroke-width="9"/>
        <circle cx="44" cy="44" r="${R}" fill="none" stroke="${color}" stroke-width="9"
          stroke-linecap="round" stroke-dasharray="${C}"
          stroke-dashoffset="${C * (1 - score / 100)}"
          transform="rotate(-90 44 44)"/>
      </svg>
      <span class="lab-ring-num">${Math.round(score)}</span>
      <span class="lab-ring-cap">score / 100</span></div>`;
  }
  html += `<div class="lab-scan-meta">
      ${res.summary ? `<p class="lab-summary">${escHtml(res.summary)}</p>` : ""}
      <p class="lab-note">${findings.length} finding —
        <b class="lab-sev-high-t">${sevCount("high")} high</b> ·
        <b class="lab-sev-medium-t">${sevCount("medium")} medium</b> ·
        <b class="lab-sev-low-t">${sevCount("low")} low</b></p>
    </div></div>`;
  if (!findings.length) {
    html += emptyHtml("Koi finding nahi — code saaf lag raha hai. Badhiya!");
  } else {
    html += `<div class="lab-findings">${findings.map(f => {
      const sev = String(f.severity || "low").toLowerCase();
      return `<button class="lab-finding sev-${escHtml(sev)}" data-line="${escHtml(f.line ?? "")}">
        <span class="lab-sev sev-${escHtml(sev)}">${escHtml(sev)}</span>
        <span class="lab-finding-main">
          <b>${escHtml(f.title || f.rule || "Finding")}</b>
          ${f.line ? `<span class="lab-line-tag">line ${escHtml(f.line)}</span>` : ""}
          ${f.detail ? `<span class="lab-finding-detail">${escHtml(f.detail)}</span>` : ""}
          ${f.suggestion ? `<span class="lab-finding-fix">Sujhaav: ${escHtml(f.suggestion)}</span>` : ""}
        </span></button>`;
    }).join("")}</div>`;
  }
  return html + noteHtml(res.note);
}

/* ==========================================================================
   3. NOTEBOOK — cells add/delete, Run All, variables table
   ========================================================================== */
function renderNotebook() {
  const sec = q("#lab-sec-notebook");
  if (!sec) return;
  const res = L.results.notebook;
  const outById = {};
  (res?.cells || []).forEach(c => { outById[c.id] = c; });
  sec.innerHTML = toolShell("notebook",
    "Chhote-chhote Python cell, ek ke baad ek — variables agle cell me bhi " +
    "zinda rehte hain, bilkul Jupyter ki tarah. Aakhri line sirf expression ho to uski value dikhti hai.",
    `<button class="btn btn-primary btn-sm" id="labNbRun">Run All</button>
     <button class="btn btn-ghost btn-sm" id="labNbAdd">+ Cell jodo</button>`,
    `${L.errors.notebook ? errHtml(L.errors.notebook, "Notebook") : ""}
     <div class="lab-cells">${L.cells.map((c, i) => {
       const out = outById[c.id];
       const rows = Math.max(2, c.code.split("\n").length);
       return `<div class="lab-cell">
         <div class="lab-cell-head">
           <span class="lab-cell-num">In [${i + 1}]</span>
           <button class="lab-cell-del" data-del="${c.id}" title="Cell hatao"
             ${L.cells.length <= 1 ? "disabled" : ""}>✕</button>
         </div>
         <textarea class="lab-code-input" data-cell="${c.id}" rows="${rows}"
           spellcheck="false" aria-label="Notebook cell ${i + 1}">${escHtml(c.code)}</textarea>
         ${out ? `<div class="lab-cell-out">
           ${out.output ? preHtml(out.output) : ""}
           ${out.result !== null && out.result !== undefined && out.result !== ""
             ? `<div class="lab-cell-result">${escHtml(out.result)}</div>` : ""}
           ${out.error ? `<div class="lab-err">${escHtml(out.error)}</div>` : ""}
         </div>` : ""}
       </div>`;
     }).join("")}</div>
     ${res?.variables?.length ? `<div class="lab-card">
       <h4>Variables</h4>
       <div class="lab-table-wrap"><table class="lab-table">
         <thead><tr><th>Naam</th><th>Type</th><th>Value</th></tr></thead>
         <tbody>${res.variables.map(v => `<tr>
           <td class="lab-mono"><b>${escHtml(v.name)}</b></td>
           <td>${escHtml(v.type)}</td>
           <td class="lab-mono">${escHtml(v.repr)}</td></tr>`).join("")}
         </tbody></table></div></div>` : ""}
     ${noteHtml(res?.note)}`);
  const syncCells = () => qa("[data-cell]", sec).forEach(t => {
    const cell = L.cells.find(c => c.id === t.dataset.cell);
    if (cell) cell.code = t.value;
  });
  qa("[data-cell]", sec).forEach(t => t.oninput = syncCells);
  qa("[data-del]", sec).forEach(b => b.onclick = () => {
    syncCells();
    L.cells = L.cells.filter(c => c.id !== b.dataset.del);
    renderNotebook();
  });
  q("#labNbAdd").onclick = () => {
    syncCells();
    L.cells.push({ id: "c" + (++L.cellSeq), code: "" });
    renderNotebook();
    const areas = qa("[data-cell]", sec);
    areas[areas.length - 1]?.focus();
  };
  q("#labNbRun").onclick = ev => {
    syncCells();
    runTool("notebook", ev.currentTarget, "Cells chal rahe hain…",
      () => post("/api/lab/notebook/run",
        { cells: L.cells.map(c => ({ id: c.id, code: c.code })) }),
      renderNotebook);
  };
}

/* ==========================================================================
   4. PACKAGES — list, install, editor code ke saath test
   ========================================================================== */
function renderPackages() {
  const sec = q("#lab-sec-packages");
  if (!sec) return;
  const res = L.results.packages;
  const pkgs = Array.isArray(res?.packages) ? res.packages : null;
  sec.innerHTML = toolShell("packages",
    "Lab ke liye uplabdh Python package — Install karo, phir Test dabakar " +
    "dekho ki editor wala code us package ke saath chalta hai ya nahi.",
    `<button class="btn btn-ghost btn-sm" id="labPkgRefresh">List refresh karo</button>`,
    L.errors.packages ? errHtml(L.errors.packages, "Package list")
      : !pkgs ? `<div class="lab-loading"><span class="lab-spinner"></span>
          Package list aa rahi hai…</div>`
      : !pkgs.length ? emptyHtml("Abhi koi package uplabdh nahi hai.")
      : `<div class="lab-pkg-grid">${pkgs.map(p => {
          const msg = L.pkgMsg[p.name];
          const busyWhat = L.pkgBusy[p.name];
          return `<div class="lab-card lab-pkg">
            <div class="lab-pkg-head">
              <b class="lab-mono">${escHtml(p.name)}</b>
              ${p.version ? `<span class="lab-tag">${escHtml(p.version)}</span>` : ""}
              <span class="lab-tag ${p.installed ? "lab-tag-ok" : "lab-tag-soft"}">
                ${p.installed ? "installed" : "not installed"}</span>
            </div>
            ${p.description ? `<p class="lab-pkg-desc">${escHtml(p.description)}</p>` : ""}
            <div class="lab-row">
              <button class="btn btn-ghost btn-sm" data-pkg-install="${escHtml(p.name)}"
                ${busyWhat ? "disabled" : ""}>
                ${busyWhat === "install" ? `<span class="spinner"></span> Install ho raha hai…`
                  : p.installed ? "Dobara install" : "Install"}</button>
              <button class="btn btn-primary btn-sm" data-pkg-test="${escHtml(p.name)}"
                ${busyWhat ? "disabled" : ""}>
                ${busyWhat === "test" ? `<span class="spinner"></span> Test chal raha hai…`
                  : "Test"}</button>
            </div>
            ${msg ? `<div class="${msg.ok ? "lab-ok" : "lab-err"}">${escHtml(msg.text)}</div>
              ${msg.output ? preHtml(msg.output, "lab-pre-sm") : ""}` : ""}
          </div>`;
        }).join("")}</div>${noteHtml(res.note)}`);
  q("#labPkgRefresh").onclick = () => { L.pkgLoaded = false; loadPackages(true); };
  qa("[data-pkg-install]", sec).forEach(b => b.onclick = () =>
    pkgAction(b.dataset.pkgInstall, "install"));
  qa("[data-pkg-test]", sec).forEach(b => b.onclick = () =>
    pkgAction(b.dataset.pkgTest, "test"));
}
async function loadPackages(force) {
  if (L.pkgLoaded && !force) return;
  L.pkgLoaded = true;
  try {
    L.results.packages = await post("/api/lab/packages", { action: "list" });
    L.errors.packages = null;
  } catch (e) {
    L.errors.packages = e;
    L.pkgLoaded = false;   /* agli baar khulne par phir koshish */
  }
  if (L.panel && q("#lab-sec-packages")) renderPackages();
}
async function pkgAction(name, action) {
  L.pkgBusy[name] = action;
  renderPackages();
  try {
    const body = action === "install"
      ? { action: "install", package: name }
      : { action: "test", package: name, code: code() };
    const res = await post("/api/lab/packages", body);
    if (action === "install") {
      const ok = res.installed !== false && !res.error;
      L.pkgMsg[name] = {
        ok,
        text: ok
          ? `${name}${res.version ? " " + res.version : ""} install ho gaya.`
          : `Install nahi ho paya: ${res.error || "unknown error"}`,
        output: res.output || "",
      };
      if (ok) toast(name + " install ho gaya.");
      L.pkgLoaded = false;
      await loadPackages(true);
    } else {
      L.pkgMsg[name] = {
        ok: !!res.ok,
        text: res.ok ? "Test pass — editor wala code package ke saath chal gaya."
          : `Test fail: ${res.error || "output dekho"}`,
        output: res.output || "",
      };
    }
  } catch (e) {
    L.pkgMsg[name] = { ok: false,
      text: (action === "install" ? "Install" : "Test") +
        " nahi ho paya: " + (e.message || e) +
        (e.status === 404 ? " (/api/lab/* backend abhi live nahi)" : "") };
  } finally {
    delete L.pkgBusy[name];
    renderPackages();
  }
}

/* ==========================================================================
   5. SQL DB — query, sample DB reset, result table, schema, EXPLAIN plan
   ========================================================================== */
function renderDb() {
  const sec = q("#lab-sec-db");
  if (!sec) return;
  const res = L.results.db;
  sec.innerHTML = toolShell("db",
    "Sample database par asal SQL chalao — result table, schema aur query " +
    "plan sab saamne. Galti ho jaye to Reset se sample DB fresh ho jayega.",
    `<button class="btn btn-primary btn-sm" id="labDbRun">Query chalao</button>
     <button class="btn btn-ghost btn-sm" id="labDbReset">Sample DB reset</button>`,
    `<textarea class="lab-code-input lab-sql" id="labSql" rows="3" spellcheck="false"
       aria-label="SQL query" placeholder="SELECT ...">${escHtml(L.sql)}</textarea>
     ${L.errors.db ? errHtml(L.errors.db, "Query") : res ? dbHtml(res) : ""}`);
  const sqlBox = q("#labSql");
  sqlBox.oninput = () => { L.sql = sqlBox.value; };
  q("#labDbRun").onclick = ev => {
    L.sql = sqlBox.value;
    runTool("db", ev.currentTarget, "Query chal rahi hai…",
      () => post("/api/lab/db", { sql: L.sql, reset: false }), renderDb);
  };
  q("#labDbReset").onclick = ev =>
    runTool("db", ev.currentTarget, "Reset ho raha hai…",
      () => post("/api/lab/db", { sql: "", reset: true }), renderDb);
}
function dbHtml(res) {
  let html = "";
  if (res.error) html += `<div class="lab-err">${escHtml(res.error)}</div>`;
  if (res.message) html += `<div class="lab-ok">${escHtml(res.message)}</div>`;
  const cols = Array.isArray(res.columns) ? res.columns : [];
  const rows = Array.isArray(res.rows) ? res.rows : [];
  const schema = Array.isArray(res.schema) ? res.schema : [];
  html += `<div class="lab-db-grid">
    <div class="lab-card">
      <h4>Result${typeof res.rowcount === "number"
        ? ` <span class="lab-dim">· ${res.rowcount} row</span>` : ""}</h4>
      ${cols.length ? `<div class="lab-table-wrap"><table class="lab-table">
        <thead><tr>${cols.map(c => `<th>${escHtml(c)}</th>`).join("")}</tr></thead>
        <tbody>${rows.map(r => `<tr>${cols.map((c, i) =>
          `<td class="lab-mono">${escHtml(Array.isArray(r) ? r[i] : r?.[c])}</td>`).join("")}
          </tr>`).join("")}</tbody></table></div>`
        : emptyHtml("Is query ka koi tabular result nahi aaya.")}
      ${res.plan ? `<h4 class="lab-plan-head">Query plan (EXPLAIN)</h4>
        ${preHtml(Array.isArray(res.plan) ? res.plan.join("\n") : res.plan, "lab-pre-sm")}` : ""}
    </div>
    <div class="lab-card">
      <h4>Schema</h4>
      ${schema.length ? schema.map(t => `<div class="lab-schema-table">
          <b class="lab-mono">${escHtml(t.table)}</b>
          <ul>${(t.columns || []).map(c =>
            `<li><span class="lab-mono">${escHtml(c.name)}</span>
             <span class="lab-dim">${escHtml(c.type || "")}</span></li>`).join("")}
          </ul></div>`).join("")
        : emptyHtml("Schema abhi nahi aaya — query chalao ya DB reset karo.")}
    </div>
  </div>`;
  return html + noteHtml(res.note);
}

/* ==========================================================================
   6. TRANSPILE — Python → JavaScript, coverage, dono output side-by-side
   ========================================================================== */
function renderTranspile() {
  const sec = q("#lab-sec-transpile");
  if (!sec) return;
  const res = L.results.transpile;
  sec.innerHTML = toolShell("transpile",
    "Editor ka Python code JavaScript me badlo — kitna hissa badla (coverage), " +
    "kya nahi badla, aur dono ka output milta hai ya nahi, sab saaf dikhega. " +
    "Input Terminal tab wala custom stdin jayega.",
    `<button class="btn btn-primary btn-sm" id="labTpBtn">JavaScript me badlo</button>`,
    L.errors.transpile ? errHtml(L.errors.transpile, "Transpile")
      : res ? transpileHtml(res)
      : emptyHtml("“JavaScript me badlo” dabao — Python code ka JS roop yahin aayega."));
  q("#labTpBtn").onclick = ev => runTool("transpile", ev.currentTarget, "Badal raha hai…",
    () => post("/api/lab/transpile", { code: code(), stdin: stdinValue() }),
    renderTranspile);
  qa(".lab-unsupported", sec).forEach(u => u.onclick = () => jump(u.dataset.line));
}
function transpileHtml(res) {
  let html = "";
  if (res.error) html += `<div class="lab-err">${escHtml(res.error)}</div>`;
  const pct = typeof res.coverage_pct === "number"
    ? Math.max(0, Math.min(100, res.coverage_pct)) : null;
  html += `<div class="lab-row lab-tp-meta">
    ${pct !== null ? `<span class="lab-coverage">
      <span class="lab-coverage-track"><i style="width:${pct}%"></i></span>
      <b>${Math.round(pct)}% coverage</b></span>` : ""}
    ${res.match === true ? `<span class="lab-tag lab-tag-ok">Output match ✓</span>`
      : res.match === false ? `<span class="lab-tag lab-tag-warn">Output alag hai</span>` : ""}
  </div>`;
  if (res.javascript) {
    html += `<div class="lab-card"><h4>JavaScript</h4>${preHtml(res.javascript)}</div>`;
  }
  const unsupported = Array.isArray(res.unsupported) ? res.unsupported : [];
  if (unsupported.length) {
    html += `<div class="lab-card"><h4>Jo nahi badla (${unsupported.length})</h4>
      <div class="lab-findings">${unsupported.map(u =>
        `<button class="lab-finding sev-medium lab-unsupported" data-line="${escHtml(u.line ?? "")}">
          <span class="lab-sev sev-medium">unsupported</span>
          <span class="lab-finding-main"><b class="lab-mono">${escHtml(u.construct || "")}</b>
          ${u.line ? `<span class="lab-line-tag">line ${escHtml(u.line)}</span>` : ""}
          </span></button>`).join("")}</div></div>`;
  }
  if (res.python_output !== undefined || res.js_output !== undefined) {
    html += `<div class="lab-grid-2">
      <div class="lab-card"><h4>Python output</h4>
        ${preHtml(res.python_output ?? "(koi output nahi)", "lab-pre-sm")}</div>
      <div class="lab-card"><h4>JavaScript output</h4>
        ${preHtml(res.js_output ?? "(koi output nahi)", "lab-pre-sm")}</div>
    </div>`;
  }
  return html + noteHtml(res.note);
}

/* ==========================================================================
   7. CONCURRENCY — thread timeline lanes + race warnings
   ========================================================================== */
function renderConcurrency() {
  const sec = q("#lab-sec-concurrency");
  if (!sec) return;
  const res = L.results.concurrency;
  sec.innerHTML = toolShell("concurrency",
    "Threads asal me kab-kab chale, timeline par dekho — aur jahan do thread " +
    "ek hi variable se takraye (race), wahan warning milegi. " +
    "Input Terminal tab wala custom stdin jayega.",
    `<button class="btn btn-primary btn-sm" id="labCcBtn">Threads chalao</button>`,
    L.errors.concurrency ? errHtml(L.errors.concurrency, "Thread run")
      : res ? concurrencyHtml(res)
      : emptyHtml("“Threads chalao” dabao — editor ke code ke threads ki timeline yahin banegi."));
  q("#labCcBtn").onclick = ev => runTool("concurrency", ev.currentTarget, "Threads chal rahe hain…",
    () => post("/api/lab/concurrency", { code: code(), stdin: stdinValue() }),
    renderConcurrency);
  qa(".lab-event-dot", sec).forEach(d => d.onclick = () => jump(d.dataset.line));
}
function concurrencyHtml(res) {
  let html = "";
  if (res.error) html += `<div class="lab-err">${escHtml(res.error)}</div>`;
  const threads = Array.isArray(res.threads) ? res.threads : [];
  const events = Array.isArray(res.events) ? res.events : [];
  const races = Array.isArray(res.races) ? res.races : [];
  if (races.length) {
    html += `<div class="lab-races">${races.map(r => `<div class="lab-race">
      <b>Race warning — <span class="lab-mono">${escHtml(r.variable || "")}</span></b>
      ${r.threads?.length ? `<span class="lab-dim">threads: ${escHtml(
        (Array.isArray(r.threads) ? r.threads : [r.threads]).join(", "))}</span>` : ""}
      ${r.detail ? `<p>${escHtml(r.detail)}</p>` : ""}
    </div>`).join("")}</div>`;
  }
  if (threads.length || events.length) {
    const maxT = Math.max(1, ...events.map(e => Number(e.t_ms) || 0));
    const lanes = threads.length ? threads
      : [...new Set(events.map(e => e.thread))].map((t, i) => ({ id: t, name: t }));
    html += `<div class="lab-card"><h4>Thread timeline
        <span class="lab-dim">· 0 → ${Math.round(maxT)} ms · dot par click = line jump</span></h4>
      <div class="lab-lanes">${lanes.map((t, li) => {
        const mine = events.filter(e =>
          String(e.thread) === String(t.id) || String(e.thread) === String(t.name));
        return `<div class="lab-lane">
          <span class="lab-lane-name" title="${escHtml(t.name ?? t.id)}">
            ${escHtml(t.name ?? t.id)}</span>
          <span class="lab-lane-track">${mine.map(e => {
            const left = Math.min(100, (Number(e.t_ms) || 0) / maxT * 100);
            return `<button class="lab-event-dot lane-${li % 4}"
              style="left:${left}%" data-line="${escHtml(e.line ?? "")}"
              title="${escHtml(e.event || "")}${e.line ? " · line " + escHtml(e.line) : ""} · ${escHtml(e.t_ms)} ms${e.detail ? " — " + escHtml(e.detail) : ""}"></button>`;
          }).join("")}</span>
        </div>`;
      }).join("")}</div>
      ${events.length ? `<div class="lab-events">${events.slice(0, 60).map(e =>
        `<span class="lab-event-chip"><b>${escHtml(e.t_ms)} ms</b>
          ${escHtml(e.thread)} · ${escHtml(e.event || "")}${e.line
            ? ` · line ${escHtml(e.line)}` : ""}${e.detail
            ? ` — ${escHtml(e.detail)}` : ""}</span>`).join("")}
        ${events.length > 60 ? `<span class="lab-dim">…aur ${events.length - 60} event</span>` : ""}
      </div>` : ""}
    </div>`;
  } else if (!res.error) {
    html += emptyHtml("Koi thread event nahi mila — code me threading use karke dekho.");
  }
  if (res.output) {
    html += `<div class="lab-card"><h4>Output</h4>${preHtml(res.output, "lab-pre-sm")}</div>`;
  }
  return html + noteHtml(res.note);
}

window.LabStudio = { render, showTool };
})();
