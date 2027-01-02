"""Clean speech take through Revana (word source for a sound-only swap). Usage: tts.py <voice> <tag> "<text>" """
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(ROOT / "tools"))
from studio import Studio
from studio.revana.provider import RevanaSpeechProvider
from studio.pipeline import generate_music
s = Studio(ROOT); prov = RevanaSpeechProvider(s); voice, tag, text = sys.argv[1:4]
print([str(f) for f in generate_music(s, prov, "__PROJECT__", f"word-{tag}-{voice.lower()}", model=prov.model, subdir="speech",
      params={"text": text, "voice": voice}, purpose=f"voice repair source: {tag}")])
