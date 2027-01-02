"""Generate one segment through the guarded pipeline (gate + budget guard + cost notice). Usage: gen_segment.py <n> [repair]"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from studio import Studio  # noqa: E402
from studio.revana.provider import RevanaVideoProvider  # noqa: E402
from studio.pipeline import generate_segment  # noqa: E402

P = "__PROJECT__"
n = int(sys.argv[1])
reason = sys.argv[2] if len(sys.argv) > 2 else "initial"
brief = json.loads((ROOT / "projects" / P / "plan" / "briefs" / f"SEG{n:02d}.continuity.json").read_text(encoding="utf-8"))
with Studio() as s:
    prov = RevanaVideoProvider(s, model="__MODEL__", max_wait_seconds=1800)
    v = generate_segment(s, prov, P, n, model=prov.model, params={"brief_sha256": brief["brief_sha256"]},
                         reason=reason, purpose=f"__AD__ SEG{n:02d} ({reason})")
    print("VERSION", v)
