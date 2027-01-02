"""Deterministic logical and continuity reasoning over the PLANNED states (before any credits are spent).

What is deterministic here: contradictions between recorded states (positions, holders, wardrobe IDs, days, lines,
declared events). What is NOT: whether real footage obeys physics, whether a reaction looks natural, whether an
eyeline actually matches. Those are listed as judgment checks for the continuity reviewer (AI) and the owner, and
for the Phase 9 multimodal engine. Nothing here claims generated footage is correct.

Each finding is a Discrepancy with a category and the reason for it. At planning time "requires_repair" means the
PLAN must be fixed.
"""

import re

from ..research.guards import NEGATION
from ..validation import spoken_lines
from .contracts import CHECKS, SAME_MOMENT, build_contracts, contract_completeness
from .discrepancy import Discrepancy
from .model import entities, plan_timeline

SIDE = re.compile(r"\b(left|right)\b", re.I)


def _side(text):
    m = SIDE.findall(str(text or ""))
    return m[0].lower() if len(set(x.lower() for x in m)) == 1 else None


def _changed(c, field):
    return any(x.get("field") == field or x.get("field", "").startswith(field + ":") for x in c["intentional_changes"])


def _may(c, *words):
    blob = " ".join(c["may_change"]).lower()
    return any(w in blob for w in words)


def _product_attributed(text, product_words):
    t = str(text or "")
    for w in product_words:
        for m in re.finditer(re.escape(w), t, re.I):
            before = t[max(0, m.start() - 40):m.start()]
            after = t[m.end():m.end() + 25]
            if not NEGATION.search(before) and not re.search(r"\bnot\b", after, re.I):
                return w
    return None


