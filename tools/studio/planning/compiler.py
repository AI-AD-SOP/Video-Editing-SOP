"""Provider-independent segment context compiler (layer 3 source).

compile_segment() extracts everything one ~30 s segment needs from the master plan and separates:
  essential   — must reach the generator (exact lines, identities + refs, wardrobe, start/end state, critical
                instructions, prohibited changes, product requirements, style rules, QC criteria)
  supporting  — helpful descriptive context (environment detail, research notes, neighbouring segments)
A provider profile (simulated now; verified in Phase 8) may set max_prompt_chars, max_reference_assets,
max_segment_seconds. If ESSENTIAL content exceeds a limit the brief is marked BLOCKED with a conflict. It is never
truncated. Real Revana parameter names and limits are NOT assumed here.
"""

import json
from pathlib import Path

from .state import plan_fingerprint

UNVERIFIED_PROFILE = {"name": "unverified", "max_prompt_chars": None, "max_reference_assets": None,
                      "max_segment_seconds": None, "verified": False}


def _lkey(line):
    """A line's key in a brief: its id, or 'id#part' for a numbered part of a split line (OD-046)."""
    return f"{line['line_id']}#{line['part']}" if isinstance(line.get("part"), int) else line["line_id"]


def _camera_text(cam):
    """Compact camera line: size, angle, height (only if it adds something), movement; the start -> end composition
    only when the frame actually changes (a static shot repeating 'X -> X' is noise for the generator)."""
    mv = cam["movement"]
    parts = [cam["shot_size"], cam["angle"]]
    if cam.get("height") and str(cam["height"]).lower() not in str(cam["angle"]).lower():
        parts.append(cam["height"])
    move = mv["type"]
    if mv.get("start_composition") and mv["start_composition"] != mv.get("end_composition"):
        move += f" ({mv['start_composition']} → {mv['end_composition']})"
    parts.append(move)
    return ", ".join(p for p in parts if p)


def _wardrobe_now(shots, wardrobe):
    """What each character wears in this segment. One outfit: its description. Several (a segment that spans a scene
    change, e.g. Robert SEG16's exam-room insert then the garage): each outfit with the shots it belongs to, so the
    generator never carries one day's clothes into another day's shots."""
    per = {}
    for s in shots:
        for c in s["characters"]:
            w = c.get("wardrobe_state_id")
            if w in wardrobe:
                per.setdefault(c["character_id"], {}).setdefault(w, []).append(s["shot_id"])
    out = {}
    for cid, ws in per.items():
        if len(ws) == 1:
            out[cid] = wardrobe[next(iter(ws))]["description"]
        else:
            out[cid] = "; ".join(f"in {', '.join(sids)}: {wardrobe[w]['description']}" for w, sids in ws.items())
    return out


