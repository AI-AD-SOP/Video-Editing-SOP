"""Provider-specific prompt compilation (Seedance 2.5) from the continuity-aware brief.

The mega context stays the complete blueprint; this extracts what the CURRENT segment needs:
format and style, numbered references with their roles, characters (identity, wardrobe now), environment, the
actual previous ending / required opening, the shot sequence with EXACT dialogue and speakers, shot-only rules
attached to their shot, audio, transitions, scoped constraints and applied lessons.

Reference syntax inside prompts is NOT documented by Revana: references are described in prose by their order in each
array ("Reference image 1 ..."). Treated as an unverified convention.
Nothing essential is ever truncated: if the result exceeds the documented limit, the caller reports a conflict.
"""

import hashlib
import re

ROLE_TEXT = {"identity": "identity reference: match the face, hair colour and build exactly (hairstyle, grooming, "
                         "clothes and any change the shot text describes follow the shot text); identity only: "
                         "never copy its plain studio backdrop or "
                         "its lighting into any shot",
             "product": "product reference: reproduce the packaging exactly, do not redesign or invent text",
             "state_continuity": "the actual last frame of the previous approved segment: continue from this state",
             "cut_away_from": "the actual frame just before this footage begins, the shot we cut away from: keep its "
                              "moment, light, wardrobe and seating, but open on this footage's own first shot",
             "cut_to_next": "the shot that follows right after this one, across a hard cut: keep its moment, light, "
                            "wardrobe and seating, but end on this segment's own last shot, never on this frame",
             "exact_opening": "exact opening frame", "motion_continuity": "previous footage: continue this movement",
             "scene_match": "the approved previous footage of this same scene, just before this one: match its room "
                            "exactly (walls, doorway, cabinets, backsplash, countertop colour), its light (colour, "
                            "brightness, softness), props and wardrobe; it is a look reference only: never repeat its "
                            "lines, shots or poses (camera moves follow the shot list below)",
             "environment": "the exact place to recreate, only as shown in this image: the same walls, furniture, "
                            "lamps (lit or switched off as shown, unless the shot text switches them off), windows only "
                            "if the image shows any, light (unless the shot text sets another time of day) "
                            "colour and brightness, and props; only the camera angle changes (any people in it only show "
                            "scale and seating: act the shots below, never copy their poses, faces, hair or clothes)",
             "seen_place": "the room seen in the shot named here, used only in that shot: copy its furniture, colours "
                           "and light; where the camera stands follows that shot's text, and the people's poses and "
                           "expressions in it never apply",
             "shot_reference": "a look reference for the shots named here only: copy the faces and clothes of the "
                               "people in it, or the object's shape and colour; never its background, light or pose",
             "wardrobe": "outfit reference: the exact clothes to wear (cut, colour, neckline, sleeves, length); copy "
                         "only the clothes, never the place, light, pose or anything behind them",
             "voice": "voice identity reference: this character speaks every one of his or her lines in exactly this "
                      "voice (same timbre, pitch, accent and pace); it is a sound sample only: never speak its "
                      "sentences, and always say the scripted lines in full"}


def _v(x):
    return x["value"] if isinstance(x, dict) and "value" in x else x


def quoted(said):
    """How a spoken line is delimited in a prompt: a line that itself contains straight double quotes gets typographic
    OUTER quotes, so the whole line reads as one utterance; the line's own characters never change (Robert SEG12 L106).
    Every exact-dialogue check uses this same form."""
    return f"“{said}”" if '"' in said else f'"{said}"'


def spoken(text, pronounce=None):
    """The exact quoted text for a scripted line: the line itself, or its deterministic spoken rendering (OD-014)."""
    return pronounce(text)["rendered"] if pronounce else text


def _short_name(name):
    """'Robert ('Rob')' -> 'Robert'; 'Dr. Vasquez' stays."""
    return str(name).split(" (")[0].strip() or str(name)


def _no_ids(text):
    """Planning text without internal script line ids, which a video model cannot resolve: '(L030)' disappears,
    'after L027' becomes 'after the previous line'."""
    import re
    t = re.sub(r"\s*\((?:L\d{3}[A-Z]?(?:\s*[-,/–]\s*)?)+\)", "", str(text))
    t = re.sub(r"\bL\d{3}[A-Z]?(?:\s*[-–]\s*L\d{3}[A-Z]?)?\b", "the line", t)
    return t


NEGATIVE_STARTS =("no ", "no-", "do not", "don't", "never", "not ", "nothing", "none", "without", "avoid")


