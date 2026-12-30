"use strict";
/* ==========================================================================
   CodeArena v12 — COMPILER ENGINE panel (frontend only)
   Assembly mapping · Optimization levels · Sanitizers · Coverage+Profiler ·
   WebAssembly (browser me asal instantiate + call) · Judge Engine status.
   Studio subtab "Engine" (core.js) yahan delegate karta hai:
   window.EngineStudio.render(panelEl).
   Design: v10.2 Syntax palette + Stripe layout + frosted glass (engine.css),
   blue/cyan/violet — green bilkul nahi. Backend: /api/engine/* (contract
   fixed); har response defensively normalise hota hai, error/404 par honest
   message dikhta hai, kuch bhi fake nahi. Hidden tests kabhi nahi maange
   jaate — stdin sirf student ka apna #customStdin hai.
   Uses app.js globals: state, getCode, effectiveLanguage, api, esc, toast,
   jumpToLine (core.js wala hi pattern).
   ========================================================================== */
(function () {

const TABS = [
  ["assembly", "Assembly"],
  ["optimize", "Optimization"],
  ["sanitize", "Sanitizers"],
  ["profile", "Coverage + Profiler"],
  ["wasm", "WebAssembly"],
  ["judge", "Judge Engine"],
];
const LANG_LABELS = { python: "Python 3", javascript: "JavaScript (Node)",
  cpp: "C++17", c: "C11", java: "Java" };

/* Module state — panel dobara mount ho to results/inputs bache rahein. */
const E = {
  panel: null, tab: "assembly", opt: "O0",
  status: null, statusErr: null, statusLoading: false,
  results: {},            // section id -> {res, lang}
  wasm: null,             // {res, bytes, instance, instErr, instantiating}
  wasmArgs: {},           // export name -> [string,...]
  wasmResults: {},        // export name -> {ok, text}
};

/* ---------------- small helpers (apne, core.js ke global nahi hain) ------ */
const escHtml = s => (typeof esc === "function" ? esc(s) : String(s ?? ""));
const q = (sel, root) => (root || E.panel || document).querySelector(sel);
const qa = (sel, root) => [...(root || E.panel || document).querySelectorAll(sel)];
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
    ? " Backend ka /api/engine/* endpoint abhi live nahi lag raha (404) —" +
      " backend ready hote hi ye panel bina change ke chalega."
    : "";
  return `<div class="eng-err"><b>${escHtml(what)} nahi ho paya:</b> ` +
    `${escHtml(e?.message || e)}${escHtml(hint)}</div>`;
}
function loadingHtml(text) {
  return `<div class="eng-loading"><span class="eng-spinner"></span>` +
    `<span>${escHtml(text)}</span></div>`;
}
function emptyHtml(text) { return `<div class="eng-empty">${escHtml(text)}</div>`; }
function noteHtml(note) {
  return note ? `<p class="eng-note"><b>Note:</b> ${escHtml(note)}</p>` : "";
}
function isNum(v) { return typeof v === "number" && isFinite(v); }
function fmtMs(v) {
  if (!isNum(v)) return "—";
  return (v < 10 ? v.toFixed(2) : v < 100 ? v.toFixed(1) : Math.round(v)) + " ms";
}
function fmtBytes(v) {
  if (!isNum(v)) return "—";
  if (v < 1024) return Math.round(v) + " B";
  if (v < 1024 * 1024) return (v / 1024).toFixed(1) + " KB";
  return (v / (1024 * 1024)).toFixed(2) + " MB";
}
function fmtInt(v) { return isNum(v) ? Math.round(v).toLocaleString("en-IN") : "—"; }
function downloadBlob(name, blob) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}
async function copyText(text, label) {
  try { await navigator.clipboard.writeText(text); toast(label + " copy ho gaya."); }
  catch { toast("Copy nahi ho paya — manually select karke copy karo.", true); }
}
function stdinHint() {
  const s = stdinValue();
  return `<span class="eng-chip eng-chip-soft" title="Workspace ke custom input se">` +
    `stdin: ${s ? escHtml(s.length + " chars custom input") : "khaali (custom input)"}</span>`;
}

/* ---------------- shell ---------------- */
function render(panel) {
  if (!panel) return;
  E.panel = panel;
  panel.innerHTML = `
    <div class="eng-head">
      <div class="eng-head-main">
        <p class="eng-eyebrow">Compiler Engine</p>
        <h3 class="eng-title">Code ke <span class="grad">andar</span> kya hota hai</h3>
        <p class="eng-sub">Assembly, optimization, sanitizers, coverage aur
          WebAssembly — editor wala hi code, asal compiler se.</p>
      </div>
      <div class="eng-head-side">
        <span class="eng-lang-badge" id="engLangBadge"></span>
        <div class="eng-status-chips" id="engStatusChips"></div>
        <button class="btn btn-ghost btn-sm" data-eng-action="refresh-status"
          title="Judge engine status refresh karo">Status refresh</button>
      </div>
    </div>
    <div class="eng-tabs" role="tablist">
      ${TABS.map(([id, label]) =>
        `<button class="eng-tab ${id === E.tab ? "active" : ""}" role="tab"
           data-eng-action="tab" data-eng-tab="${id}">${label}</button>`).join("")}
    </div>
    ${TABS.map(([id]) => `
      <section class="eng-section" id="eng-section-${id}" ${id === E.tab ? "" : "hidden"}>
        ${sectionHead(id)}
        <div class="eng-body" id="eng-body-${id}"></div>
      </section>`).join("")}`;
  wire(panel);
  paintLangBadge();
  paintStatusChips();
  /* purane results wapas dikhao (panel dobara mount hua ho to) */
  for (const [id] of TABS) {
    if (id === "judge") { renderJudge(); continue; }
    const saved = E.results[id];
    if (saved) paintResult(id, saved.res);
    else setBody(id, emptyHtml(emptyText(id)));
  }
  if (E.wasm?.res) paintResult("wasm", E.wasm.res);
  loadStatus(false);
}

