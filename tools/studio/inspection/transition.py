"""Segment-to-segment continuity inspection (item 14).

Inputs: the APPROVED version of segment N-1 and the current version of segment N. Outputs:
  * a direct-cut transition preview (existing Phase 7 FFmpeg tool; originals untouched; no crossfade added);
  * exact frames around the join (last 3 of N-1, first 3 of N), for AI/human review;
  * measurements: visual similarity across the cut, audio level change across the cut, and the dialogue boundary
    (last line heard in N-1, first line heard in N, against the ledger order);
  * expectations from the Phase 7 transition contract: a same-moment continuation expects similar framing, matching
    ambience and continuing dialogue order; a new day or location does not (rules are not applied uniformly);
  * MeasuredObservationSource fills ONLY measured fields (dialogue boundary) into a Phase 7 observation draft;
    everything visual stays 'unknown' until a person or AI review fills it with evidence. Planned values are never
    copied.
"""

import json
from pathlib import Path

from ..continuity.contracts import SAME_MOMENT, build_contracts
from ..continuity.observations import ObservationSource
from ..continuity.preview import make_transition_preview
from . import audio, dialogue, engine, media, replace
from .cache import InspectionCache


def _approved_file(studio, project, index):
    seg = studio.segments.get(project, index)
    if not seg.approved_version:
        raise media.InspectionError("PREVIOUS_NOT_APPROVED", f"segment {index} has no approved version")
    ver = studio.segments.version(seg, seg.approved_version)
    p = studio.segments.abs_path(ver["file_path"])
    if media.sha256(p) != ver["content_hash"]:
        raise media.InspectionError("APPROVED_FILE_CHANGED", "the approved footage no longer matches its hash")
    return ver, p


def _frame_count(info):
    v = info["video"]
    return v.get("frames") or int((v["duration"] or info["duration"]) * (v["fps"] or 24) + 1e-6)


