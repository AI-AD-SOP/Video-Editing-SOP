"""`studio inspect ...` commands (Phase 9: inspection, QC, defects, repair). Local only: no network, no credits.

CLAUDE / ANYONE:   segment, file, frames, transcribe, dialogue, transition, review (AI kind), defects, defect, qc,
                   repair-plan, repair-show, repair-preview, repair-apply (levels 1-2, local, free), reinspect,
                   restore-version (earlier take's exact bytes as a new version, local, free),
                   resplice (a paid repair's replacement re-spliced from a later, silent point; local, free),
                   reference, runs, report
OWNER ONLY (terminal confirmation): review --kind human, defect-confirm --method human, defect-resolve,
                   reference-confirm-frames (records that a person viewed the frames)
PAID repairs (levels 4-6) have NO command: they run only inside the pipeline (studio.pipeline.generate_repair /
generate_segment) through the gates, the OD-011 cost notice and the budget guard.
"""

import json
from pathlib import Path

from .errors import StudioError
from .human import confirm_in_terminal


def _p(o):
    print(json.dumps(o, indent=2, default=str, ensure_ascii=False))


def _tr(s, a):
    from .inspection import transcribe
    return transcribe.get(getattr(a, "transcriber", None) or "faster-whisper", s.root)


def cmd_segment(s, a):
    from .inspection.engine import inspect_segment
    r = inspect_segment(s, a.project, a.index, a.version, transcriber=_tr(s, a), primed=not a.no_primed, force=a.force)
    _p({k: r[k] for k in ("run_uid", "project", "segment_index", "version_no", "runs", "defects", "frames",
                          "plan_ledger_conflicts", "not_inspected_here")} |
       {"dialogue": r["dialogue"]["overall"], "transcript": r["transcript"],
        "technical": [f for f in r["technical"]["findings"] if f["status"] not in ("pass", "info")],
        "audio": [f for f in r["audio"]["findings"] if f["status"] not in ("pass", "info")],
        "shots": [f for f in r["shots"]["findings"] if f["status"] != "pass"]})


def cmd_file(s, a):
    from .inspection import audio, shots, technical
    t = technical.inspect(a.file, {"short_side": a.short_side, "duration": a.duration, "audio_expected": not a.no_audio})
    out = {"technical": t["findings"], "cuts": shots.detect(a.file)}
    if t["info"] and t["info"]["has_audio"]:
        out["audio"] = audio.inspect(a.file, info=t["info"])["findings"]
    _p(out)


def cmd_frames(s, a):
    from .inspection import engine, frames, media
    _, ver, path, sha = engine.locate(s, a.project, a.index, a.version)
    info = media.probe(path)
    susp = [{"start": a.interval[0], "end": a.interval[1], "why": "requested_interval"}] if a.interval else []
    samples = frames.plan_samples(info["video"]["duration"] or info["duration"], info["video"]["fps"], every=a.every,
                                  boundaries=[{"t": t, "why": "requested_time"} for t in a.at or []], suspicious=susp,
                                  dense_fps=a.dense_fps, full=a.full, total_frames=info["video"].get("frames"))
    base = engine.evidence_dir(s.root, a.project, a.index, ver["version_no"], sha) / "extra"
    k = 1
    while (base / f"set-{k}").exists():
        k += 1
    m = frames.extract(path, samples, base / f"set-{k}" / "frames", version=ver["version_no"], project=a.project,
                       segment_index=a.index)
    m["contact_sheets"] = frames.contact_sheets(path, samples, base / f"set-{k}" / "sheets")
    (base / f"set-{k}" / "frames" / "manifest.json").write_text(json.dumps(m, indent=1), encoding="utf-8")
    _p({"manifest": str((base / f"set-{k}").relative_to(s.root)), "coverage": m["coverage"],
        "contact_sheets": [x["file"] for x in m["contact_sheets"]]})


def cmd_transcribe(s, a):
    tr = _tr(s, a)
    ok, why = tr.available()
    if not ok:
        raise StudioError("TRANSCRIBER_UNAVAILABLE", why)
    r = tr.transcribe(a.file)
    _p({"backend": r["backend"], "model": r["model"], "text": r["text"], "processing_seconds": r["processing_seconds"],
        "words": r["words"] if a.words else len(r["words"]),
        "note": "internal QC transcript (local, never uploaded, never used as captions)"})