function sectionHead(id) {
  const heads = {
    assembly: `
      <div class="eng-controls">
        <label class="eng-ctl-label">Optimization
          <select class="input eng-select" id="engOptSelect">
            ${["O0", "O1", "O2", "O3"].map(o =>
              `<option value="${o}" ${o === E.opt ? "selected" : ""}>-${o}</option>`).join("")}
          </select></label>
        <button class="btn btn-primary btn-sm" data-eng-action="run-assembly">
          Assembly banao</button>
        <span class="eng-hint">Source line par click = editor me wahi line.
          -O0 par mapping sabse saaf dikhti hai.</span>
      </div>`,
    optimize: `
      <div class="eng-controls">
        <button class="btn btn-primary btn-sm" data-eng-action="run-optimize">
          -O0 se -O3 tak compare karo</button>
        ${stdinHint()}
        <span class="eng-hint">Har level par compile time, run time, binary
          size aur instruction count asal me measure hoga.</span>
      </div>`,
    sanitize: `
      <div class="eng-controls">
        <button class="btn btn-primary btn-sm" data-eng-action="run-sanitize">
          Sanitizers chalao</button>
        ${stdinHint()}
        <span class="eng-hint">AddressSanitizer + UndefinedBehaviorSanitizer
          type checks — memory galtiyan aur UB pakde jayenge.</span>
      </div>`,
    profile: `
      <div class="eng-controls">
        <button class="btn btn-primary btn-sm" data-eng-action="run-profile">
          Coverage + profile chalao</button>
        ${stdinHint()}
        <span class="eng-hint">Kaunsi line kitni baar chali, kaunsa function
          sabse zyada time kha raha hai.</span>
      </div>`,
    wasm: `
      <div class="eng-controls">
        <button class="btn btn-primary btn-sm" data-eng-action="run-wasm">
          WebAssembly compile karo</button>
        <span class="eng-hint">Compile hua .wasm yahi browser me instantiate
          hoga — exports ko number dekar asal call karke dekho.</span>
      </div>`,
    judge: `
      <div class="eng-controls">
        <button class="btn btn-ghost btn-sm" data-eng-action="refresh-status">
          Status refresh karo</button>
        <span class="eng-hint">Judge ke peeche ka sandbox, cache aur limits —
          jaisa server bol raha hai, waisa hi.</span>
      </div>`,
  };
  return heads[id] || "";
}
function emptyText(id) {
  return {
    assembly: "Abhi kuch nahi — upar se Assembly banao dabao, source ke saath-saath machine instructions dikhengi.",
    optimize: "Abhi kuch nahi — compare chalao, -O0…-O3 ka asal farak table aur bars me dikhega.",
    sanitize: "Abhi kuch nahi — sanitizers chalao, memory/UB ki galti hogi to yahi pakdi jayegi.",
    profile: "Abhi kuch nahi — coverage chalao, line-by-line heatmap aur top functions dikhenge.",
    wasm: "Abhi kuch nahi — compile karo, exports yahi browser me call karke result milega.",
    judge: "Status load ho raha hai…",
  }[id] || "";
}
function setBody(id, html) {
  const body = q("#eng-body-" + id);
  if (body) body.innerHTML = html;
}
function paintLangBadge() {
  const b = q("#engLangBadge");
  if (b) b.textContent = LANG_LABELS[lang()] || lang();
}

/* ---------------- status (header chips + Judge Engine) ---------------- */
async function loadStatus(force) {
  if (E.statusLoading) return;
  if (E.status && !force) { paintStatusChips(); renderJudge(); return; }
  E.statusLoading = true;
  paintStatusChips();
  try {
    E.status = await api("/api/engine/status");
    E.statusErr = null;
  } catch (e) {
    E.statusErr = e;
    if (!E.status) E.status = null;
  } finally {
    E.statusLoading = false;
    paintStatusChips();
    renderJudge();
  }
}
function paintStatusChips() {
  const box = q("#engStatusChips");
  if (!box) return;
  if (E.statusLoading && !E.status) {
    box.innerHTML = `<span class="eng-chip eng-chip-soft">` +
      `<span class="eng-spinner eng-spinner-sm"></span> status load ho raha hai…</span>`;
    return;
  }
  if (!E.status) {
    box.innerHTML = `<span class="eng-chip eng-chip-warn">status nahi mila` +
      `${E.statusErr?.status === 404 ? " (backend /api/engine abhi live nahi)" : ""}</span>`;
    return;
  }
  const sb = E.status.sandbox || {};
  const cache = E.status.cache || {};
  box.innerHTML = `
    <span class="eng-chip" title="Sandbox mode">sandbox: <b>${escHtml(sb.mode ?? "—")}</b></span>
    <span class="eng-chip" title="Compile cache">cache <b>${fmtInt(cache.hits)} hits</b>
      · ${fmtInt(cache.misses)} misses</span>
    ${sb.network_blocked === true
      ? `<span class="eng-chip eng-chip-cyan">network blocked</span>` : ""}`;
}

