"""Record an AI frame review with findings on a segment version, confirm its defects (OD-015) and compute QC.
Usage: qc_fail.py <n> <version> <category> <findings.json> <evidence> [sheets]"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from studio import Studio  # noqa: E402
from studio.inspection import review  # noqa: E402
from studio.inspection.defects import DELEGATED, DefectStore  # noqa: E402

P = "__PROJECT__"
n, ver, cat, fpath, evidence = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5]
sheets = (sys.argv[6] if len(sys.argv) > 6 else "sheet_01.png").split(",")
findings = json.loads(Path(fpath).read_text(encoding="utf-8-sig"))
with Studio() as s:
    man = sorted((ROOT / "projects" / P / "derived" / "inspection").glob(f"seg-{n:02d}-v{ver}-*"))[-1]
    r = review.record_review(s, P, n, ver, reviewer="claude (AI, frames only)", reviewer_kind="ai", category=cat,
                             verdict="fail", method="contact_sheet_inspection", notes=findings[0]["description"][:300],
                             manifest=str(man.relative_to(ROOT)), sheets=sheets, findings=findings)
    ds = DefectStore(s)
    for uid in r["defects"]:
        ds.confirm(uid, method=DELEGATED, evidence=[evidence], actor="claude-cli", note="OD-015")
    print("DEFECTS", " ".join(r["defects"]))
