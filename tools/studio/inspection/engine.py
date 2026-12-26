"""Inspection orchestrator: runs every layer for ONE stored segment version and records the results.

    inspect_segment(studio, project, index)  ->  summary dict (also cached as a 'segment_inspection' run)

The footage file must still have the SHA-256 recorded at registration (stale or edited files are refused). Each layer
is cached by media fingerprint, so re-running is cheap and resumable. Defects are created from findings: confirmed
measurements -> confirmed defects; suspicious measurements and uncorroborated transcript differences -> suspected.
Frames are extracted as evidence for AI or human review; extraction itself judges nothing.
"""

import json
from pathlib import Path

from . import ANALYZER_VERSION, audio, dialogue, frames, media, shots, technical, transcribe
from .cache import InspectionCache
from .defects import DefectStore

REQUIREMENTS = {
    "technical_properties": ["OD-001/OD-009: 9:16, 480p by default; never upgraded to hide quality",
                             "SOP QC: technical properties"],
    "audio_sync": ["SOP QC: audio and synchronisation"],
    "script_adherence": ["CLAUDE.md script integrity: exact words, speakers, order (locked ledger)",
                         ".claude/rules/script-integrity.md"],
    "shot_pacing": ["approved shot plan (plan/shot-plan.json): shot order and timing"],
}


def _load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def project_records(root, project):
    pdir = Path(root) / "projects" / project
    return (_load(pdir / "project.json") or {}, _load(pdir / "plan" / "shot-plan.json"),
            _load(pdir / "script" / "ledger.json") or {"lines": []})


def evidence_dir(root, project, index, version_no, sha):
    return Path(root) / "projects" / project / "derived" / "inspection" / f"seg-{index:02d}-v{version_no}-{sha[:12]}"


def locate(studio, project, index, version_no=None):
    seg = studio.segments.get(project, index)
    vno = version_no or seg.current_version
    ver = studio.segments.version(seg, vno)
    if ver is None:
        raise media.InspectionError("NO_VERSION", f"{project} segment {index} has no version {vno}")
    path = studio.segments.abs_path(ver["file_path"])
    sha = media.sha256(path)
    if sha != ver["content_hash"]:
        raise media.InspectionError("STALE_FILE", "the footage file no longer matches its registered hash; it was "
                                    "changed after registration and cannot be inspected as this version")
    return seg, ver, path, sha


def _plan_facts(plan, index):
    seg = next(g for g in plan["segments"] if g["index"] == index)
    shots_ = [s for s in plan["shots"] if s["shot_id"] in seg["shot_ids"]]
    chars = sorted({c for s in shots_ for c in (s.get("characters") or [])
                    if isinstance(c, str)} | {c.get("character_id") for s in shots_ for c in (s.get("characters") or [])
                                              if isinstance(c, dict) and c.get("character_id")})
    product = any(isinstance(s.get("product"), dict) and s["product"].get("appears") for s in shots_)
    return seg, shots_, chars, product


