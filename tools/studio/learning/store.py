"""Learning store: structured, evidence-based production memory in state/studio.db (schema v2).

Everything here is DATA. Lessons inform planning, generation and QC; they can never change the SOP,
protected rules, budget limits, approval gates or the locked script. There is no code path from this
package to those controls (checked by tests).

Lesson lifecycle:
    proposed -> under_evaluation -> validated -> approved (owner, console confirmation)
    any active -> superseded | retired ; proposed/under_evaluation -> rejected
  * 'validated' needs validating evidence (verified repair, QC report, frame/audio/transcript, metric,
    recurrence check or owner observation); a proposed correction is never assumed to work.
  * 'approved' is a separate, explicit owner decision bound to the exact lesson version.
"""

import hashlib
import json
import re

from .. import db, human
from ..errors import StudioError
from ..qc import POST_GENERATION_CATEGORIES
from .classify import FEEDBACK_TYPES, classify_feedback, tokens, touches_protected


class LearningError(StudioError):
    pass


SCOPES = ("universal", "everwell", "project", "generator", "preference", "performance")
ACTIVE = ("proposed", "under_evaluation", "validated", "approved")
INACTIVE = ("superseded", "retired", "rejected")
VALIDATING_EVIDENCE = ("repair_verified", "qc_report", "frame", "audio", "transcript", "metric", "recurrence_check",
                       "owner_observation")
CAUSE_EVIDENCE = ("repair_verified", "qc_report", "frame", "audio", "transcript", "metric")
EVIDENCE_KINDS = ("feedback", "defect", "repair_verified", "repair_failed", "qc_report", "frame", "audio",
                  "transcript", "metric", "owner_observation", "generation_record", "recurrence_check", "other")
SUCCESS_KINDS = ("generation_prompt", "reference_combination", "scene_transition", "camera_movement",
                 "facial_expression", "visual_pacing", "character_consistency", "product_shot", "repair_strategy",
                 "first_attempt_approval", "other")
TRANSITIONS = {
    "proposed": {"under_evaluation", "rejected", "retired"},
    "under_evaluation": {"validated", "proposed", "rejected", "retired"},
    "validated": {"under_evaluation", "retired"},
    "approved": {"under_evaluation", "retired"},
}
UPDATABLE = ("title", "statement", "tags", "stages", "characters", "criticality", "confidence", "root_cause",
             "cause_status", "proposed_correction", "prevention_strategy", "intended", "actual", "subject", "polarity",
             "category")
PREFIX = {"feedback": "FB", "generation_records": "GEN", "defects": "DEF", "repairs": "REP", "successes": "WIN",
          "lessons": "LES", "lesson_evidence": "EV", "performance_records": "PERF", "learning_tasks": "TASK",
          "check_proposals": "CHK"}


def is_production_root(root) -> bool:
    from .. import DEFAULT_ROOT
    try:
        return root.resolve() == DEFAULT_ROOT.resolve()
    except Exception:  # noqa: BLE001
        return False


def _j(v):
    return json.dumps(v, sort_keys=True, default=str)


def _l(v):
    return json.loads(v) if isinstance(v, str) and v else (v or [])


