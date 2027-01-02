#!/bin/bash
# Installs what the studio needs on a Mac (Apple chip, Homebrew already installed). Safe to run again.
# Usage, from the project folder:  bash tools/setup_mac.sh [--without-extras]
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$(uname -s)" = Darwin ] || { echo "This script is for Macs. On Windows follow the setup checklist in EDITOR_SOP.md."; exit 1; }
[ "$(uname -m)" = arm64 ] || { echo "This Mac has an Intel chip. The studio needs an Apple chip (M1 or newer)."; exit 1; }
BREW=/opt/homebrew/bin/brew
[ -x "$BREW" ] || { echo "Homebrew is missing. The editor installs it first: GUIDE_1_SET_UP_MAC.md, Step 4."; exit 1; }
eval "$("$BREW" shellenv)"
grep -qs 'brew shellenv' ~/.zprofile || echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile

# The regular ffmpeg on Homebrew cannot draw captions; ffmpeg-full can.
brew install python@3.12 git node ffmpeg-full
brew unlink ffmpeg >/dev/null 2>&1 || true
brew link --force --overwrite ffmpeg-full

[ -d .venv ] || python3.12 -m venv .venv
# Same path as on Windows, so the approval hook and every written command work unchanged.
ln -sfn python .venv/bin/python.exe
ln -sfn bin .venv/Scripts
.venv/bin/python -m pip install -q -r requirements-inspection.txt
.venv/bin/hf download Systran/faster-whisper-small.en --local-dir models/faster-whisper-small.en
echo "62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a  models/faster-whisper-small.en/model.bin" | shasum -a 256 -c -
for f in knowledge/advertising/datasets/2026-11-24-*.json; do bash studio.sh research import "$f"; done

if [ "${1:-}" != --without-extras ]; then
  [ -d ~/.graphify-venv ] || python3.12 -m venv ~/.graphify-venv
  ~/.graphify-venv/bin/python -m pip install -q graphifyy==0.9.124
  ~/.graphify-venv/bin/graphify update tools
  [ -d ~/.earshot-venv ] || python3.12 -m venv ~/.earshot-venv
  ~/.earshot-venv/bin/python -m pip install -q torch
  ~/.earshot-venv/bin/python -m pip install -q "earshot[listen,images] @ git+https://github.com/Leonxlnx/earshot@613c86743cc912c1dbbbf7a8c54ac472184b5b05"
  ~/.earshot-venv/bin/earshot doctor --fetch
  .venv/bin/python tools/voice_convert.py setup
fi

bash studio.sh sop verify
echo "Mac setup finished."
