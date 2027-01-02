"""Least-destructive repair planning (item 17) for targeted regeneration (item 18).

Levels (lowest that can reasonably work wins):
    1  non-generative technical edit         (conform / re-encode, trim non-content edges)
    2  local audio or timing correction        (lower gain, A/V offset) -- never changes the spoken words
    3  local asset correction                  (proposed only; always needs the owner: it can mislead if misused)
    4  targeted regeneration of a shot/interval
    5  regeneration of a larger sequence (several shots)
    6  full segment regeneration (only when necessary)

Rules enforced here:
  * only CONFIRMED defects are repaired; suspected ones get a `needs_verification` plan (listen / look first);
  * approved footage is never repaired (the owner must reopen it first);
  * a replacement interval never splits a spoken line and snaps to shot boundaries; it is widened to the provider's
    documented minimum duration (Seedance 2.5: 4 s) instead of padding;
  * a cheap edit that would change spoken dialogue or cut into a line is refused;
  * a plan identical to a failed one is refused: the strategy must change;
  * every plan states the defect, footage replaced and preserved, rationale, references, continuity requirements,
    exact dialogue, expected cost and risks. Lessons are retrieved first (advisory).
"""

import hashlib
import json
import math
import re
from pathlib import Path

from ..errors import StudioError
from .. import db
from ..learning.store import is_production_root
from . import engine, media, shots
from .defects import DefectStore

LEVEL_NAMES = {1: "non-generative technical edit", 2: "local audio/timing correction", 3: "local asset correction",
               4: "targeted regeneration of a shot or interval", 5: "regeneration of a larger sequence",
               6: "full segment regeneration"}
FULL_FRACTION = 0.7
LINE_PAD = 0.12


def _strategy_fp(level, interval, mode, gen_seconds, checks):
    key = json.dumps([level, [round(x, 1) for x in interval or []], mode, gen_seconds, sorted(checks)])
    return hashlib.sha256(key.encode()).hexdigest()[:20]


def _registry(root, model):
    try:
        from ..revana import registry
        return registry, registry.load(root)
    except Exception:  # noqa: BLE001 - no registry in this studio: cost unknown
        return None, None


def _merge_close(cuts, gap=0.25):
    """Cuts closer than `gap` are one cut (a one-frame flash detected twice: Reunion SEG01 v5 5.958/6.000 s)."""
    out = []
    for c in sorted(cuts):
        if not out or c - out[-1] >= gap:
            out.append(c)
    return out


def _level_for(d, duration):
    c, chk = d["category"], d["check_id"]
    if chk == "static_third_party_mark":
        return 3, ("cover the static mark with its surroundings over its shot only (delogo); only with the owner's "
                   "decision naming this defect")
    if chk == "mirrored_screen_sides":
        # a shot filmed from the far side swaps two seated people's screen sides (Reunion SEG15 v4)
        return 1, ("mirror the named shots left-to-right (local; sound and lip movements untouched; never on a shot "
                   "with readable text, a logo or the product)")
    if chk == "week_card_missing":
        return 1, "overlay the script's on-screen card exactly (local text overlay; owner decision on week cards)"
    if chk == "phone_text_missing":
        return 1, "overlay the script's phone message on the blank banner exactly (local overlay; owner decision)"
    if chk == "lead_in_silence":
        # the plan opens straight on a reply but the take waits before the first word (Robert SEG08 v7: 1.1 s, GPT
        # MR-000016); the silent head holds no word or planned action
        return 1, "start the segment just before the first word (silent head trimmed; nothing spoken is cut; never pads)"
    if chk == "end_on_earlier_shot_moment":
        # the take's last seconds are unusable but an earlier moment is a complete ending (Robert SEG04 v12: the truck's
        # tailgate lettering after the gravel spray; the script's beat is 'tires on gravel', then CUT TO)
        return 1, "end the segment at the defect's start with a short audio fade (no dialogue after it; never pads)"
    if chk == "cut_unusable_interval":
        # a stretch inside a shot breaks the story or is dead (Reunion SEG01 v1: Earl's winded hands-on-knees pose;
        # an empty wide before Earl enters); the shot reads complete without it and no word lies inside
        return 1, "cut the unusable stretch out of its shot (no dialogue inside; nothing padded or retimed)"
    if c == "technical_properties":
        if chk in ("codecs",):
            return 1, "re-encode to the project format"
        if chk in ("resolution", "aspect_ratio"):
            return 1, "conform to the project format (only if no upscaling or cropping is needed; otherwise full)"
        if chk == "duration":
            return 1, "trim non-content edges if the extra time holds no dialogue or planned action; never pad"
        if chk in ("decode_integrity", "video_stream", "readable", "audio_stream", "timestamps_monotonic"):
            return 6, "the file itself is broken or lacks a stream: regenerate the segment"
        return 4, "regenerate the defective interval"
    if c == "audio_sync":
        if chk == "av_duration_match":
            return 2, "trim the audio tail to the video length (no words in the tail)"
        if chk == "clipping":
            return 4, "clipped speech cannot be repaired by lowering gain; regenerate the affected lines"
        if chk == "audio_has_content":
            return 6, "the segment has no usable sound"
        if chk == "unscripted_syllable_unreadable_lips":
            return 2, ("lower the short unscripted syllable to the background level (the speaker's lips are not readable "
                       "in this shot; the scripted words are untouched)")
        if chk == "unheard_talk_audible":
            # the script stages talk that is never heard (Robert L172 'We don't hear the words'): the picture is right,
            # only the voice must go (Robert SEG25 v1: 'let me do it' audible for 0.8 s)
            return 2, ("lower the audible words of the planned unheard talk to the background level (the script says "
                       "the words are not heard; no scripted line exists there; the picture is untouched)")
        if chk == "sound_cue_before_action":
            return 2, ("move the cue's own audio to start right after the action that causes it, filling its old place "
                       "with the background from the same take (no words touched, nothing synthesised)")
        if chk == "join_level_jump":
            return 2, ("ramp the background level across the join over the silent stretch after it (lowers only, "
                       "no words touched)")
        return 4, "regenerate the interval"
    if c == "script_adherence":
        if chk == "dialogue_runs_beyond_segment":
            return 6, "the line does not fit in the segment: a planning conflict for the owner (never cut the line)"
        return 4, "regenerate the smallest interval containing the whole affected line(s), exact ledger text"
    return 4, "regenerate the defective interval"


