"""Interchangeable LOCAL speech transcription (item 6). Audio never leaves this computer.

Backends
    faster-whisper   owner-authorized 2026-11-24: model small.en, CPU, INT8, English, offline from models/.
                     Audio is decoded by FFmpeg (faster-whisper 1.2.1's own loader is incompatible with PyAV 19).
    ffmpeg-whisper   FFmpeg's built-in whisper.cpp filter. NOT AVAILABLE until a ggml model file is authorized and
                     placed in models/whisper.cpp/ (no model has been downloaded for it).
    simulated        tests and demonstrations only (marked synthetic; refused as evidence in the real studio).

A transcript is a statistical estimate, never ground truth. It keeps word timestamps, word probabilities, segment
avg_logprob and no_speech_prob so the dialogue comparison can grade every difference. Transcripts are internal QC
records only: they are never burned in as captions.
"""

import os
import time
from pathlib import Path

from .media import InspectionError

DEFAULT_MODEL_DIR = Path("models") / "faster-whisper-small.en"


class Transcriber:
    name = "base"
    model_id = None
    synthetic = False

    def available(self):  # pragma: no cover - interface
        return False, "not implemented"

    def settings(self) -> dict:
        return {}

    def transcribe(self, path, *, initial_prompt=None) -> dict:  # pragma: no cover - interface
        raise NotImplementedError


def _result(backend, model, settings, segments, duration, seconds, synthetic=False, initial_prompt=None):
    return {"backend": backend, "model": model, "settings": settings, "initial_prompt_used": bool(initial_prompt),
            "duration": duration, "processing_seconds": round(seconds, 2), "synthetic": synthetic,
            "segments": segments, "text": " ".join(s["text"].strip() for s in segments).strip(),
            "words": [w for s in segments for w in s["words"]]}