def cmd_dialogue(s, a):
    from .inspection.engine import latest_summary
    seg = s.segments.get(a.project, a.index)
    r = latest_summary(s, a.project, a.index, a.version or seg.current_version)
    if r is None:
        raise StudioError("NOT_INSPECTED", "run `studio inspect segment` first")
    _p(r["dialogue"])


def cmd_transition(s, a):
    from .inspection.transition import inspect_transition
    _p(inspect_transition(s, a.project, a.index, tail=a.tail, head=a.head))


def cmd_review(s, a):
    from .inspection import review
    seg = s.segments.get(a.project, a.index)
    v = a.version or seg.current_version
    conf = None
    if a.kind == "human":
        conf = confirm_in_terminal(review.human_subject(a.project, a.index, v, a.category, a.verdict),
                                   f"OWNER REVIEW: you are recording YOUR verdict '{a.verdict}' for {a.category} of "
                                   f"{a.project} segment {a.index} v{v}, from {a.method}.\nNotes: {a.notes}")
    findings = json.loads(Path(a.findings).read_text(encoding="utf-8")) if a.findings else []
    _p(review.record_review(s, a.project, a.index, v, reviewer=a.reviewer, reviewer_kind=a.kind, category=a.category,
                            verdict=a.verdict, method=a.method, notes=a.notes, manifest=a.manifest,
                            frame_ids=[x for x in (a.frames or "").split(",") if x],
                            sheets=[x for x in (a.sheets or "").split(",") if x], findings=findings,
                            synthetic=a.synthetic, confirmation=conf))


def cmd_defects(s, a):
    from .inspection.defects import DefectStore
    rows = DefectStore(s).list(a.project, a.segment, a.version, status=a.status)
    for d in rows:
        print(f"{d['uid']}  seg {d['segment_index']} v{d['version_no']}  {d['severity']:<20} {d['verification']:<10} "
              f"{d['status']:<10} {d['category']:<22} {d['start_s'] if d['start_s'] is not None else '-':>6}s  "
              f"{d['description'][:90]}")
    if not rows:
        print("no defects recorded")


def cmd_defect(s, a):
    from .inspection.defects import DefectStore
    ds = DefectStore(s)
    _p({**ds.get(a.uid), "history": ds.history(a.uid)})


def cmd_defect_confirm(s, a):
    from .inspection.defects import DefectStore
    ds = DefectStore(s)
    conf = None
    if a.method == "human":
        d = ds.get(a.uid)
        conf = confirm_in_terminal(ds.confirm_subject(a.uid), f"OWNER: confirm that {a.uid} is a real defect:\n"
                                   f"  {d['description']}\n  evidence: {a.evidence}")
    _p(ds.confirm(a.uid, method=a.method, evidence=a.evidence, actor="cli", note=a.note or "", confirmation=conf))


def cmd_defect_resolve(s, a):
    from .inspection.defects import DefectStore
    ds = DefectStore(s)
    d = ds.get(a.uid)
    conf = confirm_in_terminal(ds.resolve_subject(a.uid, a.variation),
                               f"OWNER: mark {a.uid} as {'an ACCEPTABLE VARIATION' if a.variation else 'NOT A DEFECT'}"
                               f"{' (MANDATORY requirement)' if d['mandatory'] else ''}:\n  {d['description']}\n"
                               f"  reason: {a.reason}")
    _p(ds.reject(a.uid, reason=a.reason, confirmation=conf, as_variation=a.variation))


def cmd_defect_decide(s, a):
    """OD-015: Claude confirms or rejects a defect itself, from inspected evidence (works only while the owner's
    delegation is active). Never approves a segment."""
    from .inspection.defects import DELEGATED, DefectStore
    ds = DefectStore(s)
    if a.decision == "confirm":
        _p(ds.confirm(a.uid, method=DELEGATED, evidence=a.evidence, actor="claude-cli", note=a.note or ""))
    else:
        _p(ds.reject(a.uid, reason=a.note or " ".join(a.evidence), confirmation=DELEGATED))