def _expand(a, b, *, lines, cuts, planned, duration, min_seconds, single_shot=False):
    """Widen [a, b]: whole lines, then shot boundaries, then the provider minimum.

    single_shot: never widen into a neighbouring shot to reach the provider minimum (the owner asked for this shot
    only); the caller generates the minimum and keeps only the shot's own length (Robert SEG09 S044, 2.83 s)."""
    steps = []
    changed = True
    while changed:
        changed = False
        for ln in lines:
            if ln.get("start") is None:
                continue
            # a word-timing smear of a few frames across a detected hard cut (Robert SEG05: 'were...' timed to 5.68 s,
            # audibly over by 5.56 s, cut at 5.625 s) does not pull the neighbouring shot into the repair
            at_a = any(abs(a - c) <= 0.05 for c in cuts)
            at_b = any(abs(b - c) <= 0.05 for c in cuts)
            if (at_a and ln["start"] < a and 0 < ln["end"] - a < 0.15) or \
                    (at_b and ln["end"] > b and 0 < b - ln["start"] < 0.15):
                continue
            # a line that begins after a hard cut at b (or ends before one at a) belongs to the neighbouring shot: the
            # safety pad never drags it across the cut (Robert SEG09: L082 at 2.92 s, cut at 2.833 s)
            if (at_b and ln["start"] >= b - 1e-6) or (at_a and ln["end"] <= a + 1e-6):
                continue
            # at a detected hard cut the cut itself is the boundary: no safety pad on that side, and a line INSIDE the
            # interval whose timing smears less than 0.15 s past the cut stays inside (Robert SEG05 v13: L056 timed to
            # 18.29 s + pad crossed the 18.375 s cut and turned a one-shot repair into a full take)
            s = ln["start"] - (0 if at_a else LINE_PAD)
            e = ln["end"] + (0 if at_b else LINE_PAD)
            if at_b and ln["start"] >= a and b < e < b + 0.15:
                e = b
            if at_a and ln["end"] <= b and a - 0.15 < s < a:
                s = a
            if s < b and e > a and (s < a or e > b):
                a, b = min(a, s), max(b, e)
                changed = True
                steps.append(f"widened to keep line {ln['line_id']} whole")
    # the footage's actual cuts win: a planned boundary is only used where no detected cut lies near it (a join at a
    # planned time that the generator moved would fall mid-shot, e.g. planned 17.0 s vs actual cut 16.54 s)
    near = 0.75
    bounds = sorted({0.0, duration} | {c for c in cuts} | {p for p in planned if all(abs(p - c) > near for c in cuts)})
    # a PLANNED boundary that falls inside a spoken line is not a usable join (the take merged two planned shots there;
    # Skeleton SEG03 v2: planned 14.4 s inside L015 forced a full retake): skip it for the next boundary out
    def _splits(x):
        return x not in cuts and any(ln.get("start") is not None and ln["start"] + 0.05 < x < ln["end"] - 0.05
                                     for ln in lines)
    # a cut within ~1 frame of the defect edge IS its boundary (eli5 SEG01: defect at 20.83, cut at 20.833 snapped back
    # to 19.21 and would have thrown away the good S010)
    lo = max([x for x in bounds if x <= a + 0.05 and not _splits(x)], default=0.0)
    hi = min([x for x in bounds if x >= b - 0.05 and not _splits(x)], default=duration)
    if (lo, hi) != (a, b):
        steps.append(f"snapped to shot boundaries {lo:.2f}-{hi:.2f}s")
    a, b = lo, hi
    # a 1 ms tolerance: a shot of exactly the minimum (14.042-18.042 s) must not read as 3.9999999 s and pull in the
    # previous good shot (Robert SEG04 v3 RP-000049)
    if single_shot and b - a < min_seconds - 1e-3:
        steps.append(f"single shot {a:.2f}-{b:.2f}s: generate the {min_seconds}s provider minimum and keep only the "
                     "shot's own length (never widened into a neighbouring shot)")
    # an interval that runs to the segment end is never widened for the minimum: the splice keeps the whole generated
    # tail, so the generation itself meets the minimum (Reunion SEG23: 25.29 s-end, 3.75 s, pulled in the edited S113B)
    to_end = b >= duration - 1e-3
    if to_end and b - a < min_seconds - 1e-3:
        steps.append(f"runs to the segment end: generate at least the {min_seconds}s provider minimum and keep it whole "
                     "(never widened into the previous shot)")
    while not single_shot and not to_end and b - a < min_seconds - 1e-3 and (a > 0 or b < duration):
        left = max([x for x in bounds if x < a - 1e-6], default=None)
        right = min([x for x in bounds if x > b + 1e-6], default=None)
        if right is not None and (left is None or right - b <= a - left):
            b = right
        elif left is not None:
            a = left
        steps.append(f"widened to the next shot boundary to reach the {min_seconds}s provider minimum")
    if b - a < min_seconds and not single_shot and not to_end:
        steps.append("the whole segment is shorter than the provider minimum")
    for ln in lines:   # final guarantee: no line is split (a sub-0.15 s timing smear across a detected cut is not a split)
        if ln.get("start") is None:
            continue
        if (any(abs(a - c) <= 0.05 for c in cuts) and ln["start"] < a and 0 < ln["end"] - a < 0.15) or \
                (any(abs(b - c) <= 0.05 for c in cuts) and ln["end"] > b and 0 < b - ln["start"] < 0.15):
            continue
        if ln["start"] < b and ln["end"] > a and (ln["start"] < a - 1e-6 or ln["end"] > b + 1e-6):
            return None, steps + [f"cannot avoid splitting line {ln['line_id']}"]
    return (round(a, 3), round(b, 3)), steps


