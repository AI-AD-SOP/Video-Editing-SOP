"""Quality-control reports (SOP Sections 11 and 13).

Statuses: PASS, FAIL, NOT_APPLICABLE, UNVERIFIED, REQUIRES_HUMAN_INSPECTION.
The overall outcome is COMPUTED from the checks; a caller cannot declare it.

    repair_required  any BLOCKER/MAJOR failure, or any claim/compliance failure (cannot be waived)
    incomplete       a required category is missing or UNVERIFIED (= "missing mandatory inspection")
    ready_for_owner  everything required is PASS / NOT_APPLICABLE / REQUIRES_HUMAN_INSPECTION;
                     MINOR failures and human-inspection items are listed for the owner

"ready_for_owner" is NOT approval. Only the owner can approve (studio approve).
"""

from dataclasses import dataclass, field

from .errors import StudioError

PASS, FAIL, NA, UNVERIFIED, HUMAN = "PASS", "FAIL", "NOT_APPLICABLE", "UNVERIFIED", "REQUIRES_HUMAN_INSPECTION"
STATUSES = (PASS, FAIL, NA, UNVERIFIED, HUMAN)
SEVERITIES = ("BLOCKER", "MAJOR", "MINOR")
METHODS = ("deterministic", "ai_judgment", "human")

READY, REPAIR, INCOMPLETE = "ready_for_owner", "repair_required", "incomplete"

POST_GENERATION_CATEGORIES = (
    "script_adherence", "character_consistency", "voice_consistency", "facial_expressions", "physical_realism",
    "wardrobe", "chronology", "product_appearance", "animation_style", "camera_continuity", "audience_engagement",
    "shot_pacing", "audio_sync", "visual_artifacts", "technical_properties", "segment_transitions",
    "repair_boundaries", "claim_accuracy",
)
UNWAIVABLE = ("claim_accuracy",)  # safety/compliance failures cannot be waived through segment approval


class QCReportInvalid(StudioError):
    """The QC report is malformed or misrepresents what was verified."""


@dataclass
class QCOutcome:
    result: str
    reasons: list = field(default_factory=list)
    human_inspection: list = field(default_factory=list)
    minor_issues: list = field(default_factory=list)


def evaluate_report(report: dict, expected_hash: str = None, categories=POST_GENERATION_CATEGORIES) -> QCOutcome:
    """Validate a QC report and compute its outcome. Raises QCReportInvalid for misrepresentation."""
    if not isinstance(report, dict):
        raise QCReportInvalid("QC_INVALID", "QC report must be an object")
    for key in ("schema_version", "content_sha256", "reviewer", "checks"):
        if key not in report:
            raise QCReportInvalid("QC_MISSING_FIELD", f"QC report lacks '{key}'")
    if expected_hash is not None and report["content_sha256"] != expected_hash:
        raise QCReportInvalid("QC_WRONG_VERSION", "QC report was made for different footage (hash mismatch)")
    checks = report["checks"]
    if not isinstance(checks, list) or not checks:
        raise QCReportInvalid("QC_MISSING_FIELD", "QC report has no checks")

    by_cat = {}
    for i, c in enumerate(checks, 1):
        ref = f"checks[{i}]"
        for key in ("check_id", "category", "status", "method", "evidence", "notes"):
            if key not in c:
                raise QCReportInvalid("QC_MISSING_FIELD", f"{ref} lacks '{key}'")
        if c["status"] not in STATUSES:
            raise QCReportInvalid("QC_BAD_STATUS", f"{ref} status must be one of {STATUSES}")
        if c["method"] not in METHODS:
            raise QCReportInvalid("QC_BAD_METHOD", f"{ref} method must be one of {METHODS}")
        if not isinstance(c["evidence"], list):
            raise QCReportInvalid("QC_MISSING_FIELD", f"{ref} evidence must be a list")
        if c["status"] in (PASS, FAIL) and not c["evidence"]:
            raise QCReportInvalid("QC_NO_EVIDENCE",
                                  f"{ref} ({c['category']}) is {c['status']} without evidence; record UNVERIFIED instead")
        if c["status"] == FAIL and c.get("severity") not in SEVERITIES:
            raise QCReportInvalid("QC_NO_SEVERITY", f"{ref} is FAIL and needs severity {SEVERITIES}")
        if c["status"] == NA and not str(c["notes"]).strip():
            raise QCReportInvalid("QC_NA_WITHOUT_REASON", f"{ref} is NOT_APPLICABLE and needs a reason in notes")
        by_cat.setdefault(c["category"], []).append(c)

    out = QCOutcome(result=READY)
    for cat in categories:
        items = by_cat.get(cat)
        if not items:
            out.reasons.append(f"{cat}: not checked")
            continue
        for c in items:
            if c["status"] == FAIL:
                if c["severity"] in ("BLOCKER", "MAJOR") or cat in UNWAIVABLE:
                    out.reasons.append(f"{cat}: {c['severity']} failure ({c['check_id']})")
                else:
                    out.minor_issues.append(f"{cat}: {c['notes']} ({c['check_id']})")
            elif c["status"] == UNVERIFIED:
                out.reasons.append(f"{cat}: UNVERIFIED ({c['check_id']})")
            elif c["status"] == HUMAN:
                out.human_inspection.append(f"{cat}: {c['notes']} ({c['check_id']})")

    has_fail = any(("failure" in r) for r in out.reasons)
    if has_fail:
        out.result = REPAIR
    elif out.reasons:
        out.result = INCOMPLETE

    declared = report.get("overall")
    if declared is not None:
        declared_up = str(declared).upper()
        if declared_up in ("PASS", "PASSED", READY.upper()) and out.result != READY:
            raise QCReportInvalid("UNVERIFIED_MARKED_PASSED",
                                  f"report declares '{declared}' but checks show '{out.result}': {out.reasons}")
    return out
