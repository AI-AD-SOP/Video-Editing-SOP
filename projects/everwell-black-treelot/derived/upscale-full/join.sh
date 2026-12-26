#!/usr/bin/env bash
# Join the 9 Revana-upscaled pieces (stream copy, no re-encode) and mux the captioned ad's ORIGINAL audio back in
# (Revana re-encodes audio; the source audio stays byte-identical). Run from the repo root.
set -euo pipefail
D=projects/everwell-black-treelot
K=$D/outputs/upscaled/revana
L=$D/derived/upscale-full/concat.txt
: > "$L"
for n in 00 01 02 03 04 05 06 07 08; do echo "file '../../outputs/upscaled/revana/full-p$n-v1.mp4'" >> "$L"; done
ffmpeg -v error -y -f concat -safe 0 -i "$L" -i "Dale Ad - captions.mp4" -map 0:v -map 1:a -c copy \
  -movflags +faststart "Dale Ad - captions - 1080p upscaled.mp4"
