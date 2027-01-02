"""Deterministic rendering of the structured plan into human-readable artifacts (no AI here).

    plan/mega-context.md          master blueprint, 12 SOP sections, anchored by ID
    plan/mega-context.index.json  {id: {"section", "start_line", "end_line"}} for targeted reading
    plan/creative-overview.md     concise owner approval overview (OD-003)
All carry `plan_sha256:` so stale copies are detectable (RENDERED_CONTEXT_STALE).
"""

import json
from pathlib import Path

from .state import plan_fingerprint


class _Doc:
    def __init__(self):
        self.lines, self.index, self._open = [], {}, []

    def add(self, *ls):
        for l in ls:
            self.lines.extend(str(l).split("\n"))

    def start(self, key, section):
        self.index[key] = {"section": section, "start_line": len(self.lines) + 1}
        self._open.append(key)

    def end(self, key):
        self.index[key]["end_line"] = len(self.lines)

    def text(self):
        return "\n".join(self.lines) + "\n"


def _kv(d, keys=None):
    keys = keys or list(d)
    return "; ".join(f"**{k.replace('_', ' ')}:** {d[k]}" for k in keys if d.get(k) not in (None, "", []))


def _list(items):
    return "\n".join(f"- {i}" for i in items) if items else "- none"


def render_mega_context(plan, ledger, manifest, project, generated_on):
    fp = plan_fingerprint(plan)
    L = {l["line_id"]: l for l in ledger["lines"]}
    cd = plan["creative_direction"]
    d = _Doc()
    d.add(f"# Mega context: {project['title']} ({project['project_id']})", "",
          f"Context version: {plan['plan_version']}  ",
          f"plan_sha256: {fp}  ",
          f"script ledger sha256: {ledger['source_sha256']}  ",
          f"SOP: {project['sop_id']} v{project['sop_version']}  ",
          f"Generated: {generated_on} by `studio plan render` from plan/shot-plan.json (do not edit by hand)  ",
          f"Authored by: {plan['provenance']['authored_by']}; deterministic parts: {', '.join(plan['provenance']['deterministic'])}",
          "")
    if project.get("synthetic"):
        d.add("> **SYNTHETIC DEMONSTRATION. Fictional brand, script and characters. Not an Everwell production record.**", "")
    d.add("Index: `plan/mega-context.index.json` (open a single scene/shot by ID with `studio plan show <project> <ID>`).", "")

    d.start("1", "1. Project overview")
    d.add("## 1. Project overview", "", f"**Logline:** {cd['logline']}", "",
          f"**Intended experience:** {cd['intended_experience']}", "", f"**Tone:** {cd['tone']}", "",
          f"**Message:** {cd['message']}", "", f"**Narrative structure:** {cd['narrative_structure']}", "",
          "**Emotional arc:**", _list(cd["emotional_arc"]), "",
          f"**Opening concept:** {cd['opening_concept']}", "", f"**Ending concept:** {cd['ending_concept']}", "",
          f"**Format:** {plan['style_bible']['format']['aspect_ratio']}, {plan['style_bible']['format']['resolution']}; "
          f"settings: {_kv(project['settings'])}", "", "**Key creative decisions:**")
    for k in cd["key_decisions"]:
        refs = ", ".join(k.get("research", []) + k.get("lessons", [])) or "creative decision"
        d.add(f"- {k['decision']} — *{k['rationale']}* ({refs})")
    d.add("", "**Registered assets:**", "", "| Asset | Type | Status | Purpose |", "|---|---|---|---|")
    for a in manifest.get("assets", []):
        d.add(f"| {a['asset_id']} | {a['type']} | {a['approval_status']} | {a['purpose']} |")
    d.add("")
    d.end("1")

    si = plan["script_interpretation"]
    d.start("2", "2. Script interpretation")
    d.add("## 2. Script interpretation", "", "Verbatim text comes from `script/ledger.json`; interpretations never replace it.", "")
    for it in si["lines"]:
        l = L.get(it["line_id"], {})
        d.add(f"- **{it['line_id']}** {l.get('speaker') or ''} — “{l.get('text', '')}”  ",
              f"  {_kv(it, ['meaning', 'intent', 'delivery', 'subtext', 'viewer_takeaway', 'visual_opportunity'])}")
    d.add("", "**Turning points:**", _list(si["turning_points"]), "", "**Claims flags:**", _list(si["claims_flags"]), "",
          "**Ambiguities:**", _list(si["ambiguities"]), "")
    d.end("2")

    sb = plan["style_bible"]
    d.start("3", "3. Style bible")
    d.add("## 3. Style bible", "", f"Reference: {sb.get('reference_asset_id') or 'NOT SUPPLIED'} (role: {sb['reference_role']}).",
          "Status legend: observed (seen in an inspected reference) / supplied / approved / creative_decision / unknown.", "",
          "| Aspect | Specification | Status |", "|---|---|---|")
    for it in sb["items"]:
        d.add(f"| {it['aspect']} | {it['value']} | {it['status']} |")
    d.add("", "**Consistency rules:**", _list(sb["consistency_rules"]), "")
    d.end("3")

    d.start("4", "4. Character and voice bible")
    d.add("## 4. Character and voice bible", "")
    voices = {v["voice_id"]: v for v in plan.get("voices", [])}
    for c in plan["characters"]:
        d.start(c["character_id"], "4. Character and voice bible")
        d.add(f"### {c['character_id']} · {c['name']}", "", f"**Role:** {c['role']}  ",
              f"**Identity references:** {', '.join(c['identity_asset_ids'])}", "",
              "**Permanent identity:** " + _kv(c["identity"]), "",
              f"**Personality:** {c['personality']}  ", f"**Mannerisms:** {c['mannerisms']}  ",
              f"**Emotional tendencies:** {c['emotional_tendencies']}  ", f"**Movement:** {c['movement']}", "",
              "**Must never change:**", _list(c["identity_preservation"]), "",
              "**May change with the story:**", _list(c["variable_states"]))
        v = voices.get(c.get("voice_id"))
        if v:
            d.add("", f"**Voice {v['voice_id']}:** {v['description']}")
        d.add("")
        d.end(c["character_id"])
    d.add("### Character development timeline", "", "| Scene | Character | Emotion | Confidence | Posture | Expression | "
          "Wardrobe | Reason |", "|---|---|---|---|---|---|---|---|")
    for x in plan["character_development"]:
        d.add(f"| {x['scene_id']} | {x['character_id']} | {x.get('emotional_condition', '')} | {x.get('confidence', '')} | "
              f"{x.get('posture', '')} | {x.get('expression', '')} | {x.get('wardrobe_state_id', '')} | "
              f"{x.get('reason_for_change', '')} |")
    d.add("")
    d.end("4")

    d.start("5", "5. Chronological and emotional timeline")
    d.add("## 5. Chronological and emotional timeline", "", "| Scene | Day | Time | Elapsed | Location | Wardrobe | Lighting | "
          "Cause | Jump |", "|---|---|---|---|---|---|---|---|---|")
    for c in plan["chronology"]:
        d.add(f"| {c['scene_id']} | {c['story_day']} | {c.get('time_of_day', '')} | {c.get('elapsed_since_previous', '')} | "
              f"{c['location_id']} | {', '.join(f'{k}: {v}' for k, v in c['wardrobe'].items())} | {c.get('lighting', '')} | "
              f"{c.get('cause', '')} | {'yes' if c.get('time_jump') else 'no'} |")
    d.add("", "**Wardrobe registry:**")
    for w in plan["wardrobe"]:
        d.add(f"- **{w['wardrobe_state_id']}** ({w['character_id']}, days {w['story_days']}): {w['description']}")
    d.add("")
    d.end("5")

    d.start("6", "6. Environment and prop bible")
    d.add("## 6. Environment and prop bible", "")
    for e in plan["environments"]:
        d.start(e["location_id"], "6. Environment and prop bible")
        d.add(f"### {e['location_id']} · {e['name']}", "", f"**Layout:** {e['layout']}", "",
              "**Furniture and positions:**", _list([f"{f['item']}: {f['position']}" for f in e["furniture"]]), "",
              f"**Light sources:** {e['light_sources']}  ", f"**Camera orientation:** {e['camera_orientation']}  ",
              f"**Ambience:** {e['ambience']}", "", "**Continuity rules:**", _list(e["continuity_rules"]), "")
        d.end(e["location_id"])
    d.add("### Props", "")
    for p in plan["props"]:
        d.add(f"- **{p['prop_id']}**: {p.get('description', '')}; home: {p.get('home_location', '')}; "
              f"continuity: {p.get('continuity_notes', '')}")
    d.add("")
    d.end("6")

    pr = plan["product"]
    d.start("7", "7. Product and claim rules")
    d.add("## 7. Product and claim rules", "", f"**Product appears:** {pr['appears']} · assets: {', '.join(pr['asset_ids']) or 'none'} "
          f"· packaging version: {pr.get('packaging_version', 'unknown')}", "", "| Detail | Value | Status |", "|---|---|---|")
    for k, v in pr["details"].items():
        d.add(f"| {k} | {v.get('value') if isinstance(v, dict) else v} | {v.get('status', '') if isinstance(v, dict) else ''} |")
    d.add("", "**Handling rules:**", _list(pr["handling_rules"]), "", "**Prohibited representations:**", _list(pr["prohibited"]), "")
    d.end("7")

    d.start("8", "8. Shot-by-shot breakdown")
    d.add("## 8. Shot-by-shot breakdown", "")
    shots_by_scene = {}
    for s in plan["shots"]:
        shots_by_scene.setdefault(s["scene_id"], []).append(s)
    for sc in plan["scenes"]:
        d.start(sc["scene_id"], "8. Shot-by-shot breakdown")
        d.add(f"### {sc['scene_id']} · {sc['title']}", "",
              _kv(sc, ["narrative_purpose", "emotional_purpose", "story_day", "time_of_day", "location_id"]), "",
              f"**Beginning:** {sc['beginning_state']}  ", f"**Ending:** {sc['ending_state']}", "",
              f"**Camera strategy:** {sc['camera_strategy']}  ", f"**Pacing strategy:** {sc['pacing_strategy']}  ",
              f"**Audio:** {sc['audio']}  ", f"**Product visibility:** {sc['product_visibility']}", "",
              "**Main actions:**", _list(sc["main_actions"]), "", "**Generation challenges:**", _list(sc["generation_challenges"]),
              "", f"**Research applied:** {', '.join(sc['research']) or 'none'} · **Lessons applied:** {', '.join(sc['lessons']) or 'none'}", "")
        d.end(sc["scene_id"])
        for s in shots_by_scene.get(sc["scene_id"], []):
            d.start(s["shot_id"], "8. Shot-by-shot breakdown")
            cam, perf, pdx, eng, gen = s["camera"], s["performance"], s["performance_detail"], s["engagement"], s["generation"]
            d.add(f"#### {s['shot_id']} · {s['segment_id']} · ~{s['timing']['estimated_seconds']}s from {s['est_start_seconds']}s",
                  "", f"**Purpose:** {s['purpose']}  ", f"**Emotional purpose:** {s['emotional_purpose']}  ",
                  f"**Advertising purpose:** {s['advertising_purpose']}  ", f"**New information:** {s['new_information']}", "")
            d.add("**Characters:**")
            for c in s["characters"]:
                d.add(f"- {c['character_id']} ({c['wardrobe_state_id']}): {_kv(c, ['emotional_state', 'start_pose', 'screen_position', 'gaze_target', 'body_orientation', 'hands', 'grooming', 'accessories'])}"
                      + (f"; holding {', '.join(c['props_held'])}" if c["props_held"] else ""))
            d.add("", "**Performance:** " + _kv(perf), "", "**Performance detail:** " + _kv(pdx), "")
            if s["audio"]["lines"]:
                d.add("**Dialogue (exact):**")
                for l in s["audio"]["lines"]:
                    d.add(f"- {l['line_id']} {l['speaker']} ({l['presence']}, {l['delivery']}): “{l['text']}”")
                d.add(f"- pace: {s['dialogue_detail']['pace']}; pauses: {s['dialogue_detail']['pauses']}; continues across cut: "
                      f"{s['dialogue_detail']['continues_across_cut']}")
            d.add("", f"**Audio:** {_kv(s['audio'], ['ambience', 'sound_cues', 'music', 'lip_sync'])}", "",
                  f"**Environment:** {s['location_id']}; {_kv(s['environment'])}", "",
                  "**Camera:** " + _kv({k: v for k, v in cam.items() if k != 'movement'}), "  ",
                  "**Movement:** " + _kv(cam["movement"]), "", f"**Composition rationale:** {s['cinematography_rationale']}", "",
                  f"**Product:** {'appears: ' + ', '.join(s['product']['asset_ids']) if s['product']['appears'] else 'not shown'}", "",
                  f"**State in:** {json.dumps(s['state_in'], ensure_ascii=False)}  ",
                  f"**State out:** {json.dumps(s['state_out'], ensure_ascii=False)}", "",
                  "**Boundary contract:** " + _kv({k: v for k, v in s["boundary"].items()
                                                   if k not in ("intentional_changes", "carry_forward", "failure_modes",
                                                                "pass_fail_evidence")}),
                  f"- carry forward: {', '.join(s['boundary']['carry_forward']) or 'n/a'}",
                  f"- intentional changes: {', '.join(c['field'] + ' → ' + c['to'] + ' (' + c['reason'] + ')' for c in s['boundary']['intentional_changes']) or 'none'}",
                  "", "**Engagement:** " + _kv(eng), "",
                  "**Generation:**", f"- essential references: {', '.join(gen['essential_refs'])}",
                  f"- optional references: {', '.join(gen['optional_refs']) or 'none'}",
                  f"- critical instructions: {'; '.join(gen['critical_instructions'])}",
                  f"- acceptable flexibility: {gen['flexibility']}",
                  f"- prohibited changes: {'; '.join(gen['prohibited_changes'])}",
                  f"- failure modes: {'; '.join(gen['failure_modes'])}",
                  f"- QC criteria: {'; '.join(gen['qc_criteria'])}", "",
                  f"**Research:** {', '.join(s['research']) or 'none'} · **Lessons:** {', '.join(s['lessons']) or 'none'} · "
                  f"**Restrictions:** {'; '.join(s['generation_restrictions'])}", "")
            d.end(s["shot_id"])
    d.end("8")

    ab = plan["audio_bible"]
    d.start("9", "9. Audio direction")
    d.add("## 9. Audio direction", "", "**Dialogue rules:**", _list(ab["dialogue_rules"]), "",
          "**Ambience by location:**", _list([f"{k}: {v}" for k, v in ab["ambience_by_location"].items()]), "",
          f"**Music:** {_kv(ab['music'])}", "", "**Silence:**", _list(ab["silence_rules"]), "",
          f"**Speech-rate estimate:** {ab['speech_rate_wps']} words/s "
          f"({'PROVISIONAL planning estimate, not measured audio' if ab['speech_rate_is_provisional'] else 'measured'})", "")
    if plan.get("voices"):
        d.add("**Voices:**", _list([f"{v['voice_id']} ({v['character_id']}): {v['description']}" for v in plan["voices"]]), "")
    d.end("9")

    d.start("10", "10. Retention and pacing")
    d.add("## 10. Retention and pacing", "", "| Shot | ~s | New information | Why necessary | Stagnation risk |", "|---|---|---|---|---|")
    for s in plan["shots"]:
        d.add(f"| {s['shot_id']} | {s['timing']['estimated_seconds']} | {s['new_information']} | {s['engagement']['why_necessary']} | "
              f"{s['engagement']['stagnation_risk']} |")
    d.add("")
    d.end("10")

    d.start("11", "11. Segment map and boundary plan")
    d.add("## 11. Segment map and boundary plan", "")
    for g in plan["segments"]:
        d.start(g["segment_id"], "11. Segment map and boundary plan")
        d.add(f"### {g['segment_id']} · {g['planned_seconds']}s · {'FINAL' if g['is_final'] else 'regular'} · {g['generation_unit']}",
              "", f"Shots: {', '.join(g['shot_ids'])}  ", f"Rationale: {g['rationale']}  ",
              f"Starts: {g['start_state']}  ", f"Ends: {g['end_state']}  ", f"References: {g['reference_strategy']}", "")
        for f in g.get("fallback_splits") or []:
            d.add(f"Fallback split {' → '.join(f.get('between', []))}: {f.get('reason', '')} ({f.get('status', '')})  ")
        d.end(g["segment_id"])
    if plan.get("instructions"):
        d.add("### Instruction scopes (explicit)", "", "| ID | Scope | Target | Kind | Source | Text |", "|---|---|---|---|---|---|")
        for i in plan["instructions"]:
            d.add(f"| {i.get('instruction_id')} | {i.get('scope')} | {i.get('target') or '—'} | {i.get('kind')} | "
                  f"{i.get('source')} | {i.get('text')}{' (overrides ' + i['overrides'] + ')' if i.get('overrides') else ''} |")
        d.add("", "Universal SOP/claims rules and bible-derived rules (identity, style, environment, product) are added "
                  "automatically by the compiler; shot-level generation notes stay shot-scoped.", "")
    d.add("### Transitions", "", "| From → To | Kind | Boundary | Rationale | Must match | May change | Audio |", "|---|---|---|---|---|---|---|")
    for t in plan["transitions"]:
        d.add(f"| {t['from_shot']} → {t['to_shot']} | {t['kind']} | {'SEGMENT' if t['boundary'] else ''} | {t['rationale']} | "
              f"{'; '.join(t['must_match'])} | {'; '.join(t['may_change'])} | {t['audio']} |")
    d.add("")
    d.end("11")

    d.start("12", "12. Validation and repair instructions")
    d.add("## 12. Validation and repair instructions", "", "**Knowledge applied (lessons and research):**", "",
          "| Item | Decision | Influenced / reason |", "|---|---|---|")
    for a in plan["knowledge_applications"]:
        d.add(f"| {a['item']} | {a['decision']} | {a.get('influenced') or a.get('reason', '')} |")
    d.add("", "**Risks:**", _list(plan["risks"]), "", "**Open questions:**", _list(plan["open_questions"]), "",
          "QC criteria and failure modes per shot are listed in section 8 under **Generation**.", "")
    d.end("12")
    for k in d._open:
        d.index[k].setdefault("end_line", len(d.lines))
    return d.text(), d.index


