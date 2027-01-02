"""FFmpeg-first assembly (Phase 12 §4-§6) and the assembly lifecycle records.

Render modes:
  stream_copy  every segment has identical codecs/geometry/rate/audio format and near-equal audio/video lengths:
               the concat demuxer copies packets (no re-encoding). Identity is then VERIFIED by comparing the decoded
               frame hashes of each output range with its source (exact identity, not a claim).
  encode       anything else: ONE controlled encode with the documented profile (exact frame trims, audio resampled
               and trimmed/padded per segment to its video length, square pixels, bt709 tags). Untouched intervals
               are then MEASURED (SSIM per segment); bit-identity is never claimed after re-encoding.
Sources are never modified (hashes are re-checked after rendering); outputs go to a versioned folder through a temporary
file and an atomic rename; nothing is ever overwritten. No captions, music, overlays, fades or end cards are added.
"""

import hashlib
import json
import os
import re
import secrets
from fractions import Fraction
from pathlib import Path

from .. import db
from ..inspection import audio as audio_mod, media, replace, technical
from . import DeliveryError, load_profile
from .timeline import compile_timeline, measure

STATES = ("assembling", "technical_qc", "audiovisual_review", "ready_for_owner_review", "approved", "exported",
          "failed", "stale", "blocked")
TRANSITIONS = {"assembling": {"technical_qc", "failed", "blocked", "stale"},
               "technical_qc": {"audiovisual_review", "failed", "blocked", "stale"},
               "audiovisual_review": {"ready_for_owner_review", "blocked", "failed", "stale"},
               "ready_for_owner_review": {"approved", "blocked", "stale"},
               "approved": {"exported", "stale"}, "exported": {"stale"}, "blocked": {"stale"}, "failed": {"stale"},
               "stale": set()}


# ============================================================================ records
def _event(studio, uid, frm, to, actor, detail=None):
    studio.conn.execute("INSERT INTO assembly_events(assembly_uid, created_at, from_state, to_state, actor, detail) "
                        "VALUES (?,?,?,?,?,?)", (uid, studio.now_iso(), frm, to, actor, detail))


def get(studio, uid):
    r = studio.conn.execute("SELECT * FROM assemblies WHERE uid=?", (uid,)).fetchone()
    if r is None:
        raise DeliveryError("NOT_FOUND", f"assembly {uid} not found")
    d = dict(r)
    for k in ("timeline_json", "manifest_json", "profile_json", "render_json", "qc_json"):
        d[k[:-5]] = json.loads(d.pop(k)) if d.get(k) else None
    return d


def list_assemblies(studio, project):
    return [get(studio, r["uid"]) for r in studio.conn.execute(
        "SELECT uid FROM assemblies WHERE project=? ORDER BY id DESC", (project,))]


def set_state(studio, uid, to, *, actor, detail=None, **fields):
    with db.transaction(studio.conn):
        r = studio.conn.execute("SELECT state FROM assemblies WHERE uid=?", (uid,)).fetchone()
        if r is None:
            raise DeliveryError("NOT_FOUND", uid)
        if to not in TRANSITIONS[r["state"]]:
            raise DeliveryError("BAD_TRANSITION", f"{uid}: {r['state']} -> {to} is not allowed")
        sets, vals = ["state=?", "updated_at=?"], [to, studio.now_iso()]
        for k, v in fields.items():
            sets.append(f"{k}=?")
            vals.append(json.dumps(v, default=str) if k.endswith("_json") else v)
        studio.conn.execute(f"UPDATE assemblies SET {', '.join(sets)} WHERE uid=?", (*vals, uid))
        _event(studio, uid, r["state"], to, actor, detail)
    return get(studio, uid)


def refresh_staleness(studio, project, *, profile=None):
    """Mark every non-stale assembly whose inputs no longer match the current approvals/versions/script/plan/profile
    as STALE (history and old export files are kept). Returns the uids marked."""
    tl = compile_timeline(studio, project, profile=profile)
    marked = []
    for r in studio.conn.execute("SELECT uid, inputs_sha256, state FROM assemblies WHERE project=? AND state!='stale'",
                                 (project,)).fetchall():
        if r["inputs_sha256"] != tl["inputs_sha256"] or not tl["ready"]:
            set_state(studio, r["uid"], "stale", actor="delivery",
                      detail="an input changed (segment approval/version/bytes, script, plan or profile)")
            marked.append(r["uid"])
    return marked


