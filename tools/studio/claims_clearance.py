"""Claim clearance behind the owner's console confirmation (Phase 8; closes SOP issue R-01 for claims).

A clearance RECORDS a legitimate clearance that already exists. It does not create substantiation and it never
authorizes an unsupported claim. It binds:
  * the exact claim text (sha256) and claim id from claims/register.json,
  * the supporting documentation: registered `claims_evidence` assets with their file hashes,
  * the brand / compliance / legal authorization (role, who, reference to their written sign-off),
  * the script ledger fingerprint (and the plan fingerprint when one exists).
Any change to those makes the clearance stale. A plain `status: approved_substantiated` in the register file does
NOT clear a claim by itself (CLAIM_CLEARANCE_UNBACKED). Claims marked `prohibited` can never be cleared.
"""

import hashlib
import json
from pathlib import Path

from . import db, human
from .errors import StudioError
from .validation import CLEARANCE_ROLES

ROLES = tuple(sorted(CLEARANCE_ROLES))


class ClaimError(StudioError):
    pass


def _j(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def _sha_text(t):
    return hashlib.sha256(str(t).encode()).hexdigest()


def _file_sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _context(studio, project):
    from .planning.state import ledger_fingerprint, plan_fingerprint
    pdir = Path(studio.root) / "projects" / project
    plan_p = pdir / "plan" / "shot-plan.json"
    return pdir, ledger_fingerprint(pdir), (plan_fingerprint(_j(plan_p)) if plan_p.is_file() else None)


def _evidence(pdir, evidence_ids):
    man = _j(pdir / "assets" / "manifest.json")
    out = []
    for aid in evidence_ids:
        a = next((x for x in man["assets"] if x["asset_id"] == aid), None)
        if a is None or a.get("type") != "claims_evidence":
            raise ClaimError("EVIDENCE_NOT_REGISTERED", f"{aid} is not a registered claims_evidence asset")
        f = pdir / a["path"]
        if not f.is_file() or _file_sha(f) != a["sha256"]:
            raise ClaimError("EVIDENCE_CHANGED", f"{aid}: file missing or different from its registered hash")
        out.append({"asset_id": aid, "sha256": a["sha256"]})
    return out


def clearance_subject(project, claim_id, claim_sha, evidence, authorization, ledger_sha, decision):
    blob = json.dumps({"e": evidence, "a": authorization}, sort_keys=True)
    return (f"claim-{decision}:{project}:{claim_id}:{claim_sha}:{hashlib.sha256(blob.encode()).hexdigest()[:20]}:"
            f"{ledger_sha}")


def prepare(studio, project, claim_id, *, evidence_ids, role, authorizer, reference, decision="cleared"):
    """Validate everything and return (subject, record) for the owner to confirm. Raises on any problem."""
    pdir, ledger_sha, plan_sha = _context(studio, project)
    reg = _j(pdir / "claims" / "register.json")
    c = next((x for x in reg.get("claims", []) if x.get("claim_id") == claim_id), None)
    if c is None:
        raise ClaimError("NO_SUCH_CLAIM", claim_id)
    if decision == "cleared":
        if c.get("status") == "prohibited":
            raise ClaimError("CLAIM_PROHIBITED", "a prohibited claim can never be cleared")
        if not evidence_ids:
            raise ClaimError("NO_SUBSTANTIATION", "clearance needs at least one registered supporting document")
        if role not in ROLES or not str(authorizer).strip() or not str(reference).strip():
            raise ClaimError("NO_AUTHORIZATION", f"name the {'/'.join(ROLES)} authorization: role, who, and a "
                                                 "reference to their written sign-off")
    evidence = _evidence(pdir, evidence_ids) if evidence_ids else []
    auth = {"role": role, "authorizer": authorizer, "reference": reference}
    rec = {"claim_id": claim_id, "claim_sha256": _sha_text(c.get("text", "")), "evidence": evidence,
           "authorization": auth, "ledger_sha256": ledger_sha, "plan_sha256": plan_sha, "decision": decision}
    return clearance_subject(project, claim_id, rec["claim_sha256"], evidence, auth, ledger_sha, decision), rec


def decide(studio, project, claim_id, confirmation, *, evidence_ids, role, authorizer, reference, decision="cleared",
           notes=None):
    """OWNER ONLY (console confirmation)."""
    subject, rec = prepare(studio, project, claim_id, evidence_ids=evidence_ids, role=role, authorizer=authorizer,
                           reference=reference, decision=decision)
    human.require(confirmation, subject)
    with db.transaction(studio.conn):
        studio.conn.execute(
            "INSERT INTO claim_clearances(project, claim_id, claim_sha256, evidence_json, authorization_json, "
            "ledger_sha256, plan_sha256, decision, notes, channel, operator, confirmation_nonce, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (project, claim_id, rec["claim_sha256"], json.dumps(rec["evidence"]), json.dumps(rec["authorization"]),
             rec["ledger_sha256"], rec["plan_sha256"], decision, notes, confirmation.channel, confirmation.operator,
             confirmation.nonce, studio.now_iso()))
    return rec


