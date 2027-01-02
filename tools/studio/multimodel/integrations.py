"""Role builders, role validators and controller 'apply' steps into the existing records (sections 6-12).

Builders assemble the minimal evidence a role needs. Validators enforce the deterministic rules that no model may
break (locked script, valid evidence ids, real timestamps, provider limits, repair hierarchy, no competitor text).
Apply steps are called by the CONTROLLER after deciding; they write into the existing Phase 6-9 records:
    plan_draft         -> new plan version (only if the deterministic validator passes; approvals then go stale)
    plan_critique etc. -> arbitration (protected findings never outvoted)
    prompt_review      -> a prompt override bound to the exact brief + compiled prompt (Revana builder uses it)
    visual_qc          -> Phase 9 review records + SUSPECTED defects (never confirmations, never approvals)
    repair_advice      -> compared with the Phase 9 planner; decision recorded (no paid repair)
    reference_analysis -> research observations only when the ad's inspection level permits
    learning_review    -> advisory decision records only (lesson status never changes here)
"""

import difflib
import json
import re
from pathlib import Path

from .. import db
from ..inspection.dialogue import normalize
from ..revana.prompt import quoted
from ..qc import POST_GENERATION_CATEGORIES
from . import data_policy, runner
from .bundle import image_item, text_item

ID_RE = re.compile(r"\b(SEG\d{2}|S\d{2,3}|L\d{3}|SC\d+|LOC_[A-Z0-9_]+|CHAR_[A-Z0-9_]+|PROP_[A-Z0-9_]+|AST_[A-Z0-9_]+)\b")


def _load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def project_files(studio, project):
    pdir = Path(studio.root) / "projects" / project
    return pdir, _load(pdir / "project.json") or {}, _load(pdir / "plan" / "shot-plan.json"), \
        _load(pdir / "script" / "ledger.json") or {"lines": []}, _load(pdir / "assets" / "manifest.json") or {"assets": []}


def _sha(o):
    from .bundle import sha_text
    return sha_text(json.dumps(o, sort_keys=True, ensure_ascii=False))


def _segment_plan(plan, index):
    seg = next(g for g in plan["segments"] if g["index"] == index)
    shots = [s for s in plan["shots"] if s["shot_id"] in seg["shot_ids"]]
    trans = [t for t in plan.get("transitions", []) if t.get("from_shot") in seg["shot_ids"]
             or t.get("to_shot") in seg["shot_ids"]]
    return seg, shots, trans


# ============================================================ builders
def build_plan_task(studio, project, role="plan_reviewer", *, factors=None, provider=None, model=None,
                    include_research=True):
    """plan_reviewer / continuity_reviewer / creative_director / shot_planner. The reviewer never receives a
    drafting model's self-assessment: only the plan, the ledger and source evidence."""
    pdir, proj, plan, ledger, manifest = project_files(studio, project)
    items = [text_item("D1", "locked script ledger (immutable)", "script", ledger)]
    if plan is not None:
        items.append(text_item("D2", "current structured shot plan (plan/shot-plan.json)", "plan", plan))
    kc = _load(pdir / "plan" / "knowledge-context.json")
    if include_research and kc and role in ("creative_director", "shot_planner"):
        items.append(text_item("D3", "retrieved lessons and attributed research (advisory)", "research", kc))
    specifics = {
        "plan_reviewer": ("Report each problem with an exact location (shot/segment/transition id and field), "
                          "severity, affected requirement, evidence, reason, suggested correction and your "
                          "uncertainty. Deterministic validation already ran; focus on judgment.",),
        "continuity_reviewer": ("Check every transition: what must match, what may change and why; screen direction, "
                                "eyelines, positions, wardrobe/day logic, props and product permanence.",),
        "creative_director": ("Return a COMPLETE schema-2 shot plan in plan_json (as a JSON string) with extremely "
                              "detailed visual direction per shot: framing, camera, staging, action, emotional "
                              "delivery, body language, environment, wardrobe, lighting, transitions, audio, product "
                              "placement and what must not change, with explicit temporal/causal reasoning and "
                              "scoped instructions (global/segment/shot/transition). Keep every line_id, its exact "
                              "text and speaker; never add narration, change the hook/offer/CTA or invent claims. "
                              "Planned shots are NOT separate generation calls: ~30 s segments, one request each.",),
        "shot_planner": ("Return a COMPLETE schema-2 shot plan in plan_json with precise shot timing that fits every "
                         "line at natural speed, exact line ids/speakers, and segment allocation (~30 s, no padding, "
                         "natural shorter final segment).",)}[role]
    subj = {"plan_sha256": _sha(plan) if plan else None, "ledger_sha256": _sha(ledger)}
    return runner.new_model_task(studio, role, project, subject_ref=f"plan:{project}", subject_sha256=_sha(subj),
                              items=items, specifics=specifics, factors=factors, provider=provider, model=model,
                              synthetic=bool(proj.get("synthetic")))


def build_edit_review_task(studio, project, *, factors=None, provider=None, model=None):
    """plan_reviewer on the fix plan of an assembled ad (plan/edit-fix-plan.json): the ledger and the fix plan only;
    the shot plan (megabytes) stays out (Reunion final-edit pass, owner 2026-12-12)."""
    pdir, proj, _, ledger, _ = project_files(studio, project)
    fix = _load(pdir / "plan" / "edit-fix-plan.json")
    if fix is None:
        raise runner.ModelTaskError("NO_FIX_PLAN", "write plan/edit-fix-plan.json first")
    items = [text_item("D1", "locked script ledger (immutable)", "script", ledger),
             text_item("D2", "post-production fix plan for the assembled ad (plan/edit-fix-plan.json)", "plan", fix)]
    return runner.new_model_task(
        studio, "plan_reviewer", project, subject_ref=f"edit-fix-plan:{project}",
        subject_sha256=_sha({"fix": _sha(fix), "ledger_sha256": _sha(ledger)}), items=items,
        specifics=("D2 is a FIX plan for an already filmed ad, not a shot plan. Report each problem with its scene and "
                   "time range (or the D2 field), severity, reason and a concrete correction; answer D2's "
                   "questions_for_reviewer as findings; say what is missing. Spoken words never change.",),
        factors=factors, provider=provider, model=model, synthetic=bool(proj.get("synthetic")))


