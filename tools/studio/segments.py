"""Segment approval state machine.

States:
    NOT_STARTED -> PLANNED -> GENERATING -> GENERATED -> QC_IN_PROGRESS -> AWAITING_APPROVAL -> APPROVED
                                  |                            |                 |
                                FAILED                CHANGES_REQUESTED <--------+
                                                              |
                                                          REPAIRING -> GENERATED ...

Core rules (enforced here, not just documented):
  * Segment N may start generating only when segments 1..N-1 are all *validly* approved.
  * "Validly approved" = state APPROVED + a human approval record for the exact current version
    + the footage file on disk still has the approved SHA-256 hash.
  * APPROVED can only be reached through approve(), which requires a HumanConfirmation.
  * Automated QC can move a segment to AWAITING_APPROVAL or CHANGES_REQUESTED, never to APPROVED.
  * Approved footage cannot be regenerated or overwritten; it must first be reopened by the owner.
"""

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from . import db, human
from .errors import ApprovedFootageProtected, GateBlocked, HumanConfirmationError, InvalidTransition

NOT_STARTED = "NOT_STARTED"
PLANNED = "PLANNED"
GENERATING = "GENERATING"
GENERATED = "GENERATED"
QC_IN_PROGRESS = "QC_IN_PROGRESS"
AWAITING_APPROVAL = "AWAITING_APPROVAL"
CHANGES_REQUESTED = "CHANGES_REQUESTED"
REPAIRING = "REPAIRING"
APPROVED = "APPROVED"
FAILED = "FAILED"

ALL_STATES = (NOT_STARTED, PLANNED, GENERATING, GENERATED, QC_IN_PROGRESS, AWAITING_APPROVAL,
              CHANGES_REQUESTED, REPAIRING, APPROVED, FAILED)

# Transitions allowed for automated code. APPROVED is deliberately absent: only approve() reaches it.
AUTOMATED_TRANSITIONS = {
    NOT_STARTED: {PLANNED},
    PLANNED: {PLANNED, GENERATING, REPAIRING},
    GENERATING: {GENERATED, FAILED},
    REPAIRING: {GENERATED, FAILED},
    GENERATED: {QC_IN_PROGRESS},
    QC_IN_PROGRESS: {AWAITING_APPROVAL, CHANGES_REQUESTED, FAILED},
    CHANGES_REQUESTED: {REPAIRING, PLANNED},
    FAILED: {GENERATING, REPAIRING, PLANNED},
    AWAITING_APPROVAL: set(),   # leaves only through a human decision
    APPROVED: set(),            # leaves only through reopen_approved() (human)
}
HUMAN_TRANSITIONS = {
    AWAITING_APPROVAL: {APPROVED, CHANGES_REQUESTED},
    APPROVED: {CHANGES_REQUESTED, APPROVED},   # APPROVED -> APPROVED = owner revalidation (SOP 12)
}


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def make_read_only(path: Path) -> None:
    os.chmod(path, stat.S_IREAD)


def make_writable(path: Path) -> None:
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)


@dataclass(frozen=True)
class SegmentInfo:
    id: int
    project: str
    index: int
    state: str
    current_version: int
    approved_version: int
    approved_hash: str
    last_error: str


