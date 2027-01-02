"""Reference-advertisement analysis (item 23), kept SEPARATE from the Everwell production pipeline.

For a legitimately obtained local file (e.g. a Resilia ad the owner saved), this:
  1. registers it through the existing research ingest (fingerprint, probe, 1-per-second frames, source record);
  2. runs the same deterministic layers as production QC: technical facts, shot boundaries (cut times, shot lengths,
     editing rhythm), audio (silence, loudness), local transcription (speech timing only);
  3. extracts extra frames around every detected cut plus timestamped contact sheets for visual study;
  4. writes time-coded, MEASURED observations to the research database with the honest inspection method.

Copyright and honesty rules:
  * the transcript stays in the local inspection run (internal); research observations record speech TIMING and word
    counts, never the competitor's script text;
  * nothing here says anything about commercial success; no claims or captions become Everwell instructions;
  * the ad's inspection level is raised only to what was actually done (transcript_only after transcription;
    sampled_frames only after a person/Claude confirms viewing frames via `confirm_frame_review`);
  * no downloading: Meta Ad Library / platform access restrictions are never bypassed (the owner supplies files).
"""

import json
from pathlib import Path

from .. import db
from ..research.media import ingest_local_video
from ..research.store import METHOD_RANK, OBS_METHOD, ResearchStore
from . import audio, frames, media, shots, technical, transcribe
from .cache import InspectionCache


def _metric(name, value, unit, definition):
    return {"name": name, "value": value, "unit": unit, "definition": definition,
            "reported_by": "studio inspection engine (local FFmpeg / Faster Whisper measurement)"}


