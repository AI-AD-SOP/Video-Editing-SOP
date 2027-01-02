"""Phase 8: the media provider (Revana), offline. A FakeRevana transport simulates the DOCUMENTED API behaviour (error
answers, task states, result links, uploads). No network, no credentials, no credits. Nothing here proves real
generation works; it proves our handling of the documented responses.
"""

import json
import shutil
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from helpers import ROOT, StudioTestCase, observe_and_accept, record_passing_continuity_review, simulate_owner
from studio import credentials
from studio.budget import BudgetBlocked
from studio.continuity.gate import evaluate
from studio.continuity.preview import make_test_clip
from studio.continuity.reviews import findings_status, record_continuity_review, resolution_subject, resolve_finding
from studio.errors import GateBlocked, GenerationFailed, GenerationPending, HumanConfirmationError
from studio.revana import registry, tasks as T
from studio.revana.client import RevanaClient, RateLimiter
from studio.revana.provider import RevanaImageProvider, RevanaVideoProvider
from studio.revana.transport import HttpTransport, TransportError
from studio.pipeline import generate_reference_asset, generate_segment, resume_generation
from test_continuity_engine import split_seg01

KEY = "test-key-0123456789abcdef"
API = "https://api.revana.si"


class FakeRevana:
    """Simulates the documented endpoints. `create` is a script of outcomes for successive create calls; `consumed` and
    `credits` are in ledger credits ($0.005)."""

    def __init__(self, root, *, create=("ok",), states=("queued", "running", "succeeded"), consumed=280.0,
                 clip_size=(480, 854), clip_seconds=None, download_fail=0, corrupt=0, credits=500.0):
        self.root, self.create_script, self.states, self.consumed = Path(root), list(create), states, consumed
        self.clip_size, self.clip_seconds, self.download_fail, self.corrupt = clip_size, clip_seconds, download_fail, corrupt
        self.credits, self.tasks, self.calls, self.uploads, self.creates, self.n = credits, {}, [], 0, 0, 0
        self.stems = None

    def request_json(self, method, url, *, key=None, body=None, multipart=None, timeout=None):
        path = urlparse(url).path
        self.calls.append((method, path, bool(key)))
        if key != KEY:
            return 401, {"error": {"code": "unauthorized", "message": "Missing or invalid API key."}}, ""
        if path == "/v1/balance":
            return 200, {"object": "balance", "available_usd": self.credits * 0.005}, ""
        if path == "/v1/uploads":
            self.uploads += 1
            name = body["filename"]
            return 201, {"id": f"upl_{self.uploads}", "url": f"{API}/v1/uploads/x/{name}?sig=SIGNED-SECRET",
                         "upload_url": f"https://acct.r2.cloudflarestorage.com/{name}?X-Amz-Signature=s"}, ""
        if method == "POST" and path == "/v1/generations":
            self.creates += 1
            what = self.create_script.pop(0) if self.create_script else "ok"
            if what == "timeout":
                raise TransportError("TIMEOUT", "no response before the timeout", sent=None)
            if what == "malformed":
                return 200, None, "<html>bad gateway</html>"
            if what == "no_task_id":
                return 200, {"status": "queued"}, ""
            if isinstance(what, int):
                return what, {"error": {"code": "x", "message": "documented error"}}, ""
            self.n += 1
            tid = f"task{self.n:04d}"
            self.tasks[tid] = {"body": body, "polls": list(self.states)}
            return 200, {"id": tid, "status": "queued"}, ""
        tid = path.rsplit("/", 1)[1]
        t = self.tasks[tid]
        st = t["polls"].pop(0) if len(t["polls"]) > 1 else t["polls"][0]
        if st == "malformed":
            return 200, {"nostate": True}, ""
        d = {"id": tid, "status": st, "cost_usd": None, "output": None, "error": None}
        if st == "succeeded":
            d["cost_usd"] = self.consumed * 0.005
            d["output"] = {"urls": [f"{API}/v1/generations/{tid}/content"]}
            if self.stems:
                d["output"] = {"urls": [f"{API}/v1/generations/{tid}/{n}" for n in self.stems], "stems": self.stems}
        if st == "failed":
            d.update(cost_usd=0, error={"code": "generation_failed", "message": "The generation failed."})
        return 200, d, ""

    def put_file(self, url, content, headers, *, timeout=300):
        return 200

    def download(self, url, dest, *, max_bytes, timeout=None, key=None):
        if self.download_fail > 0:
            self.download_fail -= 1
            raise TransportError("DOWNLOAD_FAILED", "temporary URL expired (HTTP 403)", sent=True)
        dest = Path(dest)
        if self.corrupt > 0:
            self.corrupt -= 1
            dest.write_bytes(b"not a video")
            return 11
        tid = urlparse(url).path.split("/")[3]
        dur = self.clip_seconds or self.tasks[tid]["body"]["input"]["duration"]
        tmp = dest.with_name(dest.stem + "-tmp.mp4")
        make_test_clip(tmp, seconds=dur, size=f"{self.clip_size[0]}x{self.clip_size[1]}")
        tmp.replace(dest)
        return dest.stat().st_size


class ProviderBase(StudioTestCase):
    def setUp(self):
        super().setUp()
        (self.root / "config" / "providers").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "config" / "providers" / "revana.json", self.root / "config" / "providers" / "revana.json")
        self.t_now = 0.0
        self.sleeps = []

    def clock(self):
        return self.t_now

    def sleep(self, s):
        self.sleeps.append(s)
        self.t_now += s

    def provider(self, fake, **kw):
        kw.setdefault("max_wait_seconds", 600)
        return RevanaVideoProvider(self.studio, transport=fake, key_loader=lambda: KEY, sleep=self.sleep, clock=self.clock,
                                **kw)

    def ready(self, name="proj", split=True):
        self.enable_budget(max_credits_per_request=1000, max_credits_per_segment_including_retries=3000,
                           max_credits_per_project=5000, max_credits_per_day=5000,
                           require_owner_confirmation_above_credits=5000)
        p = self.new_project(name, 3)
        if split:
            split_seg01(self, p)   # SEG01 becomes S01-S04 (<30 s), within Seedance 2.5's documented maximum
        return p

    def brief(self, p, index, prov):
        return self.prepare_brief(p, index, prov)

    def gen(self, p, index, prov, **kw):
        b = self.brief(p, index, prov)
        return generate_segment(self.studio, prov, p, index, model="seedance-2.5",
                                params={"brief_sha256": b["brief_sha256"], **kw.pop("params", {})}, **kw)


# ============================================================================== registry, pricing, validation
class Registry(ProviderBase):
    def setUp(self):
        super().setUp()
        self.reg = registry.load(self.root)

    def base_input(self, **kw):
        d = {"prompt": "x", "resolution": "480p", "aspect_ratio": "9:16", "duration": 10}
        d.update(kw)
        return d

    def test_documented_model_and_unsupported_values(self):
        self.assertEqual(registry.model(self.reg, "seedance-2.5")["fields"]["duration"]["max"], 30)
        with self.assertRaises(registry.RegistryError):
            registry.model(self.reg, "bytedance/seedance-9")
        v = lambda **kw: registry.validate_video_input(self.reg, "seedance-2.5", self.base_input(**kw))  # noqa: E731
        self.assertEqual(v(), [])
        self.assertTrue(v(resolution="360p"))
        self.assertTrue(v(aspect_ratio="2:3"))
        self.assertTrue(v(duration=31))
        self.assertTrue(v(duration=3))
        self.assertEqual(v(duration=-1), [])
        self.assertTrue(any("never truncated" in x for x in v(prompt="a" * 30001)))
        self.assertTrue(v(first_frame_url="u", reference_image_urls=["v"]))
        self.assertTrue(v(last_frame_url="u"))
        self.assertTrue(v(omni_reference_task_type="reference"))
        self.assertTrue(v(reference_video_urls=["v"] * 11))
        self.assertTrue(v(seed=4))  # undocumented parameter
        self.assertTrue(v(draft=True, resolution="720p"))
        # edit mode (owner FB-000098): reference video + adaptive aspect + duration -1, nothing else
        edit = dict(omni_reference_task_type="edit", reference_video_urls=["v"], aspect_ratio="adaptive", duration=-1)
        self.assertEqual(v(**edit), [])
        self.assertTrue(v(**{**edit, "aspect_ratio": "9:16"}))
        self.assertTrue(v(**{**edit, "duration": 4}))
        self.assertTrue(v(**{**edit, "reference_video_urls": [], "reference_image_urls": ["i"]}))

    def test_pricing_reference_video_billing_auto_duration_and_staleness(self):
        e = lambda **kw: registry.estimate_video_credits(self.reg, "seedance-2.5", **kw)[0]  # noqa: E731
        self.assertEqual(e(resolution="480p", duration=30)["credits"], 540)          # 18 x 30
        self.assertEqual(e(resolution="480p", duration=30, ref_video_seconds=3)["credits"], 389.4)  # 11.8 x (30 + 3)
        self.assertEqual(e(resolution="480p", duration=-1)["credits"], 540)          # auto: reserve the maximum
        self.assertEqual(e(resolution="720p", duration=10)["credits"], 420)
        self.assertIsNone(e(resolution="8k", duration=10))
        old = json.loads(json.dumps(self.reg))
        old["models"]["seedance-2.5"]["pricing"]["verified_on"] = "2025-01-01"
        est, why = registry.estimate_video_credits(old, "seedance-2.5", resolution="480p", duration=10)
        self.assertIsNone(est)
        self.assertIn("re-verify", why)
        self.assertFalse(registry.profile(old, "seedance-2.5")["verified"])

    def test_flash_is_never_substituted(self):
        with self.assertRaises(registry.RegistryError):
            registry.model(self.reg, "seedance-2.5-flash")


