"""Revana provider, offline: a FakeRevana transport answers as revana.si documents. Proves our handling of documented
answers inside the real pipeline, not that live generation works."""

import json
import shutil
import unittest
from pathlib import Path
from urllib.parse import urlparse

from helpers import ROOT
from studio.continuity.preview import make_test_clip
from studio.errors import GenerationFailed, GenerationPending
from studio.revana import registry
from studio.revana.client import RevanaAmbiguous, RevanaApiError, RevanaClient, to_wire
from studio.revana.request import build_video_request
from studio.revana.transport import HttpTransport, TransportError
from studio.pipeline import generate_segment
from studio.revana.provider import RevanaImageProvider, RevanaVideoProvider
from test_continuity_engine import split_seg01
from test_media_provider import KEY, ProviderBase

API = "https://api.revana.si"


class FakeRevana:
    def __init__(self, create="ok", balance=50.0, cost=1.8, fail=False):
        self.create, self.balance, self.cost, self.fail = create, balance, cost, fail
        self.bodies, self.puts, self.keys, self.polls = [], [], [], 0

    def request_json(self, method, url, *, key=None, body=None, multipart=None, timeout=None):
        path = urlparse(url).path
        if key != KEY:
            return 401, {"error": {"code": "unauthorized", "message": "Missing or invalid API key."}}, ""
        if path == "/v1/balance":
            return 200, {"object": "balance", "available_usd": self.balance}, ""
        if path == "/v1/uploads":
            n = body["filename"]
            return 201, {"id": "upl_1", "url": f"{API}/v1/uploads/x/upl_1/{n}", "upload_headers": {
                "content-type": body["content_type"], "content-length": str(body["bytes"])},
                "upload_url": f"https://acct.r2.cloudflarestorage.com/{n}?X-Amz-Signature=s"}, ""
        if method == "POST" and path == "/v1/generations":
            self.bodies.append(body)
            if self.create == "timeout":
                raise TransportError("TIMEOUT", "no response", sent=None)
            if isinstance(self.create, int):
                return self.create, {"error": {"code": "x", "message": "no"}}, ""
            return 200, {"id": "gen_1", "status": "queued"}, ""
        self.polls += 1
        if self.polls < 3:
            return 200, {"id": "gen_1", "status": ("queued", "running")[self.polls - 1], "cost_usd": None}, ""
        if self.fail:
            return 200, {"id": "gen_1", "status": "failed", "cost_usd": 0, "output": None,
                         "error": {"code": "content_policy", "message": "refused"}}, ""
        return 200, {"id": "gen_1", "status": "succeeded", "cost_usd": self.cost, "error": None,
                     "output": {"urls": [f"{API}/v1/generations/gen_1/content"]}}, ""

    def put_file(self, url, content, headers, *, timeout=300):
        self.puts.append(headers)
        return 200

    def download(self, url, dest, *, max_bytes, timeout=None, key=None):
        self.keys.append((url, key))
        tmp = Path(dest).with_name("t-tmp.mp4")
        make_test_clip(tmp, seconds=self.bodies[-1]["input"]["duration"], size="480x854")
        tmp.replace(dest)
        return 1


class RevanaBase(ProviderBase):
    def setUp(self):
        super().setUp()
        shutil.copy(ROOT / "config" / "providers" / "revana.json", self.root / "config" / "providers" / "revana.json")

    def revana(self, fake, cls=RevanaVideoProvider):
        return cls(self.studio, transport=fake, key_loader=lambda: KEY, sleep=self.sleep, clock=self.clock,
                   max_wait_seconds=600)

    def project(self, name):
        p = self.ready(name, split=False)
        f = self.root / "projects" / p / "project.json"
        d = json.loads(f.read_text(encoding="utf-8"))
        d.setdefault("settings", {})["video_model"] = "seedance-2.5"
        f.write_text(json.dumps(d), encoding="utf-8")
        split_seg01(self, p)      # re-approves the plan, so the setting is part of what was approved
        return p

    def make(self, p, prov):
        b = self.brief(p, 1, prov)
        return generate_segment(self.studio, prov, p, 1, model=prov.model, params={"brief_sha256": b["brief_sha256"]})

    def tx(self):
        return self.studio.conn.execute("SELECT * FROM budget_transactions ORDER BY id DESC LIMIT 1").fetchone()