class SegmentManager:
    def __init__(self, studio):
        self.studio = studio
        self.conn = studio.conn

    # ---------------------------------------------------------------- setup
    def create_project(self, name: str) -> None:
        if not name or any(c in name for c in '\\/:*?"<>|') or name.strip() != name:
            raise InvalidTransition("BAD_NAME", f"Invalid project name: {name!r}")
        with db.transaction(self.conn):
            self.conn.execute(
                "INSERT OR IGNORE INTO projects(name, created_at) VALUES (?, ?)", (name, self.studio.now_iso())
            )

    def _project_id(self, project: str) -> int:
        row = self.conn.execute("SELECT id FROM projects WHERE name = ?", (project,)).fetchone()
        if row is None:
            raise InvalidTransition("NO_SUCH_PROJECT", f"Project '{project}' does not exist.")
        return row["id"]

    def add_segments(self, project: str, count: int) -> None:
        pid = self._project_id(project)
        with db.transaction(self.conn):
            existing = self.conn.execute(
                "SELECT COALESCE(MAX(idx), 0) AS m FROM segments WHERE project_id = ?", (pid,)
            ).fetchone()["m"]
            for i in range(existing + 1, existing + count + 1):
                self.conn.execute(
                    "INSERT INTO segments(project_id, idx, state, updated_at) VALUES (?,?,?,?)",
                    (pid, i, NOT_STARTED, self.studio.now_iso()),
                )

    # ---------------------------------------------------------------- reading
    def get(self, project: str, index: int) -> SegmentInfo:
        row = self.conn.execute(
            "SELECT s.*, p.name AS project FROM segments s JOIN projects p ON p.id = s.project_id "
            "WHERE p.name = ? AND s.idx = ?",
            (project, index),
        ).fetchone()
        if row is None:
            raise InvalidTransition("NO_SUCH_SEGMENT", f"Segment {index} of '{project}' does not exist.")
        return SegmentInfo(row["id"], row["project"], row["idx"], row["state"], row["current_version"],
                           row["approved_version"], row["approved_hash"], row["last_error"])

    def list(self, project: str):
        pid = self._project_id(project)
        rows = self.conn.execute("SELECT idx FROM segments WHERE project_id = ? ORDER BY idx", (pid,)).fetchall()
        return [self.get(project, r["idx"]) for r in rows]

    def version(self, seg: SegmentInfo, version_no: int):
        return self.conn.execute(
            "SELECT * FROM segment_versions WHERE segment_id = ? AND version_no = ?", (seg.id, version_no)
        ).fetchone()

    def abs_path(self, stored: str) -> Path:
        p = Path(stored)
        return p if p.is_absolute() else self.studio.root / p

    def latest_qc(self, seg: SegmentInfo):
        return self.conn.execute(
            "SELECT * FROM qc_reports WHERE segment_id = ? AND version_no = ? ORDER BY id DESC LIMIT 1",
            (seg.id, seg.current_version),
        ).fetchone()

    def history(self, project: str, index: int):
        seg = self.get(project, index)
        return {
            "states": [dict(r) for r in self.conn.execute(
                "SELECT * FROM state_log WHERE segment_id = ? ORDER BY id", (seg.id,))],
            "versions": [dict(r) for r in self.conn.execute(
                "SELECT * FROM segment_versions WHERE segment_id = ? ORDER BY version_no", (seg.id,))],
            "decisions": [dict(r) for r in self.conn.execute(
                "SELECT * FROM human_decisions WHERE segment_id = ? ORDER BY id", (seg.id,))],
        }

    # ---------------------------------------------------------------- approval validity
    def approval_status(self, project: str, index: int):
        """Return (is_validly_approved, reason). Checks the database AND the file on disk."""
        seg = self.get(project, index)
        if seg.state != APPROVED:
            return False, f"segment {index} is {seg.state}, not APPROVED"
        if not seg.approved_version or seg.approved_version != seg.current_version:
            return False, f"segment {index}: approved version does not match current version"
        decision = self.conn.execute(
            "SELECT * FROM human_decisions WHERE segment_id = ? ORDER BY id DESC LIMIT 1", (seg.id,)
        ).fetchone()
        if (decision is None or decision["decision"] != "approved"
                or decision["version_no"] != seg.approved_version
                or decision["content_hash"] != seg.approved_hash):
            return False, f"segment {index}: no matching human approval record"
        ver = self.version(seg, seg.approved_version)
        if ver is None or ver["content_hash"] != seg.approved_hash:
            return False, f"segment {index}: version record does not match approval"
        path = self.abs_path(ver["file_path"])
        if not path.is_file():
            return False, f"segment {index}: approved footage file is missing ({ver['file_path']})"
        if file_sha256(path) != seg.approved_hash:
            return False, f"segment {index}: approved footage file was modified on disk"
        # Owner decision OD-007: a modified earlier segment makes EVERY later approval potentially affected.
        # Each later segment approved before that earlier version was approved needs owner revalidation.
        for earlier in range(1, index):
            pred = self.get(project, earlier)
            if not pred.approved_version:
                continue
            row = self.conn.execute(
                "SELECT MIN(id) AS first_id FROM human_decisions WHERE segment_id = ? AND decision = 'approved' "
                "AND version_no = ? AND content_hash = ?",
                (pred.id, pred.approved_version, pred.approved_hash),
            ).fetchone()
            if row["first_id"] is not None and decision["id"] < row["first_id"]:
                return False, (f"segment {index}: approved before segment {earlier}'s current version was approved; "
                               "the owner must revalidate this segment and its transitions (studio approve)")
        return True, "approved"

    def basis_version(self, project: str, index: int):
        """The version the next clip continues from: the approved one or, when the owner said to make all the clips
        first (OD-088), the newest take. None when there is neither."""
        seg = self.get(project, index)
        if seg.approved_version:
            return self.version(seg, seg.approved_version)
        if seg.current_version and human.all_clips_first(self.studio.root, project):
            return self.version(seg, seg.current_version)
        return None

    def previous_ready(self, project: str, index: int):
        """(ok, reason): may a later segment be generated after this one? Validly approved, or (OD-088) filmed and
        unchanged on disk. An APPROVED segment whose approval is no longer valid never counts as ready."""
        ok, why = self.approval_status(project, index)
        if ok or self.get(project, index).state == APPROVED:
            return ok, why
        ver = self.basis_version(project, index)
        if ver is None:
            return False, why
        path = self.abs_path(ver["file_path"])
        if not path.is_file() or file_sha256(path) != ver["content_hash"]:
            return False, f"segment {index}: footage file is missing or was modified on disk"
        return True, f"segment {index}: filmed, not approved yet (all clips first, OD-088)"

    def affected_by_change(self, project: str, index: int):
        """Later segments whose approval must be revalidated because an earlier segment changed (OD-007)."""
        return [s.index for s in self.list(project) if s.index > index and self.needs_revalidation(project, s.index)]

    def needs_revalidation(self, project: str, index: int) -> bool:
        seg = self.get(project, index)
        if seg.state != APPROVED:
            return False
        ok, why = self.approval_status(project, index)
        return (not ok) and "revalidate" in why

    def assert_can_generate(self, project: str, index: int) -> SegmentInfo:
        """THE approval gate. Raises GateBlocked unless this segment may start (re)generating now."""
        seg = self.get(project, index)
        if seg.state == APPROVED:
            raise ApprovedFootageProtected(
                "APPROVED_FOOTAGE_PROTECTED",
                f"Segment {index} is approved. The owner must reopen it before it can be regenerated.",
            )
        if seg.state not in (PLANNED, FAILED, CHANGES_REQUESTED):
            raise GateBlocked("WRONG_STATE", f"Segment {index} is {seg.state}; it cannot start generating now.")
        for prev in range(1, index):
            ok, why = self.previous_ready(project, prev)
            if not ok:
                raise GateBlocked(
                    "PREVIOUS_NOT_APPROVED",
                    f"Segment {index} is locked: {why}. The owner must approve it first.",
                )
        return seg

    # ---------------------------------------------------------------- state changes
    def _set_state(self, seg: SegmentInfo, to_state: str, actor: str, note: str = "", *, human_ok=False, **fields):
        allowed = set(AUTOMATED_TRANSITIONS.get(seg.state, set()))
        if human_ok:
            allowed |= HUMAN_TRANSITIONS.get(seg.state, set())
        if to_state not in allowed:
            raise InvalidTransition(
                "INVALID_TRANSITION", f"Segment {seg.index}: {seg.state} -> {to_state} is not allowed ({actor})."
            )
        fields.update(state=to_state, updated_at=self.studio.now_iso())
        sets = ", ".join(f"{k} = ?" for k in fields)
        cur = self.conn.execute(
            f"UPDATE segments SET {sets} WHERE id = ? AND state = ?", (*fields.values(), seg.id, seg.state)
        )
        if cur.rowcount != 1:
            raise InvalidTransition("CONCURRENT_CHANGE", f"Segment {seg.index} changed while updating; try again.")
        self.conn.execute(
            "INSERT INTO state_log(segment_id, from_state, to_state, actor, note, created_at) VALUES (?,?,?,?,?,?)",
            (seg.id, seg.state, to_state, actor, note[:2000], self.studio.now_iso()),
        )

    def mark_planned(self, project: str, index: int, note: str = "") -> None:
        with db.transaction(self.conn):
            self._set_state(self.get(project, index), PLANNED, "system", note)

    def begin_generation(self, project: str, index: int) -> str:
        """Gate check + move to GENERATING (first footage) or REPAIRING (replacing earlier footage)."""
        with db.transaction(self.conn):
            seg = self.assert_can_generate(project, index)
            target = REPAIRING if seg.current_version > 0 else GENERATING
            self._set_state(seg, target, "system", "generation started")
            return target

    def next_version_no(self, project: str, index: int) -> int:
        return self.get(project, index).current_version + 1

    def footage_path(self, project: str, index: int, version_no: int, ext: str = ".mp4") -> Path:
        return self.studio.root / "projects" / project / "footage" / f"seg-{index:02d}" / f"v{version_no}{ext}"

    def mark_generation_failed(self, project: str, index: int, error: str) -> None:
        with db.transaction(self.conn):
            self._set_state(self.get(project, index), FAILED, "system", error, last_error=error[:2000])

    def register_generated_version(self, project: str, index: int, file_path, transaction_id=None) -> int:
        """Record new footage as a new version. Never overwrites an existing version or approved footage."""
        path = Path(file_path)
        with db.transaction(self.conn):
            seg = self.get(project, index)
            if seg.state == APPROVED:
                raise ApprovedFootageProtected("APPROVED_FOOTAGE_PROTECTED", "Approved segments cannot get new footage.")
            if seg.state not in (GENERATING, REPAIRING):
                raise InvalidTransition("WRONG_STATE", f"Segment {index} is {seg.state}, not generating.")
            if not path.is_file():
                raise InvalidTransition("NO_FILE", f"Footage file not found: {path}")
            try:
                stored = str(path.resolve().relative_to(self.studio.root.resolve()))
            except ValueError:
                stored = str(path.resolve())
            if self.conn.execute("SELECT 1 FROM segment_versions WHERE file_path = ?", (stored,)).fetchone():
                raise ApprovedFootageProtected("FILE_ALREADY_REGISTERED", f"{stored} already belongs to a version.")
            version_no = seg.current_version + 1
            self.conn.execute(
                "INSERT INTO segment_versions(segment_id, version_no, file_path, content_hash, transaction_id, "
                "created_at) VALUES (?,?,?,?,?,?)",
                (seg.id, version_no, stored, file_sha256(path), transaction_id, self.studio.now_iso()),
            )
            self._set_state(seg, GENERATED, "system", f"version {version_no} registered", current_version=version_no)
            return version_no

    def start_qc(self, project: str, index: int) -> None:
        with db.transaction(self.conn):
            self._set_state(self.get(project, index), QC_IN_PROGRESS, "automated-qc")

    def can_requalify(self, project: str, index: int) -> bool:
        """True when the segment is CHANGES_REQUESTED only because AUTOMATED QC said so for its CURRENT version (e.g.
        defects later rejected with evidence). A person's request for changes is never requalified."""
        seg = self.get(project, index)
        # AWAITING_APPROVAL too: automated QC may withdraw its own "ready" when a defect is confirmed after the
        # presentation (Reunion SEG10 v2); the re-run can only move the segment toward repair, never past approval
        if seg.state not in (CHANGES_REQUESTED, AWAITING_APPROVAL):
            return False
        last = self.conn.execute("SELECT actor, created_at FROM state_log WHERE segment_id=? AND to_state=? ORDER BY id "
                                 "DESC LIMIT 1", (seg.id, seg.state)).fetchone()
        ver = self.version(seg, seg.current_version)
        if last is None or last["actor"] != "automated-qc" or ver is None or last["created_at"] < ver["created_at"]:
            return False
        human = self.conn.execute("SELECT 1 FROM human_decisions WHERE segment_id=? AND version_no=?",
                                  (seg.id, seg.current_version)).fetchone()
        return human is None

    def requalify_qc(self, project: str, index: int) -> None:
        """Re-run QC on the same version after an automated CHANGES_REQUESTED (never after a human one)."""
        with db.transaction(self.conn):
            if not self.can_requalify(project, index):
                raise InvalidTransition("NOT_REQUALIFIABLE", "only an automated-QC changes request on the current "
                                        "version can be re-checked; a person's request for changes stands")
            self._force_requalify(self.get(project, index))

    def _force_requalify(self, seg):
        cur = self.conn.execute("UPDATE segments SET state=?, updated_at=? WHERE id=? AND state=?",
                                (QC_IN_PROGRESS, self.studio.now_iso(), seg.id, seg.state))
        if cur.rowcount != 1:
            raise InvalidTransition("CONCURRENT_CHANGE", f"Segment {seg.index} changed while updating; try again.")
        self.conn.execute(
            "INSERT INTO state_log(segment_id, from_state, to_state, actor, note, created_at) VALUES (?,?,?,?,?,?)",
            (seg.id, seg.state, QC_IN_PROGRESS, "automated-qc",
             "re-QC of the same version after an automated QC outcome", self.studio.now_iso()))

    def record_qc(self, project: str, index: int, report: dict):
        """Store a QC report and act on its COMPUTED outcome (see studio.qc).

        ready_for_owner -> AWAITING_APPROVAL (never APPROVED)
        repair_required -> CHANGES_REQUESTED
        incomplete      -> stays QC_IN_PROGRESS (unverified checks are not passes)
        Raises QCReportInvalid if the report is malformed, made for other footage, or overstates results.
        """
        from . import qc

        with db.transaction(self.conn):
            seg = self.get(project, index)
            if seg.state != QC_IN_PROGRESS:
                raise InvalidTransition("WRONG_STATE", f"Segment {index} is {seg.state}, not in QC.")
            ver = self.version(seg, seg.current_version)
            outcome = qc.evaluate_report(report, expected_hash=ver["content_hash"])
            self.conn.execute(
                "INSERT INTO qc_reports(segment_id, version_no, passed, report_json, created_at) VALUES (?,?,?,?,?)",
                (seg.id, seg.current_version, int(outcome.result == qc.READY),
                 json.dumps({"report": report, "outcome": outcome.__dict__}, default=str), self.studio.now_iso()),
            )
            if outcome.result == qc.READY:
                self._set_state(seg, AWAITING_APPROVAL, "automated-qc", "QC ready for owner review")
            elif outcome.result == qc.REPAIR:
                self._set_state(seg, CHANGES_REQUESTED, "automated-qc", "; ".join(outcome.reasons))
            return outcome

    # ---------------------------------------------------------------- human decisions
    @staticmethod
    def decision_subject(action: str, project: str, index: int, version_no: int, content_hash: str) -> str:
        return f"{action}:{project}:{index}:v{version_no}:{content_hash}"

    def review_target(self, project: str, index: int):
        """What the owner is looking at: (segment, version row). Used to build the confirmation subject."""
        seg = self.get(project, index)
        ver = self.version(seg, seg.current_version) if seg.current_version else None
        return seg, ver

    def _human_decision(self, project, index, version_no, content_hash, confirmation, action, to_state,
                        decision, notes, allowed_from):
        with db.transaction(self.conn):
            seg = self.get(project, index)
            if seg.state not in allowed_from:
                raise InvalidTransition("WRONG_STATE", f"Segment {index} is {seg.state}; cannot {action} now.")
            if version_no != seg.current_version:
                raise HumanConfirmationError(
                    "STALE_VERSION",
                    f"You reviewed version {version_no}, but the current version is {seg.current_version}.",
                )
            ver = self.version(seg, version_no)
            if ver is None or ver["content_hash"] != content_hash:
                raise HumanConfirmationError("HASH_MISMATCH", "The reviewed footage does not match the stored version.")
            if file_sha256(self.abs_path(ver["file_path"])) != content_hash:
                raise HumanConfirmationError("FILE_CHANGED", "The footage file changed after it was registered.")
            if action == "approve":   # Phase 9 QC gate: open blocking defects stop ordinary progression
                blockers = self.conn.execute(
                    "SELECT uid, description FROM qc_defects WHERE project=? AND segment_index=? AND version_no=? AND "
                    "status='open' AND severity IN ('critical','major') AND (verification='confirmed' OR "
                    "(mandatory=1 AND verification IN ('suspected','hypothesis')))", (project, index, version_no)).fetchall()
                if blockers:
                    raise GateBlocked("QC_DEFECTS_OPEN", "Open blocking QC defects: " + "; ".join(
                        f"{b['uid']} {b['description'][:80]}" for b in blockers) + ". Repair them, or (owner) resolve "
                        "them with `studio inspect defect-resolve` before approving.")
            human.require(confirmation, self.decision_subject(action, project, index, version_no, content_hash))
            if self.conn.execute(
                "SELECT 1 FROM human_decisions WHERE confirmation_nonce = ?", (confirmation.nonce,)
            ).fetchone():
                raise HumanConfirmationError("REUSED", "This confirmation was already used.")
            self.conn.execute(
                "INSERT INTO human_decisions(segment_id, version_no, content_hash, decision, notes, channel, operator, "
                "confirmation_nonce, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (seg.id, version_no, content_hash, decision, notes, confirmation.channel, confirmation.operator,
                 confirmation.nonce, self.studio.now_iso()),
            )
            extra = {}
            if to_state == APPROVED:
                extra = {"approved_version": version_no, "approved_hash": content_hash}
            else:
                extra = {"approved_version": None, "approved_hash": None}
            self._set_state(seg, to_state, f"owner ({confirmation.channel})", notes or decision, human_ok=True, **extra)
            return ver

    def approve(self, project: str, index: int, version_no: int, content_hash: str, confirmation) -> None:
        """Approve the current version (from AWAITING_APPROVAL), or revalidate an approved segment whose
        earlier neighbour changed (APPROVED but needs_revalidation)."""
        allowed = [AWAITING_APPROVAL]
        if self.needs_revalidation(project, index):
            allowed.append(APPROVED)
        ver = self._human_decision(project, index, version_no, content_hash, confirmation, "approve", APPROVED,
                                   "approved", "", tuple(allowed))
        make_read_only(self.abs_path(ver["file_path"]))  # extra protection on disk

    def request_changes(self, project, index, version_no, content_hash, confirmation, notes: str) -> None:
        self._human_decision(project, index, version_no, content_hash, confirmation, "request-changes",
                             CHANGES_REQUESTED, "changes_requested", notes, (AWAITING_APPROVAL,))

    def owner_feedback_changes(self, project, index, note) -> None:
        """Chat-first workflow: the owner's recorded feedback on a segment still in QC (only human checks pending)
        moves it to CHANGES_REQUESTED. Never approves anything."""
        with db.transaction(self.conn):
            seg = self.get(project, index)
            if seg.state != QC_IN_PROGRESS:
                raise InvalidTransition("WRONG_STATE", f"Segment {index} is {seg.state}")
            self._set_state(seg, CHANGES_REQUESTED, "owner feedback (chat)", note)

    def reopen_approved(self, project, index, version_no, content_hash, confirmation, reason: str) -> None:
        """Owner withdraws an approval so the segment can be modified. Later segments lock again."""
        self._human_decision(project, index, version_no, content_hash, confirmation, "reopen",
                             CHANGES_REQUESTED, "reopened", reason, (APPROVED,))
