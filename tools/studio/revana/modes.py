"""Map provider-independent reference requirements to ONE documented Seedance 2.5 generation mode.

Documented modes (config/providers/revana.json):
    text_to_video          prompt only
    first_frame            first_frame_url              (frame-locks the opening)
    first_last_frame       first_frame_url + last_frame_url
    multimodal_reference   reference_image/video/audio_urls (NOT a frame lock; docs)
The frame modes and the reference arrays are mutually exclusive. When requirements need both (e.g. a frame-locked
opening AND mandatory identity/product references), generation is BLOCKED and the alternatives are reported:
nothing is silently dropped or combined. No mode guarantees character consistency or transition quality.
"""

FIELD_FOR_MEDIA = {"image": "reference_image_urls", "video": "reference_video_urls", "audio": "reference_audio_urls"}


def choose(selected, *, closing_frame=None):
    """selected = references.select(...)["selected"]. Returns {"mode", "slots", "conflicts", "alternatives", "why"}."""
    exact = [r for r in selected if r.get("role") == "exact_opening"]
    mandatory = [r for r in selected if r["essential"] and r.get("role") in ("identity", "product")]
    others = [r for r in selected if r not in exact]
    out = {"mode": None, "slots": [], "conflicts": [], "alternatives": [], "why": ""}
    if exact:
        if mandatory:
            out["conflicts"].append("a frame-locked opening (first_frame_url) cannot be combined with the mandatory "
                                    "identity/product reference images (documented mutual exclusion)")
            out["alternatives"] = [
                "use multimodal reference mode and pass the ending frame as a reference image (continuity guidance, "
                "not a frame lock) - requires removing `opening_lock` from the segment plan",
                "use first-frame mode only if the owner accepts that identity/product consistency then relies on the "
                "first frame alone (mandatory references would be omitted: needs explicit owner approval)",
                "restructure the segment so the frame-locked part is generated separately (approved fallback split)"]
            return out
        out["mode"] = "first_last_frame" if closing_frame else "first_frame"
        out["slots"] = [{"ref": exact[0]["ref"], "field": "first_frame_url", "index": 0, "of": exact[0]}]
        if closing_frame:
            out["slots"].append({"ref": closing_frame["ref"], "field": "last_frame_url", "index": 0, "of": closing_frame})
        essential_others = [r["ref"] for r in others if r["essential"]]
        if essential_others:
            out["conflicts"].append("essential reference(s) cannot be sent in frame mode: " + ", ".join(essential_others))
        out["dropped_optional"] = [r["ref"] for r in others if not r["essential"]]
        out["why"] = "the plan requires an exact opening composition"
        return out
    if selected:
        counters, seen = {}, {}
        for r in selected:
            f = FIELD_FOR_MEDIA[r["media"]]
            if (r["ref"], f) in seen:   # one file serving several characters is attached once
                slot = seen[(r["ref"], f)]
                slot["of"] = {**slot["of"], "for": f"{slot['of']['for']} + {r['for']}",
                              "essential": slot["of"]["essential"] or r["essential"]}
                continue
            counters[f] = counters.get(f, 0) + 1
            slot = {"ref": r["ref"], "field": f, "index": counters[f], "of": r}
            seen[(r["ref"], f)] = slot
            out["slots"].append(slot)
        out["mode"] = "multimodal_reference"
        out["why"] = ("identity/product/continuity references must reach the generator; multimodal reference mode is "
                      "the documented way to send several (it guides, it does not lock frames)")
        return out
    out["mode"] = "text_to_video"
    out["why"] = "no references are required for this segment"
    return out


__all__ = ["choose", "FIELD_FOR_MEDIA"]
