# Phase 9 inspection dependencies: evaluation (2026-11-24)

**Status:** Faster Whisper installed and the `small.en` model downloaded on 2026-11-24, with the owner's authorization
(CPU, INT8, English). Nothing else has been installed. Any further install needs the owner's authorization first.

## Installed (owner-authorized, 2026-11-24)
- **Package:** `faster-whisper` 1.2.1 in `.venv`. Exact versions of it and its dependencies are pinned in
  `requirements-inspection.txt`.
  - Main dependencies: ctranslate2 4.9.1, onnxruntime 1.32.0 (Silero VAD), av 19.0.2, tokenizers, numpy,
    huggingface_hub.
  - The rest of the studio still uses only the Python standard library.
- **Model:** `small.en`, downloaded once from the official SYSTRAN Hugging Face repository
  `Systran/faster-whisper-small.en`, into `models/faster-whisper-small.en/` (git-ignored, about 464 MB).
  - SHA-256 of `model.bin`: `62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a`.
  - SHA-256 of `tokenizer.json`: `929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df`.
- **Offline use:** the model loads from the local folder with `local_files_only=True` and `HF_HUB_OFFLINE=1`.
  Audio never leaves this computer.

### Verified locally (2026-11-24)
| Test | Result |
|---|---|
| Model load (CPU, INT8) | 2.8 s |
| Known-text speech: 6.9 s, synthesized offline with Windows speech synthesis | Transcribed in 4.5 s. All 18 words exact; word timestamps present; word probability 0.75–1.00 |
| No-dialogue clip: Phase 8 smoke footage, 4.1 s, ambient sound only | **Hallucinated "Thanks for watching!"** with no_speech_prob 0.74, avg_logprob −0.99 and a first-word probability of 0.004 |

**Findings:**
- **Word confidence exists.** Each word has a `probability`; each segment has `avg_logprob` and `no_speech_prob`.
- **PyAV incompatibility.** faster-whisper 1.2.1's own audio loader fails with PyAV 19 (`metadata_errors`
  argument). The studio decodes audio with FFmpeg into 16 kHz mono samples and passes them to the model. Packages
  were not changed to work around it.
- **Hallucination on non-speech audio is real.** Text on a no-dialogue segment must never be treated as confirmed
  "added dialogue". Low-confidence or high no-speech results need extra verification (VAD, silence and loudness
  measurements, a second backend, human listening) before any defect is confirmed, and never trigger regeneration
  by themselves.
- **Synthetic speech is not real speech.** It is clean, so real Everwell dialogue (music, ambience, character voices)
  will be harder. Accuracy on real ads is not yet measured.

## This computer (measured)
| Item | Value |
|---|---|
| CPU | Intel Core Ultra 5 236V, 8 cores / 8 threads |
| RAM | 15.6 GB |
| GPU | Intel Arc 130V (integrated, 8 GB shared). **No NVIDIA GPU, no CUDA** |
| Free disk (C:) | 51.2 GB |
| Python | 3.12.10 (project venv, stdlib only so far) |
| FFmpeg | 9.1 full build (gyan.dev), **with the whisper.cpp `whisper` filter built in** |

## What FFmpeg already covers (no installs)
| Need | FFmpeg filter(s) |
|---|---|
| Black frames | `blackdetect` |
| Frozen frames | `freezedetect` |
| Duplicate / near-duplicate frames | `mpdecimate` |
| Shot / scene boundaries | `scdet`, `select='gt(scene,…)'` |
| Silence | `silencedetect` |
| Loudness, clipping, abrupt level changes | `ebur128`, `astats`, `volumedetect`, `aspectralstats` |
| Image similarity between frames or footage | `ssim`, `psnr` |
| Motion / temporal activity | `siti`, `vmafmotion` |
| Blur / compression artefacts | `blurdetect`, `blockdetect`, `signalstats` |
| Frame extraction, contact sheets with timestamps | `select`, `fps`, `tile`, `drawtext` (contact sheets are internal inspection images only, never footage) |
| Waveform images for audio review | `showwavespic` |

**Visual AI.** Claude can inspect individual images (frames, contact sheets); this was verified in the Phase 8 smoke
test. It has **no** native continuous video or audio understanding. Motion and sound are judged from sampled frame
sequences, measurements and transcripts, and are labelled that way.

## Speech transcription: the one real gap
| | A. Faster Whisper (recommended) | B. FFmpeg `whisper` filter (already installed) |
|---|---|---|
| Source | https://github.com/SYSTRAN/faster-whisper | built into FFmpeg 9.1 (whisper.cpp, https://github.com/ggml-org/whisper.cpp) |
| License | MIT | MIT (whisper.cpp) |
| Install | `pip install faster-whisper` into `.venv`, which brings ctranslate2, PyAV and other dependencies (exact list confirmed at install time) | nothing |
| Model download | CTranslate2 model from Hugging Face (Systran), e.g. `small` (~0.5 GB) or `medium` (~1.5 GB) | one ggml model file, e.g. `base` 142 MiB, `small` 466 MiB, `large-v3-turbo-q5_0` 547 MiB |
| CPU (no GPU here) | supported (`device="cpu", compute_type="int8"`); README benchmark: 13 min of audio in 1m42s with ~1.5 GB RAM (small, i7-12700K) | supported; memory: small ~852 MB |
| GPU acceleration on this PC | **no**: NVIDIA/CUDA only | possible but unverified (`use_gpu` defaults to true; this build's backend is unknown); start with `use_gpu=0` |
| Word-level timestamps | **documented** (`word_timestamps=True`) | experimental (`max_len=1`); JSON field meaning not documented in what was read |
| Word confidence | not stated in the README (to verify after install) | console colour-coding only |
| Voice activity detection | Silero VAD built in | optional VAD model file |

**Recommendation.** Use **A (Faster Whisper, CPU int8)** behind an interchangeable transcription interface. Keep B as
a fallback backend, since it is already installed.

**How it would run:**
- The model is downloaded **once** (owner-authorized), then used offline (`HF_HUB_OFFLINE=1` / local path). **Audio
  never leaves this computer.**
- An 8-30 s segment should take seconds on this CPU. That is an estimate, to be measured.

**Not needed now:**
- PySceneDetect or OpenCV: FFmpeg `scdet` and `ssim` cover the first version.
- Speaker-identification and voice-similarity models: not installed or claimed. Voice identity, emotion and lip-sync
  checks stay **human inspection** (or AI judgment from frames), labelled as unverified.
- A cloud transcription service: excluded unless the owner authorizes external sharing.

## Integration (Phase 9)
Used by `tools/studio/inspection/transcribe.py` (`FasterWhisperTranscriber`). See
`docs/production/INSPECTION_ENGINE.md`. The FFmpeg whisper backend remains a placeholder (no model authorized).

## Open questions for the owner (answered 2026-11-24)
1. **Authorize installing** `faster-whisper` (and its dependencies) into `.venv`, plus a one-time model download from
   Hugging Face?
2. **Model size:** `small` (~0.5 GB, faster) or `medium` (~1.5 GB, more accurate)? The recommendation is to start
   with `small` and measure.
3. **Script language:** the Everwell script's language is still `unknown` in the project settings. English-only
   (`.en`) models are slightly more accurate for English.
