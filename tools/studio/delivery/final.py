"""Full-ad QC, the final review package, the owner's final approval and the export (Phase 12 §9).

Evidence kinds are kept apart: deterministic measurement (FFmpeg/ffprobe), statistical transcript (local Faster
Whisper), human judgment. Nothing here watches video continuously or identifies voices: voice identity, lip sync,
emotion, character/product consistency, story and claims are HUMAN checks. Unverified stays unverified (it becomes an
item the owner must check, never a pass). The final approval is bound to the exact draft bytes AND the exact inputs; any
later change makes the assembly stale. Export copies the approved bytes to outputs/ with an audit report; it never
publishes or uploads anything.
"""

import hashlib
import json
import shutil
from fractions import Fraction
from pathlib import Path

from .. import db, human
from ..inspection import dialogue, media
from . import DeliveryError
from . import assemble as A

PASS, FAIL, UNVERIFIED, HUMAN, ADVISORY = "PASS", "FAIL", "UNVERIFIED", "REQUIRES_HUMAN", "ADVISORY"
HUMAN_FINAL = {
    "voices": "Every character's voice stays the same across all segments and matches the approved voices",
    "lip_sync": "Lip-sync and sound timing look and sound right through the whole ad (watched with sound)",
    "performance": "Expressions, emotion and delivery read naturally",
    "consistency": "Characters, wardrobe, props and product stay consistent across segments",
    "story_and_pacing": "The story, order and pacing work as one advertisement; the ending lands naturally",
    "joins": "Every join between segments looks and sounds continuous (watch the join previews)",
    "claims": "Nothing shown or said overstates the product; no captions or unapproved text appear",
}
SSIM_OK = 0.95


def _sha(o):
    return hashlib.sha256(json.dumps(o, sort_keys=True, default=str).encode()).hexdigest()


def _c(check, status, kind, detail, **k):
    return {"check": check, "status": status, "evidence": kind, "detail": detail, **k}


def _subtitle_streams(path):
    from ..research.media import _tool
    r = media.run([_tool("ffprobe"), "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", str(path)],
                  check=False, timeout=60)
    types = [s.get("codec_type") for s in json.loads(r.stdout or "{}").get("streams", [])]
    return [t for t in types if t not in ("video", "audio")]


