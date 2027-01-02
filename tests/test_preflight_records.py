"""Deterministic preflight of structured records, using a fictional synthetic project."""

import unittest

from fixtures import synthetic_project as F
from helpers import ROOT, StudioTestCase

from studio.project import preflight_summary, run_preflight
from studio.validation import validate_ledger, validate_mega_context


class Preflight(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.recs = F.write_project(self.root)
        self.pdir = self.root / "projects" / F.PROJECT_ID
        self.settings = {"words_per_second": 2.5, "final_segment_tolerance_seconds": 2.0,
                         "target_segment_seconds": 30, "provider_max_segment_seconds": None}

    def issues(self, recs=None, settings=None):
        if recs is not None:
            F.save(self.pdir, recs)
        return run_preflight(self.root, F.PROJECT_ID, settings or self.settings)

    def codes(self, recs=None, settings=None, severities=("BLOCKER", "MAJOR", "MINOR")):
        return {i.code for i in self.issues(recs, settings) if i.severity in severities}

    def assertFlags(self, code, recs=None, settings=None):
        found = self.codes(recs, settings, severities=("BLOCKER", "MAJOR", "MINOR", "INFO"))
        self.assertIn(code, found)

    # ------------------------------------------------------------------ baseline
    def test_valid_fixture_passes_deterministic_preflight(self):
        issues = self.issues()
        self.assertTrue(preflight_summary(issues)["passed"], [i.as_dict() for i in issues if i.severity != "INFO"])
        self.assertIn("PROVIDER_LIMIT_UNVERIFIED", {i.code for i in issues})  # honest about unknown limits

    # ------------------------------------------------------------------ required fields
    def test_missing_required_shot_field(self):
        r = F.clone(self.recs)
        del r["plan"]["shots"][1]["boundary"]["completed_action"]
        self.assertFlags("MISSING_FIELD", r)

    def test_missing_record_file(self):
        (self.pdir / "claims" / "register.json").unlink()
        self.assertFlags("RECORD_MISSING")

    def test_unknown_aspect_ratio_blocks(self):
        r = F.clone(self.recs)
        r["project"]["settings"]["aspect_ratio"] = "unknown"
        self.assertFlags("SETTING_UNKNOWN", r)
        self.assertFalse(preflight_summary(self.issues(r))["passed"])

    # ------------------------------------------------------------------ script ledger and coverage
    def test_ledger_problems(self):
        r = F.clone(self.recs)
        r["ledger"]["lines"][2]["line_id"] = "L002"
        r["ledger"]["lines"][3]["speaker"] = None
        r["ledger"]["lines"][5]["ambiguity"] = "could be A or B"
        r["ledger"]["locked"] = False
        codes = {i.code for i in validate_ledger(r["ledger"])}
        self.assertTrue({"DUPLICATE_LINE_ID", "SPEAKER_MISSING", "AMBIGUOUS_LINE", "SCRIPT_NOT_LOCKED"} <= codes, codes)

    def test_line_not_covered(self):
        r = F.clone(self.recs)
        r["plan"]["shots"][1]["audio"]["lines"] = []
        self.assertFlags("LINE_NOT_COVERED", r)

    def test_line_duplicated(self):
        r = F.clone(self.recs)
        r["plan"]["shots"][1]["audio"]["lines"].append(dict(r["plan"]["shots"][0]["audio"]["lines"][0]))
        self.assertFlags("LINE_DUPLICATED", r)

    def test_lines_out_of_order(self):
        r = F.clone(self.recs)
        s = r["plan"]["shots"]
        s[0]["audio"]["lines"], s[1]["audio"]["lines"] = s[1]["audio"]["lines"], s[0]["audio"]["lines"]
        self.assertFlags("LINE_ORDER_CHANGED", r)

    def test_script_text_changed_or_speaker_swapped(self):
        r = F.clone(self.recs)
        r["plan"]["shots"][0]["audio"]["lines"][0]["text"] = "I found the recipe card in the drawer."
        r["plan"]["shots"][1]["audio"]["lines"][0]["speaker"] = "CHAR_A"
        codes = self.codes(r)
        self.assertIn("SCRIPT_TEXT_CHANGED", codes)
        self.assertIn("SPEAKER_CHANGED", codes)

    def test_stage_direction_cannot_be_spoken(self):
        r = F.clone(self.recs)
        r["plan"]["shots"][0]["audio"]["lines"].insert(0, {"line_id": "L001", "text": "Morning. A kitchen.",
                                                          "speaker": "CHAR_A", "delivery": "x", "presence": "on_screen"})
        self.assertFlags("STAGE_DIRECTION_SPOKEN", r)

    def test_script_source_changed(self):
        (self.pdir / "inputs" / "script.txt").write_bytes(b"A: a different script")
        codes = self.codes()
        self.assertIn("STALE_ASSET", codes)

    def test_unregistered_claim_holds_production(self):
        r = F.clone(self.recs)
        r["ledger"]["lines"][5]["contains_claim"] = True
        r["ledger"]["lines"][5]["claim_ids"] = ["CLM001"]
        r["claims"]["claims"] = [{"claim_id": "CLM001", "line_ids": ["L006"], "text": "fictional claim",
                                  "status": "needs_compliance_review", "evidence_ref": None, "decided_by": None}]
        self.assertFlags("CLAIM_HOLD", r)

    def test_owner_default_aspect_ratio_and_resolution(self):
        """OD-001/OD-002: 9:16 and 480p unless an owner-approved exception is recorded."""
        r = F.clone(self.recs)
        r["project"]["settings"]["aspect_ratio"] = "16:9"
        r["project"]["settings"]["resolution"] = "720p"
        codes = self.codes(r)
        self.assertIn("SETTING_NOT_APPROVED", codes)
        r["project"]["settings_exceptions"] = [
            {"setting": "aspect_ratio", "value": "16:9", "owner_approval_ref": "chat 2026-12-01"},
            {"setting": "resolution", "value": "720p", "owner_approval_ref": "chat 2026-12-01"}]
        self.assertNotIn("SETTING_NOT_APPROVED", self.codes(r))

    def test_approved_claim_needs_substantiation_and_clearance(self):
        """OD-005: creative approval alone never makes a claim approved."""
        r = F.clone(self.recs)
        r["ledger"]["lines"][5]["contains_claim"] = True
        r["ledger"]["lines"][5]["claim_ids"] = ["CLM001"]
        claim = {"claim_id": "CLM001", "line_ids": ["L006"], "text": "fictional claim",
                 "status": "approved_substantiated", "evidence_ref": None, "decided_by": "owner",
                 "clearance": {"by": "owner", "role": "creative_approval", "date": "2026-11-23", "ref": "chat"}}
        r["claims"]["claims"] = [claim]
        codes = self.codes(r)
        self.assertIn("CLAIM_NOT_SUBSTANTIATED", codes)
        self.assertIn("CLAIM_NOT_CLEARED", codes)
        claim.update(evidence_ref="fictional-study.pdf",
                     clearance={"by": "Fictional Compliance", "role": "compliance", "date": "2026-11-23", "ref": "C-1"})
        codes = self.codes(r)
        self.assertNotIn("CLAIM_NOT_CLEARED", codes)
        self.assertNotIn("CLAIM_HOLD", codes)

    # ------------------------------------------------------------------ shots and segments
    def test_duplicate_shot_id(self):
        r = F.clone(self.recs)
        r["plan"]["shots"][1]["shot_id"] = "S01"
        self.assertFlags("DUPLICATE_SHOT_ID", r)

    def test_missing_shot_reference(self):
        r = F.clone(self.recs)
        r["plan"]["shots"][0]["next_shot_id"] = "S99"
        self.assertFlags("MISSING_SHOT", r)

    def test_invalid_segment_ordering(self):
        r = F.clone(self.recs)
        r["plan"]["segments"][0]["index"], r["plan"]["segments"][1]["index"] = 2, 1
        self.assertFlags("SEGMENT_ORDER", r)

    def test_shot_in_two_segments_or_final_not_last(self):
        r = F.clone(self.recs)
        r["plan"]["segments"][1]["shot_ids"] = ["S03", "S04"]
        r["plan"]["segments"][0]["is_final"] = True
        codes = self.codes(r)
        self.assertIn("SEGMENT_SHOT_MAPPING", codes)
        self.assertIn("FINAL_SEGMENT", codes)

    def test_final_segment_padded_to_30_seconds_is_blocked(self):
        r = F.clone(self.recs)
        r["plan"]["segments"][1]["planned_seconds"] = 30.0
        self.assertFlags("FINAL_SEGMENT_PADDED", r)

    def test_short_final_segment_is_fine(self):
        self.assertNotIn("FINAL_SEGMENT_PADDED", self.codes())
        self.assertEqual(self.recs["plan"]["segments"][1]["planned_seconds"], 5.0)

    def test_only_the_last_segment_may_be_short(self):
        settings = dict(self.settings, min_segment_seconds=25)
        self.assertEqual([i.ref for i in self.issues(settings=settings) if i.code == "SEGMENT_UNDER_TARGET"], ["SEG01"])     # 17 s; the 5 s last one is fine
        r = F.clone(self.recs)
        r["plan"]["segments"][0]["planned_seconds"] = 26.0
        self.assertNotIn("SEGMENT_UNDER_TARGET", self.codes(r, settings))

    def test_unsupported_duration_once_provider_limit_is_known(self):
        settings = dict(self.settings, provider_max_segment_seconds=15)
        self.assertFlags("UNSUPPORTED_DURATION", settings=settings)

    def test_dialogue_crammed(self):
        r = F.clone(self.recs)
        r["plan"]["shots"][0]["timing"]["estimated_seconds"] = 1.0
        self.assertFlags("DIALOGUE_CRAMMED", r)

    def test_shot_without_purpose(self):
        r = F.clone(self.recs)
        r["plan"]["shots"][2]["purpose"] = "filler"
        self.assertFlags("SHOT_WITHOUT_PURPOSE", r)

    # ------------------------------------------------------------------ assets and approvals
    def test_stale_asset_file(self):
        (self.pdir / "inputs" / "character_sheet.png").write_bytes(b"regenerated sheet, different identity")
        self.assertFlags("STALE_ASSET")

    def test_unapproved_character_sheet_blocks(self):
        r = F.clone(self.recs)
        r["manifest"]["assets"][1]["approval_status"] = "pending"
        self.assertFlags("UNAPPROVED_ASSET", r)

    def test_superseded_asset_reference_is_stale(self):
        r = F.clone(self.recs)
        r["manifest"]["assets"][1]["approval_status"] = "superseded"
        self.assertFlags("STALE_ASSET_REFERENCE", r)

    def test_derived_asset_from_unapproved_parent(self):
        r = F.clone(self.recs)
        r["manifest"]["assets"][1]["approval_status"] = "pending"
        r["manifest"]["assets"].append(dict(r["manifest"]["assets"][1], asset_id="AST_CROP_A", type="character_derived",
                                            approval_status="approved", derived_from="AST_CHARSHEET_V1"))
        self.assertFlags("DERIVED_FROM_UNAPPROVED", r)

    def test_product_shot_needs_approved_product_asset(self):
        r = F.clone(self.recs)
        r["plan"]["shots"][3]["product"] = {"appears": True, "asset_ids": []}
        self.assertFlags("PRODUCT_REFERENCE_MISSING", r)
        r["plan"]["shots"][3]["product"] = {"appears": True, "asset_ids": ["AST_PACKAGING_UNKNOWN"]}
        self.assertFlags("UNKNOWN_ASSET", r)

    def test_character_shot_without_identity_reference(self):
        r = F.clone(self.recs)
        r["plan"]["shots"][0]["characters"][0]["reference_asset_ids"] = []
        self.assertFlags("IDENTITY_REFERENCE_MISSING", r)

    def test_speaking_character_without_voice(self):
        r = F.clone(self.recs)
        r["plan"]["characters"][0]["voice_id"] = None
        self.assertFlags("NO_VOICE_ID", r)

    # ------------------------------------------------------------------ logic: wardrobe, props, time
    def test_same_scene_wardrobe_change_without_reason(self):
        r = F.clone(self.recs)
        r["plan"]["shots"][1]["characters"][1]["wardrobe_state_id"] = "WARD_B_RED_JACKET"
        self.assertFlags("WARDROBE_CHANGED_SAME_SCENE", r)

    def test_new_day_same_outfit_is_questioned_not_blocked(self):
        r = F.clone(self.recs)
        s4 = r["plan"]["shots"][3]
        s4["boundary"]["intentional_changes"] = []
        s4["boundary"]["carry_forward"] = []
        for c, prev in zip(s4["characters"], r["plan"]["shots"][2]["characters"]):
            c["wardrobe_state_id"] = prev["wardrobe_state_id"]
        issues = self.issues(r)
        self.assertIn("SAME_WARDROBE_NEW_DAY", {i.code for i in issues if i.severity == "MINOR"})

    def test_new_day_without_cue(self):
        r = F.clone(self.recs)
        r["plan"]["shots"][3]["boundary"]["day_change_cue"] = None
        self.assertFlags("DAY_CHANGE_WITHOUT_CUE", r)

    def test_prop_disappears(self):
        r = F.clone(self.recs)
        r["plan"]["shots"][2]["boundary"]["intentional_changes"] = []
        self.assertFlags("PROP_DISAPPEARS", r)

    def test_time_reversal(self):
        r = F.clone(self.recs)
        r["plan"]["shots"][3]["story_day"] = 0
        self.assertFlags("TIME_REVERSAL", r)

    # ------------------------------------------------------------------ mega context
    def test_mega_context_sections(self):
        r = F.clone(self.recs)
        r["mega_context"] = r["mega_context"].replace("## 9. Audio direction", "## Audio")
        self.assertFlags("MEGA_CONTEXT_SECTION_MISSING", r)

    def test_blank_template_is_not_a_valid_mega_context(self):
        text = (ROOT / "templates" / "mega-context.template.md").read_text(encoding="utf-8")
        codes = {i.code for i in validate_mega_context(text)}
        self.assertIn("TEMPLATE_PLACEHOLDER", codes)
        self.assertNotIn("MEGA_CONTEXT_SECTION_MISSING", codes, "template must contain all 12 SOP sections")


if __name__ == "__main__":
    unittest.main()