# ============================================================================ render planning
def render_plan(tl, prof):
    items = tl["items"]
    ms = [it["media"] for it in items]
    keys = {(m["vcodec"], m["width"], m["height"], m["pix_fmt"], m["r_frame_rate"], m["sar"], m["acodec"],
             m["sample_rate"], m["channels"], m["has_audio"]) for m in ms}
    reasons = []
    if not prof.get("allow_stream_copy"):
        reasons.append("stream copy disabled in the profile")
    if len(keys) != 1:
        reasons.append("segments differ in codec, geometry, rate or audio format")
    if tl["delivery"]["scaling"]:
        reasons.append("geometry normalization needed")
    if any(m["vfr"] for m in ms):
        reasons.append("variable frame rate")
    if ms and ms[0]["vcodec"] != "h264":
        reasons.append("source codec is not H.264")
    if ms and ms[0]["acodec"] not in ("aac", None):
        reasons.append("source audio codec is not AAC")
    tol = max(2048 / (m["sample_rate"] or 48000) for m in ms) if ms else 0
    if any(it["av_length_delta_seconds"] is not None and abs(it["av_length_delta_seconds"]) > tol for it in items):
        reasons.append("audio and video lengths differ inside a segment (copying would drift)")
    if any(not m["has_audio"] for m in ms):
        reasons.append("a segment has no audio track")
    mode = "stream_copy" if not reasons else "encode"
    return {"mode": mode, "why": "all segments share one format: packets are copied" if mode == "stream_copy"
            else "; ".join(reasons), "profile_id": prof["profile_id"]}


def _ffconcat_path(p):
    return str(Path(p).resolve()).replace("\\", "/").replace("'", "'\\''")


def _encode_args(tl, prof, root, audio_plan=None):
    """Build one controlled encode. Each input is trimmed to its exact frame count, scaled only if needed, given square
    pixels, and its audio is resampled and trimmed/padded to the segment's exact video length."""
    d = tl["delivery"]
    fps = Fraction(d["fps"])
    w, h = d["geometry"]
    sr = prof["audio"]["sample_rate"]
    gains = {g["segment"]: g["gain_db"] for g in (audio_plan or {}).get("gains", [])}
    fades = {f["join_after"]: f for f in (audio_plan or {}).get("join_fades", [])}
    args, fc, cat = [], [], []
    for i, it in enumerate(tl["items"]):
        m = it["media"]
        args += ["-i", str(Path(root) / it["file"])]
        vchain = [f"trim=start_frame=0:end_frame={m['frames']}", "setpts=PTS-STARTPTS"]
        if Fraction(m["r_frame_rate"]) != fps or m["vfr"]:
            vchain.append(f"fps={fps}")
        if (m["width"], m["height"]) != (w, h):
            vchain.append(f"scale={w}:{h}:flags=lanczos")
        vchain += ["setsar=1", "format=yuv420p", f"trim=end_frame={it['out']['frames']}"]
        fc.append(f"[{i}:v]" + ",".join(vchain) + f"[v{i}]")
        n = it["out"]["end_sample"] - it["out"]["start_sample"]
        if m["has_audio"]:
            achain = [f"aresample={sr}", f"aformat=sample_fmts=fltp:channel_layouts=stereo", "asetpts=PTS-STARTPTS"]
            if gains.get(it["index"]):
                achain.append(f"volume={gains[it['index']]}dB")
            f_in = fades.get(it["index"] - 1)
            f_out = fades.get(it["index"])
            if f_in:
                achain.append(f"afade=t=in:st=0:d={f_in['ms'] / 1000}")
            achain += ["apad", f"atrim=end_sample={n}"]
            if f_out:
                st = n / sr - f_out["ms"] / 1000
                achain.append(f"afade=t=out:st={st:.6f}:d={f_out['ms'] / 1000}")
            fc.append(f"[{i}:a]" + ",".join(achain) + f"[a{i}]")
        else:
            fc.append(f"anullsrc=r={sr}:cl=stereo,atrim=end_sample={n}[a{i}]")
        cat.append(f"[v{i}][a{i}]")
    fc.append("".join(cat) + f"concat=n={len(tl['items'])}:v=1:a=1[v][a]")
    v, a = prof["video"], prof["audio"]
    out = ["-filter_complex", ";".join(fc), "-map", "[v]", "-map", "[a]", "-c:v", v["codec"], "-preset", v["preset"],
           "-crf", str(v["crf"]), "-pix_fmt", v["pix_fmt"], "-r", str(fps), "-colorspace", v["colorspace"],
           "-color_primaries", v["color_primaries"], "-color_trc", v["color_trc"], "-color_range", v["color_range"],
           "-c:a", a["codec"], "-b:a", a["bitrate"], "-ar", str(sr), "-ac", str(a["channels"]), "-sn", "-dn"]
    if prof["container"].get("faststart"):
        out += ["-movflags", "+faststart"]
    return args + out


