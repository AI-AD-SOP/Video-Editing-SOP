"""Phase 7: continuity engine, mandatory pre-generation gate, owner asset/plan approvals, briefs, previews.

All projects are SYNTHETIC fixtures (the fictional Hearthstone Tea demo) in temporary studios. Owner confirmations
are simulated here only (tests/). Nothing reaches a real provider; the simulated provider writes dummy bytes.
"""

import copy
import json
import os
import re
import shutil
import unittest
from pathlib import Path

from helpers import (DEMO_PROJECT, ROOT, StudioTestCase, observe_and_accept, record_passing_continuity_review,
                     simulate_owner)
from studio.budget import BudgetBlocked
from studio.continuity import gate as gate_mod
from studio.continuity.approvals import all_asset_status, asset_subject, decide_asset
from studio.continuity.brief import brief_freshness, compile_brief
from studio.continuity.contracts import build_contracts, contract_completeness
from studio.continuity.gate import evaluate
from studio.continuity.observations import (ContinuityError, SyntheticObservationSource, accept_observation,
                                            acceptance_subject, as_planned_values, assess, current_accepted, draft,
                                            get_observation, record_observation, sha, validate_record)
from studio.continuity.reasoning import check_plan
from studio.continuity.revisions import continuity_status, downstream_impact, stale_records
from studio.continuity.scopes import for_segment, validate as validate_scopes
from studio.errors import GateBlocked, HumanConfirmationError
from studio.planning.compiler import compile_all
from studio.planning.render import render_all
from studio.planning.state import (approve_plan, current_approval_subject, plan_approval_status, record_plan_version,
                                   record_review)
from studio.planning.validate import validate_project_plan
from studio.providers import SimulatedProvider


def demo():
    plan = json.loads((DEMO_PROJECT / "plan" / "shot-plan.json").read_text(encoding="utf-8"))
    ledger = json.loads((DEMO_PROJECT / "script" / "ledger.json").read_text(encoding="utf-8"))
    return plan, ledger


def shot(plan, sid):
    return next(s for s in plan["shots"] if s["shot_id"] == sid)


def codes(found):
    return {d.code for d in found}


# ============================================================================== instruction scopes (Phase 6 fix)
class InstructionScopes(unittest.TestCase):
    def setUp(self):
        self.plan, self.ledger = demo()

    def texts(self, items):
        return {i["text"] for i in items}

    def test_maya_visibility_stays_shot_specific(self):
        ins = for_segment(self.plan, "SEG01")
        self.assertIn("do not show Maya", self.texts(ins["shot"]["S01"]))
        for grp in ("global", "segment"):
            self.assertNotIn("do not show Maya", self.texts(ins[grp]))
        for sid in ("S02", "S03", "S05", "S07"):
            self.assertNotIn("do not show Maya", self.texts(ins["shot"][sid]))

    def test_no_face_shown_only_in_the_insert(self):
        ins = for_segment(self.plan, "SEG02")
        s12 = " ".join(self.texts(ins["shot"]["S12"]))
        self.assertIn("no face shown", s12)
        everywhere_else = " ".join(self.texts(ins["segment"]) | self.texts(ins["global"]) |
                                   {t for sid in ("S09", "S10", "S11", "S13") for t in self.texts(ins["shot"][sid])})
        self.assertNotIn("no face shown", everywhere_else)

    def test_segment_wide_rule_is_segment_wide_without_repetition(self):
        for sid in ("S09", "S10", "S11", "S12", "S13"):  # wardrobe is NOT repeated in the shots any more
            self.assertFalse(any("Day 8 wardrobe" in t for t in shot(self.plan, sid)["generation"]["critical_instructions"]))
        ins = for_segment(self.plan, "SEG02")
        self.assertTrue(any("Day 8 wardrobe" in i["text"] for i in ins["segment"]))
        ins3 = for_segment(self.plan, "SEG03")  # reviewer v3: identity was missing for S15; now character-scoped
        self.assertIn("CHAR_MAYA", ins3["character"])

    def test_repeating_a_shot_rule_never_promotes_it(self):
        p = copy.deepcopy(self.plan)
        for s in p["shots"]:
            if s["segment_id"] == "SEG03":
                s["generation"]["prohibited_changes"].append("no rain")
        ins = for_segment(p, "SEG03")
        self.assertNotIn("no rain", self.texts(ins["segment"]) | self.texts(ins["global"]))
        self.assertIn("no rain", self.texts(ins["shot"]["S14"]))

    def test_mandatory_requirements_cannot_be_overridden(self):
        p = copy.deepcopy(self.plan)
        p["instructions"].append({"instruction_id": "I-BAD", "scope": "shot", "target": "S15", "kind": "critical",
                                  "source": "plan", "text": "show the URL as text", "overrides": "U-NO-ADDED-TEXT",
                                  "reason": "CTA"})
        self.assertIn("MANDATORY_OVERRIDE", {i.code for i in validate_scopes(p)})
        ins = for_segment(p, "SEG03")
        self.assertIn("U-NO-ADDED-TEXT", {i["id"] for i in ins["global"]}, "mandatory rule still applies")

    def test_narrow_override_applies_only_where_targeted(self):
        p = copy.deepcopy(self.plan)
        p["instructions"].append({"instruction_id": "I-S02-SOB", "scope": "shot", "target": "S02", "kind": "critical",
                                  "source": "plan", "text": "a single soft sniff is allowed here",
                                  "overrides": "I-NO-SOB", "reason": "test of a narrow override"})
        self.assertFalse([i for i in validate_scopes(p) if i.severity in ("BLOCKER", "MAJOR")])
        base = next(i for i in for_segment(p, "SEG01")["global"] if i["id"] == "I-NO-SOB")
        self.assertEqual(base["except_in"], ["S02"])

    def test_bad_scope_target_is_rejected(self):
        p = copy.deepcopy(self.plan)
        p["instructions"].append({"instruction_id": "I-X", "scope": "character", "target": "CHAR_NOBODY",
                                  "kind": "critical", "source": "plan", "text": "x"})
        self.assertIn("INSTRUCTION_TARGET", {i.code for i in validate_scopes(p)})


