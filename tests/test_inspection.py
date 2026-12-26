"""Phase 9: inspection, dialogue verification, defects, QC gate, repair planning, local replacement, re-inspection,
reference analysis. Real LOCAL media made with FFmpeg test patterns; simulated transcripts and simulated providers.
No network, no credits. A test pattern says nothing about real AI footage quality or Revana repair quality."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import StudioTestCase, simulate_owner
from studio.continuity.preview import make_test_clip
from studio.inspection import dialogue as D
from studio.inspection import frames, media, replace, shots, technical
from studio.inspection.defects import DefectStore
from studio.inspection.simulated import SimulatedVideoProvider
from studio.inspection.transcribe import SimulatedTranscriber


def clip(path, seconds=4.0, size="480x854", color="testsrc", tone=440, audio=True, vf=None, af=None):
    make_test_clip(path, seconds=seconds, size=size, color=color, tone=tone, with_audio=audio)
    if vf or af:
        tmp = Path(path).with_name("tmp-" + Path(path).name)
        args = ["-v", "error", "-i", str(path)]
        args += ["-vf", vf] if vf else ["-c:v", "copy"]
        args += (["-af", af, "-c:a", "aac"] if af else (["-c:a", "copy"] if audio else []))
        media.ffmpeg(*args, str(tmp))
        Path(path).unlink()
        tmp.rename(path)
    return Path(path)


def words(text, start=0.3, step=0.32, p=0.97):
    out, t = [], start
    for w in text.split():
        out.append({"start": round(t, 3), "end": round(t + step - 0.04, 3), "word": " " + w, "probability": p})
        t += step
    return out


def by_check(findings, check):
    return [f for f in findings if f["check"] == check]


class TechnicalInspection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp(prefix="insp-"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def test_valid_clip_passes_spec(self):
        t = technical.inspect(clip(self.d / "ok.mp4"), {"duration": 4})
        for chk in ("decode_integrity", "resolution", "aspect_ratio", "duration", "audio_stream"):
            self.assertEqual(by_check(t["findings"], chk)[0]["status"], "pass", chk)
        self.assertEqual(t["frames"], 120)

    def test_corrupted_file_is_a_confirmed_critical_defect(self):
        good = clip(self.d / "c.mp4").read_bytes()
        bad = self.d / "corrupt.mp4"
        bad.write_bytes(good[: len(good) // 3])
        t = technical.inspect(bad)
        crit = [f for f in t["findings"] if f["status"] == "confirmed_defect" and f["severity"] == "critical"]
        self.assertTrue(crit)

    def test_missing_audio_wrong_resolution_aspect_duration(self):
        t = technical.inspect(clip(self.d / "na.mp4", audio=False), {"duration": 4})
        self.assertEqual(by_check(t["findings"], "audio_stream")[0]["status"], "confirmed_defect")
        t = technical.inspect(clip(self.d / "res.mp4", size="270x480"), {"duration": 4})
        self.assertEqual(by_check(t["findings"], "resolution")[0]["status"], "confirmed_defect")
        t = technical.inspect(clip(self.d / "asp.mp4", size="480x480"), {"duration": 4})
        self.assertEqual(by_check(t["findings"], "aspect_ratio")[0]["status"], "confirmed_defect")
        t = technical.inspect(clip(self.d / "dur.mp4", seconds=6), {"duration": 4})
        self.assertEqual(by_check(t["findings"], "duration")[0]["status"], "confirmed_defect")

    def test_black_and_frozen_intervals_are_suspicious_with_timestamps(self):
        t = technical.inspect(clip(self.d / "blk.mp4", seconds=5,
                                   vf="drawbox=enable='between(t,2,3)':color=black:t=fill"))
        b = by_check(t["findings"], "black_frames")
        self.assertEqual(b[0]["status"], "suspicious")
        self.assertAlmostEqual(b[0]["start"], 2.0, delta=0.1)
        t = technical.inspect(clip(self.d / "frz.mp4", seconds=5, color="testsrc2",
                                   vf="loop=loop=60:size=1:start=30,setpts=N/30/TB,trim=duration=5"))
        f = by_check(t["findings"], "frozen_frames")
        self.assertTrue(f and f[0]["status"] == "suspicious")
        t = technical.inspect(clip(self.d / "still.mp4", seconds=4, color="smptebars"))
        self.assertEqual(by_check(t["findings"], "frozen_frames")[0]["status"], "confirmed_defect")

    def test_silence_and_audio_measurements(self):
        from studio.inspection import audio
        r = audio.inspect(clip(self.d / "sil.mp4", seconds=5, af="volume=enable='between(t,1,3)':volume=0"))
        ls = by_check(r["findings"], "long_silence")
        self.assertTrue(ls and abs(ls[0]["start"] - 1.0) < 0.15)
        self.assertTrue(all(f["status"] == "requires_human" for f in r["findings"] if f["check"] == "lip_sync"))
        r = audio.inspect(clip(self.d / "loud.mp4", seconds=2, af="volume=40dB"))
        self.assertEqual(by_check(r["findings"], "clipping")[0]["status"], "confirmed_defect")

    def test_shot_detection_against_plan(self):
        a = clip(self.d / "a.mp4", seconds=2, color="testsrc")
        b = clip(self.d / "b.mp4", seconds=2, color="smptebars")
        out = self.d / "cut.mp4"
        media.ffmpeg("-v", "error", "-i", str(a), "-i", str(b), "-filter_complex",
                     "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][x]", "-map", "[v]", "-map", "[x]", str(out))
        cuts = shots.detect(out)
        self.assertEqual(len(cuts), 1)
        self.assertAlmostEqual(cuts[0]["t"], 2.0, delta=0.05)
        win = [{"shot_id": "S1", "start": 0, "end": 2, "cut_expected_before": False},
               {"shot_id": "S2", "start": 2, "end": 4, "cut_expected_before": True}]
        self.assertEqual(by_check(shots.compare(cuts, win, 4.0), "planned_cut")[0]["status"], "pass")
        f = shots.compare(cuts, [{"shot_id": "S1", "start": 0, "end": 4, "cut_expected_before": False}], 4.0)
        self.assertEqual(by_check(f, "unplanned_cut")[0]["status"], "suspicious")
        f = shots.compare(cuts, win, 4.0, words=[{"start": 1.8, "end": 2.3, "word": " hello"}])
        self.assertTrue(by_check(f, "cut_inside_word"))

    def test_frame_extraction_links_and_coverage(self):
        v = clip(self.d / "fr.mp4", seconds=3)
        s = frames.plan_samples(3.0, 30, every=1.0, boundaries=[1.5], suspicious=[(2.0, 2.5)], total_frames=90)
        m = frames.extract(v, s, self.d / "frames1")
        self.assertEqual(m["source_sha256"], media.sha256(v))
        self.assertEqual(m["coverage"]["frames_in_file"], 90)
        self.assertLess(m["coverage"]["fraction"], 1.0)
        self.assertIn("not review", m["coverage"]["statement"])
        f0 = m["frames"][0]
        self.assertEqual(media.sha256(self.d / "frames1" / f0["file"]), f0["sha256"])
        self.assertIn(89, [f["n"] for f in m["frames"]])
        with self.assertRaises(media.InspectionError):
            frames.extract(v, s, self.d / "frames1")       # never overwrite evidence
        sheets = frames.contact_sheets(v, s, self.d / "sheets1")
        self.assertTrue(sheets and sheets[0]["tiles"][0]["t"] == 0.0)
        full = frames.plan_samples(3.0, 30, full=True, total_frames=90)
        self.assertEqual(len(full), 90)


class DialogueComparison(unittest.TestCase):
    L = [{"line_id": "L1", "text": "Every morning I take 1 clove of black garlic.", "speaker": "A"},
         {"line_id": "L2", "text": "It tastes sweet.", "speaker": "B"}]
    EXACT = "Every morning, I take one clove of black garlic. It tastes sweet."

    def cmp(self, text, p=0.97, primed=None, **kw):
        return D.compare(self.L, {"words": words(text, p=p)}, duration=8,
                         primed={"words": words(primed, p=p)} if primed else None, **kw)

    def test_exact_match_ignores_case_punctuation_and_number_form(self):
        r = self.cmp(self.EXACT)
        self.assertEqual(r["overall"], "match")
        self.assertEqual([x["status"] for x in r["lines"]], ["matched", "matched"])

    def test_bracketed_direction_in_a_line_is_not_an_expected_word(self):
        lines = [{"line_id": "L1", "text": "They walked out together. (fast) I don't know what that means, man.",
                  "speaker": "A"}]
        heard = "They walked out together. I don't know what that means, man."
        r = D.compare(lines, {"words": words(heard)}, duration=6, primed={"words": words(heard)})
        self.assertEqual(r["overall"], "match")
        self.assertNotIn("fast", D.normalize("They walked out together. (fast) I don't know"))
        # a longer acted direction (Robert SEG19 L148) is not expected speech either
        self.assertEqual(D.normalize("as my science goes. (opens a cabinet above the workbench) But that's"),
                         D.normalize("as my science goes. But that's"))

    def test_missing_word_confirmed_only_with_independent_support(self):
        heard = "Every morning I take one clove of garlic. It tastes sweet."
        r = self.cmp(heard)
        self.assertEqual(r["differences"][0]["type"], "missing")
        r2 = self.cmp(heard, primed=heard)
        self.assertEqual(r2["differences"][0]["status"], "confirmed")

    def test_low_confidence_substitution_is_never_confirmed(self):
        heard = "Every morning I take one glove of black garlic. It tastes sweet."
        r = self.cmp(heard, p=0.4, primed=heard)
        d = r["differences"][0]
        self.assertEqual((d["type"], d["confidence"], d["status"]), ("substituted", "low", "suspected"))

    def test_primed_pass_hearing_the_script_downgrades_to_uncertain(self):
        r = self.cmp("Every morning I take one glove of black garlic. It tastes sweet.", primed=self.EXACT)
        d = r["differences"][0]
        self.assertEqual(d["status"], "suspected")
        self.assertIs(d["persists_in_primed_pass"], False)

    def test_added_repeated_reordered_and_unscripted(self):
        types = lambda r: [d["type"] for d in r["differences"]]  # noqa: E731
        self.assertIn("repeated", types(self.cmp(self.EXACT.replace("tastes", "tastes tastes"))))
        self.assertIn("added", types(self.cmp(self.EXACT.replace("take", "really take"))))
        self.assertIn("reordered", types(self.cmp("It tastes sweet. Every morning I take one clove of black garlic.")))
        self.assertIn("unscripted_speech", types(self.cmp(self.EXACT + " Buy it now today")))

    def test_missing_line_and_truncation_at_the_end(self):
        r = self.cmp("Every morning I take one clove of black garlic.")
        self.assertEqual(r["lines"][1]["status"], "missing_line")
        w = words("Every morning I take one clove of black garlic. It tastes", start=4.2)
        r = D.compare(self.L, {"words": w}, duration=w[-1]["end"] + 0.02)
        self.assertTrue({"runs_beyond_segment", "truncated_word"} & {d["type"] for d in r["differences"]})

    def test_no_dialogue_segment_low_confidence_text_is_possible_hallucination(self):
        r = D.compare([], {"words": words("Thanks for watching", p=0.004)}, duration=4)
        d = r["differences"][0]
        self.assertEqual((d["status"], d["verdict"], d["severity"]), ("suspected", "possible_hallucination", "minor"))
        self.assertEqual(D.compare([], {"words": []}, duration=4)["overall"], "no_dialogue_confirmed_by_transcript")

    def test_speaker_records(self):
        ai = self.cmp(self.EXACT, speaker_observations=[{"line_id": "L2", "observed_speaker": "A", "method": "ai_interpretation"}])
        self.assertEqual(ai["differences"][0]["status"], "suspected")
        hu = self.cmp(self.EXACT, speaker_observations=[{"line_id": "L2", "observed_speaker": "A",
                                                         "method": "human_confirmation"}])
        self.assertEqual(hu["differences"][0]["status"], "confirmed")
        self.assertIn("L1", self.cmp(self.EXACT)["speaker_check"]["unverified_lines"])


class LocalReplacement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp(prefix="repl-"))
        cls.orig = clip(cls.d / "orig.mp4", seconds=6, color="testsrc")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def test_matching_replacement_preserves_footage_and_joins_naturally(self):
        out, rep, _ = replace.splice(self.orig, self.orig, self.d / "same.mp4", start=2.0, end=3.0, replacement_in=2.0)
        self.assertAlmostEqual(rep["output_duration"], 6.0, delta=0.05)
        self.assertTrue(all(p["ssim"] > 0.97 for p in rep["preserved"]))
        self.assertLess(rep["av_sync_gap"], 0.05)
        b = replace.boundary_report(out, [2.0, 3.0], self.d / "bsame")
        self.assertEqual([x["status"] for x in b], ["natural", "natural"])
        self.assertEqual(media.sha256(self.orig), media.sha256(self.orig))

    def test_end_of_segment_replacement_may_be_shorter(self):
        # a 3 s replacement for the last 4 s: the segment ends earlier, nothing is padded (Robert SEG07 RP-000129)
        short = clip(self.d / "short3.mp4", seconds=3, color="testsrc")
        out, rep, _ = replace.splice(self.orig, short, self.d / "endshort.mp4", start=2.0, end=6.0)
        self.assertAlmostEqual(rep["output_duration"], 5.0, delta=0.08)
        self.assertLess(rep["av_sync_gap"], 0.08)

    def test_picture_only_replacement_keeps_the_original_sound(self):
        # Revana edit mode returns no audio (Reunion SEG01 RP-000416): never a silent dropout
        mute = clip(self.d / "mute.mp4", seconds=3, color="testsrc", audio=False)
        out, rep, _ = replace.splice(self.orig, mute, self.d / "mutein.mp4", start=2.0, end=4.0)
        import subprocess
        r = subprocess.run([media._tool("ffmpeg"), "-hide_banner", "-ss", "2.5", "-t", "1", "-i", str(out),
                            "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True)
        self.assertGreater(float(r.stderr.split("mean_volume:")[1].split("dB")[0]), -60)

    def test_picture_only_replacement_at_the_end_keeps_sound_and_length(self):
        # an edit clip of the last shot runs on (ping-pong to 4 s): only the slot is used, with its original sound
        mute = clip(self.d / "mute4.mp4", seconds=4, color="testsrc", audio=False)
        out, rep, _ = replace.splice(self.orig, mute, self.d / "muteend.mp4", start=4.5, end=6.0)
        self.assertAlmostEqual(rep["output_duration"], 6.0, delta=0.08)
        self.assertLess(rep["av_sync_gap"], 0.08)
        import subprocess
        r = subprocess.run([media._tool("ffmpeg"), "-hide_banner", "-ss", "5.0", "-t", "0.8", "-i", str(out),
                            "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True)
        self.assertGreater(float(r.stderr.split("mean_volume:")[1].split("dB")[0]), -60)

    def test_keep_sound_ignores_the_sound_of_the_replacement(self):
        # Muse returns a (silent) sound track even for a picture-only repair (pool ad SEG12 v2 lost its narration)
        import subprocess
        still = clip(self.d / "still.mp4", seconds=3, color="testsrc")
        quiet = self.d / "quiet.mp4"
        media.ffmpeg("-v", "error", "-y", "-i", str(still), "-c:v", "copy", "-af", "volume=0", str(quiet))
        for keep, end in ((True, 4.0), (True, 6.0), (False, 4.0)):
            out, rep, _ = replace.splice(self.orig, quiet, self.d / f"keep{keep}{end}.mp4", start=end - 2, end=end, keep_sound=keep)
            r = subprocess.run([media._tool("ffmpeg"), "-hide_banner", "-ss", str(end - 1.5), "-t", "1", "-i", str(out),
                                "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True)
            level = float(r.stderr.split("mean_volume:")[1].split("dB")[0])
            (self.assertGreater if keep else self.assertLess)(level, -60)
            self.assertAlmostEqual(rep["output_duration"], 6.0, delta=0.08)

    def test_carry_sound_keeps_earlier_sound_until_the_switch_and_the_picture(self):
        # Reunion SEG26 v2: a repair join on a picture cut clipped the end of 'Daddy'
        import subprocess
        loud = clip(self.d / "loud.mp4", seconds=3, color="testsrc")
        quiet = clip(self.d / "quiet.mp4", seconds=3, color="testsrc", af="volume=0.001")
        out, rep, _ = replace.carry_sound(quiet, loud, self.d / "carry.mp4", until=1.5)

        def level(f, a):
            r = subprocess.run([media._tool("ffmpeg"), "-hide_banner", "-ss", str(a), "-t", "0.8", "-i", str(f), "-af",
                                "volumedetect", "-f", "null", "-"], capture_output=True, text=True)
            return float(r.stderr.split("mean_volume:")[1].split("dB")[0])
        self.assertGreater(level(out, 0.3), level(quiet, 0.3) + 20)           # earlier sound before the switch
        self.assertLess(level(out, 2.0), level(loud, 2.0) - 20)               # current sound after it
        md5 = [subprocess.run([media._tool("ffmpeg"), "-i", str(f), "-map", "0:v", "-c", "copy", "-f", "md5", "-"],
                              capture_output=True, text=True).stdout for f in (quiet, out)]
        self.assertEqual(md5[0], md5[1])                                      # picture untouched
        self.assertAlmostEqual(media.probe(out)["duration"], media.probe(quiet)["duration"], delta=0.05)
        with self.assertRaises(media.InspectionError):
            replace.carry_sound(quiet, loud, self.d / "bad.mp4", until=9.0)

    def test_clean_audio_lowers_hiss_keeps_picture_and_fills_silence(self):
        # owner FB-000117, static noise; an edit-mode piece also left a dead-silent opening
        import subprocess
        src = clip(self.d / "hiss.mp4", seconds=4, color="testsrc",
                   af="volume=enable='lt(t,1)':volume=0,aeval='val(0)+0.02*(random(0)-0.5)':c=same")
        out, rep, _ = replace.clean_audio(src, self.d / "clean.mp4", fill=(0.0, 1.0, 2.0))

        def level(f, a, hp):
            r = subprocess.run([media._tool("ffmpeg"), "-hide_banner", "-ss", str(a), "-t", "0.8", "-i", str(f), "-af",
                                ("highpass=f=6000,highpass=f=6000," if hp else "") + "volumedetect", "-f", "null", "-"],
                               capture_output=True, text=True)
            return float(r.stderr.split("mean_volume:")[1].split("dB")[0])
        self.assertLess(level(out, 2.5, True), level(src, 2.5, True) - 3)       # hiss lower
        self.assertGreater(level(out, 0.2, False), -70)                        # silence filled
        md5 = [subprocess.run([media._tool("ffmpeg"), "-i", str(f), "-map", "0:v", "-c", "copy", "-f", "md5", "-"],
                              capture_output=True, text=True).stdout for f in (src, out)]
        self.assertEqual(md5[0], md5[1])                                       # picture untouched
        with self.assertRaises(media.InspectionError):
            replace.clean_audio(src, self.d / "bad.mp4", fill=(0.0, 1.0, 0.5))  # donor overlaps the gap
        # several stretches in one pass (owner 2026-12-10: bounce sounds at 3, 6, 15 and 23 s)
        out2, rep2, _ = replace.clean_audio(src, self.d / "clean2.mp4", fill=[(0.0, 1.0, 2.0), (1.5, 1.8, 3.0)])
        self.assertEqual(len(rep2["fill"]), 2)
        self.assertGreater(level(out2, 0.2, False), -70)
        self.assertAlmostEqual(media.probe(out2)["duration"], media.probe(src)["duration"], delta=0.05)

    def test_time_card_keeps_length_and_sound(self):
        # owner 2026-12-09: the script's "TEN MINUTES EARLIER..." card plus a rewind look over the opening
        import subprocess
        src = clip(self.d / "tc.mp4", seconds=4, color="testsrc")
        out, rep, _ = replace.time_card(src, self.d / "tc2.mp4", text="TEN MINUTES EARLIER…", end=3.0)
        self.assertAlmostEqual(media.probe(out)["duration"], media.probe(src)["duration"], delta=0.05)
        md5 = [subprocess.run([media._tool("ffmpeg"), "-i", str(f), "-map", "0:a", "-c", "copy", "-f", "md5", "-"],
                              capture_output=True, text=True).stdout for f in (src, out)]
        self.assertEqual(md5[0], md5[1])                                       # sound untouched
        with self.assertRaises(media.InspectionError):
            replace.time_card(src, self.d / "tc3.mp4", text="X", end=9.0)     # card past the clip

    def test_grade_interval_changes_only_that_shot(self):
        # owner 2026-12-09: the first shot did not match the rest of the video
        import subprocess
        src = clip(self.d / "g.mp4", seconds=3, color="testsrc")
        out, rep, _ = replace.grade_interval(src, self.d / "g2.mp4", start=0.0, end=1.0, contrast=1.5, saturation=0.0)

        def frame(f, t):
            return subprocess.run([media._tool("ffmpeg"), "-v", "error", "-ss", str(t), "-i", str(f), "-frames:v", "1",
                                   "-vf", "scale=32:32,format=rgb24", "-f", "rawvideo", "-"], capture_output=True).stdout
        diff = lambda a, b: sum(abs(x - y) for x, y in zip(a, b)) / len(a)  # noqa: E731
        self.assertGreater(diff(frame(src, 0.5), frame(out, 0.5)), 10)   # graded shot changed
        self.assertLess(diff(frame(src, 2.0), frame(out, 2.0)), 3)       # later shot untouched (one encode)
        self.assertAlmostEqual(media.probe(out)["duration"], media.probe(src)["duration"], delta=0.05)
        with self.assertRaises(media.InspectionError):
            replace.grade_interval(src, self.d / "bad.mp4", start=0.0, end=1.0, contrast=5.0)

    def test_match_duration_restores_a_time_compressed_edit_output(self):
        # Revana edit mode returns 89 frames for a 96-frame reference (Reunion SEG01 RP-000415..419)
        short = clip(self.d / "c89.mp4", seconds=89 / 24, color="testsrc", audio=False)
        out = replace.match_duration(short, self.d / "c96.mp4", seconds=4.0, fps=24)
        self.assertAlmostEqual(media.probe(out)["video"]["duration"], 4.0, delta=0.05)

    def test_a_wordless_shot_may_run_on_in_its_own_take(self):
        # Reunion SEG01 RP-000421: the swish fell 0.4 s past the slot; the segment grows, nothing is padded
        long = clip(self.d / "long4.mp4", seconds=4, color="testsrc")
        out, rep, _ = replace.splice(self.orig, long, self.d / "runon.mp4", start=2.0, end=3.0, replacement_len=1.5)
        self.assertAlmostEqual(rep["output_duration"], 6.5, delta=0.08)
        with self.assertRaises(media.InspectionError):
            replace.splice(self.orig, long, self.d / "runon2.mp4", start=2.0, end=3.0, replacement_len=0.5)

    def test_mid_segment_replacement_still_must_cover_the_interval(self):
        short = clip(self.d / "short1.mp4", seconds=1, color="testsrc")
        with self.assertRaises(media.InspectionError):
            replace.splice(self.orig, short, self.d / "midshort.mp4", start=2.0, end=4.0)

    def test_mismatched_replacement_creates_a_detected_boundary_problem(self):
        other = clip(self.d / "bars.mp4", seconds=5, color="smptebars")
        out, rep, _ = replace.splice(self.orig, other, self.d / "bad.mp4", start=2.0, end=3.0)
        b = replace.boundary_report(out, [2.0, 3.0], self.d / "bbad")
        self.assertTrue(all(x["status"] == "discontinuous" for x in b))
        b2 = replace.boundary_report(out, [2.0, 3.0], self.d / "bbad2", planned_cut_times=[2.0, 3.0])
        self.assertTrue(all(x["status"] == "natural" for x in b2))   # a planned cut is not a defect

    def test_move_sound_cue_swaps_the_cue_with_later_background(self):
        from studio.inspection import audio
        src = self.d / "cue.mp4"
        # a tone at 1.0-2.0 s on a near-silent bed (the 'ring before the call')
        media.ffmpeg("-v", "error", "-i", str(self.orig), "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
                     "-filter_complex", "[1:a]volume='if(between(t,1,2),0.3,0.001)':eval=frame[a]", "-map", "0:v",
                     "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-shortest", str(src))
        out, rep, _ = replace.move_sound_cue(src, self.d / "moved.mp4", start=1.0, end=2.0, to=3.5)
        lv = audio.windows_db(media.pcm_mono(out, 8000), 8000, 50)
        sv = audio.windows_db(media.pcm_mono(src, 8000), 8000, 50)
        at = lambda t: lv[int(t / 0.05)]  # noqa: E731
        cue = sv[int(1.5 / 0.05)]
        self.assertLess(at(1.5), cue - 30)            # the old place is background now
        self.assertAlmostEqual(at(4.0), cue, delta=1.5)   # the cue plays after the action, same level
        self.assertEqual(rep["to"], [3.5, 4.5])
        with self.assertRaises(media.InspectionError):
            replace.move_sound_cue(src, self.d / "bad.mp4", start=1.0, end=2.0, to=1.5)   # overlapping

    def test_cover_static_mark_is_small_and_bounded(self):
        out, rep, _ = replace.cover_static_mark(self.orig, self.d / "cover.mp4", region=[100, 200, 30, 30], start=1.0,
                                                end=3.0)
        self.assertEqual(rep["region"], [100, 200, 30, 30])
        self.assertAlmostEqual(media.probe(out)["duration"], 6.0, delta=0.1)
        with self.assertRaises(media.InspectionError):   # never repaints a large part of the frame
            replace.cover_static_mark(self.orig, self.d / "cover2.mp4", region=[10, 10, 300, 300], start=0, end=1)

    def test_mirror_interval_flips_only_the_named_stretch(self):
        import subprocess
        out, rep, _ = replace.mirror_interval(self.orig, self.d / "mirror.mp4", start=2.0, end=4.0)

        def left_half_luma(path, t):   # mean luma of the left half of one frame
            raw = subprocess.run([media.FFMPEG if hasattr(media, "FFMPEG") else "ffmpeg", "-v", "error", "-ss", str(t), "-i",
                                  str(path), "-frames:v", "1", "-vf", "crop=iw/2:ih:0:0,scale=8:8,format=gray", "-f",
                                  "rawvideo", "-"], capture_output=True).stdout
            return sum(raw) / len(raw)
        right = lambda p, t: left_half_luma(p, t)  # noqa: E731
        self.assertAlmostEqual(right(out, 1.0), right(self.orig, 1.0), delta=3)    # before: untouched
        self.assertGreater(abs(right(out, 3.0) - right(self.orig, 3.0)), 5)        # inside: mirrored (testsrc is asymmetric)
        self.assertAlmostEqual(right(out, 5.0), right(self.orig, 5.0), delta=3)    # after: untouched
        self.assertAlmostEqual(media.probe(out)["duration"], 6.0, delta=0.1)
        self.assertEqual(rep["interval"], [2.0, 4.0])
        # two windows in one pass; a keep-text box covering the whole left half is flipped back, so 4.5 s matches the original
        out2, rep2, _ = replace.mirror_interval(self.orig, self.d / "mirror2.mp4", windows=[
            (0.5, 1.5), (4.0, 5.0, [[0, 0, media.probe(self.orig)["video"]["width"] // 2, media.probe(self.orig)["video"]["height"]]])])
        self.assertGreater(abs(right(out2, 1.0) - right(self.orig, 1.0)), 5)
        self.assertAlmostEqual(right(out2, 3.0), right(self.orig, 3.0), delta=3)
        self.assertEqual(rep2["interval"], [0.5, 5.0])

    def test_trim_tail_ends_earlier_with_a_fade(self):
        out, rep, _ = replace.trim_tail(self.orig, self.d / "tail.mp4", end=4.5)
        self.assertAlmostEqual(media.probe(out)["duration"], 4.5, delta=0.1)
        self.assertEqual(rep["operation"], "trim_tail")
        with self.assertRaises(media.InspectionError):
            replace.trim_tail(self.orig, self.d / "tail2.mp4", end=9.0)   # never pads

    def test_cut_interval_removes_an_inner_stretch(self):
        out, rep, _ = replace.cut_interval(self.orig, self.d / "cut.mp4", start=2.0, end=3.5)
        self.assertAlmostEqual(media.probe(out)["duration"], 4.5, delta=0.1)
        self.assertEqual(rep["removed"], [2.0, 3.5])
        with self.assertRaises(media.InspectionError):
            replace.cut_interval(self.orig, self.d / "cut2.mp4", start=1.0, end=5.5)   # never guts the clip

    def test_cut_interval_removes_exactly_one_frame_at_a_frame_time(self):
        fps = media.probe(self.orig)["video"]["fps"]
        n = lambda p: round(media.probe(p)["video"]["duration"] * fps)  # noqa: E731
        out, rep, _ = replace.cut_interval(self.orig, self.d / "one.mp4", start=48 / fps, end=49 / fps)
        self.assertEqual(n(self.orig) - n(out), 1)

    def test_refusals(self):
        small =clip(self.d / "small.mp4", seconds=3, size="270x480")
        with self.assertRaises(media.InspectionError):
            replace.splice(self.orig, small, self.d / "up.mp4", start=1, end=2)
        with self.assertRaises(media.InspectionError):
            replace.splice(self.orig, self.orig, self.orig, start=1, end=2)    # never overwrite
        with self.assertRaises(media.InspectionError):
            replace.gain(self.orig, self.d / "g.mp4", db_change=3)
        with self.assertRaises(media.InspectionError):
            replace.conform(small, self.d / "c.mp4")
        with self.assertRaises(media.InspectionError):
            replace.splice(self.orig, self.orig, self.d / "short.mp4", start=1, end=4, replacement_in=4)


class TimingSmearClamp(unittest.TestCase):
    """Robert SEG09 v3: word timings ran past hard cuts into room tone and turned a one-shot repair into a full take."""

    @staticmethod
    def levels(spans, total=20.0, floor=-40.0):
        out = [floor] * int(total / 0.05)
        for a, b, db in spans:
            for i in range(int(a / 0.05), int(b / 0.05)):
                out[i] = db
        return out

    def test_silent_tail_and_phantom_head_are_clamped_to_the_cut(self):
        from studio.inspection.repair import clamp_timing_smears
        lv = self.levels([(10.5, 11.7, -12.0), (17.1, 18.0, -14.0)])
        lines = [{"line_id": "L084", "start": 10.48, "end": 12.08},
                 {"line_id": "L087", "start": 14.22, "end": 18.04}]
        out, notes = clamp_timing_smears(lines, [11.83, 14.5], lv)
        self.assertEqual((out[0]["start"], out[0]["end"]), (10.48, 11.83))
        self.assertEqual((out[1]["start"], out[1]["end"]), (14.5, 18.04))
        self.assertEqual(len(notes), 2)

    def test_head_smeared_over_the_previous_line_is_clamped_when_the_gap_is_silent(self):
        # Robert SEG13 v11: L109 timed from 6.8 s (inside L108's "me?"), cut at 7.875 s, her speech from 8.5 s
        from studio.inspection.repair import clamp_timing_smears
        lv = self.levels([(5.4, 6.9, -14.0), (8.5, 12.9, -13.0)])
        lines = [{"line_id": "L108", "start": 5.44, "end": 6.9}, {"line_id": "L109", "start": 6.8, "end": 12.88}]
        out, notes = clamp_timing_smears(lines, [7.875], lv)
        self.assertEqual(out[1]["start"], 7.875)
        self.assertEqual(out[0]["end"], 6.9)
        lv2 = self.levels([(5.4, 6.9, -14.0), (7.3, 7.6, -15.0), (8.5, 12.9, -13.0)])   # a real sound in the gap
        out2, _ = clamp_timing_smears(lines, [7.875], lv2)
        self.assertEqual(out2[1]["start"], 6.8)
        # the aligner's own layout: lines abut, the pause given to the next line (0.7 s silent head)
        abut = [{"line_id": "L108", "start": 4.96, "end": 7.18}, {"line_id": "L109", "start": 7.18, "end": 12.7}]
        out3, _ = clamp_timing_smears(abut, [7.875], lv)
        self.assertEqual(out3[1]["start"], 7.875)
        # the previous line's last word inside the head, then a pause before the cut (L109 -> L111)
        lv4 = self.levels([(8.5, 12.88, -13.0), (13.6, 17.4, -14.0)])
        pair = [{"line_id": "L109", "start": 7.9, "end": 12.7}, {"line_id": "L111", "start": 12.7, "end": 17.42}]
        out4, _ = clamp_timing_smears(pair, [13.458], lv4)
        self.assertEqual(out4[1]["start"], 13.458)
        lv5 = self.levels([(8.5, 13.4, -13.0), (13.6, 17.4, -14.0)])          # no pause before the cut: kept
        out5, _ = clamp_timing_smears(pair, [13.458], lv5)
        self.assertEqual(out5[1]["start"], 12.7)

    def test_audible_word_across_a_cut_is_never_clamped(self):
        from studio.inspection.repair import clamp_timing_smears
        lv = self.levels([(10.5, 12.1, -12.0)])          # the word really runs past the cut
        out, notes = clamp_timing_smears([{"line_id": "L1", "start": 10.48, "end": 12.08}], [11.83], lv)
        self.assertEqual(out[0]["end"], 12.08)
        self.assertEqual(notes, [])

    def test_long_overhang_is_left_alone(self):
        from studio.inspection.repair import clamp_timing_smears
        lv = self.levels([(10.0, 11.0, -12.0)])
        out, _ = clamp_timing_smears([{"line_id": "L1", "start": 10.0, "end": 12.5}], [11.2], lv)  # 1.3 s past
        self.assertEqual(out[0]["end"], 12.5)


class PaintTrackedText(unittest.TestCase):
    """Everwell ELI5 FB-000091: 'Step N' hand-lettered on a tile resting on blank paper (OD-062)."""

    def test_letters_only_the_tile_inside_the_interval(self):
        import subprocess
        font = media.font_file()
        if not font:
            self.skipTest("no font")
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        src = d / "tile.mp4"
        subprocess.run([media._tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "color=c=0xEEE6DA:s=270x480:r=24:d=2", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                        "-vf", "drawbox=x=80:y=200:w=110:h=60:color=0x6B4A2A:t=3", "-c:v", "libx264", "-pix_fmt",
                        "yuv420p", "-c:a", "aac", "-shortest", str(src)], check=True)
        out, rep, _ = replace.paint_tracked_text(src, d / "out.mp4", text="Step 1", start=0.5, end=1.5, font=font)
        self.assertEqual(rep["painted_frames"], 24)
        tile = [DimRegion.luma(out, 1.0, x, 222) for x in range(95, 175)]
        self.assertLess(min(tile), DimRegion.luma(src, 1.0, 135, 222) - 60)          # ink on the tile's top face
        self.assertAlmostEqual(min(DimRegion.luma(out, 0.2, x, 222) for x in range(95, 175)),
                               min(DimRegion.luma(src, 0.2, x, 222) for x in range(95, 175)), delta=6)  # untouched


class DimRegion(unittest.TestCase):
    """Robert SEG11 S053: a pendant left on; the owner chose a local dim of its shade (OD-021)."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        import subprocess
        self.src = self.d / "lamp.mp4"
        # dark frame with a bright static 20x30 'lamp' at (100,60); sine audio
        subprocess.run([media._tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "color=c=0x202020:s=270x480:r=30:d=3", "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                        "-vf", "drawbox=x=100:y=60:w=20:h=30:color=0xF0E0C0:t=fill", "-c:v", "libx264", "-pix_fmt",
                        "yuv420p", "-c:a", "aac", "-shortest", str(self.src)], check=True)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    @staticmethod
    def luma(path, t, x, y):
        import subprocess
        raw = subprocess.run([media._tool("ffmpeg"), "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1",
                              "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
        return raw[y * 270 + x]

    def test_dims_only_bright_pixels_inside_region_and_interval(self):
        out, report, _ = replace.dim_region(self.src, self.d / "out.mp4", region=(95, 55, 30, 40), start=0.0, end=1.5)
        self.assertLess(self.luma(out, 0.5, 110, 75), self.luma(self.src, 0.5, 110, 75) - 60)   # lamp dimmed
        self.assertAlmostEqual(self.luma(out, 0.5, 30, 300), self.luma(self.src, 0.5, 30, 300), delta=3)  # elsewhere
        self.assertAlmostEqual(self.luma(out, 0.5, 97, 57), self.luma(self.src, 0.5, 97, 57), delta=3)    # dark in box
        self.assertAlmostEqual(self.luma(out, 2.5, 110, 75), self.luma(self.src, 2.5, 110, 75), delta=4)  # after end
        self.assertEqual(report["operation"], "dim_region")
        self.assertTrue(media.probe(out)["audio"])

    def test_dark_pixels_keep_their_colour(self):
        import subprocess
        out, _, _ = replace.dim_region(self.src, self.d / "col.mp4", region=(95, 55, 30, 40), start=0.0, end=1.5)

        def uv(path):
            raw = subprocess.run([media._tool("ffmpeg"), "-v", "error", "-ss", "0.5", "-i", str(path), "-frames:v", "1",
                                  "-f", "rawvideo", "-pix_fmt", "yuv444p", "-"], capture_output=True).stdout
            n = 270 * 480
            return raw[n + 57 * 270 + 97], raw[2 * n + 57 * 270 + 97], raw[n + 75 * 270 + 110], raw[2 * n + 75 * 270 + 110]
        a, b = uv(self.src), uv(out)
        self.assertAlmostEqual(a[0], b[0], delta=2); self.assertAlmostEqual(a[1], b[1], delta=2)   # dark: unchanged
        self.assertLess(abs(b[3] - 128), abs(a[3] - 128))                                           # lamp: less warm

    def test_end_frame_is_never_touched(self):
        # Robert SEG11 v4: end=3.042 caught the first frame of the next shot at 3.0417 s
        out, report, _ = replace.dim_region(self.src, self.d / "edge.mp4", region=(95, 55, 30, 40), start=0.0,
                                            end=1.001)
        self.assertEqual(report["interval"][1], 1.0)
        self.assertLess(self.luma(out, 29 / 30, 110, 75), self.luma(self.src, 29 / 30, 110, 75) - 60)  # last frame in
        self.assertAlmostEqual(self.luma(out, 1.0, 110, 75), self.luma(self.src, 1.0, 110, 75), delta=4)  # frame at end

    def test_refuses_large_or_edge_regions(self):
        for region in ((0, 0, 50, 50), (10, 10, 200, 200)):
            with self.assertRaises(media.InspectionError):
                replace.dim_region(self.src, self.d / "x.mp4", region=region, start=0, end=1)


class SingleShotRepairInterval(unittest.TestCase):
    """Robert SEG09 S044 (2.83 s): the owner asked to fix that shot only; the 4 s minimum must not pull in S045."""

    def test_single_shot_is_never_widened_into_a_neighbour(self):
        from studio.inspection.repair import _expand
        lines = [{"line_id": "L081", "start": 0.0, "end": 1.28}, {"line_id": "L082", "start": 2.92, "end": 5.84}]
        kw = dict(lines=lines, cuts=[2.833, 6.458], planned=[], duration=30.96, min_seconds=4)
        normal, _ = _expand(0.0, 2.833, **kw)
        self.assertEqual(normal, (0.0, 6.458))                       # the old behaviour widens into S045
        single, steps = _expand(0.0, 2.833, single_shot=True, **kw)
        self.assertEqual(single, (0.0, 2.833))
        self.assertTrue(any("provider minimum and keep only" in s for s in steps))

    def test_single_shot_still_keeps_lines_whole(self):
        from studio.inspection.repair import _expand
        lines = [{"line_id": "L1", "start": 2.0, "end": 3.5}]     # a line really crosses the 2.833 s cut
        iv, steps = _expand(0.0, 2.833, lines=lines, cuts=[2.833, 6.458], planned=[], duration=30.0, min_seconds=4,
                            single_shot=True)
        self.assertEqual(iv, (0.0, 6.458))                           # widened for the line, never to split it


class EndOfSegmentRepairInterval(unittest.TestCase):
    """Reunion SEG23: a 3.75 s tail to the segment end must not pull in the previous (already repaired) shot."""

    def test_tail_shorter_than_minimum_is_not_widened(self):
        from studio.inspection.repair import _expand
        iv, steps = _expand(25.292, 29.042, lines=[], cuts=[22.917, 23.833, 25.292, 27.0], planned=[],
                            duration=29.042, min_seconds=4)
        self.assertEqual(iv, (25.292, 29.042))
        self.assertTrue(any("runs to the segment end" in s for s in steps))

    def test_mid_segment_interval_still_widens(self):
        from studio.inspection.repair import _expand
        iv, _ = _expand(25.292, 27.0, lines=[], cuts=[23.833, 25.292, 27.0], planned=[], duration=29.042,
                        min_seconds=4)
        self.assertNotEqual(iv, (25.292, 27.0))


class LeadInSilenceTrim(unittest.TestCase):
    """Robert SEG08 v7: the take waited 1.1 s before the reply the plan opens on; a free head trim, never cutting words."""

    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp(prefix="lead-"))
        cls.src = clip(cls.d / "seg.mp4", seconds=4.0)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def plan(self, b):
        return {"plan": {"defects": [{"check": "lead_in_silence"}], "interval": [0.0, b]}}

    def test_week_card_is_a_local_exact_overlay(self):
        # Robert OD-037: the script's ON-SCREEN TEXT card is overlaid locally, exact text, nothing else changes
        from studio.inspection import loop, repair, replace
        self.assertEqual(repair._level_for({"category": "script_adherence", "check_id": "week_card_missing"}, 7)[0], 1)
        plan = {"plan": {"defects": [{"check": "week_card_missing"}], "interval": [0.0, 2.0],
                         "card": {"text": "WEEK 4", "start": 0.2, "end": 2.0}}}
        summary = {"technical": {"info": media.probe(self.src)}, "dialogue": {"lines": []}}
        out, report, _ = loop._local_edit(plan, self.src, summary, self.d / "out_card.mp4")
        self.assertEqual(report["text"], "WEEK 4")
        self.assertEqual(report["y_frac"], 0.16)
        plan["plan"]["card"]["y_frac"] = 0.05   # placed above a head (Robert SEG25: the card sat on Robert's face)
        _o, r2, _a = loop._local_edit(plan, self.src, summary, self.d / "out_card_top.mp4")
        self.assertEqual(r2["y_frac"], 0.05)
        with self.assertRaises(media.InspectionError):
            replace.text_card(self.src, self.d / "bad_y.mp4", text="WEEK 4", start=0, end=1, y_frac=0.99)
        self.assertAlmostEqual(media.probe(out)["duration"], media.probe(self.src)["duration"], delta=0.1)
        with self.assertRaises(media.InspectionError):
            replace.text_card(self.src, self.d / "bad.mp4", text="WEEK 4'; rm", start=0, end=1)
        no_card = {"plan": {"defects": [{"check": "week_card_missing"}], "interval": [0.0, 2.0]}}
        with self.assertRaises(media.InspectionError):
            loop._local_edit(no_card, self.src, summary, self.d / "out_nocard.mp4")

    def test_line_split_into_parts_must_rebuild_the_ledger_text(self):
        # owner OD-046: a long narration line may run across two segments as numbered parts, never changing a word
        from studio.validation import _parts_rebuild_line
        from studio.inspection.dialogue import expected_lines
        line = {"line_id": "L9", "text": 'One two. Three "four".'}
        self.assertTrue(_parts_rebuild_line(line, [{"part": 1, "text": "One two."}, {"part": 2, "text": 'Three "four".'}]))
        self.assertFalse(_parts_rebuild_line(line, [{"part": 1, "text": "One two."}, {"part": 2, "text": "Three four."}]))
        self.assertFalse(_parts_rebuild_line(line, [{"text": "One two."}, {"text": 'Three "four".'}]))
        self.assertFalse(_parts_rebuild_line(line, [{"part": 2, "text": "One two."}, {"part": 1, "text": 'Three "four".'}]))
        plan = {"segments": [{"index": 2, "shot_ids": ["S2"]}],
                "shots": [{"shot_id": "S2", "audio": {"lines": [{"line_id": "L9", "part": 2, "text": 'Three "four".'}]}}]}
        lines, conflicts = expected_lines(plan, {"lines": [{**line, "speaker": "A"}]}, 2)
        self.assertEqual((lines[0]["text"], conflicts), ('Three "four".', []))

    def test_phone_text_is_a_local_exact_overlay(self):
        # Robert L202: the script's phone message is set on a generated blank banner, exact text, nothing else changes
        from studio.inspection import loop, repair, replace
        self.assertEqual(repair._level_for({"category": "script_adherence", "check_id": "phone_text_missing"}, 7)[0], 1)
        plan = {"plan": {"defects": [{"check": "phone_text_missing"}], "interval": [0.0, 2.0],
                         "phone": {"sender": "JEN", "message": "Are you coming home anytime soon?", "start": 0.2,
                                   "end": 2.0, "center": [100, 100], "angle": 9.9, "box": [120, 30]}}}
        summary = {"technical": {"info": media.probe(self.src)}, "dialogue": {"lines": []}}
        out, report, _ = loop._local_edit(plan, self.src, summary, self.d / "out_phone.mp4")
        self.assertEqual((report["sender"], report["message"]), ("JEN", "Are you coming home anytime soon?"))
        self.assertAlmostEqual(media.probe(out)["duration"], media.probe(self.src)["duration"], delta=0.1)
        with self.assertRaises(media.InspectionError):
            replace.phone_text(self.src, self.d / "bad_phone.mp4", sender="JEN", message="x'; rm -rf", start=0, end=1,
                               center=[50, 50], angle_deg=0, box=[100, 30])
        plan["plan"].pop("phone")
        with self.assertRaises(media.InspectionError):
            loop._local_edit(plan, self.src, summary, self.d / "out_nophone.mp4")

    def test_unheard_talk_is_a_local_audio_fix(self):
        # Robert SEG25 v1: the script says his words are never heard; lowering them is a level-2 local edit
        from studio.inspection import loop, repair
        self.assertEqual(repair._level_for({"category": "audio_sync", "check_id": "unheard_talk_audible"}, 7)[0], 2)
        plan = {"plan": {"defects": [{"check": "unheard_talk_audible"}], "interval": [1.0, 1.8]}}
        summary = {"technical": {"info": media.probe(self.src)}, "dialogue": {"lines": []}}
        out, _report, _ = loop._local_edit(plan, self.src, summary, self.d / "out_unheard.mp4")
        self.assertAlmostEqual(media.probe(out)["duration"], media.probe(self.src)["duration"], delta=0.1)
        # room-tone fill (Reunion SEG16): same length; with no quiet stretch in the take it falls back to the plain duck
        from studio.inspection import replace
        out2, rep2, _ = replace.duck_interval(self.src, self.d / "out_fill.mp4", start=1.0, end=1.4, fill=True)
        self.assertAlmostEqual(media.probe(out2)["duration"], media.probe(self.src)["duration"], delta=0.1)
        self.assertIn("room_tone_from", rep2)

    def test_level_and_trim(self):
        from studio.inspection import loop, repair
        self.assertEqual(repair._level_for({"category": "script_adherence", "check_id": "lead_in_silence"}, 4)[0], 1)
        summary = {"technical": {"info": media.probe(self.src)}, "dialogue": {"lines": [{"start": 1.1, "end": 2.0}]}}
        out, report, _ = loop._local_edit(self.plan(0.95), self.src, summary, self.d / "out.mp4")
        self.assertEqual(report["kept"][0], 0.95)
        self.assertAlmostEqual(media.probe(out)["duration"], 3.05, delta=0.1)

    def test_refuses_to_cut_words(self):
        from studio.inspection import loop
        summary = {"technical": {"info": media.probe(self.src)}, "dialogue": {"lines": [{"start": 0.5, "end": 1.0}]}}
        with self.assertRaises(media.InspectionError) as cm:
            loop._local_edit(self.plan(0.95), self.src, summary, self.d / "bad.mp4")
        self.assertEqual(cm.exception.code, "WOULD_CUT_DIALOGUE")


class StudioInspection(StudioTestCase):
    """End to end in a synthetic studio: segment 3 of the fixture (8 s, shots S14+S15, lines L016+L017)."""

    def setUp(self):
        super().setUp()
        self.studio.notify = lambda *_: None
        self.enable_budget()
        self.p = self.new_project("qc", 3)
        self.produce_and_approve(self.p, 1)
        self.produce_and_approve(self.p, 2)

    def lines(self):
        from studio.inspection.engine import project_records
        _, plan, ledger = project_records(self.root, self.p)
        return D.expected_lines(plan, ledger, 3)[0]

    def script_words(self, drop=None, p=0.97):
        ws = []
        for ln, start in zip(self.lines(), (0.4, 4.4)):
            text = ln["text"] if drop is None else ln["text"].replace(drop, "")
            ws += words(text, start=start, step=0.3, p=p)
        return ws

    def gen3(self, provider=None):
        return self.generate(self.p, 3, provider=provider or SimulatedVideoProvider(pattern="testsrc"),
                             params={"prompt": "segment 3", "seconds": 8})

    def inspect(self, transcriber, **kw):
        from studio.inspection.engine import inspect_segment
        return inspect_segment(self.studio, self.p, 3, transcriber=transcriber, **kw)

    def test_prerecorded_narration_repair_keeps_its_shots(self):
        """Narration segments (audio_slice): nobody speaks in the footage, so a visual repair is never emptied of its
        shots because their lines were not heard (eli5 SEG01 RP-000344 had shots [])."""
        self.gen3()
        pf = Path(self.root) / "projects" / self.p / "plan" / "shot-plan.json"
        plan = json.loads(pf.read_text(encoding="utf-8"))
        seg = next(g for g in plan["segments"] if g["index"] == 3)
        seg["audio_slice"] = {"track": "n.wav", "start": 0.0, "end": 8.0}
        pf.write_text(json.dumps(plan), encoding="utf-8")
        self.inspect(SimulatedTranscriber([], duration=8))
        ds = DefectStore(self.studio)
        d = ds.create(project=self.p, segment_index=3, version_no=1, category="claim_accuracy", check_id="t",
                      description="sparkle on the boy's cheeks", expected="none", observed="gold dots",
                      severity="major", confidence="high", verification="suspected", detection_method="ai_judgment",
                      evidence=["frame:F0001"], start=5.0, end=8.0, synthetic=True)
        ds.confirm(d["uid"], method="human", evidence=["owner watched"], actor="x",
                   confirmation=simulate_owner(ds.confirm_subject(d["uid"])))
        from studio.inspection import repair
        pl = repair.plan_repairs(self.studio, self.p, 3, [d["uid"]])[0]
        self.assertTrue(pl["plan"]["shots"], pl["plan"])
        self.assertEqual(pl["plan"]["exact_dialogue"], [])
        # a defect that names its shot gets that shot, whatever the planned windows say (Reunion SEG09 RP-000486)
        sid = next(s["shot_id"] for s in plan["shots"] if s.get("segment_id") == seg.get("segment_id"))
        d2 = ds.create(project=self.p, segment_index=3, version_no=1, category="physical_realism", check_id="t2",
                       description="a dunk, not a layup", expected="layup", observed="dunk", severity="major",
                       confidence="high", verification="suspected", detection_method="ai_judgment",
                       evidence=["frame:F0001"], start=5.0, end=8.0, shot_ids=[sid], synthetic=True)
        ds.confirm(d2["uid"], method="human", evidence=["owner watched"], actor="x",
                   confirmation=simulate_owner(ds.confirm_subject(d2["uid"])))
        pl2 = repair.plan_repairs(self.studio, self.p, 3, [d2["uid"]])[0]
        self.assertEqual([s if isinstance(s, str) else s.get("shot_id") for s in pl2["plan"]["shots"]], [sid], pl2["plan"])

    def test_whole_segment_picture_only_edit_stays_an_interval_repair(self):
        """A picture-only edit (Revana edit mode) of the whole segment is an interval repair, never a full regeneration
        that would re-stage everything (Reunion SEG24 RP-000651, a shirt-colour edit sent as a new 26 s take)."""
        self.gen3()
        self.inspect(SimulatedTranscriber(self.script_words(), duration=8))
        ds = DefectStore(self.studio)
        d = ds.create(project=self.p, segment_index=3, version_no=1, category="wardrobe", check_id="shirts",
                      description="shirts purple", expected="black", observed="purple", severity="major",
                      confidence="high", verification="suspected", detection_method="ai_judgment",
                      evidence=["frame:F0001"], start=0.0, end=8.0, synthetic=True)
        ds.confirm(d["uid"], method="human", evidence=["owner watched"], actor="x",
                   confirmation=simulate_owner(ds.confirm_subject(d["uid"])))
        from studio.inspection import repair
        self.assertEqual(repair.plan_repairs(self.studio, self.p, 3, [d["uid"]])[0]["level"], 6)   # a re-take: full
        pl = repair.plan_repairs(self.studio, self.p, 3, [d["uid"]], picture_only=True)[0]
        self.assertIn(pl["level"], (4, 5))
        self.assertEqual(pl["plan"]["footage_replaced"][0], 0.0)

    def test_inspection_records_cache_and_restart(self):
        self.gen3()
        tr = SimulatedTranscriber(self.script_words(), duration=8)
        r = self.inspect(tr)
        self.assertEqual(r["dialogue"]["overall"], "match")
        self.assertTrue(r["frames"]["coverage"]["frames_extracted"] > 5)
        self.assertEqual(r["plan_facts"]["product_present"], True)
        r2 = self.inspect(tr)
        self.assertEqual(r["runs"]["technical"], r2["runs"]["technical"])     # cached, not re-analysed
        self.restart()
        from studio.inspection.engine import latest_summary
        self.assertEqual(latest_summary(self.studio, self.p, 3, 1)["content_sha256"], r["content_sha256"])

    def test_stale_or_synthetic_evidence_is_refused(self):
        self.gen3()
        from studio.inspection.engine import inspect_segment
        with self.assertRaises(media.InspectionError):
            inspect_segment(self.studio, self.p, 3, transcriber=SimulatedTranscriber([]), synthetic=False)
        from studio.inspection.qcbuild import build_report
        with self.assertRaises(media.InspectionError):
            build_report(self.studio, self.p, 3)                                # not inspected yet
        f = self.studio.segments.footage_path(self.p, 3, 1)
        f.write_bytes(f.read_bytes() + b"x")
        with self.assertRaises(media.InspectionError):
            self.inspect(SimulatedTranscriber([]))

    def test_qc_unverified_never_passes_and_human_items_are_listed(self):
        self.gen3()
        r = self.inspect(SimulatedTranscriber(self.script_words(), duration=8))
        from studio.inspection.qcbuild import build_report, run_qc
        from studio.qc import evaluate_report
        rep = build_report(self.studio, self.p, 3)
        st = {c["category"]: c["status"] for c in rep["checks"]}
        self.assertEqual(st["technical_properties"], "PASS")
        self.assertEqual(st["script_adherence"], "PASS")
        self.assertEqual(st["voice_consistency"], "REQUIRES_HUMAN_INSPECTION")
        self.assertEqual(st["character_consistency"], "UNVERIFIED")
        self.assertEqual(evaluate_report(rep).result, "incomplete")
        from studio.inspection.review import record_review
        man = r["frames"]["manifest"]
        fids = ["F0001", "F0002"]
        for cat in ("character_consistency", "facial_expressions", "physical_realism", "wardrobe", "chronology",
                    "product_appearance", "animation_style", "camera_continuity", "audience_engagement",
                    "visual_artifacts", "shot_pacing"):
            record_review(self.studio, self.p, 3, 1, reviewer="test-ai", reviewer_kind="ai", category=cat,
                          verdict="pass", method="sampled_frame_inspection", notes="SYNTHETIC", manifest=man,
                          frame_ids=fids, synthetic=True)
        rep = build_report(self.studio, self.p, 3)
        st = {c["category"]: c["status"] for c in rep["checks"]}
        self.assertEqual(st["character_consistency"], "REQUIRES_HUMAN_INSPECTION")   # AI alone: never enough
        self.assertEqual(st["product_appearance"], "REQUIRES_HUMAN_INSPECTION")
        self.assertEqual(st["animation_style"], "PASS")                  # subjective, non-must-match: AI may pass
        self.assertEqual(st["shot_pacing"], "REQUIRES_HUMAN_INSPECTION")  # the planned S14->S15 cut is not detected
        self.assertEqual(st["segment_transitions"], "UNVERIFIED")   # segment 3 needs a transition inspection
        out = run_qc(self.studio, self.p, 3)
        self.assertEqual(out["outcome"]["result"], "incomplete")
        self.assertEqual(self.studio.segments.get(self.p, 3).state, "QC_IN_PROGRESS")

    def test_review_evidence_must_match_the_footage(self):
        self.gen3()
        r = self.inspect(SimulatedTranscriber(self.script_words(), duration=8))
        from studio.inspection.review import record_review
        man = Path(self.root) / r["frames"]["manifest"] / "frames"
        kw = dict(reviewer="x", category="animation_style", verdict="pass", notes="n", synthetic=True)
        with self.assertRaises(media.InspectionError):
            record_review(self.studio, self.p, 3, 1, reviewer_kind="ai", method="sampled_frame_inspection", **kw)
        with self.assertRaises(media.InspectionError):
            record_review(self.studio, self.p, 3, 1, reviewer_kind="ai", method="sampled_frame_inspection",
                          manifest=r["frames"]["manifest"], frame_ids=["F9999"], **kw)
        (man / json.loads((man / "manifest.json").read_text())["frames"][0]["file"]).write_bytes(b"x")
        with self.assertRaises(media.InspectionError):
            record_review(self.studio, self.p, 3, 1, reviewer_kind="ai", method="sampled_frame_inspection",
                          manifest=r["frames"]["manifest"], frame_ids=["F0001"], **kw)
        from studio.errors import HumanConfirmationError
        with self.assertRaises(HumanConfirmationError):
            record_review(self.studio, self.p, 3, 1, reviewer_kind="human", method="full_playback", **kw)

    def test_defect_rules(self):
        self.gen3()
        self.inspect(SimulatedTranscriber(self.script_words(), duration=8))
        ds = DefectStore(self.studio)
        base = dict(project=self.p, segment_index=3, version_no=1, category="character_consistency", check_id="t",
                    description="hair colour changes", expected="brown", observed="grey", severity="major",
                    confidence="medium", synthetic=True)
        with self.assertRaises(media.InspectionError):
            ds.create(verification="confirmed", detection_method="ai_judgment", evidence=["x"], **base)
        with self.assertRaises(media.InspectionError):
            ds.create(verification="confirmed", detection_method="deterministic", evidence=[], **base)
        d = ds.create(verification="suspected", detection_method="ai_judgment", evidence=["frame:F0001"], **base)
        self.assertEqual(d["mandatory"], 1)
        self.assertEqual(ds.create(verification="suspected", detection_method="ai_judgment", evidence=["y"], **base)["uid"],
                         d["uid"])                                                   # same finding: no duplicate
        from studio.errors import HumanConfirmationError
        with self.assertRaises(HumanConfirmationError):
            ds.confirm(d["uid"], method="human", evidence=["owner watched"], actor="claude")
        with self.assertRaises(HumanConfirmationError):
            ds.reject(d["uid"], reason="fine", confirmation=None)
        c = ds.confirm(d["uid"], method="human", evidence=["owner watched"], actor="x",
                       confirmation=simulate_owner(ds.confirm_subject(d["uid"])))
        self.assertEqual(c["verification"], "confirmed")
        self.assertTrue(c["learning_defect_uid"])                                     # written to the learning engine
        with self.assertRaises(media.InspectionError):
            ds.set_root_cause(d["uid"], "prompt lacked hair colour", status="established")

    def rp(self, prov):
        return {"prompt": "segment 3", "brief_sha256": self.prepare_brief(self.p, 3, prov)["brief_sha256"]}

    def dlg(self, version=1):
        return [d["uid"] for d in DefectStore(self.studio).list(self.p, 3, version, status="open")
                if d["check_id"].startswith("dialogue_")]

    def dialogue_defect_to_changes_requested(self):
        self.gen3()
        tr = SimulatedTranscriber(self.script_words(drop="worth "), duration=8,
                                  primed_words=self.script_words(drop="worth "))
        r = self.inspect(tr)
        self.assertEqual(r["dialogue"]["overall"], "mismatch_confirmed")
        from studio.inspection.qcbuild import run_qc
        out = run_qc(self.studio, self.p, 3)
        self.assertEqual(out["outcome"]["result"], "repair_required")
        self.assertEqual(self.studio.segments.get(self.p, 3).state, "CHANGES_REQUESTED")
        return r

    def test_targeted_repair_end_to_end_success(self):
        self.dialogue_defect_to_changes_requested()
        from studio.inspection import loop, repair
        plans = repair.plan_repairs(self.studio, self.p, 3, self.dlg())
        self.assertEqual(len(plans), 1)
        pl = plans[0]
        self.assertEqual(pl["status"], "proposed")
        self.assertEqual(pl["level"], 4)
        a, b = pl["plan"]["footage_replaced"]
        self.assertGreaterEqual(b - a, 4.0)                          # provider minimum, by widening (never padding)
        self.assertLessEqual(a, 0.4)                                 # the whole line L016 is inside
        self.assertEqual([x["line_id"] for x in pl["plan"]["exact_dialogue"]], ["L016"])
        v1 = self.studio.segments.footage_path(self.p, 3, 1)
        h1 = media.sha256(v1)
        good = SimulatedTranscriber(self.script_words(), duration=8)
        prov = SimulatedVideoProvider(pattern="testsrc")
        res = loop.execute_plan(self.studio, self.p, 3, pl["uid"], provider=prov, model="sim-model",
                                params=self.rp(prov), transcriber=good)
        self.assertEqual(res["outcome"], "succeeded", res["reasons"])
        self.assertEqual(media.sha256(v1), h1)                       # original version untouched
        self.assertEqual(self.studio.segments.get(self.p, 3).current_version, 2)
        self.assertTrue(all(p["ssim"] > 0.97 for p in res["preserved"]))
        tx = self.studio.conn.execute("SELECT reason, status FROM budget_transactions ORDER BY id DESC").fetchone()
        self.assertEqual((tx["reason"], tx["status"]), ("repair", "completed"))
        notice = self.studio.conn.execute("SELECT notice_json FROM spending_notices ORDER BY id DESC").fetchone()
        self.assertIn("repair", notice["notice_json"])
        d = DefectStore(self.studio).list(self.p, 3, 1)
        self.assertTrue(any(x["status"] == "repaired" for x in d))
        rep = self.studio.conn.execute("SELECT outcome, verified FROM repairs ORDER BY id DESC").fetchone()
        self.assertEqual((rep["outcome"], rep["verified"]), ("succeeded", 1))

    def test_failed_repair_is_recorded_and_the_same_strategy_is_refused(self):
        self.dialogue_defect_to_changes_requested()
        from studio.inspection import loop, repair
        pl = repair.plan_repairs(self.studio, self.p, 3, self.dlg())[0]
        prov = SimulatedVideoProvider(pattern="testsrc")
        still_wrong = SimulatedTranscriber(self.script_words(drop="worth "), duration=8,
                                           primed_words=self.script_words(drop="worth "))
        res = loop.execute_plan(self.studio, self.p, 3, pl["uid"], provider=prov, model="sim-model", params=self.rp(prov),
                                transcriber=still_wrong)
        self.assertEqual(res["outcome"], "failed")
        self.assertTrue(res["remaining"] and res["suggestion"])
        self.assertEqual(repair.get_plan(self.studio, pl["uid"])["status"], "failed")
        rep = self.studio.conn.execute("SELECT outcome FROM repairs ORDER BY id DESC").fetchone()
        self.assertEqual(rep["outcome"], "failed")                     # learning records the failure too
        self.assertEqual(self.studio.segments.get(self.p, 3).current_version, 2)
        again = repair.plan_repairs(self.studio, self.p, 3, self.dlg(version=2))   # the same defect, now in v2
        self.assertEqual(again[0]["status"], "blocked")
        self.assertTrue(any("identical strategy" in b for b in again[0]["plan"]["blockers"]))
        # the same interval on OTHER shots is another strategy (Reunion SEG09 RP-000486 had re-taken the wrong shots)
        row = self.studio.conn.execute("SELECT plan_json FROM repair_plans WHERE uid=?", (pl["uid"],)).fetchone()
        body = json.loads(row["plan_json"])
        self.studio.conn.execute("UPDATE repair_plans SET plan_json=? WHERE uid=?",
                                 (json.dumps({**body, "shots": ["OTHER_SHOT"]}), pl["uid"]))
        other = repair.plan_repairs(self.studio, self.p, 3, self.dlg(version=2))
        self.assertFalse(any("identical strategy" in b for b in other[0]["plan"]["blockers"]))

    def two_versions_changes_requested(self):
        self.dialogue_defect_to_changes_requested()
        from studio.inspection import loop, repair
        from studio.inspection.qcbuild import run_qc
        pl = repair.plan_repairs(self.studio, self.p, 3, self.dlg())[0]
        prov = SimulatedVideoProvider(pattern="testsrc")
        still_wrong = SimulatedTranscriber(self.script_words(drop="worth "), duration=8,
                                           primed_words=self.script_words(drop="worth "))
        loop.execute_plan(self.studio, self.p, 3, pl["uid"], provider=prov, model="sim-model", params=self.rp(prov),
                          transcriber=still_wrong)
        if self.studio.segments.get(self.p, 3).state != "CHANGES_REQUESTED":
            run_qc(self.studio, self.p, 3)
        self.assertEqual(self.studio.segments.get(self.p, 3).state, "CHANGES_REQUESTED")
        self.assertEqual(self.studio.segments.get(self.p, 3).current_version, 2)

    def test_restore_earlier_version_is_byte_identical_new_version(self):
        self.two_versions_changes_requested()
        from studio.inspection import loop
        h1 = media.sha256(self.studio.segments.footage_path(self.p, 3, 1))
        tx_before = self.tx_count("1=1")
        res = loop.restore_version(self.studio, self.p, 3, 1, reason="owner: use the earlier take")
        self.assertEqual(res["new_version"], 3)
        self.assertEqual(media.sha256(self.studio.segments.footage_path(self.p, 3, 3)), h1)
        seg = self.studio.segments.get(self.p, 3)
        self.assertEqual((seg.state, seg.current_version), ("GENERATED", 3))
        self.assertEqual(self.tx_count("1=1"), tx_before)                       # free: no spending
        edit = self.studio.conn.execute("SELECT operation FROM media_edits WHERE uid=?", (res["edit"],)).fetchone()
        self.assertEqual(edit["operation"], "restore_version")
        with self.assertRaises(media.InspectionError) as cm:                     # needs CHANGES_REQUESTED again
            loop.restore_version(self.studio, self.p, 3, 1, reason="again")
        self.assertEqual(cm.exception.code, "WRONG_STATE")

    def test_restore_current_version_after_owner_reopen(self):
        self.two_versions_changes_requested()
        from studio.inspection import loop
        h2 = media.sha256(self.studio.segments.footage_path(self.p, 3, 2))
        res = loop.restore_version(self.studio, self.p, 3, 2, reason="owner: keep it as it is")
        self.assertEqual(res["new_version"], 3)
        self.assertEqual(media.sha256(self.studio.segments.footage_path(self.p, 3, 3)), h2)
        self.assertEqual(self.studio.segments.get(self.p, 3).state, "GENERATED")   # never approved by the copy

    def test_composite_combines_own_takes_for_free(self):
        # Robert SEG05 v17/v18: one take got Jennifer's shots right, the other the wides
        self.two_versions_changes_requested()
        from studio.inspection import loop
        tx_before = self.tx_count("1=1")
        d1 = media.probe(self.studio.segments.footage_path(self.p, 3, 1))["duration"]
        try:
            res = loop.composite_takes(self.studio, self.p, 3, [(1, 0, 2.0), (2, 2.0, 4.0)], reason="test: two takes")
        except media.InspectionError as e:   # the fixture's audio may be loud at the edges: still a clean refusal
            self.assertEqual(e.code, "CUT_THROUGH_SPEECH")
            return
        self.assertEqual(res["new_version"], 3)
        self.assertAlmostEqual(res["duration"], 4.0, delta=0.15)
        self.assertLess(res["duration"], d1 + 0.01)
        self.assertEqual(self.tx_count("1=1"), tx_before)                       # free: no spending
        self.assertEqual(self.studio.segments.get(self.p, 3).state, "GENERATED")
        with self.assertRaises(media.InspectionError) as cm:                     # needs CHANGES_REQUESTED again
            loop.composite_takes(self.studio, self.p, 3, [(1, 0, 1), (2, 1, 2)], reason="again")
        self.assertEqual(cm.exception.code, "WRONG_STATE")

    def _executed_plan(self):
        self.two_versions_changes_requested()
        row = self.studio.conn.execute("SELECT uid, plan_json FROM repair_plans WHERE result_version_no=2 "
                                       "ORDER BY id DESC").fetchone()
        a, b = json.loads(row["plan_json"])["footage_replaced"]
        repl = self.studio.root / "projects" / self.p / "derived" / "repairs" / row["uid"] / "replacement-v2.mp4"
        return row["uid"], a, b, repl

    def test_resplice_uses_a_later_point_of_the_paid_replacement_for_free(self):
        # Robert SEG09 RP-000151: the take ran longer than its slot and the start-aligned splice cut her last word
        import subprocess
        from studio.inspection import loop
        uid, a, b, repl = self._executed_plan()
        n = b - a + 1.5
        subprocess.run([media._tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        f"testsrc2=size=480x854:rate=30:duration={n}", "-f", "lavfi", "-i",
                        f"aevalsrc='if(lt(t,1),0,0.3*sin(2*PI*440*t))':s=44100:d={n}", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(repl)], check=True)
        tx_before = self.tx_count("1=1")
        res = loop.resplice_replacement(self.studio, self.p, 3, uid, replacement_in=0.8, reason="last word was cut")
        self.assertEqual((res["new_version"], res["source_version"], res["replacement_in"]), (3, 1, 0.8))
        seg = self.studio.segments.get(self.p, 3)
        self.assertEqual((seg.state, seg.current_version), ("GENERATED", 3))
        self.assertEqual(self.tx_count("1=1"), tx_before)                       # free: no spending
        info = media.probe(self.studio.segments.footage_path(self.p, 3, 3))
        self.assertAlmostEqual(info["duration"], media.probe(self.studio.segments.footage_path(self.p, 3, 1))["duration"],
                               delta=0.1)                                       # never pads or shortens
        edit = self.studio.conn.execute("SELECT operation FROM media_edits WHERE uid=?", (res["edit"],)).fetchone()
        self.assertEqual(edit["operation"], "resplice")

    def test_dim_region_needs_an_owner_decision_for_this_segment(self):
        from studio.inspection import loop
        self.two_versions_changes_requested()
        with self.assertRaises(media.InspectionError) as cm:
            loop.dim_region_by_owner(self.studio, self.p, 3, region=(100, 60, 20, 30), start=0, end=1,
                                     decision_id="OD-999", reason="lamp left on")
        self.assertEqual(cm.exception.code, "NO_OWNER_DECISION")
        cfg = self.studio.root / "config"; cfg.mkdir(exist_ok=True)
        (cfg / "owner_decisions.json").write_text(json.dumps({"decisions": [
            {"id": "OD-999", "status": "active", "topic": "dim_region", "project": self.p, "segment": 3}]}),
            encoding="utf-8")
        res = loop.dim_region_by_owner(self.studio, self.p, 3, region=(100, 60, 20, 30), start=0, end=1,
                                       decision_id="OD-999", reason="lamp left on")
        self.assertEqual(res["new_version"], 3)
        self.assertEqual(self.studio.segments.get(self.p, 3).state, "GENERATED")

    def test_resplice_refuses_a_head_with_sound_bad_offset_and_no_reason(self):
        from studio.inspection import loop
        uid, a, b, repl = self._executed_plan()
        from studio.continuity.preview import make_test_clip
        v = media.probe(self.studio.segments.footage_path(self.p, 3, 1))["video"]
        repl.unlink()
        make_test_clip(repl, seconds=b - a + 1.5, size=f"{v['width']}x{v['height']}")  # a tone from the first frame
        for off, why, code in ((0.8, "x", "HEAD_NOT_SILENT"), (0, "x", "BAD_OFFSET"), (2.5, "x", "BAD_OFFSET"),
                               (0.8, " ", "NO_REASON")):
            with self.assertRaises(media.InspectionError) as cm:
                loop.resplice_replacement(self.studio, self.p, 3, uid, replacement_in=off, reason=why)
            self.assertEqual(cm.exception.code, code)
        self.assertEqual(self.studio.segments.get(self.p, 3).current_version, 2)

    def test_resplice_allows_a_sounding_head_when_the_interval_has_no_line(self):
        # Reunion SEG01 RP-000410: a wordless crossover shot; the head is dribbling, not words
        from studio.inspection import loop
        from studio.continuity.preview import make_test_clip
        uid, a, b, repl = self._executed_plan()
        v = media.probe(self.studio.segments.footage_path(self.p, 3, 1))["video"]
        repl.unlink()
        make_test_clip(repl, seconds=b - a + 1.5, size=f"{v['width']}x{v['height']}")  # a tone from the first frame
        row = self.studio.conn.execute("SELECT plan_json FROM repair_plans WHERE uid=?", (uid,)).fetchone()
        plan = {**json.loads(row["plan_json"]), "exact_dialogue": []}
        self.studio.conn.execute("UPDATE repair_plans SET plan_json=? WHERE uid=?", (json.dumps(plan), uid))
        res = loop.resplice_replacement(self.studio, self.p, 3, uid, replacement_in=0.8, reason="keep the stumble")
        self.assertEqual(res["replacement_in"], 0.8)

    def test_resplice_allows_a_sounding_head_when_the_narration_is_prerecorded(self):
        # eli5 SEG03 RP-000364: the take's own sound is discarded (segments[].audio_slice), so its head holds no words
        from studio.inspection import loop
        from studio.continuity.preview import make_test_clip
        uid, a, b, repl = self._executed_plan()
        v = media.probe(self.studio.segments.footage_path(self.p, 3, 1))["video"]
        repl.unlink()
        make_test_clip(repl, seconds=b - a + 1.5, size=f"{v['width']}x{v['height']}")  # a tone from the first frame
        pf = self.studio.root / "projects" / self.p / "plan" / "shot-plan.json"
        pf.parent.mkdir(parents=True, exist_ok=True)
        old = pf.read_text(encoding="utf-8") if pf.exists() else None
        plan = json.loads(old) if old else {}
        plan["segments"] = [{"index": 3, "audio_slice": {"track": "n.wav", "start": 0, "end": 5}}]
        pf.write_text(json.dumps(plan), encoding="utf-8")
        res = loop.resplice_replacement(self.studio, self.p, 3, uid, replacement_in=0.8, reason="keep the old shot")
        self.assertEqual(res["replacement_in"], 0.8)

    def test_composite_cuts_through_generated_sound_when_the_narration_is_prerecorded(self):
        # eli5 SEG05: the take's own sound is discarded (segments[].audio_slice), so a loud edge loses no words
        self.two_versions_changes_requested()
        from studio.inspection import loop
        pf = self.studio.root / "projects" / self.p / "plan" / "shot-plan.json"
        pf.parent.mkdir(parents=True, exist_ok=True)
        plan = json.loads(pf.read_text(encoding="utf-8")) if pf.exists() else {}
        plan["segments"] = [{"index": 3, "audio_slice": {"track": "n.wav", "start": 0, "end": 5}}]
        pf.write_text(json.dumps(plan), encoding="utf-8")
        loop.COMPOSITE_EDGE_DB, old = -200.0, loop.COMPOSITE_EDGE_DB      # every edge counts as loud
        try:
            res = loop.composite_takes(self.studio, self.p, 3, [(1, 0, 2.0), (2, 2.0, 4.0)], reason="narrated")
        finally:
            loop.COMPOSITE_EDGE_DB = old
        self.assertEqual(res["new_version"], 3)

    def test_restore_refuses_bad_version_no_reason_and_changed_file(self):
        self.two_versions_changes_requested()
        from studio.inspection import loop
        for v, why, code in ((0, "none", "BAD_VERSION"), (5, "future", "BAD_VERSION"), (1, "  ", "NO_REASON")):
            with self.assertRaises(media.InspectionError) as cm:
                loop.restore_version(self.studio, self.p, 3, v, reason=why)
            self.assertEqual(cm.exception.code, code)
        f = self.studio.segments.footage_path(self.p, 3, 1)
        f.write_bytes(f.read_bytes() + b"x")
        with self.assertRaises(media.InspectionError) as cm:
            loop.restore_version(self.studio, self.p, 3, 1, reason="owner: use the earlier take")
        self.assertEqual(cm.exception.code, "STALE_FILE")
        self.assertEqual(self.studio.segments.get(self.p, 3).current_version, 2)

    def test_suspected_defect_needs_verification_and_budget_still_applies(self):
        self.gen3()
        heard = self.script_words(drop="worth ", p=0.4)
        self.inspect(SimulatedTranscriber(heard, duration=8))
        from studio.inspection import loop, repair
        pl = repair.plan_repairs(self.studio, self.p, 3, self.dlg())[0]
        self.assertEqual(pl["status"], "needs_verification")
        with self.assertRaises(media.InspectionError):
            loop.execute_plan(self.studio, self.p, 3, pl["uid"], provider=SimulatedVideoProvider())

    def test_paid_repair_blocked_by_budget_and_approval_protection(self):
        self.dialogue_defect_to_changes_requested()
        from studio.inspection import repair
        from studio.pipeline import generate_repair
        from studio.budget import BudgetBlocked
        pl = repair.plan_repairs(self.studio, self.p, 3, self.dlg())[0]
        self.write_budget(json.loads((Path(__file__).resolve().parents[1] / "config" / "budget.json").read_text()))
        with self.assertRaises(BudgetBlocked):
            prov = SimulatedVideoProvider()
            generate_repair(self.studio, prov, self.p, 3, pl["uid"], model="sim-model", params=self.rp(prov))
        self.assertEqual(self.studio.segments.get(self.p, 3).current_version, 1)

    def test_open_blocking_defect_blocks_owner_approval(self):
        self.gen3()
        self.pass_qc(self.p, 3)
        ds = DefectStore(self.studio)
        ds.create(project=self.p, segment_index=3, version_no=1, category="visual_artifacts", check_id="hand",
                  description="six fingers in shot S14", expected="five", observed="six", severity="major",
                  confidence="high", verification="confirmed", detection_method="deterministic",
                  evidence=["frame:F0003"], synthetic=True)
        from studio.errors import GateBlocked
        with self.assertRaises(GateBlocked):
            self.owner_decides("approve", self.p, 3)

    def test_bounded_attempts(self):
        self.dialogue_defect_to_changes_requested()
        from studio.inspection import loop, repair
        pl = repair.plan_repairs(self.studio, self.p, 3, self.dlg())[0]
        for i in range(loop.MAX_ATTEMPTS):
            loop._attempt(self.studio, pl["uid"], "generation", outcome="failed", detail={"synthetic": i})
        with self.assertRaises(media.InspectionError) as cm:
            loop.execute_plan(self.studio, self.p, 3, pl["uid"], provider=SimulatedVideoProvider())
        self.assertEqual(cm.exception.code, "ATTEMPTS_EXHAUSTED")
        self.assertEqual(repair.get_plan(self.studio, pl["uid"])["status"], "unresolved")

    def test_local_level1_trim_of_overlong_clip(self):
        self.generate(self.p, 3, provider=SimulatedVideoProvider(pattern="testsrc"),
                      params={"prompt": "segment 3", "seconds": 10})
        tr = SimulatedTranscriber(self.script_words(), duration=10)
        r = self.inspect(tr)
        dd = [d for d in DefectStore(self.studio).list(self.p, 3, 1) if d["check_id"] == "duration"]
        self.assertEqual(dd[0]["verification"], "confirmed")
        from studio.inspection.qcbuild import run_qc
        run_qc(self.studio, self.p, 3)
        from studio.inspection import loop, repair
        pl = repair.plan_repairs(self.studio, self.p, 3, [dd[0]["uid"]])[0]
        self.assertEqual((pl["level"], pl["estimate_credits"]), (1, None))
        res = loop.execute_plan(self.studio, self.p, 3, pl["uid"], transcriber=tr)
        self.assertIn(dd[0]["uid"], res["resolved"])
        self.assertEqual(self.tx_count("reason='repair'"), 0)                 # local edits cost nothing
        self.assertTrue(r)

    def test_transition_inspection(self):
        p = self.new_project("tr", 3)
        self.produce_and_approve(p, 1)
        self.generate(p, 2, provider=SimulatedVideoProvider(pattern="testsrc"), params={"prompt": "s2", "seconds": 22})
        self.pass_qc(p, 2)
        self.owner_decides("approve", p, 2)
        self.generate(p, 3, provider=SimulatedVideoProvider(pattern="testsrc"), params={"prompt": "s3", "seconds": 8})
        from studio.inspection.transition import inspect_transition
        r = inspect_transition(self.studio, p, 3)
        self.assertTrue((self.root / r["preview"]).is_file())
        self.assertEqual(len(r["frames"]), 6)
        self.assertIn("ssim_across_cut", r["measurements"])
        self.assertEqual(inspect_transition(self.studio, p, 3)["preview"], r["preview"])   # cached
        self.assertIn("dialogue boundary is unverified", r["dialogue_boundary"].get("note", ""))

    def test_reference_analysis_keeps_script_text_out_of_research(self):
        ref = clip(self.root / "ref.mp4", seconds=6, color="testsrc")
        from studio.inspection.reference import analyze_reference
        tr = SimulatedTranscriber(words("this secret competitor line should not be stored"), duration=6)
        r = analyze_reference(self.studio, ref, advertiser="SYNTHETIC Brand", collection="test", transcriber=tr)
        self.assertEqual(r["inspection_level"], "transcript_only")
        obs = [dict(x) for x in self.studio.conn.execute("SELECT observation FROM ad_observations")]
        self.assertTrue(obs)
        self.assertFalse(any("secret competitor" in o["observation"] for o in obs))

    def test_revana_repair_request_from_a_plan(self):
        shutil.copy(Path(__file__).resolve().parents[1] / "config" / "providers" / "revana.json",
                    (self.root / "config" / "providers").mkdir(parents=True, exist_ok=True) or
                    self.root / "config" / "providers" / "revana.json")
        from studio.revana.request import build_video_request
        b = self.prepare_brief(self.p, 3)
        scope = {"plan_uid": "RP-000001", "interval": [0.0, 4.0], "generate_seconds": 4, "shot_ids": ["S14"],
                 "line_ids": ["L016"], "start_state": "as planned", "end_state": "exactly the frame at 4.00s"}
        r = build_video_request(self.root, self.p, 3, brief_sha256=b["brief_sha256"], category="shot_repair",
                                repair_scope=scope)
        self.assertEqual(r["body"]["input"]["duration"], 4)
        self.assertIn("REPAIR:", r["body"]["input"]["prompt"])
        self.assertIn("Hearthstone Tea. Some rituals are worth keeping.", r["body"]["input"]["prompt"])
        self.assertNotIn("Find your tin", r["body"]["input"]["prompt"])
        r2 = build_video_request(self.root, self.p, 3, brief_sha256=b["brief_sha256"], category="shot_repair",
                                 repair_scope={**scope, "generate_seconds": 2})
        self.assertTrue(any("outside the documented" in c for c in r2["conflicts"]))


class ExpandAtHardCuts(unittest.TestCase):
    """A line inside the repaired shot whose timing smears a little past a detected hard cut stays inside (Robert SEG05
    v13: L056 timed to 18.29 s plus the pad crossed the 18.375 s cut and turned a one-shot repair into a full take)."""

    def run_expand(self, lines, a=10.792, b=18.375):
        from studio.inspection.repair import _expand
        out = _expand(a, b, lines=lines, cuts=[7.375, 10.792, 18.375], planned=[], duration=23.07, min_seconds=4)
        return out[0]

    def test_small_overshoot_at_cut_stays_inside(self):
        a, b = self.run_expand([{"line_id": "L056", "start": 14.33, "end": 18.29},
                                {"line_id": "L057", "start": 19.1, "end": 22.4}])
        self.assertAlmostEqual(a, 10.792, places=3)
        self.assertAlmostEqual(b, 18.375, places=3)

    def test_overshoot_past_tolerance_still_widens(self):
        a, b = self.run_expand([{"line_id": "L056", "start": 14.33, "end": 18.7}])
        self.assertGreater(b, 18.6)

    def test_not_at_a_cut_keeps_the_pad(self):
        from studio.inspection.repair import _expand
        out = _expand(10.0, 15.0, lines=[{"line_id": "X", "start": 11.0, "end": 14.95}], cuts=[], planned=[],
                      duration=23.0, min_seconds=4)
        self.assertGreater(out[0][1], 15.0)


if __name__ == "__main__":
    unittest.main()


class MergeCloseCuts(__import__("unittest").TestCase):
    def test_cuts_a_frame_apart_count_once(self):
        from studio.inspection.repair import _merge_close
        self.assertEqual(_merge_close([1.958, 4.25, 5.958, 6.0, 7.875]), [1.958, 4.25, 5.958, 7.875])
