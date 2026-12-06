/* course-converter UI — vanilla JS, no dependencies.
   All calls are same-origin; auth is enforced by the platform (AAD) and
   the API returns 401/403 when not signed in. */
"use strict";

const $ = (id) => document.getElementById(id);

const state = {
  user: null,
  isAdmin: false, // set from /api/v1/jobs is_admin (gates the transfer button)
  files: [],      // new-course uploads: {name, file}
  lapFile: null,  // dedicated LAP slot: File
  photoFile: null,// dedicated lecturer photo slot: File
  srcFiles: [],   // refine source docs
  lastPkg: null,  // {jobId, course, files: [names]}
  prevJobId: null, // previous job (for re-run + compare)
  pkgBytes: null,
  md: null,       // {name, text}
};

/* ────────────────────────── helpers ────────────────────────── */

function esc(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function fmtBytes(n) {
  if (n == null) return "—";
  if (n < 1024) return n + " B";
  if (n < 1048576) return (n / 1024).toFixed(1) + " KB";
  return (n / 1048576).toFixed(1) + " MB";
}

function fmtMs(ms) {
  if (ms == null) return "—";
  if (ms < 1000) return ms + " ms";
  return (ms / 1000).toFixed(1) + " s";
}

function fmtTs(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString("en-AU", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  if (res.status === 401 || res.status === 403) {
    const err = new Error("Not signed in (401/403). Sign in with your TAFE account and try again.");
    err.status = res.status;
    throw err;
  }
  let body = null;
  const ct = res.headers.get("content-type") || "";
  if (ct.includes("json")) body = await res.json();
  else if (res.ok) body = await res.text();
  if (!res.ok) {
    const msg = body && body.detail ? (typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail)) : res.statusText;
    const err = new Error(msg);
    err.status = res.status;
    throw err;
  }
  return body;
}

function pollJob(url, { onTick, onDone, onFail, interval = 2500 } = {}) {
  let stopped = false;
  const timer = setInterval(async () => {
    if (stopped) return;
    let d;
    try { d = await api(url); }
    catch (e) { if (e.status === 404) { stopped = true; clearInterval(timer); onFail && onFail("job disappeared (expired)"); return; } return; }
    const s = d.status;
    onTick && onTick(d);
    if (s === "succeeded" || s === "failed" || s === "cancelled") {
      stopped = true;
      clearInterval(timer);
      (s === "succeeded" ? onDone : onFail) && (s === "succeeded" ? onDone : onFail)(d);
    }
  }, interval);
  return () => { stopped = true; clearInterval(timer); };
}

/* ─────────────────── tiny markdown renderer ─────────────────── */

function mdInline(s) {
  s = esc(s);
  s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
  s = s.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, '<span class="imgph" title="$2">🖼 $1</span>');
  s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  return s;
}