def cmd_qc(s, a):
    from .inspection.qcbuild import build_report, run_qc
    if a.dry_run:
        from .qc import evaluate_report
        r = build_report(s, a.project, a.index)
        _p({"checks": [(c["category"], c["status"], c["method"], c["notes"][:120]) for c in r["checks"]],
            "outcome": evaluate_report(r).__dict__})
        return
    r = run_qc(s, a.project, a.index)
    _p({"outcome": r["outcome"], "recorded": r["recorded"], "state": r.get("state"), "file": r.get("file"),
        "checks": [(c["category"], c["status"], c["method"]) for c in r["report"]["checks"]]})


def cmd_repair_plan(s, a):
    from .inspection.repair import plan_repairs
    out = plan_repairs(s, a.project, a.index, a.defects, single_shot=getattr(a, "single_shot", False),
                       seen_cuts=getattr(a, "cut", None) or (), picture_only=getattr(a, "picture_only", False))
    _p([{"uid": p["uid"], "level": p["level"], "status": p["status"], "estimate_credits": p["estimate_credits"],
         "replaced": p["plan"]["footage_replaced"], "blockers": p["plan"]["blockers"],
         "verification_needed": p["plan"]["verification_needed"]} for p in out] or "no open defects to plan for")


def cmd_repair_show(s, a):
    from .inspection.repair import get_plan
    p = get_plan(s, a.uid)
    p["attempts"] = [dict(r) for r in s.conn.execute("SELECT * FROM repair_attempts WHERE plan_uid=? ORDER BY id",
                                                     (a.uid,))]
    _p(p)


def cmd_repair_preview(s, a):
    """Show what would change. For local levels, also render the edited file as a preview (not registered)."""
    from .inspection import engine, loop, repair
    p = repair.get_plan(s, a.uid)
    out = {"plan": a.uid, "level": p["level"], "level_name": p["plan"]["level_name"], "status": p["status"],
           "replaced": p["plan"]["footage_replaced"], "preserved": p["plan"]["footage_preserved"],
           "dialogue": p["plan"]["exact_dialogue"], "estimate": p["plan"]["estimate"], "risks": p["plan"]["risks"]}
    if p["level"] <= 2 and p["status"] == "proposed":
        _, ver, src, _ = engine.locate(s, p["project"], p["segment_index"])
        summary = engine.latest_summary(s, p["project"], p["segment_index"], ver["version_no"])
        d = Path(s.root) / "projects" / p["project"] / "derived" / "repairs" / a.uid
        k = 1
        while (d / f"preview-{k}.mp4").exists():
            k += 1

        o, rep, _ = loop._local_edit(p, src, summary, d / f"preview-{k}.mp4")
        out["preview_file"] = str(Path(o).relative_to(s.root))
        out["preview_note"] = "preview only: not registered as a version; footage unchanged"
    _p(out)


def cmd_repair_apply(s, a):
    from .inspection import loop, repair
    p = repair.get_plan(s, a.uid)
    if p["level"] > 2:
        raise StudioError("PAID_REPAIR_NO_CLI", "levels 4-6 generate footage and run only inside the pipeline (gates, "
                          "OD-011 cost notice, budget guard). Level 3 needs the owner's decision.")
    _p(loop.execute_plan(s, p["project"], p["segment_index"], a.uid, transcriber=_tr(s, a)))


def cmd_composite(s, a):
    from .inspection import loop
    pieces = [tuple(float(x) if i else int(x) for i, x in enumerate(p.split(":"))) for p in a.piece]
    _p(loop.composite_takes(s, a.project, a.index, pieces, reason=a.reason))


def cmd_restore_version(s, a):
    from .inspection import loop
    _p(loop.restore_version(s, a.project, a.index, a.from_version, reason=a.reason))


def cmd_dim_region(s, a):
    from .inspection import loop
    _p(loop.dim_region_by_owner(s, a.project, a.index, region=a.region, start=a.start, end=a.end,
                                decision_id=a.decision, reason=a.reason, from_version=a.from_version))


