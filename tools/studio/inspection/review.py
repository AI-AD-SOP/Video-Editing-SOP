"""AI and human review records bound to the evidence actually seen (items 8-13, 16).

A review records WHO judged WHAT, from WHICH evidence: the exact frame ids (from a frame manifest whose source hash
equals the reviewed version), contact sheets, transition previews, or (for a person) listening / full playback.
Coverage is computed from the frames listed, never assumed. Rules:
  * an AI reviewer must list the frames it viewed; a frame that is not in the manifest or whose file changed is refused;
  * an AI 'pass' on a must-match requirement (identity, product, script, claims) is never enough on its own: the QC
    report turns it into REQUIRES_HUMAN_INSPECTION;
  * an AI 'fail' creates a SUSPECTED defect; a human 'fail' creates a CONFIRMED one;
  * disagreements between reviewers are reported, never averaged away (agreement does not prove correctness).
"""

import json
from pathlib import Path

from .. import db
from ..learning.store import is_production_root
from ..qc import POST_GENERATION_CATEGORIES
from .defects import DefectStore
from .media import InspectionError, sha256

MUST_MATCH = ("character_consistency", "product_appearance", "script_adherence", "claim_accuracy")
AI_METHODS = ("sampled_frame_inspection", "contact_sheet_inspection", "transition_preview_frames")
HUMAN_METHODS = ("full_playback", "listening", "frame_inspection", "transition_preview_playback")
VERDICTS = ("pass", "fail", "uncertain", "requires_human")


def _manifest(root, ref):
    p = Path(root) / ref
    if p.is_dir():
        p = p / "frames" / "manifest.json" if (p / "frames").is_dir() else p / "manifest.json"
    if not p.is_file():
        raise InspectionError("NO_MANIFEST", f"frame manifest not found: {ref}")
    return p, json.loads(p.read_text(encoding="utf-8"))


def human_subject(project, index, version_no, category, verdict):
    return f"qc-human-review:{project}:{index}:v{version_no}:{category}:{verdict}"


