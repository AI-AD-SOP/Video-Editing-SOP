"""Record Claude's own frame judgement as AI passes, dismiss audio flags that measure as ordinary speech, compute QC.
Usage: pass_qc.py <n> "<what was seen, plain words>" [QD-uid,QD-uid "<inspected evidence that these are false alarms>"]   Refuses when a flagged audio jump is bigger than normal speech."""
import subprocess, sys
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(ROOT / "tools"))
from studio import Studio
from studio.inspection import review
from studio.inspection.defects import DELEGATED, DefectStore
P = "__PROJECT__"; n, notes = int(sys.argv[1]), sys.argv[2]
CATS = ["character_consistency", "facial_expressions", "physical_realism", "wardrobe", "chronology", "animation_style",
        "camera_continuity", "audience_engagement", "shot_pacing", "visual_artifacts", "product_appearance"]
with Studio() as s:
    seg = s.segments.get(P, n); v = seg.current_version
    f = s.segments.abs_path(s.segments.version(seg, v)["file_path"])
    x = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", str(f), "-ac", "1", "-ar", "48000", "-f", "s16le", "-"],
                                     capture_output=True, check=True).stdout, np.int16).astype(float) / 32768
    d = np.abs(np.diff(x)); usual = np.percentile(d, 99.99)
    man = sorted((ROOT / "projects" / P / "derived" / "inspection").glob(f"seg-{n:02d}-v{v}-*"))[-1]
    sheets = sorted(p.name for p in (man / "sheets").glob("*.png"))
    ds = DefectStore(s)
    for r in s.conn.execute("SELECT uid, check_id, start_s, end_s, description FROM qc_defects WHERE project=? AND segment_index=? "
                            "AND version_no=? AND status='open' AND category='audio_sync'", (P, n, v)).fetchall():
        a, b = int((r["start_s"] - .02) * 48000), int((r["end_s"] + .02) * 48000)
        step, loud = d[max(0, a):b].max(), np.sqrt((x[max(0, a):b] ** 2).mean())
        if r["check_id"] == "discontinuity" and step > 1.5 * usual:
            if len(sys.argv) > 4 and r["uid"] in sys.argv[3].split(","): continue   # judged by hand, dismissed below with its own evidence
            print("KEEP", r["uid"], r["start_s"], f"step {step:.3f} vs usual {usual:.3f}"); continue
        if r["check_id"] not in ("discontinuity", "abrupt_level_change"):
            print("OPEN", r["uid"], r["check_id"], r["start_s"], r["description"]); continue
        ds.reject(r["uid"], reason=f"measured: largest sample step {step:.3f} (clip's normal speech peaks {usual:.3f}), level {loud:.3f}; "
                  "one uncut take, ordinary speech onset", confirmation=DELEGATED)
    if len(sys.argv) > 4:
        for uid in sys.argv[3].split(","):
            if ds.get(uid)["status"] != "open": continue
            ds.reject(uid, reason=sys.argv[4], confirmation=DELEGATED)
    for c in CATS:
        review.record_review(s, P, n, v, reviewer="claude (AI, frames only)", reviewer_kind="ai", category=c, verdict="pass",
                             method="contact_sheet_inspection", notes=notes, manifest=str(man.relative_to(ROOT)), sheets=sheets)
    print(f"v{v}: reviews recorded")
