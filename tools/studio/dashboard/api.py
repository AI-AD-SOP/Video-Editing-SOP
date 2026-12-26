"""Dashboard service layer: read views and owner actions over the EXISTING services (Phase 11).

Nothing here keeps its own copy of production state: every view is computed from the database, the project files
and the existing services, and every action calls the same functions the CLI uses (with the same guards). Owner
decisions use HumanConfirmations issued by studio.human.confirm_in_browser for EXACTLY the subject the page
displayed (stale pages, other projects, changed files and replays are refused). Results are plain JSON; the UI
renders every string as text (never as HTML).
"""

import hashlib
import json
import re
from pathlib import Path

from .. import db, human, sop
from ..errors import StudioError
from . import tasks as T

PROJECT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,48}$")
ROLE_TYPES = {"character_sheet": "character_sheet", "product_packaging": "packaging_image",
              "style_reference_video": "style_reference_video", "voice_reference": "voice_reference",
              "environment_reference": "environment_reference", "other_reference": "other_reference"}
MEDIA_EXT = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".png": "image/png",
             ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".wav": "audio/wav",
             ".mp3": "audio/mpeg", ".m4a": "audio/mp4"}
HUMAN_CATEGORIES = {"voice_consistency": "Voices sound like the approved characters, with natural delivery",
                    "audio_sync": "Lip-sync and sound timing look and sound right (watched with sound)",
                    "character_consistency": "Characters match the approved character sheet",
                    "product_appearance": "The product matches the approved packaging; no invented label details",
                    "claim_accuracy": "Nothing shown or said overstates the product (no unsupported claims)",
                    "segment_transitions": "The cut from the previous segment looks and sounds continuous",
                    "facial_expressions": "Expressions and performance read naturally",
                    "script_adherence": "Every scripted word is spoken correctly by the right character"}


class DashboardError(StudioError):
    pass


def _sha(o):
    return hashlib.sha256(json.dumps(o, sort_keys=True, default=str).encode()).hexdigest()


def _pdir(studio, project):
    if not isinstance(project, str) or not re.match(r"^[a-z0-9][a-z0-9-]{1,63}$", project):
        raise DashboardError("BAD_PROJECT", "invalid project id")
    root = (Path(studio.root) / "projects").resolve()
    pdir = (root / project).resolve()
    if root not in pdir.parents or not (pdir / "project.json").is_file():
        raise DashboardError("BAD_PROJECT", f"unknown project {project}")
    return pdir


def _load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def _synthetic(studio, project):
    return bool((_load(_pdir(studio, project) / "project.json") or {}).get("synthetic"))


# ============================================================================ views
def projects(studio):
    out = []
    root = Path(studio.root) / "projects"
    for d in sorted(root.iterdir()) if root.is_dir() else []:
        pj = _load(d / "project.json")
        if not pj:
            continue
        segs = []
        try:
            segs = [{"index": s.index, "state": s.state, "version": s.current_version,
                     "approved_version": s.approved_version} for s in studio.segments.list(d.name)]
        except Exception:  # noqa: BLE001 - project folder without database segments yet
            pass
        out.append({"id": d.name, "title": pj.get("title"), "brand": pj.get("brand"), "synthetic": pj.get("synthetic"),
                    "segments": segs})
    return out


def home(studio):
    from ..status import next_action
    from ..multimodel.chatgpt_plan import ChatGPTPlanProvider
    projs = projects(studio)
    for p in projs:
        try:
            p["next"] = next_action(studio, p["id"]) if p["segments"] else None
        except Exception as e:  # noqa: BLE001
            p["next"] = {"action": f"unavailable: {e}", "blockers": []}
        try:
            from ..planning.state import plan_status
            ps = plan_status(studio, p["id"])
            p["plan"] = {"version": ps["plan_version"], "next": ps["next_action"],
                         "blocking_for_approval": ps["readiness"]["blocking_for_approval"]}
        except Exception as e:  # noqa: BLE001
            p["plan"] = {"version": None, "next": f"no plan yet ({e.__class__.__name__})"}
    review = []
    for p in projs:
        for s in p["segments"]:
            if s["state"] not in ("AWAITING_APPROVAL", "QC_IN_PROGRESS"):
                continue
            try:
                pkg = review_package(studio, p["id"], s["index"])
            except StudioError:
                continue
            if pkg["can_approve"]:       # QC_IN_PROGRESS qualifies only when what is left is the owner's own checks
                review.append({"project": p["id"], "segment": s["index"], "version": s["version"],
                               "checks_for_you": len(pkg["human_checks"])})
    try:
        sop_ok = bool(sop.verify_active(studio.root))
    except Exception:  # noqa: BLE001
        sop_ok = False
    return {"projects": projs, "review_queue": review, "tasks": T.list_tasks(studio, limit=15),
            "sop_verified": sop_ok, "revana_budget": _revana_budget(studio),
            "gpt": ChatGPTPlanProvider(studio).available(studio),
            "controller_note": "Creative and paid work waits for a Claude session (tasks marked 'waiting for Claude'). "
                               "Local checks run here automatically."}


def _revana_budget(studio):
    cfg = studio.budget.load_config()
    s = studio.budget.summary()
    return {"paid_generation_enabled": cfg["paid_generation_enabled"], "max_credits_per_request":
            cfg["max_credits_per_request"], "max_credits_per_project": cfg["max_credits_per_project"],
            "pending": s.get("pending_count"), "committed_today": s.get("today_committed"),
            "committed_total": s.get("total_committed"),
            "note": "Standing limits are set only by the owner (OD-011). Zero means paid generation is off."}


def project(studio, project_id):
    from ..continuity.approvals import all_asset_status
    pdir = _pdir(studio, project_id)
    pj = _load(pdir / "project.json")
    man = _load(pdir / "assets" / "manifest.json") or {"assets": []}
    try:
        status = {a["asset_id"]: a for a in all_asset_status(studio, project_id)}
    except Exception:  # noqa: BLE001
        status = {}
    assets = []
    for a in man["assets"]:
        st = status.get(a["asset_id"], {})
        f = pdir / a["path"]
        assets.append({"asset_id": a["asset_id"], "type": a["type"], "role": a.get("role"), "version": a.get("version"),
                       "purpose": a.get("purpose"), "sha256": a["sha256"], "file": Path(a["path"]).name,
                       "size_bytes": f.stat().st_size if f.is_file() else None,
                       "approval": st.get("status") or a.get("approval_status"),
                       "media": f"/media/asset/{project_id}/{a['asset_id']}" if f.suffix.lower() in MEDIA_EXT else None,
                       "subject_approve": _asset_subject(project_id, a, "approved"),
                       "subject_reject": _asset_subject(project_id, a, "rejected")})
    ledger = _load(pdir / "script" / "ledger.json")
    missing = []
    if not ledger:
        missing.append("original script")
    if not any(a["type"] == "character_sheet" for a in man["assets"]):
        missing.append("character sheet or character reference")
    return {"id": project_id, "title": pj.get("title"), "brand": pj.get("brand"), "synthetic": pj.get("synthetic"),
            "settings": pj.get("settings"), "assets": assets,
            "script": {"lines": len(ledger["lines"]), "sha256": ledger["source_sha256"],
                       "ambiguous": [ln["line_id"] for ln in ledger["lines"] if ln.get("ambiguity")]} if ledger else None,
            "missing": missing, "segments": next((p["segments"] for p in projects(studio) if p["id"] == project_id), []),
            "tasks": T.list_tasks(studio, project_id, limit=20)}


