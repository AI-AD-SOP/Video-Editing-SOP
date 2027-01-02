"""Run one paid repair plan (level 4-6) through the guarded pipeline. Usage: edit_segment.py <n> <RP-uid> "<edit instruction>" (Seedance edit mode, picture-only)"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from studio import Studio  # noqa: E402
from studio.inspection import loop, transcribe  # noqa: E402
from studio.revana.provider import RevanaVideoProvider  # noqa: E402

P = "__PROJECT__"
n, uid = int(sys.argv[1]), sys.argv[2]
brief = json.loads((ROOT / "projects" / P / "plan" / "briefs" / f"SEG{n:02d}.continuity.json").read_text(encoding="utf-8"))
with Studio() as s:
    prov = RevanaVideoProvider(s, model="__MODEL__", max_wait_seconds=1800)
    r = loop.execute_plan(s, P, n, uid, provider=prov, model=prov.model, params={"brief_sha256": brief["brief_sha256"], "edit_instruction": sys.argv[3],
                                             # a talking shot is re-voiced (Muse refuses a voice guide with a clip; fix the voice with voice_convert.py afterwards): a picture-only edit loses the lip-sync
                                             **({"edit_with_audio": True} if len(sys.argv) > 4 else {})},
                          transcriber=transcribe.get("faster-whisper", s.root))
    print(json.dumps(r, indent=1, default=str)[:4000])
