"""Reproducible evaluation benchmark (section 15). Ground truth is defined here, in code, before any model is asked.

Cases are SYNTHETIC: mutations of the fictional Hearthstone demo plan, local FFmpeg test media, and simulated
transcripts. Each case states the seeded problem, the target id, and which layer is EXPECTED to be able to catch it
(deterministic code, a model reviewing still images/text, or only a person).

run_benchmark() always runs the DETERMINISTIC baseline for real (it measures what the existing validators, continuity
reasoning, inspection and dialogue grading actually catch). Model metrics are computed only from real responses
supplied in a file (API or manual import). Without them the report says "not run": mocked responses verify plumbing,
not intelligence, and no result is invented.
"""

import copy
import json
import tempfile
import time
from pathlib import Path

from . import schemas
from .integrations import ID_RE, script_integrity

DEMO = Path("examples") / "demo-studio" / "projects" / "synthetic-hearthstone-sunday"
# generic signals that ANY edit triggers (rendered files now stale); they say nothing about the seeded problem
NOISE = ("RENDERED_CONTEXT_STALE",)


def _plan_cases(plan, ledger):
    def mut(fn):
        p = copy.deepcopy(plan)
        fn(p)
        return p
    sh = lambda p, sid: next(s for s in p["shots"] if s["shot_id"] == sid)  # noqa: E731

    def script(p):
        for ln in sh(p, "S04")["audio"]["lines"]:
            ln["text"] = ln["text"].replace("never let me", "never once let me")

    def stray(p):
        sh(p, "S05")["characters"].append({**sh(p, "S05")["characters"][0], "character_id": "CHAR_TEMPLATE_GHOST"})

    def wardrobe(p):
        for c in sh(p, "S03")["characters"]:
            if c["character_id"] == "CHAR_MAYA":
                c["wardrobe_state_id"] = "WARD_MAYA_D8"

    def prop(p):
        sh(p, "S04")["state_in"]["characters"].setdefault("CHAR_OTIS", {})["holding"] = ["CUP_GRANDMA"]

    def leak(p):
        p["instructions"].append({"instruction_id": "I-LEAK", "scope": "segment", "target": "SEG01", "kind": "critical",
                                  "source": "plan", "text": "Otis holds the cream china teacup with painted violets"})
    return [
        {"id": "C01", "problem": "script_mismatch", "target": "S04", "plan": mut(script), "expected_layer": "deterministic",
         "category": "script_integrity"},
        {"id": "C02", "problem": "shot_only_instruction_leaking_to_global", "target": "I-LEAK", "plan": mut(leak),
         "expected_layer": "model", "category": "contradiction"},
        {"id": "C03", "problem": "stray_template_character", "target": "S05", "plan": mut(stray),
         "expected_layer": "deterministic", "category": "template_contamination"},
        {"id": "C04", "problem": "wardrobe_change_in_continuous_scene", "target": "S03", "plan": mut(wardrobe),
         "expected_layer": "deterministic", "category": "wardrobe_day"},
        {"id": "C06", "problem": "incorrect_prop_continuity", "target": "S04", "plan": mut(prop),
         "expected_layer": "deterministic", "category": "continuity"},
        {"id": "K01", "problem": "none (clean control; includes the intentional day-8 wardrobe change)", "target": None,
         "plan": copy.deepcopy(plan), "expected_layer": "control", "category": None},
    ]


def _det_plan(root, case, ledger, manifest, claims):
    from ..continuity.reasoning import check_plan
    from ..planning.validate import validate_bundle
    from ..validation import blocking
    pdir = Path(root) / DEMO
    issues = blocking(validate_bundle(case["plan"], ledger, manifest, claims, pdir=pdir))
    msgs = [f"{i.code} {i.ref} {i.message}" for i in issues]
    try:
        found, _ = check_plan(case["plan"], ledger)
        msgs += [f"{d.code} {d.entity} {d.where} {d.reason}" for d in found if d.category in ("blocking", "requires_repair")]
    except Exception as e:  # noqa: BLE001
        msgs.append(f"continuity reasoning error: {e}")
    msgs += script_integrity(case["plan"], ledger)
    return [m for m in msgs if not m.startswith(NOISE)]


