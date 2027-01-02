"""List open defects of a segment version (uid, category, check, interval, verification, description)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from studio import Studio  # noqa: E402

P = "__PROJECT__"
n, ver = int(sys.argv[1]), int(sys.argv[2])
cats = set(sys.argv[3].split(",")) if len(sys.argv) > 3 else None
with Studio() as s:
    for r in s.conn.execute("SELECT uid, category, check_id, start_s, end_s, verification, status, description FROM qc_defects "
                            "WHERE project=? AND segment_index=? AND version_no=? ORDER BY id", (P, n, ver)):
        if r["status"] != "open" or (cats and r["category"] not in cats):
            continue
        print(r["uid"], r["category"], r["check_id"], r["start_s"], r["end_s"], r["verification"], "|", (r["description"] or "")[:110])
