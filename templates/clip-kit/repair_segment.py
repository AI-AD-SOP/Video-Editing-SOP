"""Run one paid repair plan (level 4-6) through the guarded pipeline. Usage: repair_segment.py <n> <RP-uid>"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from studio import Studio  # noqa: E402
from studio.inspection import loop, transcribe  # noqa: E402
from studio.revana.provider import RevanaVideoProvider  # noqa: E402

P = "__PROJECT__"
n, uid, extra = int(sys.argv[1]), sys.argv[2], json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
brief = json.loads((ROOT / "projects" / P / "plan" / "briefs" / f"SEG{n:02d}.continuity.json").read_text(encoding="utf-8"))
with Studio() as s:
    prov = RevanaVideoProvider(s, model="__MODEL__", max_wait_seconds=1800)
    r = loop.execute_plan(s, P, n, uid, provider=prov, model=prov.model, params={"brief_sha256": brief["brief_sha256"], **extra},
                          transcriber=transcribe.get("faster-whisper", s.root))
    print(json.dumps(r, indent=1, default=str)[:4000])