function md2html(md) {
  const out = [];
  const lines = String(md).replace(/\r\n/g, "\n").split("\n");
  let i = 0, inCode = false, code = [];
  let list = null; // {type:'ul'|'ol', items:[]}
  let table = null; // {head:bool, rows:[]}
  const closeList = () => { if (list) { out.push(list.items.map((x) => `<li>${x}</li>`).join("") + (list.type === "ol" ? "</ol>" : "</ul>")); list = null; } };
  const closeTable = () => {
    if (!table) return;
    const rows = table.rows;
    let h = "<table><tbody>";
    rows.forEach((r, idx) => {
      const tag = idx === 0 ? "th" : "td";
      h += "<tr>" + r.map((c) => `<${tag}>${mdInline(c)}</${tag}>`).join("") + "</tr>";
    });
    h += "</tbody></table>";
    out.push(h);
    table = null;
  };
  while (i < lines.length) {
    const line = lines[i];
    if (/^```/.test(line)) {
      if (inCode) { out.push(`<pre class="code"><code>${esc(code.join("\n"))}</code></pre>`); code = []; inCode = false; }
      else { closeList(); closeTable(); inCode = true; }
      i++; continue;
    }
    if (inCode) { code.push(line); i++; continue; }
    if (/^&lt;!--|^\s*<!--/.test(line) || /^\s*--&gt;/.test(line)) { i++; continue; } // marker comments
    const h = line.match(/^(#{1,6})\s+(.*)$/);
    if (h) { closeList(); closeTable(); const lvl = Math.min(h[1].length + 1, 6); out.push(`<h${lvl}>${mdInline(h[2])}</h${lvl}>`); i++; continue; }
    if (/^\s*([-*])\s+\1\s+\1\s*$/.test(line) || /^\s*---+\s*$/.test(line)) { closeList(); closeTable(); out.push("<hr>"); i++; continue; }
    const li = line.match(/^\s*[-*]\s+(.*)$/);
    const oli = line.match(/^\s*\d+[.)]\s+(.*)$/);
    if (li || oli) {
      closeTable();
      const type = li ? "ul" : "ol";
      if (!list || list.type !== type) { closeList(); list = { type, items: [] }; out.push(type === "ol" ? "<ol>" : "<ul>"); }
      list.items.push(mdInline((li || oli)[1]));
      i++; continue;
    }
    if (/^\s*\|.*\|\s*$/.test(line)) {
      closeList();
      const cells = line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      if (!table) table = { rows: [] };
      table.rows.push(cells);
      i++; continue;
    }
    closeList(); closeTable();
    const t = line.trim();
    if (!t) { i++; continue; }
    if (/^\*{3}.*\*{3}$/.test(t) && /instruction/i.test(t)) { out.push(`<div class="instruct">${mdInline(t.replace(/^\*{3}|\*{3}$/g, ""))}</div>`); i++; continue; }
    if (/^\*{2}Answer:/.test(t)) { out.push(`<div class="answer">${mdInline(t.replace(/^\*{2}|\*{2}$/g, ""))}</div>`); i++; continue; }
    if (t.startsWith("[Placeholder:") || t.startsWith("[placeholder:")) { out.push(`<div class="placeholder">${mdInline(t)}</div>`); i++; continue; }
    if (/^&gt;|^\s*>/.test(line)) { out.push(`<blockquote>${mdInline(t.replace(/^>\s?/, ""))}</blockquote>`); i++; continue; }
    out.push(`<p>${mdInline(t)}</p>`);
    i++;
  }
  closeList(); closeTable();
  if (inCode) out.push(`<pre class="code"><code>${esc(code.join("\n"))}</code></pre>`);
  return out.join("\n");
}

/* ────────────────────────── auth ────────────────────────── */

async function loadUser() {
  let me;
  try {
    me = await api("/api/v1/me");
  } catch {
    me = { signed_in: false, upn: "", name: "", auth_required: true };
  }
  state.user = me;

  if (!me.signed_in) {
    if (me.auth_required) showLogin();
    else { $("user-chip").textContent = me.upn || "dev"; $("user-chip").classList.add("anon"); }
    return;
  }

  // signed in
  $("login-overlay").hidden = true;
  document.body.classList.remove("locked");
  const chip = $("user-chip");
  chip.textContent = me.name || me.upn || "—";
  chip.title = me.upn || "";
  chip.classList.remove("anon");
  $("foot-user").textContent = me.upn || "";
  $("signout-link").hidden = false;
  // People tab is admin-only
  const peopleTab = $("tab-people");
  if (peopleTab) peopleTab.hidden = !me.is_admin;
}

function showLogin() {
  const ov = $("login-overlay");
  ov.hidden = false;
  document.body.classList.add("locked");
  const email = $("login-email");
  if (email) setTimeout(() => email.focus(), 50);
}

/* Step 1: send the code */
$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  hideErr("login-error");
  const email = $("login-email").value.trim();
  const btn = $("login-go");
  btn.disabled = true;
  try {
    const res = await fetch("/api/v1/login/request", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email }),
    });
    if (!res.ok) {
      let msg = "could not send the code";
      try { const b = await res.json(); if (b && b.detail) msg = typeof b.detail === "string" ? b.detail : JSON.stringify(b.detail); } catch {}
      showErr("login-error", msg);
      return;
    }
    $("login-go").textContent = "Code sent ✓";
    $("code-form").hidden = false;
    const foot = $("login-foot");
    if (foot) foot.textContent = "Check your email — enter the 6-digit code to sign in.";
    setTimeout(() => { const c = $("login-code"); if (c) c.focus(); }, 50);
  } catch {
    showErr("login-error", "network error — please try again");
  } finally {
    btn.disabled = false;
  }
});

/* Step 2: verify the code */
$("code-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  hideErr("code-error");
  const email = $("login-email").value.trim();
  const code = $("login-code").value.trim();
  const btn = $("code-go");
  btn.disabled = true;
  try {
    const res = await fetch("/api/v1/login/verify", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email, code }),
    });
    if (!res.ok) {
      let msg = "sign-in failed";
      try { const b = await res.json(); if (b && b.detail) msg = typeof b.detail === "string" ? b.detail : JSON.stringify(b.detail); } catch {}
      showErr("code-error", msg);
      return;
    }
    window.location.reload();
  } catch {
    showErr("code-error", "network error — please try again");
  } finally {
    btn.disabled = false;
  }
});

$("resend-btn").addEventListener("click", async (e) => {
  e.preventDefault();
  hideErr("login-error");
  const email = $("login-email").value.trim();
  const btn = $("resend-btn");
  btn.disabled = true;
  try {
    const res = await fetch("/api/v1/login/request", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email }),
    });
    if (!res.ok) {
      let msg = "could not resend the code";
      try { const b = await res.json(); if (b && b.detail) msg = typeof b.detail === "string" ? b.detail : JSON.stringify(b.detail); } catch {}
      showErr("login-error", msg);
    }
  } catch {
    showErr("login-error", "network error — please try again");
  } finally {
    btn.disabled = false;
  }
});

$("signout-link").addEventListener("click", async (e) => {
  e.preventDefault();
  try { await fetch("/api/v1/logout", { method: "POST" }); } catch {}
  window.location.reload();
});

/* ────────────────────────── tabs ────────────────────────── */

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => { b.classList.remove("active"); b.setAttribute("aria-selected", "false"); });
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    btn.setAttribute("aria-selected", "true");
    $("panel-" + btn.dataset.panel).classList.add("active");
    if (btn.dataset.panel === "usage") loadUsage();
    if (btn.dataset.panel === "archive") loadArchive();
    if (btn.dataset.panel === "adjust") updateAjFromPkg();
    if (btn.dataset.panel === "people") loadPeople();
  });
});

/* ───────────────────── dropzones & file lists ───────────────────── */

function wireDropzone(dzId, inputId, onFiles) {
  const dz = $(dzId), input = $(inputId);
  dz.addEventListener("click", () => input.click());
  dz.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  ["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("over"); }));
  dz.addEventListener("drop", (e) => onFiles([...(e.dataTransfer?.files || [])]));
  input.addEventListener("change", () => { onFiles([...input.files]); input.value = ""; });
}

function renderFiles(el, files, onRemove) {
  el.innerHTML = "";
  files.forEach((f, idx) => {
    const li = document.createElement("li");
    li.innerHTML = `<span class="fname">${esc(f.name)}</span><span class="fsize">${fmtBytes(f.file.size)}</span>`;
    if (onRemove) {
      const b = document.createElement("button");
      b.className = "x"; b.textContent = "✕"; b.setAttribute("aria-label", "remove");
      b.addEventListener("click", () => { files.splice(idx, 1); renderFiles(el, files, onRemove); });
      li.appendChild(b);
    }
    el.appendChild(li);
  });
}

/* ── folder support (new course) ───────────────────────────────────────── */
/* Robust recursive directory reader. Adds a timeout so a flaky readEntries
   can never hang the drop, and resolves with whatever was collected so far. */
function readEntry(entry, path, timeoutMs = 8000) {
  return new Promise((resolve) => {
    const files = [];
    let done = false;
    const finish = (list) => { if (!done) { done = true; resolve(list); } };
    const timer = setTimeout(() => finish(files), timeoutMs);
    try {
      if (entry.isFile) {
        entry.file((f) => { f.fullPath = path + entry.name; files.push(f); clearTimeout(timer); finish(files); },
                   () => { clearTimeout(timer); finish(files); });
      } else if (entry.isDirectory) {
        const reader = entry.createReader();
        const readAll = () => {
          reader.readEntries((entries) => {
            if (!entries.length) { clearTimeout(timer); finish(files); return; }
            Promise.all(entries.map((e) => readEntry(e, path + entry.name + "/", timeoutMs)))
              .then((subs) => {
                for (const s of subs) files.push(...s);
                readAll();
              }, () => { clearTimeout(timer); finish(files); });
          }, () => { clearTimeout(timer); finish(files); });
        };
        readAll();
      } else {
        clearTimeout(timer); finish(files);
      }
    } catch (err) {
      clearTimeout(timer); finish(files);
    }
  });
}

async function filesFromDrop(e) {
  const dt = e.dataTransfer;
  const out = [];
  // 1) Preferred: per-item entry (works for folders + files) via webkitGetAsEntry.
  if (dt && dt.items && dt.items.length) {
    for (const item of dt.items) {
      try {
        const entry = item.webkitGetAsEntry && item.webkitGetAsEntry();
        if (entry) {
          const res = await readEntry(entry, "");
          for (const f of res) out.push(f);
        } else if (item.getAsFile) {
          const f = item.getAsFile();
          if (f) out.push(f);
        }
      } catch (err) {
        console.warn("[course-converter] drop entry failed:", err);
      }
    }
    if (out.length) return out;
  }
  // 2) Fallback: the flattened file list (top-level at minimum).
  if (dt && dt.files && dt.files.length) {
    for (const f of dt.files) out.push(f);
  }
  return out;
}

function addNewFiles(files) {
  const before = state.files.length;
  const seen = new Set(state.files.map((f) => f.name.toLowerCase()));
  for (const f of files) {
    if (!f || !f.name) continue;
    const key = f.name.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    state.files.push({ name: f.fullPath || f.name, file: f });
  }
  const added = state.files.length - before;
  renderFiles($("nz-files"), state.files, (i) => { state.files.splice(i, 1); renderFiles($("nz-files"), state.files); });
  const st = $("nz-status");
  if (st) {
    st.textContent = added > 0 ? `${added} file(s) added (${state.files.length} total)` : "no new files detected in that drop";
    st.style.color = added > 0 ? "" : "var(--danger, #c0392b)";
  }
  if (added === 0) {
    console.warn("[course-converter] folder drop produced no files — browser may be blocking directory entry reads");
  }
}

/* Global drag prevention: stop the browser from navigating to / opening a
   dropped folder anywhere on the page (a common gotcha that makes folder
   drops look like they "did nothing"). */
["dragenter", "dragover"].forEach((ev) => {
  window.addEventListener(ev, (e) => { e.preventDefault(); }, { passive: false });
});
window.addEventListener("drop", (e) => { e.preventDefault(); }, { passive: false });

(function wireNewCourseDz() {
  const dz = $("nz-dropzone"), input = $("nz-input"), folderInput = $("nz-folder");
  dz.addEventListener("click", (e) => {
    // Don't open the picker when a drag just dropped here.
    if (dz.classList.contains("over")) { dz.classList.remove("over"); return; }
    input.click();
  });
  dz.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  ["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("over"); }));
  dz.addEventListener("dragleave", (e) => { e.preventDefault(); dz.classList.remove("over"); });
  dz.addEventListener("drop", async (e) => {
    e.preventDefault();
    dz.classList.remove("over");
    const files = await filesFromDrop(e);
    if (files.length) addNewFiles(files);
  });
  input.addEventListener("change", () => { if (input.files.length) addNewFiles([...input.files]); input.value = ""; });
  if (folderInput) folderInput.addEventListener("change", () => { if (folderInput.files.length) addNewFiles([...folderInput.files]); folderInput.value = ""; });
  const btn = $("nz-choose-folder");
  if (btn) btn.addEventListener("click", (e) => { e.preventDefault(); folderInput && folderInput.click(); });
})();

/* ── dedicated slots: LAP + lecturer photo ── */
(function wireSlots() {
  const lapInput = $("nz-lap"), lapStatus = $("nz-lap-status");
  const photoInput = $("nz-photo"), photoStatus = $("nz-photo-status");
  const LAP_DEFAULT = "Not set — pick the LAP so it's guaranteed in the package";
  const PHOTO_DEFAULT = "Not set — template placeholder will be used";

  if (lapInput) lapInput.addEventListener("change", () => {
    const f = lapInput.files[0];
    state.lapFile = f || null;
    if (f) { lapStatus.textContent = f.name + "  (" + fmtBytes(f.size) + ")"; lapStatus.classList.add("set"); }
    else { lapStatus.textContent = LAP_DEFAULT; lapStatus.classList.remove("set"); }
  });
  if (lapStatus && $("nz-lap-clear")) $("nz-lap-clear").addEventListener("click", () => {
    lapInput.value = ""; state.lapFile = null;
    lapStatus.textContent = LAP_DEFAULT; lapStatus.classList.remove("set");
  });

  if (photoInput) photoInput.addEventListener("change", () => {
    const f = photoInput.files[0];
    state.photoFile = f || null;
    if (f) { photoStatus.textContent = f.name + "  (" + fmtBytes(f.size) + ")"; photoStatus.classList.add("set"); }
    else { photoStatus.textContent = PHOTO_DEFAULT; photoStatus.classList.remove("set"); }
  });
  if (photoStatus && $("nz-photo-clear")) $("nz-photo-clear").addEventListener("click", () => {
    photoInput.value = ""; state.photoFile = null;
    photoStatus.textContent = PHOTO_DEFAULT; photoStatus.classList.remove("set");
  });
})();

wireDropzone("aj-dropzone", "aj-input", (files) => {
  const f = files.find((x) => x.name.toLowerCase().endsWith(".md")) || files[0];
  if (!f) return;
  if (!f.name.toLowerCase().endsWith(".md")) { showErr("aj-error", "Please choose a .md file (previously generated output)."); return; }
  f.text().then((text) => {
    state.md = { name: f.name, text };
    $("aj-error").hidden = true;
    updateAjFileinfo();
    loadAjPages();
  });
});

wireDropzone("aj-src-dropzone", "aj-src-input", (files) => {
  for (const f of files) state.srcFiles.push({ name: f.name, file: f });
  renderFiles($("aj-src-files"), state.srcFiles, (i) => { state.srcFiles.splice(i, 1); renderFiles($("aj-src-files"), state.srcFiles); });
});

function showErr(id, msg) { const el = $(id); el.textContent = msg; el.hidden = false; }
function hideErr(id) { $(id).hidden = true; }
function setStatus(id, msg) { $(id).textContent = msg || ""; }

/* ────────────────────────── NEW COURSE ────────────────────────── */

$("nz-go").addEventListener("click", async () => {
  hideErr("nz-error");
  if (!state.files.length && !state.lapFile) { showErr("nz-error", "Add at least one source document (pdf/docx/pptx) or set the LAP."); return; }
  if (!state.lapFile) { showErr("nz-error", "The Learning & Assessment Plan (LAP) is required — set it in the LAP slot above (or include it in the source documents)."); return; }
  const fd = new FormData();
  for (const f of state.files) fd.append("materials", f.file, f.name);
  if (state.lapFile) fd.append("lap_file", state.lapFile, state.lapFile.name);
  if (state.photoFile) fd.append("staff_photo", state.photoFile, state.photoFile.name);
  const context = $("nz-context") ? $("nz-context").value.trim() : "";
  if (context) fd.append("course_context", context);

  setStatus("nz-status", "starting…");
  $("nz-go").disabled = true;
  let job;
  try {
    job = await api("/api/v1/process", { method: "POST", body: fd });
  } catch (e) {
    $("nz-go").disabled = false;
    setStatus("nz-status", "");
    showErr("nz-error", e.message);
    return;
  }
  $("nz-result").hidden = false;
  $("nz-success").hidden = true;
  $("nz-deploy").hidden = true;
  $("nz-jobbox").hidden = false;
  setPill("nz-jobpill", "running");
  $("nz-jobmeta").textContent = `job ${job.job_id} · ${state.files.length} file(s) · ${fmtBytes(state.files.reduce((a, f) => a + f.file.size, 0))}`;
  pollJob(`/api/v1/process/${job.job_id}`, {
    onTick: (d) => {
      setPill("nz-jobpill", d.status);
      if (d.logs && d.logs.length) { const lb = $("nz-logbox"); lb.hidden = false; lb.textContent = d.logs.join("\n"); }
    },
    onDone: async (d) => {
      $("nz-go").disabled = false;
      setStatus("nz-status", "done");
      await finishNewJob(job.job_id, d);
    },
    onFail: (d) => {
      $("nz-go").disabled = false;
      setStatus("nz-status", "failed");
      showErr("nz-error", (d && d.logs && d.logs.slice(-3).join(" ")) || "processing failed — see logs.");
    },
  });
});

function setPill(id, status) {
  const el = $(id);
  el.textContent = status;
  el.className = "jobpill " + (status === "succeeded" ? "ok" : status === "failed" ? "bad" : "");
}

async function finishNewJob(jobId, d) {
  $("nz-jobbox").hidden = true;
  $("nz-success").hidden = false;
  const files = d.detail?.files || [];
  state.lastPkg = { jobId, course: d.detail?.course || "", files };
  $("nz-jobmeta").textContent = `course: ${d.detail?.course || "—"} · ${files.length} file(s)`;
  const ul = $("nz-pkgfiles");
  ul.innerHTML = "";
  files.forEach((name) => {
    const li = document.createElement("li");
    li.innerHTML = `<span class="fname">${esc(name)}</span><a class="btn tiny" href="/api/v1/process/${jobId}/files/${encodeURIComponent(name)}" target="_blank" rel="noopener">open</a>`;
    ul.appendChild(li);
  });
  $("nz-download").href = `/api/v1/process/${jobId}/package`;
  // grab the package bytes once (for deploy + file loading)
  try {
    const res = await fetch(`/api/v1/process/${jobId}/package`);
    state.pkgBytes = await res.arrayBuffer();
  } catch { state.pkgBytes = null; }
  // preview the first md
  const mdName = files.find((f) => f.endsWith(".md"));
  if (mdName) {
    try {
      const text = await api(`/api/v1/process/${jobId}/files/${encodeURIComponent(mdName)}`);
      $("nz-preview").innerHTML = md2html(stripModule(text));
      $("nz-preview-link").hidden = false;
      $("nz-preview-link").onclick = (e) => { e.preventDefault(); $("nz-preview").scrollIntoView({ behavior: "smooth", block: "center" }); };
    } catch { /* preview is best-effort */ }
  }
  $("nz-deploy").hidden = false;
  updateAjFromPkg();
}

function stripModule(text) {
  // show the first page body for the preview (drop module header)
  return text.replace(/<!-- CANVAS_MODULE_START -->[\s\S]*?<!-- CANVAS_MODULE_END -->\s*/, "");
}

/* ────────────────────────── RE-RUN + COMPARE ────────────────────────── */

$("nr-go").addEventListener("click", async () => {
  hideErr("nr-error");
  if (!state.lastPkg) { showErr("nr-error", "No job to re-run — process a course first."); return; }
  const ctx = $("nr-context").value.trim();
  const prevJobId = state.lastPkg.jobId;
  $("nr-go").disabled = true;
  setStatus("nr-status", "re-running…");
  try {
    const res = await api("/api/v1/process/re-run", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ job_id: prevJobId, context: ctx }),
    });
    pollJob(`/api/v1/process/${res.job_id}`, {
      onTick: (d) => { setStatus("nr-status", d.status + "…"); },
      onDone: async (d) => {
        $("nr-go").disabled = false;
        setStatus("nr-status", "done — showing changes…");
        state.prevJobId = prevJobId;
        await finishNewJob(res.job_id, d);
        $("nr-compare").hidden = false;
        showCompare(res.job_id, prevJobId);
      },
      onFail: (d) => {
        $("nr-go").disabled = false;
        setStatus("nr-status", "failed");
        showErr("nr-error", (d?.logs || []).slice(-3).join(" ") || "re-run failed — see logs.");
      },
    });
  } catch (e) {
    $("nr-go").disabled = false;
    setStatus("nr-status", "");
    showErr("nr-error", e.message);
  }
});

$("nr-compare").addEventListener("click", () => {
  if (!state.lastPkg || !state.prevJobId) return;
  showCompare(state.lastPkg.jobId, state.prevJobId);
});

async function showCompare(newJobId, prevJobId) {
  $("nr-compare-result").hidden = false;
  $("nr-diff").innerHTML = '<div class="unchanged">loading diff…</div>';
  try {
    const d = await api(`/api/v1/process/${newJobId}/diff?with_id=${prevJobId}`);
    renderDiff(d);
  } catch (e) {
    $("nr-diff").innerHTML = `<div class="unchanged">${esc(e.message)}</div>`;
  }
}

function renderDiff(d) {
  const el = $("nr-diff");
  el.innerHTML = "";
  if (!d.files.some((f) => f.changed)) {
    el.innerHTML = '<div class="unchanged">No changes — the re-run produced identical output.</div>';
    return;
  }
  for (const f of d.files) {
    if (!f.changed) {
      const div = document.createElement("div");
      div.className = "unchanged";
      div.textContent = f.file + " — unchanged";
      el.appendChild(div);
      continue;
    }
    const header = document.createElement("div");
    header.className = "dfile";
    header.innerHTML = `${esc(f.file)} <span class="stat">+${f.added} / −${f.removed}</span>`;
    el.appendChild(header);
    const pre = document.createElement("pre");
    for (const line of (f.diff || [])) {
      const span = document.createElement("div");
      let cls = "ctx";
      if (line.startsWith("+")) cls = "add";
      else if (line.startsWith("-")) cls = "del";
      else if (line.startsWith("@@")) cls = "hunk";
      span.className = cls;
      span.textContent = line;
      pre.appendChild(span);
    }
    el.appendChild(pre);
  }
}

/* ── deploy to canvas ── */

$("dz-go").addEventListener("click", async () => {
  hideErr("dz-error");
  const courseId = $("dz-courseid").value.trim();
  const token = $("dz-token").value.trim();
  if (!courseId) { showErr("dz-error", "Canvas course ID is required."); return; }
  if (!token) { showErr("dz-error", "A Canvas API token is required."); return; }
  if (!state.lastPkg) { showErr("dz-error", "No package to send — process a course first."); return; }
  const blob = state.pkgBytes ? new Blob([state.pkgBytes]) : await (await fetch(`/api/v1/process/${state.lastPkg.jobId}/package`)).blob();
  const fd = new FormData();
  fd.append("package", blob, "course-package.zip");
  fd.append("course_id", courseId);
  if ($("dz-url").value.trim()) fd.append("canvas_url", $("dz-url").value.trim());
  if ($("dz-folder").value.trim()) fd.append("media_folder", $("dz-folder").value.trim());

  $("dz-go").disabled = true;
  setStatus("dz-status", "starting…");
  let job;
  try {
    job = await api("/api/v1/deploy", { method: "POST", body: fd, headers: { "X-Canvas-Token": token } });
  } catch (e) {
    $("dz-go").disabled = false; setStatus("dz-status", "");
    showErr("dz-error", e.message);
    return;
  }
  $("dz-token").value = ""; // never hold the token longer than the call
  pollJob(`/api/v1/deploy/${job.jobId || job.job_id}`, {
    onTick: (d) => {
      setStatus("dz-status", d.status);
      if (d.logs && d.logs.length) { const lb = $("dz-logbox"); lb.hidden = false; lb.textContent = d.logs.slice(-40).join("\n"); }
    },
    onDone: () => { $("dz-go").disabled = false; setStatus("dz-status", "imported ✓ (check your LMS for final state)"); },
    onFail: (d) => { $("dz-go").disabled = false; setStatus("dz-status", "import failed"); showErr("dz-error", (d?.logs || []).slice(-5).join(" ") || "see logs"); },
  });
});

/* ────────────────────────── ADJUST ────────────────────────── */

function updateAjFileinfo() {
  if (!state.md) return;
  const el = $("aj-fileinfo");
  el.hidden = false;
  el.textContent = `file: ${state.md.name} · ${(state.md.text.length / 1024).toFixed(1)} KB`;
}

async function loadAjPages() {
  if (!state.md) return;
  try {
    const fd = new FormData();
    fd.append("markdown", new File([state.md.text], state.md.name, { type: "text/markdown" }));
    const info = await api("/api/v1/refine/preview", { method: "POST", body: fd });
    $("aj-page-field").hidden = false;
    const sel = $("aj-page");
    sel.innerHTML = "";
    info.pages.forEach((p) => {
      const opt = document.createElement("option");
      opt.value = p.title;
      opt.textContent = `#${p.order}  ${p.title}  [${p.type}]`;
      sel.appendChild(opt);
    });
    $("aj-fileinfo").hidden = false;
    $("aj-fileinfo").textContent = `module: ${info.module?.title || "—"} (${info.pages.length} pages)`;
    hideErr("aj-error");
  } catch (e) { showErr("aj-error", e.message); }
}

