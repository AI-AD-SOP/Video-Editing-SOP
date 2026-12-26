"""Phase 9 controlled defect and repair demonstration (SYNTHETIC). Run explicitly:

    set PYTHONPATH=tools;tests && .venv\\Scripts\\python.exe -m unittest demo_phase9

It lives in tests/ because it SIMULATES owner confirmations (tests only). Everything runs in a temporary studio built
from the fictional Hearthstone Tea fixture. Media are LOCAL: FFmpeg test patterns, and speech synthesized offline by
Windows (System.Speech) from the fictional script, so the dialogue differences are known exactly. Transcription uses
the owner-authorized local Faster Whisper small.en model. "Generation" is a demo provider that builds a test pattern
with synthesized speech: it proves the pipeline, budget, splice and re-inspection path, NOT Revana repair quality.
Writes examples/demo-studio/reports/phase9-qc-demo.md and .json.
"""

import json
import subprocess
import unittest
from pathlib import Path

from helpers import ROOT, StudioTestCase
from studio.continuity.preview import make_test_clip
from studio.inspection import audio, dialogue, media, replace, shots, technical, transcribe
from studio.inspection.defects import DefectStore
from studio.inspection.simulated import SimulatedVideoProvider
from studio.providers import GenerationResult

OUT = ROOT / "examples" / "demo-studio" / "reports"
L016 = "Hearthstone Tea. Some rituals are worth keeping."
L017 = "Find your tin at hearthstone tea dot example."


def speak(text, wav):
    """Offline Windows speech synthesis of OUR fictional script text (no network)."""
    ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          f"$s.Rate = 1; $s.SetOutputToWaveFile('{wav}'); $s.Speak('{text}'); $s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], check=True, timeout=120)
    return Path(wav)


def speech_clip(out, parts, seconds, pattern="testsrc"):
    """Test-pattern video of `seconds` with each (text, start) spoken at its start time."""
    out = Path(out)
    tmp = out.with_suffix("")
    tmp.mkdir(parents=True, exist_ok=True)
    video = make_test_clip(tmp / "v.mp4", seconds=seconds, size="480x854", color=pattern, with_audio=False)
    ins, fl = ["-i", str(video)], []
    for i, (text, start) in enumerate(parts):
        ins += ["-i", str(speak(text, tmp / f"p{i}.wav"))]
        fl.append(f"[{i + 1}:a]adelay={int(start * 1000)}:all=1,aresample=48000[a{i}]")
    ins += ["-f", "lavfi", "-t", str(seconds), "-i", "anoisesrc=color=pink:amplitude=0.003:r=48000"]
    n = len(parts) + 1
    fc = ";".join(fl) + ";" + "".join(f"[a{i}]" for i in range(len(parts))) + f"[{n}:a]amix=inputs={n}:normalize=0," \
         f"atrim=0:{seconds}[a]"
    media.ffmpeg("-v", "error", *ins, "-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac",
                 "-shortest", str(out))
    return out


class SpeechDemoProvider(SimulatedVideoProvider):
    """DEMO ONLY: 'generates' a replacement containing the EXACT ledger lines of the repair scope."""
    name = "demo-speech"

    def __init__(self, ledger, **kw):
        super().__init__(**kw)
        self.ledger = {ln["line_id"]: ln["text"] for ln in ledger["lines"]}

    def _submit(self, request, output_path, reservation):
        self.calls += 1
        scope = request.params.get("repair_scope") or {}
        secs = scope.get("generate_seconds") or 4
        parts = [(self.ledger[lid], 0.4 + 4.0 * i) for i, lid in enumerate(scope.get("line_ids", []))]
        speech_clip(output_path, parts, secs, pattern=self.pattern)
        return GenerationResult(Path(output_path), actual_cost=self.cost, external_task_id=f"demo-{reservation.id}")


