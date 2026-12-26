"""Chat-first workflow tests (OD-012/OD-013): hook-recorded owner messages, strict approval classification,
character-sheet and segment approvals from chat, automated plan readiness instead of owner plan approval, rejection ->
learning, approval as evidence of a successful correction, cross-project lesson retrieval, segment-only delivery, and
restart safety. Owner messages are SIMULATED here by appending to an isolated temporary studio's log (tests only)."""

import json
import os
import subprocess
import sys
import time
from unittest import mock

from helpers import ROOT, StudioTestCase, observe_and_accept
from studio import chat_review as R, owner_chat
from studio.delivery.segments_out import deliver_segments
from studio.errors import HumanConfirmationError, StudioError
from studio.human import confirm_from_chat
from studio.inspection.media import sha256
from studio.inspection.simulated import SimulatedVideoProvider
from studio.planning.state import plan_approval_status, plan_policy


class Base(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.studio.notify = lambda *_: None
        self.enable_budget()
        self.p = self.new_project("chat", 3, plan_approval=False)

    def owner_says(self, text, session=None):
        time.sleep(0.002)                       # strictly after anything presented before
        return owner_chat.append_entry(self.root, text, session_id=session, source="test")

    def produce(self, index, provider=None, reason="initial"):
        self.generate(self.p, index, provider=provider or SimulatedVideoProvider(pattern="testsrc", tone=300 + 60 * index),
                      params={"prompt": f"segment {index}", "seconds": 3}, reason=reason)
        self.pass_qc(self.p, index)
        if index < 3:
            observe_and_accept(self, self.p, index, accept=False)   # Claude records the ending before presenting

    def approve_in_chat(self, index):
        R.present_segment(self.studio, self.p, index)
        self.owner_says("approve")
        return R.approve(self.studio, self.p)


class ChatLogAndClassifier(Base):
    def test_strict_classifier(self):
        for t in ("approve", "Approved!", "looks good, continue", "LGTM", "approve segment 2"):
            self.assertEqual(owner_chat.classify(t), "approve", t)
        for t in ("not approved", "approve but fix the hair", "what does it cost?", "wait", "", "approved? not sure",
                  "can you make it brighter", "x" * 200):
            self.assertNotEqual(owner_chat.classify(t), "approve", t)

    def test_hook_records_harness_message_silently_and_never_blocks(self):
        hook = ROOT / "tools" / "owner_chat_hook.py"
        env = {**os.environ, "STUDIO_CHAT_TEST_ROOT": str(self.root)}
        r = subprocess.run([sys.executable, str(hook)], input=json.dumps({"prompt": "approve", "session_id": "s1"}),
                           capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        ok, problems, good = owner_chat.verify_log(self.root)
        self.assertTrue(ok, problems)
        self.assertEqual(good[-1]["text"], "approve")
        r = subprocess.run([sys.executable, str(hook)], input="not json", capture_output=True, text=True, env=env,
                           timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def hook_says(self, text):
        subprocess.run([sys.executable, str(ROOT / "tools" / "owner_chat_hook.py")], check=True, timeout=60,
                       input=json.dumps({"prompt": text}), text=True,
                       env={**os.environ, "STUDIO_CHAT_TEST_ROOT": str(self.root)})
        return [e["text"] for e in owner_chat.verify_log(self.root)[2]]

    def test_hook_keeps_only_messages_that_can_decide_something(self):
        self.assertEqual(self.hook_says("hello, how was your day"), [])
        self.assertEqual(self.hook_says("<task-notification>approve.png</task-notification>"), [])
        self.assertEqual(self.hook_says("for the record: finish this ad yourself"),
                         ["for the record: finish this ad yourself"])
        self.assertEqual(len(self.hook_says("use bag.png as the product photo")), 2)
        self.produce(1)
        R.present_segment(self.studio, self.p, 1)
        self.assertEqual(self.hook_says("her hair is wrong, REVANA_API_KEY=" + "ab12" * 8)[-1],
                         "her hair is wrong, REVANA_API_KEY=[key removed]")
        self.assertEqual(R.request_changes(self.studio, self.p)["segment"], 1)
        self.assertEqual(len(self.hook_says("thanks, talk later")), 3)          # decided: small talk again

    def test_clean_keeps_only_proof_of_decisions_and_needs_the_owner(self):
        from helpers import simulate_owner
        self.owner_says("small talk")
        self.produce(1)
        self.approve_in_chat(1)
        self.owner_says("more small talk")
        used = self.studio.conn.execute("SELECT entry_id FROM owner_chat_consumed").fetchone()["entry_id"]
        with self.assertRaises(HumanConfirmationError):
            owner_chat.clean(self.studio, None)
        out = owner_chat.clean(self.studio, simulate_owner(owner_chat.CLEAN_SUBJECT))
        self.assertEqual(out, {"kept": 1, "deleted": 2, "verified": True})
        self.assertEqual(owner_chat.get_entry(self.root, used)[0]["text"], "approve")
        self.owner_says("approve")
        self.assertTrue(owner_chat.verify_log(self.root)[0])                    # new entries still chain

    def test_tampering_with_the_log_is_detected(self):
        self.owner_says("approve")
        self.owner_says("looks good, continue")
        log = self.root / "state" / "owner_chat_log.jsonl"
        lines = log.read_text(encoding="utf-8").splitlines()
        e = json.loads(lines[0])
        e["text"] = "approved"
        log.write_text(json.dumps(e) + "\n" + lines[1] + "\n", encoding="utf-8")
        self.assertFalse(owner_chat.verify_log(self.root)[0])
        log.write_text(lines[1] + "\n", encoding="utf-8")               # an entry removed
        self.assertFalse(owner_chat.verify_log(self.root)[0])

    def test_confirmation_needs_a_verified_reply_after_presentation(self):
        early = self.owner_says("approve")
        presented = R._utcnow()
        late = self.owner_says("approve segment 2")
        with self.assertRaises(HumanConfirmationError):
            confirm_from_chat(self.root, early["id"], "s", kind="approve", presented_at=presented)
        with self.assertRaises(HumanConfirmationError):                 # names another segment
            confirm_from_chat(self.root, late["id"], "s", kind="approve", presented_at=presented, segment_index=3)
        with self.assertRaises(HumanConfirmationError):
            confirm_from_chat(self.root, "forged-id", "s", kind="approve", presented_at=presented)
        q = self.owner_says("what will the next segment cost?")
        with self.assertRaises(HumanConfirmationError):
            confirm_from_chat(self.root, q["id"], "s", kind="approve", presented_at=presented)


class VideoModelChoice(Base):
    """OD-080: Claude suggests a video model; nothing is generated before the person's own answer."""

    def setUp(self):
        super().setUp()
        self.f = self.root / "projects" / self.p / "project.json"
        import shutil
        (self.root / "config" / "providers").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "config" / "providers" / "revana.json", self.root / "config" / "providers" / "revana.json")

    def proj(self):
        return json.loads(self.f.read_text(encoding="utf-8"))

    def suggest(self, model):
        return R.present_video_model(self.studio, self.p, model, "a drama with several people")

    def test_no_clip_before_the_answer(self):
        from studio.continuity.gate import evaluate
        self.f.write_text(json.dumps({**self.proj(), "synthetic": False}), encoding="utf-8")
        check = lambda: next(c for c in evaluate(self.studio, self.p, 1).checks if c["check"] == "video_model")  # noqa: E731
        self.assertEqual(check()["status"], "fail")
        self.assertIn("Muse Video 2", self.suggest("seedance-2.5")["displayed_text"])
        with self.assertRaises(R.ReviewError):                       # silence is not an answer
            R.approve(self.studio, self.p)
        self.assertEqual(check()["status"], "fail")
        self.owner_says("approve")
        self.assertEqual(R.approve(self.studio, self.p)["approved"], "seedance-2.5")
        self.assertEqual(check()["status"], "pass")
        p = self.proj()
        p["settings"]["video_model"] = "muse-video-2.0"              # a silent switch is caught
        self.f.write_text(json.dumps(p), encoding="utf-8")
        self.assertEqual(check()["status"], "fail")

    def test_the_person_can_name_the_other_model(self):
        self.suggest("seedance-2.5")
        for unclear in ("is muse cheaper?", "not muse", "why not use muse", "make it brighter"):
            self.owner_says(unclear)
            with self.assertRaises(R.ReviewError, msg=unclear):
                R.approve(self.studio, self.p)
        self.owner_says("Use Muse instead")
        out = R.approve(self.studio, self.p)
        self.assertEqual((out["approved"], out["resolution"]), ("muse-video-2.0", "720p"))
        self.assertEqual(self.proj()["settings_exceptions"][0]["value"], "720p")
        self.suggest("seedance-2.5")
        self.owner_says("approve")
        self.assertEqual(R.approve(self.studio, self.p)["resolution"], "480p")
        self.assertEqual(self.proj()["settings_exceptions"], [])

    def test_only_video_models_and_a_reason(self):
        for args in (("nano-banana-pro", "x"), ("seedance-2.5", " ")):
            with self.assertRaises(R.ReviewError):
                R.present_video_model(self.studio, self.p, *args)

    def test_upgrade_keeps_every_presentation(self):
        import sqlite3
        from studio import db
        from studio.migrations import MIGRATIONS
        conn = sqlite3.connect(":memory:", isolation_level=None)
        for s in MIGRATIONS[13]:
            conn.execute(s)
        conn.execute("INSERT INTO owner_presentations VALUES (7,'PR-000007','t','p','segment','1:v1','s','{}','x',0)")
        before = conn.execute("SELECT * FROM owner_presentations").fetchall()
        for s in MIGRATIONS[14]:
            conn.execute(s)
        self.assertEqual(conn.execute("SELECT * FROM owner_presentations").fetchall(), before)
        with self.assertRaises(sqlite3.DatabaseError):               # still append-only
            conn.execute("DELETE FROM owner_presentations")
        self.assertEqual(db.SCHEMA_VERSION, max(MIGRATIONS))


class PlanReadiness(Base):
    def test_no_owner_plan_approval_needed_but_readiness_is_bound_and_validated(self):
        self.assertEqual(plan_policy(self.root), "automated_production_readiness")
        ok, why = plan_approval_status(self.studio, self.p)
        self.assertTrue(ok, why)
        self.assertIn("automated", why)
        self.assertEqual(self.studio.conn.execute("SELECT COUNT(*) FROM plan_approvals").fetchone()[0], 0)
        f = self.root / "projects" / self.p / "plan" / "shot-plan.json"
        plan = json.loads(f.read_text(encoding="utf-8"))
        plan["creative_direction"]["logline"] = plan["creative_direction"].get("logline", "") + " (changed)"
        f.write_text(json.dumps(plan), encoding="utf-8")
        ok, why = plan_approval_status(self.studio, self.p)
        self.assertFalse(ok)                                            # any change makes the decision stale
        from studio.continuity.gate import evaluate
        self.assertIn("plan_approval", [c["check"] for c in evaluate(self.studio, self.p, 1).failures])

    def test_readiness_refused_while_validation_or_reviews_fail(self):
        p2 = self.new_project("chat2", 3, ready=False)
        from studio.planning.state import PlanningError, record_production_readiness
        with self.assertRaises(StudioError):
            record_production_readiness(self.studio, p2)
        del PlanningError


class CharacterSheet(Base):
    def sheet(self):
        man = json.loads((self.root / "projects" / self.p / "assets" / "manifest.json").read_text(encoding="utf-8"))
        return next(a["asset_id"] for a in man["assets"] if a["type"] == "character_sheet")

    def test_character_sheet_changes_then_approval_in_chat(self):
        aid = self.sheet()
        R.present_character_sheet(self.studio, self.p, aid)
        self.owner_says("Maya's hair should be shorter and darker")
        out = R.request_changes(self.studio, self.p)
        fb = self.studio.learning.get("feedback", out["feedback"])
        self.assertEqual(fb["original_text"], "Maya's hair should be shorter and darker")    # exact words
        from studio.continuity.approvals import asset_status
        self.assertFalse(asset_status(self.studio, self.p, aid)[0])
        R.present_character_sheet(self.studio, self.p, aid)
        self.owner_says("approved")
        R.approve(self.studio, self.p)
        ok, _, rid = asset_status(self.studio, self.p, aid)
        self.assertTrue(ok)
        row = self.studio.conn.execute("SELECT channel FROM asset_approvals WHERE id=?", (rid,)).fetchone()
        self.assertEqual(row["channel"], "owner-chat")

    def test_no_reply_or_ambiguous_reply_approves_nothing(self):
        aid = self.sheet()
        R.present_character_sheet(self.studio, self.p, aid)
        with self.assertRaises(StudioError):
            R.approve(self.studio, self.p)                               # silence
        self.owner_says("hmm, maybe?")
        with self.assertRaises(HumanConfirmationError):
            R.approve(self.studio, self.p)


class DerivedReferences(Base):
    """OD-028: frames/voice samples cut from owner-approved footage need no separate asset approval."""

    def register(self, aid, atype, src):
        pdir = self.root / "projects" / self.p
        f = pdir / "inputs" / f"{aid}.png"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"frame-" + aid.encode())
        mf = pdir / "assets" / "manifest.json"
        man = json.loads(mf.read_text(encoding="utf-8"))
        man["assets"].append({"asset_id": aid, "type": atype, "path": f"inputs/{aid}.png", "sha256": sha256(f),
                              "version": 1, "source": "owner", "permission_to_use": "granted",
                              "approval_status": "approved", "purpose": "test", "derived_from": None,
                              "derived_from_segment": src})
        mf.write_text(json.dumps(man), encoding="utf-8")
        return f

    def decide(self, active=True):
        f = self.root / "config" / "owner_decisions.json"
        d = json.loads(f.read_text(encoding="utf-8-sig")) if f.is_file() else {"decisions": []}
        d["decisions"] = [x for x in d["decisions"] if x.get("id") != "OD-T28"]
        if active:
            d["decisions"].append({"id": "OD-T28", "topic": "derived_reference_assets_need_no_separate_approval",
                                   "status": "active"})
        f.write_text(json.dumps(d), encoding="utf-8")

    def test_derived_reference_valid_only_while_source_footage_is_approved(self):
        from studio.continuity.approvals import asset_status
        from studio.segments import SegmentManager
        self.produce(1)
        self.approve_in_chat(1)
        seg = SegmentManager(self.studio).get(self.p, 1)
        src = {"segment": 1, "version": seg.approved_version, "footage_sha256": seg.approved_hash, "at_s": 1.0}
        f = self.register("AST_ENV_T", "environment_reference", src)
        self.decide(active=False)
        self.assertFalse(asset_status(self.studio, self.p, "AST_ENV_T")[0])         # no decision: owner approval needed
        self.decide()
        ok, why, rid = asset_status(self.studio, self.p, "AST_ENV_T")
        self.assertTrue(ok, why)
        self.assertIsNone(rid)
        self.register("AST_VOICE_T", "voice_sample", src)
        self.assertTrue(asset_status(self.studio, self.p, "AST_VOICE_T")[0])
        self.register("AST_WARD_T", "wardrobe_reference", src)                       # outfit crop (no face)
        self.assertTrue(asset_status(self.studio, self.p, "AST_WARD_T")[0])
        self.register("AST_SHEET_T", "character_sheet", src)                         # never covered
        self.assertFalse(asset_status(self.studio, self.p, "AST_SHEET_T")[0])
        self.register("AST_ENV_OLD", "environment_reference", {**src, "footage_sha256": "0" * 64})
        self.assertFalse(asset_status(self.studio, self.p, "AST_ENV_OLD")[0])       # not the approved footage
        self.register("AST_ENV_UNAPP", "environment_reference", {**src, "segment": 2})
        self.assertFalse(asset_status(self.studio, self.p, "AST_ENV_UNAPP")[0])     # source not approved
        f.write_bytes(b"edited")
        self.assertFalse(asset_status(self.studio, self.p, "AST_ENV_T")[0])         # file changed


class VerifiedCrops(Base):
    """OD-061: an exact pixel crop of an owner-approved asset needs no separate approval (verified by re-cropping)."""

    def test_crop_valid_only_if_pixels_match_an_approved_source(self):
        import subprocess
        from helpers import simulate_owner
        from studio.continuity.approvals import asset_status, asset_subject, decide_asset
        from studio.research.media import _tool
        pdir = self.root / "projects" / self.p
        mf = pdir / "assets" / "manifest.json"
        ff = _tool("ffmpeg")
        src, crop, fake = (pdir / "inputs" / n for n in ("sheet.png", "crop.png", "fake.png"))
        src.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=64x48", "-frames:v", "1", str(src)],
                       check=True)
        subprocess.run([ff, "-v", "error", "-y", "-i", str(src), "-vf", "crop=20:10:8:6", str(crop)], check=True)
        subprocess.run([ff, "-v", "error", "-y", "-i", str(src), "-vf", "crop=20:10:9:6", str(fake)], check=True)
        man = json.loads(mf.read_text(encoding="utf-8"))
        rect = {"asset_id": "AST_SHEET_T", "x": 8, "y": 6, "w": 20, "h": 10}
        for aid, f, extra in (("AST_SHEET_T", src, {}), ("AST_CROP_T", crop, {"cropped_from": rect}),
                              ("AST_FAKE_T", fake, {"cropped_from": rect})):
            man["assets"].append({"asset_id": aid, "type": "character_sheet", "path": f"inputs/{f.name}",
                                  "sha256": sha256(f), "version": 1, "source": "owner", "permission_to_use": "granted",
                                  "approval_status": "approved", "purpose": "test", "derived_from": None, **extra})
        mf.write_text(json.dumps(man), encoding="utf-8")
        f = self.root / "config" / "owner_decisions.json"
        d = json.loads(f.read_text(encoding="utf-8-sig")) if f.is_file() else {"decisions": []}
        d["decisions"] = [x for x in d["decisions"] if x.get("topic") != "verified_crops_of_approved_assets_need_no_separate_approval"]
        f.write_text(json.dumps(d), encoding="utf-8")
        self.assertFalse(asset_status(self.studio, self.p, "AST_CROP_T")[0])        # source not approved yet
        decide_asset(self.studio, self.p, "AST_SHEET_T",
                     simulate_owner(asset_subject(self.p, "AST_SHEET_T", sha256(src), "approved")))
        self.assertFalse(asset_status(self.studio, self.p, "AST_CROP_T")[0])        # no OD-061: owner approval needed
        d["decisions"].append({"id": "OD-T61", "topic": "verified_crops_of_approved_assets_need_no_separate_approval",
                               "status": "active"})
        f.write_text(json.dumps(d), encoding="utf-8")
        ok, why, rid = asset_status(self.studio, self.p, "AST_CROP_T")
        self.assertTrue(ok, why)
        self.assertIsNone(rid)
        self.assertFalse(asset_status(self.studio, self.p, "AST_FAKE_T")[0])        # pixels differ from the rectangle
        crop.write_bytes(fake.read_bytes())
        self.assertFalse(asset_status(self.studio, self.p, "AST_CROP_T")[0])        # file changed after registration