/* ---------------- event wiring (delegation, re-render safe) ------------- */
function wire(panel) {
  panel.onclick = ev => {
    const t = ev.target.closest("[data-eng-action]");
    if (!t || !panel.contains(t)) return;
    const action = t.dataset.engAction;
    if (action === "tab") showTab(t.dataset.engTab);
    else if (action === "refresh-status") { paintLangBadge(); loadStatus(true); }
    else if (action === "run-assembly") runAssembly(t);
    else if (action === "run-optimize") runOptimize(t);
    else if (action === "run-sanitize") runSanitize(t);
    else if (action === "run-profile") runProfile(t);
    else if (action === "run-wasm") runWasm(t);
    else if (action === "jump") {
      const line = Number(t.dataset.line);
      if (line && typeof jumpToLine === "function") jumpToLine(line);
    }
    else if (action === "copy-asm") {
      const res = E.results.assembly?.res;
      if (res?.assembly) copyText(res.assembly, "Assembly");
    }
    else if (action === "download-asm") {
      const res = E.results.assembly?.res;
      if (res?.assembly)
        downloadBlob("codearena.s", new Blob([res.assembly], { type: "text/plain" }));
    }
    else if (action === "download-wasm") {
      if (E.wasm?.bytes)
        downloadBlob("codearena.wasm",
          new Blob([E.wasm.bytes], { type: "application/wasm" }));
    }
    else if (action === "wasm-call") callWasmExport(t.dataset.export);
    else if (action === "wasm-add-arg") {
      const name = t.dataset.export;
      (E.wasmArgs[name] = E.wasmArgs[name] || []).push("");
      if (E.wasm?.res) paintResult("wasm", E.wasm.res);
    }
    else if (action === "wasm-del-arg") {
      const name = t.dataset.export;
      if ((E.wasmArgs[name] || []).length) E.wasmArgs[name].pop();
      if (E.wasm?.res) paintResult("wasm", E.wasm.res);
    }
  };
  panel.onchange = ev => {
    if (ev.target.id === "engOptSelect") E.opt = ev.target.value;
  };
  panel.oninput = ev => {
    const inp = ev.target.closest(".eng-wasm-arg");
    if (!inp) return;
    const name = inp.dataset.export, idx = Number(inp.dataset.idx);
    (E.wasmArgs[name] = E.wasmArgs[name] || [])[idx] = inp.value;
  };
}
function showTab(id) {
  E.tab = id;
  qa(".eng-tab").forEach(b => b.classList.toggle("active", b.dataset.engTab === id));
  for (const [name] of TABS) {
    const s = q("#eng-section-" + name);
    if (s) s.hidden = name !== id;
  }
  paintLangBadge();
  if (id === "judge") loadStatus(false);
}

/* ---------------- generic run ---------------- */
async function runSection(id, btn, path, body, loadingText) {
  if (!code().trim()) { toast("Editor khaali hai — pehle kuch code likho.", true); return null; }
  paintLangBadge();
  const done = busy(btn, "Chal raha hai…");
  setBody(id, loadingHtml(loadingText));
  try {
    const res = await post(path, body);
    E.results[id] = { res, lang: lang() };
    paintResult(id, res);
    loadStatus(true); /* cache hits badle honge — chips fresh rakho */
    return res;
  } catch (e) {
    setBody(id, errHtml(e, TABS.find(([t]) => t === id)?.[1] || "Engine"));
    return null;
  } finally { done(); }
}
function paintResult(id, res) {
  ({ assembly: paintAssembly, optimize: paintOptimize, sanitize: paintSanitize,
     profile: paintProfile, wasm: paintWasm }[id] || (() => {}))(res);
}

/* ---------------- 1. Assembly ---------------- */
function runAssembly(btn) {
  return runSection("assembly", btn, "/api/engine/assembly",
    { code: code(), language: lang(), opt: E.opt },
    `Compiler -${E.opt} par assembly bana raha hai…`);
}
function paintAssembly(res) {
  if (!res || typeof res !== "object") {
    setBody("assembly", emptyHtml("Backend ne assembly response nahi bheja.")); return;
  }
  const mapping = Array.isArray(res.mapping) ? res.mapping : [];
  const meta = `
    <div class="eng-meta">
      ${res.tool ? `<span class="eng-chip">tool: <b>${escHtml(res.tool)}</b></span>` : ""}
      ${res.kind ? `<span class="eng-chip">kind: <b>${escHtml(res.kind)}</b></span>` : ""}
      <span class="eng-chip eng-chip-cyan"><b>${fmtInt(res.instruction_count)}</b>
        instructions</span>
      <span class="eng-chip">-${escHtml(E.opt)}</span>
      ${res.assembly ? `
        <button class="btn btn-ghost btn-sm" data-eng-action="copy-asm">Copy</button>
        <button class="btn btn-ghost btn-sm" data-eng-action="download-asm">.s download</button>` : ""}
    </div>`;
  const err = res.error
    ? `<div class="eng-err"><b>Compiler bola:</b><pre class="eng-pre eng-pre-plain">${escHtml(res.error)}</pre></div>` : "";
  if (!res.assembly && !mapping.length) {
    setBody("assembly", meta + err +
      emptyHtml("Is code/language ke liye assembly nahi bani.") + noteHtml(res.note));
    return;
  }
  const mapHtml = mapping.length ? `
    <div class="eng-card eng-asm-map">
      <h4>Source ↔ Assembly mapping</h4>
      <div class="eng-table-wrap"><table class="eng-table eng-map-table">
        <thead><tr><th>Line</th><th>Source</th><th>Assembly</th></tr></thead>
        <tbody>${mapping.map(m => `
          <tr class="eng-map-row" data-eng-action="jump" data-line="${escHtml(m.source_line)}"
              title="Editor me line ${escHtml(m.source_line)} par jao">
            <td><span class="eng-line-chip">${escHtml(m.source_line)}</span></td>
            <td class="eng-mono eng-src">${escHtml(m.source ?? "")}</td>
            <td class="eng-mono eng-asm-cell">${escHtml(
              (Array.isArray(m.assembly) ? m.assembly : [m.assembly ?? ""]).join("\n"))}</td>
          </tr>`).join("")}
        </tbody></table></div>
    </div>` : `
    <div class="eng-card"><h4>Source ↔ Assembly mapping</h4>
      ${emptyHtml("Line mapping nahi aayi — poori assembly side me hai.")}</div>`;
  const asmHtml = res.assembly ? `
    <div class="eng-card">
      <h4>Poori assembly</h4>
      <pre class="eng-pre eng-asm-pre">${escHtml(res.assembly)}</pre>
    </div>` : "";
  setBody("assembly", meta + err +
    `<div class="eng-grid-asm">${mapHtml}${asmHtml}</div>` + noteHtml(res.note));
}