function updateAjFromPkg() {
  const row = $("aj-frompkg-row");
  if (!state.lastPkg) { row.hidden = true; return; }
  row.hidden = false;
  const sel = $("aj-frompkg");
  sel.innerHTML = "";
  state.lastPkg.files.filter((f) => f.endsWith(".md")).forEach((f) => {
    const opt = document.createElement("option");
    opt.value = f; opt.textContent = f;
    sel.appendChild(opt);
  });
}

$("aj-frompkg-go").addEventListener("click", async () => {
  const name = $("aj-frompkg").value;
  if (!name || !state.lastPkg) return;
  try {
    const text = await api(`/api/v1/process/${state.lastPkg.jobId}/files/${encodeURIComponent(name)}`);
    state.md = { name, text };
    $("aj-error").hidden = true;
    updateAjFileinfo();
    loadAjPages();
  } catch (e) { showErr("aj-error", e.message); }
});

$("aj-go").addEventListener("click", async () => {
  hideErr("aj-error");
  if (!state.md) { showErr("aj-error", "Load a generated .md file first."); return; }
  const page = $("aj-page").value;
  const instruction = $("aj-instruction").value.trim();
  if (!page) { showErr("aj-error", "Choose the page to adjust."); return; }
  if (!instruction) { showErr("aj-error", "Describe the adjustment."); return; }

  const fd = new FormData();
  fd.append("markdown", new File([state.md.text], state.md.name, { type: "text/markdown" }));
  fd.append("page", page);
  fd.append("instruction", instruction);
  for (const f of state.srcFiles) fd.append("source_docs", f.file, f.name);

  $("aj-go").disabled = true;
  setStatus("aj-status", "starting…");
  $("aj-result").hidden = false;
  $("aj-jobbox").hidden = false;
  $("aj-success").hidden = true;
  setPill("aj-jobpill", "running");
  let job;
  try {
    job = await api("/api/v1/refine", { method: "POST", body: fd });
  } catch (e) {
    $("aj-go").disabled = false; setStatus("aj-status", "");
    showErr("aj-error", e.message);
    return;
  }
  const jobId = job.job_id;
  pollJob(`/api/v1/refine/${jobId}`, {
    onTick: (d) => {
      setPill("aj-jobpill", d.status);
      if (d.logs && d.logs.length) { const lb = $("aj-logbox"); lb.hidden = false; lb.textContent = d.logs.join("\n"); }
    },
    onDone: async () => {
      $("aj-go").disabled = false;
      setStatus("aj-status", "done");
      $("aj-jobbox").hidden = true;
      $("aj-success").hidden = false;
      const text = await api(`/api/v1/refine/${jobId}/result`);
      const bodyEl = $("aj-preview");
      bodyEl.innerHTML = md2html(stripModule(text));
      const a = $("aj-download");
      a.href = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
      a.download = "refined-" + state.md.name;
      const issues = [];
      try {
        const d = await api(`/api/v1/refine/${jobId}`);
        const rep = d.detail?.refine_report;
        if (rep) {
          if (rep.file_errors && rep.file_errors.length) rep.file_errors.forEach((i) => issues.push(`[${i.rule}] ${i.message}`));
          if (rep.retries > 0) issues.push(`${rep.retries} validation retry(ies) were needed`);
        }
      } catch { /* best effort */ }
      const isEl = $("aj-issues");
      if (issues.length) { isEl.innerHTML = issues.map(esc).join("<br>"); isEl.hidden = false; }
      else isEl.hidden = true;
    },
    onFail: (d) => {
      $("aj-go").disabled = false;
      setStatus("aj-status", "failed");
      showErr("aj-error", (d?.logs || []).slice(-3).join(" ") || "refinement failed — see logs.");
    },
  });
});

