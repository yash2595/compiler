"use strict";
/* ==========================================================================
   CodeArena v14 — STUDIO2 panel (frontend only)
   Lab ke 5 naye tool: Mutation Testing · Performance Heatmap ·
   Semantic Diff · Auto Tests · Typing (keyboard heatmap, sirf local).
   Upar se editor ke upar Live Complexity Meter (debounce 800ms).
   Backend: /api/studio2/* (contract fixed, dusra agent bana raha hai) —
   har response defensively normalise hota hai, backend na ho (404) to
   honest error dikhta hai, panel kabhi tootta nahi, kuch fake nahi.
   Design: v10.2 Syntax palette + Stripe + frosted glass (studio2.css,
   lab.css wali hi scale). Green bilkul nahi — pass/killed = cyan-blue,
   warning = amber, bura = coral.
   Uses app.js globals: getCode, effectiveLanguage, api, esc, toast,
   jumpToLine, state (currentProblem.visible_tests), ws (customTests).
   Hidden tests kabhi nahi maange jaate — mutation ko sirf visible +
   student ke apne custom test milte hain.
   Typing tool: raw keystroke server par KABHI nahi jaata — sirf is
   session ka aggregate (kaun si key kitni baar) browser memory me hai.
   ========================================================================== */
(function () {

const TOOLS = ["mutation", "heatmap", "semdiff", "autotest", "typing"];
const LANG_LABELS = { python: "Python 3", javascript: "JavaScript (Node)",
  cpp: "C++17", c: "C11", java: "Java" };

const S = {
  sections: {},          // tool id -> section element (last render)
  results: {},           // tool id -> last response
  errors: {},            // tool id -> error
  mutFilter: "all",      // all | survived | killed
  manualStdin: "", manualExpected: "",
  codeB: "",
};

/* ---------------- small helpers (lab.js wale pattern par) -------------- */
const escHtml = s => (typeof esc === "function" ? esc(s) : String(s ?? ""));
const q = (sel, root) => (root || document).querySelector(sel);
const qa = (sel, root) => [...(root || document).querySelectorAll(sel)];
function lang() { try { return effectiveLanguage(); } catch { return "python"; } }
function code() { try { return getCode(); } catch { return ""; } }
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
    ? " Backend ka /api/studio2/* endpoint abhi live nahi lag raha (404) —" +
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
function toolShell(intro, controls, body) {
  return `<p class="lab-intro">${intro}</p>
    <div class="lab-controls">${controls}</div>${body}`;
}
async function runTool(id, btn, label, fn, rerender) {
  const done = busy(btn, label);
  try {
    S.results[id] = await fn();
    S.errors[id] = null;
  } catch (e) {
    S.errors[id] = e;
  } finally {
    done();
    rerender();
  }
}
/* pehla maujood field, kai naamon me se (defensive normalise) */
function pick(obj, names) {
  if (!obj || typeof obj !== "object") return undefined;
  for (const n of names) if (obj[n] !== undefined && obj[n] !== null) return obj[n];
  return undefined;
}
function fmtMs(ms) {
  const v = Number(ms);
  if (!isFinite(v)) return "—";
  return v >= 1000 ? (v / 1000).toFixed(2).replace(/\.?0+$/, "") + " s"
    : Math.round(v) + " ms";
}

/* ==========================================================================
   1. MUTATION — code me jaan-bujh kar chhoti galtiyaan (mutants), test
      unhe pakad paaye to killed, bach jaye to survived (test kamzor).
   ========================================================================== */
function collectTests() {
  /* visible tests (problem ke) + student ke custom test — hidden kabhi nahi */
  const out = [];
  try {
    const vis = (typeof state !== "undefined" && state.currentProblem?.visible_tests) || [];
    vis.forEach(t => out.push({
      stdin: String(t.input ?? t.stdin ?? ""),
      expected: String(t.output ?? t.expected ?? ""), src: "visible" }));
  } catch { /* state na mile to manual par girenge */ }
  try {
    const custom = (typeof ws !== "undefined" && ws.customTests) || [];
    custom.forEach(t => out.push({
      stdin: String(t.input ?? t.stdin ?? ""),
      expected: String(t.output ?? t.expected ?? ""), src: "custom" }));
  } catch { /* ignore */ }
  return out;
}
function renderMutation() {
  const sec = S.sections.mutation;
  if (!sec) return;
  const res = S.results.mutation;
  const tests = collectTests();
  const visN = tests.filter(t => t.src === "visible").length;
  const cusN = tests.length - visN;
  const sourceHtml = tests.length
    ? `<div class="s2-test-source">
         <span class="lab-tag lab-tag-ok">${tests.length} test mil gaya</span>
         <span>${visN ? visN + " visible" : ""}${visN && cusN ? " · " : ""}${cusN ? cusN + " custom" : ""}
           — yahi test mutants par chalenge. Hidden test kabhi nahi bheje jaate.</span>
       </div>`
    : `<div class="s2-manual">
         <p class="lab-note" style="margin:0 0 8px">Is problem ke visible/custom test nahi mile —
           ek test khud de do, mutants usi par parakhe jayenge.</p>
         <div class="lab-grid-2">
           <div><div class="s2-field-label">Test input (stdin)</div>
             <textarea class="lab-code-input" id="s2MutStdin" rows="3" spellcheck="false"
               placeholder="jaise: 5">${escHtml(S.manualStdin)}</textarea></div>
           <div><div class="s2-field-label">Expected output</div>
             <textarea class="lab-code-input" id="s2MutExpected" rows="3" spellcheck="false"
               placeholder="jaise: 25">${escHtml(S.manualExpected)}</textarea></div>
         </div>
       </div>`;
  sec.innerHTML = toolShell(
    "Tumhare code me jaan-bujh kar chhoti-chhoti galtiyaan ghusayi jati hain " +
    "(jaise <span class='lab-mono'>&lt;</span> ko <span class='lab-mono'>&lt;=</span> karna). " +
    "Test galti pakad le to mutant <b>killed</b>, bach jaye to <b>survived</b> — " +
    "matlab test wahan kamzor hai. Score jitna upar, test utne tagde.",
    `<button class="btn btn-primary btn-sm" id="s2MutBtn">Mutation test chalao</button>
     <span class="lab-dim">${escHtml(LANG_LABELS[lang()] || lang())} · editor ka current code</span>`,
    sourceHtml +
    (S.errors.mutation ? errHtml(S.errors.mutation, "Mutation test")
      : res ? mutationHtml(res)
      : emptyHtml("“Mutation test chalao” dabao — mutants ki report yahin aayegi.")));
  const stdinBox = q("#s2MutStdin", sec), expBox = q("#s2MutExpected", sec);
  if (stdinBox) stdinBox.oninput = () => { S.manualStdin = stdinBox.value; };
  if (expBox) expBox.oninput = () => { S.manualExpected = expBox.value; };
  q("#s2MutBtn", sec).onclick = ev => {
    let send = collectTests().map(({ stdin, expected }) => ({ stdin, expected }));
    if (!send.length) {
      if (!S.manualExpected.trim() && !S.manualStdin.trim()) {
        toast("Pehle ek test ka input aur expected output bharo.", true);
        return;
      }
      send = [{ stdin: S.manualStdin, expected: S.manualExpected }];
    }
    runTool("mutation", ev.currentTarget, "Mutants ban rahe hain…",
      () => post("/api/studio2/mutation",
        { code: code(), language: lang(), tests: send }),
      renderMutation);
  };
  qa("[data-mut-filter]", sec).forEach(b => b.onclick = () => {
    S.mutFilter = b.dataset.mutFilter; renderMutation();
  });
  qa(".s2-mutant", sec).forEach(m => m.onclick = () => jump(m.dataset.line));
}
function mutantStatus(m) {
  const s = String(pick(m, ["status", "result", "state"]) || "").toLowerCase();
  if (/kill|dead|caught|detect/.test(s)) return "killed";
  if (/surviv|alive|miss|undetect/.test(s)) return "survived";
  if (/timeout|tle/.test(s)) return "timeout";
  if (/error|crash|invalid/.test(s)) return "error";
  return s || "unknown";
}
function mutationHtml(res) {
  const mutants = (Array.isArray(res.mutants) ? res.mutants : [])
    .map(m => ({ ...m, _st: mutantStatus(m) }));
  const killed = typeof res.killed === "number" ? res.killed
    : mutants.filter(m => m._st === "killed").length;
  const total = typeof res.total === "number" ? res.total : mutants.length;
  const survived = mutants.filter(m => m._st === "survived").length;
  let score = pick(res, ["score_pct", "score", "mutation_score", "pct"]);
  score = typeof score === "number" ? score
    : total ? (killed / total) * 100 : null;
  if (score !== null) score = Math.max(0, Math.min(100, score));
  let html = "";
  if (res.error) html += `<div class="lab-err">${escHtml(res.error)}</div>`;
  const origPassed = res.original_passed === true ? 1
    : typeof res.original_passed === "number" ? res.original_passed : null;
  if (origPassed === 0) {
    html += `<div class="lab-err"><b>Original code khud ek bhi test pass nahi kar raha</b> —
      pehle use theek karo, phir mutation score ka matlab banta hai.</div>`;
  }
  html += `<div class="lab-card lab-scan-top">`;
  if (score !== null) {
    const R = 34, C = 2 * Math.PI * R;
    const color = score >= 80 ? "#06b6d4" : score >= 50 ? "#d97706" : "#e11d48";
    html += `<div class="lab-ring">
      <svg width="88" height="88" viewBox="0 0 88 88">
        <circle cx="44" cy="44" r="${R}" fill="none" stroke="rgba(10,37,64,.10)" stroke-width="9"/>
        <circle cx="44" cy="44" r="${R}" fill="none" stroke="${color}" stroke-width="9"
          stroke-linecap="round" stroke-dasharray="${C}"
          stroke-dashoffset="${C * (1 - score / 100)}" transform="rotate(-90 44 44)"/>
      </svg>
      <span class="lab-ring-num">${Math.round(score)}%</span>
      <span class="lab-ring-cap">mutation score</span></div>`;
  }
  html += `<div class="lab-scan-meta">
      <p class="lab-summary"><b>${killed}/${total}</b> mutant killed` +
      (survived ? ` · <b class="s2-survived-t">${survived} survived</b> — un jagahon par test aur tagda karo.` : " — ek bhi nahi bacha, test tagde hain.") + `</p>
      ${origPassed
        ? `<p class="lab-note">Original code ${origPassed} test pass kar raha hai ✓</p>` : ""}
      <div class="lab-row" style="margin-top:10px">
        <span class="lab-seg" role="tablist" aria-label="Mutant filter">
          ${[["all", "Saare"], ["survived", "Survived"], ["killed", "Killed"]]
            .map(([id, label]) => `<button class="lab-seg-btn ${S.mutFilter === id ? "active" : ""}"
              data-mut-filter="${id}">${label}</button>`).join("")}
        </span>
      </div>
    </div></div>`;
  const order = { survived: 0, timeout: 1, error: 2, unknown: 3, killed: 4 };
  const shown = mutants
    .filter(m => S.mutFilter === "all" || m._st === S.mutFilter)
    .sort((a, b) => (order[a._st] ?? 3) - (order[b._st] ?? 3));
  if (!mutants.length) {
    html += emptyHtml("Koi mutant nahi bana — code me badalne layak jagah nahi mili.");
  } else if (!shown.length) {
    html += emptyHtml(S.mutFilter === "survived"
      ? "Koi mutant survived nahi — badhiya!" : "Is filter me koi mutant nahi.");
  } else {
    html += `<div class="lab-findings">${shown.map(m => `
      <button class="lab-finding s2-mutant st-${escHtml(m._st)}" data-line="${escHtml(m.line ?? "")}">
        <span class="lab-sev s2-sev-${escHtml(m._st)}">${escHtml(m._st)}</span>
        <span class="lab-finding-main">
          <b>${escHtml(m.description || m.kind || "Mutant")}</b>
          <span class="lab-row" style="gap:6px">
            ${m.kind ? `<span class="lab-tag lab-tag-soft">${escHtml(m.kind)}</span>` : ""}
            ${m.line ? `<span class="lab-line-tag">line ${escHtml(m.line)} — click karke dekho</span>` : ""}
          </span>
          ${m.detail ? `<span class="lab-finding-detail">${escHtml(m.detail)}</span>` : ""}
        </span></button>`).join("")}</div>`;
  }
  return html + noteHtml(res.note);
}

/* ==========================================================================
   2. HEATMAP — input size × input type grid, rang = samay
   ========================================================================== */
function renderHeatmap() {
  const sec = S.sections.heatmap;
  if (!sec) return;
  const res = S.results.heatmap;
  sec.innerHTML = toolShell(
    "Code ko alag-alag size aur type ke input par chalakar dekho kahan " +
    "slow padta hai. Halka rang = tez, gehra rang = slow, kaala cell = timeout. " +
    "Har cell me asal samay likha hai.",
    `<button class="btn btn-primary btn-sm" id="s2HeatBtn">Heatmap banao</button>
     <span class="lab-dim">Bade size par samay lag sakta hai — dhairya rakho.</span>`,
    S.errors.heatmap ? errHtml(S.errors.heatmap, "Heatmap")
      : res ? heatmapHtml(res)
      : emptyHtml("“Heatmap banao” dabao — size × type ki rang-birangi grid yahin banegi."));
  q("#s2HeatBtn", sec).onclick = ev => runTool("heatmap", ev.currentTarget,
    "Alag-alag size par chala raha hai…",
    () => post("/api/studio2/heatmap", { code: code(), language: lang() }),
    renderHeatmap);
}
/* halka cyan -> blue -> indigo -> amber -> coral (green nahi) */
const HEAT_STOPS = [[224, 242, 254], [125, 211, 252], [99, 102, 241],
  [217, 119, 6], [225, 29, 72]];
function heatColor(t) {
  t = Math.max(0, Math.min(1, t));
  const seg = Math.min(HEAT_STOPS.length - 2,
    Math.floor(t * (HEAT_STOPS.length - 1)));
  const f = t * (HEAT_STOPS.length - 1) - seg;
  const a = HEAT_STOPS[seg], b = HEAT_STOPS[seg + 1];
  const rgb = a.map((v, i) => Math.round(v + (b[i] - v) * f));
  return { bg: `rgb(${rgb.join(",")})`, dark: t > 0.55 };
}
function heatmapHtml(res) {
  const cells = (Array.isArray(res.cells) ? res.cells : []).map(c => ({
    size: pick(c, ["size", "n", "input_size"]),
    type: String(pick(c, ["type", "kind", "case", "input_type"]) ?? "input"),
    ms: pick(c, ["ms", "time_ms", "runtime_ms", "duration_ms", "time"]),
    status: String(pick(c, ["status", "result"]) || "ok").toLowerCase(),
  }));
  let html = "";
  if (res.error) html += `<div class="lab-err">${escHtml(res.error)}</div>`;
  if (!cells.length) {
    return html + emptyHtml("Heatmap ke cell nahi aaye — code chalakar dekho, phir dobara koshish karo.")
      + noteHtml(res.note);
  }
  const sizes = (Array.isArray(res.sizes) && res.sizes.length ? res.sizes
    : [...new Set(cells.map(c => c.size))])
    .slice().sort((a, b) => (Number(a) || 0) - (Number(b) || 0));
  const types = (Array.isArray(res.types) && res.types.length ? res.types.map(String)
    : [...new Set(cells.map(c => c.type))]);
  const byKey = new Map(cells.map(c => [String(c.size) + "|" + c.type, c]));
  const timed = cells.filter(c => isFinite(Number(c.ms)) &&
    !/timeout|tle|error/.test(c.status)).map(c => Number(c.ms));
  const maxMs = Math.max(1, ...timed), minMs = Math.min(...timed, maxMs);
  const scale = ms => {
    /* log scale — chhota farak bhi dikhe, bada farak grid na kha jaye */
    const lo = Math.log10(minMs + 1), hi = Math.log10(maxMs + 1);
    return hi === lo ? 0.25 : (Math.log10(Number(ms) + 1) - lo) / (hi - lo);
  };
  html += `<div class="lab-card">
    <div class="s2-heat-wrap"><table class="s2-heat">
      <thead><tr><th>size \\ type</th>${types.map(t =>
        `<th>${escHtml(t)}</th>`).join("")}</tr></thead>
      <tbody>${sizes.map(size => `<tr>
        <th class="s2-heat-size">${escHtml(size)}</th>
        ${types.map(type => {
          const c = byKey.get(String(size) + "|" + type);
          if (!c) return `<td class="s2-heat-cell s2-heat-none">—</td>`;
          if (/timeout|tle/.test(c.status))
            return `<td class="s2-heat-cell s2-heat-timeout" title="size ${escHtml(size)} · ${escHtml(type)} — timeout">timeout</td>`;
          if (/error|crash/.test(c.status) || !isFinite(Number(c.ms)))
            return `<td class="s2-heat-cell s2-heat-error" title="size ${escHtml(size)} · ${escHtml(type)} — error">error</td>`;
          const col = heatColor(scale(c.ms));
          return `<td class="s2-heat-cell ${col.dark ? "on-dark" : ""}"
            style="background:${col.bg}"
            title="size ${escHtml(size)} · ${escHtml(type)} — ${escHtml(fmtMs(c.ms))}">${escHtml(fmtMs(c.ms))}</td>`;
        }).join("")}
      </tr>`).join("")}</tbody>
    </table></div>
    <div class="s2-heat-legend">
      <span>tez ${escHtml(fmtMs(minMs))}</span>
      <span class="s2-heat-bar"></span>
      <span>slow ${escHtml(fmtMs(maxMs))}</span>
      <span class="s2-heat-key s2-heat-timeout">timeout</span>
    </div>
  </div>`;
  const slow = res.slowest;
  if (slow) {
    const sMs = pick(slow, ["ms", "time_ms", "runtime_ms"]);
    html += `<div class="s2-callout"><b>Sabse slow:</b> ` +
      (typeof slow === "string" ? escHtml(slow)
        : `size <b>${escHtml(pick(slow, ["size", "n"]) ?? "?")}</b> · ` +
          `${escHtml(pick(slow, ["type", "kind", "case"]) ?? "")}` +
          (sMs !== undefined ? ` — <b>${escHtml(fmtMs(sMs))}</b>` : "") +
          (slow.detail ? ` · ${escHtml(slow.detail)}` : "")) +
      `</div>`;
  }
  return html + noteHtml(res.note);
}

/* ==========================================================================
   3. SEMANTIC DIFF — do solution, matlab ka farak (line ka nahi)
   ========================================================================== */
function renderSemdiff() {
  const sec = S.sections.semdiff;
  if (!sec) return;
  const res = S.results.semdiff;
  sec.innerHTML = toolShell(
    "Editor wala solution (A) aur dusra solution (B) — farak line-by-line nahi, " +
    "<b>matlab</b> me samjho: approach, complexity, data structure, kinare ke case. " +
    "Dusra solution neeche chipkao.",
    `<button class="btn btn-primary btn-sm" id="s2DiffBtn">Farak samjhao</button>
     <span class="lab-dim">A = editor ka code · B = neeche wala</span>`,
    `<div class="s2-field-label">Dusra solution (B)</div>
     <textarea class="lab-code-input" id="s2CodeB" rows="9" spellcheck="false"
       placeholder="Dusra solution yahan paste karo…">${escHtml(S.codeB)}</textarea>
     <div style="height:14px"></div>` +
    (S.errors.semdiff ? errHtml(S.errors.semdiff, "Semantic diff")
      : res ? semdiffHtml(res)
      : emptyHtml("Dusra solution chipkakar “Farak samjhao” dabao.")));
  const box = q("#s2CodeB", sec);
  box.oninput = () => { S.codeB = box.value; };
  q("#s2DiffBtn", sec).onclick = ev => {
    if (!S.codeB.trim()) {
      toast("Pehle dusra solution (B) paste karo.", true);
      box.focus();
      return;
    }
    runTool("semdiff", ev.currentTarget, "Dono ko samajh raha hai…",
      () => post("/api/studio2/semantic-diff",
        { code_a: code(), code_b: S.codeB, language: lang() }),
      renderSemdiff);
  };
}
function featureCard(title, data) {
  if (data === undefined || data === null || data === "") return "";
  if (typeof data === "string")
    return `<div class="lab-card"><h4>${escHtml(title)}</h4>${preHtml(data, "lab-pre-sm")}</div>`;
  const LABELS = { time_complexity: "Time complexity",
    space_complexity: "Space complexity", loop_depth: "Loop ki gehraai",
    loops: "Loop kul", recursion: "Recursion",
    recursive_functions: "Recursive function",
    recursion_branching: "Recursion branching",
    data_structures: "Data structure", closed_form: "Formula (closed-form)",
    math_ops: "Math operation", sorting: "Sorting", two_pointer: "Two-pointer",
    hash_lookup: "Hash lookup", patterns: "Pattern", lines: "Line (khaali chhodkar)",
    syntax_error: "Syntax error" };
  const rows = Object.entries(data)
    .filter(([, v]) => v !== null && v !== undefined && v !== "" &&
      !(Array.isArray(v) && !v.length))
    .map(([k, v]) => {
      const val = Array.isArray(v) ? v.join(", ")
        : typeof v === "boolean" ? (v ? "haan" : "nahi")
        : typeof v === "object" ? JSON.stringify(v) : String(v);
      return `<div class="s2-feat-row"><span>${escHtml(LABELS[k] || k.replace(/_/g, " "))}</span><b>${escHtml(val)}</b></div>`;
    }).join("");
  return `<div class="lab-card"><h4>${escHtml(title)}</h4>
    ${rows || emptyHtml("Feature ki jaankari nahi aayi.")}</div>`;
}
function semdiffHtml(res) {
  let html = "";
  if (res.error) html += `<div class="lab-err">${escHtml(res.error)}</div>`;
  const verdict = pick(res, ["verdict", "summary", "conclusion"]);
  if (verdict) html += `<div class="s2-verdict">${escHtml(verdict)}</div>`;
  const diffs = Array.isArray(res.differences) ? res.differences
    : Array.isArray(res.diffs) ? res.diffs : [];
  if (diffs.length) {
    html += `<div class="lab-card"><h4>Matlab ke farak (${diffs.length})</h4>
      <ul class="s2-diff-list">${diffs.map(d => {
        if (typeof d === "string") return `<li>${escHtml(d)}</li>`;
        const head = pick(d, ["title", "aspect", "point", "kind"]);
        const detail = pick(d, ["detail", "description", "explanation", "text"]);
        const a = pick(d, ["a", "code_a", "in_a"]), b = pick(d, ["b", "code_b", "in_b"]);
        return `<li>${head ? `<b>${escHtml(head)}</b> ` : ""}${escHtml(detail || "")}` +
          (a !== undefined || b !== undefined
            ? `<span class="s2-diff-ab"><span class="lab-tag">A</span> ${escHtml(a ?? "—")}
               <span class="lab-tag lab-tag-soft">B</span> ${escHtml(b ?? "—")}</span>` : "") +
          `</li>`;
      }).join("")}</ul></div>`;
  } else if (!res.error) {
    html += emptyHtml("Koi matlab ka farak nahi mila — dono ek hi baat keh rahe hain.");
  }
  const cardA = featureCard("Solution A — editor wala", res.a);
  const cardB = featureCard("Solution B — dusra", res.b);
  if (cardA || cardB) html += `<div class="lab-grid-2">${cardA}${cardB}</div>`;
  return html + noteHtml(res.note);
}

/* ==========================================================================
   4. AUTO TESTS — code se khud test banao, counterexample pakdo
   ========================================================================== */
function renderAutotest() {
  const sec = S.sections.autotest;
  if (!sec) return;
  const res = S.results.autotest;
  sec.innerHTML = toolShell(
    "Code ko padhkar test khud bante hain — kinare ke case, khaali input, " +
    "bade number sab. Jahan code ladkhadaye, wahi <b>counterexample</b> " +
    "laal nishaan ke saath alag dikhega.",
    `<button class="btn btn-primary btn-sm" id="s2AutoBtn">Test banao aur chalao</button>
     <span class="lab-dim">Editor ke current code par</span>`,
    S.errors.autotest ? errHtml(S.errors.autotest, "Auto tests")
      : res ? autotestHtml(res)
      : emptyHtml("“Test banao aur chalao” dabao — bane hue test yahin table me aayenge."));
  q("#s2AutoBtn", sec).onclick = ev => runTool("autotest", ev.currentTarget,
    "Test ban rahe hain…",
    () => post("/api/studio2/autotests", { code: code(), language: lang() }),
    renderAutotest);
}
function autotestHtml(res) {
  const tests = (Array.isArray(res.tests) ? res.tests : []).map((t, i) => ({
    name: String(pick(t, ["name", "title", "id"]) ?? ("Test " + (i + 1))),
    stdin: pick(t, ["stdin", "input"]) ?? "",
    output: pick(t, ["output", "expected", "actual", "result"]) ?? "",
    status: String(pick(t, ["status", "verdict"]) || "").toLowerCase(),
    ms: pick(t, ["ms", "time_ms", "runtime_ms"]),
    counter: !!(t.is_counterexample || t.counterexample),
    detail: pick(t, ["detail", "note", "reason"]),
  }));
  const counters = Array.isArray(res.counterexamples) ? res.counterexamples : [];
  const counterNames = new Set(counters.map(c =>
    typeof c === "string" ? c : String(pick(c, ["name", "title", "id"]) ?? "")));
  tests.forEach(t => {
    if (counterNames.has(t.name) || /fail|wrong|error/.test(t.status))
      t.counter = true;
  });
  let html = "";
  if (res.error) html += `<div class="lab-err">${escHtml(res.error)}</div>`;
  const bad = tests.filter(t => t.counter).length;
  if (tests.length) {
    html += `<p class="lab-note" style="margin:0 0 10px">${tests.length} test bane` +
      (bad ? ` · <b class="s2-survived-t">${bad} counterexample</b> — code inpar ladkhadaya.` : " · koi counterexample nahi mila.") + `</p>`;
    html += `<div class="lab-card"><div class="lab-table-wrap"><table class="lab-table s2-auto-table">
      <thead><tr><th>Test</th><th>Input</th><th>Output</th><th>Status</th><th>Samay</th></tr></thead>
      <tbody>${tests.map(t => `<tr class="${t.counter ? "s2-counter-row" : ""}">
        <td><b>${escHtml(t.name)}</b>${t.counter
          ? ` <span class="lab-tag s2-tag-counter">counterexample</span>` : ""}
          ${t.detail ? `<div class="lab-dim">${escHtml(t.detail)}</div>` : ""}</td>
        <td class="lab-mono s2-io">${escHtml(t.stdin)}</td>
        <td class="lab-mono s2-io">${escHtml(t.output)}</td>
        <td><span class="lab-tag ${/pass|ok|accept/.test(t.status) ? "lab-tag-ok"
          : /timeout|tle/.test(t.status) ? "lab-tag-warn" : "s2-tag-counter"}">
          ${escHtml(t.status || "—")}</span></td>
        <td class="lab-mono">${t.ms !== undefined ? escHtml(fmtMs(t.ms)) : "—"}</td>
      </tr>`).join("")}</tbody></table></div></div>`;
  } else if (!res.error) {
    html += emptyHtml("Koi test nahi bana — code me input padhne wala hissa hai?");
  }
  const counterCards = counters.filter(c => c && typeof c === "object");
  if (counterCards.length) {
    html += `<div class="lab-card"><h4>Counterexample ki detail</h4>
      ${counterCards.map(c => `<div class="s2-counter-card">
        <b>${escHtml(pick(c, ["name", "title"]) ?? "Counterexample")}</b>
        ${pick(c, ["detail", "reason", "explanation"])
          ? `<p>${escHtml(pick(c, ["detail", "reason", "explanation"]))}</p>` : ""}
        <div class="lab-grid-2">
          <div><div class="s2-field-label">Input</div>${preHtml(pick(c, ["stdin", "input"]) ?? "", "lab-pre-sm")}</div>
          <div><div class="s2-field-label">Output / expected</div>${preHtml(
            pick(c, ["output", "actual", "expected"]) ?? "", "lab-pre-sm")}</div>
        </div></div>`).join("")}</div>`;
  }
  return html + noteHtml(res.note);
}

/* ==========================================================================
   5. TYPING — keyboard heatmap + rhythm. Sirf frontend, sirf aggregate.
      Raw keystroke kahin store/server nahi — sirf count aur gap-bucket.
   ========================================================================== */
const T = {
  counts: {}, total: 0, backspaces: 0, startedAt: null, lastAt: null,
  activeMs: 0, gaps: [0, 0, 0, 0, 0, 0], pauses: 0,
  streak: 0, bestStreak: 0,
};
const GAP_LABELS = ["<80 ms", "80–150", "150–300", "300–600", "600–1200", ">1.2 s"];
function resetTyping() {
  T.counts = {}; T.total = 0; T.backspaces = 0; T.startedAt = null;
  T.lastAt = null; T.activeMs = 0; T.gaps = [0, 0, 0, 0, 0, 0];
  T.pauses = 0; T.streak = 0; T.bestStreak = 0;
}
function keyName(ev) {
  const k = ev.key;
  if (!k) return null;
  if (k === " ") return "Space";
  if (k.length === 1) return k.toLowerCase();
  return k; /* Backspace, Enter, Tab, Shift, ArrowLeft… */
}
let typingRenderTimer = null;
document.addEventListener("keydown", ev => {
  const t = ev.target;
  if (!t || !t.closest || !t.closest("#monacoEditor, #fallbackEditor")) return;
  if (ev.metaKey || ev.ctrlKey || ev.altKey) return; /* shortcut typing nahi */
  const name = keyName(ev);
  if (!name) return;
  const now = performance.now();
  if (!T.startedAt) T.startedAt = now;
  if (T.lastAt !== null) {
    const gap = now - T.lastAt;
    T.activeMs += Math.min(gap, 2000);
    const bucket = gap < 80 ? 0 : gap < 150 ? 1 : gap < 300 ? 2
      : gap < 600 ? 3 : gap < 1200 ? 4 : 5;
    T.gaps[bucket]++;
    if (gap > 2000) T.pauses++;
    T.streak = gap < 300 ? T.streak + 1 : 1;
  } else T.streak = 1;
  T.bestStreak = Math.max(T.bestStreak, T.streak);
  T.lastAt = now;
  T.counts[name] = (T.counts[name] || 0) + 1;
  T.total++;
  if (name === "Backspace") T.backspaces++;
  /* panel khula ho to halka live update (500ms throttle) */
  const sec = S.sections.typing;
  if (sec && !sec.hidden && document.body.contains(sec) && !typingRenderTimer) {
    typingRenderTimer = setTimeout(() => {
      typingRenderTimer = null;
      if (!sec.hidden && document.body.contains(sec)) renderTyping();
    }, 500);
  }
}, true);

const KB_ROWS = [
  ["`", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "=", "Backspace"],
  ["Tab", "q", "w", "e", "r", "t", "y", "u", "i", "o", "p", "[", "]", "\\"],
  ["CapsLock", "a", "s", "d", "f", "g", "h", "j", "k", "l", ";", "'", "Enter"],
  ["Shift", "z", "x", "c", "v", "b", "n", "m", ",", ".", "/", "Shift"],
  ["Space"],
];
const KB_LABEL = { Backspace: "⌫", Tab: "Tab", CapsLock: "Caps", Enter: "Enter",
  Shift: "Shift", Space: "Space" };
const KB_WIDE = { Backspace: 2, Tab: 1.5, CapsLock: 1.8, Enter: 2.2,
  Shift: 2.4, Space: 9 };
function keyCount(key) {
  if (key === "Shift") return T.counts.Shift || 0;
  return T.counts[key] || 0;
}
function renderTyping() {
  const sec = S.sections.typing;
  if (!sec) return;
  const max = Math.max(1, ...Object.values(T.counts));
  const top = Object.entries(T.counts).sort((a, b) => b[1] - a[1]).slice(0, 8);
  const bsRate = T.total ? (T.backspaces / T.total) * 100 : 0;
  const keysPerMin = T.activeMs > 3000
    ? Math.round(T.total / (T.activeMs / 60000)) : null;
  const gapMax = Math.max(1, ...T.gaps);
  sec.innerHTML = toolShell(
    "Editor me type karte hue kaun si key kitni baar dabi, rhythm kaisa raha — " +
    "sab yahin dikhta hai. Gehri key = zyada dabayi gayi.",
    `<button class="btn btn-ghost btn-sm" id="s2TypeReset">Reset karo</button>
     <span class="lab-dim">${T.total} keystroke is session me ginay gaye</span>`,
    `<div class="s2-privacy"><b>Privacy pakki:</b> raw keystroke server par kabhi nahi jaata,
       kahin save bhi nahi hota. Sirf is session ka aggregate (key count + rhythm)
       browser ki memory me hai — page band, data khatm. Reset se abhi saaf kar sakte ho.</div>` +
    (T.total === 0
      ? emptyHtml("Editor me kuch type karo, phir yahan aakar apna keyboard heatmap dekho.")
      : `<div class="lab-card">
          <div class="s2-kb">${KB_ROWS.map(row => `<div class="s2-kb-row">
            ${row.map(key => {
              const n = keyCount(key);
              const col = heatColor(n ? 0.12 + 0.88 * (n / max) : 0);
              const style = n
                ? `background:${col.bg};color:${col.dark ? "#fff" : "var(--ink-navy)"}` : "";
              return `<span class="s2-key ${n ? "hit" : ""}" style="${style};flex-grow:${KB_WIDE[key] || 1}"
                title="${escHtml(key)} — ${n} baar">${escHtml(KB_LABEL[key] || key.toUpperCase())}
                ${n ? `<small>${n}</small>` : ""}</span>`;
            }).join("")}</div>`).join("")}
          </div>
          <div class="s2-heat-legend"><span>kam</span><span class="s2-heat-bar"></span><span>zyada</span></div>
        </div>
        <div class="lab-grid-2">
          <div class="lab-card"><h4>Typing rhythm</h4>
            <div class="s2-feat-row"><span>Backspace rate</span>
              <b class="${bsRate > 18 ? "s2-survived-t" : ""}">${bsRate.toFixed(1)}%</b></div>
            <div class="s2-feat-row"><span>Raftaar (active samay par)</span>
              <b>${keysPerMin !== null ? keysPerMin + " key/min" : "abhi kam data"}</b></div>
            <div class="s2-feat-row"><span>Sabse lambi tez streak</span>
              <b>${T.bestStreak} key</b></div>
            <div class="s2-feat-row"><span>2 second se lambe rukna</span>
              <b>${T.pauses} baar</b></div>
            <div class="s2-rhythm">${T.gaps.map((g, i) => `
              <div class="s2-rhythm-col" title="${GAP_LABELS[i]} — ${g} baar">
                <span class="s2-rhythm-bar" style="height:${Math.max(4, g / gapMax * 64)}px"></span>
                <small>${GAP_LABELS[i]}</small><b>${g}</b></div>`).join("")}
            </div>
            <p class="lab-note">Do key ke beech ka gap — baayein chhota gap (tez flow),
              daayein bada gap (sochne ka rukna).</p>
          </div>
          <div class="lab-card"><h4>Sabse zyada dabi keys</h4>
            ${top.map(([k, n]) => `<div class="s2-feat-row">
              <span class="lab-mono">${escHtml(KB_LABEL[k] || k)}</span>
              <span class="s2-top-track"><i style="width:${n / max * 100}%"></i></span>
              <b>${n}</b></div>`).join("")}
            <p class="lab-note">Sirf aggregate count hai — kya likha tha, ye kahin nahi hai.</p>
          </div>
        </div>`));
  q("#s2TypeReset", sec).onclick = () => {
    resetTyping();
    renderTyping();
    toast("Typing data reset ho gaya — is session ka aggregate saaf.");
  };
}

/* ==========================================================================
   LIVE COMPLEXITY METER — editor ke upar chhoti patti, debounce 800ms.
   Workspace (problem + battle) me .editor-wrap se pehle khud ghus jaata
   hai (MutationObserver) — app.js/core.js me koi hook nahi chahiye.
   ========================================================================== */
const M = {
  on: localStorage.getItem("ca-complexity-meter") !== "off",
  el: null, timer: null, lastCode: null, lastLang: null,
  inflight: false, unavailableUntil: 0, result: null, error: null,
  seenCode: null,
};
function normaliseComplexity(res) {
  if (!res || typeof res !== "object") return null;
  const inner = (res.complexity && typeof res.complexity === "object")
    ? res.complexity : (res.result && typeof res.result === "object")
    ? res.result : res;
  const time = pick(inner, ["time", "time_complexity", "big_o", "estimate",
    "complexity", "timeComplexity"]) ?? pick(res, ["time", "time_complexity"]);
  const space = pick(inner, ["space", "space_complexity", "memory",
    "spaceComplexity"]) ?? pick(res, ["space", "space_complexity"]);
  const level = pick(inner, ["level", "risk", "severity"]) ?? res.level;
  let wajah = pick(inner, ["wajah", "reason", "why", "explanation",
    "detail"]) ?? pick(res, ["wajah", "reason"]);
  const reasons = pick(inner, ["reasons"]) ?? res.reasons;
  if (!wajah && Array.isArray(reasons) && reasons.length)
    wajah = reasons.slice(0, 2).join(" · ");
  if (time === undefined && space === undefined && !wajah) return null;
  const clean = v => (v === undefined || String(v).toLowerCase() === "unknown")
    ? null : String(v);
  return { time: clean(time), space: clean(space),
    level: level !== undefined ? String(level).toLowerCase() : null,
    wajah: wajah ? String(wajah) : null,
    error: res.error ? String(res.error) : null };
}
/* O(...) se rank: 0=O(1) 1=log 2=n 3=n log n 4=n² 5=n³ 6=2^n/n! */
function complexityRank(time, level) {
  const t = String(time || "").toLowerCase().replace(/\s+/g, "");
  if (!t) {
    if (!level) return null;
    if (/critical|danger|bad|exponential/.test(level)) return 6;
    if (/high|warn|slow/.test(level)) return 4;
    if (/medium|moderate/.test(level)) return 3;
    if (/low|good|fast|shaant|calm/.test(level)) return 2;
    return null;
  }
  if (/2\^|n!|factorial|exponential/.test(t)) return 6;
  if (/n\^?3|n³|n\*n\*n/.test(t)) return 5;
  if (/n\^?2|n²|n\*n|n\*m|m\*n/.test(t)) return 4;
  if (/nlogn|n\*log/.test(t)) return 3;
  if (/logn|log\(n\)/.test(t)) return 1;
  if (/o\(1\)|constant/.test(t)) return 0;
  if (/n/.test(t)) return 2;
  return null;
}
function meterHtml() {
  if (!M.on) {
    return `<span class="s2-meter-label">Complexity meter band hai</span>
      <span class="s2-meter-spacer"></span>
      <button class="s2-meter-toggle" id="s2MeterToggle">Chalu karo</button>`;
  }
  const r = M.result;
  const rank = r ? complexityRank(r.time, r.level) : null;
  const tone = rank === null ? "idle" : rank >= 5 ? "bad" : rank >= 4 ? "warn" : "calm";
  const fill = rank === null ? 6 : Math.round(((rank + 1) / 7) * 100);
  let main;
  if (M.error) {
    main = `<span class="s2-meter-wajah">${escHtml(M.error)}</span>`;
  } else if (!r) {
    main = `<span class="s2-meter-wajah">Code likho — complexity yahin live dikhegi…</span>`;
  } else {
    main = `${r.time ? `<span class="s2-meter-big tone-${tone}">${escHtml(r.time)}</span>` : ""}
      ${r.space ? `<span class="s2-meter-space">space ${escHtml(r.space)}</span>` : ""}
      ${r.wajah ? `<span class="s2-meter-wajah" title="${escHtml(r.wajah)}">${escHtml(r.wajah)}</span>` : ""}`;
  }
  return `<span class="s2-meter-label">Complexity</span>
    <span class="s2-meter-track"><i class="tone-${tone}" style="width:${fill}%"></i></span>
    ${main}
    <span class="s2-meter-spacer"></span>
    <button class="s2-meter-toggle" id="s2MeterToggle" title="Complexity meter band karo">Band karo</button>`;
}
function paintMeter() {
  if (!M.el || !document.body.contains(M.el)) return;
  M.el.innerHTML = meterHtml();
  const btn = q("#s2MeterToggle", M.el);
  if (btn) btn.onclick = () => {
    M.on = !M.on;
    localStorage.setItem("ca-complexity-meter", M.on ? "on" : "off");
    M.lastCode = null; /* chalu karte hi fresh check */
    paintMeter();
    if (M.on) scheduleMeter(50);
  };
}
async function checkComplexity() {
  if (!M.on || M.inflight) return;
  const src = code(), language = lang();
  if (!src.trim()) { M.result = null; M.error = null; paintMeter(); return; }
  if (src === M.lastCode && language === M.lastLang) return;
  if (Date.now() < M.unavailableUntil) return;
  M.inflight = true;
  try {
    const res = await post("/api/studio2/complexity",
      { code: src, language });
    const norm = normaliseComplexity(res);
    if (norm && (norm.time || norm.wajah)) {
      if (norm.error && !norm.wajah) norm.wajah = norm.error;
      M.result = norm; M.error = null;
    } else if (norm?.error) { M.error = norm.error; M.result = null; }
    else M.error = "Complexity ka jawab samajh nahi aaya.";
    M.lastCode = src; M.lastLang = language;
  } catch (e) {
    if (e && e.status === 404) {
      M.error = "Meter ka backend abhi live nahi (404) — code likhte raho, khud jud jayega.";
      M.unavailableUntil = Date.now() + 30000; /* 30s tak dobara nahi poochhenge */
    } else {
      M.error = "Complexity check nahi ho paya: " + (e?.message || e);
      M.unavailableUntil = Date.now() + 10000;
    }
  } finally {
    M.inflight = false;
    paintMeter();
  }
}
function scheduleMeter(delay = 800) {
  clearTimeout(M.timer);
  M.timer = setTimeout(checkComplexity, delay);
}
function ensureMeter() {
  const wrap = document.querySelector(".editor-pane .editor-wrap");
  if (!wrap) { M.el = null; return; }
  if (M.el && document.body.contains(M.el) &&
      M.el.nextElementSibling === wrap) return;
  const el = document.createElement("div");
  el.className = "s2-meter";
  el.id = "s2ComplexityMeter";
  wrap.parentNode.insertBefore(el, wrap);
  M.el = el;
  M.lastCode = null;
  paintMeter();
  scheduleMeter(300);
}
new MutationObserver(() => ensureMeter())
  .observe(document.body, { childList: true, subtree: true });
/* code badla? halki polling (Monaco ho ya fallback, paste ho ya setCode) —
   asal API call debounce 800ms ke baad hi jaati hai, aur sirf badle code par. */
setInterval(() => {
  if (!M.on || !M.el || !document.body.contains(M.el) || document.hidden) return;
  const src = code();
  if (src === M.seenCode) return; /* wahi code — debounce timer ko chhedo mat */
  M.seenCode = src;
  if (src !== M.lastCode && src.trim()) scheduleMeter(800);
}, 600);
ensureMeter();

/* ---------------- Lab delegate ---------------- */
const RENDERERS = {
  mutation: renderMutation, heatmap: renderHeatmap, semdiff: renderSemdiff,
  autotest: renderAutotest, typing: renderTyping,
};
window.CodeArenaStudio2 = {
  tools: TOOLS.slice(),
  renderTool(id, section) {
    if (!RENDERERS[id] || !section) return false;
    S.sections[id] = section;
    RENDERERS[id]();
    return true;
  },
};
})();
