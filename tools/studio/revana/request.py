"""Build ONE Seedance 2.5 request for a segment from its continuity-aware brief (pure, no network: the dry run).

Standard strategy (OD-001/002/009/010): Seedance 2.5, 480p, 9:16, one request per regular segment, natural final
duration (whole seconds, rounded UP so no scripted content is cut), audio on. Never: silent model substitution, resolution upgrade, padding, script edits, truncation.
A plan segment longer than the documented 30 s maximum is a conflict (restructure the plan; never speed up or cut).
"""

import json
import math
from pathlib import Path

from . import modes, registry
from .prompt import compile_prompt, quoted

RESOLUTION = {"480p": "480p", "720p": "720p", "1080p": "1080p", "4k": "4k"}


def _load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def build_video_request(root, project, index, *, brief_sha256=None, model=None, reg=None,
                        category="initial_segment", repair_scope=None, use_override=True):
    """`model` None = the project's own model (settings.video_model)."""
    pdir = Path(root) / "projects" / project
    conflicts, notes = [], []
    proj = _load(pdir / "project.json")
    preferred = proj.get("settings", {}).get("video_model", registry.PREFERRED_VIDEO_MODEL)
    model = model or preferred
    reg = reg or registry.load(root)
    plan = _load(pdir / "plan" / "shot-plan.json")
    bf = pdir / "plan" / "briefs" / f"SEG{index:02d}.continuity.json"
    if not bf.is_file():
        return {"conflicts": ["no continuity brief compiled for this segment"], "model": model}
    brief = _load(bf)
    if brief_sha256 and brief.get("brief_sha256") != brief_sha256:
        conflicts.append("the brief on disk is not the one named by the request (stale or different brief)")
    m = registry.model(reg, model)
    if not m.get("authorized_for_production"):
        conflicts.append(f"{model} is not authorized for production (OD-010: model changes need the owner)")
    if model != preferred:
        conflicts.append(f"requested model {model} differs from the project's model {preferred}; no silent substitution")
    st = proj.get("settings", {})
    resolution = RESOLUTION.get(str(st.get("resolution", "480p")).lower())
    aspect = st.get("aspect_ratio", "9:16")
    if resolution is None:
        conflicts.append(f"project resolution {st.get('resolution')!r} has no provider equivalent")
    if category not in ("initial_segment", "full_regeneration", "shot_repair", "partial_repair"):
        conflicts.append(f"unknown task category {category}")
    repair = category in ("shot_repair", "partial_repair")
    rs = repair_scope or {}
    if repair:
        for k in ("plan_uid", "interval", "generate_seconds", "shot_ids", "start_state", "end_state"):
            if not rs.get(k):
                conflicts.append(f"a repair request must name its '{k}' (from a stored repair plan, "
                                 "studio.inspection.repair)")
        if conflicts:
            return {"conflicts": conflicts, "model": model, "category": category, "repair_scope": rs}
    seg = next(g for g in plan["segments"] if g["index"] == index)
    dfield = m["fields"]["duration"]
    if repair:
        duration = int(rs.get("generate_seconds") or 0)
        if not dfield["min"] <= duration <= dfield["max"]:
            conflicts.append(f"repair generation of {duration}s is outside the documented {dfield['min']}-"
                             f"{dfield['max']}s; the planner must widen the interval or generate longer and trim")
        a, b = (rs.get("interval") or [0, 0])
        notes.append(f"targeted repair of {a:.2f}-{b:.2f}s; generating {duration}s"
                     + (f" and trimming to {b - a:.2f}s" if duration > (b - a) + 0.05 else ""))
    elif seg.get("duration_mode") == "auto":
        duration = dfield["auto"]
        notes.append("automatic duration: the cost is reserved at the documented maximum")
    else:
        planned = float(seg["planned_seconds"])
        duration = math.ceil(planned - 1e-9)
        if duration > dfield["max"]:
            conflicts.append(f"segment is {planned}s but {model} generates at most {dfield['max']}s; restructure the "
                             "plan (approved fallback split or shorter shots). Never cut or speed up dialogue")
        if duration < dfield["min"]:
            conflicts.append(f"segment is {planned}s; the documented minimum is {dfield['min']}s. Extending would be "
                             "padding: needs an owner decision")
        if duration != planned:
            notes.append(f"{planned}s rounded up to {duration}s (the API takes whole seconds; nothing is cut)")
    refsel = brief["references"]
    if repair:
        on_screen = {c["character_id"] for s in plan.get("shots", []) if s.get("shot_id") in set(rs.get("shot_ids") or [])
                     for c in s.get("characters", [])}
        places = {s.get("location_id") for s in plan.get("shots", []) if s.get("shot_id") in set(rs.get("shot_ids") or [])}
        brief, selection = _repair_brief(brief, rs, on_screen=on_screen, places=places - {None} or None)
        if not brief["phase6"]["essential"].get("shot_sequence"):
            conflicts.append("the repair prompt would contain no shots: the model would improvise (never sent)")
        mode_plan = modes.choose(selection, closing_frame=_frame_ref(rs.get("end_frame"), "repair end state")
                                 if not any(r.get("role") in ("identity", "product") and r["essential"]
                                            for r in selection) else None)
    else:
        mode_plan = modes.choose(refsel["selected"])
    conflicts += mode_plan["conflicts"]
    conflicts += [c for c in refsel.get("conflicts", []) if c not in conflicts and not repair]
    if repair and rs.get("edit_clip"):
        return _edit_request(reg, model, brief, rs, mode_plan, resolution=resolution, conflicts=conflicts,
                             notes=notes, category=category, seg=seg)
    fmt = {"aspect_ratio": aspect, "resolution": resolution, "duration": duration if duration > 0 else "auto"}
    pron = _pronunciation(root, proj, brief)
    pr = compile_prompt(brief, mode_plan, fmt=fmt, pronounce=pron["pronounce"], voice_directives=pron["directives"])
    if pron["renderings"]:
        notes.append(f"pronunciation guide applied to {len(pron['renderings'])} line(s) in the prompt only (OD-014); "
                     "the script ledger keeps the original spelling")
    if repair:
        pr = _with_repair_block(pr, rs, brief)
    elif use_override:
        pr, note = _prompt_override(pdir, index, brief, pr)
        if note:
            notes.append(note)
    if pr["missing_lines"]:
        conflicts.append(f"exact dialogue missing from the prompt: {pr['missing_lines']}")
    if pron["unresolved_numbers"]:
        notes.append(f"digits remain in spoken lines after the guide's number rules: {pron['unresolved_numbers']}")
    inp = {"prompt": pr["prompt"], "resolution": resolution, "aspect_ratio": aspect, "duration": duration,
           "generate_audio": True}
    for s in mode_plan["slots"]:
        if s["field"].endswith("_urls"):
            inp.setdefault(s["field"], []).append(f"local:{s['ref']}")
        else:
            inp[s["field"]] = f"local:{s['ref']}"
    set_reference_task_type(inp, reg["models"][model]["fields"])
    conflicts += registry.validate_video_input(reg, model, inp)
    video_secs = sum((s["of"].get("seconds") or 0) for s in mode_plan["slots"] if s["field"] == "reference_video_urls")
    est, why = registry.estimate_video_credits(reg, model, resolution=resolution, duration=duration,
                                               ref_video_seconds=video_secs, first_frame=bool(inp.get("first_frame_url")))
    if est is None:
        conflicts.append(f"cost cannot be established: {why}")
    return {"model": model, "category": category, "repair_scope": repair_scope or {}, "mode": mode_plan["mode"],
            "mode_reason": mode_plan["why"], "alternatives": mode_plan.get("alternatives", []),
            "body": {"model": model, "input": inp}, "slots": [{k: v for k, v in s.items() if k != "of"} | {
                "type": s["of"]["type"], "media": s["of"]["media"], "seconds": s["of"].get("seconds"),
                "interval": s["of"].get("interval"), "source": s["of"]["source"]} for s in mode_plan["slots"]],
            "prompt_sha256": pr["sha256"], "prompt_chars": pr["chars"], "estimate": est, "conflicts": conflicts,
            "notes": notes, "brief_sha256": brief.get("brief_sha256"), "plan_sha256": brief["sources"]["plan_sha256"],
            "segment_id": seg["segment_id"], "pronunciation": {k: v for k, v in pron.items() if k != "pronounce"}}