def _asset_subject(project_id, a, decision):
    from ..continuity.approvals import asset_subject
    return asset_subject(project_id, a["asset_id"], a["sha256"], decision)


def plan_view(studio, project_id):
    from ..continuity.contracts import build_contracts
    from ..planning.state import current_approval_subject, plan_approval_status, plan_status, reviews
    pdir = _pdir(studio, project_id)
    plan = _load(pdir / "plan" / "shot-plan.json")
    ledger = _load(pdir / "script" / "ledger.json") or {"lines": []}
    ps = plan_status(studio, project_id)
    try:
        subject = current_approval_subject(studio, project_id)
    except Exception:  # noqa: BLE001
        subject = None
    ok, why = plan_approval_status(studio, project_id)
    hist = pdir / "plan" / "history"
    if plan and ps["plan_version"]:
        hist.mkdir(exist_ok=True)
        snap = hist / f"seen-v{ps['plan_version']}.json"
        if not snap.exists():
            snap.write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf-8")
    prev = sorted(hist.glob("seen-v*.json"), key=lambda p: int(p.stem.split("v")[-1])) if hist.is_dir() else []
    diff = None
    if plan and len(prev) >= 2:
        import difflib
        a = json.dumps(_load(prev[-2]), indent=1, ensure_ascii=False).splitlines()
        b = json.dumps(plan, indent=1, ensure_ascii=False).splitlines()
        diff = "\n".join(list(difflib.unified_diff(a, b, prev[-2].stem, "current", lineterm=""))[:1500])
    contracts = []
    try:
        contracts = [{k: c[k] for k in ("contract_id", "boundary_type", "classification", "story_time", "location")}
                     for c in build_contracts(plan, ledger)] if plan else []
    except Exception:  # noqa: BLE001
        pass
    cont_reviews = [dict(r) for r in studio.conn.execute(
        "SELECT * FROM continuity_reviews WHERE project=? ORDER BY id DESC LIMIT 5", (project_id,))]
    for r in cont_reviews:
        r.pop("findings_json", None)
    return {"project": project_id, "status": ps, "approved": ok, "approval_note": why, "approval_subject": subject,
            "can_approve": bool(subject) and not ok and not ps["readiness"]["blocking_for_approval"],
            "script": [{"line_id": ln["line_id"], "kind": ln["kind"], "speaker": ln.get("speaker"), "text": ln["text"],
                        "is_cta": ln.get("is_cta"), "contains_claim": ln.get("contains_claim"),
                        "ambiguity": ln.get("ambiguity")} for ln in ledger["lines"]],
            "overview": (pdir / "plan" / "creative-overview.md").read_text(encoding="utf-8")
            if (pdir / "plan" / "creative-overview.md").is_file() else None,
            "mega_context": (pdir / "plan" / "mega-context.md").read_text(encoding="utf-8")
            if (pdir / "plan" / "mega-context.md").is_file() else None,
            "segments": [{k: g.get(k) for k in ("segment_id", "index", "shot_ids", "planned_seconds", "start_state",
                                                "end_state")} for g in (plan or {}).get("segments", [])],
            "shots": [_shot_summary(s) for s in (plan or {}).get("shots", [])],
            "wardrobe": (plan or {}).get("wardrobe"), "chronology": (plan or {}).get("chronology"),
            "contracts": contracts, "reviews": [dict(r) for r in reviews(studio, project_id)],
            "continuity_reviews": cont_reviews, "diff_from_previous_seen_version": diff,
            "model_results": _model_results(studio, f"plan:{project_id}")}


def _shot_summary(s):
    cam = s.get("camera") or {}
    perf = s.get("performance") or {}
    return {"shot_id": s.get("shot_id"), "segment_id": s.get("segment_id"), "scene_id": s.get("scene_id"),
            "seconds": (s.get("timing") or {}).get("estimated_seconds"), "story_day": s.get("story_day"),
            "location": s.get("location_id"),
            "characters": [c.get("character_id") for c in s.get("characters") or [] if isinstance(c, dict)],
            "camera": {k: cam.get(k) for k in ("shot_size", "angle", "framing")},
            "actions": perf.get("actions"), "lines": [{"line_id": ln.get("line_id"), "speaker": ln.get("speaker")}
                                                      for ln in (s.get("audio") or {}).get("lines", [])],
            "product": (s.get("product") or {}).get("appears")}


def _model_results(studio, subject_prefix):
    rows = studio.conn.execute("SELECT r.uid, r.created_at, r.source, r.provider, r.model, r.schema_valid, t.role, "
                               "t.subject_ref FROM model_results r JOIN model_tasks t ON t.uid=r.task_uid WHERE "
                               "t.subject_ref LIKE ? ORDER BY r.id DESC LIMIT 20", (subject_prefix + "%",)).fetchall()
    return [dict(r) for r in rows]