/* ────────────────────────── USAGE ────────────────────────── */

async function loadUsage() {
  const action = $("u-action").value;
  try {
    const q = new URLSearchParams({ limit: "200" });
    if (action) q.set("action", action);
    const d = await api(`/api/v1/audit?${q}`);
    const tb = $("u-body");
    tb.innerHTML = "";
    d.runs.forEach((r) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `<td>${fmtTs(r.ts)}</td><td>${esc(r.user)}</td><td>${esc(r.action)}</td><td>${esc(r.course || (r.files || []).join(", "))}</td><td>${esc(r.status)}</td><td>${fmtMs(r.duration_ms)}</td>`;
      tb.appendChild(tr);
    });
    if (!d.runs.length) tb.innerHTML = `<tr><td colspan="6" class="muted">no runs recorded yet</td></tr>`;
    const c = await api("/api/v1/audit/courses");
    const cb = $("u-cbody");
    cb.innerHTML = "";
    c.courses.forEach((row) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `<td>${esc(row.course)}</td><td>${row.runs}</td><td>${row.succeeded}</td><td>${row.failed}</td><td>${fmtTs(row.last_used)}</td>`;
      cb.appendChild(tr);
    });
    if (!c.courses.length) cb.innerHTML = `<tr><td colspan="5" class="muted">no courses yet</td></tr>`;
  } catch (e) {
    $("u-body").innerHTML = `<tr><td colspan="6" class="muted">${esc(e.message)}</td></tr>`;
  }
}

