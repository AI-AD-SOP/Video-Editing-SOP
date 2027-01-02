"""Mandatory resolution of independent review findings before production (Phase 8 fix of a Phase 7 limitation).

Deterministic validators passing does NOT establish creative or logical correctness. In the Phase 7 demo an
independent continuity review found 4 MAJOR issues that no validator caught. Therefore the pre-generation gate
requires, for the CURRENT plan fingerprint:
  1. at least one independent continuity review (ai_independent or human) of exactly this plan;
  2. every BLOCKER/MAJOR finding in the current plan's reviews (plan passes B-G and continuity reviews) to be
     either gone (fixed in a new plan version AND reviewed again: old reviews of an old fingerprint are stale and
     do not count) or resolved by an OWNER decision (accepted_risk / not_applicable) with a reason.
Findings about protected areas (script/dialogue, claims, product accuracy, safety) can never be waived: they must
be fixed and reviewed again.
"""

import hashlib
import json
import re
from pathlib import Path

from .. import db, human
from .observations import ContinuityError, canonical

PROTECTED = re.compile(r"\b(script|dialogue|scripted|line L\d+|claims?|substantiat|health|benefit|product accura|"
                       r"packaging|label|safety|unsafe|children|medical)\b", re.I)
HARD = ("BLOCKER", "MAJOR")


def _findings(obj):
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        if isinstance(obj.get("findings"), list):
            return obj["findings"]
        out = []
        for p in (obj.get("passes") or {}).values():
            out += p.get("findings", []) if isinstance(p, dict) else []
        return out
    return []


def record_continuity_review(studio, project, *, subject, subject_sha256, reviewer_type, reviewer_id, result, findings,
                             synthetic=False):
    with db.transaction(studio.conn):
        uid = f"CRV-{studio.conn.execute('SELECT COALESCE(MAX(id),0)+1 FROM continuity_reviews').fetchone()[0]:05d}"
        studio.conn.execute("INSERT INTO continuity_reviews(uid, project, subject, subject_sha256, reviewer_type, "
                            "reviewer_id, result, findings_json, synthetic, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (uid, project, subject, subject_sha256, reviewer_type, reviewer_id, result,
                             canonical(findings), int(synthetic), studio.now_iso()))
    return uid


def _plan_sha(studio, project):
    from ..planning.state import plan_fingerprint
    p = Path(studio.root) / "projects" / project / "plan" / "shot-plan.json"
    return plan_fingerprint(json.loads(p.read_text(encoding="utf-8"))) if p.is_file() else None


def is_protected(f):
    blob = " ".join(str(f.get(k, "")) for k in ("category", "area", "issue", "ref"))
    return bool(PROTECTED.search(blob))


def findings_status(studio, project):
    """{"plan_sha256", "continuity_reviews": n, "open": [...], "resolved": [...], "stale_reviews": n}."""
    sha = _plan_sha(studio, project)
    items = []
    for r in studio.conn.execute("SELECT * FROM plan_reviews WHERE project=? AND plan_sha256=?", (project, sha)):
        for i, f in enumerate(_findings(json.loads(r["findings_json"]))):
            items.append((f"{r['uid']}#{i}", r["uid"], f))
    crv = studio.conn.execute("SELECT * FROM continuity_reviews WHERE project=? ORDER BY id", (project,)).fetchall()
    current = [r for r in crv if r["subject_sha256"] == sha and r["reviewer_type"] in ("ai_independent", "human")]
    for r in current:
        for i, f in enumerate(_findings(json.loads(r["findings_json"]))):
            items.append((f"{r['uid']}#{i}", r["uid"], f))
    res = {r["finding_key"]: dict(r) for r in studio.conn.execute(
        "SELECT * FROM review_resolutions WHERE project=? AND plan_sha256=? ORDER BY id", (project, sha))}
    open_, resolved = [], []
    for key, uid, f in items:
        if str(f.get("severity", "")).upper() not in HARD:
            continue
        entry = {"key": key, "review": uid, "severity": f.get("severity"), "ref": f.get("ref"),
                 "issue": f.get("issue"), "protected": is_protected(f)}
        r = res.get(key)
        if r and not entry["protected"]:
            resolved.append({**entry, "decision": r["decision"], "reason": r["reason"]})
        else:
            open_.append(entry)
    return {"plan_sha256": sha, "continuity_reviews": len(current), "open": open_, "resolved": resolved,
            "stale_reviews": len([r for r in crv if r["subject_sha256"] != sha])}


def resolution_subject(project, key, plan_sha, decision, reason):
    return f"review-resolve:{project}:{key}:{plan_sha}:{decision}:{hashlib.sha256(reason.encode()).hexdigest()[:16]}"


def resolve_finding(studio, project, key, confirmation, *, decision, reason):
    """OWNER ONLY. Accept a documented risk (or mark not applicable) for ONE finding of the current plan."""
    if decision not in ("accepted_risk", "not_applicable") or not str(reason).strip():
        raise ContinuityError("BAD_RESOLUTION", "decision must be accepted_risk or not_applicable, with a reason")
    st = findings_status(studio, project)
    f = next((x for x in st["open"] if x["key"] == key), None)
    if f is None:
        raise ContinuityError("NO_SUCH_OPEN_FINDING", f"{key} is not an open MAJOR/BLOCKER finding of the current plan")
    if f["protected"]:
        raise ContinuityError("PROTECTED_FINDING", "script, claims, product and safety findings cannot be waived; "
                                                   "fix the plan and review it again")
    human.require(confirmation, resolution_subject(project, key, st["plan_sha256"], decision, reason))
    with db.transaction(studio.conn):
        studio.conn.execute("INSERT INTO review_resolutions(project, finding_key, plan_sha256, decision, reason, channel, "
                            "operator, confirmation_nonce, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                            (project, key, st["plan_sha256"], decision, reason, confirmation.channel,
                             confirmation.operator, confirmation.nonce, studio.now_iso()))


def gate_check(studio, project):
    """(ok, detail) for the pre-generation gate."""
    st = findings_status(studio, project)
    if st["continuity_reviews"] == 0:
        return False, ("no independent continuity review of the CURRENT plan version (a passing validator is not a "
                       "review; reviews of older plan versions are stale)")
    if st["open"]:
        return False, f"{len(st['open'])} unresolved MAJOR/BLOCKER review finding(s): " + "; ".join(
            f"{x['key']} {x['ref']}: {str(x['issue'])[:80]}" for x in st["open"][:3])
    return True, f"{st['continuity_reviews']} current review(s); {len(st['resolved'])} owner-resolved finding(s)"


__all__ = ["findings_status", "resolve_finding", "record_continuity_review", "gate_check", "resolution_subject"]