def analyze_reference(studio, file, *, advertiser, collection=None, ad_identifier=None, transcriber=None,
                      permission="owner-supplied for internal creative analysis only"):
    store = ResearchStore(studio)
    ing = ingest_local_video(store, file, advertiser=advertiser, collection=collection, ad_identifier=ad_identifier,
                             permission_note=permission)
    ad_uid, sha = ing["ad_uid"], ing["sha256"]
    cache = InspectionCache(studio)
    path = Path(file)
    tech, tech_uid, _ = cache.get_or_run("technical", media_ref=f"reference:{sha[:12]}", media_sha=sha,
                                         params={"expect": {"audio_expected": False}, "reference": True},
                                         fn=lambda: ("completed", technical.inspect(path, {"short_side": 0, "aspect": "9:16",
                                                     "aspect_tolerance": 10, "audio_expected": False}), {}))
    info = tech["info"]
    dur = info["duration"]
    cuts, cut_uid, _ = cache.get_or_run("shot_detection", media_ref=f"reference:{sha[:12]}", media_sha=sha,
                                        params={"threshold": shots.SETTINGS["threshold"]},
                                        fn=lambda: ("completed", shots.detect(path), {}))
    aud = {"silences": [], "findings": []}
    if info["has_audio"]:
        aud, _, _ = cache.get_or_run("audio", media_ref=f"reference:{sha[:12]}", media_sha=sha,
                                     params={"settings": audio.SETTINGS, "dialogue": False},
                                     fn=lambda: ("completed", audio.inspect(path, ambience_expected=False, info=info), {}))
    tr = transcriber or transcribe.get("faster-whisper", studio.root)
    ok, why = tr.available()
    transcript = {}
    if ok and info["has_audio"]:
        transcript, tr_uid, _ = cache.get_or_run(
            "transcript", media_ref=f"reference:{sha[:12]}", media_sha=sha,
            params={"backend": tr.name, "model": tr.model_id, "settings": tr.settings(), "primed": False},
            fn=lambda: ("completed", tr.transcribe(path), {"method": "speech_transcription", "internal_only": True}))
    root = Path(studio.root)
    edir = root / "knowledge" / "advertising" / "media" / (collection or "uncategorised") / sha[:12] / "inspection"
    manifest = None
    if not (edir / "frames" / "manifest.json").is_file():
        fps = info["video"]["fps"] or 24.0
        samples = frames.plan_samples(dur, fps, every=1.0, boundaries=[{"t": c["t"], "why": "detected_cut"} for c in cuts],
                                      max_frames=240, total_frames=tech.get("frames"))
        manifest = frames.extract(path, samples, edir / "frames")
        manifest["contact_sheets"] = frames.contact_sheets(path, samples, edir / "sheets")
        (edir / "frames" / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    else:
        manifest = json.loads((edir / "frames" / "manifest.json").read_text(encoding="utf-8"))
    edges = [0.0] + [c["t"] for c in cuts] + [dur]
    lengths = [round(b - a, 3) for a, b in zip(edges, edges[1:]) if b > a]
    words = transcript.get("words", [])
    speech = [(s["start"], s["end"]) for s in transcript.get("segments", [])]
    ad = store.get("ad_records", ad_uid)
    if words and METHOD_RANK.index(OBS_METHOD[ad["inspection_level"]]) < METHOD_RANK.index("transcript"):
        with db.transaction(store.conn):
            store.conn.execute("UPDATE ad_records SET inspection_level='transcript_only', inspection_notes=?, "
                               "updated_at=? WHERE uid=?",
                               (ad["inspection_notes"] + " | Phase 9: local transcription (timing used; text kept "
                                "internal), FFmpeg shot detection and audio measurement. Frames extracted around cuts, "
                                "NOT YET REVIEWED.", studio.now_iso(), ad_uid))
    level = store.get("ad_records", ad_uid)["inspection_level"]
    method = "transcript" if level == "transcript_only" else OBS_METHOD[level]
    already = {r["aspect"] for r in store.conn.execute("SELECT aspect FROM ad_observations WHERE ad_uid=?", (ad_uid,))}
    obs = []

    def add(section, aspect, text, metric, start=None, end=None):
        if aspect in already:
            return
        obs.append(store.add_observation(ad_uid=ad_uid, framework_section=section, aspect=aspect, observation=text,
                                         inspection_method=method, start_tc=start, end_tc=end, metric=metric)["uid"])

    add("editing", "measured cut rhythm",
        f"{len(cuts)} hard cut(s) detected in {dur:.1f}s; shot lengths {min(lengths):.2f}-{max(lengths):.2f}s "
        f"(mean {sum(lengths) / len(lengths):.2f}s). Measured scene changes; soft transitions may be missed.",
        _metric("detected_cuts", len(cuts), "count", "FFmpeg scdet scene-change score above threshold "
                f"{shots.SETTINGS['threshold']}"))
    if cuts:
        add("editing", "measured cut times", "cut times (s): " + ", ".join(f"{c['t']:.2f}" for c in cuts[:60]),
            _metric("cut_times", [c["t"] for c in cuts], "seconds", "time of each detected scene change"),
            "0:00", f"{int(dur // 60)}:{dur % 60:05.2f}")
    if info["has_audio"]:
        silent = sum(e - s for s, e in aud.get("silences", []))
        add("audio", "measured silence and loudness",
            f"{silent / dur:.0%} of the runtime below {audio.SETTINGS['silence_noise_db']} dB; loudness measured "
            "(see metric). Music/SFX character is not identified by this measurement.",
            _metric("silence_fraction", round(silent / dur, 3), "fraction", "share of runtime under the silence threshold"))
    if words:
        first = speech[0][0] if speech else None
        add("audio", "measured speech timing",
            f"speech detected from {first:.2f}s; {len(words)} words transcribed locally over {dur:.1f}s "
            f"({len(words) / dur * 60:.0f} words/min overall). Script text is not stored in research records.",
            _metric("speech_words_per_minute", round(len(words) / dur * 60, 1), "words/min",
                    "locally transcribed word count divided by runtime (statistical transcript; may include errors)"),
            f"0:{first:05.2f}" if first is not None else None)
    return {"ad_uid": ad_uid, "sha256": sha, "inspection_level": level, "duration": dur, "cuts": len(cuts),
            "shot_lengths": lengths, "transcribed": bool(words), "transcriber": tr.name if ok else f"unavailable: {why}",
            "frames": {"dir": str(edir.relative_to(root)), "coverage": manifest["coverage"],
                       "contact_sheets": [s["file"] for s in manifest.get("contact_sheets", [])]},
            "observations_added": obs, "technical_run": tech_uid, "shot_run": cut_uid,
            "next_step": "view the contact sheets/frames, then `studio research confirm-frames` (records how many were "
                         "actually viewed) and add time-coded visual observations and principles"}


__all__ = ["analyze_reference"]
