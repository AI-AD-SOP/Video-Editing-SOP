"""Continuity records, QC evaluation, downstream revalidation, resume and creative-provider boundaries."""

import json
import unittest

from fixtures import synthetic_project as F
from helpers import StudioTestCase, qc_report

from studio import qc
from studio import segments as S
from studio.continuity import check_record_against_approval, check_transition, validate_observed_record
from studio.creative import CreativePlanner, CreativeProviderBlocked, CreativeTask, run_creative_task
from studio.errors import GateBlocked, InvalidTransition
from studio.qc import QCReportInvalid, evaluate_report
from studio.status import next_action


def codes(issues, severities=("BLOCKER", "MAJOR", "MINOR")):
    return {i.code for i in issues if i.severity in severities}


class ObservedRecords(unittest.TestCase):
    def setUp(self):
        self.recs = F.build_records("x" * 64, "y" * 64)
        self.obs = F.observed_ending("h" * 64)

    def test_valid_observed_record(self):
        self.assertEqual(validate_observed_record(self.obs), [])

    def test_known_value_without_evidence_is_rejected(self):
        self.obs["ending_state"]["story_time"] = {"value": "morning", "evidence": []}
        self.assertIn("OBSERVATION_WITHOUT_EVIDENCE", codes(validate_observed_record(self.obs)))

    def test_missing_field_is_rejected(self):
        del self.obs["ending_state"]["characters"][0]["held_objects"]
        del self.obs["ending_state"]["camera"]
        self.assertIn("MISSING_FIELD", codes(validate_observed_record(self.obs)))

    def test_unknown_is_allowed_but_not_a_pass(self):
        self.obs["ending_state"]["last_spoken_line_id"] = "unknown"
        self.assertEqual(validate_observed_record(self.obs), [])
        issues = check_transition(self.obs, self.recs["plan"], self.recs["ledger"], 2)
        self.assertIn("LAST_LINE_UNVERIFIED", codes(issues))

    def test_missing_continuity_record_blocks_next_segment(self):
        self.assertIn("MISSING_CONTINUITY_RECORD", codes(check_transition(None, self.recs["plan"], self.recs["ledger"], 2)))

    def test_candidate_record_is_not_enough(self):
        self.obs["status"] = "candidate"
        self.assertIn("CONTINUITY_RECORD_NOT_ACCEPTED",
                      codes(check_transition(self.obs, self.recs["plan"], self.recs["ledger"], 2)))

    def test_clean_transition_to_new_day(self):
        issues = check_transition(self.obs, self.recs["plan"], self.recs["ledger"], 2)
        self.assertEqual(codes(issues), set(), [i.as_dict() for i in issues])
        self.assertIn("JUDGMENT_CHECKS_PENDING", {i.code for i in issues})  # judgment work flagged, not passed

    def test_dialogue_gap_detected(self):
        self.obs["ending_state"]["last_spoken_line_id"]["value"] = "L003"  # L004 never spoken
        self.assertIn("DIALOGUE_GAP_OR_REPEAT", codes(check_transition(self.obs, self.recs["plan"], self.recs["ledger"], 2)))

    def _same_moment_plan(self):
        plan = json.loads(json.dumps(self.recs["plan"]))
        s4 = plan["shots"][3]
        s4.update(story_day=1, scene_id="SC1")
        s4["boundary"]["intentional_changes"] = []
        s4["characters"][0]["wardrobe_state_id"] = "WARD_A_D1_GREEN_SWEATER"
        s4["characters"][1]["wardrobe_state_id"] = "WARD_B_D1_BLUE_SHIRT"
        return plan

    def test_wardrobe_mismatch_against_actual_footage(self):
        plan = self._same_moment_plan()
        self.obs["ending_state"]["characters"][1]["wardrobe_state_id"]["value"] = "WARD_B_D1_RED_JACKET"
        self.assertIn("WARDROBE_MISMATCH", codes(check_transition(self.obs, plan, self.recs["ledger"], 2)))

    def test_appendix_a_observed_mug_still_in_hand(self):
        """Accepted footage left the object in hand: the next plan must adapt, not assume the plan happened."""
        plan = self._same_moment_plan()
        self.obs["ending_state"]["characters"][0]["held_objects"]["value"] = ["recipe card"]
        self.assertIn("HELD_OBJECT_DROPPED", codes(check_transition(self.obs, plan, self.recs["ledger"], 2)))
        plan["shots"][3]["characters"][0]["props_held"] = ["recipe card"]
        self.assertNotIn("HELD_OBJECT_DROPPED", codes(check_transition(self.obs, plan, self.recs["ledger"], 2)))

    def test_unaccepted_deviation_blocks(self):
        self.obs["accepted_deviations"] = [{"field": "hands", "planned": "on table", "observed": "in lap",
                                            "impact": "minor", "accepted_by_owner": False}]
        self.assertIn("UNACCEPTED_DEVIATION", codes(check_transition(self.obs, self.recs["plan"], self.recs["ledger"], 2)))


