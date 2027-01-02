"""Provider-independent, relevance- and cost-aware reference selection for one segment generation.

Candidate reference types (conceptual; the provider profile says which are actually supported):
    character_sheet, character_image, product_image, environment_image, wardrobe_image   (images)
    ending_frame          the accepted previous ending frame (image)
    preceding_excerpt     a SHORT tail of the previous approved footage (video), e.g. the last 2-4 s
    preceding_segment     the ENTIRE previous approved segment (video). Allowed, never automatic: only when the
                          plan explicitly asks for it with a reason AND the provider supports its length
    voice_sample          authorized audio reference of a character voice (permission must be granted)

Roles: identity / product (mandatory, never silently dropped), state_continuity (carry the actual ending),
motion_continuity (movement or action continues across the cut), exact_opening (frame-locked first frame, only if
the plan sets `opening_lock`), voice, environment, wardrobe.

Selection rules:
  * same-moment continuations get the accepted ending frame (state_continuity, essential);
  * a cut-on-action, a continuing movement, or a planned pending action also gets a short excerpt (optional unless
    the plan marks motion continuity essential), only if the provider supports video references;
  * a new day / location / time compression gets identity + product references only (an ending frame or footage
    would carry the old wardrobe, light and place forward);
  * every video reference's billing impact is estimated (some providers bill reference seconds too) and recorded;
  * provider limits drop OPTIONAL references with a recorded reason; essential ones block instead.
"""

from .contracts import SAME_MOMENT

TYPE_PRIORITY = {"character_sheet": 0, "product_image": 1, "ending_frame": 2, "character_image": 3,
                 "environment_image": 4, "wardrobe_image": 5, "preceding_excerpt": 6, "preceding_segment": 7,
                 "voice_sample": 8}
MEDIA = {"character_sheet": "image", "character_image": "image", "product_image": "image", "environment_image": "image",
         "wardrobe_image": "image", "ending_frame": "image", "preceding_excerpt": "video", "preceding_segment": "video",
         "voice_sample": "audio"}
MOTION_CLASSES = {"cut_on_action", "same_scene_continuation"}
# same moment, but the next segment opens on a different angle: the ending frame shows state, not the opening framing
CUT_AWAY_CLASSES = {"reaction_cut", "motivated_angle_change", "insert"}


def _timecode_rank(tc):
    """'end'/'last' rank above any number; '21.5s' -> 21.5; missing/unparseable -> -1 (keeps list order)."""
    t = str(tc or "").strip().lower()
    if t in ("end", "last", "final"):
        return float("inf")
    try:
        return float(t.rstrip("s"))
    except ValueError:
        return -1.0
DEFAULT_EXCERPT_SECONDS = 3.0


def _product_props(plan):
    return [p["prop_id"] for p in plan.get("props", []) if "product" in str(p.get("description", "")).lower()
            and "not the product" not in str(p.get("description", "")).lower()]