def run_checks(studio, uid, tl, prof, *, transcriber=None, make_previews=True, actor="delivery"):
    asm = A.get(studio, uid)
    root = Path(studio.root)
    out = root / asm["output_ref"]
    work = out.parent
    checks = []
    info = media.probe(out)
    d = tl["delivery"]
    # ---------------- technical (deterministic)
    dec = media.decode_check(out)
    checks.append(_c("decode_integrity", PASS if dec["ok"] else FAIL, "deterministic",
                     "every frame and sample decodes" if dec["ok"] else f"decoder errors: {dec['errors'][:3]}"))
    gw, gh = d["geometry"]
    v = info["video"]
    checks.append(_c("resolution", PASS if (v["width"], v["height"]) == (gw, gh) else FAIL, "deterministic",
                     f"{v['width']}x{v['height']} (expected {gw}x{gh}; 480p vertical, never upscaled)"))
    ft = media.frame_table(out)
    checks.append(_c("frame_count", PASS if len(ft) == d["total_frames"] else FAIL, "deterministic",
                     f"{len(ft)} decoded frames (timeline: {d['total_frames']}: no missing, repeated or dropped "
                     "frames overall)"))
    fps = float(Fraction(d["fps"]))
    vdur = (len(ft) / fps) if ft else 0.0
    checks.append(_c("duration", PASS if abs(vdur - d["duration_seconds"]) <= 1.01 / fps else FAIL,
                     "deterministic", f"{vdur:.3f} s (timeline {d['duration_seconds']:.3f} s; natural final segment, "
                     "nothing padded or sped up)"))
    checks.append(_c("audio_present", PASS if info["has_audio"] else FAIL, "deterministic",
                     f"{info['audio']}" if info["has_audio"] else "no audio stream"))
    if info["has_audio"]:
        gap = abs((info["audio"]["duration"] or 0) - (v["duration"] or vdur))
        checks.append(_c("av_length", PASS if gap <= 0.1 else HUMAN, "deterministic",
                         f"audio and video lengths differ by {gap:.3f} s"))
    extra = _subtitle_streams(out)
    checks.append(_c("no_captions_or_extra_streams", PASS if not extra else FAIL, "deterministic",
                     "no subtitle/data streams; nothing was drawn on the picture by the assembler"
                     if not extra else f"unexpected streams: {extra}"))
    # ---------------- untouched-interval preservation
    if asm["render"]["mode"] == "stream_copy":
        full = A.compile_timeline(studio, asm["project"], profile=prof)          # has frame hashes
        ident = A.segment_identity(out, full)
        for r in ident:
            checks.append(_c(f"preserved_seg{r['segment']:02d}", PASS if r["identical"] else FAIL, "deterministic",
                             f"stream copy: {r['frames']} decoded frames, {r['frames_differing']} differ from the "
                             "approved source (exact decoded-frame identity)", segment=r["segment"]))
    else:
        for r in A.segment_similarity(out, tl, root):
            ok = r["ssim"] is not None and r["ssim"] >= SSIM_OK
            checks.append(_c(f"preserved_seg{r['segment']:02d}", PASS if ok else HUMAN, "deterministic",
                             f"re-encoded: SSIM {r['ssim']} vs the approved source (threshold {SSIM_OK}); perceptual "
                             "similarity, not bit identity", segment=r["segment"]))
    set_ok = A.set_state(studio, uid, "audiovisual_review", actor=actor, detail="technical checks recorded")
    # ---------------- transcript (statistical) + dialogue against the immutable ledger
    words, tr_info = None, None
    lines = []
    for it in tl["items"]:
        for ln, txt in zip(it["lines"], it["line_texts"]):
            lines.append({"line_id": ln["line_id"], "text": txt, "speaker": ln["speaker"], "segment": it["index"]})
    from ..learning.store import is_production_root
    if transcriber is None:
        from ..inspection import transcribe
        transcriber = transcribe.get("faster-whisper", studio.root)
    ok_tr, why_tr = transcriber.available()
    if getattr(transcriber, "synthetic", False) and is_production_root(studio.root):
        ok_tr, why_tr = False, "a simulated transcript cannot be evidence in the real studio"
    if ok_tr:
        tr = transcriber.transcribe(out)
        words = [w for s in tr.get("segments", []) for w in s.get("words", [])]
        cmp = dialogue.compare(lines, tr, duration=info["duration"])
        tr_info = {"backend": tr.get("backend"), "model": tr.get("model"), "synthetic": bool(tr.get("synthetic")),
                   "overall": cmp["overall"], "differences": cmp["differences"]}
        status = {"match": PASS, "mismatch_confirmed": FAIL}.get(cmp["overall"], HUMAN)
        diffs = cmp["differences"]
        for df in diffs:
            t0 = df.get("start")
            df["segment"] = next((it["index"] for it in tl["items"] if t0 is not None and
                                  it["out"]["start_seconds"] <= t0 < it["out"]["end_seconds"]), None)
        checks.append(_c("dialogue_once_in_order", status, "statistical_transcript",
                         f"assembled audio transcribed locally ({tr.get('backend')}{', SYNTHETIC' if tr.get('synthetic') else ''}): "
                         f"{cmp['overall']}; {len(diffs)} difference(s). Speaker identity is not verified by this.",
                         differences=diffs[:20]))
        if words and info["duration"] and words[-1].get("end", 0) > info["duration"] - 0.05:
            checks.append(_c("end_of_ad", HUMAN, "statistical_transcript",
                             "the last word ends at the very end of the file: listen for truncation"))
        else:
            checks.append(_c("end_of_ad", PASS, "statistical_transcript",
                             "the last transcribed word ends before the end of the file"))
    else:
        checks.append(_c("dialogue_once_in_order", UNVERIFIED, "statistical_transcript",
                         f"no local transcript ({why_tr}): a person must listen to every line"))
    # ---------------- joins (measured) + loudness
    seams, tech = A.seam_checks(out, tl, work, words=words)
    for s in seams:
        st = {"natural": PASS, "suspicious": HUMAN, "discontinuous": FAIL}[s["status"]]
        checks.append(_c(f"join_{s['after_segment']:02d}_{s['before_segment']:02d}", st, "deterministic",
                         ("; ".join(s["reasons"]) or "no measured discontinuity") + f" (intended: {s['intended'].get('kind')})",
                         t=s["t"], segment=s["before_segment"]))
    for f in tech["findings"]:
        if f["check"] in ("black_frames", "frozen_frames", "timestamps_monotonic", "duplicate_frame_run") \
                and f["status"] in ("confirmed_defect", "suspicious"):
            seg = next((it["index"] for it in tl["items"] if f.get("start") is not None and
                        it["out"]["start_seconds"] <= f["start"] < it["out"]["end_seconds"]), None)
            checks.append(_c(f"{f['check']}@{f.get('start')}", FAIL if f["status"] == "confirmed_defect" else HUMAN,
                             "deterministic", f"{f['measured']} {f.get('note', '')}".strip(), t=f.get("start"),
                             segment=seg))
    lo = A.loudness(out)
    tgt = prof["review_loudness"]
    if lo["integrated_lufs"] is None:
        checks.append(_c("loudness", ADVISORY, "deterministic", "no measurable programme loudness"))
    else:
        within = abs(lo["integrated_lufs"] - tgt["integrated_lufs"]) <= tgt["tolerance_lu"] and \
            (lo["true_peak_dbtp"] is None or lo["true_peak_dbtp"] <= tgt["true_peak_dbtp"])
        checks.append(_c("loudness", PASS if within else ADVISORY, "deterministic",
                         f"{lo['integrated_lufs']} LUFS integrated, true peak {lo['true_peak_dbtp']} dBTP, LRA "
                         f"{lo['lra_lu']} LU (review target {tgt['integrated_lufs']} LUFS / {tgt['true_peak_dbtp']} dBTP; "
                         "advisory, never applied automatically)", measured=lo))
    # ---------------- boundary previews from the approved sources (repairs included)
    previews = []
    if make_previews:
        from ..continuity.preview import make_transition_preview
        for a, b in zip(tl["items"], tl["items"][1:]):
            try:
                p = make_transition_preview(root / a["file"], root / b["file"], work / "previews",
                                            label=f"join-{a['index']:02d}-{b['index']:02d}")
                previews.append({"after_segment": a["index"], "before_segment": b["index"],
                                 "file": str(Path(p["preview"]).relative_to(root)).replace("\\", "/")})
            except Exception as e:  # noqa: BLE001 - a missing preview is reported, not hidden
                previews.append({"after_segment": a["index"], "before_segment": b["index"], "error": str(e)[:200]})
    # ---------------- human checks (always) + anything unverified becomes a human item
    for k, q in HUMAN_FINAL.items():
        checks.append(_c(f"human_{k}", HUMAN, "human", q))
    blocking = [c for c in checks if c["status"] == FAIL]
    qc = {"checks": checks, "blocking": [c["check"] for c in blocking], "transcript": tr_info, "seams": seams,
          "previews": previews, "loudness": lo,
          "coverage": "FFmpeg measurements of the whole file; local transcript of the whole audio track; 4 frames "
                      "around each join; no continuous video understanding; voices/lip-sync/emotion are human checks"}
    if blocking:
        A.set_state(studio, uid, "blocked", actor=actor, detail="blocking findings: " + ", ".join(qc["blocking"]),
                    qc_json=qc)
    else:
        A.set_state(studio, uid, "ready_for_owner_review", actor=actor, detail="ready for the owner's final review",
                    qc_json=qc)
    del set_ok
    return A.get(studio, uid)