def segment_view(studio, project_id, index):
    from ..inspection.defects import DefectStore
    from ..inspection.engine import latest_summary
    from ..inspection.review import reviews as qc_reviews
    pdir = _pdir(studio, project_id)
    seg = studio.segments.get(project_id, index)
    versions = [{"version": r["version_no"], "sha256": r["content_hash"], "created_at": r["created_at"],
                 "media": f"/media/version/{project_id}/{index}/{r['version_no']}",
                 "edit": _edit_for(studio, r["content_hash"])}
                for r in studio.conn.execute("SELECT * FROM segment_versions WHERE segment_id=? ORDER BY version_no",
                                             (seg.id,))]
    v = seg.current_version
    summary = latest_summary(studio, project_id, index, v) if v else None
    plan = _load(pdir / "plan" / "shot-plan.json") or {"segments": [], "shots": []}
    ledger = _load(pdir / "script" / "ledger.json") or {"lines": []}
    gplan = next((g for g in plan["segments"] if g["index"] == index), None)
    shots = [_shot_summary(s) for s in plan["shots"] if gplan and s["shot_id"] in gplan["shot_ids"]]
    line_ids = [ln["line_id"] for s in shots for ln in s["lines"]]
    lines = [{"line_id": ln["line_id"], "speaker": ln.get("speaker"), "text": ln["text"]} for ln in ledger["lines"]
             if ln["line_id"] in line_ids]
    defects = [{k: d[k] for k in ("uid", "category", "check_id", "description", "severity", "verification",
                                  "detection_method", "start_s", "end_s", "status", "mandatory", "evidence")}
               for d in DefectStore(studio).list(project_id, index, v)] if v else []
    qc = studio.conn.execute("SELECT id, passed, report_json, created_at FROM qc_reports WHERE segment_id=? AND "
                             "version_no=? ORDER BY id DESC LIMIT 1", (seg.id, v)).fetchone() if v else None
    qcd = None
    if qc:
        body = json.loads(qc["report_json"])
        qcd = {"id": qc["id"], "created_at": qc["created_at"], "outcome": body["outcome"],
               "checks": [{k: c.get(k) for k in ("category", "status", "method", "notes", "severity")}
                          for c in body["report"].get("checks", [])]}
    frames = []
    if summary and summary.get("frames", {}).get("manifest"):
        man = _load(Path(studio.root) / summary["frames"]["manifest"] / "frames" / "manifest.json")
        for f in (man or {}).get("frames", []):
            frames.append({"id": f["id"], "t": f["t"], "url": f"/media/frame/{project_id}/{index}/{v}/{f['id']}"})
    transition = None
    if summary:
        row = studio.conn.execute("SELECT result_json FROM inspection_runs WHERE project=? AND segment_index=? AND "
                                  "version_no=? AND analyzer='transition' ORDER BY id DESC LIMIT 1",
                                  (project_id, index, v)).fetchone()
        if row:
            tr = json.loads(row["result_json"])
            transition = {"media": f"/media/preview/{project_id}/{index}/{v}", "findings": tr["findings"],
                          "measurements": tr["measurements"], "expectations": tr["expectations"]}
    return {"project": project_id, "index": index, "state": seg.state, "current_version": v,
            "approved_version": seg.approved_version, "versions": versions, "script_lines": lines, "shots": shots,
            "summary": _summary_view(summary), "qc": qcd, "defects": defects, "frames": frames,
            "reviews": [{k: r[k] for k in ("uid", "reviewer", "reviewer_kind", "category", "verdict", "method",
                                           "notes")} for r in qc_reviews(studio, project_id, index, v)] if v else [],
            "transition": transition, "review_package": review_package(studio, project_id, index) if v else None,
            "request_changes_subject": studio.segments.decision_subject(
                "request-changes", project_id, index, v, studio.segments.version(seg, v)["content_hash"]) if v else None,
            "repairs": repairs_view(studio, project_id, index),
            "observation": accept_observation_view(studio, project_id, index),
            "model_results": _model_results(studio, f"footage:{project_id}:{index}:")}


def _edit_for(studio, sha):
    r = studio.conn.execute("SELECT uid, operation, report_json FROM media_edits WHERE output_sha256=? AND operation != "
                            "'boundary_inspection' ORDER BY id DESC LIMIT 1", (sha,)).fetchone()
    if not r:
        return None
    rep = json.loads(r["report_json"])
    return {"uid": r["uid"], "operation": r["operation"], "interval": rep.get("interval"),
            "preserved": rep.get("preserved")}


def _summary_view(s):
    if not s:
        return None
    t = s["technical"]
    return {"run": s.get("run_uid"), "content_sha256": s["content_sha256"],
            "technical": [{k: f.get(k) for k in ("check", "status", "severity", "start", "end", "measured", "note")}
                          for f in t["findings"]],
            "audio": [{k: f.get(k) for k in ("check", "status", "severity", "start", "end", "measured", "note")}
                      for f in s["audio"]["findings"]],
            "dialogue": s["dialogue"], "transcript": s["transcript"], "shots": s["shots"],
            "coverage": (s.get("frames") or {}).get("coverage"), "not_inspected": s.get("not_inspected_here")}


def repairs_view(studio, project_id, index):
    from ..inspection.repair import get_plan
    out = []
    for r in studio.conn.execute("SELECT uid FROM repair_plans WHERE project=? AND segment_index=? ORDER BY id",
                                 (project_id, index)):
        p = get_plan(studio, r["uid"])
        out.append({"uid": p["uid"], "level": p["level"], "level_name": p["plan"]["level_name"], "status": p["status"],
                    "source_version": p["source_version_no"], "result_version": p["result_version_no"],
                    "replaced": p["plan"]["footage_replaced"], "preserved": p["plan"]["footage_preserved"],
                    "estimate": p["plan"]["estimate"], "risks": p["plan"]["risks"], "blockers": p["plan"]["blockers"],
                    "rationale": p["plan"]["rationale"], "defects": p["plan"]["defects"],
                    "attempts": [dict(a) for a in studio.conn.execute(
                        "SELECT uid, attempt_no, kind, outcome, result_version_no, detail_json FROM repair_attempts "
                        "WHERE plan_uid=? ORDER BY id", (p["uid"],))]})
    for p in out:
        for a in p["attempts"]:
            a["detail"] = json.loads(a.pop("detail_json"))
    return out