def inspect_segment(studio, project, index, version_no=None, *, transcriber=None, primed=True, extract_frames=True,
                    force=False, synthetic=None, every=None):
    seg, ver, path, sha = locate(studio, project, index, version_no)
    vno = ver["version_no"]
    proj, plan, ledger = project_records(studio.root, project)
    if plan is None:
        raise media.InspectionError("NO_PLAN", "the project has no shot plan; footage cannot be compared with a plan")
    synthetic = bool(proj.get("synthetic")) if synthetic is None else synthetic
    cache, defects = InspectionCache(studio), DefectStore(studio)
    ctx = {"project": project, "segment_index": index, "version_no": vno, "synthetic": synthetic}
    ref = ver["file_path"]
    seg_plan, shots_, chars, product = _plan_facts(plan, index)
    expect = technical.expectations_from_project(proj.get("settings", {}), seg_plan.get("planned_seconds"))
    runs = {}

    tech, runs["technical"], _ = cache.get_or_run(
        "technical", media_ref=ref, media_sha=sha, params={"expect": expect, "settings": technical.SETTINGS},
        fn=lambda: ("completed", technical.inspect(path, expect), {"method": "technical_media_inspection",
                                                                     "scope": "every decoded frame and sample"}),
        force=force, **ctx)
    info = tech["info"] or {}
    duration = info.get("duration") or 0.0
    lines, conflicts = dialogue.expected_lines(plan, ledger, index)
    aud, runs["audio"], _ = cache.get_or_run(
        "audio", media_ref=ref, media_sha=sha, params={"settings": audio.SETTINGS, "dialogue": bool(lines)},
        fn=lambda: ("completed", audio.inspect(path, dialogue_expected=bool(lines), info=info) if info else
                    {"findings": [], "silences": []}, {"method": "audio_analysis", "scope": "whole audio track"}),
        force=force, **ctx)
    cuts, runs["shot_detection"], _ = cache.get_or_run(
        "shot_detection", media_ref=ref, media_sha=sha, params={"threshold": shots.SETTINGS["threshold"]},
        fn=lambda: ("completed", shots.detect(path), {"method": "temporal_video_analysis",
                                                      "scope": "scene score for every frame"}), force=force, **ctx)

    tr = transcriber or transcribe.get("faster-whisper", studio.root)
    ok, why = tr.available()
    tparams = {"backend": tr.name, "model": tr.model_id, "settings": tr.settings(), "primed": False}
    if synthetic is False and getattr(tr, "synthetic", False):
        raise media.InspectionError("SYNTHETIC_IN_PRODUCTION", "a simulated transcript cannot be evidence here")
    transcript, runs["transcript"], _ = cache.get_or_run(
        "transcript", media_ref=ref, media_sha=sha, params=tparams,
        fn=lambda: (("completed", tr.transcribe(path), {"method": "speech_transcription", "scope": "whole audio track",
                                                        "local": True}) if ok else
                    ("unavailable", {"reason": why}, {})), force=force, **ctx)
    primed_tr = None
    if ok and primed and lines:
        primed_tr, runs["transcript_primed"], _ = cache.get_or_run(
            "transcript", media_ref=ref, media_sha=sha, params={**tparams, "primed": True,
                                                                "primer_sha": media.sha256_text(dialogue.primer(lines))},
            fn=lambda: ("completed", tr.transcribe(path, initial_prompt=dialogue.primer(lines)),
                        {"method": "speech_transcription", "note": "script-primed verification pass"}),
            force=force, **ctx)
    if ok and "words" in transcript:
        dres = dialogue.compare(lines, transcript, duration=duration, silences=aud.get("silences"), primed=primed_tr)
    else:
        dres = {"overall": "unverified", "differences": [], "lines": [], "reason": transcript.get("reason", why)}
    shot_findings = shots.compare(cuts, shots.planned_windows(plan, index), duration,
                                  words=transcript.get("words") if ok else None)

    # ---- evidence frames
    manifest, sheets = None, []
    if extract_frames and info.get("video"):
        edir = evidence_dir(studio.root, project, index, vno, sha)
        mpath = edir / "frames" / "manifest.json"
        if mpath.is_file() and not force:
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
            sheets = manifest.get("contact_sheets", [])
        else:
            fps = info["video"]["fps"] or 24.0
            bounds = [{"t": w["start"], "why": "planned_boundary"} for w in shots.planned_windows(plan, index)[1:]]
            bounds += [{"t": c["t"], "why": "detected_cut"} for c in cuts]
            susp = [{"start": f["start"], "end": f["end"] or f["start"] + 0.25, "why": f"suspicious:{f['check']}"}
                    for f in tech["findings"] + aud.get("findings", []) + shot_findings
                    if f["status"] in (technical.SUSPICIOUS, technical.CONFIRMED) and f.get("start") is not None]
            susp += [{"start": d["start"], "end": d["end"], "why": f"dialogue:{d['type']}"}
                     for d in dres["differences"] if d.get("start") is not None]
            samples = frames.plan_samples(duration, fps, every=every or (0.5 if duration <= 10 else 1.0),
                                          boundaries=bounds, suspicious=susp,
                                          total_frames=tech.get("frames") or info["video"].get("frames"))
            if edir.exists() and any(edir.iterdir()):
                k = 2
                while (edir.parent / f"{edir.name}-r{k}").exists():
                    k += 1
                edir = edir.parent / f"{edir.name}-r{k}"
            manifest = frames.extract(path, samples, edir / "frames", version=vno, project=project, segment_index=index)
            sheets = frames.contact_sheets(path, samples, edir / "sheets")
            manifest["contact_sheets"] = sheets
            manifest["evidence_dir"] = str(edir.relative_to(studio.root))
            mpath = edir / "frames" / "manifest.json"
            mpath.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        hit = cache.lookup(sha, "frame_extraction", {"manifest": str(mpath.relative_to(studio.root))})
        runs["frames"] = hit["uid"] if hit else cache.store(
                                     media_ref=ref, media_sha=sha, analyzer="frame_extraction",
                                     params={"manifest": str(mpath.relative_to(studio.root))}, status="completed",
                                     result={"manifest": str(mpath.relative_to(studio.root)),
                                             "frames": len(manifest["frames"]), "sheets": [s["file"] for s in sheets]},
                                     coverage=manifest["coverage"], evidence_dir=manifest.get("evidence_dir"), **ctx)

    # ---- defects from findings
    created = []

    def mk(**k):
        d = defects.create(project=project, segment_index=index, version_no=vno, content_sha256=sha, synthetic=synthetic,
                           requirements=REQUIREMENTS.get(k["category"], []), **k)
        created.append(d["uid"])

    for src, run_uid in ((tech["findings"], runs["technical"]), (aud.get("findings", []), runs["audio"]),
                         (shot_findings, runs["shot_detection"])):
        for f in src:
            if f["status"] not in (technical.CONFIRMED, technical.SUSPICIOUS) or not f.get("severity"):
                continue
            mk(category=f["category"], check_id=f["check"], description=f"{f['check']}: {f.get('note') or f['measured']}",
               expected=f.get("expected") or "as planned", observed=f.get("measured"), severity=f["severity"],
               confidence="high" if f["status"] == technical.CONFIRMED else "medium",
               verification="confirmed" if f["status"] == technical.CONFIRMED else "suspected",
               detection_method="deterministic", start=f.get("start"), end=f.get("end"),
               evidence=[f"inspection_run:{run_uid}#{f['id']}"], inspection_run_uid=run_uid)
    for d in dres["differences"]:
        ev = [f"inspection_run:{runs['transcript']}"] + ([f"inspection_run:{runs['transcript_primed']}"]
                                                          if "transcript_primed" in runs else [])
        mk(category="script_adherence", check_id=f"dialogue_{d['type']}",
           description=f"{d['type']}: expected '{d['expected']}', heard '{d['heard']}'" + (f" ({d['note']})" if d.get("note") else ""),
           expected=d["expected"] or "(nothing)", observed=d["heard"] or "(nothing heard)", severity=d["severity"],
           confidence=d["confidence"], verification=d["status"],
           detection_method="transcription" if d.get("method") != "human_confirmation" else "human",
           start=d.get("start"), end=d.get("end"), line_ids=d.get("line_ids", []), evidence=ev,
           inspection_run_uid=runs["transcript"], fp_extra=f"{d['expected']}|{d['heard']}",
           recommended_correction=("listen to the interval; if the words differ, plan a repair that preserves the exact "
                                   "line" if d["status"] == "suspected" else "regenerate the smallest interval "
                                   "containing the whole line, with the exact ledger text"))

    summary = {"kind": "segment_inspection", "analyzer_version": ANALYZER_VERSION, "project": project,
               "segment_index": index, "version_no": vno, "content_sha256": sha, "file": ref, "synthetic": synthetic,
               "runs": runs, "technical": tech, "audio": {k: v for k, v in aud.items() if k != "levels_db_50ms"},
               "shots": {"detected_cuts": cuts, "findings": shot_findings}, "dialogue": dres,
               "transcript": {"available": ok, "reason": None if ok else why, "backend": tr.name, "model": tr.model_id,
                              "text": transcript.get("text") if ok else None},
               "plan_ledger_conflicts": conflicts, "plan_facts": {"characters": chars, "product_present": product,
                                                                  "lines": [x["line_id"] for x in lines]},
               "frames": {"manifest": (manifest or {}).get("evidence_dir"), "coverage": (manifest or {}).get("coverage"),
                          "contact_sheets": [s["file"] for s in sheets]},
               "defects": sorted(set(created)),
               "not_inspected_here": ["character identity, product accuracy, style, environment, performance and pacing "
                                      "are judged by AI/human review of the extracted frames (review records)",
                                      "voice identity, emotion and lip-sync need a person listening"]}
    summary["run_uid"] = cache.store(media_ref=ref, media_sha=sha, analyzer="segment_inspection",
                                     params={"runs": runs}, status="completed", result=summary,
                                     coverage={"frames": (manifest or {}).get("coverage")}, **ctx)
    return summary


def latest_summary(studio, project, index, version_no):
    run = InspectionCache(studio).latest(project, index, version_no, "segment_inspection")
    return {**run["result"], "run_uid": run["uid"]} if run else None


__all__ = ["inspect_segment", "latest_summary", "locate", "project_records", "evidence_dir"]