# ============================================================================== credentials and transport safety
class CredentialsAndTransport(ProviderBase):
    def test_missing_invalid_and_redacted_credentials(self):
        with self.assertRaises(credentials.CredentialError):
            credentials.load_key(self.root, {})
        (self.root / ".env").write_text(f"REVANA_API_KEY={KEY}\n", encoding="utf-8")
        self.assertEqual(credentials.load_key(self.root, {}), KEY)
        st = credentials.key_status(self.root, {})
        self.assertNotIn(KEY, json.dumps(st))
        msg = credentials.redact(f"Bearer {KEY} https://x.revana.si/f.mp4?token=abc", [KEY])
        self.assertNotIn(KEY, msg)
        self.assertNotIn("token=abc", msg)
        with self.assertRaises(credentials.CredentialError):
            credentials.store_key(self.root, "short")
        c = RevanaClient(FakeRevana(self.root), "wrong-key-0000000000000", registry.load(self.root))
        with self.assertRaises(Exception) as cm:
            c.credits()
        self.assertIn("401", str(cm.exception))
        self.assertNotIn("wrong-key", str(cm.exception))

    def test_set_key_refuses_non_interactive(self):
        import io
        with self.assertRaises(credentials.CredentialError) as cm:
            credentials.interactive_set_key(self.root, stdin=io.StringIO(""))
        self.assertEqual(cm.exception.code, "NOT_INTERACTIVE")

    def test_storing_one_key_keeps_the_other(self):
        credentials.store_key(self.root, KEY)
        credentials.store_key(self.root, "openai-test-key-000000", credentials.OPENAI_KEY_NAME)
        self.assertEqual(credentials.load_key(self.root, {}), KEY)
        self.assertEqual(credentials.load_key(self.root, {}, credentials.OPENAI_KEY_NAME), "openai-test-key-000000")

    def test_transport_refuses_unauthorized_destinations_before_connecting(self):
        t = HttpTransport(["api.revana.si"], ["api.revana.si"])
        for url in ("https://evil.example/api", "http://api.revana.si/x", "https://api.revana.si.evil.example/x"):
            with self.assertRaises(TransportError) as cm:
                t.request_json("GET", url, key=KEY)
            self.assertIs(cm.exception.sent, False)
        with self.assertRaises(TransportError):
            t.download("https://cdn.unknown-host.example/v.mp4", self.root / "x.mp4", max_bytes=10)

    def test_rate_limiter_waits(self):
        now, slept = [0.0], []
        rl = RateLimiter(2, 10, clock=lambda: now[0], sleep=lambda s: (slept.append(s), now.__setitem__(0, now[0] + s)))
        for _ in range(3):
            rl.wait()
        self.assertEqual(len(slept), 1)
        self.assertGreater(slept[0], 9)


# ============================================================================== end-to-end through the real pipeline
class EndToEnd(ProviderBase):
    def test_simulated_production_request_end_to_end(self):
        p = self.ready("e2e")
        fake = FakeRevana(self.root)
        prov = self.provider(fake)
        self.assertEqual(evaluate(self.studio, p, 1, provider=prov, params={
            "brief_sha256": self.brief(p, 1, prov)["brief_sha256"]}).failures, [])
        v = self.gen(p, 1, prov)
        self.assertEqual(v, 1)
        t = self.studio.conn.execute("SELECT * FROM provider_tasks WHERE project=?", (p,)).fetchone()
        self.assertEqual((t["state"], t["mode"], fake.creates), ("downloaded", "multimodal_reference", 1))
        body = fake.tasks["task0001"]["body"]
        self.assertEqual((body["model"], body["input"]["resolution"], body["input"]["aspect_ratio"]),
                         ("seedance-2.5", "480p", "9:16"))
        self.assertTrue(all(u.startswith(API) for u in body["input"]["image_urls"]))
        self.assertNotIn("local:", json.dumps(body))
        tech = json.loads(t["technical_json"])
        self.assertTrue(tech["passed"], tech)
        tx = self.studio.conn.execute("SELECT * FROM budget_transactions WHERE id=?", (t["transaction_id"],)).fetchone()
        self.assertEqual((tx["status"], tx["actual_micro"] / 1e6, tx["external_task_id"]), ("completed", 280.0, "task0001"))
        g = self.studio.conn.execute("SELECT * FROM generation_records WHERE project=?", (p,)).fetchone()
        self.assertIn("task0001", g["notes"])
        self.assertEqual(g["outcome"], "generated")
        self.assertEqual(self.studio.segments.get(p, 1).state, "GENERATED", "never approved automatically")
        # every reference upload only touched the selected files
        self.assertEqual(fake.uploads, len(body["input"]["image_urls"])
                         + len(body["input"].get("audio_urls") or []))   # + voice samples (OD-023)
        # reuse: a second request reuses the still-valid upload instead of uploading again
        from studio.revana.uploads import ensure_uploaded
        slot = {"ref": "AST_CHARSHEET_V1", "source": "asset", "media": "image", "field": "reference_image_urls",
                "type": "character_sheet"}
        _, _, reused = ensure_uploaded(self.studio, prov._client(), prov.reg, p, slot, model=prov.model)
        self.assertTrue(reused)

    def test_polling_backoff_is_bounded(self):
        p = self.ready("poll")
        fake = FakeRevana(self.root, states=("queued",) * 4 + ("running",) * 6 + ("succeeded",))
        self.gen(p, 1, self.provider(fake, poll_initial=5, poll_max=30))
        waits = [s for s in self.sleeps if s >= 5]
        self.assertEqual(waits, sorted(waits))
        self.assertLessEqual(max(waits), 30)

    def test_expired_upload_reference_is_refreshed(self):
        p = self.ready("exp")
        fake = FakeRevana(self.root)
        prov = self.provider(fake)
        from studio.revana.uploads import ensure_uploaded
        slot = {"ref": "AST_CHARSHEET_V1", "source": "asset", "media": "image", "field": "reference_image_urls",
                "type": "character_sheet"}
        ensure_uploaded(self.studio, prov._client(), prov.reg, p, slot, model=prov.model)
        later = datetime.fromisoformat(self.studio.now_iso()) + timedelta(days=14, hours=-1)
        _, _, reused = ensure_uploaded(self.studio, prov._client(), prov.reg, p, slot, model=prov.model, now=later)
        self.assertFalse(reused, "within 3 h of the 14-day deletion: upload again")
        self.assertEqual(fake.uploads, 2)