def check_contract(c, plan_shots):
    """Class-aware checks for one transition contract."""
    out, cls, ref = [], c["classification"], c["contract_id"]
    applies = lambda k: cls in CHECKS[k]  # noqa: E731
    a, b = plan_shots[c["from"]], plan_shots[c["to"]]

    for m in contract_completeness(c):
        strict = c["boundary_type"] in ("segment", "fallback_split")
        code = "FALLBACK_SPLIT_INCOMPLETE" if c["boundary_type"] == "fallback_split" else (
            "CONTRACT_INCOMPLETE" if strict else "TRANSITION_UNPLANNED")
        out.append(Discrepancy(code, "blocking" if strict else "requires_repair", "transition", ref, "contract",
                               reason=f"{c['boundary_type']} contract is missing: {m}"))

    if applies("no_time_reversal") and (b.get("story_day") or 0) < (a.get("story_day") or 0):
        out.append(Discrepancy("TIME_REVERSAL", "blocking", "time", ref, "story_day", a.get("story_day"),
                               b.get("story_day"), "story time runs backwards without a planned flashback"))
    if applies("time_continuous"):
        if a.get("story_day") != b.get("story_day") or (a.get("story_time") and b.get("story_time")
                                                        and a["story_time"] != b["story_time"]):
            out.append(Discrepancy("TIME_JUMP_IN_CONTINUOUS_MOMENT", "blocking", "time", ref, "time_of_day",
                                   a.get("story_time"), b.get("story_time"),
                                   f"a {cls} is one continuous moment; day/time of day cannot change "
                                   "(e.g. night turning to day mid-conversation)"))
    if applies("location_continuous") and a.get("location_id") != b.get("location_id") and not _changed(c, "location"):
        out.append(Discrepancy("LOCATION_JUMP", "requires_repair", "location", ref, "location_id", a.get("location_id"),
                               b.get("location_id"), "characters relocate within one moment without a travel transition"))

    for cid, w in c["wardrobe"].items():
        if w["before"] and w["after"] and w["before"] != w["after"]:
            if cls in SAME_MOMENT and not _changed(c, f"wardrobe:{cid}"):
                out.append(Discrepancy("WARDROBE_CHANGE_IN_CONTINUOUS_MOMENT", "blocking", "wardrobe", cid,
                                       "wardrobe_state_id", w["before"], w["after"],
                                       f"{cls}: the same moment from another angle must keep the same outfit"))
            elif applies("wardrobe_continuous") and not (_changed(c, f"wardrobe:{cid}") or _may(c, "outfit", "wardrobe")):
                out.append(Discrepancy("WARDROBE_CHANGE_UNEXPLAINED", "requires_repair", "wardrobe", cid,
                                       "wardrobe_state_id", w["before"], w["after"],
                                       "a later scene on the same day changes clothes without a narrative reason"))
            else:
                out.append(Discrepancy("WARDROBE_CHANGE_INTENTIONAL", "intentional_change", "wardrobe", cid,
                                       "wardrobe_state_id", w["before"], w["after"],
                                       f"{cls}: a documented or story-time change (e.g. a new day)"))

    before = c["required_ending"]["characters"]
    after = c["required_opening"]["characters"]
    for cid, x in after.items():
        y = before.get(cid)
        if not y or not x.get("on_screen"):
            continue
        if applies("grooming_continuous") and y.get("grooming") and x.get("grooming") and y["grooming"] != x["grooming"] \
                and not (_changed(c, f"grooming:{cid}") or _may(c, "groom", "shaved", "hair")):
            out.append(Discrepancy("GROOMING_CHANGE_UNEXPLAINED", "requires_repair", "grooming", cid, "grooming",
                                   y["grooming"], x["grooming"], "grooming changes without a reason or a time change"))
        if applies("position_continuous") and y.get("on_screen") and y.get("position") and x.get("position") \
                and y["position"] != x["position"] and not (_changed(c, f"state:{cid}") or _changed(c, f"position:{cid}")):
            out.append(Discrepancy("POSITION_JUMP", "requires_repair", "position", cid, "position", y["position"],
                                   x["position"], "a character moves between cuts of one moment with no planned action"))
        if applies("screen_direction") and y.get("on_screen"):
            s1, s2 = _side(y.get("screen_position")), _side(x.get("screen_position"))
            if s1 and s2 and s1 != s2 and not _changed(c, f"screen_side:{cid}"):
                out.append(Discrepancy("SCREEN_DIRECTION_REVERSAL", "requires_repair", "screen_direction", cid,
                                       "screen_position", y.get("screen_position"), x.get("screen_position"),
                                       "an unexplained screen-side flip disorients the viewer (declare an intentional "
                                       "axis change if it is deliberate)"))
        if applies("props_carried"):
            for pid in y.get("holding") or []:
                if pid not in (x.get("holding") or []) and not _changed(c, f"prop:{pid}"):
                    out.append(Discrepancy("PROP_DISAPPEARED", "requires_repair", "props", pid, "holder", cid,
                                           x.get("holding"), f"{cid} held {pid} at the end of {c['from']} but not at the "
                                           f"start of {c['to']}, with no action explaining it"))
    for pid, p in c["props"].items():
        hb, ha = p["holder_before"], p["holder_after"]
        if ha == "MULTIPLE" or hb == "MULTIPLE":
            out.append(Discrepancy("PROP_DUPLICATED", "blocking", "props", pid, "holder", hb, ha,
                                   "one object is held by two characters at once"))
        elif applies("props_carried") and hb and ha and hb != ha and not _changed(c, f"prop:{pid}"):
            out.append(Discrepancy("INVALID_PROP_TRANSFER", "requires_repair", "props", pid, "holder", hb, ha,
                                   "the object changes hands across the cut without a planned hand-over"))
    if applies("lighting_continuous") and c["lighting"]["before"] and c["lighting"]["after"] \
            and c["lighting"]["before"] != c["lighting"]["after"] and not _may(c, "light"):
        out.append(Discrepancy("LIGHTING_SHIFT", "minor_acceptable", "lighting", ref, "lighting",
                               c["lighting"]["before"], c["lighting"]["after"],
                               "lighting wording differs inside one moment; acceptable if the direction and colour "
                               "match (judgment check)"))
    if applies("ambience_continuous") and c["audio"]["ambience_before"] != c["audio"]["ambience_after"] \
            and not c["audio"]["plan"]:
        out.append(Discrepancy("AMBIENCE_JUMP", "requires_repair", "audio", ref, "ambience",
                               c["audio"]["ambience_before"], c["audio"]["ambience_after"],
                               "background sound changes inside one moment without a planned audio transition"))
    if c["pending_actions"] and applies("pending_action") and cls not in ("cut_on_action", "same_scene_continuation"):
        out.append(Discrepancy("UNFINISHED_ACTION_ABANDONED", "requires_repair", "action", ref, "pending_action",
                               c["pending_actions"][0], cls, "an action left unfinished is not continued after the cut"))
    split = c["dialogue_boundary"]["line_split_across_cut"]
    if split and c["boundary_type"] == "shot" and not c["dialogue_boundary"]["continues_across_cut"]:
        out.append(Discrepancy("LINE_SPLIT_UNPLANNED", "blocking", "dialogue", ref, "line_ids", None, split,
                               "a line continues across the cut but the shot does not declare continues_across_cut"))
    if b.get("product", {}).get("appears") and not c["required_references"]:
        out.append(Discrepancy("PRODUCT_REFERENCE_MISSING", "blocking", "product", ref, "references",
                               reason="the product appears but no product reference is required"))
    return out