$("u-refresh").addEventListener("click", loadUsage);
$("u-action").addEventListener("change", loadUsage);

/* ── Job archive (analysis) ── */
async function loadArchive() {
  const tb = $("ar-body");
  const box = $("ar-detail");
  if (box) box.style.display = "none";
  tb.innerHTML = `<tr><td colspan="9" class="muted">Loading runs…</td></tr>`;
  try {
    const r = await fetch("/api/v1/jobs", { headers: authHeaders() });
    const j = await r.json();
    const jobs = j.jobs || [];
    state.isAdmin = !!j.is_admin;
    $("ar-count").textContent = jobs.length ? jobs.length + " run(s) on server" : "";
    if (!jobs.length) {
      tb.innerHTML = `<tr><td colspan="9" class="muted">No runs archived yet. Runs appear here automatically after processing.</td></tr>`;
      return;
    }
    tb.innerHTML = jobs.map((x) => {
      const transferBtn = state.isAdmin
        ? `<button class="btn small" onclick="event.stopPropagation(); transferJob('${esc(x.id)}')">↪</button>`
        : "";
      return `<tr style="cursor:pointer" onclick="showArchiveDetail('${esc(x.id)}')">
      <td class="mono">${esc(x.id)}</td>
      <td>${esc(x.course || "—")}</td>
      <td><span class="pill ${x.status === "succeeded" ? "ok" : "warn"}">${esc(x.status || "?")}</span></td>
      <td>${esc(x.owner || x.user || "—")}</td>
      <td>${esc((x.generated_at || "").slice(0, 16).replace("T", " "))}</td>
      <td>${x.materials.length}</td>
      <td>${x.output.length}</td>
      <td>${x.llm_calls}</td>
      <td><a href="/api/v1/jobs/${encodeURIComponent(x.id)}/archive" class="btn small" onclick="event.stopPropagation()">↓ download</a> ${transferBtn}</td>
    </tr>`;
    }).join("");
  } catch (e) {
    tb.innerHTML = `<tr><td colspan="9" class="muted">${esc(e.message)}</td></tr>`;
  }
}