def build_prompt_task(studio, project, index, *, provider=None, model=None, factors=None):
    from ..revana.request import build_video_request
    pdir, proj, plan, ledger, _ = project_files(studio, project)
    brief = _load(pdir / "plan" / "briefs" / f"SEG{index:02d}.continuity.json")
    if brief is None:
        raise runner.ModelTaskError("NO_BRIEF", "compile the continuity brief first")
    req = build_video_request(studio.root, project, index, brief_sha256=brief.get("brief_sha256"), use_override=False)
    prompt = (req.get("body") or {}).get("input", {}).get("prompt")
    if not prompt:
        raise runner.ModelTaskError("NO_PROMPT", f"prompt could not be compiled: {req.get('conflicts')}")
    from ..revana import registry as kreg
    m = kreg.model(kreg.load(studio.root), req["model"])
    cap = {"model": req["model"], "mode": req["mode"], "max_prompt_chars": m["fields"]["prompt"]["max_chars"],
           "duration": req["body"]["input"]["duration"], "resolution": req["body"]["input"]["resolution"],
           "aspect_ratio": req["body"]["input"]["aspect_ratio"], "reference_slots": req["slots"],
           "notes": "reference syntax inside prompts is not documented by the provider; references are described "
                    "in prose by attachment order"}
    seg, shots, _ = _segment_plan(plan, index)
    lines = [ln for ln in ledger["lines"] if ln["line_id"] in {x["line_id"] for s in shots for x in
                                                                s.get("audio", {}).get("lines", [])}]
    rend = ((req.get("pronunciation") or {}).get("renderings") or {})
    lines = [{**ln, "spoken": rend[ln["line_id"]]["rendered"]} if ln["line_id"] in rend else ln for ln in lines]
    items = [text_item("PROMPT", f"compiled provider prompt for SEG{index:02d}", "plan", prompt),
             text_item("CAP", "verified provider capability record for this request", "measurements", cap),
             text_item("LINES", "exact dialogue for this segment (immutable)", "script", lines)]
    # OD-044: the places as already filmed, so the rewrite locks rooms, light and furniture to approved footage
    locs = {s.get("location_id") for s in shots} - {None}
    notes = pdir / "continuity" / "environment-notes.md"
    items.append(text_item("ENV", "approved look of every place in this segment (as filmed in approved segments)", "plan",
                           {"environments": [e for e in plan.get("environments", []) if e["location_id"] in locs],
                            "environment_notes": notes.read_text(encoding="utf-8") if notes.is_file() else None}))
    specifics = ("Write the final provider prompt as revised_prompt (owner OD-044: GPT writes every segment prompt). "
                 "Make hallucination nearly impossible: describe each place exactly as ENV says it was filmed (walls, "
                 "light direction and colour, furniture, props, what is behind each person), tie each shot to its "
                 "attached reference image by order, and never add a colour, material or object ENV does not show. "
                 "Every cut must be a natural cut: change shot size or angle and cut on an action or a look; no jump "
                 "cut, no repeated action across a cut, no frozen opening. Also give clearer shot phrasing, ordering, "
                 "action descriptions and negative constraints. revised_prompt must keep every quoted dialogue line exactly, keep "
                 "the FORMAT line and every ALWAYS rule, add no new dialogue, stay within max_prompt_chars, and never "
                 "change model, duration, resolution, mode or references. If essential content does not fit, report a "
                 "conflict instead of shortening it. "
                 # 2026-12-22: a room described once, away from the shots, came back as an empty hall and selfies
                 "Repeat inside EVERY shot paragraph what fills the frame behind the subject and, for a person talking to "
                 "the lens, that someone else holds the camera (unless the shot is a selfie). A planned shot without people "
                 "is an intended exception to rules about people in every frame, a line may start over such a shot and end on "
                 "camera, and a planned process time-lapse is not before/after imagery: state the exception in the prompt; "
                 "these are not conflicts and never a reason to leave revised_prompt empty.",)
    subj = {"brief": brief.get("brief_sha256"), "prompt": req["prompt_sha256"]}
    return runner.new_model_task(studio, "prompt_specialist", project, subject_ref=f"prompt:{project}:SEG{index:02d}",
                              subject_sha256=_sha(subj), items=items, specifics=specifics, factors=factors,
                              provider=provider, model=model, synthetic=bool(proj.get("synthetic")))


def select_frames(manifest, *, overview=12, max_frames=24, focus=()):
    """Adaptive batch: an overview spread + every boundary/suspicious frame + frames inside focus intervals."""
    frames = manifest["frames"]
    if len(frames) <= max_frames:          # small manifests: send every extracted frame (live finding 2026-11-24)
        return list(frames)
    def spread(items, n):
        return items if len(items) <= n else [items[round(i * (len(items) - 1) / max(1, n - 1))] for i in range(n)]

    # over the limit, thin evenly: keeping the first N once showed the reviewer only 7.6 s of a 26 s clip (2026-12-22)
    by_time = sorted(frames, key=lambda f: f["t"])
    grid = [by_time[0]["t"] + i * (by_time[-1]["t"] - by_time[0]["t"]) / max(1, overview - 1) for i in range(overview)]
    picked = {f["id"]: f for f in (min(by_time, key=lambda f: abs(f["t"] - g)) for g in grid)}
    special = [f for f in by_time if f["id"] not in picked and (
        any(r != "uniform" for r in f["reasons"]) or any(a - 0.05 <= f["t"] <= b + 0.05 for a, b in focus))]
    picked.update({f["id"]: f for f in spread(special, max_frames - len(picked))})
    return sorted(picked.values(), key=lambda f: f["t"])