# ============================================================================ final review / approval / export
def review_package(studio, uid):
    asm = A.get(studio, uid)
    qc = asm["qc"] or {"checks": []}
    items = [c for c in qc["checks"] if c["status"] in (HUMAN, UNVERIFIED)]
    reasons = []
    if asm["state"] != "ready_for_owner_review":
        reasons.append(f"assembly is {asm['state']}")
    out = Path(studio.root) / asm["output_ref"] if asm.get("output_ref") else None
    if out is None or not out.is_file() or media.sha256(out) != asm["output_sha256"]:
        reasons.append("the draft file is missing or was modified")
    tl = A.compile_timeline(studio, asm["project"], profile=asm["profile"])
    if tl["inputs_sha256"] != asm["inputs_sha256"] or not tl["ready"]:
        reasons.append("an input changed since this draft was made (stale): assemble again")
    subject = (f"final-approve:{asm['project']}:{uid}:{(asm['output_sha256'] or '')[:16]}:{asm['inputs_sha256'][:16]}:"
               + _sha([(c["check"], c["status"]) for c in qc["checks"]])[:16])
    return {"assembly": uid, "project": asm["project"], "subject": subject, "attest": items,
            "blocking": qc.get("blocking", []), "can_approve": not reasons, "reasons": reasons,
            "output_sha256": asm["output_sha256"], "inputs_sha256": asm["inputs_sha256"]}