/* ---------------- 2. Optimization ---------------- */
function runOptimize(btn) {
  return runSection("optimize", btn, "/api/engine/optimize",
    { code: code(), language: lang(), stdin: stdinValue() },
    "Har optimization level par compile + run ho raha hai…");
}
function paintOptimize(res) {
  const levels = Array.isArray(res?.levels) ? res.levels : [];
  if (!levels.length) {
    setBody("optimize", emptyHtml("Backend ne optimization levels nahi bheje.") +
      noteHtml(res?.note));
    return;
  }
  const ok = levels.filter(l => !l.error);
  const bestRun = ok.filter(l => isNum(l.run_ms))
    .sort((a, b) => a.run_ms - b.run_ms)[0];
  const bestSize = ok.filter(l => isNum(l.binary_bytes))
    .sort((a, b) => a.binary_bytes - b.binary_bytes)[0];
  const maxRun = Math.max(...levels.map(l => l.run_ms || 0), 0.001);
  const maxSize = Math.max(...levels.map(l => l.binary_bytes || 0), 1);
  const bar = (val, max, cls, label) => `
    <div class="eng-bar-row">
      <div class="eng-bar-track"><div class="eng-bar ${cls}"
        style="width:${isNum(val) ? Math.max(1.5, val / max * 100) : 0}%"></div></div>
      <span class="eng-bar-val">${label}</span>
    </div>`;
  setBody("optimize", `
    ${res.summary ? `<div class="eng-summary">${escHtml(res.summary)}</div>` : ""}
    <div class="eng-card">
      <h4>Level compare</h4>
      <div class="eng-table-wrap"><table class="eng-table">
        <thead><tr><th>Level</th><th>Compile</th><th>Run</th><th>Binary</th>
          <th>Instructions</th><th>Output</th></tr></thead>
        <tbody>${levels.map(l => `
          <tr class="${l.error ? "eng-row-err" : ""}">
            <td><span class="eng-level-chip">-${escHtml(l.level ?? "?")}</span>
              ${bestRun && l === bestRun ? `<span class="eng-tag">sabse tez</span>` : ""}
              ${bestSize && l === bestSize && l !== bestRun
                ? `<span class="eng-tag eng-tag-cyan">sabse chhota</span>` : ""}</td>
            <td class="eng-mono">${fmtMs(l.compile_ms)}</td>
            <td class="eng-mono">${fmtMs(l.run_ms)}</td>
            <td class="eng-mono">${fmtBytes(l.binary_bytes)}</td>
            <td class="eng-mono">${fmtInt(l.instructions)}</td>
            <td>${l.error
              ? `<span class="eng-cell-err">${escHtml(l.error)}</span>`
              : l.stdout
                ? `<details class="eng-stdout"><summary>stdout</summary>
                     <pre class="eng-pre eng-pre-sm">${escHtml(l.stdout)}</pre></details>`
                : `<span class="eng-dim">—</span>`}</td>
          </tr>`).join("")}
        </tbody></table></div>
    </div>
    <div class="eng-grid-2">
      <div class="eng-card"><h4>Run time (chhota bar = tez)</h4>
        ${levels.map(l => `
          <div class="eng-bar-group"><span class="eng-bar-label">-${escHtml(l.level ?? "?")}</span>
            ${bar(l.run_ms, maxRun, "eng-bar-violet", l.error ? "fail" : fmtMs(l.run_ms))}</div>`).join("")}
      </div>
      <div class="eng-card"><h4>Binary size (chhota bar = halka)</h4>
        ${levels.map(l => `
          <div class="eng-bar-group"><span class="eng-bar-label">-${escHtml(l.level ?? "?")}</span>
            ${bar(l.binary_bytes, maxSize, "eng-bar-cyan",
              l.error ? "fail" : fmtBytes(l.binary_bytes))}</div>`).join("")}
      </div>
    </div>
    ${noteHtml(res.note)}`);
}