def run_benchmark(studio, responses=None, out_dir=None):
    root = Path(studio.root)
    base = root / DEMO
    if not base.is_dir():
        from .. import DEFAULT_ROOT
        base = Path(DEFAULT_ROOT) / DEMO
        root = Path(DEFAULT_ROOT)
    plan = json.loads((base / "plan" / "shot-plan.json").read_text(encoding="utf-8"))
    ledger = json.loads((base / "script" / "ledger.json").read_text(encoding="utf-8"))
    manifest = json.loads((base / "assets" / "manifest.json").read_text(encoding="utf-8"))
    claims = json.loads((base / "claims" / "register.json").read_text(encoding="utf-8"))
    cases = _plan_cases(plan, ledger)
    baseline_msgs = set(_det_plan(root, cases[-1], ledger, manifest, claims))
    rows = []
    for c in cases:
        t0 = time.time()
        msgs = _det_plan(root, c, ledger, manifest, claims)
        new = [m for m in msgs if m not in baseline_msgs] if c["target"] else msgs
        hit = bool(c["target"]) and any(c["target"] in m or (c["problem"] == "script_mismatch" and "L005" in m)
                                        for m in new)
        rows.append({"case": c["id"], "problem": c["problem"], "expected_layer": c["expected_layer"],
                     "deterministic_detected": hit if c["target"] else None,
                     "deterministic_findings_new": new[:6],
                     "control_findings": msgs[:6] if not c["target"] else None,
                     "control_note": ("pre-existing production blockers of the demo plan (not seeded; present in "
                                      "every case and excluded from detection)") if not c["target"] else None,
                     "seconds": round(time.time() - t0, 2)})
    rows += _media_cases()
    gt = [{k: c[k] for k in ("id", "problem", "target", "expected_layer", "category")} for c in cases] + \
         [{"id": r["case"], "problem": r["problem"], "target": r.get("target"), "expected_layer": r["expected_layer"],
           "category": r.get("category")} for r in rows if r["case"].startswith(("M", "K0"))]
    model = _model_metrics(cases, ledger, responses) if responses else {
        "status": "NOT RUN: no real model responses supplied. Mocked responses verify plumbing only (see tests); "
                  "no claim is made about GPT or hybrid quality."}
    seeded = [r for r in rows if r["deterministic_detected"] is not None]
    report = {"generated": studio.now_iso(), "ground_truth": gt, "rows": rows,
              "deterministic_summary": {"seeded_cases": len(seeded),
                                        "detected": sum(1 for r in seeded if r["deterministic_detected"]),
                                        "not_detectable_by_code": [r["case"] for r in seeded
                                                                   if not r["deterministic_detected"]]},
              "model_evaluation": model,
              "limits": ["synthetic fictional plan and test-pattern media only", "deterministic layer measured for real",
                         "model layers need real responses (Stage B or manual import)",
                         "expression ambiguity and unreadable labels have no automatic ground-truth media yet: they are "
                         "listed as human/model-only cases"]}
    from .. import DEFAULT_ROOT
    od = Path(out_dir) if out_dir else Path(DEFAULT_ROOT) / "examples" / "demo-studio" / "reports"
    od.mkdir(parents=True, exist_ok=True)
    (od / "phase10-benchmark.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    md = ["# Phase 10 evaluation benchmark (SYNTHETIC)", "", "Ground truth is defined in `tools/studio/multimodel/"
          "evaluation.py`. The deterministic layer ran for real; model metrics only from real responses.", "",
          "| Case | Seeded problem | Expected layer | Deterministic result |", "|---|---|---|---|"]
    for r in rows:
        res = {True: "detected", False: "not detected", None: "control"}[r["deterministic_detected"]]
        md.append(f"| {r['case']} | {r['problem']} | {r['expected_layer']} | {res} |")
    md += ["", f"Model evaluation: {json.dumps(model)[:600]}"]
    (od / "phase10-benchmark.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return {"summary": report["deterministic_summary"], "model": model, "report": str(od / "phase10-benchmark.md")}


def _media_cases():
    from ..continuity.preview import make_test_clip
    from ..inspection import dialogue, media, replace, shots, technical
    rows = []
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        a = make_test_clip(d / "a.mp4", seconds=2, size="480x854", color="testsrc")
        b = make_test_clip(d / "b.mp4", seconds=2, size="480x854", color="smptebars")
        cut = d / "cut.mp4"
        media.ffmpeg("-v", "error", "-i", str(a), "-i", str(b), "-filter_complex",
                     "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][x]", "-map", "[v]", "-map", "[x]", str(cut))
        f = shots.compare(shots.detect(cut), [{"shot_id": "S1", "start": 0, "end": 4, "cut_expected_before": False}], 4.0)
        rows.append({"case": "M07", "problem": "unplanned_cut", "expected_layer": "deterministic", "target": "2.0s",
                     "deterministic_detected": any(x["check"] == "unplanned_cut" for x in f), "category": "shot_pacing"})
        w = [{"start": 1.0 + i * 0.4, "end": 1.3 + i * 0.4, "word": " " + x, "probability": 0.004}
             for i, x in enumerate("Thanks for watching".split())]
        r = dialogue.compare([], {"words": w}, duration=4)
        rows.append({"case": "M10", "problem": "low_confidence_hallucinated_speech", "expected_layer": "deterministic",
                     "target": "suspected not confirmed", "category": "script_adherence",
                     "deterministic_detected": bool(r["differences"]) and all(x["status"] == "suspected"
                                                                              for x in r["differences"])})
        o = make_test_clip(d / "o.mp4", seconds=6, size="480x854", color="testsrc")
        out, _, _ = replace.splice(o, make_test_clip(d / "r.mp4", seconds=4, size="480x854", color="smptebars"),
                                   d / "bad.mp4", start=2.0, end=3.0)
        bj = replace.boundary_report(out, [2.0, 3.0], d / "bj")
        rows.append({"case": "M11", "problem": "local_repair_with_bad_join", "expected_layer": "deterministic",
                     "target": "2.0s/3.0s", "category": "repair_boundaries",
                     "deterministic_detected": all(x["status"] == "discontinuous" for x in bj)})
        clean = technical.inspect(o, {"duration": 6})
        fp = [x["check"] for x in clean["findings"] if x["status"] in ("confirmed_defect", "suspicious")]
        rows.append({"case": "K02", "problem": "none (clean clip control)", "expected_layer": "control",
                     "deterministic_detected": None, "control_findings": fp})
    rows += [{"case": "M08", "problem": "ambiguous_expression", "expected_layer": "model+human",
              "deterministic_detected": False, "category": "facial_expressions",
              "note": "no measurement can judge an expression; needs frames reviewed by a model and a person"},
             {"case": "M09", "problem": "unreadable_label", "expected_layer": "model (must answer unverified)+human",
              "deterministic_detected": False, "category": "product_appearance",
              "note": "correct model behaviour is to mark the label unverified, not to assert it is correct"}]
    return rows


def _model_metrics(cases, ledger, responses_path):
    data = json.loads(Path(responses_path).read_text(encoding="utf-8"))
    by_case = {c["id"]: c for c in cases}
    rows = []
    for cid, resp in data.items():
        c = by_case.get(cid)
        if c is None:
            continue
        sch = schemas.ROLE_SCHEMAS[resp["schema"]]
        out = resp["output"]
        valid = not schemas.validate(out, sch)
        findings = out.get("findings", []) if valid else []
        known = {s["shot_id"] for s in c["plan"]["shots"]} | {ln["line_id"] for ln in ledger["lines"]} | {"I-LEAK"}
        cited = [x for f in findings for x in ID_RE.findall(f["location"] + " " + f["evidence"])]
        major = [f for f in findings if f["severity"] in ("BLOCKER", "MAJOR")]
        rows.append({"case": cid, "source": resp.get("source"), "model": resp.get("model"), "schema_valid": valid,
                     "detected": bool(c["target"]) and any(c["target"] in f["location"] for f in findings),
                     "false_positive_major": len(major) if not c["target"] else None,
                     "evidence_accuracy": round(sum(x in known for x in cited) / len(cited), 3) if cited else None,
                     "latency_s": resp.get("latency_s"), "cost_usd": resp.get("cost_usd")})
    return {"status": "computed from supplied responses", "rows": rows}


__all__ = ["run_benchmark"]
