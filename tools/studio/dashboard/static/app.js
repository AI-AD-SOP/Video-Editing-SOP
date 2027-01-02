/* AI Ad Studio dashboard (Phase 11). Plain JavaScript, no external code.
   Every string from the studio (scripts, model output, feedback, file names) is inserted as TEXT, never as HTML. */
"use strict";

let SESSION = null;
const main = document.getElementById("main");

function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : String(v));
  }
  for (const k of kids.flat()) {
    if (k === null || k === undefined || k === false) continue;
    put(e, k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return e;
}
function put(parent, ...kids) { parent.append(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false)); return parent; }
function fill(parent, ...kids) { parent.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false)); return parent; }
const txt = (v) => (v === null || v === undefined ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));

function toast(msg, err) {
  const t = document.getElementById("toast");
  t.textContent = msg; t.className = "toast show" + (err ? " err" : "");
  clearTimeout(toast.h); toast.h = setTimeout(() => (t.className = "toast"), err ? 9000 : 4500);
}
function key() { return (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random()).replace(/[^A-Za-z0-9-]/g, ""); }

async function get(path) {
  const r = await fetch(path, { credentials: "same-origin" });
  const j = await r.json().catch(() => ({ error: "BAD_RESPONSE", message: "unreadable response" }));
  if (!r.ok) throw j;
  return j;
}
async function post(path, body) {
  const r = await fetch(path, { method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": SESSION.csrf },
    body: JSON.stringify({ action_key: key(), ...body }) });
  const j = await r.json().catch(() => ({ error: "BAD_RESPONSE", message: "unreadable response" }));
  if (!r.ok) throw j;
  if (j.outcome && j.outcome.startsWith("refused")) throw j;
  return j;
}
function fail(e) { toast((e && (e.message || e.error)) || String(e), true); }

/* ---------- status labels: never a green "pass" for something unverified ---------- */
function stateChip(s) {
  const map = { APPROVED: "st-ok", AWAITING_APPROVAL: "st-human", CHANGES_REQUESTED: "st-warn", FAILED: "st-bad",
    GENERATING: "st-info", REPAIRING: "st-info", QC_IN_PROGRESS: "st-info", GENERATED: "st-info", PLANNED: "st-unknown",
    NOT_STARTED: "st-unknown" };
  const words = { AWAITING_APPROVAL: "awaiting your review", CHANGES_REQUESTED: "changes requested",
    QC_IN_PROGRESS: "checks incomplete", GENERATED: "generated, not yet checked" };
  return el("span", { class: "chip " + (map[s] || "st-unknown") }, words[s] || String(s || "unknown").toLowerCase().replace(/_/g, " "));
}
function checkChip(status, method) {
  const m = { PASS: method === "ai_judgment" ? ["st-info", "AI judged OK (sampled frames)"] : method === "human" ? ["st-ok", "you confirmed"] : ["st-ok", "measured OK"],
    FAIL: ["st-bad", "problem"], UNVERIFIED: ["st-unknown", "not verified"], REQUIRES_HUMAN_INSPECTION: ["st-human", "needs your eyes/ears"],
    NOT_APPLICABLE: ["st-unknown", "not applicable"] };
  const [c, w] = m[status] || ["st-unknown", String(status)];
  return el("span", { class: "chip " + c }, w);
}
function taskChip(s) {
  const map = { completed: "st-ok", failed: "st-bad", blocked: "st-bad", uncertain: "st-warn", running: "st-info", queued: "st-info",
    waiting_for_controller: "st-human", waiting_for_owner: "st-human", cancelled: "st-unknown", cancel_requested: "st-warn" };
  const words = { waiting_for_controller: "waiting for Claude", waiting_for_owner: "waiting for you" };
  return el("span", { class: "chip " + (map[s] || "st-unknown") }, words[s] || s);
}
function defectChip(d) {
  return el("span", { class: "chip " + (d.verification === "confirmed" ? "st-bad" : "st-warn") },
    (d.verification === "confirmed" ? "confirmed " : "suspected ") + d.severity + (d.detection_method === "ai_judgment" ? " · AI opinion" : d.detection_method === "deterministic" ? " · measured" : d.detection_method === "transcription" ? " · transcript" : " · person"));
}

/* ---------- router ---------- */
const routes = {
  home: renderHome, projects: renderProjects, project: renderProject, plan: renderPlan, segment: renderSegment,
  final: renderFinal, queue: renderQueue, tasks: renderTasks, spending: renderSpending, models: renderModels,
  conversation: renderConversation, knowledge: renderKnowledge, settings: renderSettings,
};
async function route() {
  const [name, ...args] = (location.hash.replace(/^#\//, "") || "home").split("/").map(decodeURIComponent);
  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === name));
  fill(main, el("p", { class: "muted" }, "Loading…"));
  try { await (routes[name] || renderHome)(...args); } catch (e) { fill(main, el("div", { class: "card" }, el("h1", {}, "Something went wrong"), el("p", {}, txt(e.message || e.error || e)), el("button", { onclick: route }, "Retry"))); }
  main.focus();
}
window.addEventListener("hashchange", route);

/* ---------- Home ---------- */
async function renderHome() {
  const h = await get("/api/home");
  const top = el("div", { class: "grid" },
    el("div", { class: "card" }, el("h3", {}, "Official SOP"), h.sop_verified ? el("span", { class: "chip st-ok" }, "verified, unchanged") : el("span", { class: "chip st-bad" }, "NOT verified: paid work blocked")),
    el("div", { class: "card" }, el("h3", {}, "Revana video spending"), h.revana_budget.paid_generation_enabled ? el("span", { class: "chip st-warn" }, "enabled within your standing limits") : el("span", { class: "chip st-unknown" }, "off (limits are zero)"), el("p", { class: "small muted" }, h.revana_budget.note)),
    el("div", { class: "card" }, el("h3", {}, "GPT through your ChatGPT plan"), h.gpt.available ? el("span", { class: "chip st-ok" }, "connected") : el("span", { class: "chip st-unknown" }, "not available"), el("p", { class: "small muted" }, h.gpt.why)),
    el("div", { class: "card" }, el("h3", {}, "Claude"), el("p", { class: "small" }, h.controller_note)));
  const projs = h.projects.length ? h.projects.map((p) => el("div", { class: "card" },
    el("div", { class: "row" }, el("h3", {}, p.title || p.id), p.synthetic ? el("span", { class: "chip st-info" }, "synthetic") : null),
    el("p", { class: "small muted" }, p.id),
    el("div", {}, p.segments.map((s) => el("a", { href: `#/segment/${p.id}/${s.index}`, class: "chip" }, `SEG${String(s.index).padStart(2, "0")} v${s.version} · `, String(s.state).toLowerCase().replace(/_/g, " ")))),
    el("p", { class: "small" }, el("b", {}, "Next: "), txt(p.next ? `${p.next.actor || ""} — ${p.next.action}` : p.plan && p.plan.next)),
    (p.next && p.next.blockers && p.next.blockers.length) ? el("ul", { class: "small" }, p.next.blockers.map((b) => el("li", {}, b))) : null,
    el("div", { class: "row" }, el("a", { href: `#/project/${p.id}` }, el("button", {}, "Open project")), el("a", { href: `#/plan/${p.id}` }, el("button", {}, "Creative plan"))))) : [el("div", { class: "empty" }, "No projects yet. Go to Projects to create one.")];
  fill(main, el("h1", {}, "Home"), top,
    el("h2", {}, `Waiting for your review (${h.review_queue.length})`),
    h.review_queue.length ? el("div", {}, h.review_queue.map((r) => el("a", { href: `#/segment/${r.project}/${r.segment}`, class: "chip st-human" }, `${r.project} · SEG${String(r.segment).padStart(2, "0")} v${r.version}`))) : el("p", { class: "muted" }, "Nothing is waiting for you."),
    el("h2", {}, "Projects"), el("div", { class: "grid" }, projs),
    el("h2", {}, "Recent work"), taskTable(h.tasks));
}
function taskTable(ts) {
  if (!ts.length) return el("p", { class: "muted" }, "No tasks yet.");
  return el("table", {}, el("thead", {}, el("tr", {}, ["Task", "Project", "What", "Status", "Updated", ""].map((x) => el("th", {}, x)))),
    el("tbody", {}, ts.map((t) => el("tr", {}, el("td", {}, t.uid), el("td", {}, t.project || "—"), el("td", {}, t.description || t.kind),
      el("td", {}, taskChip(t.status), t.error ? el("div", { class: "small muted" }, t.error) : null), el("td", { class: "small" }, t.updated_at),
      el("td", {}, ["queued", "waiting_for_controller", "waiting_for_owner", "running"].includes(t.status) ? el("button", { class: "danger", onclick: () => cancelTask(t.uid) }, "Stop") : null)))));
}
async function cancelTask(uid) { try { const r = await post(`/api/tasks/${uid}/cancel`, {}); toast(`Task ${uid}: ${r.task}`); route(); } catch (e) { fail(e); } }