/* ---------------- 3. Sanitizers ---------------- */
const FINDING_HINGLISH = [
  [/heap-buffer-overflow|buffer-overflow|out.of.bounds/i,
    "Buffer ke bahar padh/likh rahe ho — array ki seema paar ho gayi."],
  [/use-after-free/i, "Free ho chuki memory dobara use ho rahi hai."],
  [/double-free/i, "Ek hi memory do baar free ho rahi hai."],
  [/memory-leak|leaked/i, "Memory allocate hui par free nahi hui — leak hai."],
  [/null.*dereference|dereference.*null/i, "Null pointer ko chhu rahe ho."],
  [/signed-integer-overflow|integer-overflow/i,
    "Signed integer overflow — value type ki seema paar kar gayi (UB hai)."],
  [/division-by-zero|divide.by.zero/i, "Zero se divide ho raha hai."],
  [/uninitialized/i, "Bina value diye variable padha ja raha hai."],
  [/data-race|race/i, "Do threads ek hi memory ko bina lock ke chhu rahe hain."],
  [/undefined|ub\b/i, "Undefined behaviour — compiler kuch bhi kar sakta hai."],
];
function findingSummary(f) {
  if (f.summary) return f.summary;
  const hay = `${f.kind || ""} ${f.detail || ""}`;
  const hit = FINDING_HINGLISH.find(([re]) => re.test(hay));
  return hit ? hit[1] : "Sanitizer ko kuch gadbad mili — detail neeche hai.";
}
function runSanitize(btn) {
  return runSection("sanitize", btn, "/api/engine/sanitize",
    { code: code(), language: lang(), stdin: stdinValue() },
    "Sanitizers ke saath compile + run ho raha hai…");
}
function paintSanitize(res) {
  if (!res || typeof res !== "object") {
    setBody("sanitize", emptyHtml("Backend ne sanitizer response nahi bheja.")); return;
  }
  const findings = Array.isArray(res.findings) ? res.findings : [];
  const clean = res.clean === true && !findings.length;
  const head = clean ? `
    <div class="eng-clean">
      <span class="eng-clean-icon"><svg width="22" height="22" viewBox="0 0 24 24"
        fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"
        stroke-linejoin="round"><path d="M20 6L9 17l-5-5"/></svg></span>
      <div><b>Clean hai.</b>
        <p>Sanitizers ko koi memory galti ya undefined behaviour nahi mila —
          is input par code surakshit chala.</p></div>
    </div>` : `
    <div class="eng-dirty"><b>${findings.length} finding${findings.length === 1 ? "" : "s"} mili</b>
      — neeche har ek ki wajah aur line hai.</div>`;
  const cards = findings.map(f => `
    <div class="eng-card eng-finding">
      <div class="eng-finding-head">
        <span class="eng-kind-chip">${escHtml(f.kind || "finding")}</span>
        ${f.line ? `<button class="eng-line-chip eng-line-btn" data-eng-action="jump"
          data-line="${escHtml(f.line)}" title="Editor me line ${escHtml(f.line)} par jao">
          line ${escHtml(f.line)}</button>` : ""}
      </div>
      <p class="eng-finding-summary">${escHtml(findingSummary(f))}</p>
      ${f.detail ? `<pre class="eng-pre eng-pre-sm">${escHtml(f.detail)}</pre>` : ""}
    </div>`).join("");
  const io = `
    <div class="eng-grid-2">
      <div class="eng-card"><h4>stdout
        ${isNum(res.exit_code) ? `<span class="eng-tag ${res.exit_code === 0 ? "" : "eng-tag-err"}">
          exit ${escHtml(res.exit_code)}</span>` : ""}</h4>
        ${res.stdout ? `<pre class="eng-pre eng-pre-sm">${escHtml(res.stdout)}</pre>`
          : emptyHtml("Koi stdout nahi aaya.")}</div>
      <div class="eng-card"><h4>stderr</h4>
        ${res.stderr ? `<pre class="eng-pre eng-pre-sm">${escHtml(res.stderr)}</pre>`
          : emptyHtml("stderr khaali hai.")}</div>
    </div>`;
  setBody("sanitize", head + (cards ? `<div class="eng-findings">${cards}</div>` : "") +
    io + noteHtml(res.note));
}