# ============================================================================== planned-state reasoning
class PlannedContinuity(unittest.TestCase):
    def setUp(self):
        self.plan, self.ledger = demo()

    def run_plan(self, p):
        return check_plan(p, self.ledger)[0]

    def same_moment_pair_with_holder(self, p):
        for c in build_contracts(p, self.ledger):
            if c["classification"] in ("reaction_cut", "motivated_angle_change", "same_scene_continuation"):
                for cid, x in c["required_opening"]["characters"].items():
                    y = c["required_ending"]["characters"].get(cid, {})
                    if x.get("on_screen") and y.get("on_screen") and y.get("holding"):
                        return c, cid, y["holding"][0]
        self.fail("demo has no same-moment pair with a held object")

    def test_demo_plan_is_clean(self):
        found = self.run_plan(self.plan)
        self.assertFalse([d for d in found if d.category in ("blocking", "requires_repair")], [d.code for d in found])
        self.assertEqual({d.code for d in found}, {"WARDROBE_CHANGE_INTENTIONAL"})  # Day 1 -> Day 8 is intentional

    def test_wardrobe_change_inside_one_conversation_is_blocked(self):
        p = copy.deepcopy(self.plan)
        for c in shot(p, "S03")["characters"]:
            if c["character_id"] == "CHAR_MAYA":
                c["wardrobe_state_id"] = "WARD_MAYA_D8"
        d = next(d for d in self.run_plan(p) if d.code == "WARDROBE_CHANGE_IN_CONTINUOUS_MOMENT")
        self.assertEqual(d.category, "blocking")

    def test_unexplained_wardrobe_change_same_day_new_location(self):
        p = copy.deepcopy(self.plan)
        for c in shot(p, "S11")["characters"]:
            if c["character_id"] == "CHAR_MAYA":
                c["wardrobe_state_id"] = "WARD_MAYA_D1"
        self.assertIn("WARDROBE_CHANGE_UNEXPLAINED", codes(self.run_plan(p)))

    def test_time_reversal_and_night_to_day(self):
        p = copy.deepcopy(self.plan)
        shot(p, "S10")["story_day"] = 1
        self.assertIn("TIME_REVERSAL", codes(self.run_plan(p)))
        p = copy.deepcopy(self.plan)
        shot(p, "S03")["story_time"], shot(p, "S04")["story_time"] = "night", "morning"
        self.assertIn("TIME_JUMP_IN_CONTINUOUS_MOMENT", codes(self.run_plan(p)))

    def test_valid_time_jump_and_flashback_are_allowed(self):
        cs = {c["contract_id"]: c for c in build_contracts(self.plan, self.ledger)}
        self.assertEqual(cs["S08->S09"]["classification"], "new_story_day")
        p = copy.deepcopy(self.plan)
        shot(p, "S10")["story_day"], shot(p, "S10")["flashback"] = 1, True
        self.assertNotIn("TIME_REVERSAL", codes(self.run_plan(p)))

    def test_cause_and_effect(self):
        p = copy.deepcopy(self.plan)
        shot(p, "S05")["requires_events"] = ["EVT_TIN_FOUND_EMPTY"]
        shot(p, "S07")["events_completed"] = ["EVT_TIN_FOUND_EMPTY"]
        self.assertIn("CAUSE_EFFECT_VIOLATION", codes(self.run_plan(p)))
        p = copy.deepcopy(self.plan)
        shot(p, "S07")["events_completed"] = ["EVT_TIN_FOUND_EMPTY"]
        shot(p, "S08")["requires_events"] = ["EVT_TIN_FOUND_EMPTY"]
        self.assertNotIn("CAUSE_EFFECT_VIOLATION", codes(self.run_plan(p)))

    def test_prop_disappearance_duplication_and_transfer(self):
        p = copy.deepcopy(self.plan)
        c, cid, prop = self.same_moment_pair_with_holder(p)
        b = shot(p, c["to"])
        b["state_in"]["characters"][cid]["holding"] = []
        for ch in b["characters"]:
            if ch["character_id"] == cid:
                ch["props_held"] = []
        self.assertIn("PROP_DISAPPEARED", codes(self.run_plan(p)))
        p = copy.deepcopy(self.plan)
        c, cid, prop = self.same_moment_pair_with_holder(p)
        a = shot(p, c["from"])
        other = next(x for x in a["state_out"]["characters"] if x != cid) if len(a["state_out"]["characters"]) > 1 else None
        if other:
            a["state_out"]["characters"][other]["holding"] = [prop]
            self.assertIn("PROP_DUPLICATED", codes(self.run_plan(p)))

    def test_location_jump_inside_a_moment(self):
        p = copy.deepcopy(self.plan)
        shot(p, "S03")["location_id"] = "LOC_PORCH"
        self.assertIn("LOCATION_JUMP", codes(self.run_plan(p)))

    def test_screen_direction_reversal_vs_declared_axis_change(self):
        p = copy.deepcopy(self.plan)
        hit = None
        for c in build_contracts(p, self.ledger):
            if c["classification"] in ("reaction_cut", "motivated_angle_change"):
                for cid, sd in c["screen_direction"].items():
                    if sd["before"] and "left" in str(sd["before"]) and c["required_ending"]["characters"].get(cid, {}).get("on_screen"):
                        hit = (c, cid)
                        break
            if hit:
                break
        c, cid = hit
        for ch in shot(p, c["to"])["characters"]:
            if ch["character_id"] == cid:
                ch["screen_position"] = "right third"
        here = lambda: {d.code for d in self.run_plan(p) if d.where == c["contract_id"]}  # noqa: E731
        self.assertIn("SCREEN_DIRECTION_REVERSAL", here())
        shot(p, c["from"])["boundary"]["intentional_changes"].append(
            {"field": f"screen_side:{cid}", "to": "right", "reason": "deliberate axis change (test)"})
        self.assertNotIn("SCREEN_DIRECTION_REVERSAL", here())

    def test_missing_repeated_and_split_dialogue(self):
        p = copy.deepcopy(self.plan)
        shot(p, "S04")["audio"]["lines"] = []
        self.assertIn("DIALOGUE_MISSING", codes(self.run_plan(p)))
        p = copy.deepcopy(self.plan)
        shot(p, "S10")["audio"]["lines"].append(copy.deepcopy(shot(p, "S08")["audio"]["lines"][0]))
        self.assertIn("DIALOGUE_REPEATED", codes(self.run_plan(p)))
        p = copy.deepcopy(self.plan)  # a line continuing across a SEGMENT boundary is never allowed
        shot(p, "S09")["audio"]["lines"].insert(0, copy.deepcopy(shot(p, "S08")["audio"]["lines"][-1]))
        cs = {c["contract_id"]: c for c in build_contracts(p, self.ledger)}
        self.assertTrue(any("splits line" in m for m in contract_completeness(cs["S08->S09"])))

    def test_unfinished_action_at_a_generation_boundary(self):
        p = copy.deepcopy(self.plan)
        shot(p, "S08")["boundary"]["pending_action"] = "Otis reaching for his mug"
        found = self.run_plan(p)
        self.assertTrue(any(d.code == "CONTRACT_INCOMPLETE" and "unfinished" in d.reason for d in found))

    def test_missing_contract(self):
        p = copy.deepcopy(self.plan)
        p["transitions"] = [t for t in p["transitions"] if not (t["from_shot"] == "S08")]
        self.assertTrue(any(d.code == "CONTRACT_INCOMPLETE" and "no planned transition" in d.reason
                            for d in self.run_plan(p)))

    def test_identity_and_product_attributed_change(self):
        p = copy.deepcopy(self.plan)
        shot(p, "S09")["boundary"]["intentional_changes"].append({"field": "identity:CHAR_OTIS", "to": "younger face",
                                                                   "reason": "test"})
        self.assertIn("PERMANENT_IDENTITY_CHANGE", codes(self.run_plan(p)))
        p = copy.deepcopy(self.plan)
        p["character_development"][-1]["reason_for_change"] = "he looks healthier because he drinks from TIN_NEW"
        d = next(d for d in self.run_plan(p) if d.code == "PRODUCT_ATTRIBUTED_CHANGE")
        self.assertEqual(d.category, "blocking")