class FailuresAndRecovery(ProviderBase):
    def test_missing_credentials_fails_safely_before_sending(self):
        p = self.ready("nokey")
        fake = FakeRevana(self.root)
        prov = RevanaVideoProvider(self.studio, transport=fake, sleep=self.sleep, clock=self.clock)  # no key anywhere
        self.assertBlocked(GenerationFailed, "GENERATION_FAILED", self.gen, p, 1, prov)
        self.assertEqual(fake.creates, 0)
        tx = self.studio.conn.execute("SELECT * FROM budget_transactions ORDER BY id DESC").fetchone()
        self.assertEqual((tx["status"], tx["actual_micro"]), ("failed", 0))

    def test_documented_rejections_insufficient_credits_and_http200_errors(self):
        for code in (402, 401, 422, 429):
            p = self.ready(f"rej{code}")
            fake = FakeRevana(self.root, create=(code,))
            self.assertBlocked(GenerationFailed, "GENERATION_FAILED", self.gen, p, 1, self.provider(fake))
            t = self.studio.conn.execute("SELECT state, error_code FROM provider_tasks WHERE project=?", (p,)).fetchone()
            self.assertEqual((t["state"], t["error_code"]), ("rejected", str(code)))
            self.assertEqual(self.studio.segments.get(p, 1).state, "FAILED")

    def test_provider_task_failure_is_reconciled_at_zero(self):
        p = self.ready("fail")
        fake = FakeRevana(self.root, states=("running", "failed"))
        self.assertBlocked(GenerationFailed, "GENERATION_FAILED", self.gen, p, 1, self.provider(fake))
        tx = self.studio.conn.execute("SELECT * FROM budget_transactions ORDER BY id DESC").fetchone()
        self.assertEqual((tx["status"], tx["actual_micro"]), ("failed", 0))
        g = self.studio.conn.execute("SELECT outcome FROM generation_records WHERE project=?", (p,)).fetchone()
        self.assertEqual(g["outcome"], "failed")

    def test_ambiguous_submission_is_never_resubmitted(self):
        for script in ("timeout", "malformed", "no_task_id", 500):
            p = self.ready(f"amb{script}")
            fake = FakeRevana(self.root, create=(script,))
            prov = self.provider(fake)
            self.assertBlocked(GenerationPending, "SUBMISSION_UNCERTAIN", self.gen, p, 1, prov)
            t = self.studio.conn.execute("SELECT * FROM provider_tasks WHERE project=?", (p,)).fetchone()
            self.assertEqual(t["state"], "uncertain")
            tx = self.studio.conn.execute("SELECT status FROM budget_transactions WHERE id=?", (t["transaction_id"],)).fetchone()
            self.assertEqual(tx["status"], "submitted", "credits stay reserved until reconciled")
            self.assertEqual(self.studio.segments.get(p, 1).state, "GENERATING")
            with self.assertRaises(GateBlocked):        # no second paid task for the same segment
                self.gen(p, 1, prov)
            self.assertEqual(fake.creates, 1)
            self.assertBlocked(GenerationPending, "SUBMISSION_UNCERTAIN", resume_generation, self.studio, prov, p, 1)
            with self.assertRaises(HumanConfirmationError):
                T.reconcile_uncertain(self.studio, t["uid"], None, not_submitted=True)
            T.reconcile_uncertain(self.studio, t["uid"], simulate_owner(T.reconcile_subject(t["uid"], "not_submitted", None)),
                                  not_submitted=True)
            self.assertEqual(self.studio.segments.get(p, 1).state, "FAILED")

    def test_uncertain_found_by_owner_resumes_monitoring(self):
        p = self.ready("found")
        fake = FakeRevana(self.root, create=("timeout",))
        prov = self.provider(fake)
        self.assertBlocked(GenerationPending, "SUBMISSION_UNCERTAIN", self.gen, p, 1, prov)
        fake.tasks["taskOWNER"] = {"body": {"model": "seedance-2.5", "input": {"duration": 15}},
                                   "polls": ["succeeded"]}
        t = self.studio.conn.execute("SELECT uid FROM provider_tasks WHERE project=?", (p,)).fetchone()
        T.reconcile_uncertain(self.studio, t["uid"], simulate_owner(T.reconcile_subject(t["uid"], "found", "taskOWNER")),
                              found_task_id="taskOWNER")
        fake.clip_seconds = json.loads(T.get(self.studio, t["uid"])["request_json"])["input"]["duration"]
        self.assertEqual(resume_generation(self.studio, prov, p, 1), 1)
        self.assertEqual(fake.creates, 1)

    def test_interrupted_polling_recovers_after_restart(self):
        p = self.ready("restart")
        fake = FakeRevana(self.root, states=("running",) * 50 + ("succeeded",))
        self.assertBlocked(GenerationPending, "GENERATION_PENDING", self.gen, p, 1, self.provider(fake, max_wait_seconds=30))
        t = self.studio.conn.execute("SELECT state FROM provider_tasks WHERE project=?", (p,)).fetchone()
        self.assertEqual(t["state"], "timed_out")
        self.restart()   # Claude Code / computer restart: state lives in the database
        fake.tasks["task0001"]["polls"] = ["succeeded"]
        prov = self.provider(fake)
        self.assertEqual(resume_generation(self.studio, prov, p, 1), 1)
        self.assertEqual(fake.creates, 1)

    def test_expired_result_url_and_corrupt_download_are_retried_not_lost(self):
        p = self.ready("dl")
        fake = FakeRevana(self.root, download_fail=1)
        self.assertBlocked(GenerationPending, "GENERATION_PENDING", self.gen, p, 1, self.provider(fake))
        self.assertEqual(self.studio.conn.execute("SELECT state FROM provider_tasks").fetchone()["state"], "download_failed")
        fake.corrupt = 1
        self.assertBlocked(GenerationPending, "GENERATION_PENDING", resume_generation, self.studio, self.provider(fake), p, 1)
        self.assertTrue(list((self.root / "projects" / p / "footage").rglob("*.corrupt")), "corrupt file quarantined")
        self.assertEqual(resume_generation(self.studio, self.provider(fake), p, 1), 1)
        self.assertEqual(fake.creates, 1, "the paid task was never resubmitted")

    def test_wrong_resolution_or_duration_is_recorded_not_approved(self):
        p = self.ready("tech")
        fake = FakeRevana(self.root, clip_size=(360, 640), clip_seconds=4)
        self.gen(p, 1, self.provider(fake))
        tech = json.loads(self.studio.conn.execute("SELECT technical_json FROM provider_tasks").fetchone()["technical_json"])
        self.assertFalse(tech["passed"])
        self.assertTrue(any("short side" in i for i in tech["issues"]))
        self.assertTrue(any("duration" in i for i in tech["issues"]))
        self.assertEqual(self.studio.segments.get(p, 1).state, "GENERATED")

    def test_malformed_status_responses_keep_polling(self):
        p = self.ready("malst")
        fake = FakeRevana(self.root, states=("malformed", "running", "succeeded"))
        self.assertEqual(self.gen(p, 1, self.provider(fake)), 1)


class GuardsStillApply(ProviderBase):
    def test_budget_limit_blocks_before_anything_is_sent(self):
        p = self.ready("budget")
        self.enable_budget(max_credits_per_request=50)
        fake = FakeRevana(self.root)
        self.assertBlocked(BudgetBlocked, "OVER_REQUEST_LIMIT", self.gen, p, 1, self.provider(fake))
        self.assertEqual((fake.creates, fake.uploads), (0, 0))

    def test_paid_generation_disabled_by_default(self):
        p = self.ready("off")
        self.enable_budget(paid_generation_enabled=False)  # not the live config, which the owner may have enabled
        fake = FakeRevana(self.root)
        self.assertBlocked(BudgetBlocked, "PAID_DISABLED", self.gen, p, 1, self.provider(fake))
        self.assertEqual(fake.creates, 0)

    def test_segment_too_long_for_the_model_is_blocked_not_cut(self):
        p = self.ready("long", split=False)      # SEG01 is 30.5 s in the plan
        fake = FakeRevana(self.root)
        prov = self.provider(fake)
        fails = {c["check"]: c["detail"] for c in evaluate(self.studio, p, 1, provider=prov, params={
            "brief_sha256": self.brief(p, 1, prov)["brief_sha256"]}).failures}
        self.assertIn("provider_request", fails)
        self.assertIn("at most 30s", fails["provider_request"])
        self.assertEqual(fake.creates, 0)

    def test_previous_approval_and_plan_approval_still_required(self):
        p = self.ready("prev")
        fake = FakeRevana(self.root)
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.gen, p, 2, self.provider(fake))

    def test_repair_requests_need_scope_and_are_isolated(self):
        p = self.ready("rep")
        from studio.revana.request import build_video_request
        b = self.brief(p, 1, self.provider(FakeRevana(self.root)))
        r = build_video_request(self.root, p, 1, brief_sha256=b["brief_sha256"], category="shot_repair")
        self.assertTrue(any("must name" in c for c in r["conflicts"]))
        r = build_video_request(self.root, p, 1, brief_sha256=b["brief_sha256"], category="shot_repair",
                                repair_scope={"shot_ids": ["S02"]})
        # Phase 9 (owner-approved): repairs are buildable only from a complete stored repair plan
        self.assertTrue(any("'interval'" in c for c in r["conflicts"]))
        self.assertTrue(any("'plan_uid'" in c for c in r["conflicts"]))

    def test_approved_footage_is_never_overwritten(self):
        p = self.ready("prot")
        fake = FakeRevana(self.root)
        prov = self.provider(fake)
        self.gen(p, 1, prov)
        out = self.studio.segments.footage_path(p, 1, 1)
        from studio.providers import ProviderFailure
        with self.assertRaises(ProviderFailure):
            prov._finish(self.studio.conn.execute("SELECT uid FROM provider_tasks").fetchone()["uid"], out)

    def test_no_other_code_calls_the_billable_endpoint(self):
        for py in (ROOT / "tools").rglob("*.py"):
            if py.name in ("provider.py", "client.py") and py.parent.name == "revana":
                continue
            text = py.read_text(encoding="utf-8")
            self.assertNotIn("create_task(", text, f"{py} calls create_task directly")