/* ---------------- 4. Coverage + Profiler ---------------- */
function runProfile(btn) {
  return runSection("profile", btn, "/api/engine/profile",
    { code: code(), language: lang(), stdin: stdinValue() },
    "Instrumented run chal raha hai — har line ginni jayegi…");
}
function paintProfile(res) {
  if (!res || typeof res !== "object") {
    setBody("profile", emptyHtml("Backend ne profile response nahi bheja.")); return;
  }
  const coverage = Array.isArray(res.coverage) ? res.coverage : [];
  const hitsByLine = new Map(coverage.map(c => [Number(c.line), Number(c.hits) || 0]));
  const pct = isNum(res.coverage_pct) ? Math.max(0, Math.min(100, res.coverage_pct)) : null;
  const R = 34, CIRC = 2 * Math.PI * R;
  const ring = pct === null ? "" : `
    <div class="eng-ring-wrap">
      <svg class="eng-ring" width="92" height="92" viewBox="0 0 92 92">
        <defs><linearGradient id="engRingGrad" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stop-color="#635bff"/><stop offset="100%" stop-color="#06b6d4"/>
        </linearGradient></defs>
        <circle cx="46" cy="46" r="${R}" class="eng-ring-track"/>
        <circle cx="46" cy="46" r="${R}" class="eng-ring-fill"
          stroke-dasharray="${CIRC.toFixed(1)}"
          stroke-dashoffset="${(CIRC * (1 - pct / 100)).toFixed(1)}"/>
      </svg>
      <div class="eng-ring-center"><b>${pct.toFixed(pct % 1 ? 1 : 0)}%</b><span>coverage</span></div>
    </div>`;
  const srcLines = code().split("\n");
  const maxLine = Math.max(srcLines.length, ...hitsByLine.keys(), 0);
  const maxHits = Math.max(...hitsByLine.values(), 1);
  const heatRows = [];
  for (let ln = 1; ln <= maxLine; ln++) {
    const has = hitsByLine.has(ln);
    const hits = hitsByLine.get(ln) || 0;
    const intensity = hits > 0
      ? 0.10 + 0.42 * (Math.log10(hits + 1) / Math.log10(maxHits + 1)) : 0;
    const style = !has ? "" : hits === 0
      ? ` style="background:rgba(223,27,65,.10);box-shadow:inset 3px 0 0 #df1b41"`
      : ` style="background:rgba(99,91,255,${intensity.toFixed(2)});` +
        `box-shadow:inset 3px 0 0 rgba(6,182,212,${(0.35 + intensity).toFixed(2)})"`;
    heatRows.push(`
      <div class="eng-heat-row ${has ? "" : "eng-heat-none"}"${style}
        data-eng-action="jump" data-line="${ln}" title="Line ${ln} par jao">
        <span class="eng-heat-ln">${ln}</span>
        <span class="eng-heat-hits">${has ? (hits === 0 ? "0×" : fmtInt(hits) + "×") : "·"}</span>
        <span class="eng-heat-src">${escHtml(srcLines[ln - 1] ?? "") || " "}</span>
      </div>`);
  }
  const heat = coverage.length ? `
    <div class="eng-card">
      <h4>Line heatmap</h4>
      <div class="eng-heat">${heatRows.join("")}</div>
      <p class="eng-note">Gehra violet = zyada baar chali · laal kinara = ek bhi
        baar nahi chali · <b>·</b> = executable line nahi (comment/blank/brace).
        Row click = editor me wahi line.</p>
    </div>` : `
    <div class="eng-card"><h4>Line heatmap</h4>
      ${emptyHtml("Coverage rows nahi aayi.")}</div>`;

  const fns = Array.isArray(res.top_functions) ? res.top_functions : [];
  const maxTotal = Math.max(...fns.map(f => f.total_ms || 0), 0.001);
  const flame = `
    <div class="eng-card">
      <h4>Top functions — time kahan gaya</h4>
      ${fns.length ? fns.map(f => `
        <div class="eng-flame-row">
          <div class="eng-flame-head">
            <span class="eng-mono eng-flame-name">${escHtml(f.name ?? "?")}</span>
            <span class="eng-dim">${fmtInt(f.calls)} calls</span>
            <span class="eng-mono">${fmtMs(f.total_ms)} total · ${fmtMs(f.self_ms)} self</span>
          </div>
          <div class="eng-flame-track">
            <div class="eng-flame-bar" style="width:${Math.max(1.5, (f.total_ms || 0) / maxTotal * 100)}%">
              <div class="eng-flame-self" style="width:${f.total_ms
                ? Math.min(100, (f.self_ms || 0) / f.total_ms * 100) : 0}%"></div>
            </div>
          </div>
        </div>`).join("") +
        `<p class="eng-note">Bar = total time (bachcho samet), gehra hissa =
          function ka apna (self) time.</p>`
        : emptyHtml("Function profile nahi aaya.")}
    </div>`;
  const summaryCard = `
    <div class="eng-card eng-cov-summary">
      ${ring || `<div class="eng-empty">Coverage % nahi aaya.</div>`}
      <div class="eng-cov-nums">
        <div><b>${fmtInt(res.covered_lines)}</b><span>lines chali</span></div>
        <div><b>${fmtInt(res.executable_lines)}</b><span>executable lines</span></div>
        ${pct !== null ? `<div class="eng-cov-bar"><div style="width:${pct}%"></div></div>` : ""}
      </div>
    </div>`;
  setBody("profile", `
    ${res.error ? `<div class="eng-err"><b>Run me dikkat:</b>
      <pre class="eng-pre eng-pre-plain">${escHtml(res.error)}</pre></div>` : ""}
    <div class="eng-grid-profile">
      <div class="eng-stack">${summaryCard}${flame}</div>
      ${heat}
    </div>
    ${res.stdout ? `<div class="eng-card" style="margin-top:12px"><h4>stdout</h4>
      <pre class="eng-pre eng-pre-sm">${escHtml(res.stdout)}</pre></div>` : ""}
    ${noteHtml(res.note)}`);
}