/* ---------- Projects & intake ---------- */
async function renderProjects() {
  const h = await get("/api/home");
  const form = el("form", { class: "card", onsubmit: async (ev) => { ev.preventDefault(); try { const r = await post("/api/projects", { project_id: id.value.trim(), title: title.value.trim(), brand: "everwell" }); toast(`Created ${r.project}`); location.hash = `#/project/${r.project}`; } catch (e) { fail(e); } } });
  const id = el("input", { placeholder: "project-id (e.g. everwell-morning-ritual)", required: true, pattern: "[a-z0-9][a-z0-9-]{2,48}", "aria-label": "Project id" });
  const title = el("input", { placeholder: "Title", required: true, "aria-label": "Title" });
  put(form, el("h3", {}, "New project"), el("div", { class: "row" }, id, title, el("button", { class: "primary", type: "submit", disabled: !SESSION.owner_actions }, "Create")));
  fill(main, el("h1", {}, "Projects"), form, el("div", { class: "grid" }, h.projects.map((p) => el("a", { href: `#/project/${p.id}`, class: "card" }, el("h3", {}, p.title || p.id), el("p", { class: "small muted" }, p.id)))));
}

async function renderProject(pid) {
  const p = await get(`/api/projects/${pid}`);
  const roles = [["script", "Original script (.txt/.md) — locked once added"], ["character_sheet", "Character sheet / reference"], ["product_packaging", "Approved product packaging image"], ["style_reference_video", "Style-only reference video (never copied)"], ["voice_reference", "Authorized voice reference"], ["environment_reference", "Environment reference"], ["other_reference", "Other reference"]];
  const roleSel = el("select", { "aria-label": "File role" }, roles.map(([v, l]) => el("option", { value: v }, l)));
  const file = el("input", { type: "file", "aria-label": "File" });
  const purpose = el("input", { placeholder: "What is this file? (optional)", "aria-label": "Purpose" });
  const up = el("button", { class: "primary", disabled: !SESSION.owner_actions, onclick: async () => {
    const f = file.files[0]; if (!f) return toast("Choose a file first", true);
    up.disabled = true;
    try {
      const r = await fetch(`/api/projects/${pid}/upload/${roleSel.value}`, { method: "POST", credentials: "same-origin",
        headers: { "X-CSRF-Token": SESSION.csrf, "X-Filename": f.name, "X-Action-Key": key(), "X-Purpose": purpose.value }, body: f });
      const j = await r.json(); if (!r.ok || (j.outcome || "").startsWith("refused")) throw j;
      toast(`Added ${j.registered}${j.note ? " — " + j.note : ""}`); route();
    } catch (e) { fail(e); } finally { up.disabled = false; }
  } }, "Add file");
  const assets = p.assets.length ? el("div", { class: "grid" }, p.assets.map((a) => assetCard(pid, a))) : el("div", { class: "empty" }, "No files yet.");
  fill(main, 
    el("h1", {}, p.title || p.id), el("p", { class: "muted small" }, `${p.id} · ${p.synthetic ? "synthetic" : "real"} · ${txt(p.settings && p.settings.aspect_ratio)} · ${txt(p.settings && p.settings.resolution)}`),
    el("div", { class: "row" }, el("a", { href: `#/plan/${pid}` }, el("button", {}, "Creative plan & mega context")), el("a", { href: `#/final/${pid}` }, el("button", {}, "Final review"))),
    p.missing.length ? el("div", { class: "card" }, el("h3", {}, "Still needed"), el("ul", {}, p.missing.map((m) => el("li", {}, m)))) : null,
    el("div", { class: "card" }, el("h3", {}, "Script"), p.script ? el("p", {}, `${p.script.lines} lines, locked (fingerprint ${p.script.sha256.slice(0, 12)}…)`, p.script.ambiguous.length ? el("div", { class: "chip st-warn" }, `ambiguous lines: ${p.script.ambiguous.join(", ")} — Claude will ask you`) : null) : el("p", { class: "muted" }, "No script yet.")),
    el("div", { class: "card" }, el("h3", {}, "Add a file (stays on this computer)"), el("div", { class: "row" }, roleSel, file, purpose, up)),
    el("h2", {}, "Reference files"), assets,
    el("h2", {}, "Segments"), p.segments.length ? el("div", {}, p.segments.map((s) => el("a", { href: `#/segment/${pid}/${s.index}`, class: "chip" }, `SEG${String(s.index).padStart(2, "0")} v${s.version} `, stateChip(s.state)))) : el("p", { class: "muted" }, "No segments yet."),
    el("h2", {}, "Work for this project"), taskTable(p.tasks));
}
function assetCard(pid, a) {
  let media = null;
  if (a.media && /\.(png|jpe?g|webp)$/i.test(a.file)) media = el("img", { src: a.media, alt: a.asset_id, class: "", style: null });
  else if (a.media && /\.(mp4|mov|webm)$/i.test(a.file)) media = el("video", { src: a.media, controls: true, preload: "metadata" });
  const box = el("div", { class: "card" }, el("h3", {}, a.asset_id), el("p", { class: "small muted" }, `${a.type}${a.role ? " · " + a.role : ""} · v${a.version} · ${a.file} · ${a.size_bytes ? (a.size_bytes / 1048576).toFixed(1) + " MB" : "?"}`),
    el("div", {}, el("span", { class: "chip " + (a.approval === "approved" ? "st-ok" : a.approval === "rejected" ? "st-bad" : "st-human") }, a.approval || "pending")),
    media ? el("div", { class: "vbox" }, media) : null, el("p", { class: "small" }, a.purpose || ""));
  if (a.type !== "script") {
    const notes = el("input", { placeholder: "Notes (optional)", "aria-label": "Notes" });
    put(box, el("div", { class: "row" }, notes,
      el("button", { class: "primary", disabled: !SESSION.owner_actions, onclick: () => decideAsset(pid, a, "approved", notes.value) }, "Approve this file"),
      el("button", { class: "danger", disabled: !SESSION.owner_actions, onclick: () => decideAsset(pid, a, "rejected", notes.value) }, "Reject")));
  }
  return box;
}
async function decideAsset(pid, a, decision, notes) {
  if (!confirm(`${decision === "approved" ? "Approve" : "Reject"} ${a.asset_id} (exact file ${a.sha256.slice(0, 12)}…)?`)) return;
  try { await post(`/api/projects/${pid}/assets/${a.asset_id}/decision`, { decision, notes, displayed_subject: decision === "approved" ? a.subject_approve : a.subject_reject }); toast(`${a.asset_id}: ${decision}`); route(); } catch (e) { fail(e); }
}