async function transferJob(id) {
  const to = prompt("Transfer this job to which TAFE email? (e.g. name@nmtafe.wa.edu.au)");
  if (!to) return;
  const note = prompt("Optional note for the audit log (reason for transfer):") || "";
  try {
    const r = await fetch(`/api/v1/jobs/${encodeURIComponent(id)}/transfer`, {
      method: "POST",
      headers: { ...authHeaders(), "Content-Type": "application/json" },
      body: JSON.stringify({ to: to.trim(), note: note.trim() }),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "transfer failed");
    alert(`Transferred ${d.transferred_from || "job"} → ${d.transferred_to}\n(disk: ${d.updated_disk}, blob: ${d.updated_blob})`);
    loadArchive();
  } catch (e) {
    alert("Transfer failed: " + e.message);
  }
}

async function showArchiveDetail(id) {
  const box = $("ar-detail");
  if (!box) return;
  box.style.display = "block";
  box.innerHTML = `<h3>Run ${esc(id)}</h3><p class="hint">Loading…</p>`;
  try {
    const r = await fetch("/api/v1/jobs/" + encodeURIComponent(id), { headers: authHeaders() });
    const d = await r.json();
    const m = d.meta || {};
    const fileLink = (f) => `<li><a href="/api/v1/jobs/${encodeURIComponent(id)}/file/${encodeURIComponent(f.path)}">${esc(f.path)}</a> <span class="muted">(${f.size} B)</span></li>`;
    box.innerHTML = `
      <h3>Run ${esc(id)}</h3>
      <p><strong>Course:</strong> ${esc(m.course || "—")} · <strong>Status:</strong> ${esc(m.status || "?")}
         · <strong>Model:</strong> ${esc(m.model || "—")} · <strong>User:</strong> ${esc(m.user || "—")}</p>
      ${m.issues?.length ? `<p><strong>Issues:</strong> ${esc(m.issues.join("; "))}</p>` : ""}
      <p><strong>Duration:</strong> ${esc(m.created)} → ${esc(m.generated_at)}
         <span class="muted">${m.log_tail?.length ? "· " + esc(m.log_tail[m.log_tail.length - 1]) : ""}</span></p>
      <div class="grid2" style="gap:16px;">
        <div>
          <h4>Uploaded inputs</h4>
          <ul>${(d.materials || []).map(fileLink).join("") || "<li class='muted'>none</li>"}</ul>
          <h4>Generated pages</h4>
          <ul>${(d.output || []).map(fileLink).join("") || "<li class='muted'>none</li>"}</ul>
        </div>
        <div>
          <h4>LLM calls (${(d.llm || []).filter(f=>f.path.endsWith("calls.jsonl")).length})</h4>
          <ul>${(d.llm || []).map(fileLink).join("") || "<li class='muted'>none</li>"}</ul>
          <p><a class="btn" href="/api/v1/jobs/${encodeURIComponent(id)}/llm">View LLM conversation (JSON)</a></p>
          <p><a class="btn" href="/api/v1/jobs/${encodeURIComponent(id)}/archive">↓ Download full archive (.zip)</a></p>
        </div>
      </div>`;
  } catch (e) {
    box.innerHTML = `<h3>Run ${esc(id)}</h3><p class="muted">${esc(e.message)}</p>`;
  }
}

if ($("ar-refresh")) $("ar-refresh").addEventListener("click", loadArchive);

/* ────────────────────── people (admin) ────────────────────── */

async function loadPeople() {
  const body = $("people-body");
  body.innerHTML = '<tr><td colspan="3" class="hint">loading…</td></tr>';
  let d;
  try {
    d = await api("/api/v1/admin/recipients");
  } catch (e) {
    body.innerHTML = `<tr><td colspan="3" class="muted">${esc(e.message)}</td></tr>`;
    return;
  }
  const recs = d.recipients || [];
  if (!recs.length) {
    body.innerHTML = '<tr><td colspan="3" class="hint">no one added yet — add a person on the left</td></tr>';
    return;
  }
  const adminEmail = (d.admin || "").toLowerCase();
  body.innerHTML = recs
    .map((r) => {
      const status = r.email.toLowerCase() === adminEmail
        ? '<span class="badge ok">you (admin)</span>'
        : '<span class="badge ok">can sign in</span>';
      return `<tr>
        <td>${esc(r.email)}</td>
        <td>${status}</td>
        <td><button class="btn tiny" data-remove="${esc(r.email)}">Block</button></td>
      </tr>`;
    })
    .join("");
  body.querySelectorAll("[data-remove]").forEach((b) =>
    b.addEventListener("click", () => removePerson(b.dataset.remove))
  );
}

async function addPerson() {
  const email = $("add-email").value.trim();
  hideErr("add-error");
  $("add-msg").textContent = "";
  if (!email) { showErr("add-error", "enter a TAFE email"); return; }
  const btn = $("add-person-btn");
  btn.disabled = true;
  try {
    const r = await api("/api/v1/admin/recipients", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email }),
    });
    $("add-msg").textContent = r.message || "activation email sent";
    $("add-email").value = "";
    loadPeople();
  } catch (e) {
    showErr("add-error", e.message);
  } finally {
    btn.disabled = false;
  }
}