class Pipeline(RevanaBase):
    def test_segment_end_to_end(self):
        p, fake = self.project("rev"), FakeRevana()
        prov = self.revana(fake)
        self.assertEqual(self.make(p, prov), 1)
        body = fake.bodies[0]
        self.assertEqual(set(body), {"model", "input", "max_cost_usd"})
        schema = {"prompt", "image_urls", "video_urls", "audio_urls", "resolution", "duration", "aspect_ratio", "audio"}
        self.assertLessEqual(set(body["input"]), schema, "Revana refuses unknown fields")
        self.assertEqual((body["model"], body["input"]["resolution"], body["input"]["aspect_ratio"], body["input"]["audio"]),
                         ("seedance-2.5", "480p", "9:16", True))
        self.assertTrue(all(u.startswith(API) for u in body["input"]["image_urls"]))
        self.assertNotIn("local:", json.dumps(body))
        self.assertTrue(fake.puts)
        self.assertEqual(fake.keys, [(f"{API}/v1/generations/gen_1/content", KEY)])
        t = self.studio.conn.execute("SELECT * FROM provider_tasks").fetchone()
        self.assertEqual((t["provider"], t["state"], t["provider_task_id"]), ("revana", "downloaded", "gen_1"))
        tx = self.tx()
        self.assertEqual((tx["provider"], tx["status"], tx["actual_micro"] / 1e6), ("revana", "completed", 360.0))
        self.assertEqual(self.studio.conn.execute("SELECT DISTINCT provider FROM provider_uploads").fetchall()[0][0], "revana")
        self.assertEqual(self.studio.segments.get(p, 1).state, "GENERATED", "never approved automatically")

    def test_refused_failed_and_uncertain(self):
        for name, fake, err, status in (
                ("r422", FakeRevana(create=422), GenerationFailed, "failed"),
                ("poor", FakeRevana(balance=0.1), GenerationFailed, "failed"),
                ("bad", FakeRevana(fail=True), GenerationFailed, "failed"),
                ("t503", FakeRevana(create=503), GenerationPending, "submitted"),
                ("tout", FakeRevana(create="timeout"), GenerationPending, "submitted")):
            with self.subTest(name):
                p = self.project(name)
                with self.assertRaises(err):
                    self.make(p, self.revana(fake))
                self.assertEqual(len(fake.bodies), 0 if name == "poor" else 1, "never sent twice")
                tx = self.tx()
                self.assertEqual(tx["status"], status)
                self.assertEqual(tx["actual_micro"], 0 if status == "failed" else None)

    def test_a_project_set_to_another_model_is_refused(self):
        p = self.project("pick")
        b = self.brief(p, 1, self.revana(FakeRevana()))
        f = self.root / "projects" / p / "project.json"
        d = json.loads(f.read_text(encoding="utf-8"))
        d["settings"]["video_model"] = "another-model"
        f.write_text(json.dumps(d), encoding="utf-8")
        r = build_video_request(self.root, p, 1, brief_sha256=b["brief_sha256"], model="seedance-2.5")
        self.assertTrue(any("no silent substitution" in c for c in r["conflicts"]))


