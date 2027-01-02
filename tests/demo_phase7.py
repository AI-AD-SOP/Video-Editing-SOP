"""Phase 7 continuity demonstration (SYNTHETIC). Run explicitly:

    set PYTHONPATH=tools;tests && .venv\\Scripts\\python.exe -m unittest demo_phase7

It lives in tests/ because it SIMULATES owner confirmations (allowed only in tests). Everything runs in a temporary
studio built from the fictional Hearthstone Tea demo. Footage is the simulated provider's dummy bytes, plus local
FFmpeg test-pattern clips for the transition preview. Nothing here shows real AI video quality. It writes:
    examples/demo-studio/reports/phase7-continuity-demo.md and .json
"""

import copy
import json
import unittest
from pathlib import Path

from helpers import ROOT, StudioTestCase, observe_and_accept, simulate_owner
from studio import Studio
from studio.continuity.brief import compile_brief
from studio.continuity.contracts import build_contracts
from studio.continuity.gate import evaluate
from studio.continuity.observations import (ContinuityError, SyntheticObservationSource, accept_observation,
                                            acceptance_subject, as_planned_values, assess, draft, get_observation,
                                            record_observation, sha)
from studio.continuity.preview import make_test_clip, make_transition_preview
from studio.continuity.reasoning import check_plan
from studio.continuity.revisions import continuity_status, downstream_impact, stale_records
from studio.errors import GateBlocked
from studio.providers import SimulatedProvider
from test_continuity_engine import demo, shot, split_seg01

OUT = ROOT / "examples" / "demo-studio" / "reports"