def build_visual_qc_task(studio, project, index, *, provider=None, model=None, factors=None, focus=(), max_frames=24,
                         manifest_ref=None):
    from ..inspection.engine import latest_summary
    pdir, proj, plan, ledger, assets = project_files(studio, project)
    seg = studio.segments.get(project, index)
    s = latest_summary(studio, project, index, seg.current_version)
    if s is None:
        raise runner.ModelTaskError("NOT_INSPECTED", "run the Phase 9 inspection first")
    mref = manifest_ref or s["frames"]["manifest"]
    mpath = Path(studio.root) / mref / "frames" / "manifest.json"
    man = _load(mpath)
    if man is None or man["source_sha256"] != s["content_sha256"]:
        raise runner.ModelTaskError("STALE_EVIDENCE", "frame manifest missing or made for other footage")
    chosen = select_frames(man, max_frames=max_frames, focus=focus)
    images = [image_item(f["id"], mpath.parent / f["file"], "footage_frames", root=studio.root, t=f["t"],
                         source_sha256=man["source_sha256"], note=f"frame {f['n']} ({', '.join(f['reasons'])})")
              for f in chosen]
    seg_plan, shots, trans = _segment_plan(plan, index)
    ref_ids = sorted({a for s_ in shots for c in s_.get("characters", []) for a in (c.get("reference_asset_ids") or [])}
                     | {a for s_ in shots for a in ((s_.get("product") or {}).get("asset_ids") or [])})
    amap, withheld = {a["asset_id"]: a for a in assets["assets"]}, []
    for k, aid in enumerate(ref_ids, 1):
        a = amap.get(aid)
        if not a or a.get("approval_status") != "approved" or not (pdir / a["path"]).is_file():
            continue
        if (pdir / a["path"]).suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            continue
        cat = "product_images" if "product" in a["type"] or "packaging" in a["type"] else (
            "style_images" if "style" in a["type"] else "character_images")
        # a reference the owner has not granted is never sent; the rest of the check still runs, told what is missing
        if provider is not None and not proj.get("synthetic") and not data_policy.allowed(studio, project, provider.name, cat):
            withheld.append(f"{aid} ({cat})")
            continue
        images.append(image_item(f"R{k}", pdir / a["path"], cat, root=studio.root, note=f"approved reference {aid} "
                                 f"({a['type']})"))
    from ..continuity.observations import current_accepted
    prior = current_accepted(studio, project, index - 1)[1] if index > 1 else None
    meas = {"technical": [f for f in s["technical"]["findings"] if f["status"] != "info"],
            "audio": [f for f in s["audio"]["findings"] if f["status"] not in ("info",)],
            "shots": s["shots"], "coverage_of_this_bundle": {"frames_sent": len(chosen),
                                                             "frames_in_file": man["coverage"]["frames_in_file"]}}
    items = [text_item("PLAN", f"plan excerpt for segment {index}", "plan", {"segment": seg_plan, "shots": shots,
                                                                            "transitions": trans}),
             text_item("MEAS", "deterministic measurements (facts)", "measurements", meas),
             text_item("TRANS", "verified transcript comparison (local Faster Whisper; confidence-graded)",
                       "transcripts", {k: s["dialogue"].get(k) for k in ("overall", "lines", "differences")})]
    if prior:
        items.append(text_item("PRIOR", "accepted observed ending of the previous approved segment", "plan",
                               prior.get("ending_state")))
    specifics = (f"Allowed QC categories: {', '.join(POST_GENERATION_CATEGORIES)}.",
                 "Cite frame ids for every finding and give start/end only from the cited frames' timestamps. If a "
                 "label or face is too small to judge, list it under unverified and request a specific frame or crop.",
                 "Do not identify real people; compare only against the approved references given.",
                 "Never infer health outcomes; flag any visual that could imply a product claim.")
    if withheld:
        specifics += (f"Approved references withheld from you: {', '.join(withheld)}. Report any comparison that needs "
                      "them as unverified, never as a pass or a fail.",)
    subj = {"content": s["content_sha256"], "frames": [f["sha256"] for f in chosen]}
    t = runner.new_model_task(studio, "visual_qc_reviewer", project, subject_ref=f"footage:{project}:{index}:v{seg.current_version}",
                           subject_sha256=_sha(subj), items=items, images=images, specifics=specifics, factors=factors,
                           provider=provider, model=model, synthetic=bool(proj.get("synthetic")))
    return t