def normalize_statement(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", re.sub(r"\s+", " ", s.lower())).strip()


class LearningStore:
    def __init__(self, studio):
        self.studio = studio
        self.conn = studio.conn
        self.production = is_production_root(studio.root)

    # ------------------------------------------------------------------ helpers
    def _guard_synthetic(self, synthetic):
        if synthetic and self.production:
            raise LearningError("SYNTHETIC_IN_PRODUCTION",
                                "synthetic/test records may not be written to the real knowledge base")

    def _uid(self, table):
        n = self.conn.execute(f"SELECT COALESCE(MAX(id), 0) + 1 AS n FROM {table}").fetchone()["n"]
        return n, f"{PREFIX[table]}-{n:06d}"

    def _audit(self, table, uid, action, changes, actor):
        self.conn.execute("INSERT INTO learning_audit(created_at, table_name, uid, action, changes_json, actor) "
                          "VALUES (?,?,?,?,?,?)", (self.studio.now_iso(), table, uid, action, _j(changes), actor))

    def _insert(self, table, row: dict, actor):
        n, uid = self._uid(table)
        row = dict(row, id=n, uid=uid)
        cols = ", ".join(row)
        self.conn.execute(f"INSERT INTO {table}({cols}) VALUES ({', '.join('?' for _ in row)})", tuple(row.values()))
        self._audit(table, uid, "create", {k: v for k, v in row.items() if k not in ("id",)}, actor)
        return uid

    def get(self, table, uid):
        row = self.conn.execute(f"SELECT * FROM {table} WHERE uid = ?", (uid,)).fetchone()
        if row is None:
            raise LearningError("NOT_FOUND", f"{uid} not found in {table}")
        return dict(row)

    def history(self, uid):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM learning_audit WHERE uid = ? ORDER BY id", (uid,))]

    def _version_hash(self, project, segment_index, version_no):
        if project is None or segment_index is None or version_no is None:
            return None
        seg = self.studio.segments.get(project, segment_index)
        ver = self.studio.segments.version(seg, version_no)
        if ver is None:
            raise LearningError("UNKNOWN_VERSION", f"{project} segment {segment_index} has no version {version_no}")
        return ver["content_hash"]

    # ------------------------------------------------------------------ feedback
    def record_feedback(self, text, *, project=None, brand=None, segment_index=None, version_no=None, shot_ids=(),
                        timecodes=(), feedback_type=None, categories=None, interpretation=None,
                        owner_confirmed=False, source="owner", recorded_by="claude", evidence=(), synthetic=False):
        """Store feedback with the EXACT original text. Interpretation is proposed unless owner-confirmed."""
        if not isinstance(text, str) or not text.strip():
            raise LearningError("EMPTY_FEEDBACK", "feedback text is required")
        self._guard_synthetic(synthetic)
        auto = classify_feedback(text)
        if feedback_type is not None and feedback_type not in FEEDBACK_TYPES:
            raise LearningError("BAD_TYPE", f"feedback_type must be one of {FEEDBACK_TYPES}")
        for c in categories or []:
            if c not in POST_GENERATION_CATEGORIES:
                raise LearningError("BAD_CATEGORY", f"unknown category {c}")
        ftype = feedback_type or auto["feedback_type"]
        cats = list(categories) if categories is not None else auto["categories"]
        if owner_confirmed:
            status, basis, unc = "owner_confirmed", "stated_by_owner", None
        else:
            status = "uncertain" if (auto["confidence"] == "low" and feedback_type is None) else "proposed"
            basis, unc = "inferred", auto["uncertainty"]
        with db.transaction(self.conn):
            sha = self._version_hash(project, segment_index, version_no)
            now = self.studio.now_iso()
            uid = self._insert("feedback", {
                "created_at": now, "updated_at": now, "synthetic": int(synthetic), "source": source,
                "recorded_by": recorded_by, "brand": brand, "project": project, "segment_index": segment_index,
                "version_no": version_no, "content_sha256": sha, "shot_ids": _j(list(shot_ids)),
                "timecodes": _j(list(timecodes)), "original_text": text, "feedback_type": ftype, "type_basis": basis,
                "categories": _j(cats), "interpretation": interpretation or "; ".join(auto["rationale"]) or None,
                "interpretation_status": status, "uncertainty": unc, "evidence": _j(list(evidence))}, recorded_by)
        return self.get("feedback", uid)

    def confirm_feedback(self, uid, *, feedback_type, categories, interpretation, actor="owner-via-chat"):
        """Record the owner's own interpretation. The original text is never touched (DB trigger)."""
        if feedback_type not in FEEDBACK_TYPES:
            raise LearningError("BAD_TYPE", "bad feedback type")
        with db.transaction(self.conn):
            self.get("feedback", uid)
            self.conn.execute(
                "UPDATE feedback SET feedback_type=?, categories=?, interpretation=?, interpretation_status="
                "'owner_confirmed', type_basis='stated_by_owner', uncertainty=NULL, updated_at=? WHERE uid=?",
                (feedback_type, _j(categories), interpretation, self.studio.now_iso(), uid))
            self._audit("feedback", uid, "confirm_interpretation",
                        {"feedback_type": feedback_type, "categories": categories, "interpretation": interpretation},
                        actor)
        return self.get("feedback", uid)

    def list_feedback(self, project=None):
        q, p = "SELECT * FROM feedback", ()
        if project:
            q, p = q + " WHERE project = ?", (project,)
        return [dict(r) for r in self.conn.execute(q + " ORDER BY id", p)]

    # ------------------------------------------------------------------ production observations
    def record_generation(self, *, project, provider, model, model_version, segment_index=None, version_no=None,
                          settings=None, prompt_ref=None, references=(), transaction_id=None, attempt_reason=None,
                          outcome="unknown", notes=None, synthetic=False):
        self._guard_synthetic(synthetic)
        with db.transaction(self.conn):
            sha = self._version_hash(project, segment_index, version_no) if outcome == "generated" else None
            uid = self._insert("generation_records", {
                "created_at": self.studio.now_iso(), "synthetic": int(synthetic), "project": project,
                "segment_index": segment_index, "version_no": version_no, "content_sha256": sha, "provider": provider,
                "model": model, "model_version": model_version, "settings_json": _j(settings or {}),
                "prompt_ref": prompt_ref, "references_json": _j(list(references)), "transaction_id": transaction_id,
                "attempt_reason": attempt_reason, "outcome": outcome, "notes": notes}, "system")
        return self.get("generation_records", uid)

    def record_defect(self, *, project, category, severity, intended, observed, source="owner", segment_index=None,
                      version_no=None, feedback_uid=None, shot_ids=(), line_ids=(), interval=None,
                      generation_uid=None, cost_credits=None, synthetic=False):
        if category not in POST_GENERATION_CATEGORIES:
            raise LearningError("BAD_CATEGORY", f"defect category must be a QC category: {category}")
        if not (intended or "").strip() or not (observed or "").strip():
            raise LearningError("MISSING_FIELD", "a defect needs both what was intended and what actually happened")
        self._guard_synthetic(synthetic)
        from ..budget import to_micro
        with db.transaction(self.conn):
            sha = self._version_hash(project, segment_index, version_no)
            now = self.studio.now_iso()
            uid = self._insert("defects", {
                "created_at": now, "updated_at": now, "synthetic": int(synthetic), "source": source,
                "feedback_uid": feedback_uid, "project": project, "segment_index": segment_index,
                "version_no": version_no, "content_sha256": sha, "interval_json": _j(interval or {}),
                "shot_ids": _j(list(shot_ids)), "line_ids": _j(list(line_ids)), "category": category,
                "severity": severity, "intended": intended, "observed": observed, "generation_uid": generation_uid,
                "cost_micro": to_micro(cost_credits), "status": "open"}, source)
        return self.get("defects", uid)

    def record_repair(self, *, defect_uid, repair_level, description, instructions_ref=None, result_version_no=None,
                      synthetic=False):
        self._guard_synthetic(synthetic)
        with db.transaction(self.conn):
            self.get("defects", defect_uid)
            now = self.studio.now_iso()
            uid = self._insert("repairs", {
                "created_at": now, "updated_at": now, "synthetic": int(synthetic), "defect_uid": defect_uid,
                "repair_level": repair_level, "description": description, "instructions_ref": instructions_ref,
                "result_version_no": result_version_no, "outcome": "pending", "verified": 0,
                "verification_evidence": "[]"}, "claude")
        return self.get("repairs", uid)

    def verify_repair(self, uid, *, outcome, evidence, verified_by):
        """Record the ACTUAL repair result. 'succeeded' requires evidence; nothing is assumed to have worked."""
        if outcome not in ("succeeded", "failed", "partial"):
            raise LearningError("BAD_OUTCOME", "outcome must be succeeded, failed or partial")
        if not evidence:
            raise LearningError("MISSING_EVIDENCE", "a repair outcome must cite evidence (QC report, frames, owner review)")
        with db.transaction(self.conn):
            rep = self.get("repairs", uid)
            now = self.studio.now_iso()
            self.conn.execute("UPDATE repairs SET outcome=?, verified=1, verification_evidence=?, verified_by=?, "
                              "verified_at=?, updated_at=? WHERE uid=?",
                              (outcome, _j(list(evidence)), verified_by, now, now, uid))
            self._audit("repairs", uid, "verify", {"outcome": outcome, "evidence": evidence}, verified_by)
            if outcome == "succeeded":
                self.conn.execute("UPDATE defects SET status='repaired', updated_at=? WHERE uid=?",
                                  (now, rep["defect_uid"]))
                self._audit("defects", rep["defect_uid"], "status", {"status": "repaired", "by_repair": uid}, verified_by)
        return self.get("repairs", uid)

    def record_success(self, *, kind, project, description, evidence, segment_index=None, version_no=None,
                       feedback_uid=None, generation_uid=None, synthetic=False):
        """Positive outcome tied to exact footage. Says nothing about sales or conversions."""
        if kind not in SUCCESS_KINDS:
            raise LearningError("BAD_KIND", f"kind must be one of {SUCCESS_KINDS}")
        if not evidence:
            raise LearningError("MISSING_EVIDENCE", "a success record needs evidence (approval, frames, owner words)")
        self._guard_synthetic(synthetic)
        with db.transaction(self.conn):
            sha = self._version_hash(project, segment_index, version_no)
            uid = self._insert("successes", {
                "created_at": self.studio.now_iso(), "synthetic": int(synthetic), "kind": kind, "project": project,
                "segment_index": segment_index, "version_no": version_no, "content_sha256": sha,
                "description": description, "evidence": _j(list(evidence)), "feedback_uid": feedback_uid,
                "generation_uid": generation_uid}, "claude")
        return self.get("successes", uid)

    def record_performance(self, *, platform, metric, value, unit, period_start, period_end, source_ref,
                           authorized_by, project=None, notes=None, synthetic=False, metric_definition=None,
                           series=None, ad_ref=None):
        """REAL campaign analytics only, from an owner-authorized source. Creative approval is not performance."""
        if not str(source_ref or "").strip() or not str(authorized_by or "").strip():
            raise LearningError("UNSOURCED_METRIC", "performance data needs a source and the owner's authorization")
        self._guard_synthetic(synthetic)
        row = {"created_at": self.studio.now_iso(), "synthetic": int(synthetic), "project": project,
               "platform": platform, "metric": metric, "value": float(value), "unit": unit,
               "period_start": period_start, "period_end": period_end, "source_ref": source_ref,
               "authorized_by": authorized_by, "notes": notes}
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(performance_records)")}
        if "metric_definition" in cols:  # schema v3+
            row.update(metric_definition=metric_definition, series_json=_j(series) if series else None, ad_ref=ad_ref)
        with db.transaction(self.conn):
            uid = self._insert("performance_records", row, authorized_by)
        return self.get("performance_records", uid)

    # ------------------------------------------------------------------ lessons
    @staticmethod
    def fingerprint(statement, scope, scope_ref, category):
        return hashlib.sha256(_j([normalize_statement(statement), scope, scope_ref, category]).encode()).hexdigest()

    def _validate_scope(self, scope, scope_ref, basis, evidence, owner_feedback_uid):
        if scope not in SCOPES:
            raise LearningError("BAD_SCOPE", f"scope must be one of {SCOPES}")
        if scope == "project" and not scope_ref.get("project"):
            raise LearningError("SCOPE_REF_MISSING", "project lessons need scope_ref.project")
        if scope == "everwell" and scope_ref.get("brand") != "everwell":
            raise LearningError("SCOPE_REF_MISSING", "Everwell lessons need scope_ref.brand = 'everwell'")
        if scope == "generator" and not all(scope_ref.get(k) for k in ("provider", "model", "model_version")):
            raise LearningError("SCOPE_REF_MISSING", "generator lessons need provider, model and model_version")
        if scope == "preference" and not scope_ref.get("applies_to"):
            raise LearningError("SCOPE_REF_MISSING", "preferences need scope_ref.applies_to (owner|everwell|project:<id>)")
        if scope == "preference" and basis not in ("explicit_owner_statement", "inferred"):
            raise LearningError("BAD_BASIS", "preferences are either explicit owner statements or inferred")
        if scope == "performance":
            metrics = [e for e in evidence if e.get("kind") == "metric"]
            if not metrics:
                raise LearningError("PERFORMANCE_WITHOUT_METRICS",
                                    "advertising performance lessons need real campaign metrics; creative approval is "
                                    "not evidence of commercial performance")
            for e in metrics:
                row = self.conn.execute("SELECT synthetic FROM performance_records WHERE uid = ?", (e["ref"],)).fetchone()
                if row is None:
                    raise LearningError("UNKNOWN_METRIC", f"metric evidence {e['ref']} is not a recorded performance record")
        if scope in ("universal", "everwell"):
            projects = {e.get("project") for e in evidence if e.get("stance", "supports") == "supports" and e.get("project")}
            explicit = False
            if basis == "explicit_owner_statement" and owner_feedback_uid:
                fb = self.get("feedback", owner_feedback_uid)
                explicit = fb["source"] == "owner" and fb["feedback_type"] in ("instruction", "preference")
            if len(projects) < 2 and not explicit:
                raise LearningError("SCOPE_NOT_SUPPORTED",
                                    f"a {scope} lesson needs evidence from at least two projects or an explicit owner "
                                    "instruction; record it as a project lesson and ask the owner to promote it")

    def create_lesson(self, *, title, statement, scope, scope_ref, category, polarity="neutral", subject=None,
                      tags=(), stages=(), characters=(), criticality="advisory", confidence="low", basis="evidence",
                      intended=None, actual=None, original_instructions_ref=None, model_config=None, defect_uid=None,
                      owner_feedback_uid=None, root_cause=None, cause_status="hypothesis", proposed_correction=None,
                      repair_uid=None, prevention_strategy=None, evidence=(), actor="claude", synthetic=False):
        """Create a PROPOSED lesson. Returns {'lesson', 'warnings', 'conflicts'}."""
        self._guard_synthetic(synthetic)
        evidence = [dict(e) for e in evidence]
        for e in evidence:
            if e.get("kind") not in EVIDENCE_KINDS or not str(e.get("ref", "")).strip() \
                    or not str(e.get("description", "")).strip():
                raise LearningError("BAD_EVIDENCE", f"evidence needs kind in {EVIDENCE_KINDS}, ref and description")
        if basis == "explicit_owner_statement":
            if not owner_feedback_uid:
                raise LearningError("MISSING_EVIDENCE", "an explicit owner statement must link the owner's feedback record")
            fb = self.get("feedback", owner_feedback_uid)
            if fb["source"] != "owner":
                raise LearningError("BAD_BASIS", "explicit owner statements must come from owner feedback")
            if not any(e.get("ref") == owner_feedback_uid for e in evidence):
                evidence.append({"kind": "feedback", "ref": owner_feedback_uid, "project": fb["project"],
                                 "description": "owner's own words (verbatim in feedback record)"})
        if not evidence:
            raise LearningError("MISSING_EVIDENCE", "a lesson needs at least one piece of evidence")
        if cause_status == "confirmed" and not any(e["kind"] in CAUSE_EVIDENCE for e in evidence):
            raise LearningError("CAUSE_NOT_CONFIRMED",
                                "a confirmed root cause needs verification evidence; record it as a hypothesis")
        if basis == "inferred" and (confidence == "high" or criticality == "critical"):
            raise LearningError("INFERRED_OVERCLAIM", "inferred lessons/preferences cannot be high-confidence or critical")
        scope_ref = dict(scope_ref or {})
        self._validate_scope(scope, scope_ref, basis, evidence, owner_feedback_uid)
        fp = self.fingerprint(statement, scope, scope_ref, category)
        warnings, conflicts = [], []
        verbatim = self.get("feedback", owner_feedback_uid)["original_text"] if owner_feedback_uid else None
        with db.transaction(self.conn):
            dup = self.conn.execute("SELECT uid FROM lessons WHERE fingerprint = ? AND status IN "
                                    f"({','.join('?' * len(ACTIVE))})", (fp, *ACTIVE)).fetchone()
            if dup:
                raise LearningError("DUPLICATE_LESSON",
                                    f"an identical active lesson already exists ({dup['uid']}); add evidence to it instead")
            new_tokens = tokens(statement)
            for row in self.conn.execute("SELECT uid, statement, scope, category, subject, polarity, scope_ref "
                                         "FROM lessons WHERE status IN (?,?,?,?)", ACTIVE):
                other = tokens(row["statement"])
                if row["category"] == category and new_tokens and other:
                    jac = len(new_tokens & other) / len(new_tokens | other)
                    if jac >= 0.7 and row["scope"] == scope:
                        warnings.append(f"possible duplicate of {row['uid']} (similarity {jac:.2f})")
                if subject and row["subject"] == subject and {polarity, row["polarity"]} == {"do", "avoid"} \
                        and self._scopes_overlap(scope, scope_ref, row["scope"], json.loads(row["scope_ref"])):
                    conflicts.append(row["uid"])
            now = self.studio.now_iso()
            lesson = {
                "version": 1, "created_at": now, "updated_at": now, "synthetic": int(synthetic), "title": title,
                "statement": statement, "scope": scope, "scope_ref": _j(scope_ref), "category": category,
                "subject": subject, "polarity": polarity, "tags": _j(sorted(set(tags))), "stages": _j(sorted(set(stages))),
                "characters": _j(sorted(set(characters))), "criticality": criticality, "status": "proposed",
                "confidence": confidence, "basis": basis, "intended": intended, "actual": actual,
                "original_instructions_ref": original_instructions_ref, "model_config_json": _j(model_config or {}),
                "defect_uid": defect_uid, "owner_feedback_uid": owner_feedback_uid,
                "owner_feedback_verbatim": verbatim, "root_cause": root_cause, "cause_status": cause_status,
                "proposed_correction": proposed_correction, "repair_uid": repair_uid, "repair_result": None,
                "correction_verified": 0, "prevention_strategy": prevention_strategy,
                "touches_protected": int(touches_protected(f"{title} {statement} {proposed_correction or ''}")),
                "fingerprint": fp, "superseded_by": None, "retired_reason": None}
            uid = self._insert("lessons", lesson, actor)
            self._snapshot(uid, "created", actor)
            for e in evidence:
                self._add_evidence_row(uid, e)
            for other in conflicts:
                self._link(uid, other, "conflicts_with", "opposite polarity on the same subject", "auto")
        return {"lesson": self.get("lessons", uid), "warnings": warnings, "conflicts": conflicts}

    @staticmethod
    def _scopes_overlap(s1, r1, s2, r2):
        if "universal" in (s1, s2):
            return True
        if s1 == s2 == "project":
            return r1.get("project") == r2.get("project")
        if s1 == s2 == "generator":
            return r1.get("provider") == r2.get("provider") and r1.get("model") == r2.get("model")
        if s1 == s2:
            return r1 == r2
        return {s1, s2} <= {"everwell", "project", "preference"}

    def _snapshot(self, uid, note, actor):
        row = self.get("lessons", uid)
        self.conn.execute("INSERT INTO lesson_versions(lesson_uid, version, snapshot_json, change_note, actor, created_at) "
                          "VALUES (?,?,?,?,?,?)", (uid, row["version"], _j(row), note, actor, self.studio.now_iso()))

    def versions(self, uid):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM lesson_versions WHERE lesson_uid = ? ORDER BY version", (uid,))]

    def _add_evidence_row(self, lesson_uid, e):
        n, euid = self._uid("lesson_evidence")
        self.conn.execute("INSERT INTO lesson_evidence(id, uid, lesson_uid, kind, ref, description, stance, project, "
                          "created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                          (n, euid, lesson_uid, e["kind"], e["ref"], e["description"], e.get("stance", "supports"),
                           e.get("project"), self.studio.now_iso()))
        self._audit("lesson_evidence", euid, "create", dict(e, lesson_uid=lesson_uid), "claude")
        return euid

    def evidence(self, uid):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM lesson_evidence WHERE lesson_uid = ? ORDER BY id", (uid,))]

    def add_evidence(self, lesson_uid, *, kind, ref, description, stance="supports", project=None, actor="claude"):
        """Append evidence. Contradicting evidence sends a validated lesson back to evaluation."""
        e = {"kind": kind, "ref": ref, "description": description, "stance": stance, "project": project}
        if kind not in EVIDENCE_KINDS or not str(ref).strip() or not str(description).strip():
            raise LearningError("BAD_EVIDENCE", "evidence needs a valid kind, ref and description")
        with db.transaction(self.conn):
            lesson = self.get("lessons", lesson_uid)
            euid = self._add_evidence_row(lesson_uid, e)
            if stance == "contradicts" and lesson["status"] == "validated":
                self._set(lesson_uid, {"status": "under_evaluation"}, "contradicting evidence " + euid, actor)
        return euid

    def _set(self, uid, changes, note, actor):
        lesson = self.get("lessons", uid)
        changes = dict(changes, version=lesson["version"] + 1, updated_at=self.studio.now_iso())
        sets = ", ".join(f"{k} = ?" for k in changes)
        self.conn.execute(f"UPDATE lessons SET {sets} WHERE uid = ?", (*changes.values(), uid))
        self._audit("lessons", uid, note, changes, actor)
        self._snapshot(uid, note, actor)

    def update_lesson(self, uid, changes: dict, note: str, actor="claude"):
        """Edit content fields -> new version. Editing an approved lesson removes its approval (re-approval needed)."""
        bad = set(changes) - set(UPDATABLE)
        if bad:
            raise LearningError("NOT_UPDATABLE", f"cannot change {sorted(bad)} here (scope/status have their own paths)")
        if not note.strip():
            raise LearningError("MISSING_FIELD", "a change note is required")
        enc = {k: (_j(sorted(set(v))) if k in ("tags", "stages", "characters") else v) for k, v in changes.items()}
        with db.transaction(self.conn):
            lesson = self.get("lessons", uid)
            if lesson["status"] in INACTIVE:
                raise LearningError("INACTIVE", f"{uid} is {lesson['status']}")
            if lesson["basis"] == "inferred" and (enc.get("confidence") == "high" or enc.get("criticality") == "critical"):
                raise LearningError("INFERRED_OVERCLAIM", "inferred lessons cannot be high-confidence or critical")
            if "statement" in changes or "category" in changes:
                st = changes.get("statement", lesson["statement"])
                cat = changes.get("category", lesson["category"])
                enc["fingerprint"] = self.fingerprint(st, lesson["scope"], json.loads(lesson["scope_ref"]), cat)
                enc["touches_protected"] = int(touches_protected(f"{lesson['title']} {st}"))
            if lesson["status"] == "approved":
                enc["status"] = "validated"
                note += " (owner approval cleared: content changed)"
            self._set(uid, enc, note, actor)
        return self.get("lessons", uid)

    def transition(self, uid, to_status, note, actor="claude"):
        if to_status in ("approved", "superseded"):
            raise LearningError("USE_DEDICATED_PATH", f"use owner_approve()/supersede() for '{to_status}'")
        with db.transaction(self.conn):
            lesson = self.get("lessons", uid)
            if to_status not in TRANSITIONS.get(lesson["status"], set()):
                raise LearningError("BAD_TRANSITION", f"{uid}: {lesson['status']} -> {to_status} not allowed")
            if lesson["status"] == "approved" and to_status in ("retired",):
                raise LearningError("OWNER_REQUIRED", "retiring an owner-approved lesson requires retire(..., confirmation)")
            if to_status == "validated":
                ev = self.evidence(uid)
                if not any(e["kind"] in VALIDATING_EVIDENCE and e["stance"] == "supports" for e in ev):
                    raise LearningError("NOT_VALIDATED",
                                        "validation needs supporting evidence beyond the original feedback "
                                        f"(one of {VALIDATING_EVIDENCE})")
                if lesson["proposed_correction"] and lesson["repair_uid"]:
                    rep = self.get("repairs", lesson["repair_uid"])
                    if not (rep["verified"] and rep["outcome"] == "succeeded"):
                        raise LearningError("CORRECTION_UNVERIFIED",
                                            "the proposed correction has not been verified to work")
            self._set(uid, {"status": to_status}, note, actor)
        return self.get("lessons", uid)

    def link_repair_result(self, lesson_uid, actor="claude"):
        """Copy the verified repair outcome onto the lesson (never assumed)."""
        with db.transaction(self.conn):
            lesson = self.get("lessons", lesson_uid)
            if not lesson["repair_uid"]:
                raise LearningError("NO_REPAIR", "lesson has no linked repair")
            rep = self.get("repairs", lesson["repair_uid"])
            if not rep["verified"]:
                raise LearningError("CORRECTION_UNVERIFIED", "repair not verified yet")
            self._set(lesson_uid, {"repair_result": rep["outcome"],
                                   "correction_verified": int(rep["outcome"] == "succeeded")}, "repair result", actor)
            kind = "repair_verified" if rep["outcome"] == "succeeded" else "repair_failed"
            self._add_evidence_row(lesson_uid, {"kind": kind, "ref": rep["uid"],
                                                "description": f"repair outcome: {rep['outcome']}",
                                                "stance": "supports" if kind == "repair_verified" else "contradicts"})
        return self.get("lessons", lesson_uid)

    # ---- owner-only decisions (console confirmation, bound to exact version)
    def approval_subject(self, uid):
        lesson = self.get("lessons", uid)
        return f"lesson-approve:{uid}:v{lesson['version']}:{lesson['fingerprint']}"

    def promotion_subject(self, uid, to_scope, to_scope_ref):
        lesson = self.get("lessons", uid)
        return f"lesson-promote:{uid}:v{lesson['version']}:{to_scope}:{_j(to_scope_ref)}"

    def _record_owner_decision(self, lesson, decision, confirmation, to_scope=None, to_scope_ref=None):
        try:
            self.conn.execute(
                "INSERT INTO lesson_owner_decisions(lesson_uid, lesson_version, decision, from_scope, to_scope, "
                "to_scope_ref, channel, operator, confirmation_nonce, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (lesson["uid"], lesson["version"], decision, lesson["scope"], to_scope,
                 _j(to_scope_ref) if to_scope_ref is not None else None, confirmation.channel, confirmation.operator,
                 confirmation.nonce, self.studio.now_iso()))
        except Exception as e:  # noqa: BLE001
            if "UNIQUE" in str(e):
                raise LearningError("REUSED", "this confirmation was already used")
            raise

    def owner_approve(self, uid, confirmation):
        """Owner approval of a VALIDATED lesson. Lessons touching protected rules go through change control."""
        with db.transaction(self.conn):
            lesson = self.get("lessons", uid)
            human.require(confirmation, self.approval_subject(uid))
            if lesson["touches_protected"]:
                raise LearningError("PROTECTED_CHANGE",
                                    "this lesson would change a protected control (SOP, rules, budget, approvals, script, "
                                    "claims). Lessons cannot do that; propose the exact rule change to the owner "
                                    "through change control instead")
            if lesson["status"] != "validated":
                raise LearningError("NOT_VALIDATED", "only validated lessons can be approved (evidence first, then owner)")
            self._record_owner_decision(lesson, "approve", confirmation)
            self._set(uid, {"status": "approved"}, f"owner approved ({confirmation.channel})", "owner")
        return self.get("lessons", uid)

    def owner_promote(self, uid, to_scope, to_scope_ref, confirmation):
        if to_scope == "performance":
            raise LearningError("PERFORMANCE_WITHOUT_METRICS", "performance knowledge comes only from metric evidence")
        with db.transaction(self.conn):
            lesson = self.get("lessons", uid)
            human.require(confirmation, self.promotion_subject(uid, to_scope, to_scope_ref))
            if lesson["status"] in INACTIVE:
                raise LearningError("INACTIVE", f"{uid} is {lesson['status']}")
            self._record_owner_decision(lesson, "promote_scope", confirmation, to_scope, to_scope_ref)
            fp = self.fingerprint(lesson["statement"], to_scope, to_scope_ref, lesson["category"])
            self._set(uid, {"scope": to_scope, "scope_ref": _j(to_scope_ref), "fingerprint": fp},
                      f"owner promoted scope {lesson['scope']} -> {to_scope}", "owner")
        return self.get("lessons", uid)

    def supersede(self, old_uid, new_uid, reason, confirmation=None, actor="claude"):
        with db.transaction(self.conn):
            old, new = self.get("lessons", old_uid), self.get("lessons", new_uid)
            if new["status"] in INACTIVE:
                raise LearningError("INACTIVE", f"replacement {new_uid} is {new['status']}")
            if old["status"] == "approved":
                human.require(confirmation, f"lesson-supersede:{old_uid}:v{old['version']}:{new_uid}")
            self._link(new_uid, old_uid, "supersedes", reason, actor)
            self._set(old_uid, {"status": "superseded", "superseded_by": new_uid}, f"superseded: {reason}", actor)
        return self.get("lessons", old_uid)

    def retire(self, uid, reason, confirmation=None, actor="claude"):
        with db.transaction(self.conn):
            lesson = self.get("lessons", uid)
            if lesson["status"] in INACTIVE:
                raise LearningError("INACTIVE", f"{uid} is already {lesson['status']}")
            if lesson["status"] == "approved":
                human.require(confirmation, f"lesson-retire:{uid}:v{lesson['version']}")
            self._set(uid, {"status": "retired", "retired_reason": reason}, f"retired: {reason}", actor)
        return self.get("lessons", uid)

    def _link(self, a, b, relation, note, detected_by):
        self.conn.execute("INSERT OR IGNORE INTO lesson_links(from_uid, to_uid, relation, note, detected_by, created_at) "
                          "VALUES (?,?,?,?,?,?)", (a, b, relation, note, detected_by, self.studio.now_iso()))
        self._audit("lesson_links", f"{a}->{b}", relation, {"note": note}, detected_by)

    def link(self, a, b, relation, note, actor="claude"):
        with db.transaction(self.conn):
            self.get("lessons", a)
            self.get("lessons", b)
            self._link(a, b, relation, note, actor)

    def resolve_conflict(self, a, b, resolution, actor):
        with db.transaction(self.conn):
            cur = self.conn.execute("UPDATE lesson_links SET resolved=1, resolution=? WHERE relation='conflicts_with' "
                                    "AND ((from_uid=? AND to_uid=?) OR (from_uid=? AND to_uid=?))", (resolution, a, b, b, a))
            if cur.rowcount == 0:
                raise LearningError("NOT_FOUND", "no such conflict")
            self._audit("lesson_links", f"{a}<->{b}", "resolve", {"resolution": resolution}, actor)

    def conflicts(self, uid=None, unresolved_only=True):
        q = "SELECT * FROM lesson_links WHERE relation='conflicts_with'"
        if unresolved_only:
            q += " AND resolved = 0"
        rows = [dict(r) for r in self.conn.execute(q)]
        return [r for r in rows if uid is None or uid in (r["from_uid"], r["to_uid"])]

    def list_lessons(self, status=None, scope=None):
        q, p = "SELECT * FROM lessons WHERE 1=1", []
        if status:
            q += " AND status = ?"
            p.append(status)
        if scope:
            q += " AND scope = ?"
            p.append(scope)
        return [dict(r) for r in self.conn.execute(q + " ORDER BY id", p)]

    # ------------------------------------------------------------------ tasks & applications
    def open_task(self, stage, context: dict, synthetic=False):
        self._guard_synthetic(synthetic)
        with db.transaction(self.conn):
            uid = self._insert("learning_tasks", {
                "created_at": self.studio.now_iso(), "closed_at": None, "synthetic": int(synthetic),
                "project": context.get("project"), "brand": context.get("brand"), "stage": stage,
                "context_json": _j(context), "status": "open"}, "claude")
        return uid

    def record_application(self, task_uid, lesson_uid, *, decision, influenced=None, exclusion_reason=None,
                           actor="claude"):
        """Record whether a retrieved lesson was applied (and what it influenced) or excluded (and why)."""
        if decision == "applied" and not (influenced or "").strip():
            raise LearningError("MISSING_FIELD", "say which instruction, decision or check the lesson influenced")
        if decision == "excluded" and not (exclusion_reason or "").strip():
            raise LearningError("MISSING_FIELD", "an excluded lesson needs a reason")
        if decision not in ("applied", "excluded"):
            raise LearningError("BAD_DECISION", "decision must be applied or excluded")
        with db.transaction(self.conn):
            cur = self.conn.execute("UPDATE lesson_applications SET decision=?, influenced=?, exclusion_reason=?, "
                                    "updated_at=? WHERE task_uid=? AND lesson_uid=?",
                                    (decision, influenced, exclusion_reason, self.studio.now_iso(), task_uid, lesson_uid))
            if cur.rowcount == 0:
                raise LearningError("NOT_RETRIEVED", f"{lesson_uid} was not retrieved for {task_uid}")
            self._audit("lesson_applications", f"{task_uid}:{lesson_uid}", decision,
                        {"influenced": influenced, "exclusion_reason": exclusion_reason}, actor)

    def record_recurrence(self, task_uid, lesson_uid, *, recurred: bool, ref, actor="claude"):
        with db.transaction(self.conn):
            cur = self.conn.execute("UPDATE lesson_applications SET recurred=?, recurrence_ref=?, updated_at=? "
                                    "WHERE task_uid=? AND lesson_uid=?",
                                    ("yes" if recurred else "no", ref, self.studio.now_iso(), task_uid, lesson_uid))
            if cur.rowcount == 0:
                raise LearningError("NOT_RETRIEVED", f"{lesson_uid} was not retrieved for {task_uid}")
            self._audit("lesson_applications", f"{task_uid}:{lesson_uid}", "recurrence",
                        {"recurred": recurred, "ref": ref}, actor)
            if recurred:
                self._add_evidence_row(lesson_uid, {"kind": "recurrence_check", "ref": ref, "stance": "contradicts",
                                                    "description": f"problem recurred despite lesson ({task_uid})"})
            else:
                self._add_evidence_row(lesson_uid, {"kind": "recurrence_check", "ref": ref, "stance": "supports",
                                                    "description": f"problem did not recur when applied ({task_uid})"})

    def applications(self, task_uid):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM lesson_applications WHERE task_uid = ? ORDER BY score DESC", (task_uid,))]

    def close_task(self, task_uid, actor="claude"):
        """Refuses to close while a CRITICAL retrieved lesson has no applied/excluded decision."""
        with db.transaction(self.conn):
            task = self.get("learning_tasks", task_uid)
            if task["status"] == "closed":
                return task
            pending = [dict(r) for r in self.conn.execute(
                "SELECT * FROM lesson_applications WHERE task_uid = ? AND decision = 'pending'", (task_uid,))]
            critical = [p["lesson_uid"] for p in pending if p["critical"]]
            if critical:
                raise LearningError("CRITICAL_LESSON_IGNORED",
                                    f"critical lessons not addressed: {critical}. Record applied or excluded (with reason).")
            now = self.studio.now_iso()
            for p in pending:
                self.conn.execute("UPDATE lesson_applications SET decision='excluded', exclusion_reason=?, updated_at=? "
                                  "WHERE id=?", ("task closed without a decision (non-critical)", now, p["id"]))
            self.conn.execute("UPDATE learning_tasks SET status='closed', closed_at=? WHERE uid=?", (now, task_uid))
            self._audit("learning_tasks", task_uid, "close", {"auto_excluded": [p["lesson_uid"] for p in pending]}, actor)
        return self.get("learning_tasks", task_uid)

    # ------------------------------------------------------------------ escalation into proposed checks
    def propose_checks(self, min_occurrences=2):
        """Turn recurring, well-established mistakes into PROPOSED deterministic checks. Never applies them."""
        created = []
        with db.transaction(self.conn):
            open_cats = {r["category"] for r in self.conn.execute(
                "SELECT category FROM check_proposals WHERE status IN ('proposed','accepted_by_owner')")}
            syn = "" if not self.production else " AND synthetic = 0"
            for r in self.conn.execute(
                    f"SELECT category, COUNT(*) AS n, COUNT(DISTINCT project || ':' || COALESCE(segment_index,'')) AS spots, "
                    f"group_concat(uid) AS uids FROM defects WHERE status != 'duplicate'{syn} GROUP BY category"):
                if r["n"] >= min_occurrences and r["spots"] >= min_occurrences and r["category"] not in open_cats:
                    created.append(self._propose(None, r["category"],
                                                 f"{r['n']} defects of category {r['category']} at {r['spots']} places",
                                                 f"Add a deterministic preflight/QC check for '{r['category']}' where "
                                                 "the defect is mechanically detectable", r["uids"].split(",")))
                    open_cats.add(r["category"])
            for r in self.conn.execute(
                    "SELECT a.lesson_uid, l.category, COUNT(*) AS n, group_concat(a.recurrence_ref) AS refs "
                    "FROM lesson_applications a JOIN lessons l ON l.uid = a.lesson_uid "
                    "WHERE a.decision='applied' AND a.recurred='yes' GROUP BY a.lesson_uid"):
                if r["category"] not in open_cats:
                    created.append(self._propose(r["lesson_uid"], r["category"],
                                                 f"problem recurred {r['n']}x although lesson {r['lesson_uid']} was applied",
                                                 "Instruction-level lesson is insufficient; propose an automated check "
                                                 "or a different reference strategy", (r["refs"] or "").split(",")))
                    open_cats.add(r["category"])
        return created

    def _propose(self, lesson_uid, category, reason, sketch, evidence):
        now = self.studio.now_iso()
        return self._insert("check_proposals", {
            "created_at": now, "updated_at": now, "synthetic": 0, "lesson_uid": lesson_uid, "category": category,
            "reason": reason, "rule_sketch": sketch, "evidence": _j(evidence), "status": "proposed"}, "system")

    def accept_check_proposal(self, uid, confirmation):
        """Owner accepts a proposed check for implementation (implementation still goes through code review/tests)."""
        with db.transaction(self.conn):
            prop = self.get("check_proposals", uid)
            human.require(confirmation, f"check-accept:{uid}:{prop['category']}")
            if prop["status"] != "proposed":
                raise LearningError("BAD_TRANSITION", f"{uid} is {prop['status']}")
            self.conn.execute("UPDATE check_proposals SET status='accepted_by_owner', updated_at=? WHERE uid=?",
                              (self.studio.now_iso(), uid))
            self._audit("check_proposals", uid, "accepted_by_owner", {"operator": confirmation.operator}, "owner")
        return self.get("check_proposals", uid)
