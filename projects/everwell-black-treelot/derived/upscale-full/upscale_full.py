"""Upscale the owner's captioned final ad ("Dale Ad - captions.mp4", project root) with Revana upscaler 1080P.
Owner request 2026-12-21: upscale the final captioned video, not the clips. Revana takes <=60 s / <=50 MB, so the video stream was split at keyframes (stream copy, no
re-encode) into pieces/pNN.mp4:
  ffmpeg -i "Dale Ad - captions.mp4" -map 0:v -c copy -f segment -segment_time 45 -reset_timestamps 1 pieces/p%02d.mp4
Each piece goes through pipeline.upscale_video (budget guard + cost notice) -> outputs/upscaled/revana/full-pNN-vK.mp4.
Then join.sh concatenates them and muxes the captioned ad's original audio back (stream copy).
Usage: upscale_full.py 00 [01 ...] [--dry]"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tools"))
from studio import Studio  # noqa: E402
from studio.revana.provider import RevanaUpscaleProvider  # noqa: E402
from studio.pipeline import upscale_video  # noqa: E402
from studio.providers import GenerationRequest  # noqa: E402

P = "everwell-black-treelot"
dry = "--dry" in sys.argv
pieces = [a.zfill(2) for a in sys.argv[1:] if a != "--dry"]
with Studio() as s:
    prov = RevanaUpscaleProvider(s)
    for n in pieces:
        params = {"input_path": f"derived/upscale-full/pieces/p{n}.mp4", "resolution": "1080p"}
        if dry:
            print(n, prov.estimate_cost(GenerationRequest(P, 0, 1, prov.model, params)), "credits")
            continue
        out = upscale_video(s, prov, P, f"full-p{n}", model=prov.model, params=params,
                            purpose=f"upscale captioned final ad piece {n} to 1080P (owner: 'Revana upscale to 1080p')")
        print(n, "->", out, flush=True)
