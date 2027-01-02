"""Local GPT conversation records (the official integration cannot create ChatGPT conversations or projects).

One conversation per project scope ("plan", "SEG03", "research:AD-…"), titled for the owner, e.g.
"Hearthstone Sunday (SYNTHETIC) - SEG03". Each entry is assembled from the stored records, never from chat memory:
task, role, segment, model, reasoning settings, the submitted context (labels, categories, hashes, sizes, image ids;
the full bundle file is linked), the response, validation, findings and the controller's final decisions.
The same view is used by `studio reasoning conversation` and the future Phase 11 dashboard.
"""

import json
from pathlib import Path

from .. import db
from . import runner


def _title(studio, project, scope):
    p = Path(studio.root) / "projects" / project / "project.json"
    name = project
    if p.is_file():
        d = json.loads(p.read_text(encoding="utf-8"))
        name = d.get("title") or project
    label = {"plan": "creative plan"}.get(scope, scope)
    return f"{name} - {label}"


def attach(studio, task_uid):
    """File a task under its project's conversation (created on first use). Idempotent."""
    t = runner.get_task(studio, task_uid)
    project = t["project"] or "_research"
    scope = _scope(studio, t)
    with db.transaction(studio.conn):
        row = studio.conn.execute("SELECT uid FROM model_conversations WHERE project=? AND scope=?",
                                  (project, scope)).fetchone()
        if row is None:
            n = studio.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM model_conversations").fetchone()["n"]
            uid = f"CV-{n:06d}"
            studio.conn.execute("INSERT INTO model_conversations(id, uid, created_at, synthetic, project, scope, title) "
                                "VALUES (?,?,?,?,?,?,?)", (n, uid, studio.now_iso(), int(t["synthetic"]), project, scope,
                                                           _title(studio, project, scope)))
        else:
            uid = row["uid"]
        studio.conn.execute("INSERT OR IGNORE INTO model_conversation_tasks(conversation_uid, task_uid, created_at) "
                            "VALUES (?,?,?)", (uid, task_uid, studio.now_iso()))
    return uid


def _scope(studio, t):
    ref = t["subject_ref"]
    if ref.startswith("repair:"):
        row = studio.conn.execute("SELECT segment_index FROM repair_plans WHERE uid=?", (ref.split(":", 1)[1],)).fetchone()
        return f"SEG{row['segment_index']:02d}" if row else "repairs"
    if ref.startswith("plan:"):
        return "plan"
    if ref.startswith("lessons:"):
        return "lessons"
    if ref.startswith("prompt:"):
        return ref.split(":")[2]
    if ref.startswith("footage:"):
        return f"SEG{int(ref.split(':')[2]):02d}"
    if ref.startswith("reference:"):
        return "research:" + ref.split(":", 1)[1]
    return "other"


def list_conversations(studio, project=None):
    q = "SELECT * FROM model_conversations" + (" WHERE project=?" if project else "") + " ORDER BY id"
    out = []
    for r in studio.conn.execute(q, (project,) if project else ()):
        n = studio.conn.execute("SELECT COUNT(*) AS c FROM model_conversation_tasks WHERE conversation_uid=?",
                                (r["uid"],)).fetchone()["c"]
        out.append({**dict(r), "entries": n})
    return out


def view(studio, uid):
    conv = studio.conn.execute("SELECT * FROM model_conversations WHERE uid=?", (uid,)).fetchone()
    if conv is None:
        raise runner.ModelTaskError("NOT_FOUND", uid)
    entries = []
    for row in studio.conn.execute("SELECT task_uid FROM model_conversation_tasks WHERE conversation_uid=? ORDER BY id",
                                   (uid,)):
        t = runner.get_task(studio, row["task_uid"])
        b = runner.load_bundle(studio, t)
        disp = [dict(d) for d in studio.conn.execute("SELECT created_at, provider, model, reasoning_effort, outcome, "
                                                     "error, latency_seconds FROM model_dispatches WHERE task_uid=? "
                                                     "ORDER BY id", (t["uid"],))]
        results = [r for r in runner.results_for(studio, subject_ref=t["subject_ref"]) if r["task_uid"] == t["uid"]]
        decisions = []
        for r in results:
            decisions += [dict(d) for d in studio.conn.execute("SELECT created_at, item_ref, decision, reason, decided_by "
                                                               "FROM model_decisions WHERE result_uid=? ORDER BY id",
                                                               (r["uid"],))]
        out = results[-1]["output"] if results else None
        findings = (out or {}).get("findings") if isinstance(out, dict) else None
        entries.append({
            "task": t["uid"], "created_at": t["created_at"], "role": t["role"], "status": t["status"],
            "subject": t["subject_ref"], "route": {k: t["route"].get(k) for k in ("mode", "gpt", "reason")},
            "context_submitted": {"bundle": t["bundle_ref"] + "/bundle.json", "bundle_sha256": t["bundle_sha256"],
                                  "categories": t["data_categories"],
                                  "items": [{"id": i["id"], "label": i["label"], "chars": len(i["content"]),
                                             "sha256": i["sha256"][:12], "injection_flag": i["injection_flag"]}
                                            for i in b["items"]],
                                  "images": [{"id": i["id"], "t": i["t"], "category": i["category"]} for i in b["images"]],
                                  "total_text_chars": sum(len(i["content"]) for i in b["items"])},
            "dispatches": disp,
            "response": [{"result": r["uid"], "source": r["source"], "provider": r["provider"], "model": r["model"],
                          "status": r["response_status"], "valid": bool(r["schema_valid"]),
                          "problems": r["validation"].get("problems", [])} for r in results],
            "output": out, "findings": findings, "decisions": decisions})
    return {**dict(conv), "entries": entries}


def markdown(studio, uid):
    v = view(studio, uid)
    L = [f"# {v['title']}", f"Conversation {v['uid']} (project {v['project']}, scope {v['scope']})", ""]
    for e in v["entries"]:
        d = e["dispatches"][-1] if e["dispatches"] else {}
        L += [f"## {e['created_at']} - {e['role']} ({e['task']}, {e['status']})",
              f"- Route: {e['route']['mode']} ({e['route']['reason']})",
              f"- Model: {d.get('model', '-')} via {d.get('provider', '-')}; reasoning effort: "
              f"{d.get('reasoning_effort') or 'default'}; outcome: {d.get('outcome', 'not sent')}",
              f"- Context sent: {len(e['context_submitted']['items'])} text item(s), "
              f"{e['context_submitted']['total_text_chars']} chars, {len(e['context_submitted']['images'])} image(s); "
              f"categories {e['context_submitted']['categories']}"]
        for r in e["response"]:
            L.append(f"- Response {r['result']} ({r['source']}): {'valid' if r['valid'] else 'INVALID'}"
                     + (f"; problems: {r['problems'][:3]}" if r["problems"] else ""))
        for f in (e["findings"] or [])[:20]:
            L.append(f"  - finding: {f.get('severity', '')} {f.get('location', f.get('category', ''))}: "
                     f"{f.get('reason', f.get('description', ''))[:160]}")
        for dcs in e["decisions"]:
            L.append(f"- Decision: {dcs['decision']} {dcs['item_ref'] or ''} by {dcs['decided_by']}: {dcs['reason']}")
        L.append("")
    return "\n".join(L)


__all__ = ["attach", "list_conversations", "view", "markdown"]