class QCEvaluation(unittest.TestCase):
    H = "a" * 64

    def test_complete_passing_report(self):
        self.assertEqual(evaluate_report(qc_report(self.H), self.H).result, qc.READY)

    def test_pass_without_evidence_is_invalid(self):
        rep = qc_report(self.H, overrides={"wardrobe": {"evidence": []}})
        with self.assertRaises(QCReportInvalid) as cm:
            evaluate_report(rep, self.H)
        self.assertEqual(cm.exception.code, "QC_NO_EVIDENCE")

    def test_unverified_is_never_a_pass(self):
        rep = qc_report(self.H, overrides={"voice_consistency": {"status": "UNVERIFIED", "evidence": []}})
        self.assertEqual(evaluate_report(rep, self.H).result, qc.INCOMPLETE)

    def test_unverified_marked_passed_is_rejected(self):
        rep = qc_report(self.H, overrides={"audio_sync": {"status": "UNVERIFIED", "evidence": []}}, overall="PASS")
        with self.assertRaises(QCReportInvalid) as cm:
            evaluate_report(rep, self.H)
        self.assertEqual(cm.exception.code, "UNVERIFIED_MARKED_PASSED")

    def test_missing_category_is_incomplete(self):
        self.assertEqual(evaluate_report(qc_report(self.H, drop=("claim_accuracy",)), self.H).result, qc.INCOMPLETE)

    def test_missing_mandatory_fields(self):
        rep = qc_report(self.H)
        del rep["checks"][0]["method"]
        with self.assertRaises(QCReportInvalid):
            evaluate_report(rep, self.H)
        rep = qc_report(self.H)
        del rep["content_sha256"]
        with self.assertRaises(QCReportInvalid):
            evaluate_report(rep, self.H)

    def test_fail_needs_severity_and_na_needs_reason(self):
        for override in ({"status": "FAIL", "notes": "x"}, {"status": "NOT_APPLICABLE", "evidence": [], "notes": ""}):
            with self.assertRaises(QCReportInvalid):
                evaluate_report(qc_report(self.H, overrides={"wardrobe": override}), self.H)

    def test_severity_rules(self):
        major = qc_report(self.H, overrides={"wardrobe": {"status": "FAIL", "severity": "MAJOR", "notes": "jacket"}})
        self.assertEqual(evaluate_report(major, self.H).result, qc.REPAIR)
        minor = qc_report(self.H, overrides={"shot_pacing": {"status": "FAIL", "severity": "MINOR", "notes": "slow"}})
        out = evaluate_report(minor, self.H)
        self.assertEqual(out.result, qc.READY)
        self.assertEqual(len(out.minor_issues), 1)
        claim = qc_report(self.H, overrides={"claim_accuracy": {"status": "FAIL", "severity": "MINOR", "notes": "x"}})
        self.assertEqual(evaluate_report(claim, self.H).result, qc.REPAIR, "compliance failures are not waivable")

    def test_requires_human_inspection_goes_to_owner_with_list(self):
        rep = qc_report(self.H, overrides={"voice_consistency": {"status": "REQUIRES_HUMAN_INSPECTION", "evidence": [],
                                                                 "notes": "listen to B's pitch at 0:12"}})
        out = evaluate_report(rep, self.H)
        self.assertEqual(out.result, qc.READY)
        self.assertEqual(len(out.human_inspection), 1)

    def test_report_for_other_footage_is_rejected(self):
        with self.assertRaises(QCReportInvalid) as cm:
            evaluate_report(qc_report("b" * 64), self.H)
        self.assertEqual(cm.exception.code, "QC_WRONG_VERSION")