def record_review(studio, project, index, version_no, *, reviewer, reviewer_kind, category, verdict, method,
                  notes, manifest=None, frame_ids=(), sheets=(), findings=(), synthetic=False, confirmation=None):
    if category not in POST_GENERATION_CATEGORIES:
        raise InspectionError("BAD_CATEGORY", f"category must be one of the QC categories, not {category}")
    if verdict not in VERDICTS or reviewer_kind not in ("ai", "human"):
        raise InspectionError("BAD_VALUE", "invalid verdict or reviewer kind")
    if reviewer_kind == "ai" and method not in AI_METHODS:
        raise InspectionError("BAD_METHOD", f"an AI reviewer works from frames: {AI_METHODS}")
    if reviewer_kind == "human" and method not in HUMAN_METHODS + AI_METHODS:
        raise InspectionError("BAD_METHOD", "unknown human review method")
    if not str(notes).strip():
        raise InspectionError("NO_NOTES", "describe what was judged")
    if reviewer_kind == "human":   # a person's verdict is recorded only through the owner's terminal confirmation
        from .. import human
        human.require(confirmation, human_subject(project, index, version_no, category, verdict))
        reviewer = f"owner ({confirmation.channel}): {reviewer}"
    if synthetic and is_production_root(studio.root):
        raise InspectionError("SYNTHETIC_IN_PRODUCTION", "synthetic reviews may not enter the real studio")
    seg = studio.segments.get(project, index)
    ver = studio.segments.version(seg, version_no)
    if ver is None:
        raise InspectionError("NO_VERSION", f"no version {version_no}")
    coverage = {"method": method, "frames_viewed": [], "sheets_viewed": list(sheets)}
    if manifest or frame_ids or sheets:
        mpath, man = _manifest(studio.root, manifest)
        if man["source_sha256"] != ver["content_hash"]:
            raise InspectionError("WRONG_FOOTAGE", "the frames come from different footage than the reviewed version")
        by_id = {f["id"]: f for f in man["frames"]}
        for fid in frame_ids:
            f = by_id.get(fid)
            if f is None:
                raise InspectionError("UNKNOWN_FRAME", f"{fid} is not in the manifest")
            if sha256(mpath.parent / f["file"]) != f["sha256"]:
                raise InspectionError("FRAME_CHANGED", f"{fid} changed after extraction")
            coverage["frames_viewed"].append({"id": fid, "t": f["t"]})
        sheet_tiles = [t for s in man.get("contact_sheets", []) if s["file"] in sheets for t in s["tiles"]]
        if len(sheet_tiles) == 0 and sheets:
            raise InspectionError("UNKNOWN_SHEET", "listed contact sheets are not in the manifest")
        ts = sorted({x["t"] for x in coverage["frames_viewed"]} | {t["t"] for t in sheet_tiles})
        total = man["coverage"].get("frames_in_file")
        coverage.update({"manifest": str(mpath.relative_to(studio.root)), "distinct_times_viewed": len(ts),
                         "frames_in_file": total, "time_span": [ts[0], ts[-1]] if ts else None,
                         "fraction_of_frames": round(len(ts) / total, 4) if total else None})
    if reviewer_kind == "ai" and not coverage["frames_viewed"] and not coverage["sheets_viewed"]:
        raise InspectionError("NO_EVIDENCE_VIEWED", "an AI review must list the frames or contact sheets it viewed")
    with db.transaction(studio.conn):
        n = studio.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM qc_reviews").fetchone()["n"]
        uid = f"QR-{n:06d}"
        studio.conn.execute(
            "INSERT INTO qc_reviews(id, uid, created_at, synthetic, project, segment_index, version_no, content_sha256, "
            "reviewer, reviewer_kind, category, method, verdict, coverage_json, findings_json, notes) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (n, uid, studio.now_iso(), int(synthetic), project, index, version_no, ver["content_hash"], reviewer,
             reviewer_kind, category, method, verdict, json.dumps(coverage), json.dumps(list(findings)), notes))
    ds = DefectStore(studio)
    made = []
    for f in findings:
        if f.get("verdict", "fail") != "fail":
            continue
        d = ds.create(project=project, segment_index=index, version_no=version_no, content_sha256=ver["content_hash"],
                      category=category, check_id=f.get("check", f"{reviewer_kind}_review"),
                      description=f["description"], expected=f.get("expected", "as planned / approved reference"),
                      observed=f.get("observed", f["description"]), severity=f.get("severity", "major"),
                      confidence=f.get("confidence", "medium"),
                      verification="confirmed" if reviewer_kind == "human" else "suspected",
                      detection_method="human" if reviewer_kind == "human" else "ai_judgment",
                      start=f.get("start"), end=f.get("end"), shot_ids=f.get("shot_ids", ()),
                      line_ids=f.get("line_ids", ()),   # a repair must keep the lines a finding names (Robert SEG25 L178)
                      evidence=[f"qc_review:{uid}"] + [f"frame:{x}" for x in f.get("frame_ids", [])],
                      synthetic=synthetic, actor=reviewer, fp_extra=f["description"][:60])
        made.append(d["uid"])
    return {"uid": uid, "coverage": coverage, "defects": made}


def reviews(studio, project, index, version_no, category=None):
    q, p = "SELECT * FROM qc_reviews WHERE project=? AND segment_index=? AND version_no=?", [project, index, version_no]
    if category:
        q += " AND category=?"
        p.append(category)
    out = []
    for r in studio.conn.execute(q + " ORDER BY id", p):
        d = dict(r)
        d["coverage"] = json.loads(d.pop("coverage_json"))
        d["findings"] = json.loads(d.pop("findings_json"))
        out.append(d)
    return out


def disagreements(studio, project, index, version_no):
    by = {}
    for r in reviews(studio, project, index, version_no):
        by.setdefault(r["category"], []).append(r)
    out = []
    for cat, rs in by.items():
        verdicts = {r["verdict"] for r in rs}
        if "pass" in verdicts and "fail" in verdicts:
            out.append({"category": cat, "reviews": [(r["uid"], r["reviewer"], r["verdict"]) for r in rs],
                        "status": "unresolved", "note": "reviewers disagree; a person decides (agreement is not proof)"})
    return out


__all__ = ["record_review", "reviews", "disagreements", "MUST_MATCH"]