class FasterWhisperTranscriber(Transcriber):
    name = "faster-whisper"

    def __init__(self, root, model_dir=None, *, device="cpu", compute_type="int8", language="en", beam_size=5,
                 vad_filter=False):
        # VAD off: over a loud crowd it dropped a shouted line and re-timed later words by ~13 s (Reunion SEG01 v5)
        # models live in the main project folder (shared by isolated studios such as examples/smoke-studio)
        from .. import DEFAULT_ROOT
        local = Path(root) / DEFAULT_MODEL_DIR
        self.model_dir = Path(model_dir) if model_dir else (local if local.is_dir() else Path(DEFAULT_ROOT) / DEFAULT_MODEL_DIR)
        self.model_id = self.model_dir.name
        self.device, self.compute_type, self.language = device, compute_type, language
        self.beam_size, self.vad_filter = beam_size, vad_filter
        self._model = None

    def settings(self):
        return {"model_dir": self.model_dir.name, "device": self.device, "compute_type": self.compute_type,
                "language": self.language, "beam_size": self.beam_size, "vad_filter": self.vad_filter,
                "word_timestamps": True, "offline": True, "decode": "s16le"}

    def available(self):
        try:
            import faster_whisper  # noqa: F401
        except ImportError:
            return False, "faster-whisper is not installed in .venv"
        if not (self.model_dir / "model.bin").is_file():
            return False, f"model not found at {self.model_dir} (one-time owner-authorized download needed)"
        return True, "ready (local, offline)"

    def _load(self):
        if self._model is None:
            os.environ["HF_HUB_OFFLINE"] = "1"          # never contact Hugging Face at run time
            os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
            from faster_whisper import WhisperModel
            self._model = WhisperModel(str(self.model_dir), device=self.device, compute_type=self.compute_type,
                                       local_files_only=True)
        return self._model

    def transcribe(self, path, *, initial_prompt=None):
        ok, why = self.available()
        if not ok:
            raise InspectionError("TRANSCRIBER_UNAVAILABLE", why)
        import numpy as np
        from ..research.media import _tool
        import subprocess
        # 16-bit PCM: FFmpeg's integer downmix keeps the signal inside full scale. The float downmix does not (Robert SEG25
        # v9-v11: peaks of 1.2 and a different mix), and the transcript of 'You looked. Yeah.' came back empty
        raw = subprocess.run([_tool("ffmpeg"), "-hide_banner", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac",
                              "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True, timeout=600)
        if raw.returncode != 0:
            from . import media
            if not media.probe(path)["audio"]:
                # a file with no soundtrack has no words: an empty transcript, so the inspection reports the missing
                # lines as defects instead of stopping (Reunion SEG17 v2, a picture-only piece)
                return _result(self.name, self.model_id, self.settings(), [], 0.0, 0.0, initial_prompt=initial_prompt)
            raise InspectionError("AUDIO_DECODE_FAILED", raw.stderr.decode(errors="replace")[-300:])
        audio = np.frombuffer(raw.stdout, np.int16).astype(np.float32) / 32768.0
        t0 = time.time()
        segs, info = self._load().transcribe(audio, language=self.language, word_timestamps=True,
                                             vad_filter=self.vad_filter, beam_size=self.beam_size,
                                             initial_prompt=initial_prompt, condition_on_previous_text=False)
        out = []
        for s in segs:
            out.append({"start": round(s.start, 3), "end": round(s.end, 3), "text": s.text,
                        "avg_logprob": round(s.avg_logprob, 4), "no_speech_prob": round(s.no_speech_prob, 4),
                        "words": [{"start": round(w.start, 3), "end": round(w.end, 3), "word": w.word,
                                   "probability": round(w.probability, 4), "segment_no_speech": round(s.no_speech_prob, 4),
                                   "segment_avg_logprob": round(s.avg_logprob, 4)} for w in (s.words or [])]})
        return _result(self.name, self.model_id, self.settings(), out, round(info.duration, 3), time.time() - t0,
                       initial_prompt=initial_prompt)


class FFmpegWhisperTranscriber(Transcriber):
    """Fallback backend (FFmpeg's built-in whisper.cpp filter). Needs an authorized ggml model; none is installed."""
    name = "ffmpeg-whisper"

    def __init__(self, root, model_file=None):
        self.model_file = Path(model_file) if model_file else None
        if self.model_file is None:
            d = Path(root) / "models" / "whisper.cpp"
            hits = sorted(d.glob("ggml-*.bin")) if d.is_dir() else []
            self.model_file = hits[0] if hits else None
        self.model_id = self.model_file.name if self.model_file else None

    def available(self):
        if not self.model_file or not self.model_file.is_file():
            return False, ("no ggml model in models/whisper.cpp/ (download needs the owner's authorization); word-level "
                           "output of this filter is also unverified")
        return False, "implemented as a placeholder only: its JSON word output has not been verified yet"

    def transcribe(self, path, *, initial_prompt=None):
        raise InspectionError("TRANSCRIBER_UNAVAILABLE", self.available()[1])


class SimulatedTranscriber(Transcriber):
    """TESTS / DEMOS ONLY: returns a given transcript (or per-prompt transcripts). Marked synthetic."""
    name = "simulated"
    synthetic = True

    def __init__(self, words, *, duration=None, primed_words=None, model_id="simulated"):
        self.words, self.primed, self.duration, self.model_id = words, primed_words, duration, model_id

    def available(self):
        return True, "synthetic"

    def settings(self):
        return {"synthetic": True}

    def transcribe(self, path, *, initial_prompt=None):
        words = self.primed if (initial_prompt and self.primed is not None) else self.words
        ws = [dict(w, segment_no_speech=w.get("segment_no_speech", 0.0),
                   segment_avg_logprob=w.get("segment_avg_logprob", -0.2)) for w in words]
        seg = [{"start": ws[0]["start"] if ws else 0, "end": ws[-1]["end"] if ws else 0,
                "text": "".join(w["word"] for w in ws), "avg_logprob": min([w["segment_avg_logprob"] for w in ws] or [0]),
                "no_speech_prob": max([w["segment_no_speech"] for w in ws] or [0]), "words": ws}] if ws else []
        return _result(self.name, self.model_id, self.settings(), seg, self.duration, 0.0, synthetic=True,
                       initial_prompt=initial_prompt)


def get(name, root, **kw):
    if name in ("faster-whisper", None, "default"):
        return FasterWhisperTranscriber(root, **kw)
    if name == "ffmpeg-whisper":
        return FFmpegWhisperTranscriber(root, **kw)
    raise InspectionError("UNKNOWN_TRANSCRIBER", f"unknown transcriber {name}")


__all__ = ["Transcriber", "FasterWhisperTranscriber", "FFmpegWhisperTranscriber", "SimulatedTranscriber", "get"]