class Segments(Base):
    def test_segment_needs_chat_approval_and_next_cannot_start_early(self):
        self.produce(1)
        self.assertBlocked(StudioError, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 2,
                           provider=SimulatedVideoProvider(), params={"prompt": "x", "seconds": 3})
        out = self.approve_in_chat(1)
        self.assertTrue(out["approved"])
        self.assertEqual(out["observation"], "accepted")                 # ending accepted in the same reply
        self.assertTrue(self.studio.segments.approval_status(self.p, 1)[0])
        d = self.studio.conn.execute("SELECT channel FROM human_decisions ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(d["channel"], "owner-chat")
        self.produce(2)                                                   # now allowed (gate + accepted ending)

    def test_delegated_segment_approval_needs_the_owners_recorded_decision_for_that_project(self):
        self.produce(1)
        R.present_segment(self.studio, self.p, 1)
        self.assertBlocked(HumanConfirmationError, "NO_DELEGATION", R.approve_delegated, self.studio, self.p)
        e = self.owner_says("finish all the segments left to complete this ad; analyse them before approving")
        cfg = self.root / "config" / "owner_decisions.json"
        ds = json.loads(cfg.read_text(encoding="utf-8")) if cfg.exists() else {"decisions": []}
        d = {"id": "OD-T", "topic": "segment_approval_delegation", "status": "active", "project": "another-ad",
             "chat_entry_id": e["id"]}
        ds["decisions"].append(d)
        cfg.write_text(json.dumps(ds), encoding="utf-8")
        self.assertBlocked(HumanConfirmationError, "NO_DELEGATION", R.approve_delegated, self.studio, self.p)
        d["project"], d["chat_entry_id"] = self.p, "0" * 32               # right project, but not an owner message
        cfg.write_text(json.dumps(ds), encoding="utf-8")
        self.assertBlocked(HumanConfirmationError, "NO_CHAT_ENTRY", R.approve_delegated, self.studio, self.p)
        d["chat_entry_id"] = e["id"]
        cfg.write_text(json.dumps(ds), encoding="utf-8")
        self.assertTrue(R.approve_delegated(self.studio, self.p)["approved"])
        row = self.studio.conn.execute("SELECT channel FROM human_decisions ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(row["channel"], "owner-delegated")              # never recorded as the owner's own look
        self.assertTrue(self.studio.segments.approval_status(self.p, 1)[0])

    def gpt_task(self, role, ref, status):
        with self.studio.conn:
            self.studio.conn.execute(
                "INSERT INTO model_tasks(uid, created_at, updated_at, synthetic, project, role, subject_ref, "
                "subject_sha256, route_json, provider, template_version, bundle_ref, bundle_sha256, data_categories, status, "
                "round_no, fingerprint, detail) VALUES (?,'t','t',0,?,?,?,'x','{}','openai_plan','1','b','x','[]',?,1,?,'')",
                (f"MT-T{time.time_ns()}", self.p, role, ref, status, str(time.time_ns())))

    def test_gpt_helps_with_every_segment_but_never_stalls_it(self):
        from studio.continuity import gate
        from studio.multimodel import chatgpt_plan, data_policy
        self.produce(1)
        prompt, clip = f"prompt:{self.p}:SEG01", f"footage:{self.p}:1:v1"
        check = lambda: next(c for c in gate.evaluate(self.studio, self.p, 1).to_dict()["checks"]  # noqa: E731
                             if c["check"] == "gpt_prompt")["status"]
        with mock.patch.object(data_policy, "project_is_synthetic", return_value=False), \
                mock.patch.object(chatgpt_plan.ChatGPTPlanProvider, "available",
                                  return_value={"available": True, "why": "signed in"}) as av:
            self.assertEqual(check(), "fail")                                                # not shared with ChatGPT yet
            grant = mock.patch.object(data_policy, "allowed", return_value=True)
            grant.start()
            self.addCleanup(grant.stop)
            self.assertEqual(check(), "fail")                                                # shared, but not consulted
            self.assertBlocked(StudioError, "GPT_CHECK_MISSING", R.present_segment, self.studio, self.p, 1)
            self.gpt_task("prompt_specialist", prompt, "completed")
            self.assertEqual(check(), "pass")
            self.gpt_task("visual_qc_reviewer", f"footage:{self.p}:1:v0", "completed")       # another version
            self.gpt_task("visual_qc_reviewer", clip, "uncertain")
            self.assertBlocked(StudioError, "GPT_CHECK_MISSING", R.present_segment, self.studio, self.p, 1)
            av.return_value = {"available": False, "why": "usage limit"}
            R.present_segment(self.studio, self.p, 1)                                        # outage: Claude continues
            av.return_value = {"available": True, "why": "signed in"}
            self.gpt_task("visual_qc_reviewer", clip, "invalid")
            R.present_segment(self.studio, self.p, 1)                                        # two failures: same

    def test_harness_notice_is_never_an_owner_reply(self):
        self.produce(1)
        R.present_segment(self.studio, self.p, 1)
        n = self.owner_says("<task-notification>\n<task-id>fictional-01</task-id>\n<status>completed</status>\n"
                            "<summary>approve</summary>\n</task-notification>")
        with self.assertRaises(StudioError):                              # the notice is not a reply
            R.approve(self.studio, self.p)
        with self.assertRaises(StudioError):
            R.approve(self.studio, self.p, entry_id=n["id"])
        with self.assertRaises(HumanConfirmationError):
            confirm_from_chat(self.root, n["id"], "s", kind="approve", presented_at="1970-01-01T00:00:00+00:00")
        self.assertFalse(self.studio.segments.approval_status(self.p, 1)[0])
        self.assertTrue(owner_chat.verify_log(self.root)[0])              # still in the intact chain
        self.owner_says("approve")
        self.owner_says('<agent-message from="fictional">done</agent-message>')   # a later notice doesn't hide it
        self.assertTrue(R.approve(self.studio, self.p)["approved"])

    def test_leading_system_reminders_are_not_part_of_the_owners_words(self):
        self.produce(1)
        R.present_segment(self.studio, self.p, 1)
        self.owner_says("<system-reminder>\nFictional linked-session status.\n</system-reminder>")   # nothing typed
        with self.assertRaises(StudioError):
            R.approve(self.studio, self.p)
        raw = ("<system-reminder>\nFictional status one.\n</system-reminder>\n<system-reminder>\nFictional status "
               "two, mentioning approve.\n</system-reminder>\n\n\napprove")
        m = self.owner_says(raw)
        out = R.approve(self.studio, self.p)
        self.assertTrue(out["approved"])
        self.assertEqual(out["owner_words"], "approve")
        e, _ = owner_chat.get_entry(self.root, m["id"])
        self.assertEqual(e["raw_text"], raw)                              # the signed text is untouched
        self.assertTrue(owner_chat.verify_log(self.root)[0])

    def test_only_the_presenting_sessions_messages_are_replies(self):
        self.produce(1)
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "fictional-presenter"}):
            R.present_segment(self.studio, self.p, 1)
            other = self.owner_says("approve", session="fictional-other-chat")
            with self.assertRaises(StudioError):
                R.approve(self.studio, self.p)
            with self.assertRaises(StudioError):
                R.approve(self.studio, self.p, entry_id=other["id"])
            self.owner_says("approve", session="fictional-presenter")
            self.owner_says("Background: a fictional side-session brief.", session="fictional-other-chat")
            self.assertTrue(R.approve(self.studio, self.p)["approved"])

    def test_one_reply_decides_one_item_and_replays_fail(self):
        self.produce(1)
        R.present_segment(self.studio, self.p, 1)
        m = self.owner_says("approve")
        R.approve(self.studio, self.p)
        self.produce(2)
        R.present_segment(self.studio, self.p, 2)
        with self.assertRaises(StudioError):                              # the old message cannot approve segment 2
            R.approve(self.studio, self.p, entry_id=m["id"])
        self.assertFalse(self.studio.segments.approval_status(self.p, 2)[0])

    def test_question_is_not_a_decision(self):
        self.produce(1)
        R.present_segment(self.studio, self.p, 1)
        self.owner_says("how many credits did this use?")
        with self.assertRaises(HumanConfirmationError):
            R.approve(self.studio, self.p)
        self.assertEqual(self.studio.segments.get(self.p, 1).state, "AWAITING_APPROVAL")
        self.owner_says("looks good, continue")
        self.assertTrue(R.approve(self.studio, self.p)["approved"])

    def test_rejection_saves_exact_words_and_corrected_approval_confirms_the_repair(self):
        L = self.studio.learning
        self.produce(1)
        R.present_segment(self.studio, self.p, 1)
        words = "Otis's cardigan turns blue at 0:02; it must stay grey."
        self.owner_says(words)
        out = R.request_changes(self.studio, self.p)
        self.assertEqual(L.get("feedback", out["feedback"])["original_text"], words)
        self.assertEqual(self.studio.segments.get(self.p, 1).state, "CHANGES_REQUESTED")
        # Claude's analysis (LEARNING_ENGINE §3): defect, repair record, generator lesson (hypothesis)
        d = L.record_defect(project=self.p, category="character_consistency", severity="MAJOR", intended="grey cardigan",
                            observed="blue cardigan at 0:02", segment_index=1, version_no=1, feedback_uid=out["feedback"],
                            synthetic=True)
        rep = L.record_repair(defect_uid=d["uid"], repair_level=3,
                              description="regenerate with wardrobe colour locked in the brief", result_version_no=2,
                              synthetic=True)
        les = L.create_lesson(title="lock wardrobe colour", statement="State the exact wardrobe colour in every segment "
                              "brief for recurring characters", scope="generator",
                              scope_ref={"provider": "simulated-video", "model": "sim-model", "model_version": "*"},
                              category="character_consistency", tags=["wardrobe", "character_consistency"],
                              stages=["prompt_preparation"], repair_uid=rep["uid"], defect_uid=d["uid"],
                              proposed_correction="wardrobe colour locked in brief", owner_feedback_uid=out["feedback"],
                              evidence=[{"kind": "feedback", "ref": out["feedback"], "description": "owner rejection",
                                         "project": self.p}], synthetic=True)["lesson"]
        self.produce(1, reason="repair")
        done = self.approve_in_chat(1)
        self.assertEqual(done["learning"]["repairs_confirmed"], [rep["uid"]])
        self.assertIn(les["uid"], done["learning"]["lessons_supported"])
        self.assertEqual(L.get("repairs", rep["uid"])["outcome"], "succeeded")
        L.link_repair_result(les["uid"])
        L.transition(les["uid"], "under_evaluation", "owner approved the correction")
        L.transition(les["uid"], "validated", "repair verified + owner approval")
        # a NEW advertisement project retrieves the validated generator lesson
        from studio.learning.retrieval import RetrievalContext, retrieve
        ctx = RetrievalContext(stage="prompt_preparation", brand="everwell", project="another-ad",
                               provider="simulated-video", model="sim-model", model_version="v1",
                               shot_tags=("wardrobe",), continuity=("wardrobe",))
        got = retrieve(L, ctx, record=False, include_synthetic=True)
        self.assertIn(les["uid"], [x["uid"] for x in got["lessons"]])
        other = RetrievalContext(stage="prompt_preparation", brand="everwell", project="another-ad",
                                 provider="revana", model="other-model", model_version="v1", shot_tags=("wardrobe",))
        self.assertNotIn(les["uid"], [x["uid"] for x in retrieve(L, other, record=False,
                                                                 include_synthetic=True)["lessons"]])

    def test_rejected_correction_is_recorded_as_failed(self):
        L = self.studio.learning
        self.produce(1)
        R.present_segment(self.studio, self.p, 1)
        self.owner_says("the dog disappears halfway")
        out = R.request_changes(self.studio, self.p)
        d = L.record_defect(project=self.p, category="chronology", severity="MAJOR", intended="dog stays",
                            observed="dog vanishes", segment_index=1, version_no=1, feedback_uid=out["feedback"],
                            synthetic=True)
        rep = L.record_repair(defect_uid=d["uid"], repair_level=3, description="try 1",
                              result_version_no=2, synthetic=True)
        self.produce(1, reason="repair")
        R.present_segment(self.studio, self.p, 1)
        self.owner_says("still wrong, the dog vanishes again")
        out2 = R.request_changes(self.studio, self.p)
        self.assertEqual(out2["repairs_marked_failed"], [rep["uid"]])
        self.assertEqual(L.get("repairs", rep["uid"])["outcome"], "failed")