/* ---------- Creative plan ---------- */
async function renderPlan(pid) {
  const v = await get(`/api/projects/${pid}/plan`);
  const st = v.status;
  const blockers = st.readiness.blocking_for_approval;
  const fb = el("textarea", { placeholder: "Your feedback on the plan, in your own words (saved exactly as written)", "aria-label": "Plan feedback" });
  const approve = el("button", { class: "primary", disabled: !SESSION.owner_actions || !v.can_approve, onclick: async () => {
    if (!confirm(`Approve plan version ${st.plan_version} with the exact assets, script and settings shown?`)) return;
    try { await post(`/api/projects/${pid}/plan/decision`, { decision: "approved", displayed_subject: v.approval_subject }); toast("Plan approved"); route(); } catch (e) { fail(e); }
  } }, v.approved ? `Plan v${st.plan_version} is approved` : `Approve plan v${st.plan_version || "?"}`);
  const changes = el("button", { disabled: !SESSION.owner_actions, onclick: async () => {
    try { const r = await post(`/api/projects/${pid}/plan/decision`, { decision: "changes", feedback: fb.value }); toast(`Feedback saved (${r.feedback}); Claude task ${r.task}`); route(); } catch (e) { fail(e); }
  } }, "Request changes");
  fill(main, 
    el("h1", {}, `Creative plan — ${st.title || pid}`),
    el("div", { class: "card" }, el("div", { class: "row" }, el("b", {}, `Version ${txt(st.plan_version)}`), v.approved ? el("span", { class: "chip st-ok" }, "approved by you") : el("span", { class: "chip st-human" }, "not approved"), el("span", { class: "muted small" }, st.next_action)),
      blockers.length ? el("div", {}, el("h3", {}, "Must be fixed before you can approve"), el("ul", {}, blockers.map((b) => el("li", {}, b)))) : null,
      st.readiness.blocking_for_production.length ? el("details", {}, el("summary", {}, "Blocks production (not approval)"), el("ul", {}, st.readiness.blocking_for_production.map((b) => el("li", {}, b)))) : null,
      fb, el("div", { class: "row" }, approve, changes, el("button", { onclick: () => projTask(pid, "render_plan") }, "Re-render overview"), el("button", { onclick: () => projTask(pid, "validate_plan") }, "Re-check plan"))),
    el("h2", {}, "Script (exact, locked)"),
    el("table", {}, el("tbody", {}, v.script.map((l) => el("tr", {}, el("td", { class: "small muted" }, l.line_id), el("td", {}, l.speaker || l.kind), el("td", {}, l.text, l.is_cta ? el("span", { class: "chip" }, "CTA") : null, l.contains_claim ? el("span", { class: "chip st-warn" }, "claim") : null, l.ambiguity ? el("span", { class: "chip st-warn" }, "ambiguous") : null))))),
    el("h2", {}, "Segments and shots"),
    el("table", {}, el("thead", {}, el("tr", {}, ["Shot", "Seg", "≈ s", "Day", "Characters", "Camera", "Lines", "Product"].map((x) => el("th", {}, x)))),
      el("tbody", {}, v.shots.map((s) => el("tr", {}, el("td", {}, s.shot_id), el("td", {}, s.segment_id), el("td", {}, txt(s.seconds)), el("td", {}, txt(s.story_day)), el("td", {}, (s.characters || []).join(", ")), el("td", { class: "small" }, [s.camera.shot_size, s.camera.angle].filter(Boolean).join(" · ")), el("td", { class: "small" }, s.lines.map((l) => `${l.line_id} ${l.speaker || ""}`).join(", ")), el("td", {}, s.product ? "yes" : ""))))),
    el("h2", {}, "Transitions (continuity contracts)"),
    el("div", {}, v.contracts.map((c) => el("span", { class: "chip" }, `${c.contract_id} · ${c.classification} · ${c.story_time}`))),
    el("h2", {}, "Independent reviews"),
    el("table", {}, el("tbody", {}, v.reviews.map((r) => el("tr", {}, el("td", {}, `v${r.plan_version} pass ${r.review_pass}`), el("td", {}, r.reviewer_type), el("td", {}, el("span", { class: "chip " + (r.result === "pass" ? "st-ok" : "st-bad") }, r.result)))))),
    v.model_results.length ? el("details", {}, el("summary", {}, `GPT / Claude model results (${v.model_results.length})`), el("ul", {}, v.model_results.map((m) => el("li", { class: "small" }, `${m.created_at} ${m.role} · ${m.provider}:${m.model} · ${m.schema_valid ? "valid" : "invalid"}`)))) : null,
    el("details", { open: true }, el("summary", {}, "Owner overview"), el("pre", {}, v.overview || "Not rendered yet.")),
    el("details", {}, el("summary", {}, "Complete mega context"), el("pre", {}, v.mega_context || "Not rendered yet.")),
    v.diff_from_previous_seen_version ? el("details", {}, el("summary", {}, "Changes since the previous version you saw"), el("pre", {}, v.diff_from_previous_seen_version)) : null);
}
async function projTask(pid, kind) { try { const r = await post(`/api/projects/${pid}/tasks`, { kind }); toast(`${kind}: task ${r.task} (${r.status}${r.duplicate ? ", already queued" : ""})`); } catch (e) { fail(e); } }