def cmd_paint_text(s, a):
    from .inspection import loop, media
    font = a.font or media.first_font("C:/Windows/Fonts/segoeprb.ttf",
                                      "/System/Library/Fonts/Supplemental/Bradley Hand Bold.ttf")
    _p(loop.paint_text_by_owner(s, a.project, a.index, text=a.text, start=a.start, end=a.end, font=font,
                                decision_id=a.decision, reason=a.reason, from_version=a.from_version,
                                more=[(t, float(x), float(y)) for t, x, y in (m.rsplit(":", 2) for m in a.also)]))


def cmd_grade(s, a):
    from .inspection import loop
    _p(loop.grade_interval(s, a.project, a.index, start=a.start, end=a.end, contrast=a.contrast,
                           brightness=a.brightness, saturation=a.saturation, reason=a.reason))


def cmd_time_card(s, a):
    from .inspection import loop
    _p(loop.time_card(s, a.project, a.index, text=a.text, reason=a.reason, start=a.start, end=a.end, rewind=a.rewind,
                     from_version=a.from_version))


def cmd_clean_audio(s, a):
    from .inspection import loop
    _p(loop.clean_audio(s, a.project, a.index, reason=a.reason,
                        fill=[[float(x) for x in f.split(":")] for f in a.fill] or None, from_version=a.from_version))


def cmd_carry_sound(s, a):
    from .inspection import loop
    _p(loop.carry_sound(s, a.project, a.index, from_version=a.from_version, until=a.until, reason=a.reason))


def cmd_resplice(s, a):
    from .inspection import loop
    _p(loop.resplice_replacement(s, a.project, a.index, a.plan, replacement_in=a.replacement_in, reason=a.reason,
                                 replacement_out=a.replacement_out, extend_out=a.extend_out))


def cmd_reinspect(s, a):
    from .inspection import loop, repair
    p = repair.get_plan(s, a.uid)
    if not p["result_version_no"]:
        raise StudioError("NOT_APPLIED", "the plan has not produced a version yet")
    edit = s.conn.execute("SELECT uid FROM media_edits WHERE output_ref LIKE ? AND operation != 'boundary_inspection' "
                          "ORDER BY id DESC", (f"%seg-{p['segment_index']:02d}%v{p['result_version_no']}.mp4",)).fetchone()
    _p(loop.verify_repair(s, p["project"], p["segment_index"], a.uid, p["result_version_no"], kind="reinspection",
                          edit_uid=edit["uid"] if edit else None, transcriber=_tr(s, a)))


def cmd_reference(s, a):
    from .inspection.reference import analyze_reference
    _p(analyze_reference(s, a.file, advertiser=a.advertiser, collection=a.collection, ad_identifier=a.ad_id,
                         transcriber=_tr(s, a), permission=a.permission))


def cmd_reference_confirm_frames(s, a):
    from .research.media import confirm_frame_review
    from .research.store import ResearchStore
    if a.reviewer.lower().startswith("owner"):
        confirm_in_terminal(f"reference-frames:{a.ad_uid}:{a.frames}", f"OWNER: you viewed {a.frames} frames of {a.ad_uid}")
    _p(confirm_frame_review(ResearchStore(s), a.ad_uid, frames_reviewed=a.frames, reviewer=a.reviewer, notes=a.notes))


def cmd_runs(s, a):
    for r in __import__("studio.inspection.cache", fromlist=["x"]).InspectionCache(s).list(a.project, a.segment):
        print(f"{r['uid']}  {r['created_at']}  seg {r['segment_index']} v{r['version_no']}  {r['analyzer']:<20} "
              f"{r['status']:<11} {r['media_sha256'][:12]}")


def cmd_report(s, a):
    from .inspection.report import owner_report
    r = owner_report(s, a.project, a.index)
    print(r["markdown"])
    print(f"\n(saved to {r['file']})")