def build_repair_task(studio, plan_uid, *, provider=None, model=None):
    from ..inspection import repair
    from ..inspection.defects import DefectStore
    from ..inspection.engine import latest_summary
    rp = repair.get_plan(studio, plan_uid)
    project, index = rp["project"], rp["segment_index"]
    pdir, proj, plan, ledger, _ = project_files(studio, project)
    s = latest_summary(studio, project, index, rp["source_version_no"])
    defects = [DefectStore(studio).get(u) for u in rp["defect_uids"]]
    mpath = Path(studio.root) / s["frames"]["manifest"] / "frames" / "manifest.json"
    man = _load(mpath)
    a = min(d["start_s"] for d in defects if d["start_s"] is not None) if any(
        d["start_s"] is not None for d in defects) else 0.0
    b = max((d["end_s"] or d["start_s"]) for d in defects if d["start_s"] is not None) if any(
        d["start_s"] is not None for d in defects) else s["technical"]["info"]["duration"]
    chosen = [f for f in man["frames"] if a - 1.0 <= f["t"] <= b + 1.0][:16]
    images = [image_item(f["id"], mpath.parent / f["file"], "footage_frames", root=studio.root, t=f["t"],
                         source_sha256=man["source_sha256"]) for f in chosen]
    from ..revana import registry as kreg
    try:
        dur = kreg.model(kreg.load(studio.root), "seedance-2.5")["fields"]["duration"]
        limits = {"min_seconds": dur["min"], "max_seconds": dur["max"]}
    except Exception:  # noqa: BLE001
        limits = {"min_seconds": 4, "max_seconds": 30, "note": "registry not present in this studio"}
    _, shots, _ = _segment_plan(plan, index)
    items = [text_item("DEF", "confirmed defect records", "measurements", defects),
             text_item("LINES", "line timings (measured) and exact ledger lines", "transcripts",
                       {"timings": s["dialogue"].get("lines"), "ledger": [ln for ln in ledger["lines"] if ln["line_id"]
                                                                          in {x for d in defects for x in d["line_ids"]}
                                                                          or ln.get("kind") == "spoken"]}),
             text_item("PLAN", "affected shots", "plan", shots),
             text_item("LIMITS", "provider duration limits and the Phase 9 repair hierarchy", "measurements",
                       {**limits, "hierarchy": repair.LEVEL_NAMES, "segment_duration": s["technical"]["info"]["duration"],
                        "detected_cuts": s["shots"]["detected_cuts"], "controller_plan": rp["plan"]})]
    specifics = ("Propose the least destructive viable repair. Never split a spoken line; keep the interval inside the "
                 "segment; generate_seconds must be within the provider limits and >= the replacement length (no "
                 "padding). Explain both join risks.",)
    return runner.new_model_task(studio, "repair_reviewer", project, subject_ref=f"repair:{plan_uid}",
                              subject_sha256=_sha({"plan": rp["source_sha256"], "defects": rp["defect_uids"]}),
                              items=items, images=images, specifics=specifics, provider=provider, model=model,
                              synthetic=bool(proj.get("synthetic")), factors={"repair_boundary": True})


def build_reference_task(studio, ad_uid, *, provider=None, model=None):
    ad = studio.conn.execute("SELECT * FROM ad_records WHERE uid=?", (ad_uid,)).fetchone()
    if ad is None:
        raise runner.ModelTaskError("NOT_FOUND", ad_uid)
    sha = ad["local_media_sha256"]
    mdir = next((p for p in (Path(studio.root) / "knowledge" / "advertising" / "media").glob(f"*/{sha[:12]}/inspection/frames")
                 ), None) if sha else None
    man = _load(mdir / "manifest.json") if mdir else None
    if man is None:
        raise runner.ModelTaskError("NOT_ANALYZED", "run `studio inspect reference` first")
    chosen = select_frames(man, overview=10, max_frames=30)
    images = [image_item(f["id"], mdir / f["file"], "reference_frames", root=studio.root, t=f["t"],
                         source_sha256=sha) for f in chosen]
    obs = [dict(r) for r in studio.conn.execute("SELECT framework_section, aspect, observation, metric_json FROM "
                                                "ad_observations WHERE ad_uid=?", (ad_uid,))]
    items = [text_item("MEAS", "measured editing/audio facts (no script text)", "measurements", obs)]
    specifics = ("Describe transferable VISUAL execution (animation, framing, movement, editing rhythm, pacing). Never "
                 "quote or reconstruct the ad's script, never describe its characters or branding for reuse, never "
                 "state or imply commercial success.",)
    return runner.new_model_task(studio, "reference_analyst", "_research", subject_ref=f"reference:{ad_uid}",
                              subject_sha256=sha, items=items, images=images, specifics=specifics, provider=provider,
                              model=model, synthetic=bool(ad["synthetic"]))


def build_learning_task(studio, project, *, provider=None, model=None):
    rows = [dict(r) for r in studio.conn.execute("SELECT uid, title, statement, scope, scope_ref, status, confidence "
                                                 "FROM lessons WHERE status IN ('proposed','under_evaluation') AND "
                                                 "(scope_ref=? OR scope != 'project')", (project,))]
    for r in rows:
        r["evidence"] = [dict(e) for e in studio.conn.execute("SELECT kind, description, stance FROM lesson_evidence "
                                                              "WHERE lesson_uid=?", (r["uid"],))]
    _, proj, _, _, _ = project_files(studio, project)
    return runner.new_model_task(studio, "learning_reviewer", project, subject_ref=f"lessons:{project}",
                              subject_sha256=_sha(rows), items=[text_item("LES", "candidate lessons with their evidence",
                                                                          "lessons", rows)],
                              provider=provider, model=model, synthetic=bool(proj.get("synthetic")))


# ============================================================ validators
def _script_lines_in_plan(plan):
    out = []
    for s in sorted(plan.get("shots", []), key=lambda x: x.get("order", 0)):
        for ln in (s.get("audio") or {}).get("lines", []):
            out.append((ln.get("line_id"), ln.get("text"), ln.get("speaker"), s.get("shot_id")))
    return out


def script_integrity(plan, ledger):
    """Locked script preserved byte for byte: every spoken ledger line exactly once, in order, exact text/speaker."""
    led = {ln["line_id"]: ln for ln in ledger["lines"]}
    spoken = [ln["line_id"] for ln in ledger["lines"] if ln.get("kind") == "spoken"]
    got = _script_lines_in_plan(plan)
    p = []
    for lid, text, spk, sid in got:
        if lid not in led:
            p.append(f"{sid}: line {lid} is not in the locked script (invented dialogue)")
            continue
        if text is not None and text != led[lid]["text"]:
            p.append(f"{sid}: {lid} text differs from the locked script")
        if spk is not None and spk != led[lid].get("speaker"):
            p.append(f"{sid}: {lid} speaker {spk} differs from the locked script ({led[lid].get('speaker')})")
    ids = [g[0] for g in got if g[0] in led]
    dedup = []
    for i in ids:
        if not dedup or dedup[-1] != i:
            dedup.append(i)
    if [i for i in dedup if i in spoken] != spoken:
        missing = [i for i in spoken if i not in ids]
        p.append(f"spoken lines missing, repeated or reordered (missing: {missing})")
    return p