def render_overview(plan, ledger, manifest, project, generated_on):
    fp = plan_fingerprint(plan)
    cd = plan["creative_direction"]
    L = {l["line_id"]: l for l in ledger["lines"]}
    spoken = [l for l in ledger["lines"] if l["kind"] in ("spoken", "narration")]
    out = [f"# Creative overview for owner approval: {project['title']}", "",
           f"plan v{plan['plan_version']} · plan_sha256: {fp} · generated {generated_on}", ""]
    if project.get("synthetic"):
        out += ["> **SYNTHETIC DEMONSTRATION. Not an Everwell production.**", ""]
    out += [f"**The idea:** {cd['logline']}", "", f"**What the viewer should feel:** {cd['intended_experience']}", "",
            f"**Format:** {plan['style_bible']['format']['aspect_ratio']} · {plan['style_bible']['format']['resolution']} · "
            f"{len(spoken)} scripted lines (unchanged) · {len(plan['shots'])} planned shots · {len(plan['segments'])} segments", "",
            "## Look and style", ""]
    out += [f"- {i['aspect']}: {i['value']} *({i['status']})*" for i in plan["style_bible"]["items"][:6]]
    out += ["", "## Characters", "", "| Character | Look | Personality | How they change |", "|---|---|---|---|"]
    dev = {}
    for x in plan["character_development"]:
        dev.setdefault(x["character_id"], []).append(x.get("emotional_condition", ""))
    for c in plan["characters"]:
        idn = c["identity"]
        out.append(f"| {c['name']} | {idn['age']}; {idn['hair']}; {idn['distinguishing_features']} | {c['personality']} | "
                   f"{' → '.join(dev.get(c['character_id'], [])) or 'stable'} |")
    out += ["", "## Story at a glance", "", "| Scene | Day / time | Place | What happens |", "|---|---|---|---|"]
    for sc in plan["scenes"]:
        out.append(f"| {sc['scene_id']} {sc['title']} | Day {sc['story_day']}, {sc['time_of_day']} | {sc['location_id']} | "
                   f"{sc['narrative_purpose']} |")
    out += ["", f"**Opening image:** {cd['opening_concept']}", "", f"**Ending:** {cd['ending_concept']}", "",
            "## Segments", "", "| Segment | Length | Shots | Ends on |", "|---|---|---|---|"]
    for g in plan["segments"]:
        out.append(f"| {g['segment_id']} | ~{g['planned_seconds']}s{' (final, not padded)' if g['is_final'] else ''} | "
                   f"{', '.join(g['shot_ids'])} | {g['end_state']} |")
    out += ["", "**Major transitions:**"]
    out += [f"- {t['from_shot']} → {t['to_shot']} ({t['kind']}): {t['rationale']}" for t in plan["transitions"] if t["boundary"]
            or t["story_time_advances"] or t["location_changes"]]
    pr = plan["product"]
    out += ["", f"## Product\n\n{'Shown in: ' + ', '.join(s['shot_id'] for s in plan['shots'] if s['product']['appears']) if pr['appears'] else 'Not shown.'} "
            f"Rules: {'; '.join(pr['handling_rules'])}", "", "## Key creative decisions", ""]
    out += [f"- {k['decision']} ({', '.join(k.get('research', []) + k.get('lessons', [])) or 'creative decision'})" for k in cd["key_decisions"]]
    out += ["", "## Risks", ""] + [f"- {r}" for r in plan["risks"]]
    out += ["", "## Questions for you", ""] + ([f"- {q}" for q in plan["open_questions"]] or ["- none"])
    out += ["", "Full detail: `plan/mega-context.md` (open one scene or shot with `studio plan show <project> <ID>`).",
            f"To approve this exact version: `studio plan approve {project['project_id']}` (owner only; changes later need re-approval).", ""]
    return "\n".join(out)