def register(sub):
    ins = sub.add_parser("inspect", help="Phase 9 inspection, QC, defects and repair (local)").add_subparsers(
        dest="icmd", required=True)

    def seg(x, version=True):
        x.add_argument("project")
        x.add_argument("index", type=int)
        if version:
            x.add_argument("--version", type=int)
        return x

    x = seg(ins.add_parser("segment", help="inspect one segment version (technical, audio, shots, dialogue, frames)"))
    x.add_argument("--force", action="store_true", help="ignore cached results")
    x.add_argument("--no-primed", action="store_true", help="skip the script-primed verification transcription")
    x.add_argument("--transcriber", default="faster-whisper")
    x.set_defaults(fn=cmd_segment)
    x = ins.add_parser("file", help="technical + audio + cut detection for any local file (no records)")
    x.add_argument("file"); x.add_argument("--short-side", type=int, default=480)  # noqa: E702
    x.add_argument("--duration", type=float); x.add_argument("--no-audio", action="store_true")  # noqa: E702
    x.set_defaults(fn=cmd_file)
    x = seg(ins.add_parser("frames", help="extra targeted frame extraction + contact sheets"))
    x.add_argument("--every", type=float, default=0.0); x.add_argument("--at", type=float, nargs="*")  # noqa: E702
    x.add_argument("--interval", type=float, nargs=2); x.add_argument("--dense-fps", type=float, default=8.0)  # noqa: E702
    x.add_argument("--full", action="store_true", help="every frame (only when justified)")
    x.set_defaults(fn=cmd_frames)
    x = ins.add_parser("transcribe", help="local transcription of a file (internal)")
    x.add_argument("file"); x.add_argument("--words", action="store_true")  # noqa: E702
    x.add_argument("--transcriber", default="faster-whisper"); x.set_defaults(fn=cmd_transcribe)  # noqa: E702
    x = seg(ins.add_parser("dialogue", help="show the exact script comparison of the latest inspection"))
    x.set_defaults(fn=cmd_dialogue)
    x = seg(ins.add_parser("transition", help="inspect the join from the approved previous segment"), version=False)
    x.add_argument("--tail", type=float, default=3.0); x.add_argument("--head", type=float, default=3.0)  # noqa: E702
    x.set_defaults(fn=cmd_transition)
    x = seg(ins.add_parser("review", help="record an AI review (or, OWNER ONLY, a human review) bound to evidence"))
    x.add_argument("--category", required=True); x.add_argument("--verdict", required=True)  # noqa: E702
    x.add_argument("--kind", choices=["ai", "human"], default="ai"); x.add_argument("--reviewer", required=True)  # noqa: E702
    x.add_argument("--method", required=True); x.add_argument("--notes", required=True)  # noqa: E702
    x.add_argument("--manifest"); x.add_argument("--frames"); x.add_argument("--sheets")  # noqa: E702
    x.add_argument("--findings", help="JSON file with a list of findings"); x.add_argument("--synthetic", action="store_true")  # noqa: E702
    x.set_defaults(fn=cmd_review)
    x = ins.add_parser("defects", help="list QC defects")
    x.add_argument("project", nargs="?"); x.add_argument("--segment", type=int)  # noqa: E702
    x.add_argument("--version", type=int); x.add_argument("--status")  # noqa: E702
    x.set_defaults(fn=cmd_defects)
    x = ins.add_parser("defect", help="show one defect with its history"); x.add_argument("uid")  # noqa: E702
    x.set_defaults(fn=cmd_defect)
    x = ins.add_parser("defect-confirm", help="confirm a suspected defect (method human = OWNER ONLY)")
    x.add_argument("uid"); x.add_argument("--method", required=True, choices=["deterministic", "transcription", "human"])  # noqa: E702
    x.add_argument("--evidence", nargs="+", required=True); x.add_argument("--note")  # noqa: E702
    x.set_defaults(fn=cmd_defect_confirm)
    x = ins.add_parser("defect-resolve", help="OWNER ONLY: not a defect, or an acceptable variation")
    x.add_argument("uid"); x.add_argument("--reason", required=True)  # noqa: E702
    x.add_argument("--variation", action="store_true"); x.set_defaults(fn=cmd_defect_resolve)  # noqa: E702
    x = ins.add_parser("defect-decide", help="OD-015 (owner-delegated): Claude confirms or rejects a defect itself")
    x.add_argument("uid"); x.add_argument("decision", choices=["confirm", "reject"])  # noqa: E702
    x.add_argument("--evidence", nargs="+", required=True); x.add_argument("--note")  # noqa: E702
    x.set_defaults(fn=cmd_defect_decide)
    x = seg(ins.add_parser("qc", help="build the QC report from inspection evidence and record it"), version=False)
    x.add_argument("--dry-run", action="store_true"); x.set_defaults(fn=cmd_qc)  # noqa: E702
    x = seg(ins.add_parser("repair-plan", help="least-destructive repair plan(s) for open defects"), version=False)
    x.add_argument("--defects", nargs="*")
    x.add_argument("--cut", nargs="*", type=float,
                   help="hard cut time(s) confirmed from frames that the detector missed")
    x.add_argument("--picture-only", action="store_true",
                   help="the repair replaces the picture and keeps the take's own sound (edit mode): spoken lines "
                        "never widen it")
    x.add_argument("--single-shot", action="store_true",
                   help="repair one shot only, never widened into a neighbour: generate the provider minimum and keep "
                        "only the shot's own length (when the owner asks for that shot only)")
    x.set_defaults(fn=cmd_repair_plan)
    x = ins.add_parser("repair-show", help="show a repair plan and its attempts"); x.add_argument("uid")  # noqa: E702
    x.set_defaults(fn=cmd_repair_show)
    x = ins.add_parser("repair-preview", help="what a plan replaces/preserves; renders local-edit previews")
    x.add_argument("uid"); x.set_defaults(fn=cmd_repair_preview)  # noqa: E702
    x = ins.add_parser("repair-apply", help="apply a LOCAL (level 1-2, free) repair plan and re-inspect")
    x.add_argument("uid"); x.add_argument("--transcriber", default="faster-whisper")  # noqa: E702
    x.set_defaults(fn=cmd_repair_apply)
    x = ins.add_parser("restore-version", help="restore an earlier version's exact bytes as a new version (local, free)")
    x.add_argument("project"); x.add_argument("index", type=int)  # noqa: E702
    x.add_argument("--from", dest="from_version", type=int, required=True)
    x.add_argument("--reason", required=True); x.set_defaults(fn=cmd_restore_version)  # noqa: E702
    x = ins.add_parser("composite", help="combine intervals of this segment's own versions into a new version "
                                         "(local, free; e.g. --piece 17:0:7.958 --piece 18:7.375:10.75)")
    x.add_argument("project"); x.add_argument("index", type=int)  # noqa: E702
    x.add_argument("--piece", action="append", required=True, help="VERSION:START:END (seconds)")
    x.add_argument("--reason", required=True); x.set_defaults(fn=cmd_composite)  # noqa: E702
    x = ins.add_parser("resplice", help="re-splice a paid repair's replacement from a later point (silent head only; "
                                        "local, free)")
    x.add_argument("project"); x.add_argument("index", type=int); x.add_argument("plan")  # noqa: E702
    x.add_argument("--from-seconds", dest="replacement_in", type=float, required=True)
    x.add_argument("--to-seconds", dest="replacement_out", type=float, default=None,
                   help="retime the replacement's [from, to] span to fill the slot exactly (pre-recorded narration only)")
    x.add_argument("--run-on-to", dest="extend_out", type=float, default=None,
                   help="a wordless shot runs on in its own take to this point of the replacement (segment grows)")
    x.add_argument("--reason", required=True); x.set_defaults(fn=cmd_resplice)  # noqa: E702
    x = ins.add_parser("grade", help="colour-match one shot of the current version (local, free)")
    x.add_argument("project"); x.add_argument("index", type=int)  # noqa: E702
    x.add_argument("--start", type=float, required=True); x.add_argument("--end", type=float, required=True)  # noqa: E702
    x.add_argument("--contrast", type=float, default=1.0); x.add_argument("--brightness", type=float, default=0.0)  # noqa: E702
    x.add_argument("--saturation", type=float, default=1.0)
    x.add_argument("--reason", required=True); x.set_defaults(fn=cmd_grade)  # noqa: E702
    x = ins.add_parser("time-card", help="the script's on-screen text over the opening with a rewind look (local, free)")
    x.add_argument("project"); x.add_argument("index", type=int); x.add_argument("text")  # noqa: E702
    x.add_argument("--start", type=float, default=0.3); x.add_argument("--end", type=float, default=3.0)  # noqa: E702
    x.add_argument("--rewind", type=float, default=1.0)
    x.add_argument("--from", dest="from_version", type=int, default=None, help="source version (default: current)")
    x.add_argument("--reason", required=True); x.set_defaults(fn=cmd_time_card)  # noqa: E702
    x = ins.add_parser("carry-sound", help="keep an earlier version's sound up to a quiet point, so a word clipped "
                                           "by a repair join finishes (local, free; picture untouched)")
    x.add_argument("project"); x.add_argument("index", type=int)  # noqa: E702
    x.add_argument("--from", dest="from_version", type=int, required=True)
    x.add_argument("--until", type=float, required=True, help="seconds; must be quiet in both versions")
    x.add_argument("--reason", required=True); x.set_defaults(fn=cmd_carry_sound)  # noqa: E702
    x = ins.add_parser("clean-audio", help="remove background hiss from the current version's sound (local, free)")
    x.add_argument("project"); x.add_argument("index", type=int)  # noqa: E702
    x.add_argument("--fill", action="append", default=[], help="start:end:donor_start - replace a stretch with the "
                   "scene's own ambience from donor_start (repeatable)")
    x.add_argument("--from", dest="from_version", type=int, default=None, help="source version (default: current)")
    x.add_argument("--reason", required=True); x.set_defaults(fn=cmd_clean_audio)  # noqa: E702
    x = ins.add_parser("dim-region", help="dim a small static light (a lamp left on) under an owner 'dim_region' "
                                          "decision (local, free)")
    x.add_argument("project"); x.add_argument("index", type=int)  # noqa: E702
    x.add_argument("--region", type=int, nargs=4, required=True, metavar=("X", "Y", "W", "H"))
    x.add_argument("--start", type=float, required=True); x.add_argument("--end", type=float, required=True)  # noqa: E702
    x.add_argument("--decision", required=True); x.add_argument("--reason", required=True)  # noqa: E702
    x.add_argument("--from", dest="from_version", type=int, default=None,
                   help="source version (default: the current version)")
    x.set_defaults(fn=cmd_dim_region)
    x = ins.add_parser("paint-text", help="hand-letter text on a plain tile that drops onto blank paper, under an "
                                          "owner 'paint_text' decision (local, free)")
    x.add_argument("project"); x.add_argument("index", type=int); x.add_argument("text")  # noqa: E702
    x.add_argument("--start", type=float, required=True); x.add_argument("--end", type=float, required=True)  # noqa: E702
    x.add_argument("--font", default=None, help="font file (default: a handwriting font)")
    x.add_argument("--also", nargs="*", default=[], metavar="TEXT:START:END", help="more tiles in the same version")
    x.add_argument("--decision", required=True); x.add_argument("--reason", required=True)  # noqa: E702
    x.add_argument("--from", dest="from_version", type=int, default=None,
                   help="source version (default: the current version)")
    x.set_defaults(fn=cmd_paint_text)
    x = ins.add_parser("reinspect", help="re-inspect the result of a repair plan")
    x.add_argument("uid"); x.add_argument("--transcriber", default="faster-whisper")  # noqa: E702
    x.set_defaults(fn=cmd_reinspect)
    x = ins.add_parser("reference", help="analyze a locally supplied reference ad (research DB, not production)")
    x.add_argument("file"); x.add_argument("--advertiser", required=True); x.add_argument("--collection")  # noqa: E702
    x.add_argument("--ad-id"); x.add_argument("--transcriber", default="faster-whisper")  # noqa: E702
    x.add_argument("--permission", default="owner-supplied for internal creative analysis only")
    x.set_defaults(fn=cmd_reference)
    x = ins.add_parser("reference-confirm-frames", help="record how many reference frames were actually viewed")
    x.add_argument("ad_uid"); x.add_argument("--frames", type=int, required=True)  # noqa: E702
    x.add_argument("--reviewer", required=True); x.add_argument("--notes", required=True)  # noqa: E702
    x.set_defaults(fn=cmd_reference_confirm_frames)
    x = ins.add_parser("runs", help="list cached inspection runs")
    x.add_argument("project", nargs="?"); x.add_argument("--segment", type=int); x.set_defaults(fn=cmd_runs)  # noqa: E702
    x = seg(ins.add_parser("report", help="concise owner review report for a segment"), version=False)
    x.set_defaults(fn=cmd_report)