def _pronunciation(root, proj, brief):
    """OD-014: Everwell prompts get the guide's voice directives; the in-line respelling of dialogue applies only when
    the owner approved the script-integrity amendment. Every rendering is recorded with the request."""
    from .. import pronunciation as P
    out = {"pronounce": None, "directives": [], "renderings": {}, "guide_version": None, "unresolved_numbers": []}
    if (proj.get("brand") or "").lower() != "everwell" or not P.directives_enabled(root):
        return out
    g = P.load_guide(root)
    if not g:
        return out
    out["directives"] = list(g.get("voice_directives", []))
    out["guide_version"] = g.get("guide_version")
    if P.respelling_enabled(root):
        cache = {}

        def pronounce(text):
            if text not in cache:
                cache[text] = P.render(text, g)
            return cache[text]
        out["pronounce"] = pronounce
        for x in brief["phase6"]["essential"].get("exact_dialogue", []):
            rr = pronounce(x["text"])
            if rr["substitutions"]:
                out["renderings"][x["line_id"]] = rr
            import re as _re
            if _re.search(r"\d", rr["rendered"]):
                out["unresolved_numbers"].append(x["line_id"])
    return out


def _prompt_override(pdir, index, brief, pr):
    """Phase 10: a prompt revision accepted by the controller replaces the compiled prompt ONLY while it is bound to
    the same brief and the same compiled original; it must still contain every exact line (checked again below)."""
    import hashlib
    f = pdir / "plan" / "briefs" / f"SEG{index:02d}.prompt-override.json"
    if not f.is_file():
        return pr, None
    o = _load(f)
    if o.get("brief_sha256") != brief.get("brief_sha256") or o.get("original_sha256") != pr["sha256"]:
        return pr, "a stored prompt revision is stale (brief or compiled prompt changed) and was ignored"
    lines = brief["phase6"]["essential"].get("exact_dialogue", [])
    exp = pr.get("expected_quotes") or {}
    missing = [x["line_id"] for x in lines if quoted(exp.get(x.get("key", x["line_id"]), x["text"])) not in o["prompt"]]
    sha = hashlib.sha256(o["prompt"].encode()).hexdigest()
    return ({"prompt": o["prompt"], "chars": len(o["prompt"]), "sha256": sha, "missing_lines": missing,
             "expected_quotes": exp},
            f"using the accepted prompt revision {sha[:12]} (from {o.get('result_uid')}; original {pr['sha256'][:12]})")