# ============================================================================ consolidated segment review
def review_package(studio, project_id, index):
    """What one owner approval covers, bound to exact versions. Its subject changes whenever anything relevant does."""
    from ..continuity.observations import acceptance_subject, assess, sha as osha
    from ..inspection.defects import DefectStore
    seg = studio.segments.get(project_id, index)
    v = seg.current_version
    ver = studio.segments.version(seg, v)
    qc = studio.conn.execute("SELECT id, report_json FROM qc_reports WHERE segment_id=? AND version_no=? ORDER BY id "
                             "DESC LIMIT 1", (seg.id, v)).fetchone()
    checks = json.loads(qc["report_json"])["report"]["checks"] if qc else []
    # every check that needs a person is attested one by one (never pre-ticked); UNVERIFIED checks only when a person
    # watching the footage can settle them (otherwise they block until the automatic/AI review exists)
    human_checks = [{"category": c["category"], "status": c["status"], "notes": c["notes"],
                     "question": HUMAN_CATEGORIES.get(c["category"],
                                                      f"{c['category'].replace('_', ' ').capitalize()} looks right "
                                                      "to you after watching the whole segment")}
                    for c in checks if c["status"] == "REQUIRES_HUMAN_INSPECTION"
                    or (c["status"] == "UNVERIFIED" and c["category"] in HUMAN_CATEGORIES)]
    defects = [d for d in DefectStore(studio).list(project_id, index, v) if d["status"] == "open"]
    blocking = [d["uid"] for d in DefectStore(studio).blocking(project_id, index, v)]
    other_unverified = [c["category"] for c in checks if c["status"] == "UNVERIFIED"
                        and c["category"] not in HUMAN_CATEGORIES]
    obs = studio.conn.execute("SELECT uid, record_sha256, record_json FROM continuity_observations WHERE project=? AND "
                              "segment_index=? AND version_no=? AND footage_sha256=? ORDER BY id DESC LIMIT 1",
                              (project_id, index, v, ver["content_hash"])).fetchone() if ver else None
    reasons = []
    if seg.state not in ("AWAITING_APPROVAL", "QC_IN_PROGRESS"):
        reasons.append(f"segment is {seg.state}: run inspection and QC first" if seg.state == "GENERATED"
                       else f"segment is {seg.state}")
    if not qc:
        reasons.append("no QC report yet")
    if other_unverified:
        reasons.append(f"checks not complete yet: {other_unverified} (use 'Ask Claude for the visual review')")
    ok_prev, why_prev = (True, "")
    if index > 1:
        ok_prev, why_prev = studio.segments.approval_status(project_id, index - 1)
        if not ok_prev:
            reasons.append(f"segment {index - 1} is not validly approved ({why_prev})")
    pkg = {"project": project_id, "segment": index, "version": v, "content_sha256": ver["content_hash"] if ver else None,
           "qc_report": qc["id"] if qc else None, "human_checks": human_checks,
           "open_defects": [{k: d[k] for k in ("uid", "category", "description", "severity", "verification",
                                               "mandatory", "start_s", "end_s")} for d in defects],
           "blocking_defects": blocking, "observation": obs["uid"] if obs else None,
           "observation_note": None if obs else "no observed-ending record yet: Claude records it after approval "
                                                "(needed before the NEXT segment can be generated)"}
    pkg["subject"] = (f"dashboard-segment-approve:{project_id}:{index}:v{v}:{(ver['content_hash'] if ver else '')[:16]}:"
                      + _sha({k: pkg[k] for k in ("qc_report", "human_checks", "open_defects", "blocking_defects",
                                                  "observation")})[:16])
    pkg["can_approve"] = not reasons
    pkg["reasons"] = reasons
    return pkg


# ============================================================================ actions (owner)
def _action(studio, session, action, project_id, subject, request, fn):
    """Idempotent, audited mutation: the same action_key returns the first outcome (double clicks, retries)."""
    key = str(request.get("action_key") or "")
    if not re.match(r"^[A-Za-z0-9-]{16,64}$", key):
        raise DashboardError("BAD_ACTION_KEY", "missing action key")
    old = studio.conn.execute("SELECT outcome, result_json FROM dashboard_actions WHERE action_key=?", (key,)).fetchone()
    if old:
        return {"replayed": True, "outcome": old["outcome"], **json.loads(old["result_json"] or "{}")}
    try:
        result, outcome = fn(), "ok"
    except StudioError as e:
        result, outcome = {"error": e.code, "message": str(e)}, f"refused:{e.code}"
    with db.transaction(studio.conn):
        studio.conn.execute("INSERT INTO dashboard_actions(action_key, created_at, session_hash, channel, action, "
                            "project, subject, request_json, outcome, result_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (key, studio.now_iso(), hashlib.sha256(session["id"].encode()).hexdigest()[:16],
                             "synthetic-browser" if session.get("synthetic") else "owner-browser", action, project_id,
                             subject, json.dumps({k: v for k, v in request.items() if k != "action_key"},
                                                 default=str)[:20000], outcome, json.dumps(result, default=str)))
    return {"replayed": False, "outcome": outcome, **result}


def _owner(session):
    if not session.get("owner"):
        raise DashboardError("VIEW_ONLY", "this dashboard session is view-only (start it yourself with "
                             "`studio dashboard` in your own terminal)")


def _confirm(session, subject, displayed):
    if not session.get("owner"):
        raise DashboardError("VIEW_ONLY", "this dashboard session cannot make owner decisions (start it yourself with "
                             "`studio dashboard` in your own terminal)")
    return human.confirm_in_browser(session["id"], subject, displayed_subject=displayed)


def create_project(studio, session, req):
    from ..planning import init_project

    def go():
        _owner(session)
        pid = str(req.get("project_id") or "").strip()
        if not PROJECT_ID.match(pid):
            raise DashboardError("BAD_PROJECT_ID", "use 3-49 lowercase letters, digits and dashes")
        title = str(req.get("title") or "").strip()[:200]
        if not title:
            raise DashboardError("NO_TITLE", "give the project a title")
        from ..learning.store import is_production_root
        synthetic = not is_production_root(studio.root)
        d = init_project(studio.root, pid, brand=str(req.get("brand") or "everwell")[:60], title=title,
                         sop=sop.verify_active(studio.root), synthetic=synthetic)
        return {"project": pid, "folder": str(d.relative_to(studio.root)), "synthetic": synthetic}
    return _action(studio, session, "create_project", req.get("project_id"), None, req, go)


def safe_filename(name):
    base = Path(str(name or "")).name
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")[:120]
    if not base or base in (".", ".."):
        raise DashboardError("BAD_FILENAME", "unusable file name")
    return base


def upload_asset(studio, session, project_id, role, filename, tmp_path, request):
    """Register an uploaded original (bytes preserved) through the existing intake functions."""
    from ..planning.intake import ingest_script, register_asset
    pdir = _pdir(studio, project_id)
    moved = []

    def go():
        if not session.get("owner"):
            raise DashboardError("VIEW_ONLY", "owner session required to add files")
        name = safe_filename(filename)
        dest_name = name
        k = 2
        while (pdir / "inputs" / dest_name).exists():
            stem, suf = Path(name).stem, Path(name).suffix
            dest_name = f"{stem}-{k}{suf}"
            k += 1
        src = Path(tmp_path).with_name(dest_name)
        Path(tmp_path).rename(src)
        moved.append(src)
        if role == "script":
            if (pdir / "script" / "ledger.json").is_file():
                raise DashboardError("SCRIPT_EXISTS", "this project already has a locked script; a different script "
                                     "means a new project (scripts are never replaced or edited)")
            if src.suffix.lower() not in (".txt", ".md"):
                raise DashboardError("BAD_FORMAT", "the script must be a .txt or .md text file")
            ledger, speakers = ingest_script(pdir, src)
            return {"registered": "AST_SCRIPT_V1", "lines": len(ledger["lines"]), "speakers": speakers,
                    "ambiguous": [ln["line_id"] for ln in ledger["lines"] if ln.get("ambiguity")]}
        if role not in ROLE_TYPES:
            raise DashboardError("BAD_ROLE", f"role must be one of {['script', *ROLE_TYPES]}")
        if src.suffix.lower() not in MEDIA_EXT:
            raise DashboardError("BAD_FORMAT", f"unsupported file type {src.suffix}")
        man = _load(pdir / "assets" / "manifest.json")
        typ = ROLE_TYPES[role]
        n = sum(1 for a in man["assets"] if a["type"] == typ) + 1
        aid = f"AST_{typ.upper()}_V{n}"
        e = register_asset(pdir, src, asset_id=aid, asset_type=typ, purpose=str(request.get("purpose") or role)[:300],
                           permission="unknown", role=str(request.get("asset_role") or "") or None)
        return {"registered": e["asset_id"], "type": e["type"], "sha256": e["sha256"], "approval": e["approval_status"],
                "note": "registered locally only; nothing is uploaded to any provider"}
    try:
        return _action(studio, session, "upload_asset", project_id, None, {**request, "role": role,
                                                                           "filename": filename}, go)
    finally:                     # the intake functions copied the original into inputs/; drop the staging copies
        for p in [Path(tmp_path), *moved]:
            p.unlink(missing_ok=True)