/* ---------------- 5. WebAssembly ---------------- */
function b64ToBytes(b64) {
  const bin = atob(String(b64).replace(/\s/g, ""));
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes;
}
async function runWasm(btn) {
  const res = await runSection("wasm", btn, "/api/engine/wasm",
    { code: code(), language: lang() },
    "WebAssembly target par compile ho raha hai…");
  if (!res) return;
  E.wasm = { res, bytes: null, instance: null, instErr: null, instantiating: false };
  E.wasmResults = {};
  if (res.available && res.wasm_base64) {
    try { E.wasm.bytes = b64ToBytes(res.wasm_base64); }
    catch (e) { E.wasm.instErr = "wasm_base64 decode nahi hua: " + e.message; }
    if (E.wasm.bytes) await instantiateWasm();
  }
  paintWasm(res);
}
/* Imports chahiye hon to honest stubs bana kar dobara try karo. */
async function instantiateWasm() {
  const w = E.wasm;
  if (!w?.bytes || w.instance || w.instantiating) return;
  w.instantiating = true;
  try {
    try {
      ({ instance: w.instance } = await WebAssembly.instantiate(w.bytes, {}));
    } catch (firstErr) {
      const mod = await WebAssembly.compile(w.bytes);
      const imports = {};
      for (const imp of WebAssembly.Module.imports(mod)) {
        imports[imp.module] = imports[imp.module] || {};
        imports[imp.module][imp.name] =
          imp.kind === "memory" ? new WebAssembly.Memory({ initial: 256 })
          : imp.kind === "global" ? new WebAssembly.Global({ value: "i32" }, 0)
          : imp.kind === "table"
            ? new WebAssembly.Table({ initial: 0, element: "anyfunc" })
          : () => 0;
      }
      ({ instance: w.instance } = await WebAssembly.instantiate(mod, imports));
      w.stubbedImports = Object.keys(imports).length > 0;
      void firstErr;
    }
    w.instErr = null;
  } catch (e) {
    w.instance = null;
    w.instErr = e.message || String(e);
  } finally { w.instantiating = false; }
}
function normalizeExports(res) {
  const raw = Array.isArray(res?.exports) ? res.exports : [];
  const list = raw.map(e => typeof e === "string"
    ? { name: e }
    : { name: e?.name ?? e?.export ?? String(e), kind: e?.kind ?? e?.type,
        params: e?.params ?? e?.arity });
  /* instance asal sach hai — backend list me na ho to bhi dikhao */
  const inst = E.wasm?.instance;
  if (inst) {
    for (const [name, val] of Object.entries(inst.exports)) {
      if (!list.some(e => e.name === name))
        list.push({ name, kind: typeof val === "function" ? "function" : typeof val });
    }
  }
  return list.filter(e => e.name);
}
function paintWasm(res) {
  if (!res || typeof res !== "object") {
    setBody("wasm", emptyHtml("Backend ne WebAssembly response nahi bheja.")); return;
  }
  if (!res.available) {
    setBody("wasm", `
      <div class="eng-card eng-wasm-unavail">
        <h4>WebAssembly is language/setup par available nahi hai</h4>
        <p class="eng-note" style="margin-top:0">${escHtml(
          res.note || res.error ||
          "Server ne available: false bheja — koi wajah nahi di gayi.")}</p>
        ${res.error && res.note ? `<pre class="eng-pre eng-pre-sm">${escHtml(res.error)}</pre>` : ""}
      </div>`);
    return;
  }
  const w = E.wasm;
  /* panel dobara mount hua ho aur instance na bana ho to bana lo */
  if (w?.bytes && !w.instance && !w.instErr && !w.instantiating)
    instantiateWasm().then(() => { if (E.wasm?.res) paintWasm(E.wasm.res); });
  const exportsList = normalizeExports(res);
  const meta = `
    <div class="eng-meta">
      <span class="eng-chip eng-chip-cyan"><b>${fmtBytes(res.wasm_bytes)}</b> .wasm</span>
      <span class="eng-chip"><b>${exportsList.length}</b> exports</span>
      ${w?.instance ? `<span class="eng-chip">browser me instantiated ✓</span>` : ""}
      ${w?.bytes ? `<button class="btn btn-ghost btn-sm"
        data-eng-action="download-wasm">.wasm download</button>` : ""}
    </div>`;
  const instErr = w?.instErr ? `
    <div class="eng-err"><b>Browser me instantiate nahi hua:</b> ${escHtml(w.instErr)}
      — .wasm download karke kahin aur chala sakte ho.</div>` : "";
  const stubNote = w?.stubbedImports ? `
    <p class="eng-note">Module ko host imports chahiye the; browser me chalane
      ke liye unke khaali stubs diye gaye hain — pure compute wale exports sahi
      result denge, I/O wale nahi.</p>` : "";
  if (!exportsList.length) {
    setBody("wasm", meta + instErr +
      emptyHtml("Compile ho gaya par koi export nahi mila — function ko export mark karke dekho.") +
      noteHtml(res.note));
    return;
  }
  const cards = exportsList.map(exp => {
    const fn = w?.instance?.exports?.[exp.name];
    const isFn = typeof fn === "function" ||
      (!w?.instance && (exp.kind === "function" || !exp.kind));
    if (!isFn) {
      return `<div class="eng-card eng-export">
        <div class="eng-export-head"><span class="eng-mono eng-export-name">${escHtml(exp.name)}</span>
        <span class="eng-tag eng-tag-cyan">${escHtml(exp.kind || typeof fn || "export")}</span></div>
        <p class="eng-note">Ye function nahi hai, isliye call nahi ho sakta.</p></div>`;
    }
    let arity = typeof fn === "function" ? fn.length
      : (isNum(exp.params) ? exp.params : 2);
    arity = Math.max(0, Math.min(8, arity));
    if (!E.wasmArgs[exp.name]) E.wasmArgs[exp.name] = Array(arity).fill("");
    const args = E.wasmArgs[exp.name];
    const result = E.wasmResults[exp.name];
    return `
    <div class="eng-card eng-export">
      <div class="eng-export-head">
        <span class="eng-mono eng-export-name">${escHtml(exp.name)}(${args.map((_, i) =>
          "arg" + (i + 1)).join(", ")})</span>
        <span class="eng-tag">function</span>
      </div>
      <div class="eng-export-args">
        ${args.map((v, i) => `
          <label class="eng-arg">arg${i + 1}
            <input class="input eng-wasm-arg" type="number" step="any"
              data-export="${escHtml(exp.name)}" data-idx="${i}"
              value="${escHtml(v)}" placeholder="0"></label>`).join("")}
        <button class="btn btn-ghost btn-sm" data-eng-action="wasm-add-arg"
          data-export="${escHtml(exp.name)}" title="Ek argument aur">+ arg</button>
        <button class="btn btn-ghost btn-sm" data-eng-action="wasm-del-arg"
          data-export="${escHtml(exp.name)}" title="Aakhri argument hatao"
          ${args.length ? "" : "disabled"}>− arg</button>
        <button class="btn btn-primary btn-sm" data-eng-action="wasm-call"
          data-export="${escHtml(exp.name)}" ${w?.instance ? "" : "disabled"}
          title="${w?.instance ? "Browser me asal call" : "Pehle instantiate hona chahiye"}">
          Call karo</button>
      </div>
      ${result ? `<div class="eng-wasm-result ${result.ok ? "" : "eng-wasm-result-err"}">
        ${result.ok ? `<span class="eng-dim">=</span> <b class="eng-mono">${escHtml(result.text)}</b>`
          : escHtml(result.text)}</div>` : ""}
    </div>`;
  }).join("");
  setBody("wasm", meta + instErr + stubNote +
    `<div class="eng-exports">${cards}</div>` + noteHtml(res.note));
}
function callWasmExport(name) {
  const fn = E.wasm?.instance?.exports?.[name];
  if (typeof fn !== "function") {
    toast("Ye export browser me call ke liye ready nahi hai.", true); return;
  }
  const args = (E.wasmArgs[name] || []).map(v => {
    const n = Number(v);
    return v === "" || v === null || isNaN(n) ? 0 : n;
  });
  try {
    const out = fn(...args);
    E.wasmResults[name] = { ok: true, text:
      out === undefined ? "void — koi return value nahi"
      : typeof out === "bigint" ? out.toString() + " (i64)"
      : String(out) };
  } catch (e) {
    E.wasmResults[name] = { ok: false,
      text: "Call fail hua: " + (e.message || e) +
        " (wasm trap — jaise divide-by-zero ya out-of-bounds)" };
  }
  if (E.wasm?.res) paintWasm(E.wasm.res);
}

