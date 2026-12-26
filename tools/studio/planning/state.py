"""Persistent planning state: plan versions + fingerprints, stage checkpoints, review records, owner plan approval.

Everything a new session needs to resume is in the database and the project files; `plan_status()` reconstructs it.
Owner approval of the creative plan reuses the existing console confirmation (studio.human) and is bound to the
exact plan fingerprint and approved-asset fingerprint. Any material change invalidates it. Phase 7 will make a valid
approval a mandatory gate before paid generation.
"""

import hashlib
import json
from pathlib import Path

from .. import db, human
from ..errors import StudioError

STAGES = ("intake", "knowledge_retrieval", "script_analysis", "creative_direction", "style_bible", "character_bible",
          "character_development", "chronology", "environment_bible", "product_bible", "audio_bible", "scene_plan",
          "shot_plan", "segment_plan", "transition_plan", "deterministic_validation", "review_A", "review_B",
          "review_C", "review_D", "review_E", "review_F", "review_G", "refinement", "render", "compile_briefs",
          "creative_overview", "owner_plan_approval")
REVIEW_PASSES = {"A": "script accuracy", "B": "narrative and logical coherence", "C": "cinematic quality",
                 "D": "advertising engagement", "E": "continuity", "F": "production feasibility",
                 "G": "advertising claims"}
MAX_REVIEW_ITERATIONS = 3


class PlanningError(StudioError):
    pass


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def plan_fingerprint(plan: dict) -> str:
    return hashlib.sha256(canonical(plan).encode()).hexdigest()


def assets_fingerprint(manifest: dict) -> str:
    rows = sorted((a["asset_id"], a["sha256"], a["approval_status"], a.get("version")) for a in manifest.get("assets", []))
    return hashlib.sha256(canonical(rows).encode()).hexdigest()


def project_dir(studio, project) -> Path:
    p = Path(studio.root) / "projects" / project
    if not (p / "project.json").is_file():
        raise PlanningError("NO_SUCH_PROJECT", f"projects/{project}/project.json not found")
    return p


def load(pdir: Path, rel: str):
    path = pdir / rel
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def record_plan_version(studio, project, *, note, authored_by, synthetic=False):
    """Snapshot the current plan/shot-plan.json as a numbered version with fingerprints."""
    pdir = project_dir(studio, project)
    plan = load(pdir, "plan/shot-plan.json")
    if plan is None:
        raise PlanningError("NO_PLAN", "plan/shot-plan.json not found")
    ledger, manifest = load(pdir, "script/ledger.json"), load(pdir, "assets/manifest.json") or {"assets": []}
    last = studio.conn.execute("SELECT MAX(version) FROM plan_versions WHERE project=?", (project,)).fetchone()[0] or 0
    if plan.get("plan_version") != last + 1:
        raise PlanningError("PLAN_VERSION", f"plan_version must be {last + 1} (found {plan.get('plan_version')}); "
                                            "versions are never overwritten")
    with db.transaction(studio.conn):
        studio.conn.execute(
            "INSERT INTO plan_versions(project, version, plan_sha256, ledger_sha256, assets_sha256, note, authored_by, "
            "synthetic, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (project, plan["plan_version"], plan_fingerprint(plan), (ledger or {}).get("source_sha256"),
             assets_fingerprint(manifest), note, authored_by, int(synthetic), studio.now_iso()))
    return plan["plan_version"]


def current_version(studio, project):
    row = studio.conn.execute("SELECT * FROM plan_versions WHERE project=? ORDER BY version DESC LIMIT 1",
                              (project,)).fetchone()
    return dict(row) if row else None


def set_stage(studio, project, version, stage, status, detail=None):
    if stage not in STAGES:
        raise PlanningError("BAD_STAGE", f"unknown planning stage {stage}")
    with db.transaction(studio.conn):
        studio.conn.execute(
            "INSERT INTO planning_stages(project, plan_version, stage, status, detail, updated_at) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(project, plan_version, stage) DO UPDATE SET status=excluded.status, detail=excluded.detail, "
            "updated_at=excluded.updated_at", (project, version, stage, status, detail, studio.now_iso()))


def stages(studio, project, version):
    rows = {r["stage"]: dict(r) for r in studio.conn.execute(
        "SELECT * FROM planning_stages WHERE project=? AND plan_version=?", (project, version))}
    return {s: rows.get(s, {"status": "pending"}) for s in STAGES}