def decide_asset(studio, session, project_id, asset_id, req):
    from ..continuity.approvals import decide_asset as decide
    pdir = _pdir(studio, project_id)
    man = _load(pdir / "assets" / "manifest.json")
    a = next((x for x in man["assets"] if x["asset_id"] == asset_id), None)
    if a is None:
        raise DashboardError("NO_SUCH_ASSET", asset_id)
    decision = req.get("decision")
    if decision not in ("approved", "rejected"):
        raise DashboardError("BAD_DECISION", "approved or rejected")
    subject = _asset_subject(project_id, a, decision)

    def go():
        conf = _confirm(session, subject, req.get("displayed_subject"))
        decide(studio, project_id, asset_id, conf, decision=decision, notes=str(req.get("notes") or "")[:2000] or None)
        if req.get("feedback"):
            _feedback(studio, project_id, req["feedback"], None, None, ())
        return {"asset": asset_id, "decision": decision}
    return _action(studio, session, "asset_decision", project_id, subject, req, go)


def decide_plan(studio, session, project_id, req):
    from ..planning.state import approve_plan, current_approval_subject
    decision = req.get("decision")

    def go():
        if decision == "approved":
            subject = current_approval_subject(studio, project_id)
            conf = _confirm(session, subject, req.get("displayed_subject"))
            approve_plan(studio, project_id, conf, notes=str(req.get("notes") or "")[:2000] or None)
            return {"plan": "approved"}
        if decision == "changes":
            _owner(session)
            fb = _feedback(studio, project_id, req.get("feedback"), None, None, ())
            t = T.enqueue(studio, "address_plan_feedback", project_id, "plan", {"feedback": fb},
                          requested_by="owner-browser", synthetic=_synthetic(studio, project_id))
            return {"feedback": fb, "task": t["uid"]}
        raise DashboardError("BAD_DECISION", "approved or changes")
    return _action(studio, session, "plan_decision", project_id, req.get("displayed_subject"), req, go)


def _feedback(studio, project_id, text, index, version, timecodes):
    if not isinstance(text, str) or not text.strip():
        raise DashboardError("EMPTY_FEEDBACK", "write your feedback first")
    rec = studio.learning.record_feedback(text, project=project_id, segment_index=index, version_no=version,
                                          timecodes=list(timecodes or []), source="owner", recorded_by="dashboard",
                                          synthetic=_synthetic(studio, project_id))
    return rec["uid"]


def save_feedback(studio, session, project_id, req):
    def go():
        if not session.get("owner"):
            raise DashboardError("VIEW_ONLY", "owner session required")
        idx = int(req["segment"]) if req.get("segment") is not None else None
        ver = int(req["version"]) if req.get("version") is not None else None
        tc = [str(x)[:40] for x in (req.get("timecodes") or [])][:20]
        uid = _feedback(studio, project_id, req.get("text"), idx, ver, tc)
        return {"feedback": uid, "note": "saved verbatim; Claude classifies it with the learning system"}
    return _action(studio, session, "feedback", project_id, None, req, go)


def request_segment_changes(studio, session, project_id, index, req):
    seg = studio.segments.get(project_id, index)
    ver = studio.segments.version(seg, seg.current_version)
    subject = studio.segments.decision_subject("request-changes", project_id, index, seg.current_version,
                                               ver["content_hash"])

    def go():
        if int(req.get("version", -1)) != seg.current_version:
            raise DashboardError("STALE_PAGE", "a newer version exists; reload")
        _owner(session)
        fb = _feedback(studio, project_id, req.get("feedback"), index, seg.current_version, req.get("timecodes") or [])
        out = {"feedback": fb}
        if seg.state == "AWAITING_APPROVAL":
            conf = _confirm(session, subject, req.get("displayed_subject"))
            studio.segments.request_changes(project_id, index, seg.current_version, ver["content_hash"], conf,
                                            str(req.get("feedback"))[:2000])
            out["state"] = "CHANGES_REQUESTED"
        t = T.enqueue(studio, "address_segment_feedback", project_id, f"SEG{index:02d}",
                      {"feedback": fb, "version": seg.current_version}, requested_by="owner-browser",
                      synthetic=_synthetic(studio, project_id))
        out["task"] = t["uid"]
        return out
    return _action(studio, session, "request_changes", project_id, subject, req, go)


def approve_segment(studio, session, project_id, index, req):
    """ONE owner approval: attest the human checks, resolve chosen suspected defects, approve, then accept the
    observed ending when one is recorded. Every part uses the existing owner-only functions with a confirmation
    derived from this single browser confirmation of the displayed package subject."""
    from ..continuity.observations import accept_observation
    from ..inspection.defects import DefectStore
    from ..inspection.qcbuild import run_qc
    from ..inspection.review import human_subject, record_review
    pkg = review_package(studio, project_id, index)

    def go():
        if req.get("displayed_subject") != pkg["subject"]:
            raise DashboardError("STALE_PAGE", "the review package changed after the page loaded (new version, QC, "
                                 "defects or observation); reload and review again. Nothing was recorded.")
        if not pkg["can_approve"]:
            raise DashboardError("NOT_READY", "; ".join(pkg["reasons"]))
        att = req.get("attest") or {}
        missing = [c["category"] for c in pkg["human_checks"] if att.get(c["category"]) is not True]
        if missing:
            raise DashboardError("CHECKS_NOT_CONFIRMED", f"tick each check you personally verified: {missing}")
        res = req.get("resolutions") or []
        open_ids = {d["uid"] for d in pkg["open_defects"]}
        for r in res:
            if r.get("defect") not in open_ids or r.get("decision") not in ("not_a_defect", "acceptable_variation") \
                    or not str(r.get("reason") or "").strip():
                raise DashboardError("BAD_RESOLUTION", "each resolution needs an open defect, a decision and a reason")
        unresolved_blocking = [b for b in pkg["blocking_defects"] if b not in {r["defect"] for r in res}]
        if unresolved_blocking:
            raise DashboardError("QC_DEFECTS_OPEN", f"blocking defects remain: {unresolved_blocking} (request a repair, "
                                 "or resolve them if they are not real)")
        parent = _confirm(session, pkg["subject"], req.get("displayed_subject"))
        return apply_segment_approval(studio, project_id, index, pkg, parent, res, reviewer="owner (dashboard)")
    return _action(studio, session, "approve_segment", project_id, pkg["subject"], req, go)