def compile_segment(plan, ledger, segment_id, *, knowledge_items=(), profile=UNVERIFIED_PROFILE):
    seg = next((g for g in plan["segments"] if g["segment_id"] == segment_id), None)
    if seg is None:
        raise KeyError(segment_id)
    shots = [s for s in plan["shots"] if s["segment_id"] == segment_id]
    order = [s["shot_id"] for s in plan["shots"]]
    first, last = shots[0], shots[-1]
    prev_shot = plan["shots"][order.index(first["shot_id"]) - 1] if order.index(first["shot_id"]) else None
    next_shot = plan["shots"][order.index(last["shot_id"]) + 1] if order.index(last["shot_id"]) + 1 < len(order) else None
    chars = {c["character_id"]: c for c in plan["characters"]}
    present = sorted({c["character_id"] for s in shots for c in s["characters"]} |
                     {l["speaker"] for s in shots for l in s["audio"]["lines"] if l["speaker"] in chars})
    wardrobe = {w["wardrobe_state_id"]: w for w in plan["wardrobe"]}
    refs = sorted({r for s in shots for r in s["generation"]["essential_refs"]})
    lines = [{"line_id": l["line_id"], "key": _lkey(l), "speaker": l["speaker"], "presence": l["presence"], "text": l["text"],
              "delivery": l["delivery"], **({"part": l["part"]} if isinstance(l.get("part"), int) else {})}
             for s in shots for l in s["audio"]["lines"]]
    boundary_in = next((t for t in plan["transitions"] if prev_shot and t["from_shot"] == prev_shot["shot_id"]
                        and t["to_shot"] == first["shot_id"]), None)
    boundary_out = next((t for t in plan["transitions"] if next_shot and t["from_shot"] == last["shot_id"]
                         and t["to_shot"] == next_shot["shot_id"]), None)
    voices = {v["voice_id"]: v for v in plan.get("voices", [])}

    # Explicit instruction scopes (Phase 7, studio.continuity.scopes): segment-wide rules stay segment-wide even when
    # not repeated per shot, and a shot-only rule ("S12 insert: no face shown") never reaches the other shots.
    from ..continuity.scopes import flatten, for_segment
    instr = for_segment(plan, segment_id)
    by_shot = {sid: {k: [i["text"] for i in xs if i["kind"] == k] for k in ("critical", "prohibited")}
               for sid, xs in instr["shot"].items()}
    def _identity_refs(cid):
        # The references the segment's own shots choose for this character (e.g. a 'before' look early in the ad, a
        # 'before' + 'after' pair later); the character bible's full list only when no shot of this segment names any.
        seen = []
        for s in shots:
            for c in s["characters"]:
                if c["character_id"] == cid:
                    seen += [r for r in c.get("reference_asset_ids", []) if r not in seen]
        return seen or chars[cid]["identity_asset_ids"]

    essential = {
        "segment": {"id": segment_id, "planned_seconds": seg["planned_seconds"], "is_final": seg["is_final"],
                    "generation_unit": seg["generation_unit"], "format": plan["style_bible"]["format"]},
        "exact_dialogue": lines,
        # narration recorded separately and added in the edit (segments[].audio_slice): the generator never voices it
        "narration_prerecorded": bool(seg.get("audio_slice")),
        "characters": [{"id": c, "name": chars[c]["name"], "identity_refs": _identity_refs(c),
                        "must_never_change": chars[c]["identity_preservation"],
                        "voice": voices.get(chars[c].get("voice_id"), {}).get("description")} for c in present if c in chars],
        # speakers heard but never seen in this segment (a phone voice): name + voice, so the generator never voices
        # them as a narrator or as another character (Robert SEG03 review CR43-01 / F-Y1)
        "voice_only": [{"id": sp, "name": (chars.get(sp) or {}).get("name") or sp.replace("CHAR_", "").title(),
                        "voice": ({v["character_id"]: v for v in plan.get("voices", [])}.get(sp) or {}).get("description")}
                       for sp in dict.fromkeys(l["speaker"] for l in lines)
                       if sp and sp not in present and sp != "CHAR_NARRATOR"],
        "wardrobe_now": _wardrobe_now(shots, wardrobe),
        "start_state": {"segment": seg["start_state"], "first_shot_state_in": first["state_in"],
                        "must_match_from_previous": boundary_in["must_match"] if boundary_in else [],
                        "note": "Phase 7: the ACCEPTED observed ending of the previous segment overrides this plan"},
        "end_state": {"segment": seg["end_state"], "last_shot_state_out": last["state_out"]},
        "shot_sequence": [{"shot": s["shot_id"], "seconds": s["timing"]["estimated_seconds"],
                           "camera": _camera_text(s["camera"]),
                           "action": s["performance_detail"]["begin_action"] + " → " + s["performance_detail"]["action_progression"]
                                     + " → " + s["performance_detail"]["end_action"],
                           "expression": s["performance"]["expressions"],
                           "lines": [_lkey(l) for l in s["audio"]["lines"]],
                           "ambience": s["audio"]["ambience"],
                           "cut_to_next": next((t["kind"] for t in plan["transitions"] if t["from_shot"] == s["shot_id"]), "end"),
                           "this_shot_only_critical": by_shot[s["shot_id"]]["critical"],
                           "this_shot_only_prohibited": by_shot[s["shot_id"]]["prohibited"]}
                          for s in shots],
        "instructions": instr,
        "critical_instructions": flatten(instr, "critical"),
        "prohibited_changes": flatten(instr, "prohibited"),
        "product": {"required": any(s["product"]["appears"] for s in shots),
                    "assets": sorted({a for s in shots for a in s["product"]["asset_ids"]}),
                    "rules": plan["product"]["handling_rules"]},
        "style_rules": plan["style_bible"]["consistency_rules"],
        "reference_assets": refs,
        "qc_criteria": sorted({q for s in shots for q in s["generation"]["qc_criteria"]}),
    }
    used = sorted({r for s in shots for r in s["research"] + s["lessons"]})
    kn = {i["uid"]: i for i in knowledge_items}
    supporting = {
        "environments": [{"id": e["location_id"], "layout": e["layout"], "light": e["light_sources"],
                          "ambience": e["ambience"]} for e in plan["environments"]
                         if e["location_id"] in {s["location_id"] for s in shots}],
        "shot_detail": [{"shot": s["shot_id"], "composition": s["cinematography_rationale"],
                         "natural_details": s["performance_detail"]["natural_details"],
                         "listener_reactions": s["performance_detail"]["listener_reactions"],
                         "environment": s["environment"], "failure_modes": s["generation"]["failure_modes"]} for s in shots],
        "audio": {"ambience": sorted({s["audio"]["ambience"] for s in shots}), "music": plan["audio_bible"]["music"]},
        "previous_context": prev_shot["boundary"]["last_state"] if prev_shot else "advertisement opens here",
        "next_context": next_shot["boundary"]["first_state"] if next_shot else "advertisement ends here",
        "boundary_out": boundary_out,
        "knowledge": [{"uid": u, "title": kn.get(u, {}).get("title", ""), "kind": kn.get(u, {}).get("kind", "")} for u in used],
    }
    # measure what can reach the prompt: compact JSON without per-rule bookkeeping (id/source/mandatory/except_in),
    # which the prompt compiler never prints (Skeleton SEG03: 62 short rules carried ~6 KB of labels). The compiled prompt
    # is still checked against the provider limit before sending and is never truncated.
    def _lean(o):
        if isinstance(o, dict):
            drop = {"id", "source", "mandatory", "except_in"} if "text" in o and "kind" in o else set()
            return {k: _lean(v) for k, v in o.items() if k not in drop}
        return [_lean(v) for v in o] if isinstance(o, list) else o
    # each rule is counted once, as the prompt prints it: shot-scoped rules are printed from shot_sequence
    # (this_shot_only_*), never from instructions["shot"], and the flattened critical/prohibited lists are never printed
    # (everwell-black-eli5 SEG02: 6.3 KB of shot rules counted three times)
    measured = {k: v for k, v in essential.items() if k not in ("critical_instructions", "prohibited_changes")}
    measured["instructions"] = {k: v for k, v in instr.items() if k != "shot"}
    essential_text = json.dumps(_lean(measured), ensure_ascii=False, separators=(",", ":"))
    conflicts = []
    if profile.get("max_prompt_chars") and len(essential_text) > profile["max_prompt_chars"]:
        conflicts.append(f"essential context is {len(essential_text)} chars; provider limit {profile['max_prompt_chars']}. "
                         "Restructure the plan or split the segment with owner approval. Do NOT truncate.")
    if profile.get("max_reference_assets") and len(refs) > profile["max_reference_assets"]:
        conflicts.append(f"{len(refs)} essential reference assets; provider allows {profile['max_reference_assets']}. "
                         "Essential identity/product references cannot be dropped silently (OD-004).")
    if profile.get("max_segment_seconds") and seg["planned_seconds"] > profile["max_segment_seconds"]:
        conflicts.append(f"segment is {seg['planned_seconds']}s; provider supports {profile['max_segment_seconds']}s. "
                         "Needs an approved alternate strategy.")
    return {"segment_id": segment_id, "plan_version": plan["plan_version"], "plan_sha256": plan_fingerprint(plan),
            "profile": profile, "status": "BLOCKED" if conflicts else ("UNVERIFIED_PROVIDER" if not profile.get("verified")
                                                                         else "READY"),
            "conflicts": conflicts, "essential": essential, "supporting": supporting,
            "essential_chars": len(essential_text)}


