"""Phase 4 learning engine. ALL DATA HERE IS SYNTHETIC TEST DATA (fictional projects 'proj-a'/'proj-b')."""

import sqlite3
import unittest

from helpers import StudioTestCase, simulate_owner

from studio.learning import LearningError, RetrievalContext, classify_feedback, learning_report, retrieve

SYN = {"synthetic": True}


def ev(kind="frame", ref="synthetic-frame-001.png", project="proj-a", stance="supports", desc="SYNTHETIC evidence"):
    return {"kind": kind, "ref": ref, "description": desc, "project": project, "stance": stance}


class Base(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.L = self.studio.learning

    def lesson(self, **kw):
        spec = dict(title="SYNTHETIC lesson", statement="Keep the same wardrobe within a continuous scene",
                    scope="project", scope_ref={"project": "proj-a"}, category="wardrobe", tags=["continuity"],
                    stages=["continuity_analysis"], evidence=[ev()], **SYN)
        spec.update(kw)
        return self.L.create_lesson(**spec)["lesson"]

    def validate(self, uid):
        self.L.transition(uid, "under_evaluation", "start evaluation")
        return self.L.transition(uid, "validated", "evidence reviewed")


class Feedback(Base):
    def test_exact_original_text_is_preserved_forever(self):
        text = "  The character's face looks DIFFERENT from segment 1 — at 0:12!!  \n(see the jaw)"
        fb = self.L.record_feedback(text, project="proj-a", **SYN)
        self.assertEqual(fb["original_text"], text)
        with self.assertRaises(sqlite3.DatabaseError):
            self.studio.conn.execute("UPDATE feedback SET original_text = 'edited' WHERE uid = ?", (fb["uid"],))
        self.L.confirm_feedback(fb["uid"], feedback_type="corrective", categories=["character_consistency"],
                                interpretation="jaw shape drifted vs segment 1")
        self.restart()
        again = self.studio.learning.get("feedback", fb["uid"])
        self.assertEqual(again["original_text"], text)
        self.assertEqual(again["interpretation_status"], "owner_confirmed")
        self.assertGreaterEqual(len(self.studio.learning.history(fb["uid"])), 2, "modification history kept")

    def test_owner_examples_are_classified_sensibly(self):
        cases = {
            "The character looks different from the previous segment.": ("corrective", "character_consistency"),
            "The next scene does not connect naturally.": ("corrective", "segment_transitions"),
            "The dialogue is too slow.": ("corrective", "shot_pacing"),
            "The character's reaction is exaggerated.": ("corrective", "facial_expressions"),
            "The product packaging is wrong.": ("corrective", "product_appearance"),
            "This camera movement looks excellent.": ("positive", "camera_continuity"),
            "The ending is unnecessarily long.": ("corrective", "shot_pacing"),
            "This transition is particularly good.": ("positive", "segment_transitions"),
        }
        for text, (ftype, cat) in cases.items():
            r = classify_feedback(text)
            self.assertEqual(r["feedback_type"], ftype, text)
            self.assertIn(cat, r["categories"], text)

    def test_instruction_exception_preference_and_ambiguity(self):
        self.assertEqual(classify_feedback("From now on keep the jar label facing camera.")["feedback_type"],
                         "instruction")
        self.assertEqual(classify_feedback("Only for this ad, the kitchen can be darker.")["feedback_type"], "exception")
        self.assertEqual(classify_feedback("I prefer slower reveals.")["feedback_type"], "preference")
        fb = self.L.record_feedback("Hmm, not sure about that bit.", project="proj-a", **SYN)
        self.assertEqual(fb["interpretation_status"], "uncertain")
        self.assertTrue(fb["uncertainty"])

    def test_feedback_is_bound_to_exact_footage_version(self):
        self.enable_budget()
        p = self.new_project("proj-a", 1)
        self.generate(p, 1)
        fb = self.L.record_feedback("The product packaging is wrong.", project=p, segment_index=1, version_no=1,
                                    shot_ids=["S02"], timecodes=["00:04-00:06"], **SYN)
        self.assertEqual(fb["content_sha256"], self.current_hash(p, 1))
        with self.assertRaises(LearningError) as cm:
            self.L.record_feedback("x is wrong", project=p, segment_index=1, version_no=9, **SYN)
        self.assertEqual(cm.exception.code, "UNKNOWN_VERSION")

    def test_positive_feedback_and_success_records(self):
        fb = self.L.record_feedback("This transition is particularly good.", project="proj-a", **SYN)
        self.assertEqual(fb["feedback_type"], "positive")
        with self.assertRaises(LearningError):
            self.L.record_success(kind="scene_transition", project="proj-a", description="x", evidence=[], **SYN)
        win = self.L.record_success(kind="scene_transition", project="proj-a", feedback_uid=fb["uid"],
                                    description="SYNTHETIC: match-cut on the jar", evidence=[fb["uid"]], **SYN)
        self.assertTrue(win["uid"].startswith("WIN-"))


class LessonLifecycle(Base):
    def test_lesson_needs_evidence_and_cause_status_is_honest(self):
        with self.assertRaises(LearningError) as cm:
            self.lesson(evidence=[])
        self.assertEqual(cm.exception.code, "MISSING_EVIDENCE")
        with self.assertRaises(LearningError) as cm:
            self.lesson(cause_status="confirmed", evidence=[ev(kind="feedback", ref="FB-1")])
        self.assertEqual(cm.exception.code, "CAUSE_NOT_CONFIRMED")
        l = self.lesson(root_cause="prompt omitted wardrobe state", cause_status="hypothesis")
        self.assertEqual((l["status"], l["correction_verified"]), ("proposed", 0))

    def test_full_record_of_a_mistake(self):
        self.enable_budget()
        p = self.new_project("proj-a", 1)
        self.generate(p, 1)
        gen = self.L.record_generation(project=p, segment_index=1, version_no=1, provider="simulated",
                                       model="sim-model", model_version="0.1", settings={"duration": 17},
                                       prompt_ref="briefs/seg01-v1.md", outcome="generated", **SYN)
        fb = self.L.record_feedback("The character's jacket changed colour.", project=p, segment_index=1,
                                    version_no=1, **SYN)
        d = self.L.record_defect(project=p, segment_index=1, version_no=1, category="wardrobe", severity="MAJOR",
                                 intended="blue jacket throughout", observed="jacket turns red at 00:09",
                                 feedback_uid=fb["uid"], generation_uid=gen["uid"], cost_credits=1, **SYN)
        rep = self.L.record_repair(defect_uid=d["uid"], repair_level=3, description="regenerate S03 with wardrobe ref",
                                   **SYN)
        l = self.L.create_lesson(
            title="SYNTHETIC: restate wardrobe in every brief", statement="State each character's wardrobe in every brief",
            scope="project", scope_ref={"project": p}, category="wardrobe", stages=["prompt_preparation"],
            intended="blue jacket", actual="red jacket", original_instructions_ref="briefs/seg01-v1.md",
            model_config={"model": "sim-model", "version": "0.1"}, defect_uid=d["uid"], owner_feedback_uid=fb["uid"],
            root_cause="brief omitted wardrobe", cause_status="hypothesis", proposed_correction="add wardrobe line",
            repair_uid=rep["uid"], prevention_strategy="preflight: brief must name wardrobe state",
            evidence=[ev(kind="defect", ref=d["uid"], project=p), ev(kind="frame", ref="seg01-v1@00:09", project=p)],
            **SYN)["lesson"]
        self.assertEqual(l["owner_feedback_verbatim"], "The character's jacket changed colour.")
        self.L.transition(l["uid"], "under_evaluation", "x")
        with self.assertRaises(LearningError) as cm:
            self.L.transition(l["uid"], "validated", "too early")
        self.assertEqual(cm.exception.code, "CORRECTION_UNVERIFIED", "a proposed fix is not assumed to work")
        with self.assertRaises(LearningError):
            self.L.verify_repair(rep["uid"], outcome="succeeded", evidence=[], verified_by="qc")
        self.L.verify_repair(rep["uid"], outcome="succeeded", evidence=["QC report v2 wardrobe PASS"], verified_by="qc")
        self.L.link_repair_result(l["uid"])
        v = self.L.transition(l["uid"], "validated", "repair verified")
        self.assertEqual((v["status"], v["correction_verified"]), ("validated", 1))
        self.assertEqual(self.L.get("defects", d["uid"])["status"], "repaired")

    def test_validation_needs_more_than_the_original_feedback(self):
        l = self.lesson(evidence=[ev(kind="feedback", ref="FB-000001")])
        self.L.transition(l["uid"], "under_evaluation", "x")
        with self.assertRaises(LearningError) as cm:
            self.L.transition(l["uid"], "validated", "x")
        self.assertEqual(cm.exception.code, "NOT_VALIDATED")

    def test_versioning_and_approval_is_separate_from_validation(self):
        l = self.lesson()
        self.validate(l["uid"])
        approved = self.L.owner_approve(l["uid"], simulate_owner(self.L.approval_subject(l["uid"])))
        self.assertEqual(approved["status"], "approved")
        upd = self.L.update_lesson(l["uid"], {"statement": "Keep identical wardrobe and accessories within a scene"},
                                   "broadened wording")
        self.assertEqual(upd["status"], "validated", "editing an approved lesson clears the approval")
        vers = self.L.versions(l["uid"])
        self.assertEqual([v["version"] for v in vers], list(range(1, len(vers) + 1)))
        self.assertIn("Keep the same wardrobe", vers[0]["snapshot_json"])

    def test_owner_approval_requires_confirmation_and_validation(self):
        l = self.lesson()
        with self.assertRaises(Exception):
            self.L.owner_approve(l["uid"], None)
        with self.assertRaises(LearningError) as cm:
            self.L.owner_approve(l["uid"], simulate_owner(self.L.approval_subject(l["uid"])))
        self.assertEqual(cm.exception.code, "NOT_VALIDATED")

    def test_duplicates(self):
        self.lesson()
        with self.assertRaises(LearningError) as cm:
            self.lesson()
        self.assertEqual(cm.exception.code, "DUPLICATE_LESSON")
        res = self.L.create_lesson(title="SYNTHETIC near dup", statement="Keep the same wardrobe within continuous scenes",
                                   scope="project", scope_ref={"project": "proj-a"}, category="wardrobe",
                                   evidence=[ev()], **SYN)
        self.assertTrue(any("possible duplicate" in w for w in res["warnings"]))

    def test_supersede_and_retire(self):
        old = self.lesson()
        new = self.lesson(statement="Keep wardrobe, accessories and grooming identical within a continuous scene")
        self.L.supersede(old["uid"], new["uid"], "more complete")
        self.assertEqual(self.L.get("lessons", old["uid"])["status"], "superseded")
        ctx = retrieve(self.L, RetrievalContext(stage="continuity_analysis", project="proj-a"), record=False)
        self.assertNotIn(old["uid"], [l["uid"] for l in ctx["lessons"]])
        self.assertIn(old["uid"], [e["uid"] for e in ctx["excluded"]])
        self.L.retire(new["uid"], "SYNTHETIC: obsolete")
        with self.assertRaises(LearningError):
            self.L.retire(new["uid"], "again")


class Scope(Base):
    def test_single_project_correction_cannot_become_universal(self):
        with self.assertRaises(LearningError) as cm:
            self.lesson(scope="universal", scope_ref={})
        self.assertEqual(cm.exception.code, "SCOPE_NOT_SUPPORTED")
        l = self.lesson(scope="universal", scope_ref={}, evidence=[ev(project="proj-a"), ev(project="proj-b",
                                                                                            ref="frame-b")])
        self.assertEqual(l["scope"], "universal")

    def test_explicit_owner_instruction_can_be_brand_wide(self):
        fb = self.L.record_feedback("From now on always show the jar label facing camera.", brand="everwell",
                                    owner_confirmed=True, feedback_type="instruction", **SYN)
        l = self.lesson(scope="everwell", scope_ref={"brand": "everwell"}, basis="explicit_owner_statement",
                        owner_feedback_uid=fb["uid"], category="product_appearance",
                        statement="Show the jar label facing camera", evidence=[])
        self.assertEqual(l["basis"], "explicit_owner_statement")

    def test_owner_promotion_requires_confirmation(self):
        l = self.lesson()
        with self.assertRaises(Exception):
            self.L.owner_promote(l["uid"], "universal", {}, simulate_owner("lesson-promote:wrong"))
        p = self.L.owner_promote(l["uid"], "universal", {}, simulate_owner(self.L.promotion_subject(l["uid"], "universal", {})))
        self.assertEqual(p["scope"], "universal")

    def test_generator_and_performance_scope_rules(self):
        with self.assertRaises(LearningError):
            self.lesson(scope="generator", scope_ref={"provider": "revana", "model": "m"})
        with self.assertRaises(LearningError) as cm:
            self.lesson(scope="performance", scope_ref={"brand": "everwell"}, category="audience_engagement",
                        evidence=[ev(kind="owner_observation", ref="owner approved the ad")])
        self.assertEqual(cm.exception.code, "PERFORMANCE_WITHOUT_METRICS")
        with self.assertRaises(LearningError):
            self.L.record_performance(platform="x", metric="ctr", value=1, unit="%", period_start="a", period_end="b",
                                      source_ref="", authorized_by="", **SYN)

    def test_explicit_versus_inferred_preferences(self):
        with self.assertRaises(LearningError) as cm:
            self.lesson(scope="preference", scope_ref={"applies_to": "owner"}, basis="inferred", confidence="high",
                        category="shot_pacing")
        self.assertEqual(cm.exception.code, "INFERRED_OVERCLAIM")
        inf = self.lesson(scope="preference", scope_ref={"applies_to": "owner"}, basis="inferred", confidence="medium",
                          category="shot_pacing", statement="Owner seems to like slower product reveals",
                          tags=["pacing"], stages=["shot_planning"])
        ctx = retrieve(self.L, RetrievalContext(stage="shot_planning", brand="everwell"), record=False)
        entry = next(l for l in ctx["lessons"] if l["uid"] == inf["uid"])
        self.assertTrue(any("INFERRED" in w for w in entry["warnings"]))


class Retrieval(Base):
    def setUp(self):
        super().setUp()
        self.cont = self.lesson(title="SYNTHETIC continuity", statement="Carry the held prop across the cut",
                                category="segment_transitions", tags=["continuity", "props"],
                                stages=["continuity_analysis", "prompt_preparation"])
        self.prod = self.lesson(title="SYNTHETIC product", statement="Use the approved packaging reference for close-ups",
                                category="product_appearance", tags=["packaging", "label"],
                                stages=["prompt_preparation"], scope="everwell", scope_ref={"brand": "everwell"},
                                evidence=[ev(project="proj-a"), ev(project="proj-b", ref="f2")])
        self.model = self.lesson(title="SYNTHETIC model", statement="This model mirrors labels unless told not to",
                                 category="product_appearance", tags=["label"], stages=["prompt_preparation"],
                                 scope="generator", scope_ref={"provider": "revana", "model": "vid", "model_version": "2.5"})
        self.other_project = self.lesson(title="SYNTHETIC other project", statement="Bob wears a hat",
                                         scope_ref={"project": "proj-b"}, category="wardrobe", tags=["continuity"])

    def ids(self, ctx):
        return [l["uid"] for l in ctx["lessons"]]

    def test_continuation_prioritizes_continuity_lessons(self):
        ctx = retrieve(self.L, RetrievalContext(stage="prompt_preparation", brand="everwell", project="proj-a",
                                                shot_tags=("continuation",)), record=False)
        ids = self.ids(ctx)
        self.assertEqual(ids[0], self.cont["uid"])
        self.assertNotIn(self.other_project["uid"], ids, "project isolation")

    def test_product_closeup_prioritizes_product_and_model_lessons(self):
        ctx = retrieve(self.L, RetrievalContext(stage="prompt_preparation", brand="everwell", project="proj-a",
                                                shot_tags=("product_closeup",), provider="revana", model="vid",
                                                model_version="2.5"), record=False)
        ids = self.ids(ctx)
        self.assertEqual(set(ids[:2]), {self.prod["uid"], self.model["uid"]})
        top = ctx["lessons"][0]
        self.assertTrue(top["evidence"] and top["relevance"] and top["scope"], "returns evidence, scope, reasons")

    def test_brand_and_model_isolation(self):
        ctx = retrieve(self.L, RetrievalContext(stage="prompt_preparation", brand="other-brand", project="proj-a",
                                                provider="revana", model="vid", model_version="3.0",
                                                shot_tags=("product_closeup",)), record=False)
        ids = self.ids(ctx)
        self.assertNotIn(self.prod["uid"], ids)
        self.assertNotIn(self.model["uid"], ids)
        reasons = {e["uid"]: e["reason"] for e in ctx["excluded"]}
        self.assertIn("version mismatch", reasons[self.model["uid"]])

    def test_not_everything_is_loaded(self):
        for i in range(20):
            self.lesson(title=f"SYNTHETIC filler {i}", statement=f"Unrelated audio fact number {i} about ambience",
                        category="audio_sync", tags=["ambience"], stages=["final_review"])
        ctx = retrieve(self.L, RetrievalContext(stage="continuity_analysis", project="proj-a"), limit=5, record=False)
        self.assertLessEqual(len(ctx["lessons"]), 5)
        self.assertFalse(any("filler" in l["title"] for l in ctx["lessons"]))

    def test_unverified_lessons_are_flagged_or_excluded(self):
        ctx = retrieve(self.L, RetrievalContext(stage="continuity_analysis", project="proj-a"), record=False)
        self.assertTrue(any("UNVERIFIED" in w for w in ctx["lessons"][0]["warnings"]))
        ctx = retrieve(self.L, RetrievalContext(stage="continuity_analysis", project="proj-a",
                                                include_unverified=False), record=False)
        self.assertEqual(ctx["lessons"], [])

    def test_conflicts_prefer_owner_approved_lesson(self):
        a = self.lesson(title="SYNTHETIC A", statement="Use handheld camera for reactions", subject="camera:handheld",
                        polarity="do", category="camera_continuity", stages=["shot_planning"])
        res = self.L.create_lesson(title="SYNTHETIC B", statement="Never use handheld camera", subject="camera:handheld",
                                   polarity="avoid", category="camera_continuity", stages=["shot_planning"],
                                   scope="project", scope_ref={"project": "proj-a"}, evidence=[ev()], **SYN)
        b = res["lesson"]
        self.assertEqual(res["conflicts"], [a["uid"]])
        ctx = retrieve(self.L, RetrievalContext(stage="shot_planning", project="proj-a"), record=False)
        self.assertIsNone(ctx["conflicts"][0]["preferred"], "equal authority -> ask the owner")
        self.validate(b["uid"])
        self.L.owner_approve(b["uid"], simulate_owner(self.L.approval_subject(b["uid"])))
        ctx = retrieve(self.L, RetrievalContext(stage="shot_planning", project="proj-a"), record=False)
        self.assertEqual(ctx["conflicts"][0]["preferred"], b["uid"])

    def test_contradicting_evidence_reopens_validated_lesson(self):
        self.validate(self.cont["uid"])
        self.L.add_evidence(self.cont["uid"], kind="frame", ref="f9", description="SYNTHETIC counterexample",
                            stance="contradicts")
        self.assertEqual(self.L.get("lessons", self.cont["uid"])["status"], "under_evaluation")


class Applications(Base):
    def test_application_tracking_and_critical_lessons(self):
        crit = self.lesson(criticality="critical", title="SYNTHETIC critical")
        normal = self.lesson(statement="Match lighting direction across the cut", category="segment_transitions",
                             title="SYNTHETIC normal")
        ctx = retrieve(self.L, RetrievalContext(stage="continuity_analysis", project="proj-a"))
        task = ctx["task_uid"]
        self.assertTrue(next(l for l in ctx["lessons"] if l["uid"] == crit["uid"])["must_address"])
        with self.assertRaises(LearningError) as cm:
            self.L.close_task(task)
        self.assertEqual(cm.exception.code, "CRITICAL_LESSON_IGNORED")
        with self.assertRaises(LearningError):
            self.L.record_application(task, crit["uid"], decision="applied")  # must say what it influenced
        self.L.record_application(task, crit["uid"], decision="applied",
                                  influenced="added wardrobe line to SEG02 brief")
        self.L.close_task(task)
        apps = {a["lesson_uid"]: a for a in self.L.applications(task)}
        self.assertEqual(apps[crit["uid"]]["decision"], "applied")
        self.assertEqual(apps[normal["uid"]]["decision"], "excluded")
        self.assertIn("non-critical", apps[normal["uid"]]["exclusion_reason"])
        self.L.record_recurrence(task, crit["uid"], recurred=True, ref="SYNTHETIC seg02 v1 QC")
        self.assertTrue(any(e["kind"] == "recurrence_check" for e in self.L.evidence(crit["uid"])))
        props = self.L.propose_checks()
        self.assertEqual(len(props), 1)
        self.assertEqual(self.L.get("check_proposals", props[0])["status"], "proposed")

    def test_recurring_defects_become_proposed_checks(self):
        for seg in (1, 2):
            self.L.record_defect(project="proj-a", segment_index=seg, category="wardrobe", severity="MAJOR",
                                 intended="same jacket", observed="different jacket", **SYN)
        props = self.L.propose_checks()
        self.assertEqual(len(props), 1)
        self.assertEqual(self.L.propose_checks(), [], "no duplicate proposals")


class Reporting(Base):
    def test_no_data_is_reported_as_no_data(self):
        rep = learning_report(self.L)
        self.assertEqual(rep["data_label"], "SYNTHETIC / TEST DATA")
        for k in ("first_attempt_approval_rate", "average_generation_attempts_per_segment", "lessons_retrieved_per_task",
                  "defect_related_spend_credits", "advertising_performance_records", "repairs_succeeded"):
            self.assertIsNone(rep[k]["value"], k)
            self.assertTrue(rep[k]["reason"], k)

    def test_metrics_from_synthetic_fixture(self):
        self.enable_budget()
        p = self.new_project("proj-a", 2)
        self.produce_and_approve(p, 1)              # first-attempt approval
        self.generate(p, 2)
        self.pass_qc(p, 2)
        self.owner_decides("request-changes", p, 2)
        self.generate(p, 2, reason="repair", params={"prompt": "v2"})
        self.pass_qc(p, 2)
        self.owner_decides("approve", p, 2)
        self.L.record_defect(project=p, segment_index=2, version_no=1, category="wardrobe", severity="MAJOR",
                             intended="a", observed="b", cost_credits=1, **SYN)
        rep = learning_report(self.L)
        self.assertEqual(rep["first_attempt_approval_rate"]["value"], 0.5)
        self.assertEqual(rep["average_generation_attempts_per_segment"]["value"], 1.5)
        self.assertEqual(rep["defect_related_spend_credits"]["value"], 1.0)


class Persistence(Base):
    def test_everything_survives_restart(self):
        fb = self.L.record_feedback("The dialogue is too slow.", project="proj-a", **SYN)
        l = self.lesson()
        ctx = retrieve(self.L, RetrievalContext(stage="continuity_analysis", project="proj-a"))
        self.restart()
        L2 = self.studio.learning
        self.assertEqual(L2.get("feedback", fb["uid"])["original_text"], "The dialogue is too slow.")
        self.assertEqual(L2.get("lessons", l["uid"])["status"], "proposed")
        self.assertEqual(len(L2.applications(ctx["task_uid"])), 1)


if __name__ == "__main__":
    unittest.main()