class ImageAssets(ProviderBase):
    def test_character_sheet_generation_is_gated_budgeted_and_unapproved(self):
        p = self.ready("img", split=False)
        fake = FakeRevana(self.root, consumed=27.45)

        def dl(url, dest, **kw):
            from helpers import make_png
            Path(dest).write_bytes(make_png(768, 1024))
            return 1
        fake.download = dl
        prov = RevanaImageProvider(self.studio, transport=fake, key_loader=lambda: KEY, sleep=self.sleep, clock=self.clock)
        new_id = generate_reference_asset(self.studio, prov, p, "AST_CHARSHEET_GEN", model="nano-banana-pro",
                                          params={"prompt": "SYNTHETIC character sheet: two characters, front/side views",
                                                  "resolution": "2K", "aspect_ratio": "3:4",
                                                  "input_asset_ids": ["AST_CHARSHEET_V1"]})
        man = json.loads((self.root / "projects" / p / "assets" / "manifest.json").read_text(encoding="utf-8"))
        a = next(x for x in man["assets"] if x["asset_id"] == new_id)
        self.assertEqual(a["approval_status"], "pending")
        tx = self.studio.conn.execute("SELECT * FROM budget_transactions ORDER BY id DESC").fetchone()
        self.assertEqual((tx["status"], tx["estimated_micro"] / 1e6), ("completed", 8.0))

    def test_image_size_of_a_jpeg_with_long_metadata(self):
        from studio.revana.uploads import image_size
        meta = b"\xff\xeb" + (65535).to_bytes(2, "big") + b"\x00" * 65533
        size = b"\xff\xc0\x00\x11\x08" + (1536).to_bytes(2, "big") + (2752).to_bytes(2, "big") + b"\x00" * 10
        f = self.root / "long.jpg"
        f.write_bytes(b"\xff\xd8" + meta * 2 + size + b"\xff\xd9")
        self.assertEqual(image_size(f), (2752, 1536))

    def test_late_image_is_resumed_without_a_second_submission(self):
        from helpers import make_png
        from studio.errors import GenerationPending
        from studio.pipeline import resume_reference_asset
        p = self.ready("img", split=False)
        fake = FakeRevana(self.root, consumed=8.0)
        fake.download = lambda url, dest, **kw: Path(dest).write_bytes(make_png(768, 1024)[:-20]) or 1  # first try fails
        prov = RevanaImageProvider(self.studio, transport=fake, key_loader=lambda: KEY, sleep=self.sleep, clock=self.clock)
        params = {"prompt": "SYNTHETIC sheet", "resolution": "2K", "aspect_ratio": "3:4",
                  "input_asset_ids": ["AST_CHARSHEET_V1"]}
        with self.assertRaises(GenerationPending):
            generate_reference_asset(self.studio, prov, p, "AST_CHARSHEET_GEN", model="nano-banana-pro", params=params)
        uid = self.studio.conn.execute("SELECT uid FROM provider_tasks").fetchone()["uid"]
        fake.download = lambda url, dest, **kw: Path(dest).write_bytes(make_png(768, 1024)) or 1
        new_id = resume_reference_asset(self.studio, prov, uid, params=params, purpose="SYNTHETIC")
        man = json.loads((self.root / "projects" / p / "assets" / "manifest.json").read_text(encoding="utf-8"))
        a = next(x for x in man["assets"] if x["asset_id"] == new_id)
        self.assertEqual((a["approval_status"], a["derived_from"]), ("pending", "AST_CHARSHEET_V1"))
        self.assertEqual(len(fake.tasks), 1)
        txs = self.studio.conn.execute("SELECT status FROM budget_transactions").fetchall()
        self.assertEqual([x["status"] for x in txs], ["completed"])

    def test_truncated_image_download_is_quarantined_not_registered(self):
        from helpers import make_png
        from studio.errors import GenerationPending
        p = self.ready("img", split=False)
        fake = FakeRevana(self.root, consumed=18.0)
        fake.download = lambda url, dest, **kw: Path(dest).write_bytes(make_png(768, 1024)[:-20]) or 1  # cut-off
        prov = RevanaImageProvider(self.studio, transport=fake, key_loader=lambda: KEY, sleep=self.sleep, clock=self.clock)
        with self.assertRaises(GenerationPending):
            generate_reference_asset(self.studio, prov, p, "AST_CHARSHEET_GEN", model="nano-banana-pro",
                                     params={"prompt": "SYNTHETIC sheet", "resolution": "2K", "aspect_ratio": "3:4",
                                             "input_asset_ids": ["AST_CHARSHEET_V1"]})
        self.assertEqual(self.studio.conn.execute("SELECT state FROM provider_tasks").fetchone()["state"], "download_failed")
        self.assertTrue(list((self.root / "projects" / p).rglob("*.corrupt")))