SMEAR_MAX_S = 0.5        # longest word-timing overhang across a detected cut that may be measured as silence
SMEAR_FLOOR_DB = -30.0   # the overhang must stay below this level...
SMEAR_BELOW_PEAK_DB = 15.0  # ...and at least this far below the line's own loudest 50 ms
SMEAR_OVERLAP_MAX_S = 2.0   # longest measured-silent gap between the previous line's end and a cut, for a smeared head
SMEAR_GAP_MIN_S = 0.25      # a pause at least this long right before a cut separates two abutting lines


def clamp_timing_smears(lines, cuts, levels, step=0.05):
    """Clamp a line's recorded start/end to a detected cut when the part across the cut is measured silence.

    Word timings from transcription can run past a hard cut (Robert SEG09 v3: "can't" timed to 12.08 s, audio at room
    tone from 11.7 s, cut at 11.83 s; a phantom "I" at 14.22 s in room tone attached to the next line). Only a short
    overhang (<= SMEAR_MAX_S) whose loudest 50 ms window is below SMEAR_FLOOR_DB and SMEAR_BELOW_PEAK_DB under the line's
    own peak is clamped; anything audible stays, so a real word across a cut still widens the repair."""
    if not levels:
        return lines, []

    def peak(a, b):
        i, j = int(max(0.0, a) / step), int(b / step) + 1
        seg = levels[i:j]
        return max(seg) if seg else None

    def silent_run_before(t):
        """Seconds of measured silence (below SMEAR_FLOOR_DB) immediately before t."""
        i, n = int(t / step) - 1, 0
        while i >= 0 and levels[i] < SMEAR_FLOOR_DB:
            n += 1
            i -= 1
        return n * step

    def abuts(ln):
        return any(o is not ln and o.get("end") is not None and abs(o["end"] - ln["start"]) <= 0.15 for o in lines)

    out, notes = [], []
    for ln in lines:
        s, e = ln.get("start"), ln.get("end")
        if s is None or e is None:
            out.append(ln)
            continue
        top = peak(s, e)
        new_s, new_e = s, e
        # the end of another line inside this line's head: a first word smeared back over the previous speaker's line
        # (Robert SEG13 v11: Jennifer's "Tell" timed from 6.8 s, inside Robert's "me?", but heard from 8.5 s)
        others = [o.get("end") for o in lines if o is not ln and o.get("end") is not None and s < o["end"] < e]
        for c in cuts:
            if s < c < e:
                prev_end = max([x for x in others if x < c], default=None)
                head = s if prev_end is None else prev_end
                # a head before the cut: the aligner gives the pause between two lines to the next line (Robert SEG13 v11:
                # L109 from 7.18 s, cut 7.875 s, her speech from 8.5 s), so a measured-silent head may be up to 2 s
                if 0 < c - head <= SMEAR_OVERLAP_MAX_S:
                    p = peak(head, c)
                    if p is not None and top is not None and p < SMEAR_FLOOR_DB and p <= top - SMEAR_BELOW_PEAK_DB:
                        new_s = max(new_s, c)
                    elif abuts(ln) and silent_run_before(c) >= SMEAR_GAP_MIN_S and top is not None \
                            and peak(c, e) is not None and peak(c, e) >= top - 3.0 \
                            and any(o is not ln and o.get("end") is not None
                                    and abs(o["end"] - (c - silent_run_before(c))) <= 0.3 for o in lines):
                        # the line directly follows another, and the audio right before the cut is a measured pause:
                        # the sound before that pause is the previous line's last word (Robert SEG13 v11: the aligner ends
                        # L109 at 12.7 s, her "pretty?" runs to 12.88 s, a pause, the cut at 13.458 s, then L111)
                        new_s = max(new_s, c)
                if 0 < e - c <= SMEAR_MAX_S:      # tail after the cut
                    p = peak(c, e)
                    if p is not None and top is not None and p < SMEAR_FLOOR_DB and p <= top - SMEAR_BELOW_PEAK_DB:
                        new_e = min(new_e, c)
        if (new_s, new_e) != (s, e) and new_s < new_e:
            notes.append(f"line {ln.get('line_id')} timing {s:.2f}-{e:.2f}s clamped to {new_s:.2f}-{new_e:.2f}s: "
                         f"the part across the cut is measured silence")
            ln = dict(ln, start=new_s, end=new_e)
        out.append(ln)
    return out, notes


