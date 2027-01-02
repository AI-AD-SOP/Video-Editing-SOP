"""Phase 12 offline tests: timeline compiler, FFmpeg assembly, full-ad QC, final approval, export, staleness, audio
mix plan, composition manifests. Real local FFmpeg test clips (SYNTHETIC fixtures), simulated transcripts and
simulated owner confirmations ONLY inside these tests. No network, no credits, no model calls."""

import json
from pathlib import Path

from helpers import StudioTestCase, simulate_owner
from test_inspection import words
from studio.delivery import DeliveryError, assemble as A, audio_post, composition, final, timeline as T
from studio.inspection import media
from studio.inspection.simulated import SimulatedVideoProvider
from studio.inspection.transcribe import SimulatedTranscriber
from studio.providers import GenerationResult


class Base(StudioTestCase):
    SECONDS = (4, 4, 2.5)                  # natural, shorter final segment

    def setUp(self):
        super().setUp()
        self.studio.notify = lambda *_: None
        self.enable_budget()
        self.p = self.new_project("dl", 3)

    def produce(self, index, provider=None, seconds=None):
        prov = provider or SimulatedVideoProvider(pattern="testsrc", tone=300 + 100 * index)
        self.generate(self.p, index, provider=prov, params={"prompt": f"segment {index}",
                                                            "seconds": seconds or self.SECONDS[index - 1]})
        self.pass_qc(self.p, index)
        self.owner_decides("approve", self.p, index)

    def all_approved(self, **kw):
        for i in (1, 2, 3):
            self.produce(i, **kw)

    def transcript_for(self, tl, drop_line=None):
        ws = []
        for it in tl["items"]:
            span = it["out"]["end_seconds"] - it["out"]["start_seconds"]
            texts = [t for ln, t in zip(it["lines"], it["line_texts"]) if ln["line_id"] != drop_line]
            if not texts:
                continue
            step = max(0.02, (span - 0.3) / max(1, sum(len(t.split()) for t in texts)))
            t0 = it["out"]["start_seconds"] + 0.1
            for t in texts:
                ws += words(t, start=t0, step=step * 0.9, p=0.97)
                t0 += step * len(t.split())
        return SimulatedTranscriber(ws, duration=tl["delivery"]["duration_seconds"])

    def assemble(self, **kw):
        tl = T.compile_timeline(self.studio, self.p)
        kw.setdefault("transcriber", self.transcript_for(tl))
        kw.setdefault("make_previews", False)
        return A.assemble(self.studio, self.p, **kw)


class Timeline(Base):
    def test_blocks_until_every_segment_is_approved(self):
        self.produce(1)
        tl = T.compile_timeline(self.studio, self.p)
        self.assertFalse(tl["ready"])
        self.assertIn("NOT_APPROVED", [p["code"] for p in tl["problems"]])
        self.assertBlocked(DeliveryError, "TIMELINE_NOT_READY", A.assemble, self.studio, self.p)
        self.assertEqual(self.studio.conn.execute("SELECT COUNT(*) FROM assemblies").fetchone()[0], 0)

    def test_exact_frame_and_sample_accounting_with_natural_final_segment(self):
        self.all_approved()
        tl = T.compile_timeline(self.studio, self.p)
        self.assertTrue(tl["ready"], tl["problems"])
        fr = [it["media"]["frames"] for it in tl["items"]]
        self.assertEqual(tl["delivery"]["total_frames"], sum(fr))
        self.assertEqual([it["out"]["start_frame"] for it in tl["items"]], [0, fr[0], fr[0] + fr[1]])
        self.assertEqual(tl["items"][0]["out"]["end_sample"], tl["items"][1]["out"]["start_sample"])
        self.assertAlmostEqual(tl["items"][2]["out"]["end_seconds"] - tl["items"][2]["out"]["start_seconds"], 2.5,
                               delta=0.05)                                  # final segment NOT padded to 30 s
        self.assertIn("SEG03", T.preview_text(tl))

    def test_dialogue_accounting_every_line_once_in_order(self):
        self.all_approved()
        tl = T.compile_timeline(self.studio, self.p)
        placed = [ln["line_id"] for it in tl["items"] for ln in it["lines"]]
        self.assertEqual(placed, [x for x in tl["script"]["spoken_lines"] if x in placed])
        self.assertEqual(sorted(placed), sorted(tl["script"]["spoken_lines"]))


