"""Register a locally built file as the next version of a segment (free local edit; owner FB-000143 bit-exact rebuild).
Usage: register_local.py <n> <file> <source_version> <inputs comma-separated> <reason>"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from studio import Studio  # noqa: E402
from studio.inspection import replace  # noqa: E402

P = "__PROJECT__"
n, f, src_v, inputs, reason = int(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4].split(","), sys.argv[5]
with Studio() as s:
    seg = s.segments.get(P, n)
    src = s.segments.abs_path(s.segments.version(seg, src_v)["file_path"])
    out = s.segments.footage_path(P, n, s.segments.next_version_no(P, n))
    s.segments.begin_generation(P, n)
    try:
        shutil.copyfile(f, out)
    except Exception as e:
        s.segments.mark_generation_failed(P, n, f"local register failed: {e}")
        raise
    edit = replace.record_edit(s, project=P, segment_index=n, operation="composite", source=src,
                               inputs=[Path(x) for x in inputs], output=out, args=["see report"],
                               report={"operation": "bit_exact_composite", "reason": reason})
    print("NEW VERSION", s.segments.register_generated_version(P, n, out), edit, out)