def plan_repairs(studio, project, index, defect_uids=None, *, synthetic=None, single_shot=False, seen_cuts=(),
                 picture_only=False):
    # picture_only: the repair replaces the picture and keeps the take's own sound (Revana edit mode), so a spoken line
    # never widens it (Reunion SEG11: a lens look in one 1.9 s shot of a line that runs to the end of the take)
    # seen_cuts: hard cuts confirmed from frames that scdet scored under its threshold (two angles with the same
    # background: Reunion SEG10 v2, cut at 2.833 s scored 0.14)
    seg = studio.segments.get(project, index)
    from ..segments import APPROVED
    ver = studio.segments.version(seg, seg.current_version)
    summary = engine.latest_summary(studio, project, index, seg.current_version)
    if summary is None:
        raise media.InspectionError("NOT_INSPECTED", "inspect the current version before planning repairs")
    proj, plan, ledger = engine.project_records(studio.root, project)
    synthetic = bool(proj.get("synthetic")) if synthetic is None else synthetic
    ds = DefectStore(studio)
    defects = [ds.get(u) for u in defect_uids] if defect_uids else \
        [d for d in ds.list(project, index, seg.current_version, status="open") if d["severity"] != "acceptable_variation"]
    if not defects:
        return []
    info = summary["technical"]["info"]
    duration = info["video"]["duration"] or info["duration"]
    fps = info["video"]["fps"] or 24.0
    lines = summary["dialogue"].get("lines", [])
    cuts = [c["t"] for c in summary["shots"]["detected_cuts"]]
    cuts = sorted(set(cuts) | {round(float(c), 3) for c in seen_cuts}
                  | set(_lineage_joins(studio, project, index, seg.current_version, duration, cuts)))
    cuts = _merge_close(cuts)
    smear_notes = []
    try:
        from .audio import windows_db
        path = engine.locate(studio, project, index)[2]
        detected = [c["t"] for c in summary["shots"]["detected_cuts"]]
        lines, smear_notes = clamp_timing_smears(lines, detected, windows_db(media.pcm_mono(path, 8000), 8000, 50))
    except (media.InspectionError, OSError, ValueError, TypeError):
        smear_notes = []
    # pre-recorded narration (segments[].audio_slice): the take's own sound is discarded in the edit, so a picture
    # repair is never widened to keep a spoken line whole (eli5 SEG01 S013: a line across the 22.29 s cut)
    if picture_only or any(g.get("index") == index and g.get("audio_slice") for g in (plan or {}).get("segments", [])):
        lines, smear_notes = [], []
    windows = shots.planned_windows(plan, index)
    planned = [w["start"] for w in windows[1:]]
    # when the detected cuts give exactly as many shots as the plan has, the real shots ARE the planned shots in order:
    # use their real windows, so a repair of one real shot never pulls in a neighbour whose planned window drifted into
    # it (Robert SEG04 v3: an S019 repair also listed S020 and ended in the truck)
    if windows and len(cuts) + 1 == len(windows):
        edges = [0.0] + sorted(cuts) + [duration]
        windows = [dict(w, start=edges[i], end=edges[i + 1]) for i, w in enumerate(windows)]
    model = (proj.get("settings") or {}).get("video_model", "seedance-2.5")
    regmod, reg = _registry(studio.root, model)
    dmin = 4
    if reg and model in reg.get("models", {}):
        dmin = reg["models"][model]["fields"]["duration"]["min"]
    led = {ln["line_id"]: ln for ln in ledger.get("lines", [])}
    groups = []
    for d in defects:
        if d["segment_index"] != index or d["version_no"] != seg.current_version:
            raise media.InspectionError("WRONG_VERSION", f"{d['uid']} belongs to another segment version")
        level, why = _level_for(d, duration)
        a, b = d["start_s"], d["end_s"]
        if a is None or b is None:
            if level in (4, 5):
                ids = set(d["line_ids"])
                spans = [ln for ln in lines if ln["line_id"] in ids and ln.get("start") is not None]
                a, b = (min(x["start"] for x in spans), max(x["end"] for x in spans)) if spans else (0.0, duration)
            else:
                a, b = 0.0, duration
        groups.append({"defects": [d], "level": level, "why": [why] + smear_notes, "interval": [a, b],
                       "single_shot": bool(single_shot), "picture_only": bool(picture_only)})
    # several far-side shots of one take are mirrored in ONE re-encode, each over its own window (Reunion SEG16 v1)
    mir = [g for g in groups if g["defects"][0]["check_id"] == "mirrored_screen_sides"]
    if len(mir) > 1:
        groups = [g for g in groups if g not in mir] + [dict(
            mir[0], defects=[d for g in mir for d in g["defects"]], why=mir[0]["why"],
            interval=[min(g["interval"][0] for g in mir), max(g["interval"][1] for g in mir)])]
    # merge overlapping generative groups
    merged = []
    conf = lambda g: g["defects"][0]["verification"] == "confirmed"  # noqa: E731
    for g in sorted(groups, key=lambda g: (not conf(g), g["level"] < 4, g["interval"][0])):
        if merged and g["level"] >= 4 and merged[-1]["level"] >= 4 and conf(g) == conf(merged[-1]) and                 g["interval"][0] <= merged[-1]["interval"][1]:
            m = merged[-1]
            m["defects"] += g["defects"]
            m["level"] = max(m["level"], g["level"])
            m["why"] += g["why"]
            m["interval"] = [min(m["interval"][0], g["interval"][0]), max(m["interval"][1], g["interval"][1])]
        else:
            merged.append(g)
    out = []
    for g in merged:
        out.append(_store_plan(studio, project, index, seg, ver, g, duration=duration, fps=fps, lines=lines, cuts=cuts,
                               planned=planned, windows=windows, dmin=dmin, regmod=regmod, reg=reg, model=model,
                               led=led, plan=plan, approved=(seg.state == APPROVED), synthetic=synthetic,
                               summary=summary))
    return out