def check_plan(plan, ledger):
    """All planned-state checks. Returns (discrepancies, contracts, judgment_checks)."""
    out = []
    shots = {s["shot_id"]: s for s in plan.get("shots", [])}
    contracts = build_contracts(plan, ledger)
    for c in contracts:
        for d in check_contract(c, shots):
            d.where = c["contract_id"]
            out.append(d)
    ents = entities(plan)
    # dialogue order across the whole ad (missing / repeated / reordered lines)
    # lines the owner chose not to produce (plan excluded_lines naming an owner decision; same rule as validation.py)
    owner_excluded = {x.get("line_id") for x in plan.get("excluded_lines", []) or [] if isinstance(x, dict)
                      and str(x.get("owner_decision", "")).startswith("OD-") and str(x.get("reason", "")).strip()}
    ledger_ids = [l["line_id"] for l in spoken_lines(ledger) if l["line_id"] not in owner_excluded]
    planned = [l["line_id"] for s in sorted(shots.values(), key=lambda s: s.get("order", 0))
               for l in (s.get("audio") or {}).get("lines", []) if isinstance(l, dict)]
    dedup = []
    for i, lid in enumerate(planned):
        if dedup and dedup[-1] == lid:
            continue  # a line deliberately continuing across a cut
        dedup.append(lid)
    for lid in ledger_ids:
        if lid not in dedup:
            out.append(Discrepancy("DIALOGUE_MISSING", "blocking", "dialogue", lid, "line_id", lid, None,
                                   "a scripted line is never delivered"))
    for lid in {x for x in dedup if dedup.count(x) > 1}:
        out.append(Discrepancy("DIALOGUE_REPEATED", "blocking", "dialogue", lid, "line_id", lid, lid,
                               "a scripted line is delivered twice"))
    present = [x for x in dedup if x in ledger_ids]
    if present != [x for x in ledger_ids if x in present]:
        out.append(Discrepancy("DIALOGUE_REORDERED", "blocking", "dialogue", "script", "order", ledger_ids, present,
                               "lines are delivered out of script order"))
    # cause and effect: declared events must happen before shots that depend on them
    done = set()
    for s in sorted(shots.values(), key=lambda s: s.get("order", 0)):
        for e in s.get("requires_events") or []:
            if e not in done:
                out.append(Discrepancy("CAUSE_EFFECT_VIOLATION", "blocking", "cause_effect", s["shot_id"], "event", e,
                                       None, f"the shot reacts to '{e}', which has not happened yet"))
        done |= set(s.get("events_completed") or [])
    # product introduced before its established introduction
    intro = (plan.get("product") or {}).get("introduced_in_shot")
    if intro in shots:
        for s in shots.values():
            if (s.get("product") or {}).get("appears") and s.get("order", 0) < shots[intro].get("order", 0) \
                    and not str((s.get("product") or {}).get("early_appearance_reason", "")).strip():
                out.append(Discrepancy("PRODUCT_BEFORE_INTRODUCTION", "requires_repair", "chronology", s["shot_id"],
                                       "appears", intro, s["shot_id"],
                                       "the product is shown before its established introduction without a reason"))
    # permanent identity must not change; development may change only variable traits, never because of the product
    product_words = [p for p, v in ents["props"].items() if v["is_product"]] + ["product"] + [
        a for a in ents["products"]]
    for s in shots.values():
        for ch in (s.get("boundary") or {}).get("intentional_changes", []) or []:
            f = str(ch.get("field", ""))
            if f.startswith("identity:"):
                out.append(Discrepancy("PERMANENT_IDENTITY_CHANGE", "blocking", "identity", f.split(":", 1)[1], f,
                                       None, ch.get("to"), "permanent identity traits may never change; change a "
                                       "variable trait (grooming, posture, expression) with a narrative reason"))
            hit = _product_attributed(ch.get("reason"), product_words)
            if hit and f.split(":")[0] in ("grooming", "appearance", "state", "posture", "wardrobe"):
                out.append(Discrepancy("PRODUCT_ATTRIBUTED_CHANGE", "blocking", "claims", s["shot_id"], f, None,
                                       ch.get("reason"), f"a physical change is attributed to the product ('{hit}'); "
                                       "unsupported transformation claim (OD-005)"))
    for d in plan.get("character_development", []):
        hit = _product_attributed(d.get("reason_for_change"), product_words)
        if hit:
            out.append(Discrepancy("PRODUCT_ATTRIBUTED_CHANGE", "blocking", "claims", d.get("character_id", "?"),
                                   "reason_for_change", None, d.get("reason_for_change"),
                                   f"character development is attributed to the product ('{hit}')"))
        if not str(d.get("reason_for_change", "")).strip():
            out.append(Discrepancy("DEVELOPMENT_UNEXPLAINED", "requires_repair", "character", d.get("character_id", "?"),
                                   "reason_for_change", reason="a change in a character's state needs a narrative reason"))
    # audio: music authorization and voices
    music_ok = bool(((plan.get("audio_bible") or {}).get("music") or {}).get("authorized"))
    voices = {v["character_id"] for v in plan.get("voices", [])}
    for s in shots.values():
        m = str((s.get("audio") or {}).get("music", "")).lower()
        if m and not m.startswith("none") and not music_ok:
            out.append(Discrepancy("MUSIC_NOT_AUTHORIZED", "blocking", "approval", s["shot_id"], "music", None, m,
                                   "music is planned but the owner has not authorized music"))
        for l in (s.get("audio") or {}).get("lines", []):
            if l.get("speaker") not in voices:
                out.append(Discrepancy("VOICE_UNDEFINED", "requires_repair", "audio", l.get("speaker", "?"), "voice",
                                       reason="a speaking character has no voice definition"))
    for d in out:
        if not d.where and d.entity in shots:
            d.where = d.entity
    return out, contracts


__all__ = ["check_plan", "check_contract"]
