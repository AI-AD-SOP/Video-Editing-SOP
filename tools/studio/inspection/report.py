"""Concise owner review report for one segment (item 22): what was verified automatically, what an AI judged from
sampled frames, what needs the owner's eyes and ears, open defects, repairs, and the exact approval command.
The same functions are meant for the future dashboard (one service, two views)."""

import json

from ..qc import evaluate_report
from . import engine
from .defects import DefectStore
from .qcbuild import build_report
from .review import disagreements, reviews


def owner_report(studio, project, index):
    seg = studio.segments.get(project, index)
    v = seg.current_version
    s = engine.latest_summary(studio, project, index, v)
    L = [f"# QC review: {project} segment {index}, version {v}", "", f"State: **{seg.state}**"]
    if s is None:
        L += ["", "Not inspected yet: run `studio inspect segment " + f"{project} {index}`."]
        md = "\n".join(L)
        return {"markdown": md, "file": None}
    rep = build_report(studio, project, index, v)
    out = evaluate_report(rep)
    cov = (s["frames"] or {}).get("coverage") or {}
    L += [f"Footage SHA-256: `{s['content_sha256'][:16]}…`  Inspection: {s['run_uid']}",
          f"QC outcome (computed): **{out.result}**" + (" (this is NOT approval)" if out.result == "ready_for_owner" else ""),
          "", "## Automatically verified (measurements)"]
    for c in rep["checks"]:
        if c["status"] == "PASS" and c["method"] == "deterministic":
            L.append(f"- {c['category']}: {c['notes']}")
    L += ["", "## AI judgment (from sampled frames, not continuous viewing)"]
    ai = [c for c in rep["checks"] if c["method"] == "ai_judgment"]
    L += [f"- {c['category']}: {c['status']} ({c['notes']})" for c in ai] or ["- none recorded"]
    L += ["", "## Needs your eyes/ears"]
    L += [f"- {c['category']}: {c['notes']}" for c in rep["checks"] if c["status"] == "REQUIRES_HUMAN_INSPECTION"] or ["- nothing"]
    L += ["", "## Not verified yet (blocks progression)"]
    L += [f"- {c['category']}: {c['notes']}" for c in rep["checks"] if c["status"] == "UNVERIFIED"] or ["- nothing"]
    L += ["", "## Open defects"]
    ds = [d for d in DefectStore(studio).list(project, index, v) if d["status"] == "open"]
    L += [f"- {d['uid']} [{d['severity']}, {d['verification']}, {d['detection_method']}] {d['start_s']}–{d['end_s']}s "
          f"{d['description'][:140]}" for d in ds] or ["- none"]
    dis = disagreements(studio, project, index, v)
    if dis:
        L += ["", "## Reviewer disagreements (unresolved)"] + [f"- {d['category']}: {d['reviews']}" for d in dis]
    L += ["", "## Evidence",
          f"- Dialogue: {s['dialogue']['overall']} (transcriber: {s['transcript']['backend']} {s['transcript']['model']})",
          f"- Frames: {cov.get('statement', 'none extracted')}",
          f"- Contact sheets: {', '.join(s['frames'].get('contact_sheets') or []) or 'none'} in {s['frames'].get('manifest')}",
          f"- AI/human reviews: {len(reviews(studio, project, index, v))}"]
    plans = [dict(r) for r in studio.conn.execute("SELECT uid, level, status, estimate_credits FROM repair_plans WHERE "
                                                  "project=? AND segment_index=? ORDER BY id", (project, index))]
    if plans:
        L += ["", "## Repair plans"] + [f"- {p['uid']}: level {p['level']}, {p['status']}, est. {p['estimate_credits']} "
                                        "credits" for p in plans]
    if seg.state == "AWAITING_APPROVAL":
        _, ver = studio.segments.review_target(project, index)
        L += ["", "## Your decision (run it yourself)", f"`studio approve {project} {index}` or "
              f"`studio request-changes {project} {index} --notes \"...\"`"]
    md = "\n".join(L) + "\n"
    d = engine.evidence_dir(studio.root, project, index, v, s["content_sha256"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "owner-review.md").write_text(md, encoding="utf-8")
    (d / "owner-review.json").write_text(json.dumps({"report": rep, "outcome": out.__dict__}, indent=1, default=str),
                                         encoding="utf-8")
    return {"markdown": md, "file": str((d / "owner-review.md").relative_to(studio.root))}


__all__ = ["owner_report"]