def _edit_request(reg, model, brief, rs, mode_plan, *, resolution, conflicts, notes, category, seg):
    """Edit mode (owner FB-000098): the defective shot itself, cut from the take (padded to the documented 4 s minimum),
    goes to Seedance as the reference video with omni_reference_task_type 'edit' and a short instruction naming only
    what changes; registered reference IMAGES of the repaired shots (e.g. the black garlic) ride along. The result is
    as long as the clip and only the shot's own interval is spliced back."""
    import hashlib
    clip_secs = float(rs["edit_clip_seconds"])
    instr = (rs.get("edit_instruction") or "").strip()
    if not instr:
        conflicts.append("edit mode needs an edit instruction (what changes, what stays)")
    if not 4.0 - 1e-3 <= clip_secs <= 30.0:
        conflicts.append(f"edit clip is {clip_secs:.2f}s; edit mode needs a 4-30 s reference video")
    # product/identity/shot images only: the clip itself shows the place, and an environment frame (a lettered tile)
    # could leak into the edited shot
    imgs = [s for s in mode_plan["slots"] if s["field"] == "reference_image_urls" and s["of"].get("source") == "asset"
            and s["of"].get("role") not in ("environment", "seen_place")]
    clip = {"ref": rs["edit_clip"], "field": "reference_video_urls", "index": 0, "of": {
        "type": "repair_clip", "media": "video", "seconds": clip_secs, "interval": rs.get("edit_clip_interval"),
        "source": "frame extracted from the registered footage being repaired", "role": "edit_source"}}
    slots = [clip] + imgs
    with_audio = bool(rs.get("edit_generate_audio"))
    if with_audio and rs.get("edit_reference_audio"):
        slots.append({"ref": rs["edit_reference_audio"], "field": "reference_audio_urls", "index": 0, "of": {
            "type": "voice_reference", "media": "audio", "seconds": None, "interval": None,
            "source": "approved footage's own sound (the voice to keep)", "role": "voice"}})
    names = ", ".join(f"image {i + 1} = {s['ref']}" for i, s in enumerate(imgs))
    # the style comes from the clip itself (a hard-coded style once made photoreal edits painterly, Reunion SEG01)
    prompt = (f"Edit the reference video. {instr} Keep everything the instruction does not change exactly as in the "
              "reference video: the same framing, camera, characters, colours and visual style. No text, "
              "no new objects." + (f" Reference images: {names}." if names else ""))
    inp = {"prompt": prompt, "resolution": resolution, "aspect_ratio": "adaptive", "duration": -1,
           "generate_audio": with_audio, "omni_reference_task_type": "edit",
           "reference_video_urls": [f"local:{rs['edit_clip']}"]}
    if imgs:
        inp["reference_image_urls"] = [f"local:{s['ref']}" for s in imgs]
    if with_audio and rs.get("edit_reference_audio"):
        inp["reference_audio_urls"] = [f"local:{rs['edit_reference_audio']}"]
    conflicts += registry.validate_video_input(reg, model, inp)
    # duration -1 bills the generated duration; an edit returns the clip's length
    est, why = registry.estimate_video_credits(reg, model, resolution=resolution, duration=math.ceil(clip_secs - 1e-6),
                                               ref_video_seconds=clip_secs)
    if est is None:
        conflicts.append(f"cost cannot be established: {why}")
    notes.append(f"edit mode: {clip_secs:.2f}s clip of the take as the reference video; only "
                 f"{rs['interval'][0]:.2f}-{rs['interval'][1]:.2f}s is spliced back")
    sha = hashlib.sha256(prompt.encode()).hexdigest()
    return {"model": model, "category": category, "repair_scope": rs, "mode": "edit",
            "mode_reason": "owner FB-000098: fix the defective part by editing it", "alternatives": [],
            "body": {"model": model, "input": inp}, "slots": [{k: v for k, v in s.items() if k != "of"} | {
                "type": s["of"]["type"], "media": s["of"]["media"], "seconds": s["of"].get("seconds"),
                "interval": s["of"].get("interval"), "source": s["of"]["source"]} for s in slots],
            "prompt_sha256": sha, "prompt_chars": len(prompt), "estimate": est, "conflicts": conflicts,
            "notes": notes, "brief_sha256": brief.get("brief_sha256"), "plan_sha256": brief["sources"]["plan_sha256"],
            "segment_id": seg["segment_id"], "pronunciation": {}}