def _store_plan(studio, project, index, seg, ver, g, *, duration, fps, lines, cuts, planned, windows, dmin, regmod, reg,
                model, led, plan, approved, synthetic, summary):
    defects = g["defects"]
    level = g["level"]
    status, blockers, steps = "proposed", [], []
    a, b = g["interval"]
    single = bool(g.get("single_shot"))
    if level in (4, 5):
        iv, steps = _expand(a, b, lines=lines, cuts=cuts, planned=planned, duration=duration, min_seconds=dmin,
                            single_shot=single)
        if iv is None:
            level, iv = 6, (0.0, duration)
        a, b = iv
        in_one = [w for w in windows if w["start"] < b - 1e-6 and w["end"] > a + 1e-6]
        # the real cuts decide when the footage has a different shot count than the plan (Reunion SEG01 v27: a repair
        # merged two planned shots into one continuous take; the planned windows then overlap the next shot)
        if single and len(in_one) != 1 and cuts and not any(a + 0.05 < c < b - 0.05 for c in cuts):
            in_one = in_one[:1]
        if single and len(in_one) != 1:
            blockers.append(f"single-shot repair needs exactly one shot in {a:.2f}-{b:.2f}s (found {len(in_one)})")
            status = "blocked"
        # a picture-only edit (Revana edit mode, the take itself is the reference) stays an interval repair even when it
        # covers most or all of the segment: a full regeneration would re-stage everything (Reunion SEG24 RP-000651:
        # a whole-scene shirt-colour edit was sent as a new 26 s generation, 728 credits)
        edit_ok = g.get("picture_only") and b - a <= 30 + 1e-6
        if (b - a >= FULL_FRACTION * duration and not edit_ok) or (b - a < dmin and not single and b < duration - 1e-3):
            level = 6
            steps.append("the interval covers most of the segment (or the segment is below the provider minimum): "
                         "full regeneration")
        else:
            in_shots = [w for w in windows if w["start"] < b - 1e-6 and w["end"] > a + 1e-6]
            level = 5 if len(in_shots) > 1 else 4
    if level == 6:
        a, b = 0.0, duration
    if level == 2 and any(d["check_id"] == "join_level_jump" for d in defects):
        # the ramp lives in the silence after the join: end it before the first spoken line inside it
        first = min((ln["start"] for ln in lines if ln.get("start") is not None and a < ln["start"] < b), default=None)
        if first is not None:
            b = round(first - 0.1, 3)
            steps.append(f"ramp ends at {b:.2f}s, 0.1 s before the first spoken line")
    move_to = None
    if level == 2 and any(d["check_id"] == "sound_cue_before_action" for d in defects):
        # where the cue belongs: the defect's expected text names it ("... starts at 10.55 s")
        m = re.search(r"starts at (\d+(?:\.\d+)?) ?s", " ".join(d.get("expected") or "" for d in defects))
        if not m:
            blockers.append("the defect does not say where the cue belongs ('starts at X s' in expected)")
            status = "blocked"
        else:
            move_to = float(m.group(1))
            n = b - a
            talk = [ln["line_id"] for ln in lines if ln.get("start") is not None and any(
                ln["start"] < y and ln["end"] > x for x, y in ((a, b), (move_to, move_to + n)))]
            if talk or move_to < b or move_to + n > duration:
                blockers.append("the move would touch spoken words or leave the clip (refused)")
                status = "blocked"
            else:
                steps.append(f"cue {a:.2f}-{b:.2f}s moves to {move_to:.2f}-{move_to + n:.2f}s; its old place gets "
                             "that stretch's background")
    exp_d = (summary["technical"].get("expect") or {}).get("duration")
    if level in (1, 2) and any(d["check_id"] == "duration" for d in defects) and exp_d and any(
            ln.get("end") is not None and ln["end"] > exp_d for ln in lines):
        blockers.append("the trimmed region contains spoken words: a trim would change the dialogue (refused)")
        status = "blocked"
    # each mirrored defect keeps its own window; "keep text x= y= w= h=" in its expected text names a still patch of
    # readable text (original-frame pixels) that is flipped back in place
    mirror = sorted(({"interval": [d["start_s"], d["end_s"]], "keep_text": [[int(v) for v in m.groups()] for m in re.finditer(
        r"keep text x=(\d+) y=(\d+) w=(\d+) h=(\d+)", d.get("expected") or "")]} for d in defects
        if d["check_id"] == "mirrored_screen_sides" and d["start_s"] is not None), key=lambda w: w["interval"][0])
    cover_region = None
    if level == 3:
        uids = [d["uid"] for d in defects]
        m = re.search(r"cover region x=(\d+) y=(\d+) w=(\d+) h=(\d+)", " ".join(d.get("expected") or "" for d in defects))
        if (all(d["check_id"] == "static_third_party_mark" for d in defects) and m
                and _owner_allows_cover(studio.root, uids)):
            cover_region = [int(v) for v in m.groups()]
            steps.append(f"owner decision covers {', '.join(uids)}: cover region {cover_region} over {a:.2f}-{b:.2f}s")
        else:
            blockers.append("local asset corrections always need the owner's decision (risk of misleading visuals)")
            status = "blocked"
    card = None
    if level == 1 and any(d["check_id"] == "week_card_missing" for d in defects):
        # the script's ON-SCREEN TEXT line, overlaid exactly by a local edit, only under an active owner decision
        # (Robert OD-037: 'WEEK 1 on 23, WEEK 4 on 24'); the text always comes from the locked ledger, never typed
        m = re.search(r"card (L\d+)", " ".join(d.get("expected") or "" for d in defects))
        ln = led.get(m.group(1)) if m else None
        txt = str((ln or {}).get("text") or "")
        if not (ln and txt.upper().startswith("ON-SCREEN TEXT:")):
            blockers.append("the defect must name the script's ON-SCREEN TEXT line ('card Lnnn' in expected)")
            status = "blocked"
        elif not _owner_allows_cards(studio.root):
            blockers.append("on-screen cards need the owner's decision (topic on_screen_week_cards)")
            status = "blocked"
        else:
            exp = " ".join(d.get("expected") or "" for d in defects)
            my = re.search(r"\by=(0\.\d+)", exp)
            mv = re.search(r"\bfrom v(\d+)\b", exp)
            card = {"line_id": ln["line_id"], "text": txt.split(":", 1)[1].strip(), "start": a, "end": b,
                    **({"y_frac": float(my.group(1))} if my else {}), **({"from_version": int(mv.group(1))} if mv else {})}
            steps.append(f"overlay '{card['text']}' ({ln['line_id']}) at {a:.2f}-{b:.2f}s, exact text, picture otherwise untouched")
    phone = None
    if level == 1 and any(d["check_id"] == "phone_text_missing" for d in defects):
        # a message on a phone screen the script spells out (Robert L202), set on the generated blank banner; sender and
        # message must both be words of that ledger line, and an active owner decision must ask for it
        exp = " ".join(d.get("expected") or "" for d in defects)
        m = re.search(r"phone (L\d+) sender=(.+?) message=(.+?) at x=(\d+) y=(\d+) angle=(-?[\d.]+) box=(\d+)x(\d+)", exp)
        ln = led.get(m.group(1)) if m else None
        flat = " ".join(str((ln or {}).get("text") or "").replace('"', " ").split())
        if not (m and ln and m.group(2).strip() in flat and m.group(3).strip() in flat):
            blockers.append("the defect must name the ledger line and quote its sender and message exactly "
                            "('phone Lnnn sender=.. message=.. at x= y= angle= box=WxH')")
            status = "blocked"
        elif not _owner_allows_cards(studio.root, "on_screen_phone_text"):
            blockers.append("phone text needs the owner's decision (topic on_screen_phone_text)")
            status = "blocked"
        else:
            phone = {"line_id": ln["line_id"], "sender": m.group(2).strip(), "message": m.group(3).strip(),
                     "center": [int(m.group(4)), int(m.group(5))], "angle": float(m.group(6)),
                     "box": [int(m.group(7)), int(m.group(8))], "start": a, "end": b}
            steps.append(f"set '{phone['sender']}: {phone['message']}' ({ln['line_id']}) on the phone banner at "
                         f"{a:.2f}-{b:.2f}s, exact text, picture otherwise untouched")
    unconfirmed = [d["uid"] for d in defects if d["verification"] != "confirmed"]
    if unconfirmed:
        status = "needs_verification"
    if approved:
        status = "blocked"
        blockers.append("the segment is approved: approved footage is never repaired unless the owner reopens it")
    shots_in = [w["shot_id"] for w in windows if w["start"] < b - 1e-6 and w["end"] > a + 1e-6] if level >= 4 else []
    # shots the defects name win over planned windows that drifted (Reunion SEG09 RP-000486: 19.2-21.2 s is S046 in the
    # footage, but the planned windows said S046B/S046C and the take showed the grin, not the layup)
    named = [w["shot_id"] for w in windows if any(w["shot_id"] in (d.get("shot_ids") or []) for d in defects)]
    if level >= 4 and named:
        # ...but an interval widened to keep a spoken line whole keeps every shot of that line, and the silent shots
        # between them: the named shots alone would drop the line's other parts from the prompt (Reunion SEG12
        # RP-000511: S056B/S056C named, 1.5-14.5 s re-taken, L075's first and last sentences were never spoken)
        _pl = {s["shot_id"]: {x.get("line_id") for x in ((s.get("audio") or {}).get("lines") or [])} for s in plan["shots"]}
        _nl = set().union(*[_pl.get(n, set()) for n in named])
        _keep = [i for i, x in enumerate(shots_in) if x in named or (_pl.get(x, set()) & _nl)]
        if any(shots_in[i] in named for i in _keep) and len(_keep) > len(named):
            shots_in = shots_in[_keep[0]:_keep[-1] + 1]
        else:
            shots_in = named
    def _grazes(ln):   # a sub-0.15 s timing smear across a detected cut belongs to the neighbouring shot
        return (any(abs(a - c) <= 0.05 for c in cuts) and ln["start"] < a and 0 < ln["end"] - a < 0.15) or \
            (any(abs(b - c) <= 0.05 for c in cuts) and ln["end"] > b and 0 < b - ln["start"] < 0.15)
    line_ids = [ln["line_id"] for ln in lines if ln.get("start") is not None and ln["start"] < b and ln["end"] > a
                and not _grazes(ln)]
    # a defect may name a neighbouring line (a repeated word sits BETWEEN two lines); a line whose measured timing lies
    # wholly outside the interval is not regenerated, or the replacement would say it a second time (Robert SEG02 v5)
    timed = {ln["line_id"]: ln for ln in lines if ln.get("start") is not None}
    for d in defects:
        line_ids += [x for x in d["line_ids"] if x not in line_ids and x not in timed]
    if level >= 4:
        def _shot_lines(sid):
            return [x.get("line_id") for x in ((plan_shot.get(sid, {}).get("audio") or {}).get("lines") or [])]
        plan_shot = {s["shot_id"]: s for s in plan["shots"]}
        # planned windows overlap real cuts: a shot whose scripted lines all lie outside is context, not content
        # pre-recorded narration (audio_slice): nobody speaks in the footage, so lines never decide a shot's scope
        prerec = g.get("picture_only") or any(g.get("index") == index and g.get("audio_slice") for g in plan.get("segments", []))
        if not prerec:
            shots_in = [s for s in shots_in if not _shot_lines(s) or any(l in line_ids for l in _shot_lines(s))]
    gen_seconds = math.ceil((b - a) - 1e-6) if level in (4, 5) else (math.ceil(duration - 1e-6) if level == 6 else 0)
    if single and level in (4, 5):
        gen_seconds = max(gen_seconds, dmin)   # the splice keeps only the first (b - a) s: trim_to_seconds
    shot_objs = {s["shot_id"]: s for s in plan["shots"]}
    to_end = level in (4, 5) and b >= duration - 1e-3
    if to_end:
        # nothing follows the replacement, so it is never trimmed (replace keeps the full tail): give it the planned
        # length of its shots instead of squeezing their dialogue into the old interval (Robert SEG02 review v27 F-O1)
        def _lids(s):
            return [x.get("line_id") for x in ((shot_objs.get(s, {}).get("audio") or {}).get("lines") or [])]
        # only shots whose lines are in the replacement (a context shot overlapping the cut is dropped from the prompt)
        planned_s = sum(float((shot_objs.get(s, {}).get("timing") or {}).get("estimated_seconds") or 0) for s in shots_in
                        if prerec or not _lids(s) or any(lid in line_ids for lid in _lids(s)))
        cap = 30   # Seedance 2.5: whole seconds 4-30 (config/providers/revana.json)
        if planned_s >= dmin and math.ceil(planned_s - 1e-6) != gen_seconds:
            # nothing follows, so the planned length decides in both directions (longer: no squeezing; shorter: no
            # slack after the last line - review CR33-01)
            gen_seconds = min(cap, math.ceil(planned_s - 1e-6))
            steps.append(f"runs to the segment end: generate the planned {gen_seconds}s, not the old interval")
    on_cut = lambda t: any(abs(t - c) <= 0.05 for c in cuts)  # noqa: E731
    start_on_cut = level in (4, 5) and a > 0 and on_cut(a)
    end_on_cut = level in (4, 5) and b < duration - 1e-3 and on_cut(b)
    est, why = None, "no paid generation (local edit)"
    if level >= 4:
        if regmod and reg and model in reg.get("models", {}):
            res = str((engine.project_records(studio.root, project)[0].get("settings") or {}).get("resolution", "480p"))
            est, why = regmod.estimate_video_credits(reg, model, resolution=res.lower(), duration=gen_seconds,
                                                     today=studio.now().date())
        else:
            why = "no verified provider registry in this studio: cost unknown (the budget guard blocks unknown costs)"
    mode = "local" if level <= 3 else ("full_segment" if level == 6 else "interval")
    checks = [d["check_id"] for d in defects]
    fp = _strategy_fp(level, [a, b], mode, gen_seconds, checks)
    # the same strategy on OTHER shots is a different strategy (Reunion SEG09: RP-000486 re-took the wrong shots)
    failed = next((r for r in studio.conn.execute(
        "SELECT uid, plan_json FROM repair_plans WHERE project=? AND segment_index=? AND strategy_fingerprint=? AND "
        "status IN ('failed','unresolved')", (project, index, fp))
        if (json.loads(r["plan_json"] or "{}").get("shots") or shots_in) == shots_in), None)
    if failed:
        status = "blocked"
        blockers.append(f"identical strategy already failed ({failed['uid']}); change the strategy (wider interval, "
                        "different references or level) instead of repeating it")
    try:
        from ..learning.retrieval import RetrievalContext, retrieve
        ctx = RetrievalContext(stage="selective_repair", project=project,
                               defect_categories=tuple(sorted({d["category"] for d in defects})),
                               repair_task=LEVEL_NAMES[level])
        lessons = [{"uid": x["uid"], "statement": x.get("statement"), "status": x.get("status")}
                   for x in retrieve(studio.learning, ctx, record=False).get("lessons", [])]
    except Exception as e:  # noqa: BLE001
        lessons = [{"error": f"lesson retrieval failed: {e}"}]
    first_planned = shot_objs[shots_in[0]].get("boundary", {}).get("first_state", "as planned") if shots_in else "as planned"
    last_planned = shot_objs[shots_in[-1]].get("boundary", {}).get("last_state", "as planned") if shots_in else "as planned"
    # a join on a detected hard cut is not a continuation: the attached boundary frame shows the shot on the OTHER side
    # of the cut (moment, light, seating), and the replacement opens/ends on its own planned framing (review CR27-01)
    # across a time jump nothing before the cut may carry over: no boundary frame is attached at all (Robert SEG25: the
    # night-bed frame would have carried sleepwear and lamp light into the Week 6 stairs)
    tin = next((t for t in plan.get("transitions", []) if shots_in and t.get("to_shot") == shots_in[0]), {})
    start_time_jump = bool(start_on_cut and (tin.get("story_time_advances") or tin.get("kind") in
                                             ("time_jump", "time_compression", "establishing")))
    if start_time_jump:
        start_state = (f"a time jump at {a:.2f}s: open directly on the first planned shot at its own time and place, "
                       f"keeping nothing from before the cut (no wardrobe, light, place or grooming): {first_planned}")
    elif start_on_cut:
        start_state = (f"a hard cut away from the attached frame at {a:.2f}s (do not continue or repeat that shot); "
                       f"open directly on the first planned shot: {first_planned}")
    elif a > 0:
        start_state = f"exactly the frame at {a:.2f}s of the current footage (attached)"
    else:
        start_state = first_planned
    if end_on_cut:
        end_state = (f"end on the last planned shot ({last_planned}); a hard cut then follows to the attached frame "
                     f"at {b:.2f}s, which is not part of this replacement")
    elif b < duration - 1e-3:
        end_state = f"exactly the frame at {b:.2f}s of the current footage (attached)"
    else:
        end_state = last_planned
    body = {
        "defects": [{"uid": d["uid"], "category": d["category"], "check": d["check_id"], "description": d["description"],
                     "verification": d["verification"], "severity": d["severity"]} for d in defects],
        "level": level, "level_name": LEVEL_NAMES[level], "rationale": g["why"] + steps,
        "footage_replaced": [a, b] if level >= 4 else ("whole file re-encoded/edited" if level <= 2 else None),
        "interval": [a, b],
        **({"move_to": move_to} if move_to is not None else {}),
        **({"cover_region": cover_region} if cover_region else {}),
        **({"mirror": mirror} if mirror else {}),
        **({"card": card} if card else {}),
        **({"phone": phone} if phone else {}),
        "footage_preserved": [x for x in ([0.0, a], [b, duration]) if x[1] - x[0] > 1e-3] if level in (4, 5) else ([] if level == 6 else "all content"),
        "shots": shots_in, "picture_only": bool(g.get("picture_only")), "exact_dialogue": [{"line_id": x, "speaker": led.get(x, {}).get("speaker"),
                                               "text": led.get(x, {}).get("text")} for x in line_ids],
        "continuity": {"start_state": start_state, "end_state": end_state, "start_on_cut": start_on_cut,
                       "start_time_jump": start_time_jump,
                       "end_on_cut": end_on_cut,
                       "requirements": ["same characters, identity, wardrobe, grooming as the surrounding footage",
                                        "same lighting, environment, camera style and animation style",
                                        "both joins inspected after the repair (visual, audio, words)"]},
        "references": ["approved identity/product references from the segment brief (never dropped)",
                       "boundary frames extracted from the current footage"] if level in (4, 5) else
                      (["the segment's normal continuity brief"] if level == 6 else []),
        "audio": {"ambience": sorted({str(shot_objs[s].get("audio", {}).get("ambience")) for s in shots_in}),
                  "voices": "same voices as the surrounding footage (verified by a person after the repair)"},
        "provider": {"model": model, "generate_seconds": gen_seconds, "trim_to_seconds": round(b - a, 3)
                     if level in (4, 5) else None, "min_seconds": dmin},
        "estimate": est, "estimate_note": why,
        "risks": (["new boundary discontinuity at either join", "identity or voice drift in the replacement",
                   "the generated action may not fit the interval exactly (the surplus is trimmed from the end)",
                   "the provider may not follow the boundary frames precisely (unverified capability)"] if level in (4, 5)
                  else ["all footage of the segment changes; previously acceptable parts may get new defects"]
                  if level == 6 else ["re-encoding causes a small generational quality loss (measured afterwards)"]),
        "lessons": lessons, "blockers": blockers, "status": status,
        "unconfirmed_defects": unconfirmed,
        "verification_needed": ("listen/look at the suspected interval(s) and confirm or reject the defect(s) first"
                                if unconfirmed else None)}
    if synthetic and is_production_root(studio.root):
        raise media.InspectionError("SYNTHETIC_IN_PRODUCTION", "synthetic plans may not enter the real studio")
    with db.transaction(studio.conn):
        n = studio.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM repair_plans").fetchone()["n"]
        uid, now = f"RP-{n:06d}", studio.now_iso()
        body["plan_uid"] = uid
        studio.conn.execute(
            "INSERT INTO repair_plans(id, uid, created_at, updated_at, synthetic, project, segment_index, "
            "source_version_no, source_sha256, defect_uids, level, strategy, strategy_fingerprint, plan_json, "
            "estimate_credits, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (n, uid, now, now, int(synthetic), project, index, ver["version_no"], ver["content_hash"],
             json.dumps([d["uid"] for d in defects]), level, mode, fp, json.dumps(body, default=str),
             (est or {}).get("credits") if isinstance(est, dict) else None, status))
    return get_plan(studio, uid)


