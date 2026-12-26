"""Phase 6 mega context engine. Uses the SYNTHETIC Hearthstone demo plan (fictional; not Everwell) as a living
fixture copied into a temporary studio, plus deliberately broken variants."""

import copy
import json
import os
import shutil
import stat
import subprocess
import sys
import unittest
from pathlib import Path

from helpers import ROOT, StudioTestCase, simulate_owner

from studio.budget import BudgetBlocked
from studio.errors import GateBlocked
from studio.planning import (compile_segment, parse_script, plan_status, readiness, record_plan_version, render_all,
                             show, validate_project_plan)
from studio.planning.intake import ingest_script, init_project, sha256_file
from studio.planning.state import (PlanningError, approval_subject, current_approval_subject, approve_plan, assets_fingerprint, plan_approval_status,
                                   plan_fingerprint, record_review, set_stage)

DEMO = ROOT / "examples" / "demo-studio" / "projects" / "synthetic-hearthstone-sunday"
PID = "synthetic-hearthstone-sunday"


def _writable_copy(src, dst):
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("reviews", "briefs"))
    for p in Path(dst).rglob("*"):
        if p.is_file():                          # a folder without its execute bit can't be opened on a Mac
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)


class Base(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.pdir = self.root / "projects" / PID
        _writable_copy(DEMO, self.pdir)
        proj = self.load("project.json")
        reg = json.loads((self.root / "config" / "sop.json").read_text(encoding="utf-8"))["active"]
        proj.update(sop_id=reg["sop_id"], sop_version=reg["version"], sop_sha256=reg["sha256"])
        self.save("project.json", proj)
        for f in ("mega-context.md", "creative-overview.md", "mega-context.index.json"):
            (self.pdir / "plan" / f).unlink(missing_ok=True)
        self.plan = self.load("plan/shot-plan.json")
        self.plan["plan_version"] = 1
        self.save("plan/shot-plan.json", self.plan)
        render_all(self.pdir, "test")

    def load(self, rel):
        return json.loads((self.pdir / rel).read_text(encoding="utf-8"))

    def save(self, rel, data):
        (self.pdir / rel).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")

    def codes(self, plan=None, rerender=True):
        if plan is not None:
            self.save("plan/shot-plan.json", plan)
            if rerender:
                render_all(self.pdir, "test")
        return {i.code for i in validate_project_plan(self.root, PID) if i.severity in ("BLOCKER", "MAJOR")}

    def p(self):
        return copy.deepcopy(self.plan)

    def shot(self, plan, sid):
        return next(s for s in plan["shots"] if s["shot_id"] == sid)

    def assertFlags(self, code, plan=None, rerender=True):
        found = self.codes(plan, rerender)
        self.assertIn(code, found, sorted(found))


class DemoPlan(Base):
    def test_demo_plan_passes_all_deterministic_checks(self):
        issues = validate_project_plan(self.root, PID)
        hard = [i.as_dict() for i in issues if i.severity in ("BLOCKER", "MAJOR") and not i.code.startswith("PRODUCTION_")]
        self.assertEqual(hard, [])
        self.assertIn("PRODUCTION_STYLE_REFERENCE_MISSING", {i.code for i in issues}, "honest about the missing style reference")

    def test_demo_plan_is_rich_not_template_filler(self):
        texts = [s["cinematography_rationale"] for s in self.plan["shots"]] + [s["purpose"] for s in self.plan["shots"]]
        self.assertEqual(len(texts), len(set(texts)), "every shot has its own rationale and purpose")
        self.assertGreaterEqual(len(self.plan["shots"]), 12)
        self.assertTrue(all(len(s["generation"]["qc_criteria"]) >= 1 for s in self.plan["shots"]))

    def test_rendered_artifacts_are_indexed_labelled_and_fingerprinted(self):
        text = (self.pdir / "plan" / "mega-context.md").read_text(encoding="utf-8")
        self.assertIn(f"plan_sha256: {plan_fingerprint(self.plan)}", text)
        self.assertIn("SYNTHETIC DEMONSTRATION", text)
        for n in range(1, 13):
            self.assertIn(f"## {n}.", text)
        s05 = show(self.pdir, "S05")
        self.assertIn("S05", s05.splitlines()[0])
        self.assertNotIn("#### S06", s05, "show returns only the requested section")
        self.assertIn("Then I'll take her seat today. If that's alright with you.", s05)


class ScriptIntegrity(Base):
    def test_ingest_preserves_original_and_parses_exactly(self):
        src = self.root / "s.txt"
        raw = "[SCENE: A room.]\nANNA: Hello, Ben.\nBEN (O.S.): (softly) Hi.\nNARRATOR (V.O.): Buy nothing.\nANNA: Wait. (a long pause) Why?\n"
        src.write_text(raw, encoding="utf-8")
        d = init_project(self.root, "p2", brand="x", title="t", sop={"sop_id": "s", "version": "1", "sha256": "h"}, synthetic=True)
        ledger, speakers = ingest_script(d, src)
        self.assertEqual((d / "inputs" / "s.txt").read_text(encoding="utf-8"), raw, "original copied byte-for-byte")
        self.assertEqual(ledger["source_sha256"], sha256_file(src))
        self.assertFalse(os.access(d / "inputs" / "s.txt", os.W_OK), "original is read-only")
        kinds = [(l["kind"], l["text"], l["speaker"], l["presence"], l["delivery_note"]) for l in ledger["lines"]]
        self.assertEqual(kinds, [("scene_cue", "SCENE: A room.", None, None, None),
                                 ("spoken", "Hello, Ben.", "CHAR_ANNA", "on_screen", None),
                                 ("spoken", "Hi.", "CHAR_BEN", "off_screen", "softly"),
                                 ("narration", "Buy nothing.", "CHAR_NARRATOR", "narration", None),
                                 ("spoken", "Wait. Why?", "CHAR_ANNA", "on_screen", "a long pause")])

    def test_alternate_openings_block_until_selected(self):
        txt = "ALT HOOK A - MAYA: Version one.\nALT HOOK B - MAYA: Version two.\nOTIS: Main line.\n"
        lines, _ = parse_script(txt)
        self.assertEqual(sum(1 for l in lines if l["ambiguity"]), 2)
        lines, _ = parse_script(txt, selected_variant="A")
        amb = [l for l in lines if l["ambiguity"]]
        self.assertEqual([l["variant"] for l in amb], ["B"], "the unselected alternate stays unresolved")

    def test_missing_duplicate_reordered_and_misassigned_dialogue(self):
        p = self.p()
        self.shot(p, "S03")["audio"]["lines"] = []
        self.assertFlags("LINE_NOT_COVERED", p)
        p = self.p()
        self.shot(p, "S04")["audio"]["lines"].append(copy.deepcopy(self.shot(p, "S03")["audio"]["lines"][0]))
        self.assertFlags("LINE_DUPLICATED", p)
        p = self.p()
        a, b = self.shot(p, "S03"), self.shot(p, "S04")
        a["audio"]["lines"], b["audio"]["lines"] = b["audio"]["lines"], a["audio"]["lines"]
        self.assertFlags("LINE_ORDER_CHANGED", p)
        p = self.p()
        self.shot(p, "S03")["audio"]["lines"][0]["speaker"] = "CHAR_OTIS"
        self.assertFlags("SPEAKER_CHANGED", p)
        p = self.p()
        self.shot(p, "S03")["audio"]["lines"][0]["text"] = "You set out two cups."
        self.assertFlags("SCRIPT_TEXT_CHANGED", p)


class StructureAndContinuity(Base):
    def test_shot_boundary_must_agree_with_transition_table(self):
        # review v2 (C): a stale shot-level boundary that contradicts the transitions table is caught
        p = self.p()
        self.shot(p, "S13")["boundary"]["transition_to_next"] = "continuity_extension"  # table says time_jump
        self.assertFlags("TRANSITION_INCONSISTENT", p)

    def test_missing_and_duplicate_shot_ids(self):
        p = self.p()
        self.shot(p, "S04")["shot_id"] = "S03"
        self.assertFlags("DUPLICATE_SHOT_ID", p, rerender=False)
        p = self.p()
        del self.shot(p, "S05")["shot_id"]
        self.assertFlags("MISSING_FIELD", p, rerender=False)
        from studio.planning.state import PlanningError as PE
        with self.assertRaises(PE):
            render_all(self.pdir, "test")  # renderer refuses a structurally broken plan

    def test_missing_scene_information(self):
        p = self.p()
        del p["scenes"][0]["camera_strategy"]
        self.assertFlags("MISSING_FIELD", p, rerender=False)
        p = self.p()
        self.shot(p, "S02")["scene_id"] = "SC9"
        self.assertFlags("UNKNOWN_SCENE", p)

    def test_inconsistent_character_identity(self):
        p = self.p()
        self.shot(p, "S02")["characters"][0]["reference_asset_ids"] = ["AST_PRODUCT_V1"]
        self.assertFlags("INCONSISTENT_IDENTITY", p)

    def test_invalid_wardrobe_continuity(self):
        p = self.p()
        self.shot(p, "S04")["characters"][0]["wardrobe_state_id"] = "WARD_OTIS_D8"
        found = self.codes(p)
        self.assertTrue({"WARDROBE_MISMATCH", "WARDROBE_CHANGED_SAME_SCENE"} & found, found)
        p = self.p()
        self.shot(p, "S04")["characters"][0]["wardrobe_state_id"] = "WARD_OTIS_PYJAMAS"
        self.assertFlags("WARDROBE_UNKNOWN", p)

    def test_invalid_chronology(self):
        p = self.p()
        p["chronology"][0], p["chronology"][1] = p["chronology"][1], p["chronology"][0]
        self.assertFlags("CHRONOLOGY_MISMATCH", p)
        p = self.p()
        p["chronology"][1]["time_jump"] = False
        self.assertFlags("TIME_JUMP_UNMARKED", p)

    def test_missing_environment(self):
        p = self.p()
        p["environments"] = [e for e in p["environments"] if e["location_id"] != "LOC_PORCH"]
        self.assertFlags("MISSING_ENVIRONMENT", p)

    def test_prop_continuity_contradiction(self):
        p = self.p()
        s04 = self.shot(p, "S04")
        s04["boundary"]["intentional_changes"] = [c for c in s04["boundary"]["intentional_changes"] if c["field"] != "prop:CUP_OTIS"]
        found = self.codes(p)
        self.assertTrue({"PROP_CONTINUITY", "PROP_DISAPPEARS"} & found, found)

    def test_inconsistent_beginning_and_ending_states(self):
        p = self.p()
        self.shot(p, "S03")["state_in"]["characters"]["CHAR_MAYA"]["position"] = "sitting on the counter"
        self.assertFlags("STATE_DISCONTINUITY", p)

    def test_missing_transition_and_incomplete_boundary(self):
        p = self.p()
        p["transitions"] = [t for t in p["transitions"] if t["from_shot"] != "S05"]
        self.assertFlags("MISSING_TRANSITION", p)
        p = self.p()
        for t in p["transitions"]:
            if t["boundary"]:
                t["must_match"] = []
        self.assertFlags("BOUNDARY_PLAN_INCOMPLETE", p)

    def test_same_framing_cut_is_a_jump_cut(self):   # OD-044 natural cuts
        p = self.p()
        by = {s["shot_id"]: s for s in p["shots"]}
        a, b = by["S13"], by["S14"]                    # SEG02 -> SEG03, both in the kitchen
        b["story_day"], b["location_id"] = a["story_day"], a["location_id"]
        b["camera"] = dict(b["camera"], shot_size=a["camera"]["shot_size"], angle=a["camera"]["angle"])
        t = next(t for t in p["transitions"] if (t["from_shot"], t["to_shot"]) == ("S13", "S14"))
        t["story_time_advances"] = False
        self.save("plan/shot-plan.json", p)
        render_all(self.pdir, "test")
        issues = [i for i in validate_project_plan(self.root, PID) if i.code == "JUMP_CUT"]
        self.assertTrue(any(i.ref == "S14" and i.severity == "MAJOR" for i in issues), issues)


class KnowledgeClaimsProduct(Base):
    def test_missing_critical_lesson(self):
        p = self.p()
        p["knowledge_applications"] = [a for a in p["knowledge_applications"] if a["item"] != "LES-000001"]
        self.assertFlags("CRITICAL_KNOWLEDGE_IGNORED", p)

    def test_research_attribution(self):
        p = self.p()
        self.shot(p, "S02")["research"].append("CP-09999")
        self.assertFlags("UNATTRIBUTED_KNOWLEDGE", p)
        p = self.p()
        p["knowledge_applications"] = [a for a in p["knowledge_applications"] if a["item"] != "CP-00012"]
        self.assertFlags("APPLICATION_NOT_RECORDED", p)

    def test_unsupported_visual_claim(self):
        p = self.p()
        self.shot(p, "S14")["performance"]["actions"].append("show Otis's blood pressure improving after the tea")
        self.assertFlags("UNSUPPORTED_VISUAL_CLAIM", p)

    def test_unapproved_product_representation(self):
        p = self.p()
        p["product"]["details"]["colours"] = {"value": "deep red with gold lettering", "status": "creative_decision"}
        self.assertFlags("INVENTED_PRODUCT_DETAIL", p)
        man = self.load("assets/manifest.json")
        for a in man["assets"]:
            if a["asset_id"] == "AST_PRODUCT_V1":
                a["approval_status"] = "pending"
        self.save("assets/manifest.json", man)
        issues = {i.code for i in validate_project_plan(self.root, PID)}
        self.assertTrue({"UNAPPROVED_ASSET", "PRODUCTION_PRODUCT_REFERENCE_MISSING"} <= issues)

    def test_style_observation_needs_a_real_reference(self):
        p = self.p()
        p["style_bible"]["items"][0]["status"] = "observed"
        self.assertFlags("STYLE_OBSERVATION_UNSUPPORTED", p)


class Timing(Base):
    def test_compressed_dialogue_and_padded_final_segment(self):
        p = self.p()
        self.shot(p, "S05")["timing"]["estimated_seconds"] = 1.0
        self.assertFlags("DIALOGUE_CRAMMED", p)
        p = self.p()
        p["segments"][2]["planned_seconds"] = 30.0
        self.assertFlags("FINAL_SEGMENT_PADDED", p)

    def test_prerecorded_narration_is_timed_from_the_recording(self):
        p = self.p()
        self.shot(p, "S05")["timing"]["estimated_seconds"] = 1.0
        seg = next(g for g in p["segments"] if "S05" in g["shot_ids"])
        seg["audio_slice"] = {"track": "narration.wav", "start": 10.0, "end": 40.0}
        found = self.codes(p)
        self.assertNotIn("DIALOGUE_CRAMMED", found)               # no words-per-second guess for recorded narration
        self.assertIn("NARRATION_TIMING_MISSING", found)
        seg["audio_slice"]["line_timing"] = "plan/line-timing.json"
        narrated = [self.shot(p, x) for x in seg["shot_ids"] if self.shot(p, x)["audio"]["lines"]]
        for n, s in enumerate(narrated):
            s["segment_time"] = f"{2 * n}-{2 * n + 2}"
        timing = [{"line_id": l["line_id"], "start": 10.0 + 2 * n + 0.2, "end": 10.0 + 2 * n + 1.9}
                  for n, s in enumerate(narrated) for l in s["audio"]["lines"]]
        self.save("plan/line-timing.json", timing)
        self.assertNotIn("NARRATION_OUTSIDE_SHOT", self.codes(p))
        timing[0]["end"] += 5.0                                   # spoken long after its shot has cut away
        self.save("plan/line-timing.json", timing)
        self.assertFlags("NARRATION_OUTSIDE_SHOT", p)

    def test_unnecessary_per_shot_generation(self):
        p = self.p()
        p["segments"][0]["generation_unit"] = "per_shot_justified"
        self.assertFlags("PER_SHOT_UNJUSTIFIED", p)


class VersionsAndApproval(Base):
    def ready_for_approval(self):
        record_plan_version(self.studio, PID, note="test v1", authored_by="test", synthetic=True)
        render_all(self.pdir, "test")
        for ps in "ABCDEFG":
            record_review(self.studio, PID, review_pass=ps, reviewer_type="ai_independent", reviewer_id="test", result="pass",
                          findings=[])

    def test_stale_assets_plans_and_rendered_context(self):
        self.ready_for_approval()
        sheet = self.pdir / "inputs" / "SYNTHETIC-character-sheet-placeholder.png"
        os.chmod(sheet, stat.S_IWRITE | stat.S_IREAD)
        sheet.write_bytes(b"replaced sheet")
        self.assertIn("STALE_ASSET", {i.code for i in validate_project_plan(self.root, PID)})
        p = self.p()
        self.shot(p, "S01")["purpose"] += " (edited)"
        self.save("plan/shot-plan.json", p)
        self.assertIn("RENDERED_CONTEXT_STALE", {i.code for i in validate_project_plan(self.root, PID)})
        self.assertTrue(any("changed since the last recorded version" in b
                            for b in readiness(self.studio, PID)["blocking_for_approval"]))
        with self.assertRaises(PlanningError) as cm:
            record_plan_version(self.studio, PID, note="overwrite", authored_by="test")
        self.assertEqual(cm.exception.code, "PLAN_VERSION", "versions are never overwritten")

    def test_owner_plan_approval_is_bound_and_invalidated_by_change(self):
        self.ready_for_approval()
        cur_sha = plan_fingerprint(self.load("plan/shot-plan.json"))
        assets = assets_fingerprint(self.load("assets/manifest.json"))
        with self.assertRaises(Exception):
            approve_plan(self.studio, PID, None)
        with self.assertRaises(Exception):
            approve_plan(self.studio, PID, simulate_owner("plan-approve:wrong"))
        approve_plan(self.studio, PID, simulate_owner(current_approval_subject(self.studio, PID)))
        self.assertTrue(plan_approval_status(self.studio, PID)[0])
        man = self.load("assets/manifest.json")
        man["assets"][0]["purpose"] += " "  # does not change approval fingerprint (purpose not included)
        man["assets"][1]["version"] = 2
        self.save("assets/manifest.json", man)
        ok, why = plan_approval_status(self.studio, PID)
        self.assertFalse(ok)
        self.assertIn("assets changed", why)

    def test_approval_requires_reviews_and_never_unlocks_spending(self):
        record_plan_version(self.studio, PID, note="v1", authored_by="test", synthetic=True)
        render_all(self.pdir, "test")
        sha = plan_fingerprint(self.load("plan/shot-plan.json"))
        conf = simulate_owner(current_approval_subject(self.studio, PID))
        with self.assertRaises(PlanningError) as cm:
            approve_plan(self.studio, PID, conf)
        self.assertEqual(cm.exception.code, "NOT_READY_FOR_APPROVAL")
        self.studio.segments.create_project(PID)
        self.studio.segments.add_segments(PID, 1)
        self.studio.segments.mark_planned(PID, 1)
        # Phase 7: the mandatory pre-generation gate refuses first (no plan approval), before the budget guard
        err = self.assertBlocked(GateBlocked, "PRE_GENERATION_GATE", self.generate, PID, 1)
        self.assertIn("plan_approval", str(err))

    def test_plan_approval_cli_refuses_non_interactive(self):
        record_plan_version(self.studio, PID, note="v1", authored_by="test", synthetic=True)
        self.studio.close()
        env = dict(os.environ, STUDIO_HOME=str(self.root), PYTHONPATH=str(ROOT / "tools"))
        r = subprocess.run([sys.executable, "-m", "studio", "plan", "approve", PID], env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertIn("NOT_INTERACTIVE", r.stderr)
        self.studio = self.open_studio()

    def test_interrupted_planning_recovers_from_stored_state(self):
        record_plan_version(self.studio, PID, note="v1", authored_by="test", synthetic=True)
        for st in ("intake", "knowledge_retrieval", "script_analysis"):
            set_stage(self.studio, PID, 1, st, "completed")
        set_stage(self.studio, PID, 1, "shot_plan", "in_progress", "interrupted mid-way")
        self.restart()  # new session / reboot / context loss
        s = plan_status(self.studio, PID)
        self.assertEqual(s["plan_version"], 1)
        self.assertIn("script_analysis", s["completed_stages"])
        self.assertIn("shot_plan", s["incomplete_stages"])
        self.assertTrue(s["next_action"])
        self.assertEqual(s["script"]["lines"], 17)


class Compiler(Base):
    def setUp(self):
        super().setUp()
        self.ledger = self.load("script/ledger.json")

    def test_brief_is_complete(self):
        b = compile_segment(self.plan, self.ledger, "SEG01")
        e = b["essential"]
        expected = [l["line_id"] for s in self.plan["shots"] if s["segment_id"] == "SEG01" for l in s["audio"]["lines"]]
        self.assertEqual([l["line_id"] for l in e["exact_dialogue"]], expected)
        for l in e["exact_dialogue"]:
            self.assertEqual(l["text"], next(x["text"] for x in self.ledger["lines"] if x["line_id"] == l["line_id"]))
        self.assertTrue(e["wardrobe_now"] and e["characters"] and e["start_state"] and e["end_state"])
        self.assertIn("AST_CHARSHEET_V1", e["reference_assets"])
        self.assertTrue(e["prohibited_changes"] and e["qc_criteria"] and e["critical_instructions"])
        self.assertEqual(b["status"], "UNVERIFIED_PROVIDER")
        self.assertTrue(compile_segment(self.plan, self.ledger, "SEG03")["essential"]["segment"]["is_final"])

    def test_simulated_provider_conflicts_block_and_never_truncate(self):
        full = compile_segment(self.plan, self.ledger, "SEG01")
        tight = compile_segment(self.plan, self.ledger, "SEG01", profile={
            "name": "SIMULATED", "max_prompt_chars": 500, "max_reference_assets": 1, "max_segment_seconds": 20, "verified": True})
        self.assertEqual(tight["status"], "BLOCKED")
        self.assertEqual(len(tight["conflicts"]), 2, tight["conflicts"])  # chars + duration (only 1 ref asset in SEG01)
        self.assertEqual(tight["essential"], full["essential"], "essential context is never truncated")
        seg2 = compile_segment(self.plan, self.ledger, "SEG02", profile={"name": "SIMULATED", "max_reference_assets": 1,
                                                                         "verified": True})
        self.assertTrue(any("reference assets" in c for c in seg2["conflicts"]), "identity + product refs cannot be dropped")

    def test_essential_size_counts_each_shot_rule_once(self):
        # everwell-black-eli5 SEG02: shot-scoped rules were measured three times though the prompt prints them once
        plan = json.loads(json.dumps(self.plan))
        sid = next(s["shot_id"] for s in plan["shots"] if s["segment_id"] == "SEG01")
        plan.setdefault("instructions", []).append({"instruction_id": "I-BIG", "scope": "shot", "target": sid,
                                                    "kind": "critical", "text": "x" * 3000})
        b = compile_segment(plan, self.ledger, "SEG01")
        base = compile_segment(self.plan, self.ledger, "SEG01")["essential_chars"]
        self.assertTrue(3000 < b["essential_chars"] - base < 3300, b["essential_chars"] - base)
        self.assertIn("x" * 3000, json.dumps(b["essential"]["shot_sequence"]), "the rule still reaches its shot")

    def test_shot_only_instructions_stay_scoped(self):
        # review v2 (F, MAJOR): a single-request brief must not turn one shot's prohibition into a segment-wide order
        e = compile_segment(self.plan, self.ledger, "SEG01")["essential"]
        self.assertNotIn("do not show Maya", e["prohibited_changes"])
        seq = {x["shot"]: x for x in e["shot_sequence"]}
        self.assertIn("do not show Maya", seq["S01"]["this_shot_only_prohibited"])
        self.assertNotIn("do not show Maya", seq["S02"]["this_shot_only_prohibited"])
        e2 = compile_segment(self.plan, self.ledger, "SEG02")["essential"]
        self.assertNotIn("no face shown", e2["prohibited_changes"])
        self.assertIn("no face shown", {x["shot"]: x for x in e2["shot_sequence"]}["S12"]["this_shot_only_prohibited"])
        # Phase 7: scopes are explicit. Repeating a rule in every shot no longer promotes it (that heuristic was
        # fragile); a segment-scoped instruction is segment-wide without being repeated anywhere.
        p = self.p()
        for s in p["shots"]:
            if s["segment_id"] == "SEG03":
                s["generation"]["prohibited_changes"].append("no rain")
        e3 = compile_segment(p, self.ledger, "SEG03")["essential"]
        self.assertNotIn("no rain", e3["prohibited_changes"])
        self.assertTrue(all("no rain" in x["this_shot_only_prohibited"] for x in e3["shot_sequence"]))
        p = self.p()
        p.setdefault("instructions", []).append({"instruction_id": "I-RAIN", "scope": "segment", "target": "SEG03",
                                                 "kind": "prohibited", "source": "plan", "text": "no rain"})
        e3 = compile_segment(p, self.ledger, "SEG03")["essential"]
        self.assertIn("no rain", e3["prohibited_changes"])
        self.assertFalse(any("no rain" in x["this_shot_only_prohibited"] for x in e3["shot_sequence"]))


class Isolation(StudioTestCase):
    def test_project_scoped_knowledge_does_not_leak(self):
        from studio.planning.knowledge import run_knowledge_retrieval
        sop = {"sop_id": "s", "version": "1", "sha256": "h"}
        init_project(self.root, "proj-a", brand="b", title="A", sop=sop, synthetic=True)
        init_project(self.root, "proj-b", brand="b", title="B", sop=sop, synthetic=True)
        self.studio.learning.create_lesson(
            title="SYNTHETIC A-only", statement="A-only wardrobe rule", scope="project", scope_ref={"project": "proj-a"},
            category="wardrobe", stages=["continuity_analysis", "prompt_preparation"], tags=["continuity"],
            evidence=[{"kind": "frame", "ref": "f", "description": "SYNTHETIC"}], synthetic=True)
        a = {i["uid"] for i in run_knowledge_retrieval(self.studio, "proj-a", brand="b")["items"]}
        b = {i["uid"] for i in run_knowledge_retrieval(self.studio, "proj-b", brand="b")["items"]}
        self.assertIn("LES-000001", a)
        self.assertNotIn("LES-000001", b)

    def test_demo_is_isolated_from_the_real_studio(self):
        proj = json.loads((DEMO / "project.json").read_text(encoding="utf-8"))
        self.assertTrue(proj["synthetic"])
        real = ROOT / "state" / "studio.db"
        if real.is_file():
            import sqlite3
            c = sqlite3.connect(f"file:{real.as_posix()}?mode=ro", uri=True)
            try:
                tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if "plan_versions" in tables:
                    self.assertEqual(c.execute("SELECT COUNT(*) FROM plan_versions WHERE project=?", (PID,)).fetchone()[0], 0)
            finally:
                c.close()
        self.assertFalse((ROOT / "projects" / PID).exists(), "the demo never lives in the real projects folder")


if __name__ == "__main__":
    unittest.main()