/* ---------- Segment review (primary screen) ---------- */
async function renderSegment(pid, idx) {
  idx = Number(idx);
  const s = await get(`/api/projects/${pid}/segments/${idx}`);
  const cur = s.versions.find((x) => x.version === s.current_version);
  const video = el("video", { controls: true, preload: "metadata", src: cur ? cur.media : null, "aria-label": "Segment video" });
  const seek = (t) => { if (t !== null && t !== undefined) { video.currentTime = Number(t); video.play().catch(() => {}); } };
  const sum = s.summary;
  const nav = el("div", { class: "row" },
    idx > 1 ? el("a", { href: `#/segment/${pid}/${idx - 1}` }, el("button", {}, "◀ Previous segment")) : null,
    el("a", { href: `#/segment/${pid}/${idx + 1}` }, el("button", {}, "Next segment ▶")),
    el("a", { href: `#/project/${pid}` }, el("button", {}, "Project")));
  const versions = el("div", {}, s.versions.map((v) => el("a", { href: "#", class: "chip " + (v.version === s.current_version ? "st-info" : ""), onclick: (e) => { e.preventDefault(); video.src = v.media; } }, `v${v.version}${v.version === s.approved_version ? " (approved)" : ""}${v.edit ? " · repaired " + v.edit.interval.map((x) => x.toFixed(2)).join("–") + "s" : ""}`)));
  const defects = s.defects.filter((d) => d.status === "open");
  const blockers = defects.filter((d) => ["critical", "major"].includes(d.severity) && (d.verification === "confirmed" || d.mandatory));
  const minor = defects.filter((d) => !blockers.includes(d));
  const defectEl = (d) => el("div", { class: "defect " + d.severity, tabindex: 0, role: "button", onclick: () => seek(d.start_s), onkeydown: (e) => { if (e.key === "Enter") seek(d.start_s); } },
    el("div", { class: "row" }, defectChip(d), el("span", { class: "chip" }, d.category), d.start_s !== null ? el("span", { class: "small muted" }, `${Number(d.start_s).toFixed(2)}–${Number(d.end_s ?? d.start_s).toFixed(2)} s (click to play)`) : null),
    el("div", {}, d.description), el("div", { class: "small muted" }, d.uid));
  const qc = s.qc;
  const pkg = s.review_package;
  const right = el("div", {},
    el("h1", {}, `SEG${String(idx).padStart(2, "0")} — version ${txt(s.current_version)}`), el("div", { class: "row" }, stateChip(s.state), qc ? el("span", { class: "chip" }, `QC: ${qc.outcome.result.replace(/_/g, " ")}`) : el("span", { class: "chip st-unknown" }, "no QC yet")),
    nav, el("h3", {}, "Versions"), versions,
    el("h2", {}, "Script lines in this segment"),
    s.script_lines.length ? el("table", {}, el("tbody", {}, s.script_lines.map((l) => el("tr", {}, el("td", { class: "small muted" }, l.line_id), el("td", {}, l.speaker || ""), el("td", {}, l.text))))) : el("p", { class: "muted" }, "No dialogue in this segment."),
    sum ? dialoguePanel(sum.dialogue, seek) : el("p", { class: "muted" }, "Not inspected yet."),
    el("h2", {}, `Blocking problems (${blockers.length})`), blockers.length ? blockers.map(defectEl) : el("p", { class: "muted" }, "None open."),
    el("h2", {}, `Other notes (${minor.length})`), minor.length ? el("details", { open: minor.length < 5 }, el("summary", {}, "Suspected or minor — never repaired automatically"), minor.map(defectEl)) : el("p", { class: "muted" }, "None."),
    qc ? el("details", {}, el("summary", {}, "All quality checks"), el("table", {}, el("tbody", {}, qc.checks.map((c) => el("tr", {}, el("td", {}, c.category), el("td", {}, checkChip(c.status, c.method)), el("td", { class: "small" }, c.notes)))))) : null,
    s.frames.length ? el("details", {}, el("summary", {}, `Inspected frames (${s.frames.length}) — click to jump`), el("div", { class: "frames" }, s.frames.map((f) => el("figure", {}, el("img", { src: f.url, alt: `frame ${f.id} at ${f.t}s`, loading: "lazy", onclick: () => seek(f.t) }), el("figcaption", {}, `${f.t}s`))))) : null,
    sum ? el("details", {}, el("summary", {}, "Technical measurements"), el("table", {}, el("tbody", {}, sum.technical.concat(sum.audio).filter((f) => f.status !== "pass" || true).map((f) => el("tr", {}, el("td", {}, f.check), el("td", {}, el("span", { class: "chip " + ({ pass: "st-ok", confirmed_defect: "st-bad", suspicious: "st-warn", info: "st-unknown", requires_human: "st-human" }[f.status] || "") }, f.status === "pass" ? "measured OK" : f.status.replace(/_/g, " "))), el("td", { class: "small" }, txt(f.measured)))))), el("p", { class: "small muted" }, txt(sum.coverage && sum.coverage.statement))) : null,
    el("details", {}, el("summary", {}, "Shots planned for this segment"), el("ul", {}, s.shots.map((sh) => el("li", {}, `${sh.shot_id} ≈${txt(sh.seconds)}s · ${(sh.actions || []).join("; ")}`)))),
    s.transition ? el("details", {}, el("summary", {}, "Cut from the previous approved segment"), el("div", { class: "vbox" }, el("video", { controls: true, preload: "metadata", src: s.transition.media })), el("p", { class: "small" }, s.transition.expectations)) : null,
    observationPanel(pid, idx, s),
    repairsPanel(pid, idx, s),
    reviewPanel(pid, idx, s, pkg),
    el("h2", {}, "Run checks"), el("div", { class: "row" }, ["inspect_segment", "run_qc", "inspect_transition", "visual_review"].map((k) => el("button", { disabled: !SESSION.owner_actions, onclick: () => segTask(pid, idx, k) }, { inspect_segment: "Inspect again", run_qc: "Rebuild QC report", inspect_transition: "Build transition preview", visual_review: "Ask Claude for the visual review" }[k]))),
    el("p", { class: "small muted" }, "Inspection, QC and previews run here on this computer. The independent visual review of sampled frames (characters, wardrobe, realism…) is done by Claude: it waits in the work queue until a Claude session picks it up."));
  fill(main, el("div", { class: "review" }, el("div", { class: "player" }, el("div", { class: "vbox" }, cur ? video : el("p", { class: "muted" }, "No footage yet")), el("p", { class: "small muted" }, cur ? `fingerprint ${cur.sha256.slice(0, 16)}…` : "")), right));
}
function dialoguePanel(d, seek) {
  if (!d) return null;
  const words = { match: ["st-ok", "every scripted word heard (high confidence)"], match_low_confidence: ["st-human", "matches, some words low confidence — listen"], differences_suspected: ["st-warn", "possible differences — please listen"], mismatch_confirmed: ["st-bad", "confirmed difference from the script"], unverified: ["st-unknown", "no transcript"], no_dialogue_confirmed_by_transcript: ["st-ok", "no speech heard (as planned)"] };
  const [c, w] = words[d.overall] || ["st-unknown", d.overall];
  return el("div", { class: "card" }, el("div", { class: "row" }, el("b", {}, "Dialogue check "), el("span", { class: "chip " + c }, w)),
    (d.differences || []).length ? el("ul", {}, d.differences.map((x) => el("li", { class: "small", onclick: () => seek(x.start) }, `${x.type}: expected “${x.expected || "—"}”, heard “${x.heard || "—"}” · ${x.confidence} confidence · ${x.status}`))) : null,
    el("p", { class: "small muted" }, "Internal transcript for review only — never shown as captions."));
}
async function segTask(pid, idx, kind, extra) { try { const r = await post(`/api/projects/${pid}/segments/${idx}/tasks`, { kind, ...(extra || {}) }); toast(`Task ${r.task}: ${r.status}${r.executor === "controller" ? " (Claude picks this up)" : " — running on this computer…"}${r.duplicate ? " — already queued" : ""}`); if (r.executor === "worker") followTask(r.task); } catch (e) { fail(e); } }
async function followTask(uid, tries) {
  tries = tries || 0;
  const t = (await get("/api/tasks")).tasks.find((x) => x.uid === uid);
  if (t && ["completed", "failed", "blocked", "uncertain", "cancelled"].includes(t.status)) {
    toast(`Task ${uid} ${t.status}${t.error ? ": " + t.error : ""}`, t.status !== "completed"); return route();
  }
  if (tries < 150) setTimeout(() => followTask(uid, tries + 1), 2000);
}