# ============================================================================== fallback splits (Phase 6 fix)
class FallbackSplits(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.p = self.new_project("fb", 3)
        self.pdir = self.root / "projects" / "fb"

    def edit(self, fn):
        f = self.pdir / "plan" / "shot-plan.json"
        d = json.loads(f.read_text(encoding="utf-8"))
        fn(d)
        f.write_text(json.dumps(d, indent=1), encoding="utf-8")

    def test_fallback_split_without_complete_contract_is_not_production_ready(self):
        def strip(d):
            for t in d["transitions"]:
                if t["from_shot"] == "S04":
                    t["must_match"] = []
        self.edit(strip)
        found = {i.code for i in validate_project_plan(self.root, "fb")}
        self.assertIn("FALLBACK_SPLIT_INCOMPLETE", found)

    def test_fallback_mentioned_only_in_prose_is_flagged(self):
        self.edit(lambda d: d["segments"][0].pop("fallback_splits"))
        self.assertIn("FALLBACK_SPLIT_UNSTRUCTURED", {i.code for i in validate_project_plan(self.root, "fb")})


# ============================================================================== observations and actual-ending logic
def split_seg01(test, project):
    """Activate the SEG01 fallback split (S01-S04 | S05-S08) so a segment boundary continues the same moment.
    Records a new plan version and re-approves it as the simulated owner (tests only)."""
    pdir = test.root / "projects" / project
    f = pdir / "plan" / "shot-plan.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    segs = d["segments"]
    a = dict(segs[0], segment_id="SEG01", shot_ids=["S01", "S02", "S03", "S04"], fallback_splits=[])
    b = dict(segs[0], segment_id="SEG01B", index=2, shot_ids=["S05", "S06", "S07", "S08"], fallback_splits=[],
             start_state="Maya standing left of the table, Otis seated (same moment as the end of SEG01)")
    sh = {s["shot_id"]: s for s in d["shots"]}
    a["planned_seconds"] = round(sum(sh[x]["timing"]["estimated_seconds"] for x in a["shot_ids"]), 1)
    b["planned_seconds"] = round(sum(sh[x]["timing"]["estimated_seconds"] for x in b["shot_ids"]), 1)
    a["rationale"] = b["rationale"] = "the planned S04 -> S05 cut became a segment boundary (test)"
    rest = [dict(g, index=g["index"] + 1) for g in segs[1:]]
    d["segments"] = [a, b] + rest
    for x in b["shot_ids"]:
        sh[x]["segment_id"] = "SEG01B"
    for t in d["transitions"]:
        if t["from_shot"] == "S04":
            t["boundary"] = True
    for i in d.get("instructions", []):
        if i.get("target") == "SEG01":
            d["instructions"].append(dict(i, instruction_id=i["instruction_id"] + "-B", target="SEG01B"))
            break
    d["plan_version"] += 1
    f.write_text(json.dumps(d, indent=1), encoding="utf-8")
    shutil.rmtree(pdir / "plan" / "briefs")
    (pdir / "plan" / "briefs").mkdir()
    render_all(pdir, "test")
    compile_all(pdir)
    s = test.studio
    record_plan_version(s, project, note="fallback split activated", authored_by="test", synthetic=True)
    for p in "ABCDEFG":
        record_review(s, project, review_pass=p, reviewer_type="deterministic" if p == "A" else "ai_independent",
                      reviewer_id="test", result="pass", findings=[])
    approve_plan(s, project, simulate_owner(current_approval_subject(s, project)))
    record_passing_continuity_review(test, project)
    s.segments.add_segments(project, 1)
    s.segments.mark_planned(project, 4)


class ActualEndingInformsNextSegment(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.enable_budget()
        self.p = self.new_project("act", 3)
        split_seg01(self, self.p)
        self.pdir = self.root / "projects" / self.p
        self.plan = json.loads((self.pdir / "plan" / "shot-plan.json").read_text(encoding="utf-8"))
        self.ledger = json.loads((self.pdir / "script" / "ledger.json").read_text(encoding="utf-8"))
        self.assertTrue(validate_project_plan(self.root, self.p) is not None)
        self.produce_and_approve(self.p, 1)

    def observation(self, overrides, record=True):
        vals = as_planned_values(self.plan, self.ledger, 1)
        vals.update(overrides)
        seg = self.studio.segments.get(self.p, 1)
        rec = draft(self.plan, self.ledger, 1, seg.approved_version, seg.approved_hash, project_id=self.p, synthetic=True)
        rec = SyntheticObservationSource(vals).inspect(None, rec)
        return record_observation(self.studio, self.p, rec, recorded_by="test") if record else rec

    def accept(self, uid):
        row, rec = get_observation(self.studio, uid)
        adj = assess(self.plan, self.ledger, rec)["adjustments"]
        return accept_observation(self.studio, self.p, uid, simulate_owner(
            acceptance_subject(self.p, 1, row["version_no"], row["record_sha256"], sha(adj))), plan=self.plan,
            ledger=self.ledger)

    def test_boundary_is_a_same_moment_continuation(self):
        c = next(c for c in build_contracts(self.plan, self.ledger) if c["contract_id"] == "S04->S05")
        self.assertEqual((c["boundary_type"], c["classification"]), ("segment", "motivated_angle_change"))

    def test_segment_two_is_refused_without_an_accepted_observation(self):
        provider = SimulatedProvider(cost=1)
        before = self.tx_count()
        err = self.assertBlocked(GateBlocked, "PRE_GENERATION_GATE", self.generate, self.p, 2, provider=provider,
                                 auto_observe=False)
        self.assertIn("previous_ending", str(err))
        self.assertEqual((provider.calls, self.tx_count()), (0, before), "nothing dispatched, nothing reserved")

    def test_planned_vs_actual_difference_corrects_the_next_brief(self):
        plan_end = as_planned_values(self.plan, self.ledger, 1)
        cid = next(k.split(".")[1] for k in plan_end if k.endswith(".position"))
        uid = self.observation({f"characters.{cid}.position": "two steps further left, beside the window (actual)"})
        a = assess(self.plan, self.ledger, get_observation(self.studio, uid)[1])
        self.assertTrue(any(d.category == "requires_plan_adjustment" for d in a["next"]))
        self.assertEqual(len(a["adjustments"]), 1)
        b = self.prepare_brief(self.p, 2)
        self.assertEqual(b["status"], "BLOCKED", "not accepted yet")
        self.accept(uid)
        b = self.prepare_brief(self.p, 2)
        opening = b["required_next_opening"]["characters"][cid]
        self.assertEqual(opening["position"], "two steps further left, beside the window (actual)")
        self.assertTrue(opening["_adjusted"])
        self.generate(self.p, 2, params={"prompt": "seg 2", "brief_sha256": b["brief_sha256"]})
        self.assertEqual(self.studio.segments.get(self.p, 2).current_version, 1)

    def test_serious_defects_cannot_be_accepted(self):
        cid = next(k.split(".")[1] for k in as_planned_values(self.plan, self.ledger, 1) if k.endswith(".position"))
        for override, code in (({f"characters.{cid}.identity_match": False}, "IDENTITY_DRIFT"),
                               ({f"characters.{cid}.wardrobe_state_id": "WARD_MAYA_D8" if "MAYA" in cid else "WARD_OTIS_D8"},
                                "WARDROBE"),
                               ({"dialogue.last_completed_line_id": "L003"}, "DIALOGUE_BOUNDARY_MISMATCH"),
                               ({f"characters.{cid}.holding": "unknown"}, "MUST_MATCH_UNVERIFIED")):
            uid = self.observation(override)
            with self.assertRaises(ContinuityError) as cm:
                self.accept(uid)
            self.assertEqual(cm.exception.code, "OBSERVATION_NOT_ACCEPTABLE")
            self.assertIn(code.split("_")[0], str(cm.exception))

    def test_prop_seen_off_screen_needs_no_holder(self):
        rec = self.observation({}, record=False)
        prop = {"prop_id": "PROP_TEST", "holder": "unknown", "hand": "unknown", "location": "unknown",
                "visible": "unknown", "condition": "unknown"}
        rec["ending_state"]["props"] = [prop]
        hit = lambda: any(d.code == "MUST_MATCH_UNVERIFIED" and d.entity == "PROP_TEST"
                          for d in assess(self.plan, self.ledger, rec)["next"])
        if not hit():
            self.skipTest("fixture cut does not carry props")
        prop["visible"] = {"value": False, "status": "observed", "method": "frame_inspection", "evidence": ["F-LAST"]}
        self.assertFalse(hit(), "a prop verified off screen at the cut has no holder to match")

    def test_planned_values_are_never_assumed(self):
        rec = self.observation({}, record=False)
        rec["ending_state"]["characters"][0]["position"] = {"value": "x", "status": "observed",
                                                            "method": "frame_inspection", "evidence": []}
        self.assertTrue(any("needs evidence" in p for p in validate_record(rec)))
        blank = draft(self.plan, self.ledger, 1, 1, "0" * 64, project_id=self.p)
        self.assertTrue(all(v == "unknown" for c in blank["ending_state"]["characters"]
                            for k, v in c.items() if k != "character_id"))
        self.assertIn("NOTE", blank["planned_reference"])

    def test_stale_footage_observation_after_revision(self):
        observe_and_accept(self, self.p, 1)
        self.assertIsNotNone(current_accepted(self.studio, self.p, 1)[0])
        self.owner_decides("reopen", self.p, 1, reason="new opening")
        self.generate(self.p, 1, reason="repair", params={"prompt": "v2"})
        self.pass_qc(self.p, 1)
        self.owner_decides("approve", self.p, 1)
        row, _, why = current_accepted(self.studio, self.p, 1)
        self.assertIsNone(row)
        self.assertIn("older footage version", why)
        self.assertTrue(stale_records(self.studio, self.p)["observations"])
        imp = downstream_impact(self.studio, self.p, 1)
        self.assertTrue(any("updated continuity observation" in x for x in imp["segments"][2]))
        self.assertBlocked(GateBlocked, "PRE_GENERATION_GATE", self.generate, self.p, 2, auto_observe=False)

    def test_observation_must_match_registered_footage(self):
        rec = self.observation({}, record=False)
        rec["footage_sha256"] = "f" * 64
        with self.assertRaises(ContinuityError):
            record_observation(self.studio, self.p, rec, recorded_by="test")


# ============================================================================== gate: approvals, staleness, bypass
class PreGenerationGate(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.enable_budget()
        self.p = self.new_project("g", 3)
        self.pdir = self.root / "projects" / "g"

    def failing(self, index=1, provider=None):
        provider = provider or SimulatedProvider(cost=1)
        b = self.prepare_brief(self.p, index, provider)
        rep = evaluate(self.studio, self.p, index, provider=provider, params={"brief_sha256": b["brief_sha256"]})
        return {c["check"]: c["detail"] for c in rep.failures}

    def test_ready_fixture_passes_and_generates(self):
        self.assertEqual(self.failing(), {})
        self.generate(self.p, 1)

    def test_missing_creative_plan_approval(self):
        f = self.pdir / "plan" / "shot-plan.json"
        d = json.loads(f.read_text(encoding="utf-8"))
        d["plan_version"] = 2
        d["risks"].append("changed after approval")
        f.write_text(json.dumps(d), encoding="utf-8")
        record_plan_version(self.studio, self.p, note="v2", authored_by="test", synthetic=True)
        fails = self.failing()
        self.assertIn("plan_approval", fails)
        self.assertIn("changed after approval", fails["plan_approval"])

    def test_stale_character_sheet_approval(self):
        man_f = self.pdir / "assets" / "manifest.json"
        man = json.loads(man_f.read_text(encoding="utf-8"))
        cs = next(a for a in man["assets"] if a["type"] == "character_sheet")
        path = self.pdir / cs["path"]
        os.chmod(path, 0o666)
        path.write_bytes(path.read_bytes() + b"edited")
        fails = self.failing()
        self.assertIn("asset_approvals", fails)
        self.assertIn("changed on disk", fails["asset_approvals"])

    def test_manifest_claiming_approval_does_not_count(self):
        man_f = self.pdir / "assets" / "manifest.json"
        man = json.loads(man_f.read_text(encoding="utf-8"))
        conf = simulate_owner(asset_subject(self.p, "AST_CHARSHEET_V1", next(a["sha256"] for a in man["assets"]
                                                                            if a["asset_id"] == "AST_CHARSHEET_V1"), "withdrawn"))
        decide_asset(self.studio, self.p, "AST_CHARSHEET_V1", conf, decision="withdrawn")
        man = json.loads(man_f.read_text(encoding="utf-8"))
        for a in man["assets"]:
            if a["asset_id"] == "AST_CHARSHEET_V1":
                a["approval_status"] = "approved"  # a file edit is not an owner decision
        man_f.write_text(json.dumps(man), encoding="utf-8")
        self.assertFalse(all_asset_status(self.studio, self.p)["AST_CHARSHEET_V1"]["valid"])
        self.assertIn("asset_approvals", self.failing())

    def test_modified_original_script(self):
        man = json.loads((self.pdir / "assets" / "manifest.json").read_text(encoding="utf-8"))
        sc = next(a for a in man["assets"] if a["type"] == "script")
        p = self.pdir / sc["path"]
        os.chmod(p, 0o666)
        p.write_text(p.read_text(encoding="utf-8").replace("tin", "jar", 1), encoding="utf-8")
        self.assertIn("script_integrity", self.failing())

    def test_unresolved_claim_blocks_affected_segment(self):
        f = self.pdir / "claims" / "register.json"
        d = json.loads(f.read_text(encoding="utf-8"))
        d["claims"].append({"claim_id": "CLM-T", "line_ids": ["L003"], "text": "test", "status": "needs_compliance_review",
                            "evidence_ref": None, "decided_by": None})
        f.write_text(json.dumps(d), encoding="utf-8")
        self.assertIn("claims", self.failing(1))

    def test_request_without_or_with_stale_brief(self):
        provider = SimulatedProvider(cost=1)
        self.assertBlocked(GateBlocked, "PRE_GENERATION_GATE", self.generate, self.p, 1, provider=provider,
                           params={"prompt": "x", "brief_sha256": None})
        b = self.prepare_brief(self.p, 1, provider)
        f = self.root / "projects" / self.p / "plan" / f"briefs/SEG01.lessons.json"
        f.write_text(json.dumps({"LES-NONE": {"decision": "excluded", "reason": "test"}}), encoding="utf-8")
        ok, why = brief_freshness(self.studio, self.p, 1, b["brief_sha256"])
        self.assertFalse(ok)
        self.assertIn("STALE_BRIEF", why)
        self.assertEqual(provider.calls, 0)

    def test_unverified_provider_capabilities_never_pass(self):
        class Unverified(SimulatedProvider):
            def capability_profile(self):
                return {"name": "unknown", "verified": False}
        self.assertIn("provider_capabilities", self.failing(provider=Unverified(cost=1)))

    def test_simulated_reference_limitation_blocks(self):
        observe_and_accept(self, self.p, 1) if False else None
        lim = SimulatedProvider(cost=1)
        lim.profile_overrides = {"max_reference_assets": 1}
        self.produce_and_approve(self.p, 1)
        observe_and_accept(self, self.p, 1)
        b = self.prepare_brief(self.p, 2, lim)
        self.assertEqual(b["references"]["status"], "BLOCKED")
        self.assertTrue(any("never dropped" in c for c in b["references"]["conflicts"]))

    def test_critical_lesson_must_be_addressed(self):
        L = self.studio.learning
        L.create_lesson(title="SYNTHETIC critical: restate the cup", statement="State who holds which cup in every brief",
                        scope="project", scope_ref={"project": self.p}, category="props", tags=["continuity", "props"],
                        stages=["continuity_analysis"], criticality="critical", synthetic=True,
                        evidence=[{"kind": "owner_observation", "ref": "test", "description": "synthetic test lesson", "project": self.p}])
        b = self.prepare_brief(self.p, 1)
        self.assertTrue(any("critical lesson" in c for c in b["conflicts"]))
        uid = next(l["uid"] for l in b["lessons"] if l["must_address"])
        (self.pdir / "plan" / "briefs" / "SEG01.lessons.json").write_text(json.dumps(
            {uid: {"decision": "applied", "influenced": "cup holders stated in the opening state"}}), encoding="utf-8")
        b = self.prepare_brief(self.p, 1)
        self.assertFalse(any("critical lesson" in c for c in b["conflicts"]), b["conflicts"])
        self.generate(self.p, 1, params={"prompt": "x", "brief_sha256": b["brief_sha256"]})

    def test_bypass_attempts(self):
        # human approval cannot be forged or reused for another subject
        with self.assertRaises(HumanConfirmationError):
            approve_plan(self.studio, self.p, simulate_owner("plan-approve:something-else"))
        with self.assertRaises(HumanConfirmationError):
            decide_asset(self.studio, self.p, "AST_PRODUCT_V1", None)
        # budget is still enforced after the gate passes
        self.write_budget(json.loads((ROOT / "config" / "budget.json").read_text(encoding="utf-8")))
        provider = SimulatedProvider(cost=1)
        self.assertBlocked(BudgetBlocked, "PAID_DISABLED", self.generate, self.p, 1, provider=provider)
        self.assertEqual(provider.calls, 0)

    def test_every_generation_entry_point_uses_the_gate(self):
        src = (ROOT / "tools" / "studio" / "pipeline.py").read_text(encoding="utf-8")
        self.assertLess(src.index("assert_ready("), src.index("budget.reserve("))
        for py in (ROOT / "tools").rglob("*.py"):
            text = py.read_text(encoding="utf-8")
            if py.name in ("providers.py", "pipeline.py"):
                continue
            self.assertNotRegex(text, r"\._submit\(|provider\.submit\(", f"{py} calls a provider directly")

    def test_reference_asset_profile_has_no_circular_dependency(self):
        f = self.pdir / "plan" / "shot-plan.json"
        f.write_text(f.read_text(encoding="utf-8").replace('"plan_version": 1', '"plan_version": 9'), encoding="utf-8")
        self.assertTrue(evaluate(self.studio, self.p, 1, profile="reference_asset").passed)
        self.assertFalse(evaluate(self.studio, self.p, 1).passed)

    def test_synthetic_project_refused_in_the_real_studio(self):
        orig = gate_mod.is_production_root
        gate_mod.is_production_root = lambda root: True
        try:
            self.assertIn("project_records", {c["check"] for c in evaluate(self.studio, self.p, 1).failures})
        finally:
            gate_mod.is_production_root = orig
        rec = {"schema_version": 2, "kind": "observed_segment", "project_id": "x", "segment_index": 1, "version_no": 1,
               "footage_sha256": "0" * 64, "synthetic": True, "observed_by": "t", "evidence": [],
               "opening_state": {}, "ending_state": {}}
        self.assertTrue(any("synthetic" in p for p in validate_record(rec, production=True)))


# ============================================================================== full integration with the simulated provider
class Integration(StudioTestCase):
    def test_three_segments_end_to_end_and_restart(self):
        self.enable_budget()
        p = self.new_project("int", 3)
        for i in (1, 2, 3):
            self.produce_and_approve(p, i)          # generate() compiles the brief; gate runs inside the pipeline
            observe_and_accept(self, p, i)
        runs = self.studio.conn.execute("SELECT COUNT(*), SUM(passed) FROM gate_runs WHERE project=?", (p,)).fetchone()
        self.assertEqual(tuple(runs), (3, 3))
        self.restart()
        st = continuity_status(self.studio, p)
        self.assertEqual([s["accepted_observation"] is not None for s in st["segments"]], [True, True, True])
        self.assertEqual(st["next_action"], "all segments approved and observed")

    def test_downstream_revalidation_reuses_footage(self):
        self.enable_budget()
        p = self.new_project("rev", 3)
        for i in (1, 2):
            self.produce_and_approve(p, i)
        observe_and_accept(self, p, 1)
        observe_and_accept(self, p, 2)
        v2 = self.studio.segments.get(p, 2).current_version
        self.owner_decides("reopen", p, 1, reason="change")
        self.generate(p, 1, reason="repair", params={"prompt": "seg1 v2"})
        self.pass_qc(p, 1)
        self.owner_decides("approve", p, 1)
        imp = downstream_impact(self.studio, p, 1)
        self.assertTrue(any("owner revalidation" in x for x in imp["segments"][2]))
        self.assertEqual(self.studio.segments.get(p, 2).current_version, v2, "nothing regenerated automatically")
        self.assertTrue(stale_records(self.studio, p)["segment_approvals"])


# ============================================================================== FFmpeg transition preview
class TransitionPreview(StudioTestCase):
    def test_preview_is_a_direct_cut_and_never_touches_originals(self):
        from studio.continuity.preview import extract_frame, make_test_clip, make_transition_preview
        from studio.research.media import probe
        a = make_test_clip(self.root / "a.mp4", seconds=4, tone=440)
        b = make_test_clip(self.root / "b.mp4", seconds=4, color="smptebars", tone=660, with_audio=False)
        h = (a.read_bytes(), b.read_bytes())
        out = make_transition_preview(a, b, self.root / "previews", tail_seconds=1.5, head_seconds=2.0, label="t")
        self.assertEqual((a.read_bytes(), b.read_bytes()), h)
        dur = float(probe(Path(out["preview"]))["duration"])
        self.assertAlmostEqual(dur, 3.5, delta=0.3)
        self.assertIn("direct cut", out["edit"])
        again = make_transition_preview(a, b, self.root / "previews", tail_seconds=1, head_seconds=1, label="t")
        self.assertNotEqual(again["preview"], out["preview"], "never overwrites an earlier preview")
        fr = extract_frame(a, self.root / "last.png")
        self.assertTrue(Path(fr["ref"]).is_file())


class JoinRuleWording(unittest.TestCase):
    """Join requirements: lasting rules hold throughout ('keep:'), states hold at the cut only ('at the start:') - a
    segment-wide 'do not change: both standing across the island' fought scripted movement (Robert SEG06/SEG08)."""

    def test_states_hold_at_the_start_only(self):
        from studio.continuity.brief import join_rule
        self.assertTrue(join_rule("both standing across the island: Robert at its far end").startswith("at the start: "))
        self.assertTrue(join_rule("Jennifer seated at the island, frame-left").startswith("at the start: "))

    def test_lasting_rules_are_kept(self):
        from studio.continuity.brief import join_rule
        for m in ("identities per the per-character crops", "WARD_ROB_D1 and WARD_JEN_D1, no glasses",
                  "warm tungsten light", "screen sides kept"):
            self.assertTrue(join_rule(m).startswith("keep: "), m)
        self.assertNotIn("do not change", join_rule("screen sides kept"))


if __name__ == "__main__":
    unittest.main()