def select(plan, manifest, segment_index, *, incoming_class=None, prev_observation=None, asset_valid=None,
           profile=None, lessons=(), prev_footage=None, incoming_contract=None,
           sources_unapproved=False):
    """Return {"status", "selected", "dropped", "conflicts", "rationale", "media_seconds", "profile"}."""
    asset_valid = asset_valid or {}
    profile = profile or {}
    assets = {a["asset_id"]: a for a in (manifest or {}).get("assets", [])}
    seg = next(g for g in plan["segments"] if g["index"] == segment_index)
    shots = [s for s in plan["shots"] if s["segment_id"] == seg["segment_id"]]
    chars = {c["character_id"]: c for c in plan.get("characters", [])}
    # order of first appearance in the segment (the lead of the opening shot first), not alphabetical: a video model
    # tends to treat the first reference as the main character
    visible = list(dict.fromkeys(c["character_id"] for s in shots for c in s.get("characters", [])))
    overrides = seg.get("reference_overrides") or {}
    refs, rationale, conflicts = [], [], []
    # OD-088 (all clips filmed first): a missing voice sample or place frame can only be cut from an approved clip, so
    # until the earlier clips are approved its absence is a note, checked and repaired in the joint round
    missing = rationale if sources_unapproved else conflicts

    def add(ref_id, rtype, for_, reason, essential, role, source="asset", seconds=None, interval=None):
        if any(r["ref"] == ref_id and r["for"] == for_ and r["type"] == rtype for r in refs):
            return
        same = next((r for r in refs if r["ref"] == ref_id and r["type"] == rtype == "environment_image"), None)
        if same is not None:   # one image serving two locations is attached once (it shows both)
            same["reason"] += f"; also {for_}"
            same["essential"] = same["essential"] or essential
            return
        a = assets.get(ref_id)
        refs.append({"ref": ref_id, "type": rtype, "media": MEDIA[rtype], "for": for_, "role": role, "reason": reason,
                     "essential": essential, "source": source, "sha256": a.get("sha256") if a else None,
                     "seconds": seconds, "interval": interval,
                     "owner_approved": bool(asset_valid.get(ref_id, (False,))[0]) if source == "asset" else None})

    def _identity_for(cid):
        # the identity references this segment's own shots choose (e.g. a 'before' look early, 'before' + 'after' later);
        # the character bible's full list only when none of the segment's shots names any
        chosen = []
        for s in shots:
            for c in s.get("characters", []):
                if c.get("character_id") == cid:
                    chosen += [r for r in c.get("reference_asset_ids", []) if r not in chosen]
        return chosen or chars.get(cid, {}).get("identity_asset_ids", [])

    for cid in visible:
        for aid in _identity_for(cid):
            add(aid, "character_sheet", cid, f"identity of {cid} must match the approved character sheet", True,
                "identity")
        for aid in chars.get(cid, {}).get("reference_asset_ids", []):
            add(aid, "character_image", cid, f"additional approved view of {cid}", False, "identity")
    wardrobe_ids = {c.get("wardrobe_state_id") for s in shots for c in s.get("characters", [])}
    for w in plan.get("wardrobe", []):
        if w.get("wardrobe_state_id") in wardrobe_ids:
            for aid in w.get("reference_asset_ids", []):
                add(aid, "wardrobe_image", w["wardrobe_state_id"], "current outfit reference", False, "wardrobe")
    for e in plan.get("environments", []):
        if e["location_id"] in {s.get("location_id") for s in shots}:
            for aid in e.get("reference_asset_ids", []):
                add(aid, "environment_image", e["location_id"], "recurring environment layout", False, "environment")
    # which shots each location image serves: a shot may restrict itself to some of its location's images
    # (generation.env_refs_only), e.g. a truck shot facing away from the bar must not get the bar-front images
    # (owner FB-000018: the truck looked parked against the bar)
    for r in refs:
        if r.get("type") == "environment_image" and r.get("role") == "environment":
            r["shots"] = [s["shot_id"] for s in shots if s.get("location_id") and s["location_id"] in str(r.get("for"))
                          and (not (s.get("generation") or {}).get("env_refs_only")
                               or r["ref"] in s["generation"]["env_refs_only"])]
    # which shots each identity image serves (a character may change reference inside a segment, e.g. a later look)
    for r in refs:
        if r.get("role") == "identity" and r.get("type") == "character_sheet":
            used = [s["shot_id"] for s in shots for c in s.get("characters", [])
                    if c.get("character_id") == r.get("for") and r["ref"] in (c.get("reference_asset_ids") or [])]
            if used:
                r["shots"] = used
    # a location image that every shot of this segment excluded serves no shot: never attach it (Robert SEG24 v1: the
    # breakfast doorway image, excluded by S102's env_refs_only, was still attached and put a doorway behind Jennifer)
    refs = [r for r in refs if not (r.get("type") == "environment_image" and r.get("role") == "environment"
                                    and r.get("shots") == [])]
    # a place filmed in an EARLIER segment must look exactly the same (owner FB-000014/29/33/39/41/44/58: walls, light,
    # furniture and props drifted whenever a shot's angle was described only in words, e.g. Robert SEG27 v1 invented a
    # grey-blue bedroom because the only bedroom image was the SEG26 mirror view). Every such shot names, in
    # generation.env_refs_only, the approved frame of that place that matches its own angle; those frames are essential.
    earlier_segs = {g["segment_id"] for g in plan["segments"] if g["index"] < segment_index}
    earlier_locs = {s.get("location_id") for s in plan["shots"] if s["segment_id"] in earlier_segs} - {None}
    env_ids = {e["location_id"]: set(e.get("reference_asset_ids") or []) for e in plan.get("environments", [])}
    returning = []
    for s in shots:
        loc = s.get("location_id")
        # OTHER_PLACE: the picture shows a different room than the scene's place (the full picture of a video call), so
        # none of the scene's place frames may be attached; the shot's own layout text describes what is seen
        if loc not in earlier_locs or "OTHER_PLACE" in ((s.get("generation") or {}).get("env_refs_only") or []):
            continue
        if not env_ids.get(loc):
            missing.append(f"{loc} was filmed in an earlier segment but has no environment reference: cut one from "
                             "its approved footage (tools/env_ref.py)")
        elif not set((s.get("generation") or {}).get("env_refs_only") or []) & env_ids[loc]:
            conflicts.append(f"{s['shot_id']} returns to {loc}: name in generation.env_refs_only the approved {loc} "
                             "frame that matches this shot's angle (cut a new one with tools/env_ref.py if none does)")
        else:
            returning.append(s["shot_id"])
    for r in refs:
        if r.get("type") == "environment_image" and set(r.get("shots") or []) & set(returning):
            r["essential"] = True
            r["reason"] = "the place as filmed in approved footage (returning location: must match exactly)"
    # an object or extra person a shot names in generation.essential_refs (the black-garlic crop, a neighbours crop):
    # attached for those shots only (ELI5 SEG05 review: these were listed but never attached)
    taken = {r["ref"] for r in refs}
    for aid in dict.fromkeys(a for s in shots for a in (s.get("generation") or {}).get("essential_refs", [])):
        if aid in taken or aid not in assets:
            continue
        used = [s["shot_id"] for s in shots if aid in (s.get("generation") or {}).get("essential_refs", [])]
        add(aid, "character_image", f"{', '.join(used)} only", f"look reference named by {', '.join(used)}", True,
            "shot_reference")
        refs[-1]["shots"] = used
    # a place SEEN from the shot's location (the booth through the bar window from the lot): the shot names the exact
    # environment images to attach (Robert SEG04 v1 invented a bar-counter set when only the lot images were attached)
    env_of = {aid: e["location_id"] for e in plan.get("environments", []) for aid in e.get("reference_asset_ids", [])}
    for s in shots:
        for aid in (s.get("generation") or {}).get("seen_refs") or []:
            add(aid, "environment_image", f"{s['shot_id']} only ({env_of.get(aid, 'seen place')})",
                f"the place seen in {s['shot_id']} (its own caption keeps it to that shot)", False, "seen_place")
    product_shots = [s["shot_id"] for s in shots if (s.get("product") or {}).get("appears")]
    if product_shots:
        pprops = _product_props(plan)
        handled = any(pid in (c.get("props_held") or []) for s in shots for c in s.get("characters", []) for pid in pprops)
        pids = sorted({a for s in shots for a in (s.get("product") or {}).get("asset_ids", [])}) or \
            list((plan.get("product") or {}).get("asset_ids", []))
        if not pids:
            conflicts.append("the product appears but no product reference asset exists")
        for aid in pids:
            add(aid, "product_image", "product", f"product visible in {', '.join(product_shots)}"
                + ("; handled on camera (shape, size and label orientation matter)" if handled else ""), True, "product")

    # ---- the previous approved footage: frame, short excerpt or (explicitly) the whole segment
    if segment_index > 1:
        same_moment = incoming_class in SAME_MOMENT
        pending = bool((incoming_contract or {}).get("pending_actions"))
        if same_moment:
            frames = [e for e in (prev_observation or {}).get("evidence", []) if e.get("method") in
                      ("frame_inspection", "technical_media_inspection", "human_confirmation", "synthetic_test")
                      and str(e.get("ref", "")).lower().endswith((".png", ".jpg", ".jpeg"))]
            exact = bool(seg.get("opening_lock"))
            if frames:
                # the ENDING frame is the one whose timecode is the end (or latest) - never simply the last evidence
                # entry: observations also list opening frames and mid-segment frames (e.g. a character last seen)
                last = max(enumerate(frames), key=lambda ie: (_timecode_rank(ie[1].get("timecode")), ie[0]))[1]
                cut_away = incoming_class in CUT_AWAY_CLASSES and not exact
                add(last["ref"], "ending_frame", "previous segment",
                    (f"{incoming_class}: the shot being cut away from; keep the same moment, light, wardrobe and "
                     "seating, but the new segment opens on its own planned angle" if cut_away else
                     f"{incoming_class}: start from the accepted actual ending")
                    + (" (frame-locked opening requested by the plan)" if exact else ""), True,
                    "exact_opening" if exact else ("cut_away_from" if cut_away else "state_continuity"), "observation")
                if last.get("sha256"):
                    refs[-1]["sha256"] = last["sha256"]
            else:
                conflicts.append(f"{incoming_class}: continues the same moment but no accepted ending frame is available")
            want_motion = incoming_class in MOTION_CLASSES or pending or overrides.get("previous_excerpt")
            if want_motion and prev_footage:
                secs = float(overrides.get("previous_excerpt_seconds") or DEFAULT_EXCERPT_SECONDS)
                secs = max(secs, profile.get("min_reference_video_seconds") or 0)   # Muse takes no clip under 4 s
                dur = prev_footage.get("duration")
                secs = min(secs, dur) if dur else secs
                add(prev_footage["ref"], "preceding_excerpt", "previous segment",
                    f"motion continues across the cut ({'pending action' if pending else incoming_class}); the last "
                    f"{secs:g}s carry speed, direction and pose better than a still", bool(overrides.get("motion_essential")),
                    "motion_continuity", "footage", seconds=secs, interval={"from_end_seconds": secs})
        else:
            rationale.append(f"{incoming_class or 'unknown'}: no frame or footage from the previous segment; a new "
                             "time/place uses identity and product references (old wardrobe, light and place must not "
                             "carry over)")
        if overrides.get("previous_segment") == "full":
            reason = str(overrides.get("reason", "")).strip()
            if not reason:
                conflicts.append("the plan asks for the entire previous segment as a reference without a reason")
            elif not prev_footage:
                conflicts.append("the entire previous segment was requested but no approved footage is available")
            elif not prev_footage.get("duration"):
                conflicts.append("the entire previous segment was requested but its length is unknown (video references "
                                 "are billed by length, so the cost would be unknown)")
            else:
                # purpose "scene_match": the whole approved previous segment as a LOOK reference (room, light, props),
                # not a movement to continue (owner FB-000029: SEG08 invented its own kitchen and light)
                role = "scene_match" if overrides.get("previous_segment_purpose") == "scene_match" else "motion_continuity"
                dur = float(prev_footage["duration"])
                # optional: only its last N seconds (a previous segment can exceed the provider's reference-video cap)
                tail = overrides.get("previous_segment_seconds")
                secs, interval = dur, None
                if tail:
                    secs = round(min(float(tail), dur), 3)
                    interval = {"from_end_seconds": secs}
                add(prev_footage["ref"], "preceding_segment", "previous segment", f"explicit plan request: {reason}",
                    bool(overrides.get("previous_segment_essential")), role, "footage", seconds=secs, interval=interval)
                rationale.append("entire previous segment attached ONLY because the plan requests it with a reason"
                                 if interval is None else
                                 f"the last {secs:g}s of the previous segment attached because the plan requests it "
                                 "with a reason")
        elif same_moment:
            rationale.append("entire previous segment not attached (not requested); an ending frame/excerpt carries "
                             "the state at lower cost")
    # a voice sample is attached only for characters who SPEAK in this segment: a silent character's sample invites the
    # generator to give him a line (Robert SEG03 review: Mike's sample attached though he has no line)
    speakers = {l.get("speaker") for s in shots for l in ((s.get("audio") or {}).get("lines") or [])}
    if seg.get("audio_slice"):
        # pre-recorded narration is muxed in the edit: nobody voices a line in the generation, so no voice sample
        speakers = set()
        rationale.append("no voice sample: the segment's narration is a pre-recorded track added in the edit")
    # one voice per character (owner FB-000012 and Robert SEG12 feedback, 2026-11-27): a character who already spoke in
    # an EARLIER segment must carry a voice sample cut from approved footage, or the voice drifts between generations.
    # Only the character's first speaking segment may run without one (that take establishes the voice).
    voice_by_char = {v.get("character_id"): v for v in plan.get("voices", [])}
    by_shot = {s.get("shot_id"): s for s in plan.get("shots", [])}
    earlier = set()
    for g in plan.get("segments", []):
        if g["index"] < segment_index:
            for sid in g.get("shot_ids", []):
                for l in ((by_shot.get(sid) or {}).get("audio") or {}).get("lines") or []:
                    earlier.add(l.get("speaker"))
    for cid in sorted(c for c in speakers if c):
        if cid in earlier and not (voice_by_char.get(cid) or {}).get("sample_asset_ids"):
            missing.append(f"{cid} already spoke in an earlier segment but has no voice sample: cut one from their "
                             "approved footage (owner-approved voice_sample asset) so the voice stays the same")
    for v in plan.get("voices", []):
        if v.get("character_id") in speakers:
            for aid in v.get("sample_asset_ids", []):
                a = assets.get(aid) or {}
                if a.get("permission_to_use") != "granted":
                    conflicts.append(f"voice sample {aid} has no recorded permission to use (voice cloning needs "
                                     "authorization)") if v.get("sample_required") else rationale.append(
                        f"voice sample {aid} skipped: permission not granted")
                    continue
                # 'for' is the CHARACTER, so the prompt can say whose voice it is (a model cannot use V_MIKE)
                add(aid, "voice_sample", v["character_id"], f"authorized voice identity reference ({v['voice_id']})",
                    bool(v.get("sample_required")), "voice", seconds=a.get("duration_seconds"))
    for l in lessons:
        if "references" in (l.get("tags") or []) or "reference" in str(l.get("title", "")).lower():
            rationale.append(f"lesson {l['uid']} concerns references: {l.get('title')}")
    for r in refs:
        if r["source"] == "asset" and r["ref"] not in assets:
            conflicts.append(f"{r['ref']} ({r['type']}) is required but not registered")
        elif r["essential"] and r["source"] == "asset" and not r["owner_approved"]:
            conflicts.append(f"essential reference {r['ref']} is not validly owner-approved")

    # ---- provider limits (types, counts per media, total seconds); optional refs dropped with a reason
    refs.sort(key=lambda r: (not r["essential"], TYPE_PRIORITY.get(r["type"], 9)))
    selected, dropped = list(refs), []

    def drop(r, why):
        selected.remove(r)
        dropped.append({**r, "dropped_because": why})

    supported = profile.get("supported_reference_types")
    if supported is not None:
        for r in list(selected):
            if r["type"] not in supported:
                if r["essential"]:
                    conflicts.append(f"provider '{profile.get('name')}' cannot accept {r['type']} ({r['ref']}), which is "
                                     "essential: production path blocked")
                else:
                    drop(r, "type not supported by the provider profile")
    for media, key in (("image", "max_reference_images"), ("video", "max_reference_videos"), ("audio", "max_reference_audios")):
        lim = profile.get(key)
        group = [r for r in selected if r["media"] == media]
        if lim is not None and len(group) > lim:
            ess = [r for r in group if r["essential"]]
            if len(ess) > lim:
                conflicts.append(f"{len(ess)} essential {media} references; provider allows {lim}: blocked")
            for r in [r for r in group if not r["essential"]][max(0, lim - len(ess)):]:
                drop(r, f"provider allows {lim} {media} references")
    for media, key in (("video", "max_total_reference_video_seconds"), ("audio", "max_total_reference_audio_seconds")):
        lim = profile.get(key)
        if lim is None:
            continue
        for r in sorted([r for r in selected if r["media"] == media], key=lambda r: r["essential"]):
            total = sum(x["seconds"] or 0 for x in selected if x["media"] == media)
            if total <= lim:
                break
            if r["essential"]:
                conflicts.append(f"essential {media} references exceed the provider's {lim}s total: blocked")
                break
            drop(r, f"total {media} reference length would exceed {lim}s")
    limit = profile.get("max_reference_assets")
    if limit is not None and len(selected) > limit:
        ess = [r for r in selected if r["essential"]]
        if len(ess) > limit:
            conflicts.append(f"{len(ess)} essential references but the provider allows {limit}: blocked "
                             "(essential identity/product references are never dropped silently)")
        for r in [r for r in selected if not r["essential"]][max(0, limit - len(ess)):]:
            drop(r, f"provider limit {limit}")
    video_seconds = sum(r["seconds"] or 0 for r in selected if r["media"] == "video")
    if video_seconds:
        rationale.append(f"{video_seconds:g}s of reference video selected; providers that bill reference seconds "
                         "will include them in the estimate")
    conflicts = list(dict.fromkeys(conflicts))
    status = "BLOCKED" if conflicts else ("READY" if profile.get("verified") else "UNVERIFIED_PROVIDER")
    return {"status": status, "selected": selected, "dropped": dropped, "conflicts": conflicts, "rationale": rationale,
            "media_seconds": {"video": video_seconds,
                              "audio": sum(r["seconds"] or 0 for r in selected if r["media"] == "audio")},
            "profile": profile.get("name", "unverified")}


__all__ = ["select", "MEDIA"]