class Assembly(Base):
    def test_stream_copy_preserves_decoded_frames_and_sources(self):
        self.all_approved()
        src = {i: media.sha256(self.studio.segments.footage_path(self.p, i, 1)) for i in (1, 2, 3)}
        asm = self.assemble()
        self.assertEqual(asm["render"]["mode"], "stream_copy", asm["render"]["why"])
        self.assertEqual(asm["state"], "ready_for_owner_review", asm["qc"]["blocking"])
        checks = {c["check"]: c for c in asm["qc"]["checks"]}
        for i in (1, 2, 3):
            self.assertEqual(checks[f"preserved_seg{i:02d}"]["status"], "PASS", checks[f"preserved_seg{i:02d}"])
            self.assertEqual(media.sha256(self.studio.segments.footage_path(self.p, i, 1)), src[i])
        self.assertEqual(checks["frame_count"]["status"], "PASS")
        self.assertEqual(checks["no_captions_or_extra_streams"]["status"], "PASS")
        self.assertEqual(checks["dialogue_once_in_order"]["status"], "PASS", checks["dialogue_once_in_order"])
        self.assertTrue(all(c["status"] == "REQUIRES_HUMAN" for k, c in checks.items() if k.startswith("human_")))
        self.assertFalse(list((self.root / "projects" / self.p / "delivery" / asm["uid"]).glob(".tmp-*")))

    def test_mixed_geometry_and_rate_forces_documented_encode_without_upscaling(self):
        self.produce(1)
        self.produce(2, provider=SimulatedVideoProvider(pattern="testsrc", size="540x960", tone=500))
        self.produce(3)
        tl = T.compile_timeline(self.studio, self.p)
        self.assertTrue(tl["delivery"]["scaling"])
        self.assertEqual(tl["delivery"]["geometry"], [480, 854])
        asm = self.assemble()
        self.assertEqual(asm["render"]["mode"], "encode")
        checks = {c["check"]: c for c in asm["qc"]["checks"]}
        self.assertEqual(checks["resolution"]["status"], "PASS")
        self.assertIn("SSIM", checks["preserved_seg02"]["detail"])
        self.assertIn("not bit identity", checks["preserved_seg02"]["detail"])

    def test_smaller_source_is_never_upscaled(self):
        self.produce(1)
        self.produce(2, provider=SimulatedVideoProvider(pattern="testsrc", size="270x480", tone=500))
        self.produce(3)
        tl = T.compile_timeline(self.studio, self.p)
        self.assertIn("WOULD_UPSCALE", [p["code"] for p in tl["problems"]])

    def test_missing_scripted_line_in_audio_is_reported(self):
        self.all_approved()
        tl = T.compile_timeline(self.studio, self.p)
        victim = tl["items"][1]["lines"][0]["line_id"]
        asm = self.assemble(transcriber=self.transcript_for(tl, drop_line=victim))
        c = next(c for c in asm["qc"]["checks"] if c["check"] == "dialogue_once_in_order")
        self.assertIn(c["status"], ("FAIL", "REQUIRES_HUMAN"))
        self.assertTrue(c["differences"])

    def test_bad_join_black_flash_is_detected_and_blocks(self):
        self.produce(1)
        self.produce(2, provider=SimulatedVideoProvider(pattern="testsrc", tone=500, black_head=0.5))
        self.produce(3)
        asm = self.assemble()
        self.assertEqual(asm["state"], "blocked")
        self.assertTrue(any(b.startswith("join_01_02") or b.startswith("black_frames") for b in asm["qc"]["blocking"]),
                        asm["qc"]["blocking"])

    def test_render_failure_is_recorded_and_leaves_no_partial_file(self):
        self.all_approved()
        from unittest import mock
        with mock.patch.object(A.media, "ffmpeg", side_effect=media.InspectionError("FFMPEG_FAILED", "boom")):
            with self.assertRaises(DeliveryError):
                self.assemble()
        row = self.studio.conn.execute("SELECT state FROM assemblies ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(row["state"], "failed")
        d = self.root / "projects" / self.p / "delivery"
        self.assertFalse(list(d.rglob("*.mp4")))


class FinalApproval(Base):
    def ready(self):
        self.all_approved()
        return self.assemble()

    def approve(self, uid, attest=None):
        pkg = final.review_package(self.studio, uid)
        att = attest if attest is not None else {c["check"]: True for c in pkg["attest"]}
        return final.approve_final(self.studio, uid, simulate_owner(pkg["subject"]), attest=att)

    def test_final_approval_needs_owner_and_every_human_item(self):
        asm = self.ready()
        pkg = final.review_package(self.studio, asm["uid"])
        self.assertTrue(pkg["can_approve"], pkg["reasons"])
        with self.assertRaises(Exception):
            final.approve_final(self.studio, asm["uid"], None, attest={})
        with self.assertRaises(DeliveryError) as e:
            final.approve_final(self.studio, asm["uid"], simulate_owner(pkg["subject"]), attest={})
        self.assertEqual(e.exception.code, "CHECKS_NOT_CONFIRMED")
        self.assertEqual(self.approve(asm["uid"])["state"], "approved")

    def test_export_copies_exact_approved_bytes_with_audit_report(self):
        asm = self.ready()
        with self.assertRaises(DeliveryError):
            final.export(self.studio, asm["uid"])                       # not approved yet
        self.approve(asm["uid"])
        ex = final.export(self.studio, asm["uid"])
        f = self.root / ex["file_ref"]
        self.assertEqual(media.sha256(f), A.get(self.studio, asm["uid"])["output_sha256"])
        rep = json.loads((self.root / ex["report_ref"]).read_text(encoding="utf-8"))
        self.assertFalse(rep["published"])
        self.assertEqual(A.get(self.studio, asm["uid"])["state"], "exported")
        self.assertEqual(final.export(self.studio, asm["uid"])["uid"], ex["uid"])   # idempotent, no second copy

    def test_changed_draft_bytes_refuse_approval(self):
        asm = self.ready()
        f = self.root / asm["output_ref"]
        f.write_bytes(f.read_bytes() + b"x")
        pkg = final.review_package(self.studio, asm["uid"])
        self.assertFalse(pkg["can_approve"])

    def test_revised_segment_makes_assembly_and_export_stale(self):
        asm = self.ready()
        self.approve(asm["uid"])
        ex = final.export(self.studio, asm["uid"])
        # the owner reopens segment 2 and approves a new version -> every downstream delivery is invalid
        self.owner_decides("reopen", self.p, 2)
        self.generate(self.p, 2, provider=SimulatedVideoProvider(pattern="testsrc", tone=650),
                      params={"prompt": "segment 2 v2", "seconds": 4})
        self.pass_qc(self.p, 2)
        self.owner_decides("approve", self.p, 2)
        marked = A.refresh_staleness(self.studio, self.p)
        self.assertIn(asm["uid"], marked)
        self.assertEqual(A.get(self.studio, asm["uid"])["state"], "stale")
        self.assertTrue((self.root / ex["file_ref"]).is_file())               # history kept
        tl = T.compile_timeline(self.studio, self.p)
        self.assertFalse(tl["ready"])                                         # seg 3 needs owner revalidation (OD-007)

    def test_approval_replay_and_stale_subject_refused(self):
        asm = self.ready()
        pkg = final.review_package(self.studio, asm["uid"])
        conf = simulate_owner(pkg["subject"])
        att = {c["check"]: True for c in pkg["attest"]}
        final.approve_final(self.studio, asm["uid"], conf, attest=att)
        with self.assertRaises(Exception):
            final.approve_final(self.studio, asm["uid"], conf, attest=att)    # replay of the same confirmation
        with self.assertRaises(Exception):
            final.approve_final(self.studio, asm["uid"], simulate_owner("final-approve:other"), attest=att)


class AudioAndComposition(Base):
    def test_mix_plan_is_bounded_opt_in_and_creates_a_separate_variant(self):
        self.produce(1)
        self.produce(2, provider=SimulatedVideoProvider(pattern="testsrc", tone=500))
        self.produce(3)
        an = audio_post.analyze(self.studio, self.p)
        self.assertEqual(len(an["segments"]), 3)
        from studio.delivery import load_profile
        plan = audio_post.propose(an, profile=load_profile(self.studio.root))
        self.assertTrue(plan["opt_in"])
        for g in plan["gains"]:
            self.assertLessEqual(g["gain_db"], 3.0)
        native = self.assemble()
        variant = self.assemble(audio_plan=plan, variant="gain_matched")
        self.assertNotEqual(native["uid"], variant["uid"])
        self.assertEqual(variant["render"]["mode"], "encode")
        self.assertEqual(native["manifest"]["additions"][:4], "none")

    def test_composition_manifest_validation(self):
        man = json.loads((self.root / "projects" / self.p / "assets" / "manifest.json").read_text(encoding="utf-8"))
        prod = next(a["asset_id"] for a in man["assets"] if a["type"] == "packaging_image")
        good = {"template": "product_insert", "duration_seconds": 2.0, "assets": {"product": prod}}
        self.assertEqual(composition.validate(self.studio, self.p, good), [])
        self.assertTrue(composition.validate(self.studio, self.p, {**good, "template": "<script>"}))
        self.assertTrue(composition.validate(self.studio, self.p, {**good, "duration_seconds": 30}))
        self.assertTrue(composition.validate(self.studio, self.p, {**good, "assets": {"product": "AST_NOPE"}}))
        card = {"template": "product_end_card", "duration_seconds": 3, "assets": {"product": prod},
                "text": {"line": "Clinically proven to cure everything"}, "authorized_text": []}
        self.assertTrue(any("authorized" in x for x in composition.validate(self.studio, self.p, card)))
        long = {**card, "text": {"line": "x" * 60}, "authorized_text": ["x" * 60]}
        self.assertTrue(any("overflows" in x for x in composition.validate(self.studio, self.p, long)))
        diag = {"template": "diagnostic_overlay", "duration_seconds": 2}
        self.assertTrue(any("diagnostic-only" in x for x in composition.validate(self.studio, self.p, diag)))
        self.assertEqual(composition.validate(self.studio, self.p, diag, production=False), [])
        url = {**good, "params": {}, "assets": {"product": prod}, "x": "https://evil.example/a.js"}
        self.assertTrue(composition.validate(self.studio, self.p, url))

    def test_adapters_hyperframes_deferred_and_simulated_render_paths(self):
        hf = composition.HyperFramesAdapter()
        ok, why = hf.available()
        self.assertFalse(ok)
        self.assertIn("not installed", why)
        self.assertBlocked(DeliveryError, "NOT_INSTALLED", hf.render, self.studio, self.p, {}, self.root / "x.mp4")
        man = json.loads((self.root / "projects" / self.p / "assets" / "manifest.json").read_text(encoding="utf-8"))
        prod = next(a["asset_id"] for a in man["assets"] if a["type"] == "packaging_image")
        good = {"template": "product_insert", "duration_seconds": 2.0, "assets": {"product": prod}}
        r = composition.SimulatedCompositionAdapter().render(self.studio, self.p, good, self.root / "c1.mp4")
        self.assertTrue(r["synthetic"] and r["qc"]["duration_ok"])
        self.assertBlocked(DeliveryError, "RENDER_FAILED", composition.SimulatedCompositionAdapter(fail=True).render,
                           self.studio, self.p, good, self.root / "c2.mp4")
        self.assertBlocked(DeliveryError, "COMPOSITION_QC_FAILED",
                           composition.SimulatedCompositionAdapter(wrong_duration=True).render, self.studio, self.p,
                           good, self.root / "c3.mp4")
        self.assertBlocked(DeliveryError, "CANCELLED", composition.SimulatedCompositionAdapter().render, self.studio,
                           self.p, good, self.root / "c4.mp4", cancel=lambda: True)


SMOKE = Path(__file__).resolve().parents[1] / "examples" / "smoke-studio" / "projects" / "smoke-paper-boat" / \
    "footage" / "seg-01" / "v1.mp4"


class CopyProvider(SimulatedVideoProvider):
    """TESTS ONLY: 'generates' by copying an existing LOCAL file (the real Phase 8 smoke clip)."""
    def __init__(self, src, **kw):
        super().__init__(**kw)
        self.src = src

    def _submit(self, request, output_path, reservation):
        import shutil
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.src, output_path)
        return GenerationResult(Path(output_path), actual_cost=1, external_task_id="copy")