def apply_segment_approval(studio, project_id, index, pkg, parent, res=(), *, reviewer):
    """The consolidated segment approval used by the dashboard AND the chat-first workflow: dismiss the chosen
    suspected defects, record the listed human checks, approve the exact version, accept the recorded observed ending.
    Every step uses an existing owner-only function with a confirmation derived from the ONE owner confirmation of
    the package subject; every existing guard still runs."""
    from ..continuity.observations import accept_observation
    from ..inspection.defects import DefectStore
    from ..inspection.qcbuild import run_qc
    from ..inspection.review import human_subject, record_review
    done = {"resolved": [], "human_checks": [], "approved": False, "observation": None}
    ds = DefectStore(studio)
    for r in res:
        variation = r["decision"] == "acceptable_variation"
        ds.reject(r["defect"], reason=str(r["reason"])[:1000], as_variation=variation,
                  confirmation=human.derive(parent, pkg["subject"], ds.resolve_subject(r["defect"], variation)))
        done["resolved"].append(r["defect"])
    v = pkg["version"]
    for c in pkg["human_checks"]:
        sub = human_subject(project_id, index, v, c["category"], "pass")
        record_review(studio, project_id, index, v, reviewer=reviewer, reviewer_kind="human",
                      category=c["category"], verdict="pass", method="full_playback",
                      notes=f"Owner attested ({reviewer}): {c['question']}",
                      synthetic=_synthetic(studio, project_id),
                      confirmation=human.derive(parent, pkg["subject"], sub))
        done["human_checks"].append(c["category"])
    seg = studio.segments.get(project_id, index)
    if seg.state in ("QC_IN_PROGRESS", "GENERATED"):
        run_qc(studio, project_id, index)                     # human verdicts now recorded: recompute the outcome
        seg = studio.segments.get(project_id, index)
    if seg.state != "AWAITING_APPROVAL":
        raise DashboardError("NOT_READY", f"after your checks the QC outcome is still not ready (state {seg.state}); "
                             "your attestations are saved")
    ver = studio.segments.version(seg, v)
    studio.segments.approve(project_id, index, v, ver["content_hash"],
                            human.derive(parent, pkg["subject"], studio.segments.decision_subject(
                                "approve", project_id, index, v, ver["content_hash"])))
    done["approved"] = True
    if pkg["observation"]:
        try:
            pdir = _pdir(studio, project_id)
            plan, ledger = _load(pdir / "plan" / "shot-plan.json"), _load(pdir / "script" / "ledger.json")
            from ..continuity.observations import acceptance_subject, assess, get_observation, sha as osha
            row, rec = get_observation(studio, pkg["observation"])
            sub = acceptance_subject(project_id, index, v, row["record_sha256"], osha(assess(plan, ledger, rec)
                                                                                     ["adjustments"]))
            accept_observation(studio, project_id, pkg["observation"],
                               human.derive(parent, pkg["subject"], sub), plan=plan, ledger=ledger)
            done["observation"] = "accepted"
        except StudioError as e:
            done["observation"] = f"not accepted: {e}"
    else:
        T.enqueue(studio, "record_observation", project_id, f"SEG{index:02d}", {"version": v},
                  requested_by="owner-browser", synthetic=_synthetic(studio, project_id))
        done["observation"] = "Claude will record the observed ending (task queued)"
    return done


def enqueue_segment_task(studio, session, project_id, index, req):
    kind = req.get("kind")
    allowed = {"inspect_segment", "run_qc", "inspect_transition", "plan_repairs", "apply_local_repair",
               "paid_repair", "generate_segment", "gpt_consult", "visual_review"}

    def go():
        _owner(session)
        if kind not in allowed:
            raise DashboardError("BAD_KIND", kind)
        studio.segments.get(project_id, index)
        payload = {"segment": index}
        if kind in ("apply_local_repair", "paid_repair"):
            from ..inspection.repair import get_plan
            p = get_plan(studio, str(req.get("plan")))
            if p["project"] != project_id or p["segment_index"] != index:
                raise DashboardError("WRONG_PROJECT", "repair plan belongs to another segment")
            if kind == "apply_local_repair" and p["level"] > 2:
                kind2 = "paid_repair"
            else:
                kind2 = kind
            payload["plan"] = p["uid"]
        else:
            kind2 = kind
        if kind2 == "plan_repairs" and req.get("defects"):
            payload["defects"] = [str(x) for x in req["defects"]][:50]
        t = T.enqueue(studio, kind2, project_id, f"SEG{index:02d}", payload, requested_by="owner-browser",
                      synthetic=_synthetic(studio, project_id))
        return {"task": t["uid"], "status": t["status"], "duplicate": t["duplicate"], "executor": t["executor"]}
    return _action(studio, session, f"task:{kind}", project_id, None, req, go)


def enqueue_project_task(studio, session, project_id, req):
    kind = req.get("kind")

    def go():
        _owner(session)
        if kind not in ("render_plan", "compile_plan", "validate_plan", "author_plan", "complete_plan_draft",
                        "generate_character_sheet", "gpt_consult"):
            raise DashboardError("BAD_KIND", kind)
        _pdir(studio, project_id)
        payload = {k: str(v)[:500] for k, v in (req.get("payload") or {}).items()}
        t = T.enqueue(studio, kind, project_id, "plan", payload, requested_by="owner-browser",
                      synthetic=_synthetic(studio, project_id))
        return {"task": t["uid"], "status": t["status"], "duplicate": t["duplicate"], "executor": t["executor"]}
    return _action(studio, session, f"task:{kind}", project_id, None, req, go)


def cancel_task(studio, session, uid, req):
    def go():
        _owner(session)
        return {"task": T.cancel(studio, uid, actor="owner-browser")["status"]}
    return _action(studio, session, "cancel_task", None, uid, req, go)


