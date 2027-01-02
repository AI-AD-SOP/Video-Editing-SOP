"""Phase 11 section 12 offline tests: bounded targeted completion of incomplete plan drafts and the QC tolerance for
targets the plan itself calls approximate. Simulated results only: NO model calls, NO subscription use."""

import copy
import json

from helpers import StudioTestCase
from studio.multimodel import integrations as I, plan_completion as PC, runner


class Base(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.studio.notify = lambda *_: None
        self.p = self.new_project("pc", 3)
        pdir = self.root / "projects" / self.p
        self.plan = json.loads((pdir / "plan" / "shot-plan.json").read_text(encoding="utf-8"))

    def draft(self, plan):
        t = I.build_plan_task(self.studio, self.p, "creative_director")
        out = {"plan_json": json.dumps(plan), "rationale": "r", "line_allocation": [], "intentional_changes": [],
               "sources_used": [], "open_questions": []}
        return runner.submit_output(self.studio, t["uid"], out, source="simulated", provider="simulated", model="m")

    def complete(self, task, patches, unresolved=()):
        return runner.submit_output(self.studio, task["uid"], {"patches": patches, "unresolved": list(unresolved)},
                                    source="simulated", provider="simulated", model="m")


class PlanCompletion(Base):
    def incomplete(self):
        bad = copy.deepcopy(self.plan)
        removed = bad.pop("creative_direction")
        return bad, removed

    def test_analyze_maps_missing_field_to_allowed_path(self):
        bad, _ = self.incomplete()
        r = self.draft(bad)
        self.assertEqual(r["schema_valid"], 1, r["validation"])
        self.assertFalse(r["validation"]["eligible_for_adoption"])
        a = PC.analyze(self.studio, r["uid"])
        self.assertIn("creative_direction", a["allowed_paths"])
        self.assertTrue(any("creative_direction" in p for p in a["problems"]))

    def test_completion_fixes_only_listed_problem_and_becomes_eligible(self):
        bad, removed = self.incomplete()
        r = self.draft(bad)
        t = PC.build_task(self.studio, r["uid"])
        self.assertEqual(t["role"], "plan_completer")
        c = self.complete(t, [{"path": "creative_direction", "value_json": json.dumps(removed), "reason": "restore"}])
        self.assertEqual(c["schema_valid"], 1, c["validation"])
        m = PC.merge(self.studio, r["uid"], c["uid"])
        self.assertEqual(m["applied"], ["creative_direction"])
        self.assertEqual(m["refused"], [])
        self.assertTrue(m["eligible_for_adoption"], m["remaining"])
        merged = json.loads(runner.get_result(self.studio, m["result"])["output"]["plan_json"])
        self.assertEqual(merged["creative_direction"], removed)
        self.assertEqual(merged["shots"], bad["shots"])                 # everything else untouched

    def test_patch_outside_allowed_or_touching_script_is_invalid(self):
        bad, removed = self.incomplete()
        r = self.draft(bad)
        t = PC.build_task(self.studio, r["uid"])
        sid = bad["shots"][0]["shot_id"]
        c = self.complete(t, [
            {"path": "creative_direction", "value_json": json.dumps(removed), "reason": "ok"},
            {"path": f"shots[shot_id={sid}].audio.lines", "value_json": "[]", "reason": "sneaky"},
            {"path": "style_bible", "value_json": "{}", "reason": "not asked"}])
        self.assertEqual(c["schema_valid"], 0)
        probs = " ".join(c["validation"]["problems"])
        self.assertIn("locked script", probs)
        self.assertIn("not one of the problems", probs)
        with self.assertRaises(runner.ModelTaskError):
            PC.merge(self.studio, r["uid"], c["uid"])

    def test_unfixed_problems_stay_blocked_and_rounds_are_capped(self):
        bad, _ = self.incomplete()
        r = self.draft(bad)
        uid = r["uid"]
        for _ in range(PC.MAX_ROUNDS):
            t = PC.build_task(self.studio, uid)
            c = self.complete(t, [], unresolved=["cannot infer the creative direction"])
            m = PC.merge(self.studio, uid, c["uid"])
            self.assertFalse(m["eligible_for_adoption"])
            self.assertTrue(m["remaining"])
            uid = m["result"]
        self.assertIn("BLOCKED", m["next"])
        with self.assertRaises(runner.ModelTaskError) as e:
            PC.build_task(self.studio, uid)
        self.assertEqual(e.exception.code, "ROUNDS_EXHAUSTED")

    def test_complete_draft_needs_no_completion(self):
        r = self.draft(copy.deepcopy(self.plan))
        if r["validation"]["eligible_for_adoption"]:
            with self.assertRaises(runner.ModelTaskError) as e:
                PC.build_task(self.studio, r["uid"])
            self.assertEqual(e.exception.code, "NOTHING_TO_COMPLETE")

    def test_issue_mapping_shapes(self):
        plan = {"transitions": [{"from_shot": "S01", "to_shot": "S02"}, {"from_shot": "S02", "to_shot": "S03"}]}
        self.assertEqual(PC.paths_for_issue("MISSING_TRANSITION S03: no transition plan for S02 -> S03", plan),
                         {"transitions[from_shot=S02,to_shot=S03]"})
        self.assertEqual(PC.paths_for_issue("BOUNDARY_PLAN_INCOMPLETE S03: segment boundary needs ...", plan),
                         {"transitions[from_shot=S02,to_shot=S03]"})
        self.assertEqual(PC.paths_for_issue("MISSING_FIELD transitions[2].must_match: required field", plan),
                         {"transitions[from_shot=S02,to_shot=S03].must_match"})
        self.assertEqual(PC.paths_for_issue("MISSING_FIELD S04.engagement: required field 'engagement'", plan),
                         {"shots[shot_id=S04].engagement"})
        self.assertEqual(PC.paths_for_issue("something unparseable", plan), set())


class QcTolerance(Base):
    TOL = {"approximate_markers": ["about", "~"], "timing_tolerance_seconds": 0.75,
           "timing_categories": ["shot_pacing", "physical_realism"]}

    def f(self, d, cat="shot_pacing"):
        return {"category": cat, "description": d, "expected": "", "observed": ""}

    def test_within_tolerance_of_approximate_target_is_not_a_defect(self):
        plan = "the dragonfly lands about 3 s into the shot"
        self.assertTrue(I.approximate_timing_finding(self.f("lands at 3.5 s instead of the 3 s target"), plan,
                                                     dict(self.TOL)))
        self.assertTrue(I.approximate_timing_finding(self.f("lands slightly later than planned"), plan, dict(self.TOL)))

    def test_outside_tolerance_or_exact_target_or_other_category_stays_a_failure(self):
        plan = "the dragonfly lands about 3 s into the shot"
        self.assertFalse(I.approximate_timing_finding(self.f("lands at 5 s instead of 3 s target"), plan, dict(self.TOL)))
        self.assertFalse(I.approximate_timing_finding(self.f("lands slightly late"), "lands at 3 s", dict(self.TOL)))
        self.assertFalse(I.approximate_timing_finding(self.f("label late", cat="product"), plan, dict(self.TOL)))
        self.assertFalse(I.approximate_timing_finding(self.f("the face changes identity"), plan, dict(self.TOL)))

    def test_config_file_is_loaded(self):
        tol = I.qc_tolerances(self.studio)
        self.assertIn("about", tol["approximate_markers"])
        self.assertGreater(tol["timing_tolerance_seconds"], 0)