def inspect_transition(studio, project, index, *, tail=3.0, head=3.0):
    if index < 2:
        raise media.InspectionError("NO_PREVIOUS", "segment 1 has no incoming transition")
    pver, pfile = _approved_file(studio, project, index - 1)
    _, nver, nfile, nsha = engine.locate(studio, project, index)
    proj, plan, ledger = engine.project_records(studio.root, project)
    seg = next(g for g in plan["segments"] if g["index"] == index)
    contract = next((c for c in build_contracts(plan, ledger) if c["to"] == seg["shot_ids"][0]), None)
    same_moment = bool(contract and contract["classification"] in SAME_MOMENT)
    cache = InspectionCache(studio)
    params = {"prev_sha": pver["content_hash"], "tail": tail, "head": head}
    hit = cache.lookup(nsha, "transition", params)
    if hit:
        return json.loads(hit["result_json"])
    out_dir = engine.evidence_dir(studio.root, project, index, nver["version_no"], nsha) / "transition-in"
    prev_info, next_info = media.probe(pfile), media.probe(nfile)
    preview = make_transition_preview(pfile, nfile, out_dir, tail_seconds=tail, head_seconds=head,
                                      label=f"seg{index - 1:02d}-to-seg{index:02d}")
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    pf = _frame_count(prev_info)
    fr = []
    for k in (3, 2, 1):
        p = frames_dir / f"prev_last-{k}.png"
        if not p.exists():
            replace._frame_png(pfile, pf - k, p)
        fr.append({"id": f"P{k}", "file": p.name, "sha256": media.sha256(p), "source": "previous", "frame": pf - k})
    for k in (0, 1, 2):
        p = frames_dir / f"next_first+{k}.png"
        if not p.exists():
            replace._frame_png(nfile, k, p)
        fr.append({"id": f"N{k}", "file": p.name, "sha256": media.sha256(p), "source": "next", "frame": k})
    across = replace.ssim_images(frames_dir / "prev_last-1.png", frames_dir / "next_first+0.png")
    within = [x for x in (replace.ssim_images(frames_dir / "prev_last-2.png", frames_dir / "prev_last-1.png"),
                          replace.ssim_images(frames_dir / "next_first+0.png", frames_dir / "next_first+1.png")) if x]
    findings = []
    if across is not None and within and same_moment and min(within) - across > 0.35:
        findings.append({"check": "visual_jump", "severity": "major",
                         "measured": f"SSIM {across:.2f} across vs {min(within):.2f} within",
                         "note": "large visual change at a same-moment cut: a motivated framing change is fine; a "
                                 "continuity break is not; review the preview"})
    lv_prev = audio.windows_db(media.pcm_mono(pfile), 8000, 50) if prev_info["has_audio"] else []
    lv_next = audio.windows_db(media.pcm_mono(nfile), 8000, 50) if next_info["has_audio"] else []
    if lv_prev and lv_next:
        a_end = sum(lv_prev[-20:]) / len(lv_prev[-20:])
        b_start = sum(lv_next[:20]) / len(lv_next[:20])
        if same_moment and abs(a_end - b_start) > 12:
            findings.append({"check": "ambience_jump", "severity": "minor",
                             "measured": f"{a_end:.1f} dBFS -> {b_start:.1f} dBFS (1 s averages)",
                             "note": "audible level change at a same-moment cut"})
    prev_sum = engine.latest_summary(studio, project, index - 1, pver["version_no"])
    next_sum = engine.latest_summary(studio, project, index, nver["version_no"])
    order = [ln["line_id"] for ln in ledger.get("lines", []) if ln.get("kind") == "spoken"]
    last_prev = [r["line_id"] for r in (prev_sum or {}).get("dialogue", {}).get("lines", []) if r["status"] == "matched"]
    first_next = [r["line_id"] for r in (next_sum or {}).get("dialogue", {}).get("lines", []) if r["status"] == "matched"]
    dlg = {"last_completed_in_previous": last_prev[-1] if last_prev else None,
           "first_heard_in_next": first_next[0] if first_next else None,
           "evidence": {"previous": (prev_sum or {}).get("runs", {}).get("transcript"),
                        "next": (next_sum or {}).get("runs", {}).get("transcript")}}
    a_id, b_id = dlg["last_completed_in_previous"], dlg["first_heard_in_next"]
    if a_id in order and b_id in order and order.index(b_id) != order.index(a_id) + 1:
        findings.append({"check": "dialogue_boundary", "severity": "critical", "measured": f"{a_id} then {b_id}",
                         "note": "lines skipped or repeated across the segment boundary (verify by listening)"})
    if prev_sum is None or next_sum is None:
        dlg["note"] = "one of the segments has not been inspected; the dialogue boundary is unverified"
    result = {"kind": "transition", "from": {"segment": index - 1, "version": pver["version_no"],
                                             "sha256": pver["content_hash"]},
              "to": {"segment": index, "version": nver["version_no"], "sha256": nsha},
              "contract": {k: (contract or {}).get(k) for k in ("contract_id", "classification", "story_time", "location")},
              "expectations": ("same moment: identity, wardrobe, positions, eyelines, screen direction, lighting, "
                               "ambience and dialogue order must continue" if same_moment else
                               "not the same moment: time, place, clothing or lighting may change as planned; identity "
                               "must still match"),
              "preview": str(Path(preview["preview"]).relative_to(studio.root)),
              "frames": fr, "frames_dir": str(frames_dir.relative_to(studio.root)),
              "measurements": {"ssim_across_cut": across, "ssim_within_min": min(within) if within else None},
              "dialogue_boundary": dlg, "findings": findings,
              "not_measured": ["identity, wardrobe, grooming, positions, eyelines, props, product, lighting and "
                               "narrative timing: judged from the preview frames by an AI or a person (review record)",
                               "voice consistency: a person listens to the preview"],
              "note": "no crossfade or transition was added; originals were only read"}
    synthetic = bool(proj.get("synthetic"))
    cache.store(media_ref=nver["file_path"], media_sha=nsha, analyzer="transition", params=params, status="completed",
                result=result, coverage={"frames": len(fr), "method": "transition preview + 6 exact frames"},
                evidence_dir=str(out_dir.relative_to(studio.root)), project=project, segment_index=index,
                version_no=nver["version_no"], synthetic=synthetic)
    from .defects import DefectStore
    ds = DefectStore(studio)
    for f in findings:
        ds.create(project=project, segment_index=index, version_no=nver["version_no"], content_sha256=nsha,
                  category="script_adherence" if f["check"] == "dialogue_boundary" else "segment_transitions",
                  check_id=f"transition_{f['check']}", description=f"{f['check']}: {f['note']}",
                  expected=result["expectations"], observed=f["measured"], severity=f["severity"], confidence="medium",
                  verification="suspected", detection_method="deterministic", start=0.0, end=0.5,
                  evidence=[f"transition:{result['preview']}"], synthetic=synthetic)
    return result


class MeasuredObservationSource(ObservationSource):
    """Fills only the dialogue-boundary fields of an observation draft from a transcript inspection run.
    Every other field stays 'unknown' (a person or an AI review with evidence fills them)."""
    name = "phase9-measured"
    method = "speech_transcription"

    def __init__(self, summary):
        self.summary = summary

    def inspect(self, footage_path, rec):
        rec = json.loads(json.dumps(rec))
        s = self.summary
        if not s or s["content_sha256"] != rec["footage_sha256"] or not s["transcript"]["available"]:
            return rec
        lines = s["dialogue"].get("lines", [])
        if not lines:
            return rec
        eid = f"E{len(rec['evidence']) + 1}"
        rec["evidence"].append({"id": eid, "method": "speech_transcription",
                                "ref": f"inspection_run:{s['runs']['transcript']}"})
        done = [r for r in lines if r["status"] == "matched" and (r["min_probability"] or 0) >= dialogue.THRESHOLDS["word_high"]]
        partial = [r for r in lines if r["status"] == "partial"]
        st = rec["ending_state"].setdefault("dialogue", {})
        if done:
            st["last_completed_line_id"] = {"value": done[-1]["line_id"], "status": "observed",
                                            "method": "speech_transcription", "evidence": [eid], "confidence": "high"}
        if partial and partial[-1] is lines[-1]:
            st["interrupted_line_id"] = {"value": partial[-1]["line_id"], "status": "inferred",
                                         "method": "speech_transcription", "evidence": [eid], "confidence": "medium"}
        return rec


__all__ = ["inspect_transition", "MeasuredObservationSource"]