def known_ids(plan, ledger):
    ids = {ln["line_id"] for ln in ledger.get("lines", [])}
    if plan:
        ids |= {s["shot_id"] for s in plan.get("shots", [])} | {g["segment_id"] for g in plan.get("segments", [])}
        ids |= {sc.get("scene_id") for sc in plan.get("scenes", []) if isinstance(sc, dict)}
        ids |= {e.get("location_id") for e in plan.get("environments", []) if isinstance(e, dict)}
        ids |= {c.get("character_id") for c in plan.get("characters", []) if isinstance(c, dict)}
        ids |= {p.get("prop_id") for p in plan.get("props", []) if isinstance(p, dict)}
        # any id-shaped token that literally occurs in the plan (asset ids, wardrobe ids ...) is a real reference
        ids |= set(ID_RE.findall(json.dumps(plan)))
    return {i for i in ids if i}


def validate_role(studio, task, bundle, out):
    role = task["role"]
    fn = {"creative_director": _v_plan_draft, "shot_planner": _v_plan_draft, "plan_reviewer": _v_critique,
          "plan_completer": _v_completion,
          "continuity_reviewer": _v_critique, "prompt_specialist": _v_prompt, "visual_qc_reviewer": _v_visual,
          "repair_reviewer": _v_repair, "reference_analyst": _v_reference, "learning_reviewer": _v_learning}[role]
    return fn(studio, task, bundle, out)


def _item(bundle, iid):
    it = next((i for i in bundle["items"] if i["id"] == iid), None)
    return None if it is None else it["content"]


def _v_plan_draft(studio, task, bundle, out):
    from ..continuity.reasoning import check_plan
    from ..planning.validate import validate_bundle
    pdir, proj, _, ledger, manifest = project_files(studio, task["project"])
    p, report = [], {}
    try:
        plan = json.loads(out["plan_json"])
    except ValueError:
        return {"problems": ["plan_json is not valid JSON"]}
    si = script_integrity(plan, ledger)
    issues = validate_bundle(plan, ledger, manifest, _load(pdir / "claims" / "register.json") or {"claims": []},
                             pdir=pdir, knowledge=_load(pdir / "plan" / "knowledge-context.json"))
    from ..validation import blocking
    blockers = [f"{i.code} {i.ref}: {i.message}" for i in blocking(issues)]
    try:
        cont, _ = check_plan(plan, ledger)
        cont_block = [f"{d.code} {d.entity}" for d in cont if d.category in ("blocking", "requires_repair")]
    except Exception as e:  # noqa: BLE001 - a malformed plan is reported, not crashed on
        cont_block = [f"continuity reasoning could not run: {e}"]
    for la in out["line_allocation"]:
        if la["line_id"] not in {ln["line_id"] for ln in ledger["lines"]}:
            p.append(f"line_allocation names unknown line {la['line_id']}")
    p += si
    report = {"script_integrity": si, "validator_blockers": blockers, "continuity_blockers": cont_block,
              "eligible_for_adoption": not si and not blockers and not cont_block and not p,
              "proposal_sha256": _sha(plan)}
    report["problems"] = si + [x for x in p if x not in si]     # schema/script problems invalidate the result
    return report


def _v_critique(studio, task, bundle, out):
    plan = json.loads(_item(bundle, "D2") or "null")
    ledger = json.loads(_item(bundle, "D1"))
    ids = known_ids(plan, ledger)
    seen, problems, invalid = set(), [], []
    for f in out["findings"]:
        if f["id"] in seen:
            problems.append(f"duplicate finding id {f['id']}")
        seen.add(f["id"])
        bad = [x for x in ID_RE.findall(f["location"] + " " + f["evidence"]) if x not in ids]
        if bad:
            invalid.append({"finding": f["id"], "unknown_ids": bad})
    return {"problems": problems, "findings_with_invented_references": invalid,
            "note": "findings citing ids that do not exist are excluded from arbitration"}


def _quoted(text):
    return re.findall(r'"([^"\n]{2,})"', text or "")


def _always_lines(prompt):
    lines, on = [], False
    for ln in prompt.splitlines():
        if ln.strip() == "ALWAYS:":
            on = True
            continue
        if on and ln.startswith("- "):
            lines.append(ln)
    return lines


def _v_prompt(studio, task, bundle, out):
    original = _item(bundle, "PROMPT")
    cap = json.loads(_item(bundle, "CAP"))
    lines = json.loads(_item(bundle, "LINES"))
    rev = out.get("revised_prompt")
    if rev is None:
        return {"problems": [], "revision": None}
    p = []
    orig_quotes = _quoted(original)
    for ln in lines:
        said = ln.get("spoken") or ln["text"]
        # a line the plan splits across shots is quoted in parts; every part the compiled prompt had must survive
        parts = [q for q in orig_quotes if q != said and q in said]
        if quoted(said) not in rev and not (parts and all(quoted(q) in rev for q in parts)):
            p.append(f"revised prompt does not contain {ln['line_id']} verbatim")
    allowed = set(_quoted(original)) | {ln.get("spoken") or ln["text"] for ln in lines}
    new_quotes = [q for q in _quoted(rev) if q not in allowed]
    if new_quotes:
        p.append(f"revised prompt adds quoted text not in the original/script (possible new dialogue): {new_quotes[:3]}")
    if len(rev) > int(cap["max_prompt_chars"]):
        p.append(f"revised prompt is {len(rev)} chars > documented {cap['max_prompt_chars']} (never truncated)")
    if original.splitlines()[0] != rev.splitlines()[0]:
        p.append("the FORMAT line (model settings) was changed")
    missing_rules = [r for r in _always_lines(original) if r not in rev]
    if missing_rules:
        p.append(f"{len(missing_rules)} ALWAYS rule(s) removed or reworded (protected constraints)")
    diff = "\n".join(difflib.unified_diff(original.splitlines(), rev.splitlines(), "compiled", "revised", lineterm=""))
    return {"problems": p, "revision": {"chars": len(rev), "diff": diff[:20000]}}