async function removePerson(email) {
  if (!confirm(`Block ${email}? They will no longer be able to sign in.`)) return;
  try {
    await api("/api/v1/admin/recipients/" + encodeURIComponent(email), { method: "DELETE" });
    loadPeople();
  } catch (e) {
    showErr("add-error", e.message);
  }
}

$("add-person-form").addEventListener("submit", (e) => { e.preventDefault(); addPerson(); });
$("refresh-people").addEventListener("click", loadPeople);

/* ──────────────────────── Canvas download ──────────────────────── */

$("cv-go").addEventListener("click", async () => {
  const courseId = $("cv-course-id").value.trim();
  if (!courseId) { showErr("cv-error", "Enter a Canvas course ID."); return; }
  hideErr("cv-error");
  $("cv-go").disabled = true;
  setStatus("cv-status", "downloading from Canvas…");
  $("cv-result").hidden = true;

  try {
    const r = await api("/api/v1/canvas/download", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        course_id: courseId,
        canvas_url: $("cv-url").value.trim() || "https://learn.tafe.wa.edu.au",
        access_token: $("cv-token").value.trim(),
        context: $("cv-context").value.trim(),
      }),
    });
    const jobId = r.job_id;
    setStatus("cv-status", "processing…");
    pollJob(`/api/v1/canvas/download/${jobId}`, {
      onTick: (d) => {
        setPill("cv-status", d.status);
        if (d.status === "succeeded") {
          renderCanvasResult(d);
        }
      },
      onError: (e) => {
        $("cv-go").disabled = false;
        setStatus("cv-status", "");
        showErr("cv-error", e.message || "download failed");
      },
    });
  } catch (e) {
    $("cv-go").disabled = false;
    setStatus("cv-status", "");
    showErr("cv-error", e.message);
  }
});