# ============================================================================ other screens
def spending(studio):
    from ..multimodel import budget as RB
    from ..multimodel.chatgpt_plan import account_root, registry
    calls = {}
    p = account_root(studio.root) / "state" / "chatgpt_plan_calls.json"
    if p.is_file():
        calls = json.loads(p.read_text(encoding="utf-8"))
    tasks = [dict(r) for r in studio.conn.execute("SELECT uid, project, segment_index, category, model, state, "
                                                  "credits_estimated, credits_consumed, created_at FROM provider_tasks "
                                                  "ORDER BY id DESC LIMIT 20")] if _has_table(studio, "provider_tasks")         else []
    notices = [{**dict(r), "notice": json.loads(r["notice_json"])} for r in studio.conn.execute(
        "SELECT created_at, project, segment_index, outcome, notice_json FROM spending_notices ORDER BY id DESC LIMIT 20")]
    for n in notices:
        n.pop("notice_json", None)
    rb = RB.ReasoningBudget(studio).summary()
    return {"revana": {**_revana_budget(studio), "summary": studio.budget.summary(), "provider_tasks": tasks,
                    "cost_notices": notices,
                    "balance_note": "The Revana account balance is shared with other activity: studio costs come from each "
                                    "task's provider-reported credits, never from balance changes."},
            "openai_api": {"budget": rb, "enabled": bool(rb["config"].get("paid_reasoning_enabled")),
                           "note": ("Paid OpenAI API: ENABLED within the owner's USD limits shown below."
                                    if rb["config"].get("paid_reasoning_enabled") else
                                    "Paid OpenAI API: disabled ($0 limits). Never used as an automatic fallback.")},
            "chatgpt_plan": {"studio_calls": calls, "safeguards": registry(studio.root)["usage_policy"],
                             "note": "These are the studio's own call counts and safeguards, not OpenAI's remaining "
                                     "allowance (OpenAI does not publish Plus numbers)."}}


def _has_table(studio, name):
    return bool(studio.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone())


def models(studio):
    from ..multimodel import services
    rows = [dict(r) for r in studio.conn.execute(
        "SELECT t.uid, t.created_at, t.project, t.role, t.status, t.subject_ref, d.provider, d.model, "
        "d.reasoning_effort, d.latency_seconds, d.outcome FROM model_tasks t LEFT JOIN model_dispatches d ON "
        "d.task_uid=t.uid ORDER BY t.id DESC LIMIT 50")]
    return {"tasks": rows, "conversations": services.conversations(studio), "connection": services.chatgpt_connection(studio),
            "note": "Local records only; your ChatGPT account history is never accessed."}


def conversation(studio, uid):
    from ..multimodel.conversations import view
    if not re.match(r"^CV-\d{6}$", uid or ""):
        raise DashboardError("BAD_ID", uid)
    return view(studio, uid)


def knowledge(studio):
    lessons = [{k: r[k] for k in ("uid", "title", "statement", "scope", "scope_ref", "status", "confidence",
                                  "criticality")} for r in studio.conn.execute("SELECT * FROM lessons ORDER BY id DESC "
                                                                               "LIMIT 100")]
    principles = [dict(r) for r in studio.conn.execute(
        "SELECT uid, playbook_area, title, confidence, status FROM creative_principles ORDER BY id DESC LIMIT 100")]
    ads = [dict(r) for r in studio.conn.execute(
        "SELECT uid, advertiser, inspection_level, duration_seconds, created_at FROM ad_records ORDER BY id DESC "
        "LIMIT 100")]
    return {"lessons": lessons, "principles": principles, "reference_ads": ads,
            "note": "Lessons and principles are advisory; they never change the script, claims, budgets or approvals. "
                    "Resilia is a visual-craft benchmark only."}


def settings(studio, session):
    from ..multimodel import services
    from ..multimodel.chatgpt_plan import registry
    reg = registry(studio.root)
    return {"session": {"owner_actions": bool(session.get("owner")), "synthetic": bool(session.get("synthetic")),
                        "expires_in_minutes": session.get("expires_in_minutes")},
            "chatgpt": services.chatgpt_connection(studio), "preferences": reg["owner_preferences"],
            "safeguards": reg["usage_policy"], "revana": _revana_budget(studio),
            "change_how": {"call safeguards": "studio reasoning chatgpt-limits (owner, terminal)",
                           "standing Revana limits": "an owner decision or studio budget authorize (owner, terminal)",
                           "data sharing grants": "studio reasoning authorize-data (owner, terminal)"}}


def final_view(studio, project_id):
    """Final review: production control, the exact timeline, drafts (labelled unapproved), checks, previews, the
    owner's final approval package, exports and cost history."""
    from ..controller import adapter as C, production as P
    from ..delivery import assemble as A, final as F, timeline as TL
    _pdir(studio, project_id)
    segs = []
    for s in studio.segments.list(project_id):
        ok, why = studio.segments.approval_status(project_id, s.index)
        ver = studio.segments.version(s, s.approved_version) if s.approved_version else None
        segs.append({"index": s.index, "approved": ok, "why": why, "approved_version": s.approved_version,
                     "media": f"/media/version/{project_id}/{s.index}/{s.approved_version}" if ok else None,
                     "sha256": ver["content_hash"] if ver else None})
    try:
        A.refresh_staleness(studio, project_id)
        tl = TL.compile_timeline(studio, project_id)
        for it in tl["items"]:
            it["media"].pop("frame_md5", None)
        preview = TL.preview_text(tl)
    except StudioError as e:
        tl, preview = None, f"timeline unavailable: {e}"
    asms = []
    for a in A.list_assemblies(studio, project_id)[:10]:
        d = {k: a.get(k) for k in ("uid", "assembly_no", "variant", "state", "created_at", "updated_at", "error",
                                   "output_sha256")}
        d["media"] = f"/media/assembly/{project_id}/{a['uid']}" if a.get("output_ref") else None
        d["render"] = {k: v for k, v in (a.get("render") or {}).items() if k != "probe"}
        qc = a.get("qc") or {}
        d["checks"] = qc.get("checks", [])
        d["blocking"] = qc.get("blocking", [])
        d["coverage"] = qc.get("coverage")
        d["previews"] = [{**pv, "media": f"/media/join/{project_id}/{a['uid']}/{Path(pv['file']).name}"}
                         for pv in qc.get("previews", []) if pv.get("file")]
        d["approved"] = a["state"] in ("approved", "exported")
        if a["state"] == "ready_for_owner_review":
            d["package"] = F.review_package(studio, a["uid"])
            d["changes_subject"] = F.changes_subject(studio, a["uid"])
        asms.append(d)
    exports = [{**dict(r), "media": f"/media/export/{project_id}/{r['uid']}",
                "report": f"/media/export-report/{project_id}/{r['uid']}"} for r in studio.conn.execute(
        "SELECT * FROM delivery_exports WHERE project=? ORDER BY id DESC", (project_id,))]
    costs = [dict(r) for r in studio.conn.execute(
        "SELECT created_at, segment_index, model, reason, status, estimated_micro, actual_micro FROM budget_transactions "
        "WHERE project=? ORDER BY id DESC LIMIT 50", (project_id,))]
    return {"segments": segs, "all_approved": bool(segs) and all(s["approved"] for s in segs),
            "timeline": tl, "timeline_preview": preview, "assemblies": asms, "exports": exports, "costs": costs,
            "production": {"state": P.get_state(studio, project_id)["state"], "next": P.next_step(studio, project_id),
                           "events": P.events(studio, project_id, 15)},
            "controller": C.status(studio),
            "note": "Drafts are NOT approved until you approve them here. Export copies the approved bytes to your "
                    "outputs folder; nothing is published or uploaded."}