def _v_visual(studio, task, bundle, out):
    imgs = {i["id"]: i for i in bundle["images"]}
    frames = {k: v for k, v in imgs.items() if v["category"] == "footage_frames"}
    p = []
    viewed = out["coverage"]["frames_viewed"]
    if [x for x in viewed if x not in imgs]:
        p.append(f"coverage lists frames that were not sent: {[x for x in viewed if x not in imgs]}")
    for k, f in enumerate(out["findings"]):
        if f["category"] not in POST_GENERATION_CATEGORIES:
            p.append(f"finding {k}: category {f['category']} is not a QC category")
        bad = [x for x in f["frame_ids"] if x not in imgs]
        if bad:
            p.append(f"finding {k}: invented evidence ids {bad}")
            continue
        ts = [frames[x]["t"] for x in f["frame_ids"] if x in frames and frames[x]["t"] is not None]
        for key in ("start", "end"):
            v = f[key]
            if v is not None and (not ts or v < min(ts) - 0.06 or v > max(ts) + 0.06):
                p.append(f"finding {k}: {key}={v} is not supported by the cited frames' timestamps {ts}")
        if f["verdict"] == "fail" and f["kind"] != "subjective_preference" and not f["severity"]:
            p.append(f"finding {k}: a fail needs a severity")
        if f["verdict"] == "fail" and not f["frame_ids"]:
            p.append(f"finding {k}: a fail must cite frames")
    return {"problems": p, "coverage": {"frames_sent": len(frames), "frames_cited_viewed": len(set(viewed)),
                                        "modality": "still images only"}}


def _v_repair(studio, task, bundle, out):
    lim = json.loads(_item(bundle, "LIMITS"))
    timings = json.loads(_item(bundle, "LINES"))["timings"] or []
    defects = json.loads(_item(bundle, "DEF"))
    p = []
    iv = out["interval"]
    if len(iv) != 2 or not 0 <= iv[0] < iv[1] <= lim["segment_duration"] + 0.05:
        p.append(f"interval {iv} is not inside the segment (0-{lim['segment_duration']})")
    else:
        a, b = iv
        for d in defects:
            if d["start_s"] is not None and (d["start_s"] < a - 0.05 or (d["end_s"] or d["start_s"]) > b + 0.05):
                p.append(f"interval does not contain defect {d['uid']} ({d['start_s']}-{d['end_s']})")
        for ln in timings:
            if ln.get("start") is not None and ln["start"] < b and ln["end"] > a and (ln["start"] < a - 0.05 or
                                                                                    ln["end"] > b + 0.05):
                p.append(f"interval splits spoken line {ln['line_id']}")
        if out["recommended_level"] in (4, 5):
            g = out["generate_seconds"]
            if g is None or not lim["min_seconds"] <= g <= lim["max_seconds"]:
                p.append(f"generate_seconds {g} outside provider limits {lim['min_seconds']}-{lim['max_seconds']}")
            elif g + 1e-6 < (b - a):
                p.append("generate_seconds shorter than the replacement (would require padding)")
    if any(d["verification"] != "confirmed" for d in defects) and out["recommended_level"] >= 4:
        p.append("generative repair recommended for an unconfirmed defect (Phase 9: verify first)")
    ctrl = lim["controller_plan"]
    return {"problems": p, "comparison": {"advice_level": out["recommended_level"], "planner_level": ctrl["level"],
                                          "agree_on_level": out["recommended_level"] == ctrl["level"],
                                          "advice_interval": iv, "planner_interval": ctrl.get("footage_replaced")}}


def _v_reference(studio, task, bundle, out):
    imgs = {i["id"] for i in bundle["images"]}
    ad_uid = task["subject_ref"].split(":", 1)[1]
    sha = task["subject_sha256"]
    transcript = ""
    row = studio.conn.execute("SELECT result_json FROM inspection_runs WHERE media_sha256=? AND analyzer='transcript' "
                              "AND status='completed' ORDER BY id DESC LIMIT 1", (sha,)).fetchone()
    if row:
        transcript = json.loads(row["result_json"]).get("text") or ""
    tw = normalize(transcript)
    grams = {" ".join(tw[i:i + 8]) for i in range(max(0, len(tw) - 7))}
    p = []
    for k, o in enumerate(out["observations"]):
        if [x for x in o["frame_ids"] if x not in imgs]:
            p.append(f"observation {k}: invented frame ids")
        ow = normalize(o["observation"])
        if any(" ".join(ow[i:i + 8]) in grams for i in range(max(0, len(ow) - 7))):
            p.append(f"observation {k}: reproduces 8+ consecutive words of the reference ad's speech (not stored)")
    from ..research.guards import performance_assertion
    for k, pr in enumerate(out["transferable_principles"]):
        if performance_assertion(pr["why_it_may_work"]):
            p.append(f"principle {k}: asserts commercial performance without evidence")
    return {"problems": p, "ad_uid": ad_uid}


def _v_completion(studio, task, bundle, out):
    from .plan_completion import PROTECTED
    allowed = json.loads(_item(bundle, "PROBLEMS"))["allowed_paths"]
    p = []
    for k, patch in enumerate(out["patches"]):
        try:
            json.loads(patch["value_json"])
        except ValueError:
            p.append(f"patch {k}: value_json is not valid JSON")
        if PROTECTED.search(patch["path"]):
            p.append(f"patch {k}: touches the locked script ({patch['path']})")
        elif not any(patch["path"] == a or patch["path"].startswith(a + ".") or patch["path"].startswith(a + "[")
                     for a in allowed):
            p.append(f"patch {k}: path {patch['path']} is not one of the problems to fix")
    return {"problems": p}