class Phase9Demo(StudioTestCase):
    def test_demo(self):
        R = []

        def rec(title, outcome, **ev):
            R.append({"n": len(R) + 1, "scenario": title, "outcome": outcome, "evidence": ev})

        d = self.root / "fixtures"
        d.mkdir()
        tr = transcribe.get("faster-whisper", ROOT)
        ok, why = tr.available()
        self.assertTrue(ok, why)

        # ---- 1. technical fixtures with known defects
        def fx(name, **kw):
            p = d / f"{name}.mp4"
            make_test_clip(p, seconds=kw.pop("seconds", 4), size=kw.pop("size", "480x854"), color=kw.pop("color", "testsrc"),
                           with_audio=kw.pop("audio", True))
            if kw.get("vf") or kw.get("af"):
                t = d / f"{name}-x.mp4"
                media.ffmpeg("-v", "error", "-i", str(p), *(["-vf", kw["vf"]] if kw.get("vf") else ["-c:v", "copy"]),
                             *(["-af", kw["af"]] if kw.get("af") else ["-c:a", "copy"]), str(t))
                return t
            return p
        cases = [("valid 4 s 480x854", fx("ok"), "nothing"),
                 ("black frames 2-3 s", fx("black", vf="drawbox=enable='between(t,2,3)':color=black:t=fill"), "black_frames"),
                 ("frozen 1-3 s", fx("frozen", color="testsrc2", seconds=5, vf="loop=loop=60:size=1:start=30,setpts=N/30/TB,trim=duration=5"), "frozen_frames"),
                 ("missing audio", fx("noaudio", audio=False), "audio_stream"),
                 ("silence 1-3 s", fx("silence", seconds=5, af="volume=enable='between(t,1,3)':volume=0"), "long_silence"),
                 ("wrong resolution 270x480", fx("lowres", size="270x480"), "resolution"),
                 ("wrong aspect 1:1", fx("square", size="480x480"), "aspect_ratio"),
                 ("wrong duration 6 s (planned 4 s)", fx("long", seconds=6), "duration"),
                 ("clipped audio", fx("clip", seconds=2, af="volume=40dB"), "clipping")]
        for title, path, expect in cases:
            t = technical.inspect(path, {"duration": 4})
            a = audio.inspect(path, info=t["info"]) if t["info"] and t["info"]["has_audio"] else {"findings": []}
            found = [(f["check"], f["status"], f.get("start")) for f in t["findings"] + a["findings"]
                     if f["status"] in ("confirmed_defect", "suspicious")]
            hit = expect == "nothing" and not found or any(c == expect for c, _, _ in found)
            rec(f"technical fixture: {title}", "detected as expected" if hit else "NOT detected", findings=found)
            self.assertTrue(hit, (title, found))
        a2, b2 = fx("cutA", seconds=2), fx("cutB", seconds=2, color="smptebars")
        cut = d / "cut.mp4"
        media.ffmpeg("-v", "error", "-i", str(a2), "-i", str(b2), "-filter_complex",
                     "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][x]", "-map", "[v]", "-map", "[x]", str(cut))
        cuts = shots.detect(cut)
        f = shots.compare(cuts, [{"shot_id": "S1", "start": 0, "end": 4, "cut_expected_before": False}], 4.0)
        rec("abrupt unplanned cut at 2 s", "detected (suspicious, for review)",
            cuts=cuts, findings=[(x["check"], x["status"]) for x in f if x["status"] == "suspicious"])

        # ---- 2. real local transcription of known dialogue differences
        lines = [{"line_id": "L016", "text": L016, "speaker": "CHAR_MAYA"},
                 {"line_id": "L017", "text": L017, "speaker": "CHAR_OTIS"}]
        variants = [("exact script", L016, L017),
                    ("missing word 'worth'", L016.replace("worth ", ""), L017),
                    ("substituted 'rituals' -> 'habits'", L016.replace("rituals", "habits"), L017),
                    ("repeated 'keeping keeping'", L016.replace("keeping.", "keeping, keeping."), L017),
                    ("added unscripted sentence", L016, L017 + " Order today."),
                    ("missing second line", L016, "")]
        for title, x, y in variants:
            p = speech_clip(d / f"speech-{len(R)}.mp4", [(x, 0.4)] + ([(y, 4.4)] if y else []), 8)
            t1 = tr.transcribe(p)
            t2 = tr.transcribe(p, initial_prompt=dialogue.primer(lines))
            sil = audio.inspect(p)["silences"]
            c = dialogue.compare(lines, t1, duration=8, silences=sil, primed=t2)
            rec(f"dialogue: {title}", c["overall"], heard=t1["text"],
                differences=[(z["type"], z["expected"], z["heard"], z["confidence"], z["status"]) for z in c["differences"]],
                min_word_probability=min((w["probability"] for w in t1["words"]), default=None))
            if title == "exact script":
                self.assertIn(c["overall"], ("match", "match_low_confidence", "differences_suspected"))
        nd = d / "nodialogue.mp4"
        make_test_clip(nd, seconds=4, size="480x854", color="testsrc", tone=200)
        t1 = tr.transcribe(nd)
        c = dialogue.compare([], t1, duration=4)
        rec("no-dialogue segment (tone only)", c["overall"], heard=t1["text"],
            differences=[(z["type"], z["status"], z.get("verdict")) for z in c["differences"]])

        # ---- 3. local replacement and join inspection
        orig = fx("orig6", seconds=6)
        out, rep, _ = replace.splice(orig, orig, d / "same.mp4", start=2.0, end=3.0, replacement_in=2.0)
        b = replace.boundary_report(out, [2.0, 3.0], d / "b1")
        rec("matching replacement 2-3 s", "joins natural" if all(x["status"] == "natural" for x in b) else "join problem",
            preserved_ssim=[p["ssim"] for p in rep["preserved"]], duration_change=rep["duration_change"],
            joins=[(x["t"], x["status"]) for x in b])
        out, rep, _ = replace.splice(orig, fx("bars", seconds=4, color="smptebars"), d / "bad.mp4", start=2.0, end=3.0)
        b = replace.boundary_report(out, [2.0, 3.0], d / "b2")
        rec("repair introducing a new boundary problem", "detected" if any(x["status"] != "natural" for x in b) else
            "NOT detected", joins=[(x["t"], x["status"], x["reasons"]) for x in b])

        # ---- 4. full detect -> QC -> plan -> simulated repair -> real re-inspection, in a synthetic studio
        self.studio.notify = lambda *_: None
        self.enable_budget()
        p = self.new_project("demo9", 3)
        self.produce_and_approve(p, 1)
        self.produce_and_approve(p, 2)
        ledger = json.loads((self.root / "projects" / p / "script" / "ledger.json").read_text(encoding="utf-8"))

        class BadTake(SimulatedVideoProvider):
            def _submit(s2, request, output_path, reservation):
                speech_clip(output_path, [(L016.replace("worth ", ""), 0.4), (L017, 4.4)], 8)
                return GenerationResult(Path(output_path), actual_cost=1, external_task_id="demo-bad")
        bad = BadTake()
        self.generate(p, 3, provider=bad, params={"prompt": "segment 3"})
        from studio.inspection import loop, repair
        from studio.inspection.engine import inspect_segment
        from studio.inspection.qcbuild import run_qc
        s1 = inspect_segment(self.studio, p, 3, transcriber=tr)
        q = run_qc(self.studio, p, 3)
        dd = [x for x in DefectStore(self.studio).list(p, 3, 1) if x["check_id"].startswith("dialogue_")]
        rec("segment with a missing scripted word: inspection + QC", q["outcome"]["result"],
            heard=s1["transcript"]["text"], dialogue=s1["dialogue"]["overall"],
            defects=[(x["uid"], x["check_id"], x["verification"], x["severity"]) for x in dd],
            state=self.studio.segments.get(p, 3).state)
        confirmed = [x["uid"] for x in dd if x["verification"] == "confirmed"]
        if not confirmed:
            rec("repair", "not attempted: the difference was not confirmed with high confidence (needs a person)")
        else:
            pl = repair.plan_repairs(self.studio, p, 3, confirmed)[0]
            rec("repair plan", pl["status"], level=pl["plan"]["level_name"], replaced=pl["plan"]["footage_replaced"],
                preserved=pl["plan"]["footage_preserved"], dialogue=pl["plan"]["exact_dialogue"],
                rationale=pl["plan"]["rationale"], risks=pl["plan"]["risks"])
            prov = SpeechDemoProvider(ledger, pattern="testsrc")
            brief = self.prepare_brief(p, 3, prov)
            res = loop.execute_plan(self.studio, p, 3, pl["uid"], provider=prov, model="sim-model",
                                    params={"prompt": "segment 3", "brief_sha256": brief["brief_sha256"]}, transcriber=tr)
            rec("simulated targeted repair + automatic re-inspection (real transcription)", res["outcome"],
                resolved=res["resolved"], remaining=res["remaining"], joins=[(x["t"], x["status"]) for x in res["boundaries"]],
                preserved=res["preserved"], dialogue=res["dialogue"], reasons=res["reasons"],
                v1_unchanged=media.sha256(self.studio.segments.footage_path(p, 3, 1)) == s1["content_sha256"],
                budget=[dict(r) for r in self.studio.conn.execute(
                    "SELECT reason, status, estimated_micro FROM budget_transactions WHERE reason='repair'")])

        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "phase9-qc-demo.json").write_text(json.dumps(R, indent=1, default=str), encoding="utf-8")
        md = ["# Phase 9 controlled defect and repair demonstration (SYNTHETIC)", "",
              "Local FFmpeg test patterns + offline Windows speech synthesis of the fictional script; real local "
              "transcription (Faster Whisper small.en, CPU INT8). 'Generation' is a demo provider: this shows the "
              "detection, gates, splice and re-inspection path, not Revana repair quality. Generated by "
              "`tests/demo_phase9.py`.", "", "| # | Scenario | Outcome | Evidence |", "|---|---|---|---|"]
        for r in R:
            ev = json.dumps(r["evidence"], default=str, ensure_ascii=False).replace("|", "/")
            md.append(f"| {r['n']} | {r['scenario']} | {r['outcome']} | {ev[:600]} |")
        (OUT / "phase9-qc-demo.md").write_text("\n".join(md) + "\n", encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