class Translation(RevanaBase):
    def test_edit_and_frames(self):
        w = to_wire({"model": "seedance-2.5", "input": {
            "prompt": "x", "duration": -1, "resolution": "480p", "aspect_ratio": "adaptive", "generate_audio": False,
            "omni_reference_task_type": "edit", "reference_video_urls": ["v"], "reference_image_urls": ["i"]}}, 94.4)
        self.assertEqual(w, {"model": "seedance-2.5", "task": "video_edit", "max_cost_usd": 0.48, "input": {
            "prompt": "x", "resolution": "480p", "aspect_ratio": "adaptive", "audio": False, "video_url": "v",
            "image_urls": ["i"]}})
        w = to_wire({"model": "seedance-2.5", "input": {"first_frame_url": "a", "last_frame_url": "b", "duration": 4}}, 88)
        self.assertEqual((w["input"], w["max_cost_usd"]), ({"image_url": "a", "end_image_url": "b", "duration": 4}, 0.44))

    def test_muse(self):
        reg = registry.load(self.root)
        day = self.studio.now().date().replace(year=2026, month=12, day=25)
        usd = lambda **kw: registry.estimate_video_credits(  # noqa: E731
            reg, "muse-video-2.0", resolution="720p", today=day, **kw)[0]["usd_estimate"]
        self.assertEqual((usd(duration=30), usd(duration=8, ref_video_seconds=6)), (1.5, 1.26))
        ok = {"prompt": "x", "resolution": "720p", "aspect_ratio": "9:16", "duration": 30, "generate_audio": True}
        self.assertEqual(registry.validate_video_input(reg, "muse-video-2.0", ok), [])
        for bad in ({"resolution": "480p"}, {"duration": 31}, {"first_frame_url": "a"}, {"reference_image_urls": ["i"] * 11}):
            self.assertTrue(registry.validate_video_input(reg, "muse-video-2.0", {**ok, **bad}), bad)
        self.assertEqual(registry.profile(reg, "muse-video-2.0", today=day)["min_reference_video_seconds"], 4)
        w = to_wire({"model": "muse-video-2.0", "input": {
            "prompt": "x", "duration": -1, "resolution": "720p", "aspect_ratio": "adaptive", "generate_audio": False,
            "omni_reference_task_type": "edit", "reference_video_urls": ["v"]}}, 180)
        self.assertEqual(w, {"model": "muse-video-2.0", "task": "video_edit", "max_cost_usd": 0.9, "input": {
            "prompt": "x", "resolution": "720p", "aspect_ratio": "9:16", "audio": False, "video_url": "v"}})

    def test_seedance_26(self):
        reg = registry.load(self.root)
        day = self.studio.now().date().replace(year=2027, month=1, day=2)
        usd = lambda **kw: registry.estimate_video_credits(  # noqa: E731
            reg, "seedance-2.6", resolution="720p", today=day, **kw)[0]["usd_estimate"]
        self.assertEqual((usd(duration=10), usd(duration=6, ref_video_seconds=6)), (2.1, 1.26))
        ok = {"prompt": "x", "resolution": "720p", "aspect_ratio": "9:16", "duration": 30, "generate_audio": True}
        self.assertEqual(registry.validate_video_input(reg, "seedance-2.6", ok), [])
        for bad in ({"resolution": "480p"}, {"duration": 31}, {"prompt": "x" * 15001}):
            self.assertTrue(registry.validate_video_input(reg, "seedance-2.6", {**ok, **bad}), bad)

    def test_each_look_is_tied_to_its_own_shots(self):
        from studio.revana.prompt import compile_prompt
        ref = lambda n, cid, shots: {"field": "reference_image_urls", "index": n, "of": {  # noqa: E731
            "ref": f"R{n}", "for": cid, "role": "identity", "type": "character_sheet", "shots": shots}}
        people = [{"id": c, "name": n, "must_never_change": ["face"]} for c, n in (("CHAR_A", "Ann"), ("CHAR_B", "Bob"))]
        text = compile_prompt(
            {"phase6": {"essential": {"characters": people}, "supporting": {}}, "instructions": {}},
            {"slots": [ref(1, "CHAR_A", ["S001"]), ref(2, "CHAR_A", ["S002", "S003"]), ref(3, "CHAR_B", ["S001"])]},
            fmt={"aspect_ratio": "9:16", "resolution": "480p", "duration": 9})
        text = text["prompt"]
        self.assertIn("this person is Ann in S002, S003 ONLY", text)
        self.assertIn("Ann = Reference image 1 in S001; Reference image 2 in S002, S003", text)
        self.assertIn("this person is Bob in every shot below", text)

    def test_prices(self):
        reg = registry.load(self.root)
        usd = lambda **kw: registry.estimate_video_credits(  # noqa: E731
            reg, "seedance-2.5", resolution="480p", today=self.studio.now().date().replace(year=2026, month=12, day=22),
            **kw)[0]["usd_estimate"]
        self.assertEqual(usd(duration=4), 0.36)
        self.assertEqual(usd(duration=4, first_frame=True), 0.44)
        self.assertEqual(usd(duration=4, ref_video_seconds=4), 0.47)

    def test_image_request(self):
        prov = self.revana(FakeRevana(), RevanaImageProvider)
        body = {"model": prov.model, "input": {"prompt": "x", "resolution": "1K", "image_input": ["u"]}}
        self.assertEqual(to_wire(body, 8), {"model": "nano-banana-pro", "max_cost_usd": 0.04, "input": {
            "prompt": "x", "resolution": "1K", "image_urls": ["u"]}})

    def test_client_errors_and_key_safety(self):
        reg = registry.load(self.root)
        with self.assertRaises(RevanaApiError) as cm:
            RevanaClient(FakeRevana(), "wrong-key-000000000000", reg).credits()
        self.assertNotIn("wrong-key", str(cm.exception))
        c = RevanaClient(FakeRevana(), KEY, reg)
        self.assertEqual(c.credits(), 10000.0)
        self.assertIsNone(c.result_key("https://acct.r2.cloudflarestorage.com/f.mp4"), "the key goes to Revana only")
        with self.assertRaises(RevanaAmbiguous):
            RevanaClient(FakeRevana(create=500), KEY, reg).create_task({})
        t = HttpTransport(["api.revana.si"], ["api.revana.si", "r2.cloudflarestorage.com"])
        for call in (lambda: t.download("https://a.r2.cloudflarestorage.com/f", self.root / "f", max_bytes=1, key=KEY),
                     lambda: t.put_file("https://evil.example/f", b"x", {})):
            with self.assertRaises(TransportError) as cm:
                call()
            self.assertIs(cm.exception.sent, False)


if __name__ == "__main__":
    unittest.main()