def _v_learning(studio, task, bundle, out):
    known = {r["uid"] for r in json.loads(_item(bundle, "LES"))}
    bad = [a["lesson_uid"] for a in out["assessments"] if a["lesson_uid"] not in known]
    return {"problems": [f"unknown lesson ids {bad}"] if bad else []}


# ============================================================ controller decisions and apply steps
def decide(studio, result_uid, decision, reason, *, item_ref=None, decided_by="claude-controller"):
    if not str(reason).strip():
        raise runner.ModelTaskError("NO_REASON", "a decision states its reason")
    with db.transaction(studio.conn):
        n = studio.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM model_decisions").fetchone()["n"]
        studio.conn.execute("INSERT INTO model_decisions(id, uid, created_at, result_uid, item_ref, decision, reason, "
                            "decided_by) VALUES (?,?,?,?,?,?,?,?)", (n, f"MD-{n:06d}", studio.now_iso(), result_uid,
                                                                     item_ref, decision, reason, decided_by))
    return f"MD-{n:06d}"


def _valid(studio, result_uid, role):
    r = runner.get_result(studio, result_uid)
    t = runner.get_task(studio, r["task_uid"])
    if t["role"] != role and not (role == "plan" and t["role"] in ("creative_director", "shot_planner")):
        raise runner.ModelTaskError("WRONG_ROLE", f"{result_uid} is a {t['role']} result")
    if not r["schema_valid"]:
        raise runner.ModelTaskError("INVALID_RESULT", f"{result_uid} failed validation: {r['validation']['problems']}")
    return r, t


def adopt_plan_proposal(studio, result_uid, *, decided_by="claude-controller", reason):
    """Write an eligible proposal as the new authoritative plan version (previous file kept in plan/history/).
    The plan approval binds the plan hash, so any earlier owner approval becomes stale automatically; independent
    reviews must run again on the new version."""
    from ..planning.state import record_plan_version
    r, t = _valid(studio, result_uid, "plan")
    if not r["validation"].get("eligible_for_adoption"):
        raise runner.ModelTaskError("NOT_ELIGIBLE", "the proposal does not pass deterministic validation: "
                                    + "; ".join(r["validation"].get("validator_blockers", []) +
                                                r["validation"].get("continuity_blockers", []))[:600])
    pdir = Path(studio.root) / "projects" / t["project"] / "plan"
    cur = pdir / "shot-plan.json"
    if cur.is_file():
        hist = pdir / "history"
        hist.mkdir(exist_ok=True)
        k = len(list(hist.glob("shot-plan-*.json"))) + 1
        (hist / f"shot-plan-{k:03d}.json").write_bytes(cur.read_bytes())
    plan = json.loads(r["output"]["plan_json"])
    cur.write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf-8")
    v = record_plan_version(studio, t["project"], note=f"adopted {result_uid} ({r['provider']}:{r['model']}): {reason}",
                            authored_by=f"{r['source']}:{r['provider']}:{r['model']}", synthetic=bool(t["synthetic"]))
    decide(studio, result_uid, "accepted", reason, decided_by=decided_by)
    return {"plan_version": v, "next": ["studio plan render", "studio plan compile", "independent reviews (B-G) and "
                                        "continuity review of the NEW version", "owner plan approval"]}


def accept_prompt_revision(studio, result_uid, project, index, *, decided_by="claude-controller", reason):
    from ..revana.request import build_video_request
    r, t = _valid(studio, result_uid, "prompt_specialist")
    rev = r["output"].get("revised_prompt")
    if not rev:
        raise runner.ModelTaskError("NO_REVISION", "the result has no revised prompt")
    pdir = Path(studio.root) / "projects" / project / "plan" / "briefs"
    brief = _load(pdir / f"SEG{index:02d}.continuity.json")
    base = build_video_request(studio.root, project, index, brief_sha256=brief["brief_sha256"], use_override=False)
    from .bundle import sha_text
    rec = {"brief_sha256": brief["brief_sha256"], "original_sha256": base["prompt_sha256"], "prompt": rev,
           "prompt_sha256": sha_text(rev), "result_uid": result_uid, "accepted_by": decided_by, "reason": reason,
           "diff": r["validation"].get("revision", {}).get("diff")}
    f = pdir / f"SEG{index:02d}.prompt-override.json"
    if f.is_file():
        old = pdir / f"SEG{index:02d}.prompt-override-{_load(f)['prompt_sha256'][:12]}.json"
        if not old.exists():
            old.write_bytes(f.read_bytes())
    f.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    after = build_video_request(studio.root, project, index, brief_sha256=brief["brief_sha256"])
    if after["conflicts"] or after["prompt_sha256"] != rec["prompt_sha256"]:
        f.unlink()
        raise runner.ModelTaskError("REVISION_REJECTED_BY_COMPILER", f"the request builder refused it: {after['conflicts']}")
    decide(studio, result_uid, "accepted", reason, decided_by=decided_by)
    return {"override": str(f.relative_to(studio.root)), "prompt_sha256": rec["prompt_sha256"]}


