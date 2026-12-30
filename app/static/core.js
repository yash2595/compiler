"use strict";
/* ==========================================================================
   CodeArena v11 — CORE STUDIO (frontend only)
   Debugger · Time-Travel · Flowchart · Structures+Memory · Explain/Review/
   Fingerprint · Ask Code · Benchmark · Multi-file · Share/Embed/GitHub/
   Export/Movie · IntelliSense.
   Lives inside the practice workspace bottom panel ("Studio" tab). Talks to
   /api/core/* (backend owned separately); every response is normalised
   defensively so small contract differences don't break the UI, and a
   missing/404 backend shows an honest error instead of a dead panel.
   Uses app.js globals: state, getCode, setCode, effectiveLanguage, api,
   esc, toast, jumpToLine, icon. Hidden tests are never requested or shown —
   the only stdin sent is the student's own custom input.
   ========================================================================== */
(function () {

/* v13: 11 subtab ek line me ghiche hue the — ab grouped two-level nav.
   Upar group pill (Debug/Samjho/Engine/Project), neeche sirf us group ke
   subtab. Har group ka last khula subtab yaad rehta hai. */
const GROUPS = [
  ["debug-g", "Debug", [["debug", "Debugger"], ["travel", "Time-Travel"],
    ["struct", "Structures"]]],
  ["samjho-g", "Samjho", [["flow", "Flowchart"], ["explain", "Explain"],
    ["ask", "Ask Code"]]],
  ["engine-g", "Engine", [["engine", "Engine"], ["bench", "Benchmark"],
    ["lab", "Lab"]]],
  ["project-g", "Project", [["files", "Files"], ["share", "Share"]]],
];
const SUBTABS = GROUPS.flatMap(([, , tabs]) => tabs);
const GROUP_OF = {};
GROUPS.forEach(([gid, , tabs]) => tabs.forEach(([id]) => { GROUP_OF[id] = gid; }));

const S = {
  problem: null, mountedFor: null, subtab: "debug", studioOpen: false,
  breakpoints: new Set(), bpDecorations: [], currentDecorations: [],
  trace: null,          // {steps, output, error, truncated, code}
  idx: 0, paused: true, playing: false, playTimer: null,
  watchNames: [],       // pinned watch expressions (variable names)
  flowTimer: null, flowLoaded: false,
  inspect: null, inspectIdx: 0,
  files: [], activeFile: 0, entryFile: "main.py", projectId: null,
  editorHooked: null,   // editor instance we attached gutter/change hooks to
};

/* ---------------- small helpers ---------------- */
const el = sel => document.querySelector(sel);
const els = (sel, root = document) => [...root.querySelectorAll(sel)];
const escHtml = s => (typeof esc === "function" ? esc(s) : String(s ?? ""));
function lang() {
  try { return effectiveLanguage(); } catch { return "python"; }
}
function code() {
  try { return getCode(); } catch { return ""; }
}
function stdinValue() { return el("#customStdin")?.value || ""; }
function isPython() { return lang() === "python"; }

function errHtml(e, what) {
  const hint = e && e.status === 404
    ? " Backend ka /api/core/* endpoint abhi live nahi lag raha (404) — " +
      "backend ready hote hi ye panel bina change ke chalega."
    : "";
  return `<div class="core-err"><b>${escHtml(what)} nahi ho paya:</b> ` +
    `${escHtml(e?.message || e)}${escHtml(hint)}</div>`;
}
async function coreApi(path, body) {
  return api(path, { method: "POST", body: JSON.stringify(body) });
}
function busy(btn, label) {
  if (!btn) return () => {};
  const old = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner"></span> ${escHtml(label)}`;
  return () => { btn.disabled = false; btn.innerHTML = old; };
}
function fmtVal(v) {
  if (v === null || v === undefined) return "None";
  if (typeof v === "boolean") return v ? "True" : "False";
  if (typeof v === "string") return v.length > 90 ? v.slice(0, 90) + "…" : v;
  if (Array.isArray(v)) return "[" + v.slice(0, 14).map(fmtVal).join(", ") +
    (v.length > 14 ? ", …" : "") + "]";
  if (typeof v === "object") {
    if (v.$ref !== undefined || v.ref !== undefined)
      return "→ heap#" + (v.$ref ?? v.ref);
    const e = Object.entries(v);
    return "{" + e.slice(0, 8).map(([k, x]) => `${k}: ${fmtVal(x)}`).join(", ") +
      (e.length > 8 ? ", …" : "") + "}";
  }
  return String(v);
}
/* locals entry may be {value,type,repr} (dry-run shape) or a raw value */
function entryValue(entry) {
  if (entry && typeof entry === "object" && !Array.isArray(entry) &&
      ("value" in entry || "repr" in entry)) return entry.value;
  return entry;
}
function entryText(entry) {
  if (entry && typeof entry === "object" && !Array.isArray(entry) &&
      ("value" in entry || "repr" in entry))
    return entry.repr ?? fmtVal(entry.value);
  return fmtVal(entry);
}
function entryType(entry) {
  if (entry && typeof entry === "object" && entry.type) return entry.type;
  const v = entryValue(entry);
  if (Array.isArray(v)) return "list";
  if (v === null || v === undefined) return "NoneType";
  return typeof v === "object" ? "dict" : typeof v;
}
function download(name, content, type = "text/plain") {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([content], { type }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}
async function copyText(text, label) {
  try { await navigator.clipboard.writeText(text); toast(label + " copy ho gaya."); }
  catch { toast("Copy nahi ho paya — manually select karke copy karo.", true); }
}

/* ---------------- shell: mount + sub-tabs ---------------- */
function mount(problem) {
  S.problem = problem;
  const box = el("#tab-studio");
  if (!box) return;
  if (S.mountedFor === problem?.slug && box.dataset.ready) return;
  S.mountedFor = problem?.slug;
  S.trace = null; S.idx = 0; S.flowLoaded = false; S.inspect = null;
  S.files = []; S.activeFile = 0; S.entryFile = "main.py"; S.projectId = null;
  box.dataset.ready = "1";
  const activeGroup = GROUP_OF[S.subtab] || GROUPS[0][0];
  box.innerHTML = `
    <div class="core-nav">
      <div class="core-groups" role="tablist" aria-label="Studio groups">
        ${GROUPS.map(([gid, label]) =>
          `<button class="core-group ${gid === activeGroup ? "active" : ""}"
             data-core-group="${gid}" role="tab">${label}</button>`).join("")}
      </div>
      <div class="core-subtabs" role="tablist" aria-label="Studio tools">
        ${SUBTABS.map(([id, label]) =>
          `<button class="core-subtab ${id === S.subtab ? "active" : ""}"
             data-core-tab="${id}" data-core-group-of="${GROUP_OF[id]}" role="tab"
             ${GROUP_OF[id] === activeGroup ? "" : "hidden"}>${label}</button>`).join("")}
      </div>
    </div>
    <div class="core-panels">
      ${SUBTABS.map(([id]) =>
        `<section class="core-panel" id="core-panel-${id}"
           ${id === S.subtab ? "" : "hidden"}></section>`).join("")}
    </div>`;
  els("[data-core-tab]", box).forEach(b => b.onclick = () => showSubtab(b.dataset.coreTab));
  els("[data-core-group]", box).forEach(b => b.onclick = () => {
    const gid = b.dataset.coreGroup;
    if (GROUP_OF[S.subtab] === gid) return;
    const remembered = S.groupTab?.[gid];
    const first = GROUPS.find(g => g[0] === gid)[2][0][0];
    showSubtab(remembered || first);
  });
  renderDebug(); renderTravel(); renderFlow(); renderStruct();
  renderExplain(); renderAsk(); renderBench(); renderEngine(); renderLab();
  renderFiles(); renderShare();
  applySharedCodeOnce();
  hookEditor();
}
function showSubtab(id) {
  S.subtab = id;
  const gid = GROUP_OF[id];
  S.groupTab = S.groupTab || {};
  if (gid) S.groupTab[gid] = id;
  els("[data-core-group]").forEach(b =>
    b.classList.toggle("active", b.dataset.coreGroup === gid));
  els("[data-core-tab]").forEach(b => {
    b.classList.toggle("active", b.dataset.coreTab === id);
    b.hidden = b.dataset.coreGroupOf !== gid;
  });
  SUBTABS.forEach(([name]) => {
    const p = el("#core-panel-" + name);
    if (p) p.hidden = name !== id;
  });
  if (id === "flow" && !S.flowLoaded) loadFlowchart();
  if (id === "files") syncMainFileFromEditor(false);
  /* Engine panel engine.js ka hai — khulte hi fresh language/status ke
     saath dobara render (purane results engine.js khud bacha leta hai). */
  if (id === "engine") renderEngine();
  if (id === "lab") renderLab();
}
function renderLab() {
  const p = el("#core-panel-lab");
  if (!p) return;
  if (window.LabStudio && typeof window.LabStudio.render === "function") {
    window.LabStudio.render(p);
  } else {
    p.innerHTML = `<div class="core-err"><b>Lab panel load nahi hua:</b>
      lab.js browser tak nahi pahuncha — page refresh karke dekho.</div>`;
  }
}
function renderEngine() {
  const p = el("#core-panel-engine");
  if (!p) return;
  if (window.EngineStudio && typeof window.EngineStudio.render === "function") {
    window.EngineStudio.render(p);
  } else {
    p.innerHTML = `<div class="core-err"><b>Engine panel load nahi hua:</b>
      engine.js browser tak nahi pahuncha — page refresh karke dekho.</div>`;
  }
}
function onBottomTab(name) {
  S.studioOpen = name === "studio";
  const panel = el("#bottomPanel");
  if (panel) panel.classList.toggle("studio-open", S.studioOpen);
  if (S.studioOpen) {
    if (!el("#tab-studio")?.dataset.ready) mount(S.problem);
    if (S.subtab === "flow" && !S.flowLoaded) loadFlowchart();
  } else {
    stopPlay();
  }
}
function applySharedCodeOnce() {
  try {
    const raw = localStorage.getItem("ca-shared-code");
    if (!raw) return;
    const shared = JSON.parse(raw);
    localStorage.removeItem("ca-shared-code");
    if (shared?.code) {
      setTimeout(() => {
        if (typeof setCode === "function") setCode(shared.code);
        toast("Shared code editor me load ho gaya.");
      }, 600);
    }
  } catch { /* ignore */ }
}

/* ---------------- editor hooks: breakpoints + live flowchart ---------------- */
function onEditorReady(editor) { hookEditor(editor); registerIntelliSense(); }
function hookEditor(editor) {
  const ed = editor || (typeof state !== "undefined" ? state.editor : null);
  if (!ed || S.editorHooked === ed) { if (ed) paintBreakpoints(); return; }
  S.editorHooked = ed;
  S.bpDecorations = []; S.currentDecorations = [];
  ed.onMouseDown(ev => {
    const t = ev.target;
    // Monaco MouseTargetType: GUTTER_GLYPH_MARGIN=2, GUTTER_LINE_NUMBERS=3
    if ((t.type === 2 || t.type === 3) && t.position?.lineNumber)
      toggleBreakpoint(t.position.lineNumber);
  });
  let flowDebounce = null;
  ed.onDidChangeModelContent(() => {
    if (!S.studioOpen || S.subtab !== "flow") return;
    clearTimeout(flowDebounce);
    flowDebounce = setTimeout(() => loadFlowchart(true), 900);
  });
  paintBreakpoints();
  if (S.trace) paintCurrentLine();
}
function toggleBreakpoint(line) {
  if (S.breakpoints.has(line)) S.breakpoints.delete(line);
  else S.breakpoints.add(line);
  paintBreakpoints();
  const note = el("#coreBpList");
  if (note) note.textContent = bpText();
}
function bpText() {
  const list = [...S.breakpoints].sort((a, b) => a - b);
  return list.length ? "Breakpoints: line " + list.join(", ")
    : "Editor ke left gutter (line number ke paas) click karke breakpoint lagao.";
}
function paintBreakpoints() {
  const ed = typeof state !== "undefined" ? state.editor : null;
  if (!ed || !window.monaco) return;
  S.bpDecorations = ed.deltaDecorations(S.bpDecorations,
    [...S.breakpoints].map(line => ({
      range: new monaco.Range(line, 1, line, 1),
      options: { isWholeLine: false, glyphMarginClassName: "core-bp-glyph",
        glyphMarginHoverMessage: { value: "Breakpoint — click to remove" } },
    })));
}
function paintCurrentLine() {
  const ed = typeof state !== "undefined" ? state.editor : null;
  if (!ed || !window.monaco) return;
  const step = S.trace?.steps?.[S.idx];
  if (!step?.line) {
    S.currentDecorations = ed.deltaDecorations(S.currentDecorations, []);
    return;
  }
  S.currentDecorations = ed.deltaDecorations(S.currentDecorations, [{
    range: new monaco.Range(step.line, 1, step.line, 1),
    options: { isWholeLine: true, className: "core-current-line",
      glyphMarginClassName: "core-current-glyph" },
  }]);
  ed.revealLineInCenterIfOutsideViewport(step.line);
}

/* ---------------- trace: fetch + normalise ---------------- */
function normaliseTrace(res, sentCode) {
  const rawSteps = res?.steps || res?.trace || res?.events || [];
  const steps = rawSteps.map((s, i) => ({
    i,
    line: s.line ?? s.lineno ?? s.line_number ?? null,
    event: s.event || s.type || "line",
    func: s.func || s.function || s.frame || "<module>",
    locals: s.locals || s.variables || s.vars || {},
    globals: s.globals || {},
    stack: (s.stack || s.call_stack || s.frames || []).map(f =>
      typeof f === "string" ? { func: f, line: null }
        : { func: f.func || f.name || f.function || "?", line: f.line ?? null }),
    stdout: s.stdout ?? s.stdout_so_far ?? s.output_so_far ?? s.output ?? "",
    changed: s.changed || s.changes || null,
    heap: s.heap || s.objects || null,
  }));
  return {
    steps, code: sentCode,
    output: res?.output ?? res?.stdout ?? (steps.at(-1)?.stdout || ""),
    error: res?.error || null,
    truncated: !!res?.truncated,
    exitOk: res?.exit_ok ?? res?.exitOk ?? !res?.error,
  };
}
async function fetchTrace() {
  const sent = code();
  const res = await coreApi("/api/core/trace", {
    code: sent, stdin: stdinValue(), language: lang(),
    breakpoints: [...S.breakpoints].sort((a, b) => a - b),
  });
  S.trace = normaliseTrace(res, sent);
  return S.trace;
}
function stepDepth(step) { return step?.stack?.length || 1; }
function firstBreakpointIdx(from = -1) {
  const steps = S.trace?.steps || [];
  for (let i = from + 1; i < steps.length; i++)
    if (S.breakpoints.has(steps[i].line)) return i;
  return -1;
}
function changedNames(idx) {
  const steps = S.trace?.steps || [];
  const cur = steps[idx], prev = steps[idx - 1];
  if (!cur) return new Set();
  if (Array.isArray(cur.changed) && cur.changed.length)
    return new Set(cur.changed.map(c => typeof c === "string" ? c : c.name));
  const out = new Set();
  if (!prev) return out;
  for (const name of Object.keys(cur.locals || {}))
    if (entryText(cur.locals[name]) !== entryText(prev.locals?.[name]))
      out.add(name);
  return out;
}
function gotoStep(idx, opts = {}) {
  const steps = S.trace?.steps || [];
  if (!steps.length) return;
  S.idx = Math.max(0, Math.min(idx, steps.length - 1));
  paintCurrentLine();
  updateDebugView();
  updateTravelView();
  if (opts.jump && steps[S.idx]?.line && typeof jumpToLine === "function")
    jumpToLine(steps[S.idx].line);
}

/* ---------------- 1. Debugger ---------------- */
function renderDebug() {
  const p = el("#core-panel-debug");
  if (!p) return;
  p.innerHTML = `
    <div class="core-row">
      <button class="btn btn-primary btn-sm core-ctl" id="coreDbgRun">${icon("play", 14)} Run Debug</button>
      <button class="btn btn-ghost btn-sm core-ctl" id="coreDbgContinue">Continue</button>
      <button class="btn btn-ghost btn-sm core-ctl" id="coreDbgOver">Step Over</button>
      <button class="btn btn-ghost btn-sm core-ctl" id="coreDbgIn">Step In</button>
      <button class="btn btn-ghost btn-sm core-ctl" id="coreDbgPause">${icon("pause", 13)} Pause</button>
      <button class="btn btn-ghost btn-sm core-ctl" id="coreDbgRestart">Restart</button>
      <span class="core-status" id="coreDbgStatus"></span>
    </div>
    <p class="core-note" id="coreBpList">${escHtml(bpText())}</p>
    <p class="core-note"><b>Note:</b> Debugger abhi <b>Python only</b> hai —
      dusri language select hai to pehle Python par switch karo. Input wahi
      jayega jo Terminal tab ke custom stdin me likha hai.</p>
    <div id="coreDbgBody" style="margin-top:12px">
      <div class="core-empty">Breakpoint lagao, phir Run Debug dabao — program
        pehle breakpoint par rukega, variables aur call stack yahin dikhenge.</div>
    </div>`;
  el("#coreDbgRun").onclick = ev => runDebug(ev.currentTarget, false);
  el("#coreDbgRestart").onclick = ev => runDebug(ev.currentTarget, true);
  el("#coreDbgContinue").onclick = () => {
    stopPlay(); S.paused = true;
    const next = firstBreakpointIdx(S.idx);
    if (next === -1) { gotoStep((S.trace?.steps.length || 1) - 1); setDbgStatus("Program khatam — aage koi breakpoint nahi mila."); }
    else gotoStep(next);
  };
  el("#coreDbgOver").onclick = () => {
    stopPlay(); S.paused = true;
    const steps = S.trace?.steps || [];
    if (!steps.length) return;
    const depth = stepDepth(steps[S.idx]);
    let i = S.idx + 1;
    while (i < steps.length && stepDepth(steps[i]) > depth) i++;
    gotoStep(Math.min(i, steps.length - 1));
  };
  el("#coreDbgIn").onclick = () => { stopPlay(); S.paused = true; gotoStep(S.idx + 1); };
  el("#coreDbgPause").onclick = () => {
    stopPlay(); S.paused = true; updateDebugView();
    const step = S.trace?.steps?.[S.idx];
    setDbgStatus(step
      ? `Paused — step ${S.idx + 1}, line ${step.line ?? "?"}, ${step.func}() me.`
      : "Paused — pehle Run Debug karo.");
  };
}
function setDbgStatus(text) {
  const s = el("#coreDbgStatus");
  if (s) { s.textContent = text; s.classList.toggle("paused", S.paused); }
}
async function runDebug(btn, restart) {
  const body = el("#coreDbgBody");
  if (!isPython()) {
    body.innerHTML = `<div class="core-err"><b>Python only:</b> Debugger sirf
      Python code trace karta hai. Language Python karke phir Run Debug karo —
      ${escHtml(lang())} ke liye ye panel honest note ke saath band hai.</div>`;
    return;
  }
  const done = busy(btn, restart ? "Restarting…" : "Tracing…");
  try {
    await fetchTrace();
    S.paused = true; stopPlay();
    const bp = firstBreakpointIdx(-1);
    gotoStep(bp === -1 ? 0 : bp);
    setDbgStatus(S.trace.steps.length
      ? (bp === -1
          ? (S.breakpoints.size
              ? "Breakpoint wali line execute hi nahi hui — step 1 par ruke hain."
              : "Koi breakpoint nahi — step 1 par ruke hain. Step In / Over se aage badho.")
          : `Breakpoint hit — line ${S.trace.steps[bp].line}.`)
      : "Trace me koi step nahi aaya.");
  } catch (e) {
    body.innerHTML = errHtml(e, "Debug trace");
    setDbgStatus("");
  } finally { done(); }
}
function watchTableHtml(step, changed) {
  const locals = step?.locals || {};
  const names = [...new Set([...S.watchNames, ...Object.keys(locals)])];
  if (!names.length)
    return `<p class="core-note">Is step par koi variable nahi hai.</p>`;
  return `<table class="core-watch"><thead><tr><th>Variable</th><th>Value</th>
    <th>Type</th></tr></thead><tbody>
    ${names.map(name => {
      const has = name in locals;
      return `<tr class="${changed.has(name) ? "changed" : ""}">
        <td>${escHtml(name)}${S.watchNames.includes(name) ? " ★" : ""}</td>
        <td class="val">${has ? escHtml(entryText(locals[name]))
          : '<span class="muted">not defined yet</span>'}</td>
        <td class="muted">${has ? escHtml(entryType(locals[name])) : ""}</td></tr>`;
    }).join("")}</tbody></table>`;
}
function stackHtml(step) {
  const stack = step?.stack || [];
  if (!stack.length) return `<p class="core-note">Call stack khaali hai.</p>`;
  return `<div class="core-stack">${stack.map((f, i) => `
    <button class="core-frame ${i === stack.length - 1 ? "top" : ""}"
      data-frame-line="${f.line ?? ""}">
      <span>${escHtml(f.func)}()</span>
      <small>${f.line ? "line " + f.line : ""}</small>
    </button>`).join("")}</div>`;
}
function updateDebugView() {
  const body = el("#coreDbgBody");
  if (!body || !S.trace) return;
  const steps = S.trace.steps, step = steps[S.idx];
  if (!steps.length) {
    body.innerHTML = `
      ${S.trace.error ? `<div class="core-err">${escHtml(
        typeof S.trace.error === "string" ? S.trace.error
          : `${S.trace.error.type || "Error"}: ${S.trace.error.message || ""}`)}</div>` : ""}
      <div class="core-card" style="margin-top:10px"><p class="core-label">Output</p>
      <pre class="core-pre">${escHtml(S.trace.output || "(no output)")}</pre>
      <p class="core-note">Koi step record nahi hua — program turant khatam
        ho gaya ya pehli line se pehle fail ho gaya.</p></div>`;
    return;
  }
  const changed = changedNames(S.idx);
  body.innerHTML = `
    <div class="core-grid">
      <div class="core-card">
        <h4>Watch — step ${S.idx + 1} / ${steps.length}
          <span class="muted small">· line ${step.line ?? "?"} · ${escHtml(step.func)}()
          · ${escHtml(step.event)}</span></h4>
        ${watchTableHtml(step, changed)}
        <div class="core-row" style="margin-top:10px">
          <input class="input core-input" id="coreWatchInput" style="flex:1;min-width:140px"
            placeholder="Watch variable add karo (jaise total)" spellcheck="false">
          <button class="btn btn-ghost btn-sm" id="coreWatchAdd">Add watch</button>
        </div>
        ${changed.size ? `<p class="core-note">Is step par badla:
          <b>${escHtml([...changed].join(", "))}</b> (coral flash wali rows).</p>` : ""}
      </div>
      <div>
        <div class="core-card"><h4>Call stack</h4>${stackHtml(step)}</div>
        <div class="core-card" style="margin-top:12px">
          <p class="core-label">Output so far</p>
          <pre class="core-pre">${escHtml(step.stdout || "(abhi kuch print nahi hua)")}</pre>
          ${S.idx === steps.length - 1 ? `<p class="core-note">${
            S.trace.error
              ? "Program error ke saath khatam hua: " + escHtml(
                  typeof S.trace.error === "string" ? S.trace.error
                    : `${S.trace.error.type || "Error"}: ${S.trace.error.message || ""}`)
              : "Program clean khatam ho gaya."}</p>` : ""}
          ${S.trace.truncated ? `<p class="core-note">Trace lamba tha — pehle
            ${steps.length} steps dikha rahe hain.</p>` : ""}
        </div>
      </div>
    </div>`;
  els("[data-frame-line]", body).forEach(b => b.onclick = () => {
    const line = Number(b.dataset.frameLine);
    if (line && typeof jumpToLine === "function") jumpToLine(line);
  });
  const addWatch = () => {
    const v = el("#coreWatchInput").value.trim();
    if (v && !S.watchNames.includes(v)) S.watchNames.push(v);
    updateDebugView();
  };
  el("#coreWatchAdd").onclick = addWatch;
  el("#coreWatchInput").onkeydown = ev => { if (ev.key === "Enter") addWatch(); };
  setDbgStatus(S.paused
    ? `Paused — step ${S.idx + 1}/${steps.length}, line ${step.line ?? "?"}`
    : `Running — step ${S.idx + 1}/${steps.length}`);
}

/* ---------------- 2. Time-Travel ---------------- */
function renderTravel() {
  const p = el("#core-panel-travel");
  if (!p) return;
  p.innerHTML = `
    <div class="core-row">
      <button class="btn btn-primary btn-sm core-ctl" id="coreTravelLoad">
        ${icon("play", 14)} Trace load karo</button>
      <button class="btn btn-ghost btn-sm" id="coreTravelPrev">${icon("prev", 14)}</button>
      <button class="btn btn-ghost btn-sm" id="coreTravelPlay">${icon("play", 14)} Play</button>
      <button class="btn btn-ghost btn-sm" id="coreTravelNext">${icon("next", 14)}</button>
      <input type="range" class="core-scrub" id="coreTravelScrub" min="0" max="0"
        value="0" aria-label="Timeline scrubber">
      <span class="core-status" id="coreTravelCounter"></span>
    </div>
    <p class="core-note">Wahi trace jo Debugger use karta hai — slider ko
      aage-peeche ghumao, program ka past/future dekho. Python only.</p>
    <div id="coreTravelBody" style="margin-top:12px">
      <div class="core-empty">Trace load karo, phir timeline scrub karke har
        step par variables dekho.</div></div>`;
  el("#coreTravelLoad").onclick = async ev => {
    if (!isPython()) {
      el("#coreTravelBody").innerHTML = `<div class="core-err"><b>Python only:</b>
        Time-Travel sirf Python trace par chalta hai.</div>`;
      return;
    }
    const done = busy(ev.currentTarget, "Tracing…");
    try { await fetchTrace(); gotoStep(0); }
    catch (e) { el("#coreTravelBody").innerHTML = errHtml(e, "Trace"); }
    finally { done(); }
  };
  el("#coreTravelPrev").onclick = () => { stopPlay(); gotoStep(S.idx - 1); };
  el("#coreTravelNext").onclick = () => { stopPlay(); gotoStep(S.idx + 1); };
  el("#coreTravelPlay").onclick = ev => S.playing ? stopPlay() : startPlay(ev.currentTarget);
  el("#coreTravelScrub").oninput = ev => { stopPlay(); gotoStep(Number(ev.target.value)); };
}
function startPlay(btn) {
  if (!S.trace?.steps.length) return;
  if (S.idx >= S.trace.steps.length - 1) S.idx = 0;
  S.playing = true; S.paused = false;
  if (btn) btn.innerHTML = `${icon("pause", 14)} Pause`;
  clearInterval(S.playTimer);
  S.playTimer = setInterval(() => {
    if (!document.contains(el("#coreTravelScrub")) ||
        S.idx >= S.trace.steps.length - 1) { stopPlay(); return; }
    gotoStep(S.idx + 1);
  }, 650);
}
function stopPlay() {
  S.playing = false;
  clearInterval(S.playTimer); S.playTimer = null;
  const btn = el("#coreTravelPlay");
  if (btn) btn.innerHTML = `${icon("play", 14)} Play`;
}
function allChanges() {
  const steps = S.trace?.steps || [];
  const out = [];
  for (let i = 1; i < steps.length; i++) {
    for (const name of changedNames(i)) {
      out.push({ step: i, line: steps[i].line, name,
        from: entryText(steps[i - 1].locals?.[name]),
        to: entryText(steps[i].locals?.[name]) });
    }
  }
  return out;
}
function updateTravelView() {
  const body = el("#coreTravelBody");
  if (!body || !S.trace) return;
  const steps = S.trace.steps, step = steps[S.idx];
  const scrub = el("#coreTravelScrub");
  if (scrub) {
    scrub.max = Math.max(0, steps.length - 1);
    scrub.value = S.idx;
    scrub.style.setProperty("--fill",
      `${steps.length > 1 ? S.idx / (steps.length - 1) * 100 : 100}%`);
  }
  const counter = el("#coreTravelCounter");
  if (counter) counter.textContent = steps.length
    ? `Step ${S.idx + 1} / ${steps.length}` : "";
  if (!step) { body.innerHTML = `<div class="core-empty">Trace khaali hai.</div>`; return; }
  const changed = changedNames(S.idx);
  const changes = allChanges();
  const filter = (el("#coreChangeFilter")?.value || "").trim();
  const shown = filter ? changes.filter(c => c.name.includes(filter)) : changes;
  body.innerHTML = `
    <div class="core-grid">
      <div class="core-card">
        <h4>Step ${S.idx + 1} — line ${step.line ?? "?"}
          <span class="muted small">· ${escHtml(step.func)}()</span></h4>
        ${watchTableHtml(step, changed)}
        <p class="core-label" style="margin-top:12px">Output so far</p>
        <pre class="core-pre">${escHtml(step.stdout || "(abhi kuch print nahi hua)")}</pre>
      </div>
      <div class="core-card">
        <h4>Variable kab badla?</h4>
        <input class="input core-input" id="coreChangeFilter" spellcheck="false"
          placeholder="Variable naam se filter (jaise total)"
          value="${escHtml(filter)}">
        <div class="core-changes" style="margin-top:8px">
          ${shown.length ? shown.slice(0, 200).map(c => `
            <button class="core-change ${c.step === S.idx ? "now" : ""}"
              data-change-step="${c.step}">
              <span class="step">#${c.step + 1}</span>
              <span><b>${escHtml(c.name)}</b>: ${escHtml(c.from)}
                <span class="arrow">→</span> ${escHtml(c.to)}
                <span class="muted">(line ${c.line ?? "?"})</span></span>
            </button>`).join("")
            : `<p class="core-note">${filter
                ? "Is naam ka koi change nahi mila."
                : "Abhi tak koi variable change record nahi hua."}</p>`}
          ${shown.length > 200 ? `<p class="core-note">…aur ${shown.length - 200} changes (filter lagao).</p>` : ""}
        </div>
        <p class="core-note">Kisi change par click karo — timeline seedha us
          step par chali jayegi.</p>
      </div>
    </div>`;
  els("[data-change-step]", body).forEach(b => b.onclick = () => {
    stopPlay(); gotoStep(Number(b.dataset.changeStep), { jump: true });
  });
  const f = el("#coreChangeFilter");
  f.oninput = () => {
    const pos = f.selectionStart;
    updateTravelView();
    const nf = el("#coreChangeFilter");
    nf.focus(); nf.setSelectionRange(pos, pos);
  };
}

/* ---------------- 3. Flowchart ---------------- */
function renderFlow() {
  const p = el("#core-panel-flow");
  if (!p) return;
  p.innerHTML = `
    <div class="core-row">
      <button class="btn btn-primary btn-sm core-ctl" id="coreFlowBtn">
        ${icon("layers", 14)} Flowchart banao</button>
      <span class="core-status" id="coreFlowStatus"></span>
    </div>
    <p class="core-note">Tab khula hai to code badalte hi flowchart khud
      update hoga (debounced). Kisi node par click karo — editor us line par
      jump karega. Diamond = decision, parallelogram = input/output.</p>
    <div id="coreFlowBody" style="margin-top:12px">
      <div class="core-empty">Flowchart banao dabao — code ka naksha yahin banega.</div>
    </div>`;
  el("#coreFlowBtn").onclick = () => loadFlowchart();
}
function normaliseFlow(res) {
  const nodes = (res?.nodes || []).map((n, i) => ({
    id: String(n.id ?? i),
    label: n.label ?? n.text ?? n.code ?? n.name ?? ("step " + (i + 1)),
    type: String(n.type || n.kind || n.shape || "process").toLowerCase(),
    line: n.line ?? n.lineno ?? null,
  }));
  const edges = (res?.edges || res?.links || []).map(e => ({
    from: String(e.from ?? e.source ?? e.src ?? ""),
    to: String(e.to ?? e.target ?? e.dst ?? ""),
    label: e.label ?? e.condition ?? "",
  })).filter(e => e.from && e.to);
  return { nodes, edges };
}
async function loadFlowchart(auto = false) {
  const body = el("#coreFlowBody");
  if (!body) return;
  const status = el("#coreFlowStatus");
  if (status) status.textContent = auto ? "Code badla — update ho raha hai…" : "Ban raha hai…";
  try {
    const res = await coreApi("/api/core/flowchart",
      { code: code(), language: lang() });
    const { nodes, edges } = normaliseFlow(res);
    S.flowLoaded = true;
    if (status) status.textContent = nodes.length
      ? `${nodes.length} nodes · ${edges.length} edges` : "";
    body.innerHTML = nodes.length ? flowSvg(nodes, edges)
      : `<div class="core-empty">Backend ne koi node nahi bheja — code me kuch
         likha hai na?</div>`;
    els(".core-node", body).forEach(g => g.onclick = () => {
      const line = Number(g.dataset.line);
      if (line && typeof jumpToLine === "function") jumpToLine(line);
    });
  } catch (e) {
    if (status) status.textContent = "";
    body.innerHTML = errHtml(e, "Flowchart");
  }
}
function flowSvg(nodes, edges) {
  /* Layered layout: depth = longest path from a root (BFS relaxation,
     cycle-safe via iteration cap), siblings spread horizontally. */
  const byId = new Map(nodes.map(n => [n.id, n]));
  const depth = new Map(nodes.map(n => [n.id, 0]));
  const hasIncoming = new Set(edges.map(e => e.to));
  for (let iter = 0; iter < nodes.length; iter++) {
    let moved = false;
    for (const e of edges) {
      if (!byId.has(e.from) || !byId.has(e.to)) continue;
      const d = depth.get(e.from) + 1;
      if (d > depth.get(e.to) && d <= nodes.length) { depth.set(e.to, d); moved = true; }
    }
    if (!moved) break;
  }
  const layers = new Map();
  nodes.forEach(n => {
    const d = depth.get(n.id);
    if (!layers.has(d)) layers.set(d, []);
    layers.get(d).push(n);
  });
  const W = 210, H = 64, GX = 36, GY = 44;
  const maxCols = Math.max(...[...layers.values()].map(l => l.length), 1);
  const width = Math.max(560, maxCols * (W + GX) + GX);
  const height = (Math.max(...depth.values(), 0) + 1) * (H + GY) + GY;
  const pos = new Map();
  [...layers.entries()].sort((a, b) => a[0] - b[0]).forEach(([d, layer]) => {
    const rowW = layer.length * (W + GX) - GX;
    layer.forEach((n, i) => pos.set(n.id, {
      x: (width - rowW) / 2 + i * (W + GX), y: GY / 2 + d * (H + GY),
    }));
  });
  const fills = {
    start: "rgba(99,91,255,.16)", end: "rgba(99,91,255,.16)",
    decision: "rgba(255,122,89,.16)", condition: "rgba(255,122,89,.16)",
    loop: "rgba(244,114,182,.14)", io: "rgba(14,165,233,.13)",
    input: "rgba(14,165,233,.13)", output: "rgba(14,165,233,.13)",
    process: "rgba(255,255,255,.88)", call: "rgba(169,96,238,.13)",
    return: "rgba(99,91,255,.12)",
  };
  const shape = n => {
    const { x, y } = pos.get(n.id);
    const fill = fills[n.type] || fills.process;
    const stroke = "rgba(99,91,255,.45)";
    if (n.type === "decision" || n.type === "condition")
      return `<polygon class="shape" points="${x + W / 2},${y} ${x + W},${y + H / 2}
        ${x + W / 2},${y + H} ${x},${y + H / 2}" fill="${fill}" stroke="${stroke}"/>`;
    if (["io", "input", "output"].includes(n.type))
      return `<polygon class="shape" points="${x + 22},${y} ${x + W},${y}
        ${x + W - 22},${y + H} ${x},${y + H}" fill="${fill}" stroke="${stroke}"/>`;
    const rx = (n.type === "start" || n.type === "end") ? H / 2 : 13;
    return `<rect class="shape" x="${x}" y="${y}" width="${W}" height="${H}"
      rx="${rx}" fill="${fill}" stroke="${stroke}"/>`;
  };
  const wrap = label => {
    const text = String(label).replace(/\s+/g, " ").trim();
    if (text.length <= 30) return [text];
    const cut = text.lastIndexOf(" ", 30);
    const first = text.slice(0, cut > 8 ? cut : 30);
    let rest = text.slice(first.length).trim();
    if (rest.length > 30) rest = rest.slice(0, 29) + "…";
    return [first, rest];
  };
  const edgeSvg = edges.filter(e => pos.has(e.from) && pos.has(e.to)).map(e => {
    const a = pos.get(e.from), b = pos.get(e.to);
    const x1 = a.x + W / 2, y1 = a.y + H, x2 = b.x + W / 2, y2 = b.y;
    const back = y2 <= y1;
    const path = back
      ? `M ${a.x + W} ${a.y + H / 2} C ${a.x + W + 54} ${a.y + H / 2},
         ${b.x + W + 54} ${b.y + H / 2}, ${b.x + W + 4} ${b.y + H / 2}`
      : `M ${x1} ${y1} C ${x1} ${y1 + 22}, ${x2} ${y2 - 22}, ${x2} ${y2 - 3}`;
    const lx = back ? Math.max(a.x, b.x) + W + 40 : (x1 + x2) / 2 + 7;
    const ly = back ? (a.y + b.y) / 2 + H / 2 : (y1 + y2) / 2;
    return `<path class="core-edge" d="${path}" marker-end="url(#coreArrow)"/>
      ${e.label ? `<text class="core-edge-label" x="${lx}" y="${ly}"
        text-anchor="middle">${escHtml(e.label)}</text>` : ""}`;
  }).join("");
  const nodeSvg = nodes.map(n => {
    const { x, y } = pos.get(n.id);
    const lines = wrap(n.label);
    return `<g class="core-node" data-line="${n.line ?? ""}">
      ${shape(n)}
      ${lines.map((ln, i) => `<text x="${x + W / 2}"
        y="${y + H / 2 + (i - (lines.length - 1) / 2) * 15 + 4}"
        text-anchor="middle">${escHtml(ln)}</text>`).join("")}
      ${n.line ? `<text class="sub" x="${x + W / 2}" y="${y + H - 6}"
        text-anchor="middle">line ${n.line} · ${escHtml(n.type)}</text>` : ""}
    </g>`;
  }).join("");
  return `<div class="core-flow-wrap"><svg width="${width}" height="${height}"
    viewBox="0 0 ${width} ${height}" role="img" aria-label="Code flowchart">
    <defs><marker id="coreArrow" viewBox="0 0 10 10" refX="9" refY="5"
      markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="rgba(10,37,64,.55)"/></marker></defs>
    ${edgeSvg}${nodeSvg}</svg></div>`;
}

/* ---------------- 4. Structures + Memory ---------------- */
function renderStruct() {
  const p = el("#core-panel-struct");
  if (!p) return;
  p.innerHTML = `
    <div class="core-row">
      <button class="btn btn-primary btn-sm core-ctl" id="coreStructBtn">
        ${icon("layers", 14)} Inspect karo</button>
      <button class="btn btn-ghost btn-sm" id="coreStructPrev">${icon("prev", 14)}</button>
      <input type="range" class="core-scrub" id="coreStructScrub" min="0" max="0"
        value="0" aria-label="Step slider">
      <button class="btn btn-ghost btn-sm" id="coreStructNext">${icon("next", 14)}</button>
      <span class="core-status" id="coreStructCounter"></span>
    </div>
    <p class="core-note">Har step par data structures ki tasveer — list ke
      dabbe, dict ki table, linked-list ke nodes, tree/graph — aur neeche
      memory map: stack frames aur heap boxes, refs ke arrows ke saath.
      Python only.</p>
    <div id="coreStructBody" style="margin-top:12px">
      <div class="core-empty">Inspect dabao — structures aur memory yahin dikhenge.</div>
    </div>`;
  el("#coreStructBtn").onclick = ev => loadInspect(ev.currentTarget);
  el("#coreStructPrev").onclick = () => gotoInspect(S.inspectIdx - 1);
  el("#coreStructNext").onclick = () => gotoInspect(S.inspectIdx + 1);
  el("#coreStructScrub").oninput = ev => gotoInspect(Number(ev.target.value));
}
function normaliseInspect(res) {
  const raw = res?.steps || res?.snapshots || res?.frames_steps ||
    (res ? [res] : []);
  return raw.map(s => ({
    line: s.line ?? s.lineno ?? null,
    func: s.func || s.function || "<module>",
    locals: s.locals || s.variables || s.vars || {},
    structures: s.structures || s.data_structures || null,
    memory: s.memory || null,
    heap: s.heap || s.objects || {},
    stack: (s.stack || s.call_stack || s.frames || []).map(f =>
      typeof f === "string" ? { func: f, line: null, locals: {} }
        : { func: f.func || f.name || "?", line: f.line ?? null,
            locals: f.locals || f.variables || {} }),
    stdout: s.stdout ?? s.stdout_so_far ?? s.output ?? "",
  }));
}
async function loadInspect(btn) {
  const body = el("#coreStructBody");
  if (!isPython()) {
    body.innerHTML = `<div class="core-err"><b>Python only:</b> Structures
      inspect sirf Python code par chalta hai.</div>`;
    return;
  }
  const done = busy(btn, "Inspecting…");
  try {
    const res = await coreApi("/api/core/inspect", {
      code: code(), stdin: stdinValue(), language: lang(),
    });
    S.inspect = normaliseInspect(res);
    const firstInteresting = S.inspect.findIndex(st =>
      (st.structures && st.structures.length) ||
      Object.keys(st.locals || {}).length);
    S.inspectIdx = Math.max(0, firstInteresting);
    if (res?.error && !S.inspect.length)
      body.innerHTML = errHtml(new Error(
        typeof res.error === "string" ? res.error
          : `${res.error.type || "Error"}: ${res.error.message || ""}`), "Inspect");
    else gotoInspect(S.inspectIdx);
  } catch (e) { body.innerHTML = errHtml(e, "Inspect"); }
  finally { done(); }
}
function gotoInspect(idx) {
  if (!S.inspect?.length) return;
  S.inspectIdx = Math.max(0, Math.min(idx, S.inspect.length - 1));
  const scrub = el("#coreStructScrub");
  if (scrub) {
    scrub.max = S.inspect.length - 1;
    scrub.value = S.inspectIdx;
    scrub.style.setProperty("--fill",
      `${S.inspect.length > 1 ? S.inspectIdx / (S.inspect.length - 1) * 100 : 100}%`);
  }
  const counter = el("#coreStructCounter");
  if (counter) counter.textContent =
    `Step ${S.inspectIdx + 1} / ${S.inspect.length}` +
    (S.inspect[S.inspectIdx].line ? ` · line ${S.inspect[S.inspectIdx].line}` : "");
  updateStructView();
}
function isRef(v) {
  return v && typeof v === "object" && !Array.isArray(v) &&
    (v.$ref !== undefined || v.ref !== undefined);
}
function refId(v) { return String(v.$ref ?? v.ref); }
function deref(v, heap) {
  if (!isRef(v)) return v;
  const obj = heap?.[refId(v)];
  if (!obj) return v;
  return entryValue(obj.value !== undefined ? obj : (obj.fields || obj));
}
function looksLikeNode(v) {
  return v && typeof v === "object" && !Array.isArray(v) &&
    ("next" in v) && ("val" in v || "value" in v || "data" in v);
}
function looksLikeTree(v) {
  return v && typeof v === "object" && !Array.isArray(v) &&
    ("left" in v || "right" in v) && ("val" in v || "value" in v || "data" in v);
}
function nodeVal(v) { return v.val ?? v.value ?? v.data; }
function structHtml(name, rawValue, heap, prevValue) {
  const value = deref(rawValue, heap);
  const head = `<div class="core-struct-head"><strong>${escHtml(name)}</strong>
    <span>${escHtml(entryType(rawValue))}</span></div>`;
  const wrap = inner => `<div class="core-struct">${head}${inner}</div>`;
  if (Array.isArray(value)) {
    if (!value.length) return wrap(`<div class="core-cells">
      <span class="core-cell">empty list</span></div>`);
    return wrap(`<div class="core-cells">${value.slice(0, 28).map((v, i) => `
      <span class="core-cell-wrap">
        <span class="core-cell ${prevValue !== undefined &&
          JSON.stringify(prevValue?.[i]) !== JSON.stringify(v) ? "changed" : ""}"
          >${escHtml(fmtVal(deref(v, heap)))}</span><small>${i}</small>
      </span>`).join("")}${value.length > 28
        ? `<span class="muted small">+${value.length - 28} more</span>` : ""}</div>`);
  }
  if (looksLikeNode(value)) {
    const chain = [];
    let cur = value, guard = 0;
    while (cur && looksLikeNode(cur) && guard++ < 24) {
      chain.push(nodeVal(cur));
      cur = deref(cur.next, heap);
    }
    return wrap(`<div class="core-ll">${chain.map((v, i) => `
      ${i ? '<span class="core-ll-arrow">→</span>' : ""}
      <span class="core-ll-node"><span class="v">${escHtml(fmtVal(v))}</span>
      <span class="n">next</span></span>`).join("")}
      <span class="core-ll-arrow">→</span>
      <span class="core-cell">${cur ? "…" : "None"}</span></div>`);
  }
  if (looksLikeTree(value)) return wrap(treeSvg(value, heap));
  if (value && typeof value === "object") {
    const entries = Object.entries(value);
    const isGraph = entries.length > 1 &&
      entries.every(([, v]) => Array.isArray(deref(v, heap)));
    if (isGraph) return wrap(graphSvg(entries, heap));
    if (!entries.length) return wrap(`<span class="core-cell">empty dict</span>`);
    return wrap(`<table class="core-dict">${entries.slice(0, 24).map(([k, v]) => `
      <tr><td>${escHtml(k)}</td><td>→</td>
      <td>${escHtml(fmtVal(deref(v, heap)))}</td></tr>`).join("")}</table>`);
  }
  return wrap(`<span class="core-cell">${escHtml(fmtVal(value))}</span>`);
}
function treeSvg(root, heap) {
  const nodes = [], edges = [];
  (function walk(v, depth, x) {
    if (!v || !looksLikeTree(v) || nodes.length > 63) return;
    const id = nodes.length;
    nodes.push({ id, label: fmtVal(nodeVal(v)), depth, x });
    const spread = Math.pow(2, Math.max(0, 4 - depth)) * 34;
    [["left", -spread], ["right", spread]].forEach(([side, dx]) => {
      const child = deref(v[side], heap);
      if (child && looksLikeTree(child)) {
        edges.push([id, nodes.length]);
        walk(child, depth + 1, x + dx);
      }
    });
  })(root, 0, 0);
  if (!nodes.length) return `<span class="core-cell">empty tree</span>`;
  const minX = Math.min(...nodes.map(n => n.x)) - 40;
  const width = Math.max(...nodes.map(n => n.x)) - minX + 40;
  const height = (Math.max(...nodes.map(n => n.depth)) + 1) * 64 + 16;
  const px = n => n.x - minX, py = n => 30 + n.depth * 64;
  return `<svg class="core-tree" width="${Math.min(width, 860)}" height="${height}"
    viewBox="0 0 ${width} ${height}" role="img" aria-label="Tree">
    ${edges.map(([a, b]) => `<line class="edge" x1="${px(nodes[a])}" y1="${py(nodes[a])}"
      x2="${px(nodes[b])}" y2="${py(nodes[b])}"/>`).join("")}
    ${nodes.map(n => `<circle cx="${px(n)}" cy="${py(n)}" r="19"
      fill="rgba(99,91,255,.13)" stroke="rgba(99,91,255,.55)"/>
      <text x="${px(n)}" y="${py(n) + 4}" text-anchor="middle"
      >${escHtml(String(n.label).slice(0, 5))}</text>`).join("")}</svg>`;
}
function graphSvg(entries, heap) {
  const names = entries.map(([k]) => String(k)).slice(0, 14);
  const R = 96, C = 130;
  const at = i => [C + R * Math.cos(2 * Math.PI * i / names.length - Math.PI / 2),
                   C + R * Math.sin(2 * Math.PI * i / names.length - Math.PI / 2)];
  const idx = new Map(names.map((n, i) => [n, i]));
  const edges = [];
  entries.slice(0, 14).forEach(([k, v]) => {
    (deref(v, heap) || []).forEach(t => {
      const target = String(Array.isArray(t) ? t[0] : t);
      if (idx.has(target)) edges.push([idx.get(String(k)), idx.get(target)]);
    });
  });
  return `<svg class="core-tree" width="260" height="260" viewBox="0 0 260 260"
    role="img" aria-label="Graph">
    ${edges.map(([a, b]) => `<line class="edge" x1="${at(a)[0]}" y1="${at(a)[1]}"
      x2="${at(b)[0]}" y2="${at(b)[1]}"/>`).join("")}
    ${names.map((n, i) => `<circle cx="${at(i)[0]}" cy="${at(i)[1]}" r="17"
      fill="rgba(244,114,182,.14)" stroke="rgba(244,114,182,.6)"/>
      <text x="${at(i)[0]}" y="${at(i)[1] + 4}" text-anchor="middle"
      >${escHtml(n.slice(0, 4))}</text>`).join("")}</svg>
    <p class="core-note">Adjacency: ${entries.slice(0, 14).map(([k, v]) =>
      `<b>${escHtml(k)}</b> → ${escHtml(fmtVal(deref(v, heap)))}`).join(" · ")}</p>`;
}
function valueWithRefs(v, heap) {
  if (isRef(v))
    return `<span class="core-ref" data-ref="${escHtml(refId(v))}">→ heap#${escHtml(refId(v))}</span>`;
  const value = entryValue(v);
  if (Array.isArray(value))
    return "[" + value.slice(0, 10).map(x => valueWithRefs(x, heap)).join(", ") + "]";
  if (value && typeof value === "object")
    return "{" + Object.entries(value).slice(0, 8)
      .map(([k, x]) => `${escHtml(k)}: ${valueWithRefs(x, heap)}`).join(", ") + "}";
  return escHtml(entryText(v));
}
function backendStructHtml(st, snap, prev) {
  const name = st.var || st.name || "structure";
  const kind = st.kind || st.type || "";
  const render = st.render || {};
  const prevVal = prev ? entryValue(prev.locals?.[name]) : undefined;
  const head = `<div class="core-struct-head"><strong>${escHtml(name)}</strong>
    <span>${escHtml(kind)}${st.confidence
      ? " · confidence " + escHtml(st.confidence) : ""}</span></div>
    ${st.note ? `<p class="core-note" style="margin:0 0 6px">${escHtml(st.note)}</p>` : ""}`;
  const wrap = inner => `<div class="core-struct">${head}${inner}</div>`;
  if (kind === "list" || kind === "set")
    return wrap(structHtml("", render.items || [], {}, prevVal)
      .replace(/<div class="core-struct-head">[\s\S]*?<\/div>/, "")
      .replace(/^<div class="core-struct">|<\/div>$/g, ""));
  if (kind === "dict")
    return wrap(`<table class="core-dict">${(render.entries || [])
      .slice(0, 24).map(([k, v]) => `<tr><td>${escHtml(k)}</td><td>→</td>
        <td>${escHtml(fmtVal(v))}</td></tr>`).join("") ||
      '<tr><td>empty dict</td></tr>'}</table>`);
  if (kind === "graph")
    return wrap(graphSvg(render.adjacency || [], {}));
  if (kind === "string")
    return wrap(`<div class="core-cells">${[...(render.text || "")]
      .slice(0, 40).map((ch, i) => `<span class="core-cell-wrap">
        <span class="core-cell">${escHtml(ch === " " ? "·" : ch)}</span>
        <small>${i}</small></span>`).join("")}</div>`);
  if (kind === "linked-list")
    return wrap(`<div class="core-ll">${(render.nodes || []).map((n, i) => `
      ${i ? '<span class="core-ll-arrow">→</span>' : ""}
      <span class="core-ll-node"><span class="v">${escHtml(fmtVal(n))}</span>
      <span class="n">next</span></span>`).join("")}
      <span class="core-ll-arrow">→</span><span class="core-cell">None</span></div>`);
  if (kind === "tree") {
    const vals = render.values || [];
    return wrap(vals.length
      ? `<div class="core-cells">${vals.map((v, i) => `
          <span class="core-cell-wrap"><span class="core-cell">${escHtml(v)}</span>
          <small>${i === 0 ? "root" : "node " + i}</small></span>`).join("")}</div>
         <p class="core-note">Tree ke node values (level order ka andaza) —
           poori shape ke liye repr: <span class="core-mono">${escHtml(
             (render.repr || "").slice(0, 160))}</span></p>`
      : `<span class="core-cell">${escHtml(render.repr || "tree")}</span>`);
  }
  return wrap(`<span class="core-cell">${escHtml(render.repr ||
    fmtVal(st.data ?? st.value ?? ""))}</span>`);
}
function updateStructView() {
  const body = el("#coreStructBody");
  if (!body || !S.inspect?.length) return;
  const snap = S.inspect[S.inspectIdx];
  const prev = S.inspect[S.inspectIdx - 1];
  const heap = snap.heap || {};
  let structsHtml;
  if (Array.isArray(snap.structures) && snap.structures.length) {
    structsHtml = snap.structures.map(st =>
      backendStructHtml(st, snap, prev)).join("");
  } else {
    const names = Object.keys(snap.locals || {});
    structsHtml = names.length
      ? names.map(name => structHtml(name, entryValue(snap.locals[name]), heap,
          prev ? entryValue(prev.locals?.[name]) : undefined)).join("")
      : `<p class="core-note">Is step par koi variable nahi hai.</p>`;
  }
  const mem = snap.memory;
  const frames = mem?.stack?.length
    ? mem.stack.map(f => ({
        func: f.func || f.name || "?", line: f.line ?? null,
        locals: Object.fromEntries((f.vars || []).map(name =>
          [name, snap.locals?.[name] ?? ""])),
        varNames: f.vars || [],
      }))
    : snap.stack.length ? snap.stack
    : [{ func: snap.func, line: snap.line, locals: snap.locals }];
  const heapList = Array.isArray(mem?.heap) ? mem.heap : null;
  const heapEntries = heapList
    ? heapList.map(h => [String(h.id ?? h.var ?? "?"), h])
    : Object.entries(heap);
  const refTargetFor = name => {
    const hit = heapEntries.find(([, h]) =>
      h && typeof h === "object" &&
      (h.var === name || (h.refs || []).includes(name)));
    return hit ? hit[0] : null;
  };
  body.innerHTML = `
    <div class="core-card"><h4>Data structures
      <span class="muted small">· step ${S.inspectIdx + 1}${snap.line
        ? " · line " + snap.line : ""}</span></h4>${structsHtml}</div>
    <div class="core-card" style="margin-top:12px">
      <h4>Memory map</h4>
      <div class="core-mem" id="coreMem">
        <svg class="core-mem-svg" id="coreMemSvg"></svg>
        <div><p class="core-label">Stack frames</p>
          ${frames.map(f => `<div class="core-frame-box">
            <h5>${escHtml(f.func)}()${f.line ? " · line " + f.line : ""}</h5>
            ${Object.keys(f.locals || {}).length
              ? Object.entries(f.locals).map(([k, v]) => {
                  const target = refTargetFor(k);
                  return `<div class="core-mono"><b>${escHtml(k)}</b> =
                    ${v === "" ? "" : valueWithRefs(v, heap)}
                    ${target ? `<span class="core-ref" data-ref="${escHtml(target)}"
                      >→ ${escHtml(target)}</span>` : ""}</div>`;
                }).join("")
              : '<span class="muted small">no locals</span>'}
          </div>`).join("")}
        </div>
        <div><p class="core-label">Heap</p>
          ${heapEntries.length ? heapEntries.slice(0, 40).map(([id, obj]) => `
            <div class="core-heap-box" data-heap="${escHtml(id)}">
              <b>${escHtml(String(id).startsWith("obj") || String(id).startsWith("heap")
                ? id : "heap#" + id)}</b>
              <span class="muted">${escHtml(obj?.type || "")}${
                obj?.var ? " · " + escHtml(obj.var) : ""}</span><br>
              ${obj?.repr !== undefined ? escHtml(obj.repr)
                : valueWithRefs(obj?.value !== undefined ? obj.value
                    : (obj?.fields || obj), heap)}
              ${obj?.refs?.length ? `<br><span class="muted">refs:
                ${escHtml(obj.refs.join(", "))}</span>` : ""}
            </div>`).join("")
            : `<p class="core-note">Heap khaali hai — is step par koi object
               allocate nahi hua (ya backend ne heap nahi bheja).</p>`}
        </div>
      </div>
      ${snap.stdout ? `<p class="core-label" style="margin-top:10px">Output so far</p>
        <pre class="core-pre">${escHtml(snap.stdout)}</pre>` : ""}
    </div>`;
  requestAnimationFrame(drawRefArrows);
}
function drawRefArrows() {
  const wrap = el("#coreMem"), svg = el("#coreMemSvg");
  if (!wrap || !svg) return;
  const base = wrap.getBoundingClientRect();
  const lines = [];
  els("[data-ref]", wrap).forEach(chip => {
    const target = wrap.querySelector(
      `[data-heap="${CSS.escape(chip.dataset.ref)}"]`);
    if (!target) return;
    const a = chip.getBoundingClientRect(), b = target.getBoundingClientRect();
    const x1 = a.right - base.left, y1 = a.top + a.height / 2 - base.top;
    const x2 = b.left - base.left, y2 = b.top + Math.min(18, b.height / 2) - base.top;
    lines.push(`<path d="M ${x1} ${y1} C ${x1 + 34} ${y1}, ${x2 - 34} ${y2},
      ${x2 - 3} ${y2}" fill="none" stroke="rgba(99,91,255,.55)"
      stroke-width="1.6" marker-end="url(#coreMemArrow)"/>`);
  });
  svg.setAttribute("viewBox", `0 0 ${base.width} ${base.height}`);
  svg.innerHTML = `<defs><marker id="coreMemArrow" viewBox="0 0 10 10" refX="9"
    refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
    <path d="M 0 0 L 10 5 L 0 10 z" fill="rgba(99,91,255,.7)"/></marker></defs>`
    + lines.join("");
}

/* ---------------- 5. Explain + Review + Fingerprint ---------------- */
function renderExplain() {
  const p = el("#core-panel-explain");
  if (!p) return;
  p.innerHTML = `
    <div class="core-row">
      <button class="btn btn-primary btn-sm core-ctl" id="coreAnalyzeBtn">
        ${icon("spark", 14)} Analyze karo</button>
      <span class="core-status" id="coreAnalyzeStatus"></span>
    </div>
    <p class="core-note">Fingerprint batayega code kaunsa pattern hai
      (two-pointer, DP, BFS…) confidence aur evidence ke saath; Explain har
      line ko Hinglish me samjhayega; Review sudhaar ke cards dega aur lint
      warnings editor me squiggle ban kar dikhengi. Kisi bhi cheez par click
      karo — editor us line par jayega.</p>
    <div id="coreAnalyzeBody" style="margin-top:12px">
      <div class="core-empty">Analyze dabao — pattern, line-by-line Hinglish
        aur review yahin aayega.</div></div>`;
  el("#coreAnalyzeBtn").onclick = ev => loadAnalyze(ev.currentTarget);
}
async function loadAnalyze(btn) {
  const body = el("#coreAnalyzeBody");
  const done = busy(btn, "Analyzing…");
  try {
    const res = await coreApi("/api/core/analyze",
      { code: code(), language: lang() });
    renderAnalyze(res);
  } catch (e) { body.innerHTML = errHtml(e, "Analyze"); }
  finally { done(); }
}
function evidenceLine(ev) {
  if (typeof ev === "number") return ev;
  return ev?.line ?? ev?.lineno ?? null;
}
function renderAnalyze(res) {
  const body = el("#coreAnalyzeBody");
  const patterns = res?.fingerprint?.patterns || res?.fingerprint ||
    res?.patterns || res?.fingerprints || [];
  const explain = res?.explain || res?.explanation || res?.lines || [];
  const review = res?.review || res?.reviews || res?.suggestions || [];
  const lint = res?.lint || res?.lints || res?.warnings || [];
  const complexity = res?.complexity || res?.fingerprint?.complexity || null;
  applyLintMarkers(lint);
  const status = el("#coreAnalyzeStatus");
  if (status) status.textContent = lint.length
    ? `${lint.length} lint warning${lint.length > 1 ? "s" : ""} editor me mark ki`
    : "";
  body.innerHTML = `
    <div class="core-card">
      <h4>Pattern fingerprint</h4>
      ${Array.isArray(patterns) && patterns.length ? `<div class="core-row">
        ${patterns.map(pt => {
          const name = pt.name || pt.pattern || pt.label || "pattern";
          const conf = pt.confidence ?? pt.score ?? null;
          const confText = conf === null ? ""
            : (conf <= 1 ? Math.round(conf * 100) + "%" : Math.round(conf) + "%");
          const evLines = (pt.evidence || pt.lines || [])
            .map(evidenceLine).filter(Boolean);
          return `<button class="core-chip" data-jump-line="${evLines[0] ?? ""}"
            title="${escHtml((pt.evidence || []).map(e =>
              typeof e === "string" ? e : (e.text || e.reason || "")).join(" · "))}">
            ${escHtml(name)}${confText
              ? `<span class="conf">${confText}</span>` : ""}
            ${evLines.length ? `<span class="muted">line ${evLines.join(", ")}</span>` : ""}
          </button>`;
        }).join("")}</div>`
        : `<p class="core-note">${escHtml(res?.fingerprint?.suggestion ||
            "Koi jaana-pehchana pattern confidently nahi mila.")}</p>`}
      ${complexity ? `<p class="core-note" style="margin-top:10px">Complexity:
        <b>${escHtml(typeof complexity === "string" ? complexity
          : `time ${complexity.time || "?"} · space ${complexity.space || "?"}`)}</b></p>` : ""}
      ${patterns.some?.(pt => pt.why || pt.reason) ? patterns
        .filter(pt => pt.why || pt.reason).map(pt =>
          `<p class="core-note"><b>${escHtml(pt.name || pt.pattern)}:</b>
            ${escHtml(pt.why || pt.reason)}</p>`).join("") : ""}
    </div>
    <div class="core-grid" style="margin-top:12px">
      <div class="core-card">
        <h4>Line-by-line — Hinglish me</h4>
        ${Array.isArray(explain) && explain.length
          ? `<div class="core-explain">${explain.map(item => {
              const line = typeof item === "string" ? null
                : (item.line ?? item.lineno ?? null);
              const text = typeof item === "string" ? item
                : (item.text || item.explain || item.explanation ||
                   item.hinglish || "");
              return `<button class="core-explain-row" data-jump-line="${line ?? ""}">
                <span class="ln">${line ? "line " + line : "·"}</span>
                <span>${escHtml(text)}</span></button>`;
            }).join("")}</div>`
          : `<p class="core-note">Explain khaali aaya.</p>`}
      </div>
      <div class="core-card">
        <h4>Review</h4>
        ${Array.isArray(review) && review.length
          ? `<div class="core-review">${review.map(r => {
              const sev = String(r.severity || r.level || "info").toLowerCase();
              const line = r.line ?? r.lineno ?? null;
              return `<button class="core-card core-review-card"
                data-jump-line="${line ?? ""}">
                <span class="core-sev ${escHtml(sev)}">${escHtml(sev)}</span>
                <div><b>${escHtml(r.title || r.message || "Suggestion")}</b></div>
                ${r.title && (r.message || r.detail)
                  ? `<p class="core-note">${escHtml(r.message || r.detail)}</p>` : ""}
                ${line ? `<p class="core-note">line ${line} — click karke dekho</p>` : ""}
              </button>`;
            }).join("")}</div>`
          : `<p class="core-note">Review me koi card nahi aaya — code saaf lag raha hai.</p>`}
        ${lint.length ? `<h4 style="margin-top:14px">Lint</h4>
          <div class="core-explain">${lint.map(l => `
            <button class="core-explain-row" data-jump-line="${l.line ?? ""}">
              <span class="ln">line ${l.line ?? "?"}</span>
              <span>${escHtml(l.message || l.text || "")}
                <span class="muted">${escHtml(l.code || l.rule || "")}</span></span>
            </button>`).join("")}</div>` : ""}
      </div>
    </div>`;
  els("[data-jump-line]", body).forEach(b => b.onclick = () => {
    const line = Number(b.dataset.jumpLine);
    if (line && typeof jumpToLine === "function") jumpToLine(line);
  });
}
function applyLintMarkers(lint) {
  const ed = typeof state !== "undefined" ? state.editor : null;
  if (!ed || !window.monaco) return;
  const model = ed.getModel();
  const markers = (lint || []).filter(l => l.line).map(l => {
    const line = Math.min(l.line, model.getLineCount());
    const sev = String(l.severity || "warning").toLowerCase();
    return {
      severity: sev === "error" ? monaco.MarkerSeverity.Error
        : sev === "info" ? monaco.MarkerSeverity.Info
        : monaco.MarkerSeverity.Warning,
      message: (l.code || l.rule ? `[${l.code || l.rule}] ` : "") +
        (l.message || l.text || "Lint"),
      startLineNumber: line,
      startColumn: l.column || l.col || 1,
      endLineNumber: line,
      endColumn: l.end_column || model.getLineMaxColumn(line),
    };
  });
  monaco.editor.setModelMarkers(model, "core-lint", markers);
}

/* ---------------- 6. Ask Code ---------------- */
function renderAsk() {
  const p = el("#core-panel-ask");
  if (!p) return;
  const presets = ["x kyun badla?", "Loop kitni baar chala?",
    "Output kahan se aaya?", "Sabse zyada time kahan laga?",
    "Koi variable kabhi use hi nahi hua?"];
  p.innerHTML = `
    <div class="core-row">
      <input class="input core-input" id="coreAskInput" style="flex:1;min-width:220px"
        placeholder="Apne code se sawal poochho — jaise: total kyun badla?" spellcheck="false">
      <button class="btn btn-primary btn-sm" id="coreAskBtn">Poochho</button>
    </div>
    <div class="core-row" style="margin-top:10px">
      ${presets.map(q => `<button class="core-chip" data-ask-preset="${escHtml(q)}">${escHtml(q)}</button>`).join("")}
    </div>
    <p class="core-note">Jawab trace ke evidence ke saath aayega — kaunsi
      step, kaunsi line, value kya se kya hui. Python trace par based hai.</p>
    <div id="coreAskBody" style="margin-top:12px">
      <div class="core-empty">Sawal likho ya upar wala chip dabao.</div></div>`;
  el("#coreAskBtn").onclick = ev => askCode(ev.currentTarget);
  el("#coreAskInput").onkeydown = ev => {
    if (ev.key === "Enter") askCode(el("#coreAskBtn"));
  };
  els("[data-ask-preset]", p).forEach(b => b.onclick = () => {
    el("#coreAskInput").value = b.dataset.askPreset;
    askCode(el("#coreAskBtn"));
  });
}
async function askCode(btn) {
  const question = el("#coreAskInput").value.trim();
  const body = el("#coreAskBody");
  if (!question) { toast("Pehle sawal likho.", true); return; }
  const done = busy(btn, "Soch raha hai…");
  try {
    const res = await coreApi("/api/core/ask", {
      code: code(), question, stdin: stdinValue(), language: lang(),
    });
    const answer = res?.answer || res?.response || res?.text || "";
    const evidence = res?.evidence || res?.timeline || res?.steps || [];
    body.innerHTML = `
      <div class="core-card">
        <p class="core-label">Sawal</p>
        <p class="core-answer"><b>${escHtml(question)}</b></p>
        <p class="core-label" style="margin-top:12px">Jawab</p>
        <div class="core-answer">${answer
          ? escHtml(answer).replace(/`([^`]+)`/g, "<code>$1</code>")
              .split("\n").map(l => `<div>${l}</div>`).join("")
          : "Backend ne jawab khaali bheja."}</div>
      </div>
      ${Array.isArray(evidence) && evidence.length ? `
      <div class="core-card" style="margin-top:12px">
        <h4>Evidence timeline</h4>
        <div class="core-changes">
          ${evidence.map(ev => {
            const step = ev.step ?? ev.step_index ?? ev.index ?? null;
            const line = ev.line ?? ev.lineno ?? null;
            const from = ev.from ?? ev.old ?? ev.old_repr;
            const to = ev.to ?? ev.new ?? ev.new_repr;
            const text = ev.text || ev.description ||
              [ev.var || ev.name,
               from !== undefined && from !== null || to !== undefined
                 ? `${from ?? "∅"} → ${to ?? "∅"}` : "",
               ev.value !== undefined ? "= " + fmtVal(ev.value) : ""]
                .filter(Boolean).join(" ");
            return `<button class="core-change" data-ev-step="${step ?? ""}"
              data-ev-line="${line ?? ""}">
              <span class="step">${step !== null ? "#" + (Number(step) + 1) : "·"}</span>
              <span>${escHtml(text)}${line
                ? ` <span class="muted">(line ${line})</span>` : ""}</span>
            </button>`;
          }).join("")}
        </div>
        <p class="core-note">Evidence par click karo — editor/timeline wahan jayegi.</p>
      </div>` : ""}`;
    els("[data-ev-step]", body).forEach(b => b.onclick = () => {
      const line = Number(b.dataset.evLine);
      const step = b.dataset.evStep === "" ? null : Number(b.dataset.evStep);
      if (step !== null && S.trace?.steps.length) {
        showSubtab("travel"); gotoStep(step, { jump: true });
      } else if (line && typeof jumpToLine === "function") jumpToLine(line);
    });
  } catch (e) { body.innerHTML = errHtml(e, "Ask Code"); }
  finally { done(); }
}

/* ---------------- 7. Benchmark ---------------- */
function renderBench() {
  const p = el("#core-panel-bench");
  if (!p) return;
  p.innerHTML = `
    <div class="core-grid">
      <div class="core-card">
        <h4>Solution A — editor wala code</h4>
        <pre class="core-pre" id="coreBenchA" style="max-height:190px;overflow:auto"></pre>
        <button class="btn btn-ghost btn-sm" id="coreBenchRefreshA" style="margin-top:9px">
          Editor se refresh karo</button>
      </div>
      <div class="core-card">
        <h4>Solution B — dusra solution paste karo</h4>
        <textarea class="input core-input" id="coreBenchB" rows="9" spellcheck="false"
          placeholder="Dusra approach yahan paste karo…"></textarea>
      </div>
    </div>
    <div class="core-row" style="margin-top:12px">
      <label class="core-note" style="margin:0">Input sizes
        <select class="input" id="coreBenchSizes" style="margin-left:6px">
          <option value="100,1000,10000">100 · 1k · 10k</option>
          <option value="1000,10000,100000" selected>1k · 10k · 100k</option>
          <option value="10000,50000,100000">10k · 50k · 100k</option>
          <option value="10,100,1000">10 · 100 · 1k (slow code ke liye)</option>
        </select></label>
      <label class="core-note" style="margin:0">Input generator
        <select class="input" id="coreBenchGen" style="margin-left:6px">
          <option value="numbers">Random numbers</option>
          <option value="sorted">Sorted</option>
          <option value="reverse">Reverse sorted</option>
          <option value="string">Random string</option>
        </select></label>
      <button class="btn btn-primary btn-sm" id="coreBenchBtn">Race chalao</button>
    </div>
    <p class="core-note">Dono solutions ko badhte input sizes par daudaya
      jayega — kaun tez hai, graph me saaf dikhega.</p>
    <div id="coreBenchBody" style="margin-top:12px">
      <div class="core-empty">Solution B paste karke Race chalao.</div></div>`;
  const refreshA = () => { el("#coreBenchA").textContent = code() || "(editor khaali hai)"; };
  refreshA();
  el("#coreBenchRefreshA").onclick = refreshA;
  el("#coreBenchBtn").onclick = ev => { refreshA(); runBenchmark(ev.currentTarget); };
}
async function runBenchmark(btn) {
  const body = el("#coreBenchBody");
  const codeB = el("#coreBenchB").value.trim();
  if (!codeB) { toast("Solution B paste karo pehle.", true); return; }
  const sizes = el("#coreBenchSizes").value.split(",").map(Number);
  const done = busy(btn, "Race chal rahi hai…");
  try {
    const res = await coreApi("/api/core/benchmark", {
      language: lang(), code_a: code(), code_b: codeB,
      solution_a: code(), solution_b: codeB,
      sizes, generator: el("#coreBenchGen").value, stdin: stdinValue(),
    });
    renderBenchmark(res);
  } catch (e) { body.innerHTML = errHtml(e, "Benchmark"); }
  finally { done(); }
}
function renderBenchmark(res) {
  const body = el("#coreBenchBody");
  const raw = res?.results || res?.rows || res?.sizes || [];
  const msOf = v => (v && typeof v === "object" ? (v.ms ?? v.time_ms ?? null) : v);
  const okOf = (v, flat) => (v && typeof v === "object"
    ? (v.ok ?? (v.status ? v.status === "ok" : null)) : flat);
  const rows = (Array.isArray(raw) ? raw : []).map(r => ({
    size: r.size ?? r.n ?? r.input_size ?? "?",
    a: msOf(r.a_ms ?? r.time_a ?? r.a ?? r.solution_a_ms ?? null),
    b: msOf(r.b_ms ?? r.time_b ?? r.b ?? r.solution_b_ms ?? null),
    aOk: okOf(r.a, r.a_ok ?? r.a_correct ?? null),
    bOk: okOf(r.b, r.b_ok ?? r.b_correct ?? null),
  })).filter(r => r.a !== null || r.b !== null);
  if (!rows.length) {
    body.innerHTML = `<div class="core-empty">Backend ne timing rows nahi bheji.
      ${res?.winner ? "Winner: " + escHtml(res.winner) : ""}</div>`;
    return;
  }
  const max = Math.max(...rows.flatMap(r => [r.a || 0, r.b || 0]), 1);
  const totalA = rows.reduce((s, r) => s + (r.a || 0), 0);
  const totalB = rows.reduce((s, r) => s + (r.b || 0), 0);
  const winner = res?.winner ||
    (Math.abs(totalA - totalB) < 0.01 ? "tie" : totalA < totalB ? "A" : "B");
  const faster = winner === "tie" ? null
    : (Math.max(totalA, totalB) / Math.max(Math.min(totalA, totalB), 0.01));
  body.innerHTML = `
    <div class="core-card">
      <p class="core-winner">${winner === "tie"
        ? "Barabar ki takkar — dono lagbhag ek jitne tez."
        : `Winner: <span class="grad">Solution ${escHtml(String(winner).toUpperCase())}</span>
           ${faster ? `· kul milakar ${faster.toFixed(1)}× tez` : ""}`}</p>
      <div class="core-bars" style="margin-top:14px">
        ${rows.map(r => `<div class="core-bar-group">
          <span class="sz">n=${escHtml(r.size)}</span>
          <div>
            ${[["A", r.a, r.aOk], ["B", r.b, r.bOk]].map(([who, ms, ok]) => `
            <div class="core-bar-row"><span class="who">${who}</span>
              <div class="core-bar-track"><div class="core-bar ${who.toLowerCase()}"
                style="width:${ms === null ? 0 : Math.max(1.5, ms / max * 100)}%"></div></div>
              <span class="ms">${ms === null ? "fail/timeout"
                : Number(ms).toFixed(1) + " ms"}${ok === false ? " · galat output" : ""}</span>
            </div>`).join("")}
          </div></div>`).join("")}
      </div>
      <p class="core-note">Chhota bar = tez. Sizes badhne par gap kaise badhta
        hai, wahi asal complexity ki kahani hai.</p>
      ${res?.note || res?.verdict ? `<p class="core-note"><b>Note:</b>
        ${escHtml(res.note || res.verdict)}</p>` : ""}
    </div>`;
}

/* ---------------- 8. Multi-file project ---------------- */
function ensureFiles() {
  if (!S.files.length) {
    S.files = [{ name: "main.py", content: code() }];
    S.activeFile = 0; S.entryFile = "main.py";
  }
}
function syncMainFileFromEditor(announce = true) {
  ensureFiles();
  const main = S.files.find(f => f.name === S.entryFile) || S.files[0];
  if (main && main.name === "main.py") main.content = code();
  if (announce) toast("Entry file editor ke code se sync ho gayi.");
  renderFilesBody();
}
function renderFiles() {
  const p = el("#core-panel-files");
  if (!p) return;
  ensureFiles();
  p.innerHTML = `
    <div class="core-filetabs" id="coreFileTabs"></div>
    <div class="core-row" style="margin-top:10px">
      <input class="input" id="coreFileName" spellcheck="false"
        placeholder="nayi file ka naam (jaise helper.py)" style="min-width:210px">
      <button class="btn btn-ghost btn-sm" id="coreFileAdd">+ File add</button>
      <button class="btn btn-ghost btn-sm" id="coreFileRename">Rename active</button>
      <button class="btn btn-ghost btn-sm" id="coreFileDelete">Delete active</button>
      <label class="core-note" style="margin:0">Entry file
        <select class="input" id="coreEntrySelect" style="margin-left:6px"></select></label>
    </div>
    <textarea class="core-file-editor" id="coreFileEditor" spellcheck="false"
      aria-label="File content" style="margin-top:10px"></textarea>
    <div class="core-row" style="margin-top:10px">
      <button class="btn btn-primary btn-sm core-ctl" id="coreProjectRun">
        ${icon("play", 14)} Run Project</button>
      <button class="btn btn-ghost btn-sm" id="coreFileSync">Editor se entry sync</button>
      <button class="btn btn-ghost btn-sm" id="coreFileToEditor">Active file editor me bhejo</button>
      <span class="core-status" id="coreProjectStatus"></span>
    </div>
    <div class="core-row" style="margin-top:10px">
      <input class="input" id="coreProjectName" spellcheck="false"
        placeholder="Project ka naam (save ke liye)" style="min-width:210px">
      <button class="btn btn-ghost btn-sm" id="coreProjectSave">Save project</button>
      <select class="input" id="coreProjectList" style="min-width:190px">
        <option value="">Saved projects…</option></select>
      <button class="btn btn-ghost btn-sm" id="coreProjectLoad">Load</button>
      <button class="btn btn-ghost btn-sm" id="coreProjectRefresh">List refresh</button>
    </div>
    <div id="coreProjectOut" style="margin-top:12px"></div>
    <p class="core-note">Har file ka content yahin rehta hai; entry file
      (coral dot wali) se program shuru hoga. Input Terminal tab ke custom
      stdin se jayega.</p>`;
  el("#coreFileAdd").onclick = () => {
    const name = el("#coreFileName").value.trim();
    if (!name) { toast("File ka naam likho.", true); return; }
    if (S.files.some(f => f.name === name)) { toast("Is naam ki file pehle se hai.", true); return; }
    saveActiveFile();
    S.files.push({ name, content: "" });
    S.activeFile = S.files.length - 1;
    el("#coreFileName").value = "";
    renderFilesBody();
  };
  el("#coreFileRename").onclick = () => {
    const name = el("#coreFileName").value.trim();
    if (!name) { toast("Naya naam upar wale box me likho.", true); return; }
    if (S.files.some((f, i) => f.name === name && i !== S.activeFile)) {
      toast("Is naam ki file pehle se hai.", true); return;
    }
    saveActiveFile();
    const old = S.files[S.activeFile].name;
    S.files[S.activeFile].name = name;
    if (S.entryFile === old) S.entryFile = name;
    el("#coreFileName").value = "";
    renderFilesBody();
  };
  el("#coreFileDelete").onclick = () => {
    if (S.files.length <= 1) { toast("Aakhri file delete nahi hogi.", true); return; }
    const [removed] = S.files.splice(S.activeFile, 1);
    if (S.entryFile === removed.name) S.entryFile = S.files[0].name;
    S.activeFile = Math.max(0, S.activeFile - 1);
    renderFilesBody();
  };
  el("#coreEntrySelect").onchange = ev => { S.entryFile = ev.target.value; renderFilesBody(); };
  el("#coreFileEditor").oninput = ev => {
    if (S.files[S.activeFile]) S.files[S.activeFile].content = ev.target.value;
  };
  el("#coreFileSync").onclick = () => syncMainFileFromEditor(true);
  el("#coreFileToEditor").onclick = () => {
    saveActiveFile();
    if (typeof setCode === "function") setCode(S.files[S.activeFile].content);
    toast(S.files[S.activeFile].name + " editor me bhej di.");
  };
  el("#coreProjectRun").onclick = ev => runProject(ev.currentTarget);
  el("#coreProjectSave").onclick = ev => saveProject(ev.currentTarget);
  el("#coreProjectLoad").onclick = ev => loadProject(ev.currentTarget);
  el("#coreProjectRefresh").onclick = () => refreshProjectList(true);
  renderFilesBody();
}
function saveActiveFile() {
  const ed = el("#coreFileEditor");
  if (ed && S.files[S.activeFile]) S.files[S.activeFile].content = ed.value;
}
function renderFilesBody() {
  ensureFiles();
  const tabs = el("#coreFileTabs");
  if (!tabs) return;
  tabs.innerHTML = S.files.map((f, i) => `
    <button class="core-filetab ${i === S.activeFile ? "active" : ""}"
      data-file-idx="${i}">${f.name === S.entryFile
        ? '<span class="entry-dot">●</span> ' : ""}${escHtml(f.name)}</button>`).join("");
  els("[data-file-idx]", tabs).forEach(b => b.onclick = () => {
    saveActiveFile();
    S.activeFile = Number(b.dataset.fileIdx);
    renderFilesBody();
  });
  const entry = el("#coreEntrySelect");
  if (entry) entry.innerHTML = S.files.map(f =>
    `<option value="${escHtml(f.name)}" ${f.name === S.entryFile ? "selected" : ""}
      >${escHtml(f.name)}</option>`).join("");
  const ed = el("#coreFileEditor");
  if (ed && document.activeElement !== ed)
    ed.value = S.files[S.activeFile]?.content || "";
  else if (ed && ed.dataset.file !== String(S.activeFile))
    ed.value = S.files[S.activeFile]?.content || "";
  if (ed) ed.dataset.file = String(S.activeFile);
}
function projectPayload() {
  saveActiveFile();
  return {
    files: S.files.map(f => ({ name: f.name, content: f.content })),
    entry: S.entryFile, language: lang(), stdin: stdinValue(),
  };
}
async function runProject(btn) {
  const out = el("#coreProjectOut");
  const done = busy(btn, "Running…");
  try {
    const res = await coreApi("/api/core/project/run", projectPayload());
    const stdout = res?.stdout ?? res?.output ?? "";
    const stderr = res?.stderr ?? "";
    const exit = res?.exit_code ?? res?.exitCode ?? (res?.error ? 1 : 0);
    out.innerHTML = `<div class="core-card">
      <p class="core-label">Project output · exit code ${escHtml(exit)}</p>
      <pre class="core-pre">${escHtml(stdout || "(no output)")}</pre>
      ${stderr || res?.error ? `<p class="core-label" style="margin-top:10px">Errors</p>
        <pre class="core-pre">${escHtml(stderr ||
          (typeof res.error === "string" ? res.error
            : `${res.error.type || "Error"}: ${res.error.message || ""}`))}</pre>` : ""}
    </div>`;
  } catch (e) { out.innerHTML = errHtml(e, "Project run"); }
  finally { done(); }
}
async function saveProject(btn) {
  const name = el("#coreProjectName").value.trim() ||
    (S.problem?.title ? S.problem.title + " project" : "Mera project");
  const done = busy(btn, "Saving…");
  try {
    const res = await coreApi("/api/core/project/save",
      { name, ...projectPayload() });
    S.projectId = res?.id ?? res?.project?.id ?? null;
    toast("Project save ho gaya: " + name);
    refreshProjectList(false);
  } catch (e) {
    el("#coreProjectOut").innerHTML = errHtml(e, "Project save");
  } finally { done(); }
}
async function refreshProjectList(announce) {
  const select = el("#coreProjectList");
  if (!select) return;
  try {
    let res;
    res = await api("/api/core/projects");
    const projects = res?.projects || res?.items || res || [];
    select.innerHTML = `<option value="">Saved projects…</option>` +
      (Array.isArray(projects) ? projects : []).map(pr => {
        const id = pr.id ?? pr.project_id;
        const label = pr.name || pr.title || ("Project " + id);
        return `<option value="${escHtml(id)}">${escHtml(label)}</option>`;
      }).join("");
    if (announce) toast("Project list refresh ho gayi.");
  } catch (e) {
    if (announce) el("#coreProjectOut").innerHTML = errHtml(e, "Project list");
  }
}
async function loadProject(btn) {
  const id = el("#coreProjectList").value;
  if (!id) { toast("Pehle saved project chuno (List refresh dabao).", true); return; }
  const done = busy(btn, "Loading…");
  try {
    let res;
    res = await api("/api/core/projects/" + encodeURIComponent(id));
    const project = res?.project || res;
    const files = project?.files || [];
    if (!files.length) throw new Error("Project me koi file nahi mili.");
    S.files = files.map(f => ({
      name: f.name || f.filename || "file.py",
      content: f.content ?? f.code ?? "",
    }));
    S.entryFile = project.entry || S.files[0].name;
    S.activeFile = Math.max(0, S.files.findIndex(f => f.name === S.entryFile));
    S.projectId = id;
    if (project.name) el("#coreProjectName").value = project.name;
    renderFilesBody();
    toast("Project load ho gaya.");
  } catch (e) { el("#coreProjectOut").innerHTML = errHtml(e, "Project load"); }
  finally { done(); }
}

/* ---------------- 9. Share / Embed / GitHub / Export / Movie ---------------- */
const EXT = { python: "py", javascript: "js", cpp: "cpp", c: "c", java: "java" };
function renderShare() {
  const p = el("#core-panel-share");
  if (!p) return;
  p.innerHTML = `
    <div class="core-grid">
      <div class="core-card">
        <h4>Share + Embed</h4>
        <p class="core-note" style="margin-top:0">Editor ka code ek link par
          share karo — jiske paas link hai wo code dekh kar workspace me khol
          sakta hai.</p>
        <div class="core-row">
          <button class="btn btn-primary btn-sm core-ctl" id="coreShareBtn">
            ${icon("share", 14)} Share link banao</button>
        </div>
        <div id="coreShareOut" style="margin-top:10px"></div>
      </div>
      <div class="core-card">
        <h4>GitHub se import</h4>
        <p class="core-note" style="margin-top:0">Kisi public file ka GitHub
          URL do — code seedha editor me aa jayega.</p>
        <div class="core-row">
          <input class="input" id="coreGithubUrl" spellcheck="false"
            placeholder="https://github.com/user/repo/blob/main/solution.py"
            style="flex:1;min-width:200px">
          <button class="btn btn-ghost btn-sm" id="coreGithubBtn">Import</button>
        </div>
        <div id="coreGithubOut" style="margin-top:10px"></div>
      </div>
      <div class="core-card">
        <h4>Export</h4>
        <p class="core-note" style="margin-top:0">Editor ka code file ban kar
          download hoga, sahi extension ke saath.</p>
        <button class="btn btn-ghost btn-sm core-ctl" id="coreExportBtn">
          ${icon("download", 14)} Code download karo</button>
      </div>
      <div class="core-card">
        <h4>Code Movie</h4>
        <p class="core-note" style="margin-top:0">Trace ki ek HTML movie
          download hogi — browser me kholo aur step-by-step playback dekho,
          bina CodeArena ke.</p>
        <button class="btn btn-ghost btn-sm core-ctl" id="coreMovieBtn">
          ${icon("download", 14)} Movie download karo</button>
        <div id="coreMovieOut" style="margin-top:10px"></div>
      </div>
    </div>`;
  el("#coreShareBtn").onclick = ev => makeShare(ev.currentTarget);
  el("#coreGithubBtn").onclick = ev => importGithub(ev.currentTarget);
  el("#coreExportBtn").onclick = () => {
    const name = (S.problem?.slug || "solution") + "." + (EXT[lang()] || "txt");
    download(name, code());
    toast(name + " download ho gaya.");
  };
  el("#coreMovieBtn").onclick = ev => makeMovie(ev.currentTarget);
}
async function makeShare(btn) {
  const out = el("#coreShareOut");
  const done = busy(btn, "Link ban raha hai…");
  try {
    const res = await coreApi("/api/core/share", {
      code: code(), language: lang(),
      title: S.problem?.title || "Shared code",
      problem_slug: S.problem?.slug || null,
    });
    const id = res?.id ?? res?.share_id ?? res?.token;
    const url = res?.url || (res?.url_path
      ? location.origin + location.pathname + res.url_path
      : id ? location.origin + location.pathname + "#/share/" + id : "");
    if (!url) throw new Error("Backend ne share link nahi bheja.");
    const embedSrc = res?.embed_path
      ? location.origin + res.embed_path : url;
    const embed = res?.embed ||
      `<iframe src="${embedSrc}" width="720" height="480" ` +
      `style="border:1px solid #d9e2ec;border-radius:14px" ` +
      `title="CodeArena shared code"></iframe>`;
    out.innerHTML = `
      <p class="core-label">Share link</p>
      <div class="core-row">
        <input class="input" id="coreShareUrl" readonly value="${escHtml(url)}"
          style="flex:1;min-width:200px">
        <button class="btn btn-ghost btn-sm core-ctl" id="coreShareCopy">
          ${icon("copy", 13)} Copy</button>
      </div>
      <p class="core-label" style="margin-top:12px">Embed snippet</p>
      <textarea class="input core-input" id="coreEmbedText" rows="3"
        readonly>${escHtml(embed)}</textarea>
      <div class="core-row" style="margin-top:8px">
        <button class="btn btn-ghost btn-sm core-ctl" id="coreEmbedCopy">
          ${icon("copy", 13)} Embed copy karo</button>
      </div>`;
    el("#coreShareCopy").onclick = () => copyText(url, "Share link");
    el("#coreEmbedCopy").onclick = () => copyText(embed, "Embed snippet");
  } catch (e) { out.innerHTML = errHtml(e, "Share"); }
  finally { done(); }
}
async function importGithub(btn) {
  const url = el("#coreGithubUrl").value.trim();
  const out = el("#coreGithubOut");
  if (!url) { toast("GitHub URL likho.", true); return; }
  const done = busy(btn, "Importing…");
  try {
    const res = await coreApi("/api/core/github/import", { url });
    const imported = res?.code ?? res?.content ?? "";
    if (!imported) throw new Error("Backend ne code nahi bheja.");
    if (typeof setCode === "function") setCode(imported);
    out.innerHTML = `<div class="core-ok">Import ho gaya${
      res?.filename ? ": <b>" + escHtml(res.filename) + "</b>" : ""}${
      res?.language ? " (" + escHtml(res.language) + ")" : ""} — editor me dekh lo.</div>`;
    toast("GitHub code editor me aa gaya.");
  } catch (e) { out.innerHTML = errHtml(e, "GitHub import"); }
  finally { done(); }
}
async function makeMovie(btn) {
  const out = el("#coreMovieOut");
  const done = busy(btn, "Movie ban rahi hai…");
  try {
    const res = await fetch("/api/core/movie", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: code(), stdin: stdinValue(),
        language: lang(), title: S.problem?.title || "Code movie" }),
    });
    const type = res.headers.get("content-type") || "";
    if (!res.ok) {
      let msg = `Request failed (${res.status})`;
      try { const j = await res.json(); msg = j.detail || msg; } catch { /* noop */ }
      const err = new Error(msg); err.status = res.status; throw err;
    }
    let html;
    if (type.includes("application/json")) {
      const j = await res.json();
      html = j.html || j.movie || j.content || "";
      if (!html) throw new Error("Backend ne movie HTML nahi bheja.");
    } else {
      html = await res.text();
    }
    download((S.problem?.slug || "code") + "-movie.html", html, "text/html");
    out.innerHTML = `<div class="core-ok">Movie download ho gayi — file ko
      browser me kholo, playback chalega.</div>`;
  } catch (e) { out.innerHTML = errHtml(e, "Code movie"); }
  finally { done(); }
}
async function viewShare(id) {
  const app = el("#app");
  if (!app) return;
  app.className = "app";
  app.innerHTML = `<div class="page-loading">Shared code load ho raha hai…</div>`;
  try {
    const res = await api("/api/core/share/" + encodeURIComponent(id));
    const shared = res?.share || res;
    const sharedCode = shared?.code ?? shared?.content ?? "";
    const sharedLang = shared?.language || "python";
    const title = shared?.title || "Shared code";
    app.innerHTML = `
      <div class="core-share-page">
        <div class="core-card" style="margin-bottom:14px">
          <p class="core-label">CodeArena · Shared code</p>
          <h1 style="margin:0 0 6px;font-size:24px">${escHtml(title)}</h1>
          <p class="core-note" style="margin:0">Language:
            <b>${escHtml(sharedLang)}</b> · read-only preview</p>
          <div class="core-row" style="margin-top:14px">
            <button class="btn btn-primary btn-sm" id="coreOpenWorkspace">
              Open in workspace</button>
            <button class="btn btn-ghost btn-sm core-ctl" id="coreSharePageCopy">
              ${icon("copy", 13)} Code copy karo</button>
            <a class="btn btn-ghost btn-sm" href="#/problems">Problems dekho</a>
          </div>
        </div>
        <textarea class="core-share-code" readonly spellcheck="false"
          aria-label="Shared code (read-only)">${escHtml(sharedCode)}</textarea>
      </div>`;
    el("#coreSharePageCopy").onclick = () => copyText(sharedCode, "Code");
    el("#coreOpenWorkspace").onclick = () => {
      localStorage.setItem("ca-shared-code",
        JSON.stringify({ code: sharedCode, language: sharedLang }));
      localStorage.setItem("ca-language", sharedLang);
      toast("Code save ho gaya — koi problem kholo, editor me mil jayega.");
      location.hash = "#/problems";
    };
  } catch (e) {
    app.innerHTML = `<div class="core-share-page">
      ${errHtml(e, "Shared code")}
      <p style="margin-top:14px"><a class="btn btn-primary btn-sm"
        href="#/problems">Problems par jao</a></p></div>`;
  }
}

/* ---------------- 10. IntelliSense ---------------- */
const SNIPPETS = {
  python: [
    ["for loop", "for ${1:i} in range(${2:n}):\n\t$0"],
    ["for each", "for ${1:x} in ${2:arr}:\n\t$0"],
    ["while loop", "while ${1:condition}:\n\t$0"],
    ["function", "def ${1:solve}(${2:args}):\n\t$0"],
    ["class", "class ${1:Solution}:\n\tdef __init__(self):\n\t\t$0"],
    ["main guard", "if __name__ == \"__main__\":\n\t$0"],
    ["fast input", "import sys\ninput = sys.stdin.readline\n$0"],
    ["read ints", "${1:arr} = list(map(int, input().split()))\n$0"],
    ["read int", "${1:n} = int(input())\n$0"],
    ["if else", "if ${1:condition}:\n\t$2\nelse:\n\t$0"],
    ["try except", "try:\n\t$1\nexcept Exception as e:\n\t$0"],
    ["list comprehension", "[${1:x} for ${2:x} in ${3:arr} if ${4:True}]$0"],
    ["binary search", "lo, hi = 0, len(${1:arr}) - 1\nwhile lo <= hi:\n\tmid = (lo + hi) // 2\n\tif ${1:arr}[mid] == ${2:target}:\n\t\t$0\n\telif ${1:arr}[mid] < ${2:target}:\n\t\tlo = mid + 1\n\telse:\n\t\thi = mid - 1"],
    ["dfs", "def dfs(${1:node}, visited):\n\tvisited.add(${1:node})\n\tfor nxt in graph[${1:node}]:\n\t\tif nxt not in visited:\n\t\t\tdfs(nxt, visited)\n$0"],
    ["bfs", "from collections import deque\nq = deque([${1:start}])\nvisited = {${1:start}}\nwhile q:\n\t${2:node} = q.popleft()\n\tfor nxt in graph[${2:node}]:\n\t\tif nxt not in visited:\n\t\t\tvisited.add(nxt)\n\t\t\tq.append(nxt)\n$0"],
  ],
  javascript: [
    ["for loop", "for (let ${1:i} = 0; ${1:i} < ${2:n}; ${1:i}++) {\n\t$0\n}"],
    ["for of", "for (const ${1:x} of ${2:arr}) {\n\t$0\n}"],
    ["function", "function ${1:solve}(${2:args}) {\n\t$0\n}"],
    ["arrow function", "const ${1:solve} = (${2:args}) => {\n\t$0\n};"],
    ["class", "class ${1:Solution} {\n\tconstructor() {\n\t\t$0\n\t}\n}"],
    ["fast input", "const fs = require('fs');\nconst input = fs.readFileSync(0, 'utf8').trim().split(/\\s+/);\n$0"],
    ["console log", "console.log($0);"],
    ["if else", "if (${1:condition}) {\n\t$2\n} else {\n\t$0\n}"],
    ["map filter", "${1:arr}.filter(${2:x} => ${3:true}).map(${2:x} => ${4:x})$0"],
  ],
  cpp: [
    ["main", "#include <bits/stdc++.h>\nusing namespace std;\n\nint main() {\n\t$0\n\treturn 0;\n}"],
    ["fast io", "ios::sync_with_stdio(false);\ncin.tie(nullptr);\n$0"],
    ["for loop", "for (int ${1:i} = 0; ${1:i} < ${2:n}; ${1:i}++) {\n\t$0\n}"],
    ["for each", "for (auto &${1:x} : ${2:arr}) {\n\t$0\n}"],
    ["function", "${1:int} ${2:solve}(${3:int n}) {\n\t$0\n}"],
    ["class", "class ${1:Solution} {\npublic:\n\t$0\n};"],
    ["read vector", "vector<int> ${1:arr}(${2:n});\nfor (int i = 0; i < ${2:n}; i++) cin >> ${1:arr}[i];\n$0"],
    ["sort", "sort(${1:arr}.begin(), ${1:arr}.end());\n$0"],
  ],
  c: [
    ["main", "#include <stdio.h>\n\nint main(void) {\n\t$0\n\treturn 0;\n}"],
    ["for loop", "for (int ${1:i} = 0; ${1:i} < ${2:n}; ${1:i}++) {\n\t$0\n}"],
    ["function", "${1:int} ${2:solve}(${3:int n}) {\n\t$0\n}"],
    ["scanf int", "int ${1:n};\nscanf(\"%d\", &${1:n});\n$0"],
    ["printf", "printf(\"%d\\n\", ${1:ans});\n$0"],
    ["malloc array", "int *${1:arr} = malloc(${2:n} * sizeof(int));\n$0"],
  ],
  java: [
    ["main class", "import java.util.*;\n\npublic class Main {\n\tpublic static void main(String[] args) {\n\t\t$0\n\t}\n}"],
    ["for loop", "for (int ${1:i} = 0; ${1:i} < ${2:n}; ${1:i}++) {\n\t$0\n}"],
    ["for each", "for (int ${1:x} : ${2:arr}) {\n\t$0\n}"],
    ["method", "static ${1:int} ${2:solve}(${3:int n}) {\n\t$0\n}"],
    ["scanner", "Scanner sc = new Scanner(System.in);\nint ${1:n} = sc.nextInt();\n$0"],
    ["print", "System.out.println($0);"],
    ["arraylist", "ArrayList<Integer> ${1:list} = new ArrayList<>();\n$0"],
  ],
};
const KEYWORDS = {
  python: "and as assert async await break class continue def del elif else except False finally for from global if import in is lambda None nonlocal not or pass raise return True try while with yield print len range list dict set tuple int str float bool sum min max sorted enumerate zip map filter abs".split(" "),
  javascript: "break case catch class const continue debugger default delete do else export extends false finally for function if import in instanceof let new null return super switch this throw true try typeof var void while yield console Math Array Object JSON parseInt".split(" "),
  cpp: "auto bool break case catch char class const continue default do double else enum float for friend goto if inline int long namespace new nullptr operator private protected public return short signed sizeof static struct switch template this throw try typedef typename union unsigned using virtual void volatile while vector string map set queue stack sort cout cin endl".split(" "),
  c: "auto break case char const continue default do double else enum extern float for goto if int long register return short signed sizeof static struct switch typedef union unsigned void volatile while printf scanf malloc free strlen strcpy".split(" "),
  java: "abstract boolean break byte case catch char class const continue default do double else enum extends final finally float for goto if implements import instanceof int interface long native new package private protected public return short static strictfp super switch synchronized this throw throws transient try void volatile while String System Math Arrays Collections".split(" "),
};
const HOVER_DOCS = {
  python: {
    print: "print(*args, sep=' ', end='\\n') — output terminal par bhejta hai.",
    len: "len(x) — list/string/dict ki lambai (O(1)).",
    range: "range(start, stop, step) — numbers ki lazy sequence.",
    sorted: "sorted(iterable, key=None, reverse=False) — nayi sorted list, O(n log n).",
    sum: "sum(iterable, start=0) — sab elements ka yog.",
    min: "min(iterable) / min(a, b) — sabse chhota.",
    max: "max(iterable) / max(a, b) — sabse bada.",
    enumerate: "enumerate(iterable) — (index, value) jodiyan deta hai.",
    zip: "zip(a, b) — do sequences ko jodi-jodi me jodta hai.",
    map: "map(func, iterable) — har element par func lagata hai (lazy).",
    input: "input() — ek line stdin se padhta hai (string).",
    int: "int(x) — integer me badlo; int('42') = 42.",
    list: "list(iterable) — nayi list banao.",
    dict: "dict() — key-value map; lookup average O(1).",
    set: "set(iterable) — unique elements; membership O(1) average.",
    abs: "abs(x) — absolute value.",
    append: "list.append(x) — aakhir me jodo, amortised O(1).",
    pop: "list.pop(i=-1) — element nikalo aur return karo.",
    split: "str.split(sep=None) — string ko tukdo ki list me todo.",
    join: "sep.join(parts) — tukdo ko jod kar string banao.",
  },
  javascript: {
    console: "console.log(...) — output print karo.",
    parseInt: "parseInt(str, 10) — string se integer.",
    Math: "Math.max/min/floor/ceil/abs — ganit ke helpers.",
    push: "arr.push(x) — aakhir me jodo.",
    map: "arr.map(fn) — har element badal kar nayi array.",
    filter: "arr.filter(fn) — shart wale elements ki nayi array.",
    sort: "arr.sort((a,b)=>a-b) — numbers ke liye comparator zaroor do!",
  },
  cpp: {
    vector: "vector<T> — dynamic array; push_back amortised O(1).",
    sort: "sort(begin, end) — O(n log n) introsort.",
    cout: "cout << x — output stream.",
    cin: "cin >> x — input stream (fast io ke saath tez).",
    map: "map<K,V> — ordered tree map, O(log n). unordered_map average O(1).",
    queue: "queue<T> — FIFO; push/pop/front O(1).",
    stack: "stack<T> — LIFO; push/pop/top O(1).",
  },
  c: {
    printf: "printf(fmt, ...) — formatted output.",
    scanf: "scanf(fmt, &x) — formatted input; address dena mat bhoolo.",
    malloc: "malloc(bytes) — heap memory; free() karna yaad rakho.",
    sizeof: "sizeof(type) — bytes me size.",
  },
  java: {
    System: "System.out.println(x) — output; System.in — input stream.",
    Scanner: "new Scanner(System.in) — nextInt()/nextLine() se input.",
    Arrays: "Arrays.sort(arr) — O(n log n); Arrays.toString(arr) debug ke liye.",
    Math: "Math.max/min/abs/pow — ganit ke helpers.",
    String: "String — immutable; jodne ke liye StringBuilder tez hai.",
  },
};
function userSymbols(model, monacoLang) {
  const text = model.getValue();
  const symbols = new Map();
  const patterns = {
    python: [/^\s*def\s+([A-Za-z_]\w*)\s*\(([^)]*)\)/gm, "Function"],
    javascript: [/function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)/g, "Function"],
    cpp: [/^\s*[\w:<>]+\s+([A-Za-z_]\w*)\s*\(([^;{}]*)\)\s*\{/gm, "Function"],
    c: [/^\s*[\w*]+\s+([A-Za-z_]\w*)\s*\(([^;{}]*)\)\s*\{/gm, "Function"],
    java: [/^\s*(?:public|private|protected|static|\s)+[\w<>\[\]]+\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*\{/gm, "Function"],
  };
  const [fnRe] = patterns[monacoLang] || patterns.python;
  for (const m of text.matchAll(fnRe))
    symbols.set(m[1], { kind: "function", detail: `(${m[2].trim()}) — tumhara function` });
  const varRe = monacoLang === "python"
    ? /^\s*([A-Za-z_]\w*)\s*=(?!=)/gm
    : /\b(?:let|const|var|int|long|double|float|char|auto|String|boolean)\s+([A-Za-z_$][\w$]*)/g;
  for (const m of text.matchAll(varRe))
    if (!symbols.has(m[1]))
      symbols.set(m[1], { kind: "variable", detail: "tumhara variable" });
  const classRe = /\bclass\s+([A-Za-z_]\w*)/g;
  for (const m of text.matchAll(classRe))
    symbols.set(m[1], { kind: "class", detail: "tumhari class" });
  return symbols;
}
function registerIntelliSense() {
  if (window.__coreIntelliSense || !window.monaco) return;
  window.__coreIntelliSense = true;
  const KIND = {
    snippet: monaco.languages.CompletionItemKind.Snippet,
    keyword: monaco.languages.CompletionItemKind.Keyword,
    function: monaco.languages.CompletionItemKind.Function,
    variable: monaco.languages.CompletionItemKind.Variable,
    class: monaco.languages.CompletionItemKind.Class,
  };
  for (const monacoLang of Object.keys(SNIPPETS)) {
    monaco.languages.registerCompletionItemProvider(monacoLang, {
      triggerCharacters: ["."],
      provideCompletionItems(model, position) {
        const word = model.getWordUntilPosition(position);
        const range = {
          startLineNumber: position.lineNumber, endLineNumber: position.lineNumber,
          startColumn: word.startColumn, endColumn: word.endColumn,
        };
        const suggestions = [];
        for (const [label, body] of SNIPPETS[monacoLang])
          suggestions.push({
            label, kind: KIND.snippet, insertText: body, range,
            insertTextRules:
              monaco.languages.CompletionItemInsertTextRule.InsertAsSnippet,
            detail: "snippet", documentation: body.replace(/\$\{?\d+:?([^}]*)\}?/g, "$1"),
          });
        for (const kw of KEYWORDS[monacoLang] || [])
          suggestions.push({ label: kw, kind: KIND.keyword,
            insertText: kw, range, detail: "keyword/builtin" });
        for (const [name, info] of userSymbols(model, monacoLang))
          suggestions.push({ label: name, kind: KIND[info.kind] || KIND.variable,
            insertText: name, range, detail: info.detail });
        return { suggestions };
      },
    });
    monaco.languages.registerHoverProvider(monacoLang, {
      provideHover(model, position) {
        const word = model.getWordAtPosition(position);
        if (!word) return null;
        const doc = (HOVER_DOCS[monacoLang] || {})[word.word];
        const symbol = userSymbols(model, monacoLang).get(word.word);
        if (!doc && !symbol) return null;
        return {
          range: new monaco.Range(position.lineNumber, word.startColumn,
            position.lineNumber, word.endColumn),
          contents: [
            { value: "**" + word.word + "**" +
              (symbol ? " — " + symbol.detail : "") },
            ...(doc ? [{ value: doc }] : []),
          ],
        };
      },
    });
  }
}

/* ---------------- exports ---------------- */
window.CoreStudio = { mount, onBottomTab, onEditorReady, viewShare, showSubtab };
})();