# ============================================================================ measurements
def segment_identity(out_path, tl):
    """Stream copy: decoded-frame identity per segment (md5 of every decoded frame). Exact, not perceptual."""
    out_md5 = [h for _, h in media.frame_table(out_path)]
    res = []
    for it in tl["items"]:
        o = it["out"]
        got = out_md5[o["start_frame"]:o["end_frame"]]
        src = it["media"]["frame_md5"]
        diff = sum(1 for a, b in zip(got, src) if a != b) + abs(len(got) - len(src))
        res.append({"segment": it["index"], "method": "decoded_frame_md5", "frames": len(src),
                    "frames_differing": diff, "identical": diff == 0})
    return res


def segment_similarity(out_path, tl, root):
    """Encode: perceptual similarity of each output range to its approved source (FFmpeg SSIM). Not identity."""
    res = []
    for it in tl["items"]:
        o = it["out"]
        src = Path(root) / it["file"]
        d = tl["delivery"]
        w, h = d["geometry"]
        fc = (f"[0:v]trim=start_frame={o['start_frame']}:end_frame={o['end_frame']},setpts=PTS-STARTPTS[x];"
              f"[1:v]fps={d['fps']},scale={w}:{h}:flags=lanczos,setsar=1,format=yuv420p,"
              f"trim=end_frame={o['frames']},setpts=PTS-STARTPTS[y];[x][y]ssim")
        log = media.ffmpeg("-nostats", "-i", str(out_path), "-i", str(src), "-filter_complex", fc, "-f", "null", "-",
                           check=False).stderr or ""
        mm = re.search(r"All:([0-9.]+)", log)
        res.append({"segment": it["index"], "method": "ssim_vs_approved_source", "ssim": float(mm.group(1)) if mm else None,
                    "note": "re-encoded: perceptual similarity measured; bit identity is not claimed"})
    return res


def loudness(path):
    """Integrated loudness (LUFS), loudness range and true peak (dBTP) via FFmpeg ebur128. None if no audio."""
    log = media.ffmpeg("-nostats", "-i", str(path), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-",
                       check=False).stderr or ""
    tail = log[log.rfind("Summary:"):] if "Summary:" in log else ""
    def num(pat):
        m = re.search(pat, tail, re.S)
        return float(m.group(1)) if m else None
    return {"integrated_lufs": num(r"I:\s+(-?[0-9.]+|-inf) LUFS") if "-inf" not in tail else None,
            "lra_lu": num(r"LRA:\s+(-?[0-9.]+) LU"), "true_peak_dbtp": num(r"True peak:\s+Peak:\s+(-?[0-9.]+|-inf)")}


def seam_checks(out_path, tl, work, *, words=None):
    """Every join: duplicate frame across the seam, black/frozen frames near it, visual change vs the transition
    contract, audio level jump, words cut by the join. Measured evidence, not a creative verdict."""
    ft = media.frame_table(out_path)
    levels = audio_mod.windows_db(media.pcm_mono(out_path, 8000), 8000, 50)
    tech = technical.inspect(out_path, {"short_side": None, "aspect": None, "duration": None})
    black = [(f.get("start"), f.get("end")) for f in tech["findings"] if f["check"] == "black_frames" and f.get("start")
             is not None]
    frozen = [(f.get("start"), f.get("end")) for f in tech["findings"] if f["check"] == "frozen_frames"
              and f.get("start") is not None]
    res = []
    for j in tl["joins"]:
        k = j["frame"]
        b = replace.inspect_boundary(out_path, j["t"], Path(work) / "joins",
                                     cut_expected=not j["intended"].get("continuous"), words=words, levels=levels)
        rs, status = list(b["reasons"]), b["status"]
        if 0 < k < len(ft) and ft[k - 1][1] == ft[k][1]:
            rs.append("the last frame before the join is repeated after it (accidental repeat)")
            status = "discontinuous"
        near = lambda iv: any(s is not None and s - 0.5 <= j["t"] <= (e or s) + 0.5 for s, e in iv)  # noqa: E731
        if near(black):
            rs.append("black frames at the join")
            status = "discontinuous"
        if near(frozen):
            rs.append("frozen frames at the join")
            status = "suspicious" if status == "natural" else status
        res.append({**j, "status": status, "reasons": rs, "ssim_across": b["ssim_across"],
                    "ssim_nearby_min": b["ssim_nearby_min"], "method": b["method"]})
    return res, tech