class DeliveryAndRestart(Base):
    def test_full_run_survives_restart_and_delivers_individual_clips(self):
        for i in (1, 2, 3):
            self.produce(i)
            R.present_segment(self.studio, self.p, i)
            self.restart()                                                # Claude Code closed and reopened
            self.studio.notify = lambda *_: None
            st = R.status(self.studio, self.p)
            self.assertEqual(st["awaiting_owner"]["item"].split(":")[0], str(i))
            self.owner_says("approved")
            R.approve(self.studio, self.p)
        from studio.status import next_action
        self.assertIn("studio deliver", next_action(self.studio, self.p)["action"])
        r = deliver_segments(self.studio, self.p)
        folder = self.root / r["folder"]
        self.assertEqual(sorted(x.name for x in folder.iterdir()), ["01.mp4", "02.mp4", "03.mp4"])
        for f in r["files"]:
            s = self.studio.segments.get(self.p, f["segment"])
            self.assertEqual(sha256(folder / f["file"]), s.approved_hash)
        self.assertTrue((folder.parent / "approved-segments.manifest.json").is_file())   # sidecar outside
        self.assertEqual(self.studio.conn.execute("SELECT COUNT(*) FROM assemblies").fetchone()[0], 0)  # optional
        self.assertEqual(deliver_segments(self.studio, self.p)["files"], r["files"])     # idempotent

    def test_delivery_refused_until_every_segment_approved_and_outdated_files_move_out(self):
        self.produce(1)
        self.approve_in_chat(1)
        with self.assertRaises(StudioError):
            deliver_segments(self.studio, self.p)
        for i in (2, 3):
            self.produce(i)
            self.approve_in_chat(i)
        r = deliver_segments(self.studio, self.p)
        folder = self.root / r["folder"]
        (folder / "99.mp4").write_bytes(b"stray")
        r2 = deliver_segments(self.studio, self.p)
        self.assertNotIn("99.mp4", [x.name for x in folder.iterdir()])
        self.assertIn("99.mp4", r2["moved_out_of_clean_folder"])
        self.studio.segments.add_segments(self.p, 2)                      # empty records left by a regrouped plan
        self.assertEqual(deliver_segments(self.studio, self.p)["files"], r["files"])