def _owner_action(studio, session, action, project_id, subject, req, fn):
    def go():
        _owner(session)
        return fn()
    return _action(studio, session, action, project_id, subject, req, go)


def request_assembly(studio, session, project_id, req):
    variant = req.get("kind") or "assemble"
    if variant not in ("assemble", "audio_analysis"):
        raise DashboardError("BAD_KIND", variant)

    def fn():
        t = T.enqueue(studio, variant, project_id, "delivery", {}, requested_by="owner-browser",
                      synthetic=_synthetic(studio, project_id))
        return {"task": t["uid"], "status": t["status"], "executor": t["executor"], "duplicate": t["duplicate"]}
    return _owner_action(studio, session, f"task:{variant}", project_id, None, req, fn)


def approve_final(studio, session, project_id, asm_uid, req):
    from ..delivery import final as F

    def fn():
        pkg = F.review_package(studio, asm_uid)
        if pkg["project"] != project_id:
            raise DashboardError("WRONG_PROJECT", "assembly belongs to another project")
        if req.get("displayed_subject") != pkg["subject"]:
            raise DashboardError("STALE_PAGE", "the draft, its checks or its inputs changed after the page loaded; "
                                 "reload and review again. Nothing was recorded.")
        conf = _confirm(session, pkg["subject"], req.get("displayed_subject"))
        a = F.approve_final(studio, asm_uid, conf, attest=req.get("attest") or {}, notes=str(req.get("notes") or ""))
        return {"assembly": asm_uid, "state": a["state"]}
    return _owner_action(studio, session, "final_approve", project_id, req.get("displayed_subject"), req, fn)


def request_final_changes(studio, session, project_id, asm_uid, req):
    from ..delivery import final as F

    def fn():
        sub = F.changes_subject(studio, asm_uid)
        conf = _confirm(session, sub, req.get("displayed_subject"))
        fb = F.request_final_changes(studio, asm_uid, conf, feedback=req.get("feedback") or "")
        return {"feedback": fb}
    return _owner_action(studio, session, "final_changes", project_id, req.get("displayed_subject"), req, fn)


def export_final(studio, session, project_id, asm_uid, req):
    from ..delivery import assemble as A, final as F

    def fn():
        if A.get(studio, asm_uid)["project"] != project_id:
            raise DashboardError("WRONG_PROJECT", "assembly belongs to another project")
        return {k: v for k, v in F.export(studio, asm_uid, actor="owner-browser").items()}
    return _owner_action(studio, session, "export", project_id, asm_uid, req, fn)


def set_production(studio, session, project_id, req):
    from ..controller import production as P
    state = req.get("state")

    def fn():
        _pdir(studio, project_id)
        if state not in P.STATES:
            raise DashboardError("BAD_STATE", "running, paused or stopped")
        P.set_state(studio, project_id, state, actor="owner-browser")
        return {"state": state, "next": P.advance(studio, project_id, actor="owner-browser")}
    return _owner_action(studio, session, f"production:{state}", project_id, None, req, fn)


def accept_observation_view(studio, project_id, index):
    """The recorded (not yet accepted) observed ending of the APPROVED version of a segment, with its subject."""
    from ..continuity.observations import acceptance_subject, assess, current_accepted, get_observation, sha as osha
    seg = studio.segments.get(project_id, index)
    if not seg.approved_version:
        return None
    row, _, _ = current_accepted(studio, project_id, index)
    if row is not None:
        return {"accepted": True}
    rec = studio.conn.execute("SELECT uid FROM continuity_observations WHERE project=? AND segment_index=? AND "
                              "version_no=? AND footage_sha256=? ORDER BY id DESC LIMIT 1",
                              (project_id, index, seg.approved_version, seg.approved_hash)).fetchone()
    if rec is None:
        return {"accepted": False, "recorded": False}
    pdir = _pdir(studio, project_id)
    plan, ledger = _load(pdir / "plan" / "shot-plan.json"), _load(pdir / "script" / "ledger.json")
    r, record = get_observation(studio, rec["uid"])
    a = assess(plan, ledger, record)
    return {"accepted": False, "recorded": True, "uid": rec["uid"], "record": record, "assessment": a,
            "subject": acceptance_subject(project_id, index, r["version_no"], r["record_sha256"],
                                          osha(a["adjustments"]))}


def accept_observation(studio, session, project_id, index, req):
    from ..continuity.observations import accept_observation as accept

    def fn():
        v = accept_observation_view(studio, project_id, index)
        if not v or not v.get("recorded") or v.get("accepted"):
            raise DashboardError("NOTHING_TO_ACCEPT", "no recorded, unaccepted ending for this approved segment")
        conf = _confirm(session, v["subject"], req.get("displayed_subject"))
        pdir = _pdir(studio, project_id)
        accept(studio, project_id, v["uid"], conf, plan=_load(pdir / "plan" / "shot-plan.json"),
               ledger=_load(pdir / "script" / "ledger.json"))
        from ..controller import production as P
        return {"accepted": v["uid"], "next": P.advance(studio, project_id, actor="owner-browser")}
    return _owner_action(studio, session, "accept_observation", project_id, req.get("displayed_subject"), req, fn)


__all__ = ["home", "projects", "project", "plan_view", "segment_view", "review_package", "spending", "models",
           "knowledge", "settings", "final_view", "conversation", "create_project", "upload_asset", "decide_asset",
           "decide_plan", "save_feedback", "request_segment_changes", "approve_segment", "enqueue_segment_task",
           "enqueue_project_task", "cancel_task", "DashboardError", "MEDIA_EXT", "safe_filename", "request_assembly",
           "approve_final", "request_final_changes", "export_final", "set_production", "accept_observation",
           "accept_observation_view"]
