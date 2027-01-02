"""Segment-only delivery for CapCut (OD-013; master workflow section 8).

Copies ONLY the exact currently approved version of every segment, in order, to
    projects/<project>/outputs/approved-segments/01.mp4, 02.mp4, ...
byte for byte (no re-encode, no upscaling, nothing added), verifies each copy against the approved fingerprint, moves
any outdated file out of the clean folder (to outputs/superseded/<timestamp>/, never deleted), and writes the manifest
and a spending/repair summary as SEPARATE sidecar files next to the folder. No final assembled advertisement is made.
"""

import json
import shutil
from pathlib import Path

from .. import db
from ..inspection import media
from . import DeliveryError


def deliver_segments(studio, project, *, actor="claude-controller"):
    segs = sorted(studio.segments.list(project), key=lambda s: s.index)
    plan = Path(studio.root) / "projects" / project / "plan" / "shot-plan.json"
    planned = len(json.loads(plan.read_text(encoding="utf-8"))["segments"]) if plan.is_file() else len(segs)
    # a regrouped plan leaves empty records behind (they are never deleted); one that ever held a version still counts
    segs = [s for s in segs if s.index <= planned or s.current_version]
    if not segs:
        raise DeliveryError("NO_SEGMENTS", "no segments registered")
    bad = []
    for s in segs:
        ok, why = studio.segments.approval_status(project, s.index)
        if not ok:
            bad.append(why)
    if bad:
        raise DeliveryError("NOT_ALL_APPROVED", "every segment must be validly approved first: " + "; ".join(bad))
    root = Path(studio.root)
    out = root / "projects" / project / "outputs"
    clean = out / "approved-segments"
    clean.mkdir(parents=True, exist_ok=True)
    width = max(2, len(str(len(segs))))
    want = {}
    for s in segs:
        ver = studio.segments.version(s, s.approved_version)
        src = studio.segments.abs_path(ver["file_path"])
        want[f"{s.index:0{width}d}{src.suffix.lower() or '.mp4'}"] = (s, ver, src)
    stamp = studio.now_iso().replace(":", "").replace("-", "")[:15]
    moved = []
    for f in sorted(clean.iterdir()):                       # outdated or foreign files leave the clean folder
        keep = f.name in want and f.is_file() and media.sha256(f) == want[f.name][1]["content_hash"]
        if not keep:
            dest = out / "superseded" / stamp
            dest.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(dest / f.name))
            moved.append(f.name)
    files = []
    for name, (s, ver, src) in want.items():
        dst = clean / name
        if not dst.exists():
            tmp = dst.with_suffix(dst.suffix + ".part")
            shutil.copyfile(src, tmp)
            tmp.replace(dst)
        sha = media.sha256(dst)
        if sha != ver["content_hash"]:
            raise DeliveryError("COPY_MISMATCH", f"{name} does not match the approved fingerprint")
        info = media.probe(dst)
        files.append({"file": name, "segment": s.index, "version": s.approved_version, "sha256": sha,
                      "duration_seconds": info["duration"],
                      "resolution": f"{info['video']['width']}x{info['video']['height']}" if info["video"] else None,
                      "has_audio": info["has_audio"], "source": str(Path(ver["file_path"]))})
    costs = [dict(r) for r in studio.conn.execute(
        "SELECT segment_index, reason, status, estimated_micro, actual_micro FROM budget_transactions WHERE project=?",
        (project,))]
    spent = sum((c["actual_micro"] if c["actual_micro"] is not None else c["estimated_micro"]) for c in costs
                if c["status"] in ("completed", "submitted", "reserved")) / 1e6
    repairs = sum(1 for c in costs if c["reason"] == "repair")
    manifest = {"project": project, "delivered_at": studio.now_iso(), "folder": str(clean.relative_to(root)),
                "files": files, "moved_out_of_clean_folder": moved, "credits_spent_total": round(spent, 1),
                "paid_requests": len(costs), "paid_repairs": repairs,
                "note": "Exact approved bytes, numbered in story order, for CapCut. Nothing re-encoded, upscaled, "
                        "captioned or assembled. Originals, rejected and repair versions stay in footage/."}
    mf = out / "approved-segments.manifest.json"
    mf.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    (out / "approved-segments.summary.md").write_text(
        f"# {project}: approved segments for CapCut\n\nFolder: `{clean}`\n\n"
        + "\n".join(f"- {f['file']}: segment {f['segment']} v{f['version']}, {f['duration_seconds']:.2f} s, "
                    f"{f['resolution']}" for f in files)
        + f"\n\nCredits spent: {manifest['credits_spent_total']} over {len(costs)} paid request(s), "
          f"{repairs} repair(s).\n", encoding="utf-8")
    with db.transaction(studio.conn):
        n = studio.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM segment_deliveries").fetchone()["n"]
        studio.conn.execute("INSERT INTO segment_deliveries(id, uid, created_at, project, folder, files_json, "
                            "manifest_ref) VALUES (?,?,?,?,?,?,?)",
                            (n, f"SD-{n:06d}", studio.now_iso(), project, manifest["folder"], json.dumps(files),
                             str(mf.relative_to(root))))
    return {**manifest, "delivery": f"SD-{n:06d}", "clean_folder": str(clean)}


__all__ = ["deliver_segments"]
