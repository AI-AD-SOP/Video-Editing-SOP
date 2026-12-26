"""Arbitration between independent reviewers (section 7).

Findings from Claude (claude_local), GPT (api / manual) and deterministic validators are grouped by what they point
at (the ids in their location) and their category. Neither model is treated as correct by default:
    agreed          two or more independent sources raise it
    single_source   one source raises it (still a finding; agreement is not proof and absence is not a pass)
    validated       a deterministic check confirms it
Decisions are recorded per finding. A MAJOR/BLOCKER group stays UNRESOLVED until every finding in it is rejected with
a reason, or a NEW plan version is reviewed again. Protected categories (script integrity, claims) can be rejected
only by the owner's terminal confirmation, never by majority. The latest arbitration of the CURRENT plan version with
unresolved major findings blocks production (continuity gate check `model_review_findings`).
"""

import json

from .. import db, human
from . import runner
from .integrations import ID_RE, decide

PROTECTED = ("script_integrity", "claims")
MAJOR = ("BLOCKER", "MAJOR", "critical", "major")


def finding_subject(result_uid, finding_id, decision):
    return f"model-finding:{result_uid}:{finding_id}:{decision}"


def decide_finding(studio, result_uid, finding_id, decision, reason, *, decided_by="claude-controller",
                   confirmation=None):
    r = runner.get_result(studio, result_uid)
    f = next((x for x in (r["output"] or {}).get("findings", []) if x.get("id", "") == finding_id), None)
    if f is None:
        raise runner.ModelTaskError("NOT_FOUND", f"{finding_id} not in {result_uid}")
    if decision == "rejected" and f.get("category") in PROTECTED:
        human.require(confirmation, finding_subject(result_uid, finding_id, decision))
        decided_by = f"owner ({confirmation.channel})"
    return decide(studio, result_uid, decision, reason, item_ref=finding_id, decided_by=decided_by)


def _findings(studio, result):
    t = runner.get_task(studio, result["task_uid"])
    src = f"{result['source']}:{result['provider']}:{result['model'] or ''}"
    out = result["output"] or {}
    invalid = {x["finding"] for x in result["validation"].get("findings_with_invented_references", [])}
    items = []
    if t["role"] in ("plan_reviewer", "continuity_reviewer"):
        for f in out.get("findings", []):
            if f["id"] in invalid:
                continue
            items.append({"result": result["uid"], "id": f["id"], "source": src, "category": f["category"],
                          "severity": f["severity"], "ids": sorted(set(ID_RE.findall(f["location"]))) or ["global"],
                          "text": f["reason"]})
    elif t["role"] == "visual_qc_reviewer":
        for k, f in enumerate(out.get("findings", [])):
            if f["verdict"] == "fail" and f["kind"] != "subjective_preference":
                items.append({"result": result["uid"], "id": f"F{k}", "source": src, "category": f["category"],
                              "severity": f["severity"] or "minor", "ids": sorted(f["frame_ids"])[:1] or ["global"],
                              "text": f["description"]})
    return items


def compare(studio, subject_ref, subject_sha256, result_uids, *, deterministic=(), project=None, synthetic=False):
    results = [runner.get_result(studio, u) for u in result_uids]
    for r in results:
        t = runner.get_task(studio, r["task_uid"])
        if t["subject_sha256"] != subject_sha256 or not r["schema_valid"]:
            raise runner.ModelTaskError("STALE_OR_INVALID", f"{r['uid']} reviewed another version or is invalid")
    items = [i for r in results for i in _findings(studio, r)]
    for d in deterministic:
        items.append({"result": "deterministic", "id": d.get("code", "det"), "source": "deterministic",
                      "category": d.get("category", "other"), "severity": d.get("severity", "MAJOR"),
                      "ids": sorted(set(ID_RE.findall(d.get("location", "")))) or ["global"], "text": d.get("message", "")})
    groups = {}
    for i in items:
        groups.setdefault((tuple(i["ids"]), i["category"]), []).append(i)
    decisions = {}
    for r in results:
        for row in studio.conn.execute("SELECT item_ref, decision, reason, decided_by FROM model_decisions WHERE "
                                       "result_uid=? ORDER BY id", (r["uid"],)):
            decisions[(r["uid"], row["item_ref"])] = dict(row)
    out, unresolved = [], 0
    for (ids, cat), g in groups.items():
        sources = sorted({x["source"] for x in g})
        status = "validated" if "deterministic" in sources else ("agreed" if len(sources) > 1 else "single_source")
        sev = sorted({x["severity"] for x in g})
        model_items = [x for x in g if x["result"] != "deterministic"]
        rejected = [x for x in model_items if (decisions.get((x["result"], x["id"])) or {}).get("decision") == "rejected"]
        resolved = bool(model_items) and len(rejected) == len(model_items) and status != "validated"
        major = any(s in MAJOR for s in sev)
        if major and not resolved:
            unresolved += 1
        out.append({"location_ids": list(ids), "category": cat, "status": status, "sources": sources, "severities": sev,
                    "protected": cat in PROTECTED, "resolved": resolved, "findings": g,
                    "decisions": [decisions.get((x["result"], x["id"])) for x in model_items]})
    record = {"subject_ref": subject_ref, "subject_sha256": subject_sha256, "groups": out,
              "counts": {"groups": len(out), "agreed": sum(o["status"] == "agreed" for o in out),
                         "single_source": sum(o["status"] == "single_source" for o in out),
                         "validated": sum(o["status"] == "validated" for o in out), "unresolved_major": unresolved},
              "rule": "deterministic constraints override model preference; protected requirements are never waived "
                      "by majority; agreement between models is not proof"}
    with db.transaction(studio.conn):
        n = studio.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM arbitration_records").fetchone()["n"]
        studio.conn.execute("INSERT INTO arbitration_records(id, uid, created_at, synthetic, project, subject_ref, "
                            "subject_sha256, result_uids, record_json, unresolved_major) VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (n, f"AR-{n:06d}", studio.now_iso(), int(synthetic), project, subject_ref, subject_sha256,
                             json.dumps(result_uids), json.dumps(record, default=str), unresolved))
    return {"uid": f"AR-{n:06d}", **record}


def plan_subject_sha(studio, project):
    from .integrations import _sha, project_files
    _, _, plan, ledger, _ = project_files(studio, project)
    return _sha({"plan_sha256": _sha(plan) if plan else None, "ledger_sha256": _sha(ledger)})


def gate_status(studio, project):
    """For the continuity gate: unresolved major findings in the latest arbitration of the CURRENT plan version."""
    try:
        sha = plan_subject_sha(studio, project)
    except Exception:  # noqa: BLE001 - no plan: nothing to arbitrate
        return True, "no plan"
    row = studio.conn.execute("SELECT uid, unresolved_major FROM arbitration_records WHERE subject_ref=? AND "
                              "subject_sha256=? ORDER BY id DESC LIMIT 1", (f"plan:{project}", sha)).fetchone()
    if row is None:
        return True, "no multi-model arbitration recorded for this plan version (optional)"
    if row["unresolved_major"]:
        return False, f"{row['uid']}: {row['unresolved_major']} unresolved major model-review finding group(s)"
    return True, f"{row['uid']}: no unresolved major findings"


__all__ = ["compare", "decide_finding", "gate_status", "plan_subject_sha", "PROTECTED", "finding_subject"]
