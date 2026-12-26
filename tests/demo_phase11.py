"""Phase 11 dashboard demonstration studio (SYNTHETIC). Run explicitly:

    set PYTHONPATH=tools;tests && .venv\\Scripts\\python.exe -m unittest demo_phase11

It lives in tests/ because it SIMULATES owner confirmations (tests only). It builds an isolated synthetic studio from
the fictional Hearthstone Tea fixture and copies it to examples/dashboard-demo/ so the dashboard can be opened on it:

    set STUDIO_HOME=examples\\dashboard-demo && studio.cmd dashboard --synthetic-owner

Contents: segments 1-2 approved (placeholder bytes, not playable), segment 3 = a real local test-pattern clip with
offline-synthesized speech missing one scripted word -> inspection, QC, a confirmed dialogue defect, a repair plan and
a simulated targeted repair (version 2) -> awaiting the owner's review. Plus saved feedback and queued tasks.
No network, no Revana, no OpenAI, no ChatGPT. Nothing here says anything about real generation quality.
"""

import json
import shutil
import unittest
from pathlib import Path

from demo_phase9 import L016, L017, SpeechDemoProvider, speech_clip
from helpers import ROOT, StudioTestCase
from studio.dashboard import tasks as T
from studio.inspection.defects import DefectStore
from studio.inspection.simulated import SimulatedVideoProvider
from studio.providers import GenerationResult

OUT = ROOT / "examples" / "dashboard-demo"
P = "synthetic-dashboard-demo"


class Phase11Demo(StudioTestCase):
    def test_build_demo_studio(self):
        from studio.inspection import loop, repair, transcribe
        from studio.inspection.engine import inspect_segment
        from studio.inspection.qcbuild import run_qc
        self.studio.notify = lambda *_: None
        self.enable_budget()
        tr = transcribe.get("faster-whisper", ROOT)
        self.assertTrue(tr.available()[0])
        p = self.new_project(P, 3)
        self.produce_and_approve(p, 1)
        self.produce_and_approve(p, 2)
        ledger = json.loads((self.root / "projects" / p / "script" / "ledger.json").read_text(encoding="utf-8"))

        class BadTake(SimulatedVideoProvider):
            def _submit(s2, request, output_path, reservation):
                speech_clip(output_path, [(L016.replace("worth ", ""), 0.4), (L017, 4.4)], 8)
                return GenerationResult(Path(output_path), actual_cost=1, external_task_id="demo-bad")
        self.generate(p, 3, provider=BadTake(), params={"prompt": "segment 3"})
        inspect_segment(self.studio, p, 3, transcriber=tr)
        run_qc(self.studio, p, 3)
        confirmed = [x["uid"] for x in DefectStore(self.studio).list(p, 3, 1)
                     if x["check_id"].startswith("dialogue_") and x["verification"] == "confirmed"]
        if confirmed:
            pl = repair.plan_repairs(self.studio, p, 3, confirmed)[0]
            prov = SpeechDemoProvider(ledger, pattern="testsrc")
            brief = self.prepare_brief(p, 3, prov)
            loop.execute_plan(self.studio, p, 3, pl["uid"], provider=prov, model="sim-model",
                              params={"prompt": "segment 3", "brief_sha256": brief["brief_sha256"]}, transcriber=tr)
        # SIMULATED stand-in for Claude's independent visual review (normally a 'visual_review' task): clearly labelled,
        # so the demo can show the owner-review stage. AI passes never settle identity/product: those stay human checks.
        from studio.inspection.engine import latest_summary
        from studio.inspection.review import record_review
        seg = self.studio.segments.get(p, 3)
        s = latest_summary(self.studio, p, 3, seg.current_version)
        man = s["frames"]["manifest"]
        fids = [f for f in ("F0001", "F0002", "F0003")]
        for cat in ("character_consistency", "facial_expressions", "physical_realism", "wardrobe", "chronology",
                    "product_appearance", "animation_style", "camera_continuity", "audience_engagement",
                    "visual_artifacts", "shot_pacing"):
            record_review(self.studio, p, 3, seg.current_version, reviewer="SIMULATED demo reviewer (not a real review)",
                          reviewer_kind="ai", category=cat, verdict="pass", method="sampled_frame_inspection",
                          notes="SIMULATED for the dashboard demo; test-pattern footage", manifest=man, frame_ids=fids,
                          synthetic=True)
        run_qc(self.studio, p, 3)
        self.studio.learning.record_feedback("SYNTHETIC demo feedback: the steam over the cup could be subtler.",
                                             project=p, segment_index=3, version_no=1, timecodes=["0:02"],
                                             source="owner", recorded_by="dashboard-demo", synthetic=True)
        T.enqueue(self.studio, "address_segment_feedback", p, "SEG03", {"feedback": "demo", "version": 1},
                  requested_by="demo", synthetic=True)
        T.enqueue(self.studio, "validate_plan", p, "plan", {}, requested_by="demo", synthetic=True)
        T.run_worker(self.studio, max_tasks=1)
        state = self.studio.segments.get(p, 3).state
        self.studio.close()
        if OUT.exists():
            shutil.rmtree(OUT, onerror=lambda f, x, _e: (Path(x).chmod(0o666), f(x)))
        shutil.copytree(self.root, OUT, ignore=shutil.ignore_patterns("*.part", "studio-fixture-*"))
        (OUT / "README.md").write_text(
            "# Dashboard demo studio (SYNTHETIC)\n\nBuilt by `tests/demo_phase11.py` from the fictional Hearthstone Tea "
            "fixture. Owner confirmations here were SIMULATED by the test harness. Not Everwell; no real footage.\n\n"
            "Open it with:\n\n```\nset STUDIO_HOME=examples\\dashboard-demo\nstudio.cmd dashboard --synthetic-owner\n```\n"
            f"\nSegment 3 state when built: {state}.\n\nThe database (`state/`) and the videos are git-ignored: rebuild "
            "this studio with `set PYTHONPATH=tools;tests && .venv\\Scripts\\python.exe -m unittest demo_phase11`.\n",
            encoding="utf-8")
        self.studio = self.open_studio()


if __name__ == "__main__":
    unittest.main()