def record_review(studio, project, *, review_pass, reviewer_type, reviewer_id, result, findings):
    if review_pass not in REVIEW_PASSES:
        raise PlanningError("BAD_PASS", f"review pass must be one of {list(REVIEW_PASSES)}")
    cur = current_version(studio, project)
    if cur is None:
        raise PlanningError("NO_PLAN_VERSION", "record a plan version before reviewing it")
    n = studio.conn.execute("SELECT COUNT(*) FROM plan_reviews WHERE project=? AND review_pass=?",
                            (project, review_pass)).fetchone()[0]
    with db.transaction(studio.conn):
        uid = f"REV-{studio.conn.execute('SELECT COALESCE(MAX(id),0)+1 FROM plan_reviews').fetchone()[0]:05d}"
        studio.conn.execute(
            "INSERT INTO plan_reviews(uid, project, plan_version, plan_sha256, review_pass, reviewer_type, reviewer_id, "
            "result, findings_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (uid, project, cur["version"], cur["plan_sha256"], review_pass, reviewer_type, reviewer_id, result,
             canonical(findings), studio.now_iso()))
    set_stage(studio, project, cur["version"], f"review_{review_pass}",
              "completed" if result == "pass" else ("blocked" if result == "blocked" else "in_progress"),
              f"{result} ({reviewer_type}:{reviewer_id}); iteration {n + 1}")
    return uid


def reviews(studio, project, version=None):
    q, p = "SELECT * FROM plan_reviews WHERE project=?", [project]
    if version is not None:
        q += " AND plan_version=?"
        p.append(version)
    return [dict(r) for r in studio.conn.execute(q + " ORDER BY id", p)]


def ledger_fingerprint(pdir: Path) -> str:
    """The locked script ledger (exact lines, speakers, order) plus the fingerprint of the original script file."""
    return hashlib.sha256(canonical(load(pdir, "script/ledger.json") or {}).encode()).hexdigest()


def settings_fingerprint(pdir: Path) -> str:
    """Approved project settings, owner-approved exceptions and the SOP binding."""
    p = load(pdir, "project.json") or {}
    return hashlib.sha256(canonical({k: p.get(k) for k in ("settings", "settings_exceptions", "sop_id", "sop_version",
                                                           "sop_sha256", "brand")}).encode()).hexdigest()


def approval_subject(project, version, plan_sha, assets_sha, ledger_sha, settings_sha):
    return f"plan-approve:{project}:v{version}:{plan_sha}:{assets_sha}:{ledger_sha}:{settings_sha}"


def current_approval_subject(studio, project):
    """The exact subject the owner confirms for the current plan version, assets, script ledger and settings."""
    pdir = project_dir(studio, project)
    cur = current_version(studio, project)
    if cur is None:
        raise PlanningError("NO_PLAN_VERSION", "no recorded plan version")
    return approval_subject(project, cur["version"], cur["plan_sha256"], assets_fingerprint(load(pdir, "assets/manifest.json")),
                            ledger_fingerprint(pdir), settings_fingerprint(pdir))


def approve_plan(studio, project, confirmation, *, decision="approved", notes=None):
    """OWNER ONLY. Records approval of the CURRENT plan version + approved-asset set + script ledger + settings."""
    pdir = project_dir(studio, project)
    cur = current_version(studio, project)
    if cur is None:
        raise PlanningError("NO_PLAN_VERSION", "no recorded plan version")
    plan = load(pdir, "plan/shot-plan.json")
    if plan_fingerprint(plan) != cur["plan_sha256"]:
        raise PlanningError("PLAN_CHANGED", "plan file differs from its recorded version; record a new version first")
    assets = assets_fingerprint(load(pdir, "assets/manifest.json"))
    ledger_sha, settings_sha = ledger_fingerprint(pdir), settings_fingerprint(pdir)
    human.require(confirmation, approval_subject(project, cur["version"], cur["plan_sha256"], assets, ledger_sha,
                                                 settings_sha))
    ready = readiness(studio, project)
    if decision == "approved" and ready["blocking_for_approval"]:
        raise PlanningError("NOT_READY_FOR_APPROVAL", "; ".join(ready["blocking_for_approval"]))
    try:
        with db.transaction(studio.conn):
            studio.conn.execute(
                "INSERT INTO plan_approvals(project, plan_version, plan_sha256, assets_sha256, decision, notes, channel, "
                "operator, confirmation_nonce, created_at, ledger_sha256, settings_sha256) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (project, cur["version"], cur["plan_sha256"], assets, decision, notes, confirmation.channel,
                 confirmation.operator, confirmation.nonce, studio.now_iso(), ledger_sha, settings_sha))
    except Exception as e:  # noqa: BLE001
        if "UNIQUE" in str(e):
            raise PlanningError("REUSED", "this confirmation was already used")
        raise
    set_stage(studio, project, cur["version"], "owner_plan_approval", "completed" if decision == "approved" else "blocked",
              decision)