def _prohibition(text):
    """A 'prohibited' rule as the generator should read it. Rules already worded as a negative are kept as they are.
    Rules worded as the state to KEEP ('glasses stay on', 'Robert not in frame', 'faces come only from the references')
    must never get 'do not' put in front of them - that reverses their meaning - so they are marked 'keep:'."""
    t = str(text).strip()
    return t if t.lower().startswith(NEGATIVE_STARTS) else f"keep: {t}"


def compile_prompt(brief, mode_plan, *, fmt, pronounce=None, voice_directives=()):
    e = brief["phase6"]["essential"]
    sup = brief["phase6"]["supporting"]
    ins = brief["instructions"]
    L = []
    # medium-neutral on purpose: the plan's STYLE line says whether it is live-action or animated
    # a one-shot request (a single-shot repair) must not invite cuts: Robert SEG09 v3 gained an unplanned extra shot
    # inside one planned shot
    if len(e.get("shot_sequence") or []) == 1:
        body = "one single continuous shot with no cuts, exactly the planned shot below"
    else:
        body = "one continuous generation containing the planned shots below with hard cuts between them"
    L.append(f"FORMAT: vertical {fmt['aspect_ratio']} advertisement segment, {fmt['resolution']}, about "
             f"{fmt['duration']} seconds, {body}. No captions, subtitles, on-screen text, watermarks or logos added.")
    style = "; ".join(e.get("style_rules", []))
    if style:
        L.append(f"STYLE: {style}")
    # People are named by their plain names in the prompt (a video model cannot use ids like CHAR_ROBERT), and each
    # identity reference says WHOSE picture it is, so the model cannot give one character's lines to another.
    names = {c["id"]: _short_name(c["name"]) for c in e.get("off_screen_characters", []) + e.get("characters", [])}
    ref_of, voice_of, first = {}, {}, {}

    def rule(role, tag):
        # the long rule text of a role is written once; later references of the same role point back to it, so a
        # scene with many references stays under the provider's prompt limit (Reunion SEG23: 8 location frames)
        if role in first:
            return f"same rules as {first[role]}"
        first[role] = tag
        return ROLE_TEXT.get(role, role)
    # a person with several looks in one segment: each picture is tied to its own shots, or the looks blend
    ids = [s["of"]["for"] for s in mode_plan["slots"] if s["of"].get("role") == "identity"]
    if mode_plan["slots"]:
        L.append("REFERENCES (in the order they are attached):")
        for s in mode_plan["slots"]:
            r = s["of"]
            label = {"reference_image_urls": "Reference image", "reference_video_urls": "Reference video",
                     "reference_audio_urls": "Reference audio", "first_frame_url": "First frame",
                     "last_frame_url": "Last frame"}[s["field"]]
            tag = f"{label}{' ' + str(s['index']) if s['field'].startswith('reference') else ''}"
            who = names.get(r["for"])
            if who and r.get("role") == "identity":
                own = ", ".join(r.get("shots") or []) if ids.count(r["for"]) > 1 else ""
                ref_of.setdefault(r["for"], []).append(f"{tag} in {own}" if own else tag)
                where = (f"in {own} ONLY (it sets the face, hair and build of those shots)"
                         if own else "in every shot below")
                L.append(f"- {tag} shows {who.upper()} - this person is {who} {where}; "
                         f"{rule('identity', tag)}")
            elif who and r.get("role") == "voice":
                voice_of.setdefault(r["for"], tag)
                L.append(f"- {tag} is {who.upper()}'S VOICE - {rule('voice', tag)}")
            else:
                # a location image restricted to some shots says so, so two images of one room never get mixed up
                # (Robert SEG14: the side-on wide for S069, Robert's dark side for S068)
                only = (f"; use it only for {', '.join(r['shots'])}" if r.get("type") == "environment_image"
                        and r.get("shots") else "")
                L.append(f"- {tag}: {r['type']} for {names.get(r['for'], r['for'])}{only} "
                         f"({rule(r.get('role'), tag)})")
    if e.get("characters"):
        L.append("CHARACTERS (each person keeps their own face; never swap who says which line):")
    for c in e.get("characters", []):
        see = f" = {'; '.join(ref_of[c['id']])}" if c["id"] in ref_of else ""
        L.append(f"- {names[c['id']]}{see}: never change {'; '.join(c['must_never_change'])}. Wearing: "
                 f"{e.get('wardrobe_now', {}).get(c['id'], 'as in the references')}."
                 + (f" Voice: {c['voice']}." if c.get("voice") else "")
                 + (f" Voice = {voice_of[c['id']]}, the same in every line." if c["id"] in voice_of else ""))
    voice_only = {v["id"]: v for v in e.get("voice_only", [])}
    for v in voice_only.values():
        L.append(f"- {_short_name(v['name'])}: voice only, never seen"
                 + (f"; voice: {v['voice']}" if v.get("voice") else "") + ".")
    for env in sup.get("environments", []):
        L.append(f"SETTING {env['id']}: {env['layout']}. Light: {env['light']}. Ambience: {env['ambience']}.")
    opening = brief.get("required_next_opening") or {}
    if opening.get("characters") or opening.get("text"):
        L.append("OPENING STATE (must match exactly):")
        if opening.get("text"):
            L.append(f"- {_no_ids(opening['text'])}")
        for cid, c in opening.get("characters", {}).items():
            if not c.get("on_screen", True):
                continue
            adj = " (as in the actual previous footage)" if c.get("_adjusted") else ""
            L.append(f"- {cid}: {c.get('position')}; {c.get('posture')}; holding {c.get('holding') or 'nothing'}"
                     f"{adj}")
    prev = brief.get("previous_actual_ending")
    # an ending with nobody in it (a cut to black) has nothing to keep: no recap line (Robert SEG27, GPT MR-000022)
    if prev and prev.get("ending_state", {}).get("characters"):
        # a time jump or new day (not the same moment): the previous ending is history, never a state to keep
        # (Robert SEG24 review v341: the Week 1 breakfast ending read as the Week 4 opening state)
        from ..continuity.contracts import SAME_MOMENT
        cls = (brief.get("incoming_transition") or {}).get("classification")
        earlier = cls is not None and cls not in SAME_MOMENT
        # later on the SAME day (time compression): faces and grooming carry over, clothes and places need not
        # (Robert SEG25 review v355: 'never keep its grooming' fought the same-day Week 4 look)
        inc = brief.get("incoming_transition") or {}
        same_day = cls == "time_compression" or "same day" in str(inc.get("story_time", "")).lower()
        # later the same day in the SAME clothes (every observed outfit is the planned opening outfit): the wardrobe
        # carries over too (Robert SEG26 review v398: after the night out Robert and Jennifer are still dressed for it)
        nxt = (brief.get("required_next_opening") or {}).get("characters") or {}
        seen = {c.get("character_id"): _v(c.get("wardrobe_state_id")) for c in prev["ending_state"].get("characters", [])}
        seen = {cid: w for cid, w in seen.items() if w not in (None, "unknown")}
        same_clothes = bool(seen) and all(nxt.get(cid, {}).get("wardrobe_state_id") == w for cid, w in seen.items())
        L.append(("EARLIER THE SAME DAY (keep identity, grooming and wardrobe; never keep its posture, place or props): "
                  "the previous segment ended with: " if earlier and same_day and same_clothes else
                  "EARLIER THE SAME DAY (keep identity and grooming; never keep its wardrobe, posture, place or props): "
                  "the previous segment ended with: " if earlier and same_day else
                  "EARLIER MOMENT, for identity only (a later time follows; never keep its wardrobe, grooming, posture, "
                  "place or props): the previous segment ended with: " if earlier else
                  "PREVIOUS SEGMENT ACTUALLY ENDED WITH (observed): ") + "; ".join(
            f"{c['character_id']} " + ", ".join(f"{k}={_v(v)}" for k, v in c.items()
                                                if k not in ("character_id",) and v != "unknown")
            # only people who are in this segment: others would be invited back (Robert SEG29: Mike and Danny at the house)
            for c in prev["ending_state"].get("characters", [])
            if not e.get("characters") or c["character_id"] in {x.get("id") for x in e["characters"]}))
    lines = {l.get("key", l["line_id"]): l for l in e.get("exact_dialogue", [])}
    pre = bool(e.get("narration_prerecorded"))
    if pre:
        voice_directives = ()   # nothing is voiced, so accent/finish-every-word directives do not apply
    L.append("SHOT SEQUENCE (NOBODY speaks and there is NO voice-over: no talking, no lip movement, no singing. The "
             "narration quoted under each shot is recorded separately and added in the edit; it is only a timing and "
             "meaning guide for the pictures, never speak it):" if pre else
             "SHOT SEQUENCE (dialogue must be spoken EXACTLY as written, by the named speaker, no other words):"
             if lines else "SHOT SEQUENCE (no dialogue: nobody speaks; no voice-over):")
    seg_shots = [x["shot"] for x in e.get("shot_sequence", [])]
    for n, x in enumerate(e.get("shot_sequence", [])):
        L.append(f"[{x['shot']}] ~{x['seconds']}s. Camera: {_no_ids(x['camera'])}. Action: {_no_ids(x['action'])}. "
                 f"Expression: {_no_ids(x['expression'])}.")
        for lid in x.get("lines", []):
            l = lines[lid]
            if pre:
                who = "Narration heard over this shot (pre-recorded, do not voice)"
            elif l["speaker"] in voice_only:
                who = f"{_short_name(voice_only[l['speaker']]['name'])} (voice only, never seen, no lip movement)"
            elif l["presence"] == "narration":
                who = "Narrator (voice-over, no lip movement)"
            else:
                who = names.get(l["speaker"], l["speaker"])
            L.append(f'    {who}: {quoted(spoken(l["text"], pronounce))}' if pre else
                     f'    {who} ({_no_ids(l["delivery"])}): {quoted(spoken(l["text"], pronounce))}')
        for t in x.get("this_shot_only_critical", []):
            L.append(f"    only in {x['shot']}: {_no_ids(t)}")
        for t in x.get("this_shot_only_prohibited", []):
            L.append(f"    only in {x['shot']}: {_no_ids(_prohibition(t))}")
        # a cut is printed only BETWEEN this segment's shots: after the last shot the segment simply ends
        if x.get("cut_to_next") and x["cut_to_next"] != "end" and n < len(seg_shots) - 1:
            L.append(f"    then cut ({x['cut_to_next']})")
    for tgt, items in ins.get("transition", {}).items():
        a_, _, b_ = tgt.partition("->")
        if a_ in seg_shots and b_ in seg_shots:   # the next segment's opening belongs to that segment's prompt
            for i in items:
                L.append(f"CUT {tgt}: {_no_ids(i['text'])}")
    # only the printed shots' ambience: a repair of shots 1-4 must not hear shot 8's sound (Reunion SEG01 RP-000394)
    amb = list(dict.fromkeys(x["ambience"] for x in e.get("shot_sequence", []) if x.get("ambience")))         or sup.get("audio", {}).get("ambience", [])
    L.append(f"AUDIO: {_no_ids(', '.join(amb))}. Music: "
             f"{(sup.get('audio', {}).get('music') or {}).get('note', 'none')}.")
    L.append("ALWAYS:")
    for grp in ("global", "segment"):
        for i in ins.get(grp, []):
            L.append(f"- {_no_ids(_prohibition(i['text']) if i['kind'] == 'prohibited' else i['text'])}"
                     + (f" (except {', '.join(i['except_in'])})" if i.get("except_in") else ""))
    for grp, label in (("character", "whenever {} appears"), ("environment", "in {}"), ("scene", "in scene {}")):
        for tgt, items in ins.get(grp, {}).items():
            for i in items:
                L.append(f"- {label.format(tgt)}: {i['text']}")
    for t in brief.get("prohibited_inconsistencies", []):
        L.append(f"- {_no_ids(t)}")
    for d in voice_directives:
        L.append(f"- {d}")
    if len(seg_shots) > 1:   # owner 2026-12-01 (OD-044): cuts must look natural
        L.append("- every cut is a natural cut: the next shot changes shot size or angle and picks the action up "
                 "mid-movement or on a look; no jump cut, no repeated action, no frozen first frame")
    for l in brief.get("lessons", []):
        d = l.get("decision") or {}
        if d.get("decision") == "applied":
            L.append(f"- (learned) {l['statement']}")
    prompt = "\n".join(L)
    for cid, nm in names.items():          # remaining ids in rule text ("whenever CHAR_ROBERT appears") -> names
        # whole ids only: AST_CHAR_SKELETON_V1 is an asset id, not the character (Skeleton SEG01: "AST_The Skeleton_V1")
        prompt = re.sub(rf"(?<![A-Za-z0-9_]){re.escape(cid)}(?![A-Za-z0-9_])", lambda _m, nm=nm: nm, prompt)
    expected ={lid: spoken(l["text"], pronounce) for lid, l in lines.items()}
    missing = [lid for lid, q in expected.items() if quoted(q) not in prompt]
    return {"prompt": prompt, "chars": len(prompt), "sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "missing_lines": missing, "expected_quotes": expected}


__all__ = ["compile_prompt"]