def approve_final(studio, uid, confirmation, *, attest, notes=None):
    """OWNER ONLY: approve the exact draft bytes + inputs. Every human/unverified item must be attested True."""
    A.refresh_staleness(studio, A.get(studio, uid)["project"])
    pkg = review_package(studio, uid)
    human.require(confirmation, pkg["subject"])
    if not pkg["can_approve"]:
        raise DeliveryError("NOT_READY", "; ".join(pkg["reasons"]))
    missing = [c["check"] for c in pkg["attest"] if (attest or {}).get(c["check"]) is not True]
    if missing:
        raise DeliveryError("CHECKS_NOT_CONFIRMED", f"confirm each item you checked yourself: {missing}")
    with db.transaction(studio.conn):
        studio.conn.execute("INSERT INTO final_decisions(created_at, assembly_uid, project, decision, output_sha256, "
                            "inputs_sha256, channel, operator, nonce, notes) VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (studio.now_iso(), uid, pkg["project"], "approved", pkg["output_sha256"],
                             pkg["inputs_sha256"], confirmation.channel, confirmation.operator, confirmation.nonce,
                             (notes or "")[:2000] + f" | attested: {sorted(attest)}"))
    out = A.set_state(studio, uid, "approved", actor=f"owner ({confirmation.channel})", detail="final approval")
    # learning link: an evidence-bound record tied to the exact versions (creative approval, NOT commercial performance)
    segs = ", ".join(f"SEG{s['index']:02d} v{s['version']} ({s['provenance']['kind']})" for s in out["manifest"]["segments"])
    studio.learning.record_success(kind="other", project=pkg["project"],
                                   description=f"owner approved final assembly {uid} ({out['render']['mode']}): {segs}. "
                                               "Creative approval only; says nothing about commercial performance.",
                                   evidence=[f"final_decisions:{uid}", f"output_sha256:{pkg['output_sha256']}",
                                             f"inputs_sha256:{pkg['inputs_sha256']}"],
                                   synthetic=bool(out["synthetic"]))
    return out


def request_final_changes(studio, uid, confirmation, *, feedback):
    pkg = review_package(studio, uid)
    sub = f"final-changes:{uid}:{(pkg['output_sha256'] or '')[:16]}"
    human.require(confirmation, sub)
    fb = studio.learning.record_feedback(feedback, project=pkg["project"], source="owner", recorded_by="final-review",
                                         synthetic=bool(A.get(studio, uid)["synthetic"]))
    with db.transaction(studio.conn):
        studio.conn.execute("INSERT INTO final_decisions(created_at, assembly_uid, project, decision, output_sha256, "
                            "inputs_sha256, channel, operator, nonce, notes) VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (studio.now_iso(), uid, pkg["project"], "changes_requested", pkg["output_sha256"] or "",
                             pkg["inputs_sha256"], confirmation.channel, confirmation.operator, confirmation.nonce,
                             f"feedback {fb['uid']}"))
    A.set_state(studio, uid, "blocked", actor="owner", detail=f"owner requested changes (feedback {fb['uid']})")
    return fb["uid"]


def changes_subject(studio, uid):
    return f"final-changes:{uid}:{(A.get(studio, uid)['output_sha256'] or '')[:16]}"