class QCInStateMachine(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.enable_budget()
        self.p = self.new_project("demo", 3)
        self.generate(self.p, 1)

    def test_incomplete_qc_keeps_segment_in_qc_and_next_locked(self):
        out = self.run_qc(self.p, 1, overrides={"audio_sync": {"status": "UNVERIFIED", "evidence": []}})
        self.assertEqual(out.result, qc.INCOMPLETE)
        self.assertEqual(self.studio.segments.get(self.p, 1).state, S.QC_IN_PROGRESS)
        seg, ver = self.studio.segments.review_target(self.p, 1)
        with self.assertRaises(InvalidTransition):
            self.owner_decides("approve", self.p, 1)
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 2)

    def test_blocker_goes_to_repair(self):
        self.run_qc(self.p, 1, overrides={"script_adherence": {"status": "FAIL", "severity": "BLOCKER",
                                                               "notes": "word changed"}})
        self.assertEqual(self.studio.segments.get(self.p, 1).state, S.CHANGES_REQUESTED)

    def test_automated_changes_request_can_be_requalified_but_not_a_human_one(self):
        self.run_qc(self.p, 1, overrides={"script_adherence": {"status": "FAIL", "severity": "BLOCKER",
                                                               "notes": "false alarm later rejected"}})
        segs = self.studio.segments
        self.assertTrue(segs.can_requalify(self.p, 1))
        segs.requalify_qc(self.p, 1)
        self.assertEqual(segs.get(self.p, 1).state, S.QC_IN_PROGRESS)
        segs.record_qc(self.p, 1, qc_report(self.current_hash(self.p, 1)))
        self.assertEqual(segs.get(self.p, 1).state, S.AWAITING_APPROVAL)
        self.owner_decides("request-changes", self.p, 1)
        self.assertEqual(segs.get(self.p, 1).state, S.CHANGES_REQUESTED)
        self.assertFalse(segs.can_requalify(self.p, 1))
        with self.assertRaises(InvalidTransition):
            segs.requalify_qc(self.p, 1)

    def test_automated_ready_can_be_withdrawn_by_a_later_blocker(self):
        self.run_qc(self.p, 1)
        segs = self.studio.segments
        self.assertEqual(segs.get(self.p, 1).state, S.AWAITING_APPROVAL)
        self.assertTrue(segs.can_requalify(self.p, 1))
        segs.requalify_qc(self.p, 1)
        rep = qc_report(self.current_hash(self.p, 1))
        for c in rep["checks"]:
            if c["category"] == "script_adherence":
                c.update(status="FAIL", severity="BLOCKER", notes="found after presentation")
        segs.record_qc(self.p, 1, rep)
        self.assertEqual(segs.get(self.p, 1).state, S.CHANGES_REQUESTED)

    def test_qc_cannot_declare_its_own_pass(self):
        self.studio.segments.start_qc(self.p, 1)
        rep = qc_report(self.current_hash(self.p, 1), overrides={"wardrobe": {"status": "UNVERIFIED", "evidence": []}},
                        overall="PASS")
        with self.assertRaises(QCReportInvalid):
            self.studio.segments.record_qc(self.p, 1, rep)
        self.assertEqual(self.studio.segments.get(self.p, 1).state, S.QC_IN_PROGRESS)


class DownstreamRevalidation(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.enable_budget()
        self.p = self.new_project("demo", 3)
        for i in (1, 2):
            self.produce_and_approve(self.p, i)

    def test_changed_earlier_segment_requires_revalidation_of_all_downstream(self):
        """Owner decision OD-007: every later approved segment is potentially affected."""
        versions_before = {i: self.studio.segments.get(self.p, i).current_version for i in (2,)}
        self.owner_decides("reopen", self.p, 1, reason="new opening")
        self.generate(self.p, 1, reason="repair", params={"prompt": "opening v2"})
        self.pass_qc(self.p, 1)
        self.owner_decides("approve", self.p, 1)
        self.assertEqual(self.studio.segments.affected_by_change(self.p, 1), [2])
        for i in (2,):
            ok, why = self.studio.segments.approval_status(self.p, i)
            self.assertFalse(ok)
            self.assertIn("revalidate", why)
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 3)
        self.assertEqual(next_action(self.studio, self.p)["actor"], "owner")
        self.owner_decides("approve", self.p, 2)  # owner revalidates; nothing is regenerated
        self.generate(self.p, 3)
        self.assertEqual({i: self.studio.segments.get(self.p, i).current_version for i in (2,)}, versions_before,
                         "unaffected footage must not be regenerated")

    def test_cannot_reapprove_a_valid_approval(self):
        with self.assertRaises(InvalidTransition):
            self.owner_decides("approve", self.p, 2)