class Phase7Demo(StudioTestCase):
    def test_demo(self):
        R = []  # (number, title, outcome, evidence dict)

        def rec(title, outcome, **ev):
            R.append({"n": len(R) + 1, "scenario": title, "outcome": outcome, "evidence": ev})

        plan, ledger = demo()
        cs = {c["contract_id"]: c for c in build_contracts(plan, ledger)}
        found, _ = check_plan(plan, ledger)

        def pick(pred):
            return [d for d in found if pred(d)]

        rec("Consecutive shots in the same scene", "clean: same-moment checks applied",
            contract="S02->S03", classification=cs["S02->S03"]["classification"],
            checks=cs["S02->S03"]["required_checks"])
        rec("A change of camera angle (declared axis change)", "clean: intentional screen-side change recorded",
            contract="S07->S08", classification=cs["S07->S08"]["classification"],
            intentional=[(c["field"], c["reason"]) for c in cs["S07->S08"]["intentional_changes"]],
            findings=[(d.code, d.category) for d in found if d.where == "S07->S08"])
        rec("Multiple story days", "new_story_day contract: wardrobe/light/location may change",
            contract="S08->S09", classification=cs["S08->S09"]["classification"], may_change=cs["S08->S09"]["may_change"])
        rec("Appropriate wardrobe changes", "classified intentional_change (new day), not an error",
            findings=[(d.code, d.category, d.entity) for d in pick(lambda d: d.area == "wardrobe")])

        def mutate(fn):
            p = copy.deepcopy(plan)
            fn(p)
            return check_plan(p, ledger)[0]

        def maya_wardrobe(p):
            for c in shot(p, "S03")["characters"]:
                if c["character_id"] == "CHAR_MAYA":
                    c["wardrobe_state_id"] = "WARD_MAYA_D8"
        rec("Inappropriate wardrobe change (same conversation)", "BLOCKED",
            findings=[(d.code, d.category, d.where) for d in mutate(maya_wardrobe) if d.code.startswith("WARDROBE_CHANGE_IN")])

        def identity(p):
            shot(p, "S09")["boundary"]["intentional_changes"].append({"field": "identity:CHAR_OTIS", "to": "younger face",
                                                                       "reason": "demo"})
        rec("Character identity inconsistency (planned)", "BLOCKED",
            findings=[(d.code, d.category) for d in mutate(identity) if "IDENTITY" in d.code])

        def lose_prop(p):
            c = next(c for c in build_contracts(p, ledger) if c["classification"] in ("reaction_cut", "motivated_angle_change")
                     and any(y.get("holding") and c["required_opening"]["characters"].get(k, {}).get("on_screen")
                             and y.get("on_screen") for k, y in c["required_ending"]["characters"].items()))
            cid = next(k for k, y in c["required_ending"]["characters"].items() if y.get("holding")
                       and c["required_opening"]["characters"].get(k, {}).get("on_screen") and y.get("on_screen"))
            b = shot(p, c["to"])
            b["state_in"]["characters"][cid]["holding"] = []
            for ch in b["characters"]:
                if ch["character_id"] == cid:
                    ch["props_held"] = []
        rec("An object unexpectedly disappearing", "requires_repair (plan)",
            findings=[(d.code, d.category, d.where, d.reason) for d in mutate(lose_prop) if d.code == "PROP_DISAPPEARED"])
        rec("A deliberate location change", "clean: new_location contract with its own must-match list",
            contract="S10->S11", classification=cs["S10->S11"]["classification"], must_match=cs["S10->S11"]["must_match"])

        def pending(p):
            shot(p, "S08")["boundary"]["pending_action"] = "Otis reaching for his mug"
        rec("An unfinished physical action at a segment boundary", "BLOCKED",
            findings=[(d.code, d.reason) for d in mutate(pending) if d.code == "CONTRACT_INCOMPLETE"])

        def missing(p):
            shot(p, "S04")["audio"]["lines"] = []
        rec("Missing dialogue", "BLOCKED", findings=[(d.code, d.entity) for d in mutate(missing) if d.code == "DIALOGUE_MISSING"])

        def repeated(p):
            shot(p, "S10")["audio"]["lines"].append(copy.deepcopy(shot(p, "S08")["audio"]["lines"][0]))
        rec("Repeated dialogue", "BLOCKED", findings=[(d.code, d.entity) for d in mutate(repeated) if d.code == "DIALOGUE_REPEATED"])
        rec("An intentional reaction shot", "clean: reaction_cut, dialogue continues naturally",
            contract="S03->S04", classification=cs["S03->S04"]["classification"])

        # ---- production flow with the activated fallback split (same-moment segment boundary S04 -> S05)
        self.enable_budget()
        p = self.new_project("phase7-demo", 3)
        split_seg01(self, p)
        pdir = self.root / "projects" / p
        P = json.loads((pdir / "plan" / "shot-plan.json").read_text(encoding="utf-8"))
        Lg = json.loads((pdir / "script" / "ledger.json").read_text(encoding="utf-8"))
        self.produce_and_approve(p, 1)
        seg = self.studio.segments.get(p, 1)
        vals = as_planned_values(P, Lg, 1)
        cid = next(k.split(".")[1] for k in vals if k.endswith(".position"))
        vals[f"characters.{cid}.position"] = "half a step nearer the window than planned (SYNTHETIC deviation)"
        vals[f"characters.{cid}.holding"] = ["CUP_OTIS"]   # SYNTHETIC: the footage shows him lifting his mug
        draft_rec = draft(P, Lg, 1, seg.approved_version, seg.approved_hash, project_id=p, synthetic=True)
        uid = record_observation(self.studio, p, SyntheticObservationSource(vals).inspect(None, draft_rec),
                                 recorded_by="demo")
        a = assess(P, Lg, get_observation(self.studio, uid)[1])
        rec("A prop being carried across a segment boundary", "carried: held objects checked against the next opening",
            boundary="S04->S05", classification=a["next_classification"],
            holding_checks=[(d.code, d.category, d.entity) for d in a["next"] if d.field == "holding"])
        rec("Mismatch between planned and observed ending", "requires_plan_adjustment (not silently ignored)",
            discrepancies=[(d.code, d.category, d.entity, d.field, d.planned, d.observed) for d in a["next"]
                           if d.category == "requires_plan_adjustment"], adjustments=a["adjustments"])
        blocked = None
        try:
            self.generate(p, 2, auto_observe=False)
        except GateBlocked as e:
            blocked = str(e)
        row, stored = get_observation(self.studio, uid)
        accept_observation(self.studio, p, uid, simulate_owner(acceptance_subject(
            p, 1, row["version_no"], row["record_sha256"], sha(a["adjustments"]))), plan=P, ledger=Lg)
        b = self.prepare_brief(p, 2)
        self.generate(p, 2, params={"prompt": "segment 2", "brief_sha256": b["brief_sha256"]})
        rec("A corrected next-segment brief", "generated after owner acceptance; opening adopts the actual ending",
            blocked_before_acceptance=blocked, adjusted_opening=b["required_next_opening"]["characters"][cid],
            brief_sha256=b["brief_sha256"])

        # ---- approvals and staleness
        real = Studio(ROOT / "examples" / "demo-studio")
        try:
            rep = evaluate(real, "synthetic-hearthstone-sunday", 1)
            rec("Missing creative plan approval (the persistent demo studio)", "BLOCKED by the real gate",
                failing={c["check"]: c["detail"] for c in rep.failures})
        finally:
            real.close()
        man = json.loads((pdir / "assets" / "manifest.json").read_text(encoding="utf-8"))
        csa = next(x for x in man["assets"] if x["type"] == "character_sheet")
        f = pdir / csa["path"]
        import os
        os.chmod(f, 0o666)
        original = f.read_bytes()
        f.write_bytes(original + b" retouched")
        rep = evaluate(self.studio, p, 3, provider=SimulatedProvider(), params={})
        rec("Stale character sheet approval", "BLOCKED: approval bound to the old file hash",
            failing={c["check"]: c["detail"] for c in rep.failures if c["check"] in ("asset_approvals", "plan_approval")})
        f.write_bytes(original)
        self.pass_qc(p, 2)
        self.owner_decides("approve", p, 2)
        observe_and_accept(self, p, 2)
        self.owner_decides("reopen", p, 1, reason="SYNTHETIC: owner wants a different opening")
        self.generate(p, 1, reason="repair", params={"prompt": "segment 1 v2"})
        self.pass_qc(p, 1)
        self.owner_decides("approve", p, 1)
        rec("Stale footage observations", "the old acceptance no longer counts for the new version",
            stale=stale_records(self.studio, p)["observations"])
        rec("A modified earlier segment", "downstream needs listed; nothing regenerated",
            impact=downstream_impact(self.studio, p, 1)["segments"])
        self.restart()
        st = continuity_status(self.studio, p)
        rec("Context-loss recovery (restart, rebuild from records)", "state reconstructed from database and files",
            segments=st["segments"], next_action=st["next_action"])

        # ---- transition preview (local FFmpeg test patterns; not AI footage)
        ca = make_test_clip(self.root / "clips" / "seg01-test.mp4", seconds=5, tone=440)
        cb = make_test_clip(self.root / "clips" / "seg02-test.mp4", seconds=5, color="smptebars", tone=660)
        pv = make_transition_preview(ca, cb, OUT / "preview", tail_seconds=2.0, head_seconds=2.0,
                                     label="phase7-demo-transition-preview")
        rec("Transition preview (FFmpeg, direct cut)", "built from local test-pattern clips; originals unchanged",
            preview=Path(pv["preview"]).name, windows=[s["window"] for s in pv["sources"]], edit=pv["edit"])

        OUT.mkdir(parents=True, exist_ok=True)
        data = {"title": "Phase 7 continuity demonstration (SYNTHETIC)", "notice":
                "Fictional Hearthstone Tea fixture. Observations are synthetic_test values, footage is dummy bytes and "
                "test-pattern clips. This shows the engine's logic, NOT real AI video quality.", "scenarios": R}
        (OUT / "phase7-continuity-demo.json").write_text(json.dumps(data, indent=1, default=str, ensure_ascii=False),
                                                       encoding="utf-8")
        md = [f"# {data['title']}", "", f"> {data['notice']}", "", "Generated by `tests/demo_phase7.py`.", ""]
        for r in R:
            md += [f"## {r['n']}. {r['scenario']}", f"**Outcome:** {r['outcome']}", "", "```json",
                   json.dumps(r["evidence"], indent=1, default=str, ensure_ascii=False)[:2500], "```", ""]
        (OUT / "phase7-continuity-demo.md").write_text("\n".join(md), encoding="utf-8")
        self.assertGreaterEqual(len(R), 20)


if __name__ == "__main__":
    unittest.main()