def brief_markdown(brief) -> str:
    e, s = brief["essential"], brief["supporting"]
    out = [f"# Segment brief {brief['segment_id']} (plan v{brief['plan_version']})", "",
           f"plan_sha256: {brief['plan_sha256']}  ", f"status: **{brief['status']}** · provider profile: {brief['profile']['name']} "
           f"(verified: {brief['profile'].get('verified', False)}) · essential size: {brief['essential_chars']} chars", ""]
    if brief["conflicts"]:
        out += ["## CONFLICTS (generation blocked)", ""] + [f"- {c}" for c in brief["conflicts"]] + [""]
    out += ["## ESSENTIAL", "", f"Segment: {e['segment']['planned_seconds']}s · {'FINAL' if e['segment']['is_final'] else 'regular'} · "
            f"{e['segment']['generation_unit']} · {e['segment']['format']['aspect_ratio']} {e['segment']['format']['resolution']}", "",
            "### Exact dialogue (verbatim, in order; no other speech)"]
    out += [f"- {l['line_id']} {l['speaker']} [{l['presence']}; {l['delivery']}]: “{l['text']}”" for l in e["exact_dialogue"]] or ["- (none)"]
    out += ["", "### Characters and identity"]
    for c in e["characters"]:
        out += [f"- **{c['name']}** ({c['id']}) refs {', '.join(c['identity_refs'])}; never change: {'; '.join(c['must_never_change'])}"
                + (f"; voice: {c['voice']}" if c["voice"] else "")]
    out += ["", "### Wardrobe now"] + [f"- {k}: {v}" for k, v in e["wardrobe_now"].items()]
    out += ["", "### Start state", f"- {e['start_state']['segment']}", f"- must match previous: {'; '.join(e['start_state']['must_match_from_previous']) or 'n/a (opening)'}",
            f"- {e['start_state']['note']}", "", "### Shot sequence (one continuous generation; internal cuts as listed)"]
    for x in e["shot_sequence"]:
        out += [f"- **{x['shot']}** ~{x['seconds']}s · {x['camera']} · {x['action']} · expression: {x['expression']} · lines "
                f"{', '.join(x['lines']) or '—'} · then {x['cut_to_next']}"]
        out += [f"  - {x['shot']} only — critical: {i}" for i in x.get("this_shot_only_critical", [])]
        out += [f"  - {x['shot']} only — prohibited: {i}" for i in x.get("this_shot_only_prohibited", [])]
    out += ["", "### End state", f"- {e['end_state']['segment']}", ""]
    ins = e["instructions"]

    def lines_for(items):
        return [f"- [{i['kind']}{', mandatory' if i['mandatory'] else ''}] {i['text']}"
                + (f" (except {', '.join(i['except_in'])})" if i["except_in"] else "") for i in items]
    out += ["### Instructions: global (universal, brand, project)"] + lines_for(ins["global"])
    out += ["", "### Instructions: whole segment"] + (lines_for(ins["segment"]) or ["- (none)"])
    for grp, label in (("character", "wherever the character appears"), ("environment", "wherever the location is used"),
                       ("scene", "every shot of the scene")):
        for tgt, items in ins[grp].items():
            out += ["", f"### Instructions: {grp} {tgt} ({label})"] + lines_for(items)
    for tgt, items in ins["transition"].items():
        out += ["", f"### Instructions: transition {tgt} only"] + lines_for(items)
    out += ["", "(Shot-only instructions are listed under each shot in the sequence above.)"]
    out += ["", f"### Product: {'REQUIRED: ' + ', '.join(e['product']['assets']) if e['product']['required'] else 'not shown'}"]
    out += [f"- {r}" for r in e["product"]["rules"]] if e["product"]["required"] else []
    out += ["", "### Style rules"] + [f"- {r}" for r in e["style_rules"]]
    out += ["", f"### Reference assets: {', '.join(e['reference_assets'])}", "", "### QC criteria"] + [f"- {q}" for q in e["qc_criteria"]]
    out += ["", "## SUPPORTING", "", "### Environment"] + [f"- {x['id']}: {x['layout']} · light: {x['light']} · ambience: {x['ambience']}" for x in s["environments"]]
    out += ["", f"- previous context: {s['previous_context']}", f"- next context: {s['next_context']}", "", "### Knowledge used"]
    out += [f"- {k['uid']} {k['title']}" for k in s["knowledge"]] or ["- none"]
    return "\n".join(out) + "\n"


def compile_all(pdir: Path, profile=UNVERIFIED_PROFILE):
    plan = json.loads((pdir / "plan" / "shot-plan.json").read_text(encoding="utf-8"))
    ledger = json.loads((pdir / "script" / "ledger.json").read_text(encoding="utf-8"))
    kpath = pdir / "plan" / "knowledge-context.json"
    items = json.loads(kpath.read_text(encoding="utf-8")).get("items", []) if kpath.is_file() else []
    out = {}
    (pdir / "plan" / "briefs").mkdir(parents=True, exist_ok=True)
    for g in plan["segments"]:
        b = compile_segment(plan, ledger, g["segment_id"], knowledge_items=items, profile=profile)
        (pdir / "plan" / "briefs" / f"{g['segment_id']}.json").write_text(json.dumps(b, indent=1, ensure_ascii=False),
                                                                         encoding="utf-8")
        (pdir / "plan" / "briefs" / f"{g['segment_id']}.md").write_text(brief_markdown(b), encoding="utf-8")
        out[g["segment_id"]] = {"status": b["status"], "essential_chars": b["essential_chars"], "conflicts": b["conflicts"]}
    return out