def _owner_allows_cards(root, topic="on_screen_week_cards"):
    """True only if an active owner decision with this topic asks for the script's on-screen text."""
    try:
        ds = json.loads((Path(root) / "config" / "owner_decisions.json").read_text(encoding="utf-8-sig"))["decisions"]
    except (OSError, ValueError, KeyError):
        return False
    return any(d.get("topic") == topic and d.get("status") == "active" for d in ds)


def _owner_allows_cover(root, defect_uids):
    """True only if an active owner decision (config/owner_decisions.json, topic cover_static_mark) names every one of
    these defects. Owner decisions are recorded from the owner's own words; this never grants itself."""
    try:
        d = json.loads((Path(root) / "config" / "owner_decisions.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    ds = d.get("decisions", d) if isinstance(d, dict) else d
    allowed = {u for x in ds if isinstance(x, dict) and x.get("topic") == "cover_static_mark"
               and x.get("status") == "active" for u in x.get("defect_uids", [])}
    return bool(defect_uids) and set(defect_uids) <= allowed


def _lineage_joins(studio, project, index, version_no, duration, cuts, near=0.1):
    """Edit points made by the repairs that produced this version (walking back version by version). A join between
    two similar-looking shots may not be detected as a cut (Robert SEG04 v9: 14.04 s), but it is a real boundary."""
    joins, cur, seen = [], version_no, set()
    while cur and cur not in seen:
        seen.add(cur)
        row = studio.conn.execute(
            "SELECT plan_json, source_version_no FROM repair_plans WHERE project=? AND segment_index=? AND "
            "result_version_no=? AND status='applied' ORDER BY id DESC LIMIT 1", (project, index, cur)).fetchone()
        if not row:
            break
        body = json.loads(row["plan_json"])
        fr = body.get("footage_replaced")
        if isinstance(fr, list) and len(fr) == 2:
            # an old interval end a few frames before today's end (18.042 vs 18.083 s) is not a shot boundary
            joins += [t for t in fr if 0.5 < float(t) < duration - 0.5]
        cur = row["source_version_no"]
    return [round(float(t), 3) for t in joins if all(abs(float(t) - c) > near for c in cuts)]


def get_plan(studio, uid):
    row = studio.conn.execute("SELECT * FROM repair_plans WHERE uid=?", (uid,)).fetchone()
    if not row:
        raise media.InspectionError("NOT_FOUND", f"repair plan {uid} not found")
    d = dict(row)
    d["plan"] = json.loads(d.pop("plan_json"))
    d["defect_uids"] = json.loads(d["defect_uids"])
    return d


def set_status(studio, uid, status, result_version_no=None):
    with db.transaction(studio.conn):
        studio.conn.execute("UPDATE repair_plans SET status=?, result_version_no=COALESCE(?, result_version_no), "
                            "updated_at=? WHERE uid=?", (status, result_version_no, studio.now_iso(), uid))
    return get_plan(studio, uid)


def boundary_frames(studio, project, plan_uid, video, a, b, fps):
    """Extract the last preserved frame before the interval and the first preserved frame after it (evidence and
    provider references). Paths are relative to the project folder."""
    from .replace import _frame_png
    pdir = Path(studio.root) / "projects" / project
    d = pdir / "derived" / "repairs" / plan_uid
    d.mkdir(parents=True, exist_ok=True)
    out = {}
    if a > 0:
        p = d / "start-state.png"
        if not p.exists():
            _frame_png(video, max(0, int(round(a * fps)) - 1), p)
        out["start_frame"] = str(p.relative_to(pdir)).replace("\\", "/")
    info = media.probe(video)
    if b < (info["video"]["duration"] or info["duration"]) - 1.0 / fps:  # within a frame of the end: nothing after it
        p = d / "end-state.png"
        if not p.exists():
            _frame_png(video, int(round(b * fps)), p)
        out["end_frame"] = str(p.relative_to(pdir)).replace("\\", "/")
    return out


__all__ = ["plan_repairs", "get_plan", "set_status", "boundary_frames", "LEVEL_NAMES"]


def without_edge_frames(scope):
    """Repair scope without the frames across its two hard cuts (params: no_edge_frames). For a repair between shots of
    OTHER places: the model copied the neighbour's person, packet and dirty water into the new shots (Jug Rant SEG04)."""
    s = dict(scope)
    if s.pop("start_frame", None) and not s.get("start_on_cut"):
        raise StudioError("EDGE_NOT_A_CUT", "the repair does not start on a hard cut; its start frame must stay attached")
    if s.pop("end_frame", None) and not s.get("end_on_cut"):
        raise StudioError("EDGE_NOT_A_CUT", "the repair does not end on a hard cut; its end frame must stay attached")
    s["start_time_jump"] = True   # wording: place and light come from the shot list, not from the surrounding footage
    s["start_state"] = re.sub(r"^a hard cut away from the attached frame.*?; open", "open", s["start_state"])
    s["end_state"] = re.sub(r"; a hard cut then follows.*$", "", s["end_state"])
    return s