def plan_policy(root):
    """'automated_production_readiness' (OD-012, chat-first workflow) or 'owner_approval' (the earlier OD-003 rule).
    Read from the studio's config/owner_decisions.json, falling back to the main project's copy."""
    import json as _json
    from .. import DEFAULT_ROOT
    for base in (Path(root), Path(DEFAULT_ROOT)):
        f = base / "config" / "owner_decisions.json"
        if f.is_file():
            ds = _json.loads(f.read_text(encoding="utf-8")).get("decisions", [])
            for d in ds:
                if d.get("topic") == "creative_plan_approval_policy" and d.get("status") == "active":
                    return d.get("policy", "owner_approval")
            return "owner_approval"
    return "owner_approval"


def record_production_readiness(studio, project, *, decided_by="claude-controller"):
    """OD-012: the INTERNAL decision that the current plan is ready for production. Not a human approval and never
    recorded as one. Requires: a recorded current plan version, no BLOCKER/MAJOR validation issue, every review pass
    A-G passed for this version, and a current rendered mega context. Bound to the plan, assets, script ledger and
    settings fingerprints, so any change makes it stale."""
    import json as _json
    pdir = project_dir(studio, project)
    cur = current_version(studio, project)
    if cur is None:
        raise PlanningError("NO_PLAN_VERSION", "no recorded plan version")
    ready = readiness(studio, project)
    if ready["blocking_for_approval"]:
        raise PlanningError("NOT_READY", "; ".join(ready["blocking_for_approval"]))
    basis = {"policy": "OD-012 automated production readiness", "plan_version": cur["version"],
             "reviews": [r["uid"] for r in reviews(studio, project, cur["version"]) if r["result"] == "pass"],
             "validation": "no BLOCKER/MAJOR issues", "note": "internal readiness decision; not an owner approval"}
    with db.transaction(studio.conn):
        studio.conn.execute(
            "INSERT INTO plan_readiness_decisions(created_at, project, plan_version, plan_sha256, assets_sha256, "
            "ledger_sha256, settings_sha256, decided_by, basis_json) VALUES (?,?,?,?,?,?,?,?,?)",
            (studio.now_iso(), project, cur["version"], cur["plan_sha256"],
             assets_fingerprint(load(pdir, "assets/manifest.json")), ledger_fingerprint(pdir), settings_fingerprint(pdir),
             decided_by, _json.dumps(basis)))
    set_stage(studio, project, cur["version"], "owner_plan_approval", "completed",
              "automated production readiness (OD-012); the owner does not approve the plan")
    return basis


def readiness_status(studio, project):
    """(valid, reason) for the latest internal production-readiness decision."""
    pdir = project_dir(studio, project)
    row = studio.conn.execute("SELECT * FROM plan_readiness_decisions WHERE project=? ORDER BY id DESC LIMIT 1",
                              (project,)).fetchone()
    if row is None:
        return False, "no production-readiness decision for the current plan (Claude runs `studio plan ready`)"
    plan = load(pdir, "plan/shot-plan.json")
    if plan is None or plan_fingerprint(plan) != row["plan_sha256"]:
        return False, "the plan changed after the readiness decision; re-validate and decide again"
    if assets_fingerprint(load(pdir, "assets/manifest.json")) != row["assets_sha256"]:
        return False, "assets changed after the readiness decision; re-validate and decide again"
    if row["ledger_sha256"] != ledger_fingerprint(pdir) or row["settings_sha256"] != settings_fingerprint(pdir):
        return False, "the script ledger or settings changed after the readiness decision"
    return True, f"production-ready v{row['plan_version']} (automated validation, OD-012)"


def plan_approval_status(studio, project):
    """(valid, reason). Under OD-012 a current internal production-readiness decision suffices; a valid owner plan
    approval (the earlier rule) is still accepted. Under the earlier policy only the owner approval counts."""
    if plan_policy(studio.root) == "automated_production_readiness":
        ok, why = readiness_status(studio, project)
        if ok:
            return ok, why
        ok2, why2 = owner_plan_approval_status(studio, project)
        return (True, why2) if ok2 else (False, f"{why}; optional owner plan approval: {why2}")
    return owner_plan_approval_status(studio, project)