function observationPanel(pid, idx, s) {
  const o = s.observation;
  if (!o || o.accepted || !o.recorded) return o && !o.accepted && s.approved_version ? el("div", { class: "card" }, el("h3", {}, "How this segment ends"), el("p", { class: "small muted" }, "Claude records the observed ending after approval (needed before the next segment).")) : null;
  const btn = el("button", { class: "primary", disabled: !SESSION.owner_actions, onclick: async () => { try { const r = await post(`/api/projects/${pid}/segments/${idx}/accept-observation`, { displayed_subject: o.subject }); toast(`Ending accepted. Next: ${r.next.detail}`); route(); } catch (e) { fail(e); } } }, "Accept this ending");
  return el("div", { class: "card" }, el("h3", {}, `Recorded ending (${o.uid}) — needs your acceptance`), el("p", { class: "small muted" }, "The next segment starts from what was actually observed. Check it against the end of the video."),
    el("pre", {}, JSON.stringify(o.record.values || o.record, null, 1).slice(0, 3000)), o.assessment && o.assessment.adjustments && o.assessment.adjustments.length ? el("p", { class: "small" }, `Adjustments for the next segment: ${o.assessment.adjustments.length}`) : null, btn);
}
function repairsPanel(pid, idx, s) {
  const box = el("div", {}, el("h2", {}, "Repairs"));
  if (!s.repairs.length) put(box, el("p", { class: "muted" }, "No repair plans. Claude plans repairs from confirmed problems or your feedback."), el("button", { disabled: !SESSION.owner_actions, onclick: () => segTask(pid, idx, "plan_repairs") }, "Plan repairs for open problems"));
  for (const r of s.repairs) {
    const local = r.level <= 2;
    put(box, el("div", { class: "card" }, el("div", { class: "row" }, el("b", {}, `${r.uid} · ${r.level_name}`), el("span", { class: "chip " + ({ succeeded: "st-ok", failed: "st-bad", needs_verification: "st-human", blocked: "st-bad", proposed: "st-info", unresolved: "st-bad" }[r.status] || "") }, r.status.replace(/_/g, " "))),
      el("div", { class: "kv" }, el("div", {}, "Replaces"), el("div", {}, txt(r.replaced)), el("div", {}, "Keeps"), el("div", {}, txt(r.preserved)), el("div", {}, "Cost estimate"), el("div", {}, local ? "free (local edit)" : txt(r.estimate && r.estimate.credits) + " credits"), el("div", {}, "Why"), el("div", {}, (r.rationale || []).join("; ")), el("div", {}, "Risks"), el("div", {}, (r.risks || []).join("; "))),
      r.blockers.length ? el("p", { class: "chip st-bad" }, r.blockers.join("; ")) : null,
      r.attempts.length ? el("details", {}, el("summary", {}, `Attempts (${r.attempts.length})`), el("ul", {}, r.attempts.map((a) => el("li", { class: "small" }, `#${a.attempt_no} ${a.kind}: ${a.outcome} → v${txt(a.result_version_no)} ${(a.detail.reasons || []).join("; ")}`)))) : null,
      r.result_version ? compareVersions(s, r.source_version, r.result_version) : null,
      r.status === "proposed" ? el("button", { class: "primary", disabled: !SESSION.owner_actions, onclick: () => segTask(pid, idx, local ? "apply_local_repair" : "paid_repair", { plan: r.uid }) }, local ? "Apply this free local repair" : "Request this repair (Claude, within spending limits)") : null));
  }
  return box;
}
function compareVersions(s, a, b) {
  const va = s.versions.find((v) => v.version === a), vb = s.versions.find((v) => v.version === b);
  if (!va || !vb) return null;
  const A = el("video", { controls: true, preload: "metadata", src: va.media }), B = el("video", { controls: true, preload: "metadata", src: vb.media });
  return el("details", {}, el("summary", {}, `Compare v${a} (before) and v${b} (after)`),
    el("div", { class: "compare" }, el("div", {}, el("p", { class: "small" }, `Before: v${a}`), el("div", { class: "vbox" }, A)), el("div", {}, el("p", { class: "small" }, `After: v${b}${vb.edit ? " — replaced " + vb.edit.interval.map((x) => x.toFixed(2)).join("–") + " s" : ""}`), el("div", { class: "vbox" }, B))),
    el("button", { onclick: () => { A.currentTime = B.currentTime = vb.edit ? Math.max(0, vb.edit.interval[0] - 1) : 0; A.play(); B.play(); } }, "Play both from just before the change"));
}

function reviewPanel(pid, idx, s, pkg) {
  const box = el("div", { class: "card" }, el("h2", {}, "Your review"));
  const fb = el("textarea", { placeholder: "Feedback in your own words (saved exactly as written). Add times like 0:03–0:05 if useful.", "aria-label": "Feedback" });
  const tc = el("input", { placeholder: "Times (optional, e.g. 3.0-5.5)", "aria-label": "Timecodes" });
  const saveBtn = el("button", { disabled: !SESSION.owner_actions, onclick: async () => { try { const r = await post(`/api/projects/${pid}/feedback`, { text: fb.value, segment: idx, version: s.current_version, timecodes: tc.value ? [tc.value] : [] }); toast(`Feedback saved (${r.feedback})`); fb.value = ""; } catch (e) { fail(e); } } }, "Save feedback");
  const chg = el("button", { disabled: !SESSION.owner_actions, onclick: async () => { try { const r = await post(`/api/projects/${pid}/segments/${idx}/request-changes`, { feedback: fb.value, version: s.current_version, timecodes: tc.value ? [tc.value] : [], displayed_subject: s.request_changes_subject }); toast(`Changes requested; Claude task ${r.task}`); route(); } catch (e) { fail(e); } } }, "Request corrections");
  put(box, fb, el("div", { class: "row" }, tc, saveBtn, chg));
  if (!pkg) return box;
  const attest = {};
  const checks = pkg.human_checks.map((c) => { const cb = el("input", { type: "checkbox", id: "chk-" + c.category, onchange: () => (attest[c.category] = cb.checked) }); return el("label", { class: "check", for: "chk-" + c.category }, cb, el("span", {}, el("b", {}, c.question), el("div", { class: "small muted" }, c.notes))); });
  const res = [];
  const resEls = pkg.open_defects.filter((d) => d.verification !== "confirmed").map((d) => {
    const sel = el("select", { "aria-label": "Resolution for " + d.uid }, el("option", { value: "" }, "leave open"), el("option", { value: "not_a_defect" }, "not a real problem"), el("option", { value: "acceptable_variation" }, "acceptable as is"));
    const why = el("input", { placeholder: "why (required if resolved)", "aria-label": "Reason" });
    const o = { defect: d.uid, sel, why }; res.push(o);
    return el("div", { class: "row small" }, el("span", {}, `${d.uid} ${d.severity}${d.mandatory ? " (mandatory)" : ""}: ${d.description}`), sel, why);
  });
  const appr = el("button", { class: "primary", disabled: !SESSION.owner_actions || !pkg.can_approve, onclick: async () => {
    const resolutions = res.filter((o) => o.sel.value).map((o) => ({ defect: o.defect, decision: o.sel.value, reason: o.why.value }));
    if (!confirm("Approve this exact version? Only confirm what you have personally watched and listened to.")) return;
    appr.disabled = true;
    try { const r = await post(`/api/projects/${pid}/segments/${idx}/approve`, { displayed_subject: pkg.subject, attest, resolutions }); toast(`Approved. Observation: ${txt(r.observation)}`); route(); } catch (e) { fail(e); appr.disabled = false; }
  } }, "Approve & continue");
  put(box, el("h3", {}, "Approval covers"),
    pkg.reasons.length ? el("ul", {}, pkg.reasons.map((r) => el("li", { class: "chip st-bad" }, r))) : null,
    checks.length ? el("div", {}, el("p", { class: "small muted" }, "Tick only what you checked yourself while watching with sound. Nothing is ticked for you."), checks) : el("p", { class: "small muted" }, "No checks need your eyes and ears beyond watching."),
    resEls.length ? el("details", {}, el("summary", {}, "Suspected problems you can dismiss"), resEls) : null,
    el("p", { class: "small muted" }, pkg.observation_note || "The recorded observed ending will be accepted with your approval."), appr);
  return box;
}

