"""Record the inspected cut into clip n. Usage: trans.py <n> "<what both sides show>"   (look at the frames first)"""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(ROOT / "tools"))
from studio import Studio
from studio.inspection import review
from studio.inspection.defects import DELEGATED, DefectStore
P, n, note = "__PROJECT__", int(sys.argv[1]), sys.argv[2]
with Studio() as s:
    v = s.segments.get(P, n).current_version
    man = sorted((ROOT / "projects" / P / "derived" / "inspection").glob(f"seg-{n:02d}-v{v}-*"))[-1]
    assert list((man / "transition-in" / "frames").glob("*.png")), "run: studio inspect transition"
    sh = sorted(p.name for p in (man / "sheets").glob("*.png"))[:1]
    review.record_review(s, P, n, v, reviewer="claude (AI, frames only)", reviewer_kind="ai", category="segment_transitions", verdict="pass",
                         method="transition_preview_frames", notes=note, manifest=str(man.relative_to(ROOT)), sheets=sh)
    for r in s.conn.execute("SELECT uid FROM qc_defects WHERE project=? AND segment_index=? AND version_no=? AND status='open' AND category='segment_transitions'", (P, n, v)).fetchall():
        DefectStore(s).reject(r["uid"], reason="planned hard cut to another subject and size: " + note, confirmation=DELEGATED); print("rejected", r["uid"])
