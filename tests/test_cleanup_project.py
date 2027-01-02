import tempfile
import unittest
from pathlib import Path

import cleanup_project as C


class FinishedAd(unittest.TestCase):
    def test_all_media_goes_except_clips_voices_recipes_and_records(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            files = {"footage/seg-01/v2.mp4": "clip", "outputs/approved-segments/01.mp4": "clip",
                     "outputs/approved-segments/02.mp4": "hand edited", "outputs/edited-clips/01.mp4": "clip",
                     "outputs/speech/keep.wav": "k", "outputs/speech/old.wav": "o", "inputs/Ref video.mp4": "r",
                     "inputs/voice_dale.wav": "v", "inputs/audio/mix.wav": "m", "derived/x/F1.png": "f",
                     "derived/inspection/seg-08-v5-ab/frames/F1.png": "f",
                     "derived/x/manifest.json": "{}", "assets/sheet.png": "a", "assets/voice.wav": "v",
                     "derived/final-captions/font.png": "p", "script/original.md": "s"}
            for name, text in files.items():
                (p / name).parent.mkdir(parents=True, exist_ok=True)
                (p / name).write_text(text, encoding="utf-8")
            got = {f.relative_to(p).as_posix() for f, _ in C.finished_media(p, {"keep.wav"}, [8])}
        self.assertEqual(got, {"outputs/approved-segments/01.mp4", "outputs/speech/old.wav", "inputs/audio/mix.wav",
                               "derived/x/F1.png", "inputs/Ref video.mp4", "assets/sheet.png"})


if __name__ == "__main__":
    unittest.main()