def _frame_ref(ref, why, role="exact_opening"):
    return {"ref": ref, "media": "image", "type": "footage_frame", "for": why, "role": role, "essential": True,
            "seconds": None, "interval": None, "source": "frame extracted from the registered footage being repaired"}


def _repair_brief(brief, rs, on_screen=None, places=None):
    """Narrow the continuity brief to the repaired shots/lines; boundary frames carry the actual states.
    on_screen: the characters the plan puts in the repaired shots. A character who is not on screen in them gets no
    identity image or character entry (Robert SEG05 RP-000108: Robert's image went with an S021/S023 repair in which he
    is deliberately off-screen - review v134). None keeps every character (no plan information).
    places: the locations of the repaired shots; a SETTING block for a place none of them uses stays out (Robert SEG25
    v9: the kept bed shot's bedroom description turned the re-taken S106B front-hall shot into a bedroom)."""
    import copy
    b = copy.deepcopy(brief)
    e = b["phase6"]["essential"]
    sup = b["phase6"].get("supporting") or {}
    if places and sup.get("environments"):
        sup["environments"] = [env for env in sup["environments"] if env.get("id") in places]
    for ins in (b.get("instructions"), e.get("instructions")):
        if places and isinstance(ins, dict) and isinstance(ins.get("environment"), dict):
            ins["environment"] = {k: v for k, v in ins["environment"].items() if k in places}
    shots = set(rs.get("shot_ids") or [])
    lines = set(rs.get("line_ids") or [])
    # A shot whose scripted lines all lie OUTSIDE the repaired interval is context, not content (the planned shot windows
    # can overlap the real cut). Including it puts its line cues in the prompt and the model speaks them again (Robert
    # SEG01 v8 repeated 'Lux.'), so such shots are dropped; shots with no lines at all stay.
    # pre-recorded narration: nobody speaks in the footage, so lines never decide which shots are content (eli5 SEG01
    # RP-000345 went out with an empty shot list and came back off-plan)
    # edit mode returns no sound (the take keeps its own), so lines never decide there either (Reunion SEG11 RP-000503)
    # a picture-only remake keeps the take's own sound as well: a shot under voice-over must not vanish from its prompt
    prerec = bool(e.get("narration_prerecorded")) or bool(rs.get("picture_only")) or bool((rs.get("edit_instruction") or "").strip())
    e["shot_sequence"] = [x for x in e.get("shot_sequence", []) if x["shot"] in shots
                          and (prerec or not x.get("lines") or any(lid.split("#")[0] in lines for lid in x["lines"]))]
    for x in e["shot_sequence"]:
        x["lines"] = [lid for lid in x.get("lines", []) if lid.split("#")[0] in lines]
    # a line split across shots keeps only the parts of the repaired shots (eli5 SEG02 RP-000351: S020 holds L008#3;
    # parts #1/#2 belong to the kept S018 and were reported missing from the prompt)
    keys = {lid for x in e["shot_sequence"] for lid in x["lines"]}
    e["exact_dialogue"] = [x for x in e.get("exact_dialogue", []) if x["line_id"] in lines
                           and (x["line_id"] in keys or x.get("key", x["line_id"]) in keys or not keys)]
    b["required_next_opening"] = {"text": rs.get("start_state")}
    # a replacement that starts at 0 s opens the segment: what precedes it is the PREVIOUS segment's accepted ending,
    # so its ending frame and recorded ending stay (Robert SEG03 RP-000041 went out without them - review v65)
    opens_segment = float((rs.get("interval") or [1])[0]) <= 1e-3
    prev_end = [r for r in brief["references"]["selected"] if r.get("type") == "ending_frame"] if opens_segment else []
    if not opens_segment:
        b["previous_actual_ending"] = None
    # an off-screen speaker keeps a character entry (it carries the voice description) but no identity image
    if on_screen is not None:
        talking = {x.get("speaker") for x in e.get("exact_dialogue", [])}
        keep = on_screen | talking
        # dropped characters keep their display name, so conditional rules read "Robert", not "CHAR_ROBERT" (review v136)
        e["off_screen_characters"] = [{"id": c.get("id"), "name": c.get("name")} for c in e.get("characters", [])
                                      if c.get("id") not in keep and c.get("name")]
        e["characters"] = [c for c in e.get("characters", []) if c.get("id") in keep]
    # an identity image used only by shots outside the repair stays out (Robert SEG25: the Week 4 face of the kept bed
    # shot would have become "Robert" in the re-taken Week 6 stairs)
    mandatory = [r for r in brief["references"]["selected"] if r["essential"] and r.get("role") in ("identity", "product")
                 and (on_screen is None or r.get("role") != "identity" or r.get("for") in on_screen)
                 and (r.get("role") != "identity" or not r.get("shots") or any(sid in r["shots"] for sid in shots))]
    mandatory += prev_end
    # voice samples of the characters who speak in the repaired lines stay attached, so a repair keeps their voices
    speakers = {x.get("speaker") for x in e.get("exact_dialogue", [])}
    voices = [r for r in brief["references"]["selected"] if r.get("role") == "voice" and r.get("for") in speakers]
    # environment frames stay too: a repaired shot must match the same place as the footage around it (owner FB-000014)
    # a 'seen place' image belongs to one shot ("S019 only (LOC_BAR)"): attach it only when that shot is repaired
    # (review v93: an exterior-only S020B repair carried the booth images)
    envs = [r for r in brief["references"]["selected"] if (
        r.get("role") == "environment" and (r.get("shots") is None or any(sid in r["shots"] for sid in shots))) or (
        r.get("role") == "seen_place" and any(str(r.get("for", "")).startswith(f"{sid} ") for sid in shots)) or (
        r.get("role") == "shot_reference" and any(sid in (r.get("shots") or []) for sid in shots))]
    mandatory += voices + envs
    if mandatory:   # identity/product refs cannot be combined with a frame lock: boundary frames become guidance images
        # a boundary on a hard cut shows the shot across the cut: state guidance only, never a framing to continue
        sel = mandatory + [_frame_ref(r, "the same place as already filmed elsewhere in this take (copy only the place "
                                         "and light; the people's poses and actions in it never apply)", "environment")
                           for r in rs.get("context_frames") or []] + [_frame_ref(rs.get("start_frame"), "repair start state",
                                      "cut_away_from" if rs.get("start_on_cut") else "state_continuity"),
                           _frame_ref(rs.get("end_frame"), "repair end state",
                                      "cut_to_next" if rs.get("end_on_cut") else "state_continuity")]
    else:
        sel = [_frame_ref(rs.get("start_frame"), "repair start state")]
    return b, [r for r in sel if r.get("ref")]