def render_all(pdir: Path, generated_on: str):
    def load(rel):
        return json.loads((pdir / rel).read_text(encoding="utf-8"))
    plan, ledger, manifest, project = load("plan/shot-plan.json"), load("script/ledger.json"), \
        load("assets/manifest.json"), load("project.json")
    try:
        text, index = render_mega_context(plan, ledger, manifest, project, generated_on)
        overview = render_overview(plan, ledger, manifest, project, generated_on)
    except (KeyError, TypeError) as e:
        from .state import PlanningError
        raise PlanningError("PLAN_INVALID_FOR_RENDER",
                            f"the plan is structurally incomplete ({e}); run `studio plan validate` and fix it first")
    (pdir / "plan" / "mega-context.md").write_text(text, encoding="utf-8")
    (pdir / "plan" / "mega-context.index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")
    (pdir / "plan" / "creative-overview.md").write_text(overview, encoding="utf-8")
    return {"mega_context_lines": text.count("\n"), "indexed_ids": len(index)}


def show(pdir: Path, key: str) -> str:
    index = json.loads((pdir / "plan" / "mega-context.index.json").read_text(encoding="utf-8"))
    if key not in index:
        raise KeyError(f"{key} not in index; known: {', '.join(sorted(index))}")
    lines = (pdir / "plan" / "mega-context.md").read_text(encoding="utf-8").split("\n")
    r = index[key]
    return "\n".join(lines[r["start_line"] - 1:r["end_line"]])