/* ---------- Final review ---------- */
async function renderFinal(pid) {
  const f = await get(`/api/projects/${pid}/final`);
  const seg2 = (n) => `SEG${String(n).padStart(2, "0")}`;
  const prodCard = el("div", { class: "card" }, el("h2", {}, "Production"),
    el("div", { class: "row" }, el("span", { class: "chip " + (f.production.state === "running" ? "st-ok" : "st-unknown") }, f.production.state),
      ["running", "paused", "stopped"].map((st) => el("button", { disabled: !SESSION.owner_actions || f.production.state === st, onclick: async () => { try { const r = await post(`/api/projects/${pid}/production`, { state: st }); toast(`Production ${st}. Next: ${r.next.detail}`); route(); } catch (e) { fail(e); } } }, { running: f.production.state === "paused" ? "Resume" : "Start", paused: "Pause", stopped: "Stop" }[st]))),
    el("p", {}, el("b", {}, "Next: "), `${f.production.next.detail} `, el("span", { class: "chip st-info" }, `${f.production.next.actor}`)),
    el("p", { class: "small muted" }, f.controller.live_cli_available ? "Claude work runs automatically through the official Claude Code CLI (authorized)." : "Claude work waits in the work queue for a Claude Code session (automatic Claude execution is not authorized). Local checks and assembly run here automatically."),
    f.controller.paused_by_usage_limit ? el("p", { class: "chip st-warn" }, "Claude is paused: subscription usage limit reached") : null);
  const tlCard = el("div", { class: "card" }, el("h2", {}, "Timeline (exact)"), f.timeline ? el("table", {}, el("thead", {}, el("tr", {}, ["Segment", "Version", "Source", "Frames", "Output (s)", "Lines", ""].map((x) => el("th", {}, x)))),
    el("tbody", {}, f.timeline.items.map((it) => el("tr", {}, el("td", {}, seg2(it.index)), el("td", {}, `v${it.version}`), el("td", {}, it.provenance.kind), el("td", {}, `${it.media.frames} @ ${it.media.r_frame_rate}`), el("td", {}, `${it.out.start_seconds.toFixed(3)}–${it.out.end_seconds.toFixed(3)}`), el("td", {}, it.lines.map((l) => l.line_id).join(" ")), el("td", {}, el("a", { href: `#/segment/${pid}/${it.index}` }, "watch")))))) : null,
    el("details", {}, el("summary", {}, "Dry-run details"), el("pre", {}, f.timeline_preview)),
    el("div", { class: "row" }, el("button", { class: "primary", disabled: !SESSION.owner_actions || !(f.timeline && f.timeline.ready), onclick: () => runDelivery(pid, "assemble") }, "Build draft advertisement"),
      el("button", { disabled: !SESSION.owner_actions || !(f.timeline && f.timeline.ready), onclick: () => runDelivery(pid, "audio_analysis") }, "Measure audio (proposal only)")),
    f.timeline && !f.timeline.ready ? el("p", { class: "small muted" }, "All segments must be validly approved before assembly.") : null);
  const asmCards = f.assemblies.map((a) => assemblyCard(pid, a, a === f.assemblies[0]));
  const exp = f.exports.length ? el("div", { class: "card" }, el("h2", {}, "Exports (approved files)"), el("ul", {}, f.exports.map((x) => el("li", {}, el("a", { href: x.media }, `Download ${x.file_ref.split("/").pop()}`), " · ", el("a", { href: x.report }, "audit report"), el("span", { class: "small muted" }, ` sha ${x.sha256.slice(0, 12)}…`))))) : null;
  const costs = el("div", { class: "card" }, el("h2", {}, "Cost history (Revana credits)"), f.costs.length ? el("table", {}, el("thead", {}, el("tr", {}, ["When", "Segment", "Model", "Reason", "Status", "Estimated", "Actual"].map((x) => el("th", {}, x)))), el("tbody", {}, f.costs.map((c) => el("tr", {}, el("td", {}, c.created_at), el("td", {}, txt(c.segment_index)), el("td", {}, txt(c.model)), el("td", {}, c.reason), el("td", {}, c.status), el("td", {}, (c.estimated_micro / 1e6).toFixed(1)), el("td", {}, c.actual_micro == null ? "—" : (c.actual_micro / 1e6).toFixed(1)))))) : el("p", { class: "muted" }, "No paid requests for this project."));
  fill(main, el("h1", {}, "Final review & delivery"), el("p", { class: "small muted" }, f.note), prodCard, tlCard, asmCards, exp, costs);
}
async function runDelivery(pid, kind) { try { const r = await post(`/api/projects/${pid}/assemble`, { kind }); toast(`Task ${r.task}: ${r.status}${r.duplicate ? " (already queued)" : " — running on this computer…"}`); followTask(r.task); } catch (e) { fail(e); } }
function assemblyCard(pid, a, latest) {
  const label = a.approved ? el("span", { class: "chip st-ok" }, `approved (${a.state})`) : el("span", { class: "chip " + (a.state === "blocked" || a.state === "failed" ? "st-bad" : a.state === "stale" ? "st-unknown" : "st-human") }, a.state === "ready_for_owner_review" ? "DRAFT — not approved" : a.state);
  const card = el("div", { class: "card" }, el("h2", {}, `${a.uid} · draft #${a.assembly_no} `, label, a.variant !== "native_audio" ? el("span", { class: "chip st-info" }, a.variant) : null),
    a.render.mode ? el("p", { class: "small muted" }, `Render: ${a.render.mode} — ${a.render.why}`) : null,
    a.error ? el("p", { class: "chip st-bad" }, a.error) : null);
  if (!latest && a.state === "stale") { put(card, el("p", { class: "small muted" }, "Stale: an input changed after this draft was made. Kept for history.")); return card; }
  if (a.media) put(card, el("div", { class: "vbox wide" }, el("video", { controls: true, preload: "metadata", src: a.media, "aria-label": "Assembled advertisement" })), !a.approved ? el("p", { class: "small" }, el("b", {}, "This draft is NOT approved.")) : null);
  if (a.previews.length) put(card, el("details", {}, el("summary", {}, `Join previews (${a.previews.length})`), el("div", { class: "row" }, a.previews.map((pv) => el("div", {}, el("p", { class: "small" }, `SEG${String(pv.after_segment).padStart(2, "0")} → SEG${String(pv.before_segment).padStart(2, "0")}`), el("div", { class: "vbox" }, el("video", { controls: true, preload: "metadata", src: pv.media })))))));
  const auto = a.checks.filter((c) => c.evidence !== "human");
  put(card, el("details", { open: a.blocking.length ? true : null }, el("summary", {}, `Automatic checks (${auto.length})${a.blocking.length ? " — blocking: " + a.blocking.join(", ") : ""}`),
    el("table", {}, el("thead", {}, el("tr", {}, ["Check", "Result", "Evidence", "Detail"].map((x) => el("th", {}, x)))), el("tbody", {}, auto.map((c) => el("tr", {}, el("td", {}, c.check), el("td", {}, el("span", { class: "chip " + ({ PASS: "st-ok", FAIL: "st-bad", REQUIRES_HUMAN: "st-human", UNVERIFIED: "st-unknown", ADVISORY: "st-warn" }[c.status] || "st-unknown") }, c.status === "PASS" ? "passed (measured)" : c.status === "UNVERIFIED" ? "not verified" : c.status === "REQUIRES_HUMAN" ? "needs you" : c.status.toLowerCase())), el("td", {}, c.evidence), el("td", { class: "small" }, String(c.detail))))))),
    a.coverage ? el("p", { class: "small muted" }, a.coverage) : null);
  if (a.package) {
    const pkg = a.package, boxes = {};
    const items = pkg.attest.map((c) => { const cb = el("input", { type: "checkbox" }); boxes[c.check] = cb; return el("label", { class: "check" }, cb, el("span", {}, el("b", {}, c.detail), c.evidence !== "human" ? el("span", { class: "small muted" }, ` (${c.check}: ${c.status})`) : null)); });
    const appr = el("button", { class: "primary", disabled: !SESSION.owner_actions || !pkg.can_approve, onclick: async () => {
      const attest = {}; for (const [k, cb] of Object.entries(boxes)) attest[k] = cb.checked === true;
      if (!confirm("Approve this exact final advertisement (these bytes, these segment versions)?")) return;
      appr.disabled = true;
      try { await post(`/api/projects/${pid}/final/${a.uid}/approve`, { displayed_subject: pkg.subject, attest }); toast("Final advertisement approved"); route(); } catch (e) { fail(e); appr.disabled = false; } } }, "Approve final advertisement");
    const fb = el("textarea", { placeholder: "What should change? (saved exactly as written)", "aria-label": "Final feedback" });
    const chg = el("button", { disabled: !SESSION.owner_actions, onclick: async () => { try { const r = await post(`/api/projects/${pid}/final/${a.uid}/request-changes`, { feedback: fb.value, displayed_subject: a.changes_subject }); toast(`Feedback saved (${r.feedback})`); route(); } catch (e) { fail(e); } } }, "Request changes");
    put(card, el("div", { class: "card inner" }, el("h3", {}, "Your final review"), el("p", { class: "small muted" }, "Watch the whole draft with sound and the join previews. Tick only what you checked yourself. Nothing is ticked for you."), items,
      pkg.reasons.length ? el("ul", {}, pkg.reasons.map((r) => el("li", { class: "chip st-bad" }, r))) : null, el("div", { class: "row" }, appr), fb, chg));
  }
  if (a.state === "approved") put(card, el("button", { class: "primary", disabled: !SESSION.owner_actions, onclick: async () => { try { const r = await post(`/api/projects/${pid}/final/${a.uid}/export`, {}); toast(`Exported ${r.file_ref}`); route(); } catch (e) { fail(e); } } }, "Export approved MP4 (local file)"));
  return card;
}