/* ---------------- 6. Judge Engine ---------------- */
function prettyKey(k) {
  return String(k).replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
}
function kvValue(v, depth = 0) {
  if (v === null || v === undefined) return `<span class="eng-dim">—</span>`;
  if (typeof v === "boolean")
    return `<span class="eng-tag ${v ? "" : "eng-tag-cyan"}">${v ? "Haan" : "Nahi"}</span>`;
  if (typeof v === "number")
    return `<span class="eng-mono">${escHtml(v.toLocaleString("en-IN"))}</span>`;
  if (typeof v === "string") return `<span class="eng-mono">${escHtml(v)}</span>`;
  if (Array.isArray(v)) {
    if (!v.length) return `<span class="eng-dim">khaali</span>`;
    if (v.every(x => x === null || typeof x !== "object"))
      return v.map(x => `<span class="eng-chip eng-chip-soft">${escHtml(x)}</span>`).join(" ");
    if (depth >= 2) return `<span class="eng-dim">${v.length} items</span>`;
    return v.map(x => `<div class="eng-kv-nested">${kvTable(x, depth + 1)}</div>`).join("");
  }
  if (typeof v === "object") {
    if (depth >= 2)
      return `<span class="eng-dim">${Object.keys(v).length} fields</span>`;
    return kvTable(v, depth + 1);
  }
  return escHtml(String(v));
}
function kvTable(obj, depth = 0) {
  if (!obj || typeof obj !== "object" || Array.isArray(obj))
    return kvValue(obj, depth);
  const entries = Object.entries(obj);
  if (!entries.length) return `<span class="eng-dim">khaali</span>`;
  return `<table class="eng-kv"><tbody>${entries.map(([k, v]) => `
    <tr><td>${escHtml(prettyKey(k))}</td><td>${kvValue(v, depth)}</td></tr>`).join("")}
    </tbody></table>`;
}
function renderJudge() {
  const body = q("#eng-body-judge");
  if (!body) return;
  if (!E.status) {
    body.innerHTML = E.statusLoading
      ? loadingHtml("Judge engine status aa raha hai…")
      : errHtml(E.statusErr || new Error("status nahi mila"), "Judge Engine status");
    return;
  }
  const st = E.status;
  const cache = st.cache || {};
  const total = (cache.hits || 0) + (cache.misses || 0);
  const hitRate = total ? Math.round(cache.hits / total * 100) : null;
  const cacheCard = `
    <div class="eng-card"><h4>Compile cache</h4>
      ${kvTable(cache)}
      ${hitRate !== null ? `
        <div class="eng-cache-rate">
          <div class="eng-bar-track"><div class="eng-bar eng-bar-cyan"
            style="width:${hitRate}%"></div></div>
          <span class="eng-bar-val">${hitRate}% hit rate</span>
        </div>` : ""}
    </div>`;
  const adminCard = st.admin && typeof st.admin === "object" ? `
    <div class="eng-card"><h4>Admin — queue / live haal</h4>${kvTable(st.admin)}</div>`
    : `
    <div class="eng-card"><h4>Admin — queue / live haal</h4>
      <p class="eng-note" style="margin-top:0">Queue ki detail sirf admin login
        par dikhti hai — server ne is session ke liye admin data nahi bheja.</p></div>`;
  body.innerHTML = `
    <div class="eng-grid-2">
      <div class="eng-card"><h4>Sandbox</h4>${kvTable(st.sandbox || {})}</div>
      ${cacheCard}
      <div class="eng-card"><h4>Limits</h4>${kvTable(st.limits || {})}</div>
      <div class="eng-card"><h4>Toolchains</h4>${kvValue(st.toolchains)}</div>
      ${adminCard}
    </div>`;
}

window.EngineStudio = { render };
})();