def owner_plan_approval_status(studio, project):
    """(valid, reason). Valid only if the latest decision approves the exact current plan + asset fingerprints."""
    pdir = project_dir(studio, project)
    row = studio.conn.execute("SELECT * FROM plan_approvals WHERE project=? ORDER BY id DESC LIMIT 1",
                              (project,)).fetchone()
    if row is None:
        return False, "creative plan not approved by the owner"
    if row["decision"] != "approved":
        return False, "owner requested changes to the creative plan"
    plan = load(pdir, "plan/shot-plan.json")
    if plan is None or plan_fingerprint(plan) != row["plan_sha256"]:
        return False, "the plan changed after approval; renewed owner approval required"
    if assets_fingerprint(load(pdir, "assets/manifest.json")) != row["assets_sha256"]:
        return False, "approved assets changed after plan approval; renewed owner approval required"
    if row["ledger_sha256"] is None or row["ledger_sha256"] != ledger_fingerprint(pdir):
        return False, "the script ledger differs from the one approved with the plan; renewed owner approval required"
    if row["settings_sha256"] is None or row["settings_sha256"] != settings_fingerprint(pdir):
        return False, "project settings or approved exceptions changed after plan approval; renewed owner approval required"
    return True, f"approved v{row['plan_version']}"


def readiness(studio, project):
    """What blocks owner approval and what blocks production (provisional planning is always allowed)."""
    from .validate import validate_project_plan
    pdir = project_dir(studio, project)
    cur = current_version(studio, project)
    blocking_approval, blocking_production = [], []
    if cur is None:
        blocking_approval.append("no recorded plan version")
    else:
        plan = load(pdir, "plan/shot-plan.json")
        if plan is None or plan_fingerprint(plan) != cur["plan_sha256"]:
            blocking_approval.append("plan file changed since the last recorded version")
        issues = validate_project_plan(studio.root, project)
        hard = [i for i in issues if i.severity in ("BLOCKER", "MAJOR") and not i.code.startswith("PRODUCTION_")]
        if hard:
            blocking_approval.append(f"{len(hard)} BLOCKER/MAJOR validation issues")
        blocking_production += [i.message for i in issues if i.code.startswith("PRODUCTION_")]
        done = {r["review_pass"] for r in reviews(studio, project, cur["version"]) if r["result"] == "pass"}
        missing = [p for p in REVIEW_PASSES if p not in done]
        if missing:
            blocking_approval.append(f"review passes not passed for v{cur['version']}: {', '.join(missing)}")
        for rel, what in (("plan/mega-context.md", "mega context"), ("plan/creative-overview.md", "creative overview")):
            path = pdir / rel
            if not path.is_file() or f"plan_sha256: {cur['plan_sha256']}" not in path.read_text(encoding="utf-8"):
                blocking_approval.append(f"{what} missing or stale for v{cur['version']}")
    ok, why = plan_approval_status(studio, project)
    if not ok:
        blocking_production.append(why)
    return {"blocking_for_approval": blocking_approval, "blocking_for_production": blocking_production}


def plan_status(studio, project):
    """Everything a new session needs to resume planning."""
    pdir = project_dir(studio, project)
    proj = load(pdir, "project.json")
    cur = current_version(studio, project)
    ver = cur["version"] if cur else None
    st = stages(studio, project, ver) if ver else {}
    ready = readiness(studio, project)
    incomplete = [s for s, v in st.items() if v["status"] != "completed"]
    nxt = "author or refine plan/shot-plan.json, then `studio plan record-version`" if not cur else (
        f"complete stage '{incomplete[0]}'" if incomplete else "owner reviews the creative overview")
    if cur and ready["blocking_for_approval"]:
        nxt = "resolve: " + ready["blocking_for_approval"][0]
    elif cur and not ready["blocking_for_approval"] and "owner_plan_approval" in incomplete:
        nxt = (f"Claude: record the internal production-readiness decision (`studio plan ready {project}`; OD-012)"
               if plan_policy(studio.root) == "automated_production_readiness" else
               f"OWNER: read plan/creative-overview.md, then run `studio plan approve {project}`")
    ledger = load(pdir, "script/ledger.json") or {}
    return {"project": project, "title": proj.get("title"), "synthetic": proj.get("synthetic", False),
            "script": {"asset": ledger.get("source_asset_id"), "sha256": ledger.get("source_sha256"),
                       "lines": len(ledger.get("lines", []))},
            "sop": {"id": proj.get("sop_id"), "version": proj.get("sop_version")},
            "plan_version": ver, "plan_sha256": cur["plan_sha256"] if cur else None,
            "completed_stages": [s for s, v in st.items() if v["status"] == "completed"],
            "incomplete_stages": incomplete, "readiness": ready,
            "reviews": [{k: r[k] for k in ("uid", "plan_version", "review_pass", "reviewer_type", "result")}
                        for r in reviews(studio, project)],
            "next_action": nxt}