def prepare_all(studio, project):
    """Every open claim of the ad at once (OD-081). Returns (subject, plan for decide_all), or (None, None) if none is open.
    Writes nothing. Prohibited claims are left out: nothing clears those."""
    pdir, ledger_sha, _ = _context(studio, project)
    claims = [c for c in _j(pdir / "claims" / "register.json").get("claims", [])
              if c.get("status") != "prohibited" and not status(studio, project, c["claim_id"])[0]]
    if not claims:
        return None, None
    used = {a["asset_id"] for a in _j(pdir / "assets" / "manifest.json")["assets"]}
    n = next(i for i in range(1, 10_000) if f"AST_CLAIMS_CONFIRMATION_{i}" not in used)
    day = studio.now_iso()[:10]
    note = "\n".join([f"# Brand confirmation of the claims in {project}", "",
                      f"Date: {day}. The person at the computer confirmed in the command window that the EverWell brand owner has "
                      "approved these claims (standing decision OD-081).",
                      "This note records that confirmation. It is not scientific proof.", "",
                      *(f"- {c['claim_id']} (lines {', '.join(c.get('line_ids', []))}): {c.get('text', '')}" for c in claims), ""])
    plan = {"claims": claims, "asset_id": f"AST_CLAIMS_CONFIRMATION_{n}", "path": f"inputs/claims_confirmation_{n}.md",
            "note": note, "date": day}
    return f"claims-cleared-all:{project}:{_sha_text(note)}:{ledger_sha}", plan


def decide_all(studio, project, confirmation):
    """OWNER ONLY (console confirmation). One typed code clears exactly the claims that were listed."""
    subject, plan = prepare_all(studio, project)
    if plan is None:
        raise ClaimError("NOTHING_TO_CLEAR", "every claim is already cleared")
    human.require(confirmation, subject)
    pdir, ledger_sha, plan_sha = _context(studio, project)
    evidence = [{"asset_id": plan["asset_id"], "sha256": _sha_text(plan["note"])}]
    auth = {"role": "brand", "authorizer": "EverWell brand owner", "reference": f"OD-081, confirmed {plan['date']}"}
    man, reg = _j(pdir / "assets" / "manifest.json"), _j(pdir / "claims" / "register.json")
    man["assets"].append({"asset_id": plan["asset_id"], "type": "claims_evidence", "path": plan["path"],
                          "sha256": evidence[0]["sha256"], "version": 1, "source": "owner", "permission_to_use": "granted",
                          "approval_status": "not_required", "purpose": "brand confirmation of the script's claims",
                          "derived_from": None, "role": None})
    ids = {c["claim_id"] for c in plan["claims"]}
    for c in reg["claims"]:
        if c["claim_id"] in ids:
            c.update(status="approved_substantiated", evidence_ref=plan["asset_id"],
                     decided_by=f"confirmed by the person in their own command window, {plan['date']}",
                     clearance={"by": auth["authorizer"], "role": "brand", "date": plan["date"], "ref": auth["reference"]})
    with db.transaction(studio.conn):
        for c in plan["claims"]:
            studio.conn.execute(
                "INSERT INTO claim_clearances(project, claim_id, claim_sha256, evidence_json, authorization_json, "
                "ledger_sha256, plan_sha256, decision, notes, channel, operator, confirmation_nonce, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (project, c["claim_id"], _sha_text(c.get("text", "")), json.dumps(evidence), json.dumps(auth), ledger_sha,
                 plan_sha, "cleared", "cleared together", confirmation.channel, confirmation.operator,
                 f"{confirmation.nonce}:{c['claim_id']}", studio.now_iso()))
        (pdir / plan["path"]).parent.mkdir(parents=True, exist_ok=True)
        (pdir / plan["path"]).write_bytes(plan["note"].encode("utf-8"))
        for rel, data in (("assets/manifest.json", man), ("claims/register.json", reg)):
            (pdir / rel).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return sorted(ids)


def status(studio, project, claim_id):
    """(cleared, reason)."""
    pdir, ledger_sha, _ = _context(studio, project)
    reg = _j(pdir / "claims" / "register.json")
    c = next((x for x in reg.get("claims", []) if x.get("claim_id") == claim_id), None)
    if c is None:
        return False, f"{claim_id} not in the claims register"
    row = studio.conn.execute("SELECT * FROM claim_clearances WHERE project=? AND claim_id=? ORDER BY id DESC LIMIT 1",
                              (project, claim_id)).fetchone()
    if row is None:
        if c.get("status") == "approved_substantiated":
            return False, f"{claim_id}: register says approved_substantiated but no owner-confirmed clearance exists " \
                          "(CLAIM_CLEARANCE_UNBACKED)"
        return False, f"{claim_id} is not cleared ({c.get('status')})"
    if row["decision"] != "cleared":
        return False, f"{claim_id}: latest decision is {row['decision']}"
    if c.get("status") == "prohibited":
        return False, f"{claim_id} is prohibited"
    if row["claim_sha256"] != _sha_text(c.get("text", "")):
        return False, f"{claim_id}: claim wording changed after clearance (stale)"
    if row["ledger_sha256"] != ledger_sha:
        return False, f"{claim_id}: the script changed after clearance (stale)"
    try:
        now = _evidence(pdir, [e["asset_id"] for e in json.loads(row["evidence_json"])])
    except ClaimError as e:
        return False, f"{claim_id}: {e.message} (stale)"
    if now != json.loads(row["evidence_json"]):
        return False, f"{claim_id}: supporting documentation changed (stale)"
    return True, "cleared"


__all__ = ["prepare", "decide", "prepare_all", "decide_all", "status", "clearance_subject", "ClaimError"]