class Resume(StudioTestCase):
    def test_next_action_reads_stored_state(self):
        self.enable_budget()
        p = self.new_project("demo", 2)
        self.assertIn("generate", next_action(self.studio, p)["action"])
        self.generate(p, 1)
        self.pass_qc(p, 1)
        self.restart()
        r = next_action(self.studio, p)
        self.assertEqual((r["segment"], r["state"], r["actor"]), (1, S.AWAITING_APPROVAL, "owner"))
        self.assertIn("studio approve demo 1", r["action"])

    def test_next_action_reports_sop_problem(self):
        p = self.new_project("demo", 1)
        (self.root / "sop" / "test-sop.pdf").write_bytes(b"changed")
        self.assertTrue(any("SOP" in b for b in next_action(self.studio, p)["blockers"]))


class FakePlanner(CreativePlanner):
    name = "claude-code-session"

    def __init__(self, output):
        self.output = output

    def _run(self, task):
        return self.output


class ExternalPlanner(FakePlanner):
    name = "openai"
    external = True


class CreativeProviders(StudioTestCase):
    def setUp(self):
        super().setUp()
        cfg = {"providers": {"claude-code-session": {"enabled": True, "external": False, "paid": False},
                             "openai": {"enabled": False, "external": True, "paid": True,
                                        "external_sharing_authorized": False}}}
        (self.root / "config" / "creative_providers.json").write_text(json.dumps(cfg), encoding="utf-8")
        self.recs = F.build_records("x" * 64, "y" * 64)

    def test_disabled_external_provider_is_blocked(self):
        task = CreativeTask("critique_plan", "fixture-demo", {}, shares_brand_assets=True)
        self.assertBlocked(CreativeProviderBlocked, "PROVIDER_DISABLED", run_creative_task, self.root,
                           ExternalPlanner("x"), task)

    def test_enabled_external_provider_still_needs_sharing_authorization(self):
        cfg = json.loads((self.root / "config" / "creative_providers.json").read_text(encoding="utf-8"))
        cfg["providers"]["openai"]["enabled"] = True
        (self.root / "config" / "creative_providers.json").write_text(json.dumps(cfg), encoding="utf-8")
        task = CreativeTask("critique_plan", "fixture-demo", {}, shares_brand_assets=True)
        self.assertBlocked(CreativeProviderBlocked, "SHARING_NOT_AUTHORIZED", run_creative_task, self.root,
                           ExternalPlanner("x"), task)

    def test_ai_output_is_validated_like_any_record(self):
        bad_plan = json.loads(json.dumps(self.recs["plan"]))
        bad_plan["shots"][0]["audio"]["lines"][0]["text"] = "an improvised line"
        ctx = {k: self.recs[k] for k in ("ledger", "manifest", "claims")}
        res = run_creative_task(self.root, FakePlanner(bad_plan), CreativeTask("draft_shot_plan", "fixture-demo", {}),
                                context=ctx)
        self.assertEqual(res.method, "ai_judgment")
        self.assertIn("SCRIPT_TEXT_CHANGED", {i.code for i in res.issues})


class ContinuityAgainstApprovals(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.enable_budget()
        self.new_project(F.PROJECT_ID, 2)
        self.generate(F.PROJECT_ID, 1)
        self.pass_qc(F.PROJECT_ID, 1)

    def test_accepted_record_requires_valid_approval_of_that_exact_version(self):
        h = self.current_hash(F.PROJECT_ID, 1)
        rec = F.observed_ending(h)
        self.assertIn("ACCEPTED_WITHOUT_APPROVAL", codes(check_record_against_approval(rec, self.studio)))
        self.owner_decides("approve", F.PROJECT_ID, 1)
        self.assertEqual(check_record_against_approval(rec, self.studio), [])
        stale = F.observed_ending("0" * 64)
        self.assertIn("STALE_CONTINUITY_RECORD", codes(check_record_against_approval(stale, self.studio)))


if __name__ == "__main__":
    unittest.main()