function renderCanvasResult(d) {
  $("cv-go").disabled = false;
  setStatus("cv-status", "");
  $("cv-result").hidden = false;
  $("cv-course-name").textContent = d.detail?.course_name || d.course_name || "Canvas course";
  const mods = d.detail?.modules ?? d.modules ?? 0;
  const pages = d.detail?.pages ?? d.pages ?? 0;
  $("cv-course-stats").textContent = `${mods} module(s), ${pages} page(s)`;

  // Render module list (clickable → loads into Adjust panel)
  const modList = $("cv-modules");
  modList.innerHTML = "";
  const mfiles = d.module_files || d.detail?.module_files || [];
  for (const m of mfiles) {
    const li = document.createElement("li");
    li.style.cursor = "pointer";
    li.innerHTML = `📄 <strong>${esc(m.filename)}</strong> <span class="hint">${m.pages} page(s)</span>`;
    li.title = "Click to load into the Adjust panel below";
    li.addEventListener("click", () => loadCanvasModule(m.filename, d));
    modList.appendChild(li);
  }

  // Recommendations
  const recs = d.recommendations || d.detail?.recommendations || "";
  $("cv-recommendations").innerHTML = recs ? `<p>${recs}</p>` : "<em class='hint'>No recommendations.</em>";
}

function loadCanvasModule(filename, cvResult) {
  const md = (cvResult.module_markdowns || cvResult.detail?.module_markdowns || {})[filename];
  if (!md) { showErr("aj-error", "Module markdown not found for " + filename); return; }
  state.md = { name: filename, text: md };
  $("aj-error").hidden = true;
  $("aj-result").hidden = true;
  updateAjFileinfo();
  loadAjPages();
  // Switch to the adjust tab if not already there
  document.querySelector('.tab[data-panel="adjust"]')?.click();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

/* ────────────────────────── boot ────────────────────────── */

loadUser();