class MusicAssets(ProviderBase):
    def test_music_generation_is_gated_budgeted_and_downloads_every_variation(self):
        from studio.revana.provider import RevanaMusicProvider
        from studio.pipeline import generate_music
        p = self.ready("mus", split=False)
        fake = FakeRevana(self.root, consumed=11.6)

        def dl(url, dest, **kw):
            Path(dest).write_bytes(b"ID3" + b"\x00" * 60_000)
            return 60_003
        fake.download = dl
        prov = RevanaMusicProvider(self.studio, transport=fake, key_loader=lambda: KEY, sleep=self.sleep, clock=self.clock)
        files = generate_music(self.studio, prov, p, "bgm", model="suno-v6",
                               params={"title": "SYNTHETIC bed", "style": "upbeat instrumental", "duration": 60})
        self.assertEqual([f.name for f in files], ["bgm-v1-1.mp3"])
        body = next(iter(fake.tasks.values()))["body"]
        self.assertEqual((body["model"], body["input"]["instrumental"], body["input"]["duration"], body["max_cost_usd"]),
                         ("suno-v6", True, 60, 0.06))
        tx = self.studio.conn.execute("SELECT * FROM budget_transactions ORDER BY id DESC").fetchone()
        self.assertEqual((tx["status"], tx["estimated_micro"] / 1e6), ("completed", 11.6))

    def test_speech_sample_uses_the_preset_voice_id_and_prices_per_character(self):
        from studio.revana.provider import RevanaSpeechProvider
        from studio.pipeline import generate_music
        p = self.ready("tts", split=False)
        fake = FakeRevana(self.root, consumed=0.56)

        def dl(url, dest, **kw):
            Path(dest).write_bytes(b"ID3" + bytes(60_000))
            return 60_003
        fake.download = dl
        prov = RevanaSpeechProvider(self.studio, transport=fake, key_loader=lambda: KEY, sleep=self.sleep, clock=self.clock)
        files = generate_music(self.studio, prov, p, "robert-brian", model=prov.model, subdir="speech",
                               params={"text": "x" * 50, "voice": "Brian"})
        self.assertEqual([f.parent.parent.name for f in files], ["speech"])
        body = next(iter(fake.tasks.values()))["body"]
        self.assertEqual(body["input"]["voice"], "nPczCjzI2devNBz1zQrb")
        from studio.providers import GenerationRequest
        self.assertEqual(prov.estimate_cost(GenerationRequest(p, 0, 1, prov.model, {"text": "x" * 1000, "voice": "Brian"})), 42.0)
        self.assertIsNone(prov.estimate_cost(GenerationRequest(p, 0, 1, prov.model, {"text": "x", "voice": "Nobody"})))
        self.assertIsNone(prov.estimate_cost(GenerationRequest(p, 0, 1, prov.model, {"text": "x", "voice": "Brian", "stability": 0.5})))

    def test_audio_separation_uploads_the_asset_and_names_each_file(self):
        import hashlib
        import wave
        from studio.revana.provider import RevanaSeparationProvider
        from studio.pipeline import separate_audio
        p = self.ready("sep", split=False)
        pdir = self.root / "projects" / p
        src = pdir / "inputs" / "SYNTHETIC-mix.wav"
        src.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(src), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\x00\x00" * 8000 * 61)
        man = json.loads((pdir / "assets" / "manifest.json").read_text(encoding="utf-8"))
        man["assets"].append({"asset_id": "AST_MIX", "type": "audio", "path": "inputs/SYNTHETIC-mix.wav",
                              "sha256": hashlib.sha256(src.read_bytes()).hexdigest(), "version": 1, "source": "owner",
                              "permission_to_use": "granted", "approval_status": "not_required", "purpose": "test",
                              "derived_from": None, "role": None})
        (pdir / "assets" / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
        fake = FakeRevana(self.root, consumed=14)
        fake.stems = ["vocals", "instrumental"]

        def dl(url, dest, **kw):
            Path(dest).write_bytes(b"RIFF" + b"\x00" * 2000)
            return 2004
        fake.download = dl
        prov = RevanaSeparationProvider(self.studio, transport=fake, key_loader=lambda: KEY, sleep=self.sleep, clock=self.clock)
        files = separate_audio(self.studio, prov, p, "mix", model=prov.model, params={"input_asset_id": "AST_MIX"})
        self.assertEqual([f.name for f in files], ["mix-v1-instrumental.wav", "mix-v1-vocals.wav"])
        body = next(iter(fake.tasks.values()))["body"]
        self.assertEqual(sorted(body["input"]), ["audio_url"])
        self.assertEqual(fake.uploads, 1)
        tx = self.studio.conn.execute("SELECT * FROM budget_transactions ORDER BY id DESC").fetchone()
        self.assertEqual((tx["status"], tx["estimated_micro"] / 1e6), ("completed", 14.0))

    def test_upscale_uploads_a_project_clip_prices_per_second_and_saves_the_mp4(self):
        from studio.revana.provider import RevanaUpscaleProvider
        from studio.pipeline import upscale_video
        from studio.providers import GenerationRequest
        p = self.ready("up", split=False)
        pdir = self.root / "projects" / p
        src = pdir / "outputs" / "edited-clips" / "01.mp4"
        src.parent.mkdir(parents=True, exist_ok=True)
        make_test_clip(src, seconds=4, size="480x854")
        fake = FakeRevana(self.root, consumed=6.0)
        fake.clip_seconds, fake.clip_size = 4, (1080, 1920)
        prov = RevanaUpscaleProvider(self.studio, transport=fake, key_loader=lambda: KEY, sleep=self.sleep, clock=self.clock)
        self.assertIsNone(prov.estimate_cost(GenerationRequest(p, 0, 1, prov.model, {"input_path": "../outside.mp4"})))
        self.assertIsNone(prov.estimate_cost(GenerationRequest(p, 0, 1, prov.model,
                                                               {"input_path": "outputs/edited-clips/01.mp4", "resolution": "720p"})))
        out = upscale_video(self.studio, prov, p, "01", model=prov.model,
                            params={"input_path": "outputs/edited-clips/01.mp4", "resolution": "1080p"})
        self.assertEqual(out.name, "01-v1.mp4")
        body = next(iter(fake.tasks.values()))["body"]
        self.assertEqual((body["model"], sorted(body["input"])), ("video-upscaler", ["resolution", "video_url"]))
        tx = self.studio.conn.execute("SELECT * FROM budget_transactions ORDER BY id DESC").fetchone()
        self.assertEqual(tx["status"], "completed")
        self.assertIn(tx["estimated_micro"] / 1e6, (12, 15))   # 3 credits/s, rounded up to whole seconds

    def test_voice_take_needs_a_valid_voice_sample_then_uploads_it_and_saves_an_mp4(self):
        import hashlib
        import wave
        from studio.continuity.approvals import asset_subject, decide_asset
        from studio.revana.provider import RevanaVoiceTakeProvider
        from studio.pipeline import generate_music
        from studio.providers import GenerationRequest
        p = self.ready("vt", split=False)
        pdir = self.root / "projects" / p
        src = pdir / "inputs" / "SYNTHETIC-voice.wav"
        src.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(src), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000), w.writeframes(b"\x00\x01" * 16000 * 3)
        sha = hashlib.sha256(src.read_bytes()).hexdigest()
        man = json.loads((pdir / "assets" / "manifest.json").read_text(encoding="utf-8"))
        man["assets"].append({"asset_id": "AST_VOICE_T", "type": "voice_sample", "path": "inputs/SYNTHETIC-voice.wav",
                              "sha256": sha, "version": 1, "source": "owner", "permission_to_use": "granted",
                              "approval_status": "pending", "purpose": "test", "derived_from": None, "role": None})
        (pdir / "assets" / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
        fake = FakeRevana(self.root, consumed=280)   # its download makes a real test clip of the requested length
        prov = RevanaVoiceTakeProvider(self.studio, transport=fake, key_loader=lambda: KEY, sleep=self.sleep, clock=self.clock)
        params = {"title": "narr", "prompt": "She says: \"Hello there.\"", "duration": 10, "voice_asset_ids": ["AST_VOICE_T"]}
        req = GenerationRequest(p, 0, 1, prov.model, params)
        self.assertIsNone(prov.estimate_cost(req))                 # an unapproved voice sample never leaves the computer
        decide_asset(self.studio, p, "AST_VOICE_T", simulate_owner(asset_subject(p, "AST_VOICE_T", sha, "approved")))
        self.assertEqual(prov.estimate_cost(req), 180.0)           # 18 credits/s x 10 s at 480p
        files = generate_music(self.studio, prov, p, "narr", model=prov.model, params=params, subdir="speech", ext="mp4")
        self.assertEqual([f.name for f in files], ["narr-v1-1.mp4"])
        body = next(iter(fake.tasks.values()))["body"]
        self.assertTrue(body["input"]["audio_urls"][0].startswith("https://"))
        self.assertEqual((body["input"]["resolution"], body["input"]["aspect_ratio"]), ("480p", "9:16"))
        # a take still running when the wait runs out is resumed (downloaded, never resubmitted) and its budget closed
        from studio.errors import GenerationPending
        from studio.pipeline import resume_music
        fake.states = ("running",) * 5 + ("succeeded",)
        slow = RevanaVoiceTakeProvider(self.studio, transport=fake, key_loader=lambda: KEY, sleep=self.sleep, clock=self.clock,
                                    max_wait_seconds=1)
        with self.assertRaises(GenerationPending):
            generate_music(self.studio, slow, p, "narr", model=slow.model, params=params, subdir="speech", ext="mp4")
        uid = self.studio.conn.execute("SELECT uid FROM provider_tasks ORDER BY id DESC").fetchone()["uid"]
        out = pdir / "outputs" / "speech" / "revana" / "narr-v2.mp4"
        res = resume_music(self.studio, RevanaVoiceTakeProvider(self.studio, transport=fake, key_loader=lambda: KEY,
                                                              sleep=self.sleep, clock=self.clock), uid, out)
        self.assertEqual(res.file_path.name, "narr-v2-1.mp4")
        self.assertEqual(fake.creates, 2)
        tx = self.studio.conn.execute("SELECT status FROM budget_transactions ORDER BY id DESC").fetchone()
        self.assertEqual(tx["status"], "completed")

    def test_invalid_music_request_is_never_priced(self):
        from studio.revana.provider import RevanaMusicProvider
        from studio.providers import GenerationRequest
        prov = RevanaMusicProvider(self.studio, transport=FakeRevana(self.root), key_loader=lambda: KEY)
        self.assertIsNone(prov.estimate_cost(GenerationRequest("x", 0, 1, "suno-v6", {"title": "t", "style": ""})))
        self.assertIsNone(prov.estimate_cost(GenerationRequest("x", 0, 1, "suno-v6", {"title": "t", "style": "s",
                                                                                         "duration": 500})))


# ============================================================================== Phase 7 fixes: reviews and claims
class ReviewFindings(ProviderBase):
    def test_unresolved_resolved_protected_and_stale_findings(self):
        p = self.ready("rev", split=False)
        sha = findings_status(self.studio, p)["plan_sha256"]
        uid = record_continuity_review(self.studio, p, subject="plan", subject_sha256=sha, reviewer_type="ai_independent",
                                       reviewer_id="t", result="issues", synthetic=True, findings={"findings": [
                                           {"ref": "S10->S11", "severity": "MAJOR", "issue": "must-match says Maya carries "
                                            "the tin but S11 opens with it on the counter"},
                                           {"ref": "L005", "severity": "MAJOR", "issue": "dialogue boundary splits a line"}]})
        st = findings_status(self.studio, p)
        self.assertEqual(len(st["open"]), 2)
        fails = {c["check"] for c in evaluate(self.studio, p, 1).failures}
        self.assertIn("review_findings", fails)
        reason = "SYNTHETIC: owner accepts the staging risk"
        key0, key1 = f"{uid}#0", f"{uid}#1"
        resolve_finding(self.studio, p, key0, simulate_owner(resolution_subject(p, key0, sha, "accepted_risk", reason)),
                        decision="accepted_risk", reason=reason)
        with self.assertRaises(Exception) as cm:      # protected (dialogue) cannot be waived
            resolve_finding(self.studio, p, key1, simulate_owner(resolution_subject(p, key1, sha, "accepted_risk", reason)),
                            decision="accepted_risk", reason=reason)
        self.assertIn("PROTECTED", str(cm.exception))
        self.assertEqual([x["key"] for x in findings_status(self.studio, p)["open"]], [key1])
        # stale: a new plan version invalidates old reviews; a NEW review is required
        f = self.root / "projects" / p / "plan" / "shot-plan.json"
        d = json.loads(f.read_text(encoding="utf-8"))
        d["risks"].append("fixed L005 boundary (test)")
        f.write_text(json.dumps(d), encoding="utf-8")
        st = findings_status(self.studio, p)
        self.assertEqual((st["continuity_reviews"], st["open"]), (0, []))
        self.assertIn("no independent continuity review", {c["check"]: c["detail"] for c in
                                                           evaluate(self.studio, p, 1).failures}["review_findings"])


class ClaimClearance(ProviderBase):
    def setUp(self):
        super().setUp()
        self.p = self.ready("clm", split=False)
        self.pdir = self.root / "projects" / self.p
        reg = self.pdir / "claims" / "register.json"
        d = json.loads(reg.read_text(encoding="utf-8"))
        d["claims"].append({"claim_id": "CLM-1", "line_ids": ["L003"], "text": "SYNTHETIC claim text",
                            "status": "approved_substantiated", "evidence_ref": None, "decided_by": None})
        reg.write_text(json.dumps(d), encoding="utf-8")
        ev = self.pdir / "inputs" / "SYNTHETIC-evidence.pdf"
        ev.write_bytes(b"%PDF synthetic evidence")
        man = json.loads((self.pdir / "assets" / "manifest.json").read_text(encoding="utf-8"))
        import hashlib
        man["assets"].append({"asset_id": "AST_EVID_1", "type": "claims_evidence", "path": "inputs/SYNTHETIC-evidence.pdf",
                              "sha256": hashlib.sha256(ev.read_bytes()).hexdigest(), "version": 1, "source": "owner",
                              "permission_to_use": "granted", "approval_status": "not_required", "purpose": "evidence",
                              "derived_from": None, "role": None})
        (self.pdir / "assets" / "manifest.json").write_text(json.dumps(man), encoding="utf-8")

    def test_file_status_alone_never_clears_and_owner_clearance_binds(self):
        from studio import claims_clearance as C
        ok, why = C.status(self.studio, self.p, "CLM-1")
        self.assertFalse(ok)
        self.assertIn("UNBACKED", why)
        with self.assertRaises(C.ClaimError):
            C.prepare(self.studio, self.p, "CLM-1", evidence_ids=[], role="compliance", authorizer="x", reference="y")
        with self.assertRaises(C.ClaimError):
            C.prepare(self.studio, self.p, "CLM-1", evidence_ids=["AST_EVID_1"], role="", authorizer="", reference="")
        kw = dict(evidence_ids=["AST_EVID_1"], role="compliance", authorizer="SYNTHETIC reviewer", reference="memo-1")
        subject, _ = C.prepare(self.studio, self.p, "CLM-1", **kw)
        C.decide(self.studio, self.p, "CLM-1", simulate_owner(subject), **kw)
        self.assertTrue(C.status(self.studio, self.p, "CLM-1")[0])
        ev = self.pdir / "inputs" / "SYNTHETIC-evidence.pdf"
        ev.write_bytes(b"%PDF edited")
        self.assertFalse(C.status(self.studio, self.p, "CLM-1")[0], "changed evidence makes the clearance stale")

    def test_one_code_clears_every_open_claim_but_never_a_prohibited_one(self):
        from studio import claims_clearance as C
        reg = self.pdir / "claims" / "register.json"
        d = json.loads(reg.read_text(encoding="utf-8"))
        d["claims"][-1]["status"] = "needs_compliance_review"
        d["claims"] += [{**d["claims"][-1], "claim_id": "CLM-2", "text": "SYNTHETIC second claim"},
                        {**d["claims"][-1], "claim_id": "CLM-3", "status": "prohibited"}]
        reg.write_text(json.dumps(d), encoding="utf-8")
        before = (self.pdir / "assets" / "manifest.json").read_bytes()
        subject, plan = C.prepare_all(self.studio, self.p)
        self.assertNotIn("CLM-3", [c["claim_id"] for c in plan["claims"]])
        with self.assertRaises(Exception):
            C.decide_all(self.studio, self.p, None)
        with self.assertRaises(Exception):
            C.decide_all(self.studio, self.p, simulate_owner(subject + "x"))
        self.assertEqual(before, (self.pdir / "assets" / "manifest.json").read_bytes(), "nothing is written without the code")
        self.assertFalse(C.status(self.studio, self.p, "CLM-2")[0])
        self.assertIn("CLM-2", C.decide_all(self.studio, self.p, simulate_owner(subject)))
        for cid, want in (("CLM-1", True), ("CLM-2", True), ("CLM-3", False)):
            self.assertEqual(C.status(self.studio, self.p, cid)[0], want, cid)
        self.assertEqual(C.prepare_all(self.studio, self.p), (None, None))
        d = json.loads(reg.read_text(encoding="utf-8"))          # a changed claim needs a new confirmation; the others stay cleared
        next(c for c in d["claims"] if c["claim_id"] == "CLM-2")["text"] = "SYNTHETIC changed"
        reg.write_text(json.dumps(d), encoding="utf-8")
        subject, plan = C.prepare_all(self.studio, self.p)
        self.assertEqual([c["claim_id"] for c in plan["claims"]], ["CLM-2"])
        import types
        from unittest import mock
        from studio import cli_continuity
        shown = []
        with mock.patch.object(cli_continuity, "confirm_in_terminal", lambda subj, desc: shown.append(desc) or simulate_owner(subj)), \
                mock.patch("builtins.print", lambda *a: shown.append(" ".join(map(str, a)))):
            cli_continuity.cmd_claims_clear_all(self.studio, types.SimpleNamespace(project=self.p))
        self.assertIn("SYNTHETIC changed", shown[0])             # the person sees the claim before typing the code
        self.assertIn("1 claim(s) cleared", shown[-1])
        self.assertTrue(all(C.status(self.studio, self.p, c)[0] for c in ("CLM-1", "CLM-2")))

    def test_prohibited_claim_cannot_be_cleared(self):
        from studio import claims_clearance as C
        reg = self.pdir / "claims" / "register.json"
        d = json.loads(reg.read_text(encoding="utf-8"))
        d["claims"][-1]["status"] = "prohibited"
        reg.write_text(json.dumps(d), encoding="utf-8")
        with self.assertRaises(C.ClaimError):
            C.prepare(self.studio, self.p, "CLM-1", evidence_ids=["AST_EVID_1"], role="legal", authorizer="x",
                      reference="y")


if __name__ == "__main__":
    unittest.main()


class FlexibleReferences(unittest.TestCase):
    """Phase 7 limitation fixed: the previous segment is chosen by relevance, never banned and never automatic."""

    def setUp(self):
        from test_continuity_engine import demo
        self.plan, self.ledger = demo()
        self.man = json.loads((ROOT / "examples" / "demo-studio" / "projects" / "synthetic-hearthstone-sunday" / "assets" /
                               "manifest.json").read_text(encoding="utf-8"))
        self.ok = {a["asset_id"]: (True, "") for a in self.man["assets"]}
        self.prev = {"ref": "footage/seg-01/v1.mp4", "sha256": "f" * 64, "duration": 14.0}
        self.obs = {"evidence": [{"id": "F", "method": "frame_inspection", "ref": "derived/continuity/last.png"}]}

    def sel(self, cls, seg_patch=None, profile=None, contract=None):
        from studio.continuity.references import select
        plan = json.loads(json.dumps(self.plan))
        if seg_patch:
            plan["segments"][1].update(seg_patch)
        return select(plan, self.man, 2, incoming_class=cls, prev_observation=self.obs, asset_valid=self.ok,
                      profile=profile or {"verified": True}, prev_footage=self.prev, incoming_contract=contract)

    def types(self, r):
        return {x["type"] for x in r["selected"]}

    def test_cut_on_action_gets_frame_and_short_excerpt_not_whole_segment(self):
        r = self.sel("cut_on_action")
        self.assertIn("ending_frame", self.types(r))
        self.assertIn("preceding_excerpt", self.types(r))
        self.assertNotIn("preceding_segment", self.types(r))
        self.assertEqual(r["media_seconds"]["video"], 3.0)

    def test_location_image_excluded_by_every_shot_is_not_attached(self):
        # Robert SEG24 v1: an image every shot excluded (env_refs_only) was still attached and changed the room
        from studio.continuity.references import select
        plan = json.loads(json.dumps(self.plan))
        seg = plan["segments"][1]
        shots = [s for s in plan["shots"] if s["segment_id"] == seg["segment_id"]]
        loc = shots[0]["location_id"]
        a, b = [x["asset_id"] for x in self.man["assets"]][:2]
        env = next((e for e in plan["environments"] if e["location_id"] == loc), None)
        if env is None:
            env = {"location_id": loc}
            plan["environments"].append(env)
        env["reference_asset_ids"] = [a, b]
        for s in shots:
            s["location_id"] = loc
            s.setdefault("generation", {})["env_refs_only"] = [a]
        r = select(plan, self.man, 2, incoming_class="cut_on_action", prev_observation=self.obs, asset_valid=self.ok,
                   profile={"verified": True}, prev_footage=self.prev)
        envs = [x["ref"] for x in r["selected"] if x["type"] == "environment_image"]
        self.assertIn(a, envs)
        self.assertNotIn(b, envs)
        # OTHER_PLACE (the full picture of a video call): no place frame is attached and none is demanded
        plan["shots"][0]["location_id"] = loc
        for s in shots:
            s["generation"]["env_refs_only"] = ["OTHER_PLACE"]
        r = select(plan, self.man, 2, incoming_class="cut_on_action", prev_observation=self.obs, asset_valid=self.ok,
                   profile={"verified": True}, prev_footage=self.prev)
        self.assertFalse([x for x in r["selected"] if x["type"] == "environment_image"])
        self.assertFalse([c for c in r["conflicts"] if "returns to" in str(c)])
        for s in shots:
            s["generation"]["env_refs_only"] = []
        r = select(plan, self.man, 2, incoming_class="cut_on_action", prev_observation=self.obs, asset_valid=self.ok,
                   profile={"verified": True}, prev_footage=self.prev)
        self.assertTrue([c for c in r["conflicts"] if "returns to" in str(c)])

    def test_repair_keeps_only_the_settings_of_its_own_shots(self):
        # Robert SEG25 v9: the kept bed shot's bedroom SETTING turned a re-taken front-hall shot into a bedroom
        from studio.revana.request import _repair_brief
        brief = {"phase6": {"essential": {"shot_sequence": [], "exact_dialogue": [], "characters": [],
                                          "instructions": {"environment": {"LOC_A": [{"text": "a"}], "LOC_B": [{"text": "b"}]}}},
                            "supporting": {"environments": [{"id": "LOC_A"}, {"id": "LOC_B"}]}},
                 "instructions": {"environment": {"LOC_A": [{"text": "a"}], "LOC_B": [{"text": "b"}]}},
                 "references": {"selected": []}}
        b, _ = _repair_brief(brief, {"shot_ids": ["S2"], "interval": [5, 9], "start_state": "x"}, places={"LOC_B"})
        self.assertEqual([x["id"] for x in b["phase6"]["supporting"]["environments"]], ["LOC_B"])
        self.assertEqual(list(b["instructions"]["environment"]), ["LOC_B"])
        self.assertEqual(len(brief["phase6"]["supporting"]["environments"]), 2)   # the original brief is untouched

    def test_repair_keeps_only_its_own_parts_of_a_split_line(self):
        # eli5 SEG02 RP-000351: L008 is split over S018/S019/S020; repairing S020 must not expect L008#1/#2
        from studio.revana.request import _repair_brief
        seq = [{"shot": f"S{i}", "lines": [f"L1#{i}"]} for i in (1, 2, 3)]
        dlg = [{"line_id": "L1", "key": f"L1#{i}", "text": f"part {i}"} for i in (1, 2, 3)]
        brief = {"phase6": {"essential": {"shot_sequence": seq, "exact_dialogue": dlg, "characters": [],
                                          "narration_prerecorded": True}},
                 "references": {"selected": []}}
        b, _ = _repair_brief(brief, {"shot_ids": ["S3"], "line_ids": ["L1"], "interval": [5, 9], "start_state": "x"})
        self.assertEqual([x["key"] for x in b["phase6"]["essential"]["exact_dialogue"]], ["L1#3"])

    def test_identity_images_record_the_shots_they_serve(self):
        # Robert SEG25: a later look inside one segment uses another reference; a repair must know which shots use which
        from studio.continuity.references import select
        plan = json.loads(json.dumps(self.plan))
        seg = plan["segments"][1]
        shots = [s for s in plan["shots"] if s["segment_id"] == seg["segment_id"]]
        c0 = shots[0]["characters"][0]
        a, b = [x["asset_id"] for x in self.man["assets"]][:2]
        c0["reference_asset_ids"] = [a]
        r = select(plan, self.man, 2, incoming_class="cut_on_action", prev_observation=self.obs, asset_valid=self.ok,
                   profile={"verified": True}, prev_footage=self.prev)
        ids = [x for x in r["selected"] if x["role"] == "identity" and x["ref"] == a]
        self.assertTrue(ids and shots[0]["shot_id"] in ids[0]["shots"])

    def test_shot_essential_refs_are_attached_for_their_shots_only(self):
        # ELI5 SEG05: a black-garlic crop and a neighbours crop were named in essential_refs but never attached
        from studio.continuity.references import select
        plan = json.loads(json.dumps(self.plan))
        seg = plan["segments"][1]
        shots = [s for s in plan["shots"] if s["segment_id"] == seg["segment_id"]]
        man = json.loads(json.dumps(self.man))
        man["assets"].append({"asset_id": "AST_X_CROP", "type": "wardrobe_reference", "sha256": "b" * 64})
        shots[0].setdefault("generation", {})["essential_refs"] = ["AST_X_CROP"]
        ok = dict(self.ok, AST_X_CROP=(True, "ok"))
        r = select(plan, man, 2, incoming_class="cut_on_action", prev_observation=self.obs, asset_valid=ok,
                   profile={"verified": True}, prev_footage=self.prev)
        x = [s for s in r["selected"] if s["ref"] == "AST_X_CROP"]
        self.assertEqual(len(x), 1)
        self.assertEqual((x[0]["role"], x[0]["shots"], x[0]["essential"]), ("shot_reference", [shots[0]["shot_id"]], True))
        r = select(plan, man, 2, incoming_class="cut_on_action", prev_observation=self.obs, asset_valid=self.ok,
                   profile={"verified": True}, prev_footage=self.prev)
        self.assertIn("essential reference AST_X_CROP is not validly owner-approved", r["conflicts"])

    def test_ending_frame_is_chosen_by_timecode_not_list_order(self):
        from studio.continuity.references import select
        obs = {"evidence": [{"id": "F-LAST", "method": "frame_inspection", "ref": "last.png", "timecode": "end",
                             "sha256": "a" * 64},
                            {"id": "F-OPEN", "method": "frame_inspection", "ref": "open.png", "timecode": "0.1s"},
                            {"id": "F-MID", "method": "frame_inspection", "ref": "mid.png", "timecode": "21.5s"}]}
        for cls, role in (("cut_on_action", "state_continuity"), ("reaction_cut", "cut_away_from")):
            r = select(json.loads(json.dumps(self.plan)), self.man, 2, incoming_class=cls, prev_observation=obs,
                       asset_valid=self.ok, profile={"verified": True}, prev_footage=self.prev)
            fr = [x for x in r["selected"] if x["type"] == "ending_frame"]
            self.assertEqual([x["ref"] for x in fr], ["last.png"], cls)
            self.assertEqual(fr[0]["sha256"], "a" * 64)
            self.assertEqual(fr[0]["role"], role)

    def test_whole_previous_segment_only_when_explicitly_requested_with_reason(self):
        r = self.sel("motivated_angle_change", {"reference_overrides": {"previous_segment": "full"}})
        self.assertTrue(any("without a reason" in c for c in r["conflicts"]))
        r = self.sel("motivated_angle_change", {"reference_overrides": {"previous_segment": "full",
                                                                        "reason": "long continuous camera move"}})
        self.assertIn("preceding_segment", self.types(r))

    def test_reference_video_requests_use_reference_task_type_and_silent_copy(self):
        import tempfile
        from pathlib import Path
        from studio.revana.request import set_reference_task_type
        from studio.revana.uploads import make_muted
        from studio.continuity.preview import make_test_clip
        from studio.inspection import media
        fields = {"omni_reference_task_type": {}, "reference_video_urls": {}}
        self.assertEqual(set_reference_task_type({"reference_video_urls": ["v"]}, fields)["omni_reference_task_type"],
                         "reference")
        self.assertNotIn("omni_reference_task_type", set_reference_task_type({"reference_image_urls": ["i"]}, fields))
        self.assertNotIn("omni_reference_task_type", set_reference_task_type({"reference_video_urls": ["v"]}, {}))
        d = Path(tempfile.mkdtemp(prefix="mute-"))
        src = d / "seg.mp4"
        make_test_clip(src, seconds=3, size="480x854", color="testsrc", tone=440, with_audio=True)
        out = make_muted(src, d / "seg-silent.mp4")
        self.assertIsNone(media.probe(out).get("audio"))
        self.assertIsNotNone(media.probe(src).get("audio"))                     # original untouched

    def test_whole_previous_segment_as_scene_match_look_reference(self):
        from studio.revana.prompt import ROLE_TEXT
        ov = {"previous_segment": "full", "reason": "match the approved kitchen and light", "previous_segment_essential": True}
        r = self.sel("reaction_cut", {"reference_overrides": ov})
        full = [x for x in r["selected"] if x["type"] == "preceding_segment"]
        self.assertEqual(full[0]["role"], "motion_continuity")              # default unchanged
        r = self.sel("reaction_cut", {"reference_overrides": {**ov, "previous_segment_purpose": "scene_match"}})
        full = [x for x in r["selected"] if x["type"] == "preceding_segment"]
        self.assertEqual((full[0]["role"], full[0]["essential"]), ("scene_match", True))
        self.assertIn("never repeat its lines", ROLE_TEXT["scene_match"])
        self.prev, saved = {**self.prev, "duration": None}, self.prev        # unknown length = unknown cost: conflict
        try:
            r = self.sel("reaction_cut", {"reference_overrides": {**ov, "previous_segment_purpose": "scene_match"}})
        finally:
            self.prev = saved
        self.assertTrue(any("length is unknown" in c for c in r["conflicts"]))

    def test_previous_segment_tail_as_scene_match(self):
        # Robert SEG09 is 30.96 s, over the 30 s reference-video cap: only its last N seconds are attached
        ov = {"previous_segment": "full", "previous_segment_purpose": "scene_match", "previous_segment_essential": True,
              "previous_segment_seconds": 2.5, "reason": "match the approved kitchen and geography"}
        r = self.sel("reaction_cut", {"reference_overrides": ov})
        seg = [x for x in r["selected"] if x["type"] == "preceding_segment"][0]
        self.assertEqual(seg["interval"], {"from_end_seconds": 2.5})
        self.assertEqual(seg["seconds"], min(2.5, self.prev["duration"]))
        self.assertTrue(any("last" in x for x in r["rationale"]))

    def test_new_day_uses_identity_and_product_only(self):
        r = self.sel("new_story_day")
        self.assertFalse(self.types(r) & {"ending_frame", "preceding_excerpt", "preceding_segment"})
        self.assertIn("character_sheet", self.types(r))

    def test_provider_limits_drop_optional_video_and_block_essential(self):
        r = self.sel("cut_on_action", profile={"verified": True, "max_total_reference_video_seconds": 2})
        self.assertNotIn("preceding_excerpt", self.types(r))
        self.assertTrue(any("exceed" in d["dropped_because"] for d in r["dropped"]))
        r = self.sel("cut_on_action", {"reference_overrides": {"motion_essential": True}},
                     profile={"verified": True, "max_total_reference_video_seconds": 2})
        self.assertEqual(r["status"], "BLOCKED")
        r = self.sel("new_story_day", profile={"verified": True, "max_reference_images": 1})
        self.assertEqual(r["status"], "BLOCKED", "two essential images (sheet + product) cannot fit one slot")

    def test_unauthorized_voice_sample_is_not_used(self):
        from studio.continuity.references import select
        plan = json.loads(json.dumps(self.plan))
        plan["voices"][0]["sample_asset_ids"] = ["AST_CHARSHEET_V1"]
        man = json.loads(json.dumps(self.man))
        for a in man["assets"]:
            if a["asset_id"] == "AST_CHARSHEET_V1":
                a["permission_to_use"] = "unknown"
        r = select(plan, man, 2, incoming_class="new_story_day", asset_valid=self.ok, profile={"verified": True})
        self.assertNotIn("voice_sample", self.types(r))

    def test_returning_speaker_without_voice_sample_is_a_conflict(self):
        # Robert SEG12: Jennifer had no voice sample, so her voice drifted between segments (owner, 2026-11-27)
        from studio.continuity.references import select
        plan = json.loads(json.dumps(self.plan))
        seg = {g["index"]: g for g in plan["segments"]}
        by = {s["shot_id"]: s for s in plan["shots"]}
        s1, s2 = by[seg[1]["shot_ids"][0]], by[seg[2]["shot_ids"][0]]
        line = {"line_id": "LX", "text": "x", "speaker": "CHAR_NEW", "presence": "on_screen"}
        s2.setdefault("audio", {})["lines"] = [dict(line, line_id="LX2")]
        plan["voices"].append({"voice_id": "V_NEW", "character_id": "CHAR_NEW", "description": "d"})
        run = lambda: select(plan, self.man, 2, incoming_class="new_story_day", asset_valid=self.ok,  # noqa: E731
                             profile={"verified": True})
        self.assertFalse(any("CHAR_NEW" in c for c in run()["conflicts"]), "first speaking segment needs no sample")
        s1.setdefault("audio", {})["lines"] = [line]
        self.assertTrue(any("CHAR_NEW already spoke" in c for c in run()["conflicts"]))
        plan["voices"][-1]["sample_asset_ids"] = ["AST_CHARSHEET_V1"]
        self.assertFalse(any("CHAR_NEW already spoke" in c for c in run()["conflicts"]))
        # pre-recorded narration (audio_slice) is added in the edit: no sample conflict, none attached
        plan["voices"][-1]["sample_asset_ids"] = []
        seg[2]["audio_slice"] = {"track": "n.wav", "start": 0, "end": 30}
        r = run()
        self.assertFalse(any("CHAR_NEW already spoke" in c for c in r["conflicts"]))
        self.assertNotIn("voice_sample", self.types(r))

    def test_frame_lock_with_mandatory_identity_blocks_with_alternatives(self):
        from studio.revana.modes import choose
        sel = [{"ref": "f.png", "type": "ending_frame", "media": "image", "for": "prev", "role": "exact_opening",
                "essential": True, "source": "observation"},
               {"ref": "AST_CHARSHEET_V1", "type": "character_sheet", "media": "image", "for": "CHAR_MAYA",
                "role": "identity", "essential": True, "source": "asset"}]
        m = choose(sel)
        self.assertIsNone(m["mode"])
        self.assertTrue(m["conflicts"])
        self.assertEqual(len(m["alternatives"]), 3)
        self.assertEqual(choose(sel[:1])["mode"], "first_frame")
        self.assertEqual(choose(sel[1:])["mode"], "multimodal_reference")
        self.assertEqual(choose([])["mode"], "text_to_video")


class RepairOpeningSegment(unittest.TestCase):
    """A repair that starts at 0 s keeps the previous segment's ending frame and recorded ending (Robert SEG03 review
    v65: RP-000041 went out without them); a mid-segment repair does not."""

    def brief(self):
        return {"phase6": {"essential": {"shot_sequence": [{"shot": "S1", "lines": ["L1"]}],
                                         "exact_dialogue": [{"line_id": "L1", "speaker": "CHAR_A"}]}},
                "previous_actual_ending": {"text": "observed ending"},
                "references": {"selected": [
                    {"ref": "AST_A", "type": "character_image", "role": "identity", "essential": True, "for": "CHAR_A"},
                    {"ref": "prev_end.png", "type": "ending_frame", "role": "cut_away_from", "essential": True,
                     "for": "previous segment"}]}}

    def test_opening_repair_keeps_previous_ending(self):
        from studio.revana.request import _repair_brief
        b, sel = _repair_brief(self.brief(), {"interval": [0.0, 3.0], "shot_ids": ["S1"], "line_ids": ["L1"],
                                              "start_state": "x", "end_frame": "e.png", "end_on_cut": True})
        self.assertIn("prev_end.png", [r["ref"] for r in sel])
        self.assertEqual(b["previous_actual_ending"], {"text": "observed ending"})

    def test_mid_segment_repair_drops_previous_ending(self):
        from studio.revana.request import _repair_brief
        b, sel = _repair_brief(self.brief(), {"interval": [4.0, 7.0], "shot_ids": ["S1"], "line_ids": ["L1"],
                                              "start_state": "x", "start_frame": "s.png"})
        self.assertNotIn("prev_end.png", [r["ref"] for r in sel])
        self.assertIsNone(b["previous_actual_ending"])


class RepairOffScreenCharacter(unittest.TestCase):
    """A character the plan keeps off-screen in the repaired shots gets no identity image or character entry (Robert
    SEG05 RP-000108, review v134: Robert's image went with an S021/S023 repair he is deliberately absent from)."""

    def brief(self):
        return {"phase6": {"essential": {
                    "shot_sequence": [{"shot": "S1", "lines": ["L1"]}],
                    "exact_dialogue": [{"line_id": "L1", "speaker": "CHAR_A"}],
                    "characters": [{"id": "CHAR_A"}, {"id": "CHAR_B"}, {"id": "CHAR_C"}]}},
                "references": {"selected": [
                    {"ref": "AST_A", "type": "character_sheet", "role": "identity", "essential": True, "for": "CHAR_A"},
                    {"ref": "AST_B", "type": "character_sheet", "role": "identity", "essential": True, "for": "CHAR_B"},
                    {"ref": "AST_P", "type": "product_image", "role": "product", "essential": True, "for": "PROD"}]}}

    def rs(self):
        return {"interval": [4.0, 7.0], "shot_ids": ["S1"], "line_ids": ["L1"], "start_state": "x", "start_frame": "s.png"}

    def test_off_screen_character_dropped(self):
        from studio.revana.request import _repair_brief
        b, sel = _repair_brief(self.brief(), self.rs(), on_screen={"CHAR_A"})
        refs = [r["ref"] for r in sel]
        self.assertIn("AST_A", refs)
        self.assertNotIn("AST_B", refs)
        self.assertIn("AST_P", refs)          # product refs are never filtered by presence
        self.assertEqual([c["id"] for c in b["phase6"]["essential"]["characters"]], ["CHAR_A"])

    def test_dropped_character_keeps_display_name(self):
        from studio.revana.request import _repair_brief
        br = self.brief()
        for c in br["phase6"]["essential"]["characters"]:
            c["name"] = c["id"].title()
        b, _ = _repair_brief(br, self.rs(), on_screen={"CHAR_A"})
        self.assertEqual({c["id"] for c in b["phase6"]["essential"]["off_screen_characters"]}, {"CHAR_B", "CHAR_C"})

    def test_off_screen_speaker_keeps_entry_not_image(self):
        from studio.revana.request import _repair_brief
        b, sel = _repair_brief(self.brief(), self.rs(), on_screen={"CHAR_B"})
        self.assertNotIn("AST_A", [r["ref"] for r in sel])
        self.assertEqual({c["id"] for c in b["phase6"]["essential"]["characters"]}, {"CHAR_A", "CHAR_B"})

    def test_no_plan_information_keeps_everyone(self):
        from studio.revana.request import _repair_brief
        b, sel = _repair_brief(self.brief(), self.rs())
        self.assertTrue({"AST_A", "AST_B"} <= {r["ref"] for r in sel})
        self.assertEqual(len(b["phase6"]["essential"]["characters"]), 3)


class WebpImageSize(unittest.TestCase):
    """The upload validator reads WebP headers (Robert SEG19: the owner-approved bag photo is a .webp)."""

    def test_three_webp_variants(self):
        import struct
        import tempfile
        from studio.revana.uploads import image_size
        vp8x = b"RIFF" + b"\0" * 4 + b"WEBP" + b"VP8X" + b"\0" * 8 + (1279).to_bytes(3, "little") + (1599).to_bytes(3, "little")
        vp8 = b"RIFF" + b"\0" * 4 + b"WEBP" + b"VP8 " + b"\0" * 4 + b"\0" * 3 + b"\x9d\x01\x2a" + struct.pack("<HH", 640, 800)
        bits = (99 & 0x3FFF) | ((49 & 0x3FFF) << 14)
        vp8l = b"RIFF" + b"\0" * 4 + b"WEBP" + b"VP8L" + b"\0" * 4 + b"\x2f" + bits.to_bytes(4, "little") + b"\0" * 8
        with tempfile.TemporaryDirectory() as d:
            for name, data, want in (("x", vp8x, (1280, 1600)), ("y", vp8, (640, 800)), ("l", vp8l, (100, 50))):
                p = Path(d) / f"{name}.webp"
                p.write_bytes(data)
                self.assertEqual(image_size(p), want, name)
            bad = Path(d) / "bad.webp"
            bad.write_bytes(b"RIFF\0\0\0\0WEBPXXXX" + b"\0" * 20)
            self.assertIsNone(image_size(bad))

class PrerecordedRepairBrief(unittest.TestCase):
    """eli5 SEG01 RP-000345: in a narration segment the repair prompt lost every shot (their narration was not heard
    in the generated audio, so the line filter dropped them) and the model improvised."""

    def brief(self, prerec):
        return {"phase6": {"essential": {"narration_prerecorded": prerec, "exact_dialogue": [], "characters": [],
                                         "shot_sequence": [{"shot": "S011", "lines": ["L005#2"]},
                                                           {"shot": "S012", "lines": ["L005#3"]}]},
                           "supporting": {}},
                "references": {"selected": []}}

    def test_narration_shots_stay_in_a_repair(self):
        from studio.revana.request import _repair_brief
        rs = {"shot_ids": ["S011", "S012"], "line_ids": [], "interval": [20.8, 28.0], "start_state": "x"}
        b, _ = _repair_brief(self.brief(True), rs)
        self.assertEqual([x["shot"] for x in b["phase6"]["essential"]["shot_sequence"]], ["S011", "S012"])
        self.assertEqual([x["lines"] for x in b["phase6"]["essential"]["shot_sequence"]], [[], []])   # cues not sent
        b, _ = _repair_brief(self.brief(False), {**rs, "picture_only": True})   # the take keeps its sound: shots stay, cues go
        self.assertEqual([x["lines"] for x in b["phase6"]["essential"]["shot_sequence"]], [[], []])
        b, _ = _repair_brief(self.brief(False), rs)       # spoken dialogue: unchanged behaviour (Robert SEG01 v8)
        self.assertEqual(b["phase6"]["essential"]["shot_sequence"], [])