def _with_repair_block(pr, rs, brief):
    import hashlib
    a, b = rs["interval"]
    lines = brief["phase6"]["essential"].get("exact_dialogue", [])
    # when the replacement runs to the end of the take nothing follows it: state the generated length only, so the
    # model is not told two different durations (review CR29-03)
    to_end = not rs.get("end_frame")   # an end frame exists only when original footage follows the replacement
    span = (f"everything from {a:.2f} s to the end of an existing take (about {rs.get('generate_seconds')} s of new "
            "footage, nothing follows it)" if to_end else
            f"{a:.2f}-{b:.2f} s of an existing take (about {rs.get('generate_seconds')} s of new footage; any surplus "
            "is trimmed from the silent end, so keep every word inside it)")
    jump = bool(rs.get("start_time_jump"))
    same = ("Same characters, lens look and animation style as the surrounding footage; wardrobe, setting and light "
            "follow the shot list above (a later time: nothing from before the cut carries over)" if jump else
            "Same characters, wardrobe, setting, lighting, lens look and animation style as the surrounding footage")
    block = (f"\nREPAIR: this is a replacement for {span}; it will be cut into the "
             f"original footage. Begin exactly in this state: {rs['start_state']}. End exactly in this state: "
             f"{rs['end_state']}. {same}; camera angles follow the shot list above. " + ("Speak ONLY the lines listed above, exactly as written." if lines else
                                         "Nobody speaks in this replacement."))
    base = pr["prompt"]
    # the segment's own 'at the start' lines describe the segment's opening, i.e. the time before the cut (Robert SEG25
    # review v385); a replacement that starts later has its own start state (Robert SEG25 S106B: 'the same story day
    # (day 36)' of the bed shot went into a Week 6, day 52 shot)
    if jump or float(a) > 1e-3:
        base = "\n".join(x for x in base.split("\n") if not x.lstrip().startswith("- at the start:"))
    prompt = base + block
    exp = pr.get("expected_quotes") or {}
    missing = [x["line_id"] for x in lines if quoted(exp.get(x.get("key", x["line_id"]), x["text"])) not in prompt]
    return {"prompt": prompt, "chars": len(prompt), "sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "missing_lines": missing, "expected_quotes": exp}


__all__ = ["build_video_request"]


def set_reference_task_type(inp, fields):
    """A reference VIDEO is guidance only: the documented "reference" task type neither edits nor extends it. The
    provider default "auto" is undocumented and could continue or re-edit the previous segment (plan review v183 E).
    Image/audio-only requests are left as they were."""
    if inp.get("reference_video_urls") and "omni_reference_task_type" in fields:
        inp["omni_reference_task_type"] = "reference"
    return inp
