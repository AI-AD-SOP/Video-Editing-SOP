"""Structured QC defect records (item 15).

Severity:      critical / major / minor / acceptable_variation
Verification:  confirmed (deterministic measurement, corroborated transcription, or a person) /
               suspected (needs checking) / hypothesis (an explanation, not an observation) / rejected
Root cause:    unknown / hypothesis / established (a cause is a hypothesis until a verified repair shows it)
Mandatory requirements (script, identity, product, claims) are flagged `mandatory`: they are never waived because
other aspects look good, and only the owner can accept a mandatory defect as a variation.
An AI judgment alone never confirms a defect; it creates a suspected one. Confirmed defects are also written to the
Phase 4 learning engine (defects table) so lessons can learn from them.
"""

import hashlib
import json

from .. import db
from ..learning.store import is_production_root
from ..qc import POST_GENERATION_CATEGORIES
from .media import InspectionError

SEVERITIES = ("critical", "major", "minor", "acceptable_variation")
VERIFICATION = ("confirmed", "suspected", "hypothesis", "rejected")
MANDATORY = ("script_adherence", "character_consistency", "product_appearance", "claim_accuracy")
TO_LEARNING = {"critical": "BLOCKER", "major": "MAJOR", "minor": "MINOR"}
CONFIRMING_METHODS = ("deterministic", "transcription", "human")
DELEGATED = "ai_owner_delegated"   # OD-015: the owner delegated defect confirm/reject to Claude (never approval)


def delegation_active(root):
    """True only while the owner's decision OD-015 (topic ai_qc_defect_decisions) is active in
    config/owner_decisions.json. Without it, an AI judgment alone never confirms or rejects a defect."""
    from pathlib import Path
    try:
        ds = json.loads((Path(root) / "config" / "owner_decisions.json").read_text(encoding="utf-8"))["decisions"]
    except (OSError, ValueError, KeyError):
        return False
    return any(d.get("topic") == "ai_qc_defect_decisions" and d.get("status") == "active" for d in ds)


def _j(o):
    return json.dumps(o, default=str, ensure_ascii=False)


def fingerprint(project, segment_index, version_no, category, check_id, start, end, extra=""):
    key = f"{project}|{segment_index}|{version_no}|{category}|{check_id}|{round(start or -1, 1)}|{round(end or -1, 1)}|{extra}"
    return hashlib.sha256(key.encode()).hexdigest()[:24]