# ============================================================================ assembly
def assemble(studio, project, *, actor="delivery", transcriber=None, audio_plan=None, variant="native_audio",
             make_previews=True, profile=None):
    """Compile the timeline, render a NEW versioned draft and run the technical + audiovisual checks.
    Returns the assembly record. Blocks (never renders) when the timeline has blocking problems."""
    from . import final
    prof = profile or load_profile(studio.root)
    refresh_staleness(studio, project, profile=prof)
    tl = compile_timeline(studio, project, profile=prof)
    if not tl["ready"]:
        raise DeliveryError("TIMELINE_NOT_READY", "; ".join(f"{p['code']}: {p['detail']}" for p in tl["problems"])
                            or "no approved segments")
    plan = render_plan(tl, prof)
    if audio_plan is not None:
        plan = {**plan, "mode": "encode", "why": plan["why"] + "; opt-in audio mix plan applied (requires encode)"}
    synthetic = bool(json.loads((Path(studio.root) / "projects" / project / "project.json").read_text(
        encoding="utf-8")).get("synthetic"))
    slim = json.loads(json.dumps(tl))
    for it in slim["items"]:
        it["media"].pop("frame_md5", None)
    with db.transaction(studio.conn):
        n = studio.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM assemblies").fetchone()["n"]
        no = studio.conn.execute("SELECT COALESCE(MAX(assembly_no), 0) + 1 AS n FROM assemblies WHERE project=?",
                                 (project,)).fetchone()["n"]
        uid, now = f"ASM-{n:06d}", studio.now_iso()
        manifest = {"schema_version": 1, "assembly": uid, "project": project, "assembly_no": no, "variant": variant,
                    "inputs_sha256": tl["inputs_sha256"], "script_ledger_sha256": tl["script"]["ledger_sha256"],
                    "plan_sha256": tl["plan_sha256"], "profile_id": prof["profile_id"],
                    "segments": [{"index": it["index"], "version": it["version"], "sha256": it["sha256"],
                                  "provenance": it["provenance"], "out": it["out"]} for it in tl["items"]],
                    "render": plan, "audio_mix_plan": audio_plan, "authorized_assets": [],
                    "additions": "none (no captions, music, overlays, fades, end cards or speech added)"
                    if audio_plan is None else "opt-in audio mix plan only (see audio_mix_plan)"}
        studio.conn.execute(
            "INSERT INTO assemblies(id, uid, created_at, updated_at, project, assembly_no, variant, state, inputs_sha256, "
            "timeline_json, manifest_json, profile_json, synthetic) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (n, uid, now, now, project, no, variant, "assembling", tl["inputs_sha256"], json.dumps(slim),
             json.dumps(manifest), json.dumps(prof), int(synthetic)))
        _event(studio, uid, None, "assembling", actor, plan["why"])
    adir = Path(studio.root) / "projects" / project / "delivery" / uid
    adir.mkdir(parents=True, exist_ok=False)
    tmp = adir / f".tmp-{secrets.token_hex(6)}.mp4"
    final_path = adir / "draft.mp4"
    before = {it["index"]: media.sha256(Path(studio.root) / it["file"]) for it in tl["items"]}
    try:
        if plan["mode"] == "stream_copy":
            lst = adir / "concat.ffconcat"
            lst.write_text("ffconcat version 1.0\n" + "".join(f"file '{_ffconcat_path(Path(studio.root) / it['file'])}'\n"
                                                             for it in tl["items"]), encoding="utf-8")
            media.ffmpeg("-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-map", "0:v:0", "-map", "0:a:0",
                         "-c", "copy", "-sn", "-dn", "-movflags", "+faststart", str(tmp))
        else:
            media.ffmpeg("-v", "error", *_encode_args(tl, prof, studio.root, audio_plan), str(tmp))
        if final_path.exists():
            raise DeliveryError("EXISTS", f"{final_path} exists; outputs are never overwritten")
        os.replace(tmp, final_path)                       # atomic registration of the finished file
    except Exception as e:  # noqa: BLE001 - a render failure is recorded, never hidden
        if tmp.exists():
            tmp.unlink()
        set_state(studio, uid, "failed", actor=actor, detail=f"render failed: {str(e)[:400]}", error=str(e)[:2000])
        raise DeliveryError("RENDER_FAILED", f"{uid}: {str(e)[:400]}") from e
    after = {it["index"]: media.sha256(Path(studio.root) / it["file"]) for it in tl["items"]}
    if before != after:
        set_state(studio, uid, "failed", actor=actor, detail="a source file changed during rendering")
        raise DeliveryError("SOURCE_CHANGED", "a source changed while rendering; nothing is trusted")
    out_sha = media.sha256(final_path)
    rel = str(final_path.relative_to(studio.root)).replace("\\", "/")
    render = {"mode": plan["mode"], "why": plan["why"], "output": rel, "sha256": out_sha,
              "sources_unchanged": True, "probe": media.probe(final_path)}
    set_state(studio, uid, "technical_qc", actor=actor, detail="rendered", render_json=render, output_ref=rel,
              output_sha256=out_sha)
    return final.run_checks(studio, uid, tl, prof, transcriber=transcriber, make_previews=make_previews, actor=actor)


__all__ = ["assemble", "render_plan", "get", "list_assemblies", "set_state", "refresh_staleness", "loudness",
           "segment_identity", "segment_similarity", "seam_checks", "STATES"]