def apply_visual_findings(studio, result_uid, *, manifest_ref, decided_by="claude-controller"):
    """Record the model's findings as Phase 9 AI review records (+ suspected defects). Never a human verdict."""
    from ..inspection.review import record_review
    r, t = _valid(studio, result_uid, "visual_qc_reviewer")
    _, project, idx, v = t["subject_ref"].split(":")
    idx, v = int(idx), int(v.lstrip("v"))
    viewed = r["output"]["coverage"]["frames_viewed"]
    made = []
    plan_text = _bundle_plan_text(studio, t)
    tol = qc_tolerances(studio)
    for f in r["output"]["findings"]:
        if f["verdict"] == "fail" and approximate_timing_finding(f, plan_text, tol):
            f["verdict"] = "uncertain"
            f["kind"] = "visual_hypothesis"
            f["description"] = (f"[approximate target: '{tol['matched']}' in the plan; within the "
                                f"{tol['timing_tolerance_seconds']} s tolerance this is not a defect; a person decides] "
                                + f["description"])
    by_cat = {}
    for f in r["output"]["findings"]:
        by_cat.setdefault(f["category"], []).append(f)
    for cat, fs in by_cat.items():
        fails = [f for f in fs if f["verdict"] == "fail" and f["kind"] != "subjective_preference"]
        verdict = "fail" if fails else ("pass" if all(f["verdict"] == "pass" for f in fs) else
                                        "requires_human" if any(f["verdict"] == "requires_human" for f in fs) else "uncertain")
        frame_ids = sorted({x for f in fs for x in f["frame_ids"] if x.startswith("F")} | {x for x in viewed
                                                                                          if x.startswith("F")})
        rec = record_review(studio, project, idx, v, reviewer=f"{r['provider']}:{r['model']} ({r['source']}, frames only)",
                            reviewer_kind="ai", category=cat, verdict=verdict, method="sampled_frame_inspection",
                            notes="; ".join(f"[{f['kind']}] {f['description']}" for f in fs)[:2000],
                            manifest=manifest_ref, frame_ids=frame_ids,
                            findings=[{"description": f["description"], "severity": f["severity"] or "minor",
                                       "start": f["start"], "end": f["end"], "frame_ids": f["frame_ids"],
                                       "expected": f["expected"], "observed": f["observed"],
                                       "confidence": f["confidence"], "check": f"model_{cat}"} for f in fails],
                            synthetic=bool(t["synthetic"]))
        made.append(rec)
    decide(studio, result_uid, "accepted", f"recorded as {len(made)} AI review record(s); not human verdicts",
           decided_by=decided_by)
    return made


def apply_reference_observations(studio, result_uid, *, decided_by="claude-controller"):
    from ..research.store import OBS_METHOD, ResearchStore
    r, t = _valid(studio, result_uid, "reference_analyst")
    ad_uid = t["subject_ref"].split(":", 1)[1]
    store = ResearchStore(studio)
    ad = store.get("ad_records", ad_uid)
    if OBS_METHOD[ad["inspection_level"]] not in ("sampled_frame", "full_frame"):
        decide(studio, result_uid, "deferred", "the ad is not at sampled_frames level; observations kept in the model "
               "result only (a person confirms frame review first)", decided_by=decided_by)
        return []
    made = []
    for o in r["output"]["observations"]:
        made.append(store.add_observation(ad_uid=ad_uid, framework_section=o["section"],
                                          aspect=f"{o['aspect']} ({r['provider']}:{r['model']})",
                                          observation=o["observation"], inspection_method="sampled_frame",
                                          start_tc=o["start_tc"], end_tc=o["end_tc"])["uid"])
    decide(studio, result_uid, "accepted", f"{len(made)} observations added", decided_by=decided_by)
    return made


def qc_tolerances(studio):
    """config/qc_tolerances.json of this studio (falls back to the main project's copy, then to built-in defaults)."""
    from .. import DEFAULT_ROOT
    for p in (Path(studio.root) / "config" / "qc_tolerances.json", Path(DEFAULT_ROOT) / "config" / "qc_tolerances.json"):
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
    return {"approximate_markers": ["about", "around", "approximately", "roughly", "~"], "timing_tolerance_seconds": 0.75,
            "timing_categories": ["shot_pacing", "physical_realism", "chronology"]}


def _bundle_plan_text(studio, task):
    try:
        content = _item(runner.load_bundle(studio, task), "PLAN")
    except (OSError, ValueError, KeyError):
        return ""
    return json.dumps(content, ensure_ascii=False).lower() if content is not None else ""


_NUM = r"(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds?)\b"


def approximate_timing_finding(f, plan_text, tol):
    """True when a timing 'fail' is measured against a target the PLAN itself calls approximate ("about 3 s") and the
    stated deviation is within the tolerance (or the model gave no measurable deviation). Such a finding becomes an
    uncertain note for a person, never a defect or a repair trigger. Everything else stays as the model said."""
    if f["category"] not in tol["timing_categories"]:
        return False
    text = " ".join([f.get("description") or "", f.get("expected") or "", f.get("observed") or ""]).lower()
    if not re.search(r"\b(after|before|late|later|early|earlier|target|timing|slightly|instead of)\b", text):
        return False
    pats = {m: r"(?:^|[^a-z])" + re.escape(m) + r"\s*" + _NUM for m in tol["approximate_markers"]}
    targets = [float(x) for pat in pats.values() for x in re.findall(pat, plan_text)]
    if not targets:
        return False
    nums = [float(x) for x in re.findall(_NUM, text)]
    near = [n for n in nums if any(abs(n - tg) < 1e-9 for tg in targets)]
    if nums and not near:
        return False                       # about a timing the plan did not call approximate
    obs = [n for n in nums if n not in near]
    if obs and min(abs(o - near[0]) for o in obs) > float(tol["timing_tolerance_seconds"]):
        return False                       # outside the tolerance: still a real timing failure
    tol["matched"] = next(m for m, pat in pats.items() if re.search(pat, plan_text))
    return True


__all__ = ["qc_tolerances", "approximate_timing_finding", "build_plan_task", "build_prompt_task", "build_visual_qc_task", "build_repair_task", "build_reference_task",
           "build_learning_task", "validate_role", "script_integrity", "decide", "adopt_plan_proposal",
           "accept_prompt_revision", "apply_visual_findings", "apply_reference_observations", "select_frames"]
