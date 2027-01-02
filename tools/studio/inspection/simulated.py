"""TESTS AND DEMONSTRATIONS ONLY: a simulated provider that writes a REAL local video (FFmpeg test pattern).

It exercises the complete repair path (gates, budget, splice, re-inspection) without any network or credits.
Its output says nothing about Revana repair quality: it is a coloured test pattern, not generated footage.
"""

from pathlib import Path

from ..errors import GenerationFailed
from ..providers import GenerationProvider, GenerationResult, ProviderFailure


class SimulatedVideoProvider(GenerationProvider):
    name = "simulated-video"

    def __init__(self, cost=1, *, size="480x854", pattern="testsrc2", tone=440, fail=False, black_head=0.0):
        self.cost, self.size, self.pattern, self.tone, self.fail, self.black_head = cost, size, pattern, tone, fail, black_head
        self.calls = 0

    def estimate_cost(self, request):
        return self.cost

    def capability_profile(self):
        return {"name": "simulated-video", "verified": True, "synthetic": True, "max_prompt_chars": None,
                "max_reference_assets": None, "max_segment_seconds": None,
                "supported_reference_types": None}

    def _submit(self, request, output_path, reservation):
        from ..continuity.preview import make_test_clip
        from . import media
        self.calls += 1
        if self.fail:
            raise ProviderFailure("simulated failure")
        if Path(output_path).exists():
            raise GenerationFailed("OUTPUT_EXISTS", f"refusing to overwrite {output_path}")
        scope = request.params.get("repair_scope") or {}
        seconds = scope.get("generate_seconds") or request.params.get("seconds") or 4
        make_test_clip(output_path, seconds=float(seconds), size=self.size, color=self.pattern, tone=self.tone)
        if self.black_head:
            tmp = Path(output_path).with_name(Path(output_path).stem + "-b.mp4")
            media.ffmpeg("-v", "error", "-i", str(output_path), "-vf",
                         f"drawbox=enable='lt(t,{self.black_head})':color=black:t=fill", "-c:a", "copy", str(tmp))
            Path(output_path).unlink()
            tmp.rename(output_path)
        return GenerationResult(Path(output_path), actual_cost=self.cost, external_task_id=f"simvid-{reservation.id}")


__all__ = ["SimulatedVideoProvider"]