class DefectStore:
    def __init__(self, studio):
        self.studio, self.conn = studio, studio.conn
        self.production = is_production_root(studio.root)

    def _event(self, uid, actor, change):
        self.conn.execute("INSERT INTO qc_defect_events(defect_uid, created_at, actor, change_json) VALUES (?,?,?,?)",
                          (uid, self.studio.now_iso(), actor, _j(change)))

    def create(self, *, project, category, check_id, description, expected, observed, severity, confidence,
               verification, detection_method, segment_index=None, version_no=None, content_sha256=None, start=None,
               end=None, shot_ids=(), line_ids=(), evidence=(), requirements=(), lessons=(), root_cause=None,
               root_cause_status="unknown", recommended_correction=None, inspection_run_uid=None, synthetic=False,
               actor="inspection-engine", fp_extra=""):
        if category not in POST_GENERATION_CATEGORIES:
            raise InspectionError("BAD_CATEGORY", f"category must be a QC category: {category}")
        if severity not in SEVERITIES or verification not in VERIFICATION:
            raise InspectionError("BAD_VALUE", "invalid severity or verification")
        if verification == "confirmed" and detection_method not in CONFIRMING_METHODS:
            raise InspectionError("AI_CANNOT_CONFIRM", "an AI judgment alone never confirms a defect; record it as "
                                  "suspected and have it checked")
        if verification == "confirmed" and not evidence:
            raise InspectionError("NO_EVIDENCE", "a confirmed defect needs evidence")
        if synthetic and self.production:
            raise InspectionError("SYNTHETIC_IN_PRODUCTION", "synthetic defects may not enter the real studio")
        fp = fingerprint(project, segment_index, version_no, category, check_id, start, end, fp_extra)
        old = self.conn.execute("SELECT uid FROM qc_defects WHERE fingerprint=? AND status NOT IN ('rejected','superseded')",
                                (fp,)).fetchone()
        if old:
            return self.get(old["uid"])
        with db.transaction(self.conn):
            n = self.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM qc_defects").fetchone()["n"]
            uid, now = f"QD-{n:06d}", self.studio.now_iso()
            self.conn.execute(
                "INSERT INTO qc_defects(id, uid, created_at, updated_at, synthetic, project, segment_index, version_no, "
                "content_sha256, shot_ids, line_ids, start_s, end_s, category, check_id, description, expected, observed, "
                "evidence_json, requirements_json, lessons_json, severity, confidence, verification, detection_method, "
                "mandatory, root_cause, root_cause_status, recommended_correction, status, inspection_run_uid, fingerprint) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (n, uid, now, now, int(synthetic), project, segment_index, version_no, content_sha256, _j(list(shot_ids)),
                 _j(list(line_ids)), start, end, category, check_id, description, str(expected), str(observed),
                 _j(list(evidence)), _j(list(requirements)), _j(list(lessons)), severity, confidence, verification,
                 detection_method, int(category in MANDATORY), root_cause, root_cause_status, recommended_correction,
                 "open", inspection_run_uid, fp))
            self._event(uid, actor, {"action": "create", "verification": verification, "severity": severity})
        d = self.get(uid)
        if verification == "confirmed":
            self._to_learning(d)
        return self.get(uid)

    def get(self, uid):
        row = self.conn.execute("SELECT * FROM qc_defects WHERE uid=?", (uid,)).fetchone()
        if not row:
            raise InspectionError("NOT_FOUND", f"defect {uid} not found")
        d = dict(row)
        for k in ("shot_ids", "line_ids", "evidence_json", "requirements_json", "lessons_json"):
            d[k.replace("_json", "")] = json.loads(d.pop(k)) if k.endswith("_json") else json.loads(d[k])
        return d

    def history(self, uid):
        return [dict(r) for r in self.conn.execute("SELECT * FROM qc_defect_events WHERE defect_uid=? ORDER BY id", (uid,))]

    def list(self, project=None, segment_index=None, version_no=None, status=None, verification=None):
        q, p = "SELECT uid FROM qc_defects WHERE 1=1", []
        for col, v in (("project", project), ("segment_index", segment_index), ("version_no", version_no),
                       ("status", status), ("verification", verification)):
            if v is not None:
                q += f" AND {col}=?"
                p.append(v)
        return [self.get(r["uid"]) for r in self.conn.execute(q + " ORDER BY id", p)]

    def _update(self, uid, changes, actor, note):
        with db.transaction(self.conn):
            sets = ", ".join(f"{k}=?" for k in changes)
            self.conn.execute(f"UPDATE qc_defects SET {sets}, updated_at=? WHERE uid=?",
                              (*changes.values(), self.studio.now_iso(), uid))
            self._event(uid, actor, {"changes": changes, "note": note})
        return self.get(uid)

    @staticmethod
    def confirm_subject(uid):
        return f"qc-defect-confirm:{uid}"

    @staticmethod
    def resolve_subject(uid, as_variation):
        return f"qc-defect-resolve:{uid}:{'variation' if as_variation else 'not-a-defect'}"

    def confirm(self, uid, *, method, evidence, actor, note="", confirmation=None):
        if method == "human":   # a person's verdict: only through the owner's terminal confirmation
            from .. import human
            human.require(confirmation, self.confirm_subject(uid))
            actor = f"owner ({confirmation.channel})"
        elif method == DELEGATED:
            if not delegation_active(self.studio.root):
                raise InspectionError("AI_CANNOT_CONFIRM", "no active owner delegation (OD-015): an AI judgment alone "
                                      "never confirms a defect")
            actor = f"claude (owner-delegated, OD-015; {actor})"
            if not evidence:
                raise InspectionError("NO_EVIDENCE", "confirmation needs evidence")
            d = self.get(uid)
            # stored as 'ai_judgment' (the database's method vocabulary); the actor records the OD-015 delegation
            d = self._update(uid, {"verification": "confirmed", "detection_method": "ai_judgment",
                                   "evidence_json": _j(d["evidence"] + list(evidence))}, actor, note or "confirmed")
            self._to_learning(d)
            return self.get(uid)
        if method not in CONFIRMING_METHODS:
            raise InspectionError("AI_CANNOT_CONFIRM", "only a deterministic measurement, a corroborated transcription "
                                  "or a person can confirm a defect")
        if not evidence:
            raise InspectionError("NO_EVIDENCE", "confirmation needs evidence")
        d = self.get(uid)
        d = self._update(uid, {"verification": "confirmed", "detection_method": method,
                               "evidence_json": _j(d["evidence"] + list(evidence))}, actor, note or "confirmed")
        self._to_learning(d)
        return self.get(uid)

    def reject(self, uid, *, reason, confirmation, as_variation=False):
        """OWNER ONLY: a defect is not real, or is an acceptable intentional variation. Needs the owner's terminal
        confirmation (it can unblock approval). Measured fixes use mark(..., 'repaired') instead.
        OD-015: with confirmation=DELEGATED and the owner's delegation active, Claude rejects a false alarm itself;
        the owner still watches and approves the segment."""
        if confirmation == DELEGATED:
            if not delegation_active(self.studio.root):
                raise InspectionError("AI_CANNOT_REJECT", "no active owner delegation (OD-015)")
            actor = "claude (owner-delegated, OD-015)"
        else:
            from .. import human
            human.require(confirmation, self.resolve_subject(uid, as_variation))
            actor = f"owner ({confirmation.channel})"
        d = self.get(uid)
        if not str(reason).strip():
            raise InspectionError("NO_REASON", "give the reason")
        changes = {"status": "accepted_variation" if as_variation else "rejected"}
        if not as_variation:
            changes["verification"] = "rejected"
        else:
            changes["severity"] = "acceptable_variation"
        return self._update(uid, changes, actor, reason)

    def set_root_cause(self, uid, cause, *, status="hypothesis", actor="claude"):
        if status == "established":
            raise InspectionError("CAUSE_NOT_ESTABLISHED", "a cause is established only by a verified repair "
                                  "(studio.inspection.loop records it)")
        return self._update(uid, {"root_cause": cause, "root_cause_status": status}, actor, "root cause")

    def mark(self, uid, status, *, actor, note, cause_established=False):
        changes = {"status": status}
        if cause_established:
            changes["root_cause_status"] = "established"
        return self._update(uid, changes, actor, note)

    def _to_learning(self, d):
        if d.get("learning_defect_uid") or d["severity"] not in TO_LEARNING or d["segment_index"] is None:
            return
        try:
            rec = self.studio.learning.record_defect(
                project=d["project"], category=d["category"], severity=TO_LEARNING[d["severity"]],
                intended=d["expected"] or "(see QC defect)", observed=d["observed"] or d["description"], source="qc",
                segment_index=d["segment_index"], version_no=d["version_no"], shot_ids=d["shot_ids"],
                line_ids=d["line_ids"], interval={"start": d["start_s"], "end": d["end_s"]},
                synthetic=bool(d["synthetic"]))
        except Exception as e:  # noqa: BLE001 - learning must not break inspection; recorded on the defect
            with db.transaction(self.conn):
                self._event(d["uid"], "inspection-engine", {"learning_link_failed": str(e)[:300]})
            return
        with db.transaction(self.conn):
            self.conn.execute("UPDATE qc_defects SET learning_defect_uid=? WHERE uid=?", (rec["uid"], d["uid"]))
            self._event(d["uid"], "inspection-engine", {"learning_defect_uid": rec["uid"]})

    def blocking(self, project, segment_index, version_no):
        """Open defects that block ordinary progression: confirmed critical/major, and any unresolved mandatory one."""
        out = []
        for d in self.list(project, segment_index, version_no, status="open"):
            if d["verification"] == "confirmed" and d["severity"] in ("critical", "major"):
                out.append(d)
            elif d["mandatory"] and d["verification"] == "suspected" and d["severity"] in ("critical", "major"):
                out.append(d)
        return out


__all__ = ["DefectStore", "SEVERITIES", "VERIFICATION", "MANDATORY", "fingerprint"]