def export(studio, uid, *, actor="delivery"):
    """Copy the APPROVED bytes to outputs/<project>/ with an audit report. Refuses stale or unapproved assemblies."""
    asm = A.get(studio, uid)
    A.refresh_staleness(studio, asm["project"])
    asm = A.get(studio, uid)
    if asm["state"] == "exported":
        row = studio.conn.execute("SELECT * FROM delivery_exports WHERE assembly_uid=? ORDER BY id DESC LIMIT 1",
                                  (uid,)).fetchone()
        return dict(row)
    if asm["state"] != "approved":
        raise DeliveryError("NOT_APPROVED", f"{uid} is {asm['state']}; only an owner-approved, current assembly exports")
    dec = studio.conn.execute("SELECT * FROM final_decisions WHERE assembly_uid=? AND decision='approved' ORDER BY id "
                              "DESC LIMIT 1", (uid,)).fetchone()
    root = Path(studio.root)
    src = root / asm["output_ref"]
    if dec is None or dec["output_sha256"] != media.sha256(src) or dec["inputs_sha256"] != asm["inputs_sha256"]:
        raise DeliveryError("APPROVAL_MISMATCH", "the approval does not match these exact bytes and inputs")
    odir = root / "outputs" / asm["project"]
    odir.mkdir(parents=True, exist_ok=True)
    dest = odir / f"{asm['project']}-{uid}.mp4"
    if dest.exists():
        raise DeliveryError("EXISTS", f"{dest} exists; exports are never overwritten")
    tmp = dest.with_suffix(".part")
    shutil.copyfile(src, tmp)
    if media.sha256(tmp) != dec["output_sha256"]:
        tmp.unlink()
        raise DeliveryError("COPY_MISMATCH", "the copied bytes differ from the approved bytes")
    tmp.replace(dest)
    report = {"assembly": uid, "project": asm["project"], "approved_bytes_sha256": dec["output_sha256"],
              "inputs_sha256": asm["inputs_sha256"], "approved_at": dec["created_at"], "approved_via": dec["channel"],
              "manifest": asm["manifest"], "render": {k: v for k, v in asm["render"].items() if k != "probe"},
              "probe": asm["render"].get("probe"), "qc": asm["qc"],
              "costs": _costs(studio, asm["project"]), "published": False,
              "note": "Export = a local file for the owner. Nothing was uploaded or published."}
    rep = odir / f"{asm['project']}-{uid}.audit.json"
    rep.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    md = odir / f"{asm['project']}-{uid}.audit.md"
    md.write_text(_report_md(report), encoding="utf-8")
    rel = lambda p: str(p.relative_to(root)).replace("\\", "/")  # noqa: E731
    with db.transaction(studio.conn):
        n = studio.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM delivery_exports").fetchone()["n"]
        studio.conn.execute("INSERT INTO delivery_exports(id, uid, created_at, assembly_uid, project, file_ref, sha256, "
                            "report_ref, report_sha256) VALUES (?,?,?,?,?,?,?,?,?)",
                            (n, f"EXP-{n:06d}", studio.now_iso(), uid, asm["project"], rel(dest), dec["output_sha256"],
                             rel(rep), media.sha256(rep)))
    A.set_state(studio, uid, "exported", actor=actor, detail=rel(dest))
    return dict(studio.conn.execute("SELECT * FROM delivery_exports WHERE id=?", (n,)).fetchone())


def _costs(studio, project):
    rows = studio.conn.execute("SELECT reason, status, estimated_micro, actual_micro FROM budget_transactions WHERE "
                               "project=?", (project,)).fetchall() if studio.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='budget_transactions'").fetchone() else []
    return [dict(r) for r in rows]


def _report_md(r):
    q = r["qc"] or {"checks": []}
    lines = [f"# Delivery audit report — {r['project']} / {r['assembly']}", "",
             f"- Approved bytes SHA-256: `{r['approved_bytes_sha256']}`", f"- Inputs fingerprint: `{r['inputs_sha256']}`",
             f"- Approved at {r['approved_at']} via {r['approved_via']}", f"- Render mode: {r['render']['mode']} "
             f"({r['render']['why']})", "- Published or uploaded: **no**", "", "## Segments", ""]
    for s in r["manifest"]["segments"]:
        lines.append(f"- SEG{s['index']:02d} v{s['version']} `{s['sha256'][:16]}…` ({s['provenance']['kind']}), output "
                     f"{s['out']['start_seconds']:.3f}-{s['out']['end_seconds']:.3f} s")
    lines += ["", "## Checks", "", "| Check | Status | Evidence | Detail |", "|---|---|---|---|"]
    for c in q["checks"]:
        lines.append(f"| {c['check']} | {c['status']} | {c['evidence']} | {str(c['detail']).replace('|', '/')[:200]} |")
    lines += ["", f"Coverage: {q.get('coverage', '')}", ""]
    return "\n".join(lines)


__all__ = ["run_checks", "review_package", "approve_final", "request_final_changes", "changes_subject", "export",
           "HUMAN_FINAL"]