class RealLocalFootage(Base):
    def setUp(self):
        if not SMOKE.is_file():
            self.skipTest("the local smoke clip is not present (git-ignored media)")
        super().setUp()

    def test_smoke_clip_exact_accounting(self):
        m = T.measure(SMOKE)
        self.assertEqual((m["frames"], m["r_frame_rate"], m["video_seconds_exact"]), (97, "24", "97/24"))
        self.assertAlmostEqual(m["audio_seconds"] - m["video_seconds"], 0.022, delta=0.01)   # the "4.06 s" is audio

    def test_mixed_rates_with_real_smoke_clip_are_normalized_and_accounted(self):
        self.produce(1)
        self.produce(2)
        self.produce(3, provider=CopyProvider(SMOKE))
        tl = T.compile_timeline(self.studio, self.p)
        self.assertTrue(tl["ready"], tl["problems"])
        self.assertEqual(tl["delivery"]["fps"], "24")
        self.assertIn("FPS_NORMALIZED", [w["code"] for w in tl["warnings"]])
        self.assertEqual(tl["items"][2]["out"]["frames"], 97)                 # native 24 fps segment keeps all frames
        self.assertEqual(tl["items"][0]["out"]["frames"], 96)                 # 4 s at 30 fps -> 96 frames at 24 fps
        asm = self.assemble()
        self.assertEqual(asm["render"]["mode"], "encode")
        checks = {c["check"]: c for c in asm["qc"]["checks"]}
        self.assertEqual(checks["frame_count"]["status"], "PASS", checks["frame_count"])
        self.assertEqual(checks["duration"]["status"], "PASS", checks["duration"])