/* ---------- Queues, spending, models, knowledge, settings ---------- */
async function renderQueue() { const h = await get("/api/home"); fill(main, el("h1", {}, "Review queue"), h.review_queue.length ? el("div", {}, h.review_queue.map((r) => el("a", { href: `#/segment/${r.project}/${r.segment}`, class: "card", style: null }, `${r.project} · SEG${String(r.segment).padStart(2, "0")} · version ${r.version}`))) : el("div", { class: "empty" }, "Nothing is waiting for your review.")); }
async function renderTasks() { const t = await get("/api/tasks"); fill(main, el("h1", {}, "Work queue"), el("p", { class: "muted small" }, "Local checks run automatically while the dashboard is open. Tasks 'waiting for Claude' are picked up by a Claude Code session (run `studio tasks next` there). Stopping never cancels a provider request that was already submitted."), taskTable(t.tasks)); }
async function renderSpending() {
  const s = await get("/api/spending");
  fill(main, el("h1", {}, "Spending"),
    el("div", { class: "card" }, el("h2", {}, "Revana (video)"), el("div", { class: "kv" }, el("div", {}, "Paid generation"), el("div", {}, s.revana.paid_generation_enabled ? "enabled" : "off"), el("div", {}, "Per request / project limit"), el("div", {}, `${s.revana.max_credits_per_request} / ${s.revana.max_credits_per_project} credits`), el("div", {}, "Committed today / total"), el("div", {}, `${txt(s.revana.committed_today)} / ${txt(s.revana.committed_total)}`), el("div", {}, "Pending requests"), el("div", {}, txt(s.revana.pending))), el("p", { class: "small muted" }, s.revana.balance_note),
      el("h3", {}, "Provider tasks"), el("table", {}, el("tbody", {}, s.revana.provider_tasks.map((t) => el("tr", {}, el("td", {}, t.uid), el("td", {}, t.project), el("td", {}, t.state), el("td", {}, `${txt(t.credits_consumed)} credits`))))),
      el("h3", {}, "Cost notices"), el("ul", {}, s.revana.cost_notices.map((n) => el("li", { class: "small" }, `${n.created_at} ${n.outcome} ${txt(n.notice.what)}`)))),
    el("div", { class: "card" }, el("h2", {}, "OpenAI API (paid)"), el("p", {}, s.openai_api.note)),
    el("div", { class: "card" }, el("h2", {}, "ChatGPT plan"), el("p", { class: "small" }, s.chatgpt_plan.note), Object.keys(s.chatgpt_plan.studio_calls || {}).length ? el("table", {}, el("thead", {}, el("tr", {}, ["Day", "Project", "Studio calls"].map((x) => el("th", {}, x)))), el("tbody", {}, Object.entries(s.chatgpt_plan.studio_calls).sort().reverse().slice(0, 14).flatMap(([day, byp]) => Object.entries(byp || {}).map(([proj, n]) => el("tr", {}, el("td", {}, day), el("td", {}, proj), el("td", {}, txt(n))))))) : el("p", { class: "muted" }, "No studio calls yet."), el("p", { class: "small muted" }, `Studio safeguards: ${s.chatgpt_plan.safeguards.max_calls_per_day} per day, ${s.chatgpt_plan.safeguards.max_calls_per_project_per_day} per project per day`)));
}
async function renderModels() {
  const m = await get("/api/models");
  fill(main, el("h1", {}, "Model activity"), el("p", { class: "muted small" }, m.note),
    el("h2", {}, "Conversations"), m.conversations.length ? el("ul", {}, m.conversations.map((c) => el("li", {}, el("a", { href: `#/conversation/${c.uid}` }, `${c.title} (${c.entries})`)))) : el("p", { class: "muted" }, "None yet."),
    el("h2", {}, "Requests"), el("table", {}, el("thead", {}, el("tr", {}, ["When", "Role", "Model", "Effort", "Time", "Outcome"].map((x) => el("th", {}, x)))), el("tbody", {}, m.tasks.map((t) => el("tr", {}, el("td", { class: "small" }, t.created_at), el("td", {}, t.role), el("td", {}, txt(t.model)), el("td", {}, txt(t.reasoning_effort)), el("td", {}, t.latency_seconds ? `${Math.round(t.latency_seconds)} s` : "—"), el("td", {}, txt(t.outcome || t.status)))))));
}
async function renderConversation(uid) {
  const c = await get(`/api/models/conversation/${uid}`);
  fill(main, el("h1", {}, c.title), c.entries.map((e) => el("div", { class: "card" }, el("h3", {}, `${e.created_at} — ${e.role}`), el("p", { class: "small" }, `Route: ${e.route.mode} — ${e.route.reason}`),
    el("p", { class: "small" }, `Sent: ${e.context_submitted.items.length} text items (${e.context_submitted.total_text_chars} chars), ${e.context_submitted.images.length} images; ${e.context_submitted.categories.join(", ")}`),
    e.dispatches.map((d) => el("p", { class: "small" }, `${d.model} · effort ${txt(d.reasoning_effort)} · ${d.outcome} · ${Math.round(d.latency_seconds || 0)} s`)),
    e.response.map((r) => el("p", {}, el("span", { class: "chip " + (r.valid ? "st-ok" : "st-bad") }, r.valid ? "valid answer" : "invalid answer"), (r.problems || []).join("; "))),
    e.findings ? el("details", {}, el("summary", {}, `Findings (${e.findings.length})`), el("ul", {}, e.findings.map((f) => el("li", { class: "small" }, `${f.severity || f.verdict || ""} ${f.category || ""}: ${f.reason || f.description || ""}`)))) : null,
    e.decisions.length ? el("ul", {}, e.decisions.map((d) => el("li", { class: "small" }, `${d.decision} by ${d.decided_by}: ${d.reason}`))) : el("p", { class: "small muted" }, "No decision recorded yet."))));
}
async function renderKnowledge() {
  const k = await get("/api/knowledge");
  fill(main, el("h1", {}, "Knowledge & research"), el("p", { class: "muted small" }, k.note),
    el("h2", {}, `Lessons (${k.lessons.length})`), el("table", {}, el("tbody", {}, k.lessons.map((l) => el("tr", {}, el("td", { class: "small" }, l.uid), el("td", {}, l.title), el("td", {}, el("span", { class: "chip" }, l.status)), el("td", { class: "small" }, `${l.scope}${l.scope_ref ? ":" + l.scope_ref : ""}`))))),
    el("h2", {}, `Creative principles (${k.principles.length})`), el("table", {}, el("tbody", {}, k.principles.map((p) => el("tr", {}, el("td", { class: "small" }, p.uid), el("td", {}, p.title), el("td", {}, p.playbook_area), el("td", {}, txt(p.confidence)))))),
    el("h2", {}, `Reference ads (${k.reference_ads.length})`), el("table", {}, el("tbody", {}, k.reference_ads.map((a) => el("tr", {}, el("td", { class: "small" }, a.uid), el("td", {}, a.advertiser), el("td", {}, a.inspection_level))))),
    el("p", { class: "small muted" }, "To analyse a Resilia video you are entitled to use, put the file in knowledge/advertising/inbox/ and ask Claude (or run `studio inspect reference`). Nothing is shared with GPT without your grant."));
}
async function renderSettings() {
  const s = await get("/api/settings");
  fill(main, el("h1", {}, "Settings"),
    el("div", { class: "card" }, el("h2", {}, "This browser session"), el("div", { class: "kv" }, el("div", {}, "Owner decisions"), el("div", {}, s.session.owner_actions ? "allowed (you started the dashboard)" : "view only"), el("div", {}, "Studio"), el("div", {}, s.session.synthetic ? "isolated synthetic studio" : "real studio"), el("div", {}, "Expires in"), el("div", {}, `${s.session.expires_in_minutes} min`)),
      el("button", { class: "danger", onclick: async () => { try { await post("/api/session/revoke", {}); toast("Signed out of the dashboard"); setTimeout(() => location.reload(), 800); } catch (e) { fail(e); } } }, "Sign out of this dashboard")),
    el("div", { class: "card" }, el("h2", {}, "GPT (ChatGPT plan)"), el("div", { class: "kv" }, el("div", {}, "Connection"), el("div", {}, s.chatgpt.connection.available ? "available" : s.chatgpt.connection.why), el("div", {}, "Preferred model"), el("div", {}, `${s.preferences.model} · ${s.preferences.reasoning_effort} reasoning (never substituted)`), el("div", {}, "Studio call safeguards"), el("div", {}, `${s.safeguards.max_calls_per_day}/day · ${s.safeguards.max_calls_per_project_per_day}/project/day`))),
    el("div", { class: "card" }, el("h2", {}, "Revana video spending"), el("div", { class: "kv" }, el("div", {}, "Paid generation"), el("div", {}, s.revana.paid_generation_enabled ? "enabled" : "off"), el("div", {}, "Per request"), el("div", {}, `${s.revana.max_credits_per_request} credits`))),
    el("div", { class: "card" }, el("h2", {}, "How to change protected settings"), el("ul", {}, Object.entries(s.change_how).map(([k, v]) => el("li", {}, `${k}: ${v}`)))));
}

/* ---------- start ---------- */
(async function start() {
  try {
    SESSION = await get("/api/session");
    document.getElementById("session").textContent = `${SESSION.owner_actions ? "Owner session" : "View-only session"}${SESSION.synthetic ? " · synthetic studio" : ""} · ${SESSION.expires_in_minutes} min left`;
    route();
    setInterval(() => { if (/^#\/(home|tasks)?$/.test(location.hash || "#/home") && !document.hidden) route(); }, 15000);
  } catch (e) {
    fill(main, el("div", { class: "card" }, el("h1", {}, "Not signed in"), el("p", {}, "Open the dashboard from the link `studio dashboard` opens in your browser. The link works once.")));
  }
})();
