"""`studio continuity ...` and `studio asset ...` commands (Phase 7). Thin wrappers over studio.continuity services,
which the future dashboard will call directly.

OWNER ONLY (console confirmation; Claude must never run them): studio continuity accept, studio asset approve,
studio asset reject.
"""

import json
import sys
from pathlib import Path

from .errors import StudioError
from .human import confirm_in_terminal


def _p(obj):
    print(json.dumps(obj, indent=2, default=str, ensure_ascii=False))


def _recs(s, project):
    d = Path(s.root) / "projects" / project
    if not (d / "project.json").is_file():
        raise StudioError("NO_SUCH_PROJECT", f"projects/{project}/project.json not found")
    load = lambda rel: json.loads((d / rel).read_text(encoding="utf-8"))  # noqa: E731
    return d, load("plan/shot-plan.json"), load("script/ledger.json")


def _profile(path):
    return json.loads(Path(path).read_text(encoding="utf-8")) if path else None


def cmd_status(s, a):
    from .continuity.revisions import continuity_status
    _p(continuity_status(s, a.project))


def cmd_state(s, a):
    from .continuity.model import entities, intended_layer, plan_timeline, segment_states
    from .continuity.observations import current_accepted
    _, plan, ledger = _recs(s, a.project)
    if a.layer == "entities":
        return _p(entities(plan))
    if a.layer == "intended":
        return _p(intended_layer(plan))
    if a.layer == "observed":
        if not a.segment:
            raise StudioError("NEED_SEGMENT", "--segment is required for the observed layer")
        row, rec, why = current_accepted(s, a.project, a.segment)
        return _p({"accepted_observation": row and row["uid"], "record": rec, "note": why})
    if a.shot:
        return _p(next(x for x in plan_timeline(plan, ledger) if x["shot_id"] == a.shot))
    segs = segment_states(plan, ledger)
    _p(segs[a.segment] if a.segment else {k: {"begin": v["begin"], "end": v["end"]} for k, v in segs.items()})


def cmd_contracts(s, a):
    from .continuity.contracts import build_contracts, contract_completeness
    _, plan, ledger = _recs(s, a.project)
    cs = build_contracts(plan, ledger)
    if a.id:
        cs = [c for c in cs if c["contract_id"] == a.id]
    elif a.segment:
        seg = next(g for g in plan["segments"] if g["index"] == a.segment)
        cs = [c for c in cs if c["from"] in seg["shot_ids"] or c["to"] in seg["shot_ids"]]
    if a.brief and not a.id:
        for c in cs:
            m = contract_completeness(c)
            print(f"{c['contract_id']:10} {c['boundary_type']:14} {c['classification']:26} "
                  f"{'COMPLETE' if not m else 'MISSING: ' + '; '.join(m)}")
        return
    _p([{**c, "missing": contract_completeness(c)} for c in cs])


def cmd_check(s, a):
    from .continuity.reasoning import check_plan
    _, plan, ledger = _recs(s, a.project)
    found, contracts = check_plan(plan, ledger)
    for d in found:
        print(f"  {d.category:26} {d.code:36} {d.where or d.entity:12} {d.reason}")
    hard = [d for d in found if d.category in ("blocking", "requires_repair")]
    print(f"Planned continuity: {len(contracts)} transition contracts, {len(found)} findings, {len(hard)} must be fixed.")
    print("Deterministic checks only; eyelines, spatial coherence and naturalness need the continuity reviewer.")
    if hard:
        raise StudioError("CONTINUITY_BLOCKED", "fix the plan (blocking / requires_repair findings)")


def cmd_draft(s, a):
    from .continuity.observations import draft
    from .continuity.preview import extract_frame
    d, plan, ledger = _recs(s, a.project)
    seg = s.segments.get(a.project, a.segment)
    vno = a.version or seg.current_version
    ver = s.segments.version(seg, vno)
    if ver is None:
        raise StudioError("NO_VERSION", f"segment {a.segment} has no version {vno}")
    proj = json.loads((d / "project.json").read_text(encoding="utf-8"))
    rec = draft(plan, ledger, a.segment, vno, ver["content_hash"], project_id=a.project, synthetic=bool(proj.get("synthetic")))
    if a.extract_frame:
        footage = s.segments.abs_path(ver["file_path"])
        rel = Path("derived") / "continuity" / f"seg-{a.segment:02d}-v{vno}" / "last-frame.png"
        fr = extract_frame(footage, d / rel)
        rec["evidence"].append({"id": "F-LAST", "method": "technical_media_inspection", "ref": str(rel).replace("\\", "/"),
                                "sha256": fr["sha256"], "timecode": "end",
                                "note": "frame extracted; its CONTENT still has to be inspected and entered"})
    out = d / "continuity" / "observed" / f"seg-{a.segment:02d}-v{vno}.draft.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        raise StudioError("EXISTS", f"{out} already exists; edit it or remove it first")
    out.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {out}. Every observed field is 'unknown': fill ONLY what was actually inspected, with evidence.")


def cmd_observe(s, a):
    from .continuity.observations import record_observation
    rec = json.loads(Path(a.file).read_text(encoding="utf-8"))
    uid = record_observation(s, a.project, rec, recorded_by=a.recorded_by)
    print(f"Recorded {uid} (not accepted). Next: studio continuity discrepancies {a.project} {uid}")


def cmd_discrepancies(s, a):
    from .continuity.observations import assess, get_observation
    _, plan, ledger = _recs(s, a.project)
    _, rec = get_observation(s, a.observation)
    r = assess(plan, ledger, rec)
    for grp in ("self", "next"):
        print(f"-- {'footage vs its own plan' if grp == 'self' else 'actual ending vs next planned opening'}"
              + (f" ({r['next_classification']})" if grp == "next" else ""))
        for d in r[grp]:
            print(f"  {d.category:26} {d.code:32} {d.entity}.{d.field}: planned={d.planned!r} observed={d.observed!r}")
            print(f"  {'':26} why: {d.reason}")
    print("-- plan adjustments the owner would accept with this observation:")
    _p(r["adjustments"])


def cmd_accept(s, a):
    from .continuity.observations import acceptance_subject, assess, get_observation, sha
    d, plan, ledger = _recs(s, a.project)
    row, rec = get_observation(s, a.observation)
    r = assess(plan, ledger, rec)
    adj = "\n".join(f"    - {x['entity']}.{x['field']}: planned {x['planned_next_opening']!r} -> adopt {x['adopt']!r}"
                    for x in r["adjustments"]) or "    (none)"
    desc = (f"ACCEPT observation {row['uid']} of segment {row['segment_index']} v{row['version_no']} ('{a.project}')\n"
            f"  footage sha256 {row['footage_sha256'][:16]}...  evidence methods: {row['methods']}\n"
            f"  The next segment will start from this ACTUAL ending, with these adjustments:\n{adj}\n"
            "  Only accept after viewing the footage (and the transition preview).")
    conf = confirm_in_terminal(acceptance_subject(a.project, row["segment_index"], row["version_no"],
                                                  row["record_sha256"], sha(r["adjustments"])), desc)
    from .continuity.observations import accept_observation
    accept_observation(s, a.project, a.observation, conf, plan=plan, ledger=ledger, notes=a.notes)
    print("Recorded.")


def _profile_for(s, a):
    if getattr(a, "provider", None):
        from .revana import registry
        proj = json.loads((s.root / "projects" / a.project / "project.json").read_text(encoding="utf-8"))
        name = (proj.get("settings") or {}).get("video_model", registry.PREFERRED_VIDEO_MODEL)
        return registry.profile(registry.load(s.root, a.provider), name, today=s.now().date())
    return _profile(a.profile)


def cmd_brief(s, a):
    from .continuity.brief import compile_brief
    b = compile_brief(s, a.project, a.segment, profile=_profile_for(s, a))
    print(f"{b['segment_id']}: {b['status']}  brief_sha256={b['brief_sha256']}")
    for c in b["conflicts"]:
        print(f"  CONFLICT: {c}")
    print(f"  written: plan/briefs/SEG{a.segment:02d}.continuity.json / .md")


def cmd_references(s, a):
    from .continuity.brief import compile_brief
    b = compile_brief(s, a.project, a.segment, profile=_profile_for(s, a), record=False)
    _p(b["references"])


def cmd_preview(s, a):
    from .continuity.preview import make_transition_preview, suggest_windows
    d, plan, _ = _recs(s, a.project)
    if a.prev_file and a.next_file:
        pf, nf, label = Path(a.prev_file), Path(a.next_file), f"preview-custom-{a.segment:02d}"
    else:
        p, n = s.segments.get(a.project, a.segment - 1), s.segments.get(a.project, a.segment)
        pv = s.segments.version(p, p.approved_version or p.current_version)
        nv = s.segments.version(n, n.current_version)
        if pv is None or nv is None:
            raise StudioError("NO_FOOTAGE", "both segments need footage")
        pf, nf = s.segments.abs_path(pv["file_path"]), s.segments.abs_path(nv["file_path"])
        label = f"seg-{a.segment - 1:02d}-v{pv['version_no']}__seg-{a.segment:02d}-v{nv['version_no']}"
    t, h = suggest_windows(plan, a.segment)
    out = make_transition_preview(pf, nf, d / "derived" / "previews", tail_seconds=a.tail or t, head_seconds=a.head or h,
                                  label=label)
    _p(out)


def cmd_stale(s, a):
    from .continuity.revisions import stale_records
    _p(stale_records(s, a.project))


def cmd_impact(s, a):
    from .continuity.revisions import downstream_impact
    _p(downstream_impact(s, a.project, a.segment))


def cmd_ready(s, a):
    from .continuity.gate import evaluate
    b = s.conn.execute("SELECT brief_sha256 FROM generation_briefs WHERE project=? AND segment_index=? ORDER BY id "
                       "DESC LIMIT 1", (a.project, a.segment)).fetchone()
    rep = evaluate(s, a.project, a.segment, params={"brief_sha256": b["brief_sha256"] if b else None})
    for c in rep.checks:
        print(f"  {c['status']:15} {c['check']:22} {c['detail']}")
    print(f"Gate for segment {a.segment}: {'PASS' if rep.passed else 'BLOCKED'} (dry run; no provider attached, so "
          "provider capabilities stay unverified)")


def cmd_review_record(s, a):
    from . import db
    from .continuity.observations import canonical
    findings = json.loads(Path(a.file).read_text(encoding="utf-8"))
    with db.transaction(s.conn):
        uid = f"CRV-{s.conn.execute('SELECT COALESCE(MAX(id),0)+1 FROM continuity_reviews').fetchone()[0]:05d}"
        s.conn.execute("INSERT INTO continuity_reviews(uid, project, subject, subject_sha256, reviewer_type, reviewer_id, "
                       "result, findings_json, synthetic, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (uid, a.project, a.subject, a.subject_sha, a.reviewer_type, a.reviewer, a.result,
                        canonical(findings), int(a.synthetic), s.now_iso()))
    print(f"Recorded {uid} (subjective review; never a deterministic pass and never approval)")


def cmd_register_segments(s, a):
    """Create the production segment records (database) from the plan's segment map. Idempotent; never removes."""
    _, plan, _ = _recs(s, a.project)
    n = len(plan["segments"])
    s.segments.create_project(a.project)
    have = s.segments.list(a.project)
    if len(have) > n:
        raise StudioError("SEGMENT_COUNT", f"{len(have)} production segments exist but the plan has {n}; reconcile "
                                           "with the owner (segments are never deleted)")
    if len(have) < n:
        s.segments.add_segments(a.project, n - len(have))
    for seg in s.segments.list(a.project):
        if seg.state == "NOT_STARTED":
            s.segments.mark_planned(a.project, seg.index, "registered from the plan's segment map")
    print(f"{a.project}: {n} production segments registered (PLANNED). Generation still requires the gate and budget.")


def cmd_asset_status(s, a):
    from .continuity.approvals import all_asset_status
    _p(all_asset_status(s, a.project))


def cmd_asset_decide(s, a, decision):
    from .continuity.approvals import asset_subject, decide_asset
    d = Path(s.root) / "projects" / a.project
    man = json.loads((d / "assets" / "manifest.json").read_text(encoding="utf-8"))
    x = next((x for x in man["assets"] if x["asset_id"] == a.asset_id), None)
    if x is None:
        raise StudioError("NO_SUCH_ASSET", a.asset_id)
    desc = (f"{decision.upper()} asset {a.asset_id} ({x['type']}) of '{a.project}'\n  file {x['path']}\n"
            f"  sha256 {x['sha256'][:16]}...\n  You should have looked at the file itself. Replacing the file later makes "
            "this decision stale.")
    conf = confirm_in_terminal(asset_subject(a.project, a.asset_id, x["sha256"], decision), desc)
    decide_asset(s, a.project, a.asset_id, conf, decision=decision, notes=a.notes)
    print("Recorded.")


def cmd_claims_status(s, a):
    from .claims_clearance import status
    reg = json.loads((Path(s.root) / "projects" / a.project / "claims" / "register.json").read_text(encoding="utf-8"))
    _p({c["claim_id"]: {"lines": c.get("line_ids"), "register_status": c.get("status"),
                        "cleared": status(s, a.project, c["claim_id"])[0], "reason": status(s, a.project, c["claim_id"])[1]}
        for c in reg.get("claims", [])})


def cmd_claims_clear(s, a):
    """OWNER ONLY: record an EXISTING written brand/compliance/legal clearance of one claim (console confirmation)."""
    from .claims_clearance import decide, prepare
    subject, rec = prepare(s, a.project, a.claim_id, evidence_ids=a.evidence, role=a.role, authorizer=a.authorizer,
                           reference=a.reference)
    reg = json.loads((Path(s.root) / "projects" / a.project / "claims" / "register.json").read_text(encoding="utf-8"))
    c = next(x for x in reg["claims"] if x["claim_id"] == a.claim_id)
    desc = (f"CLEAR claim {a.claim_id} of '{a.project}' (lines {', '.join(c.get('line_ids', []))})\n"
            f"  claim: {c.get('text')}\n  sign-off: {a.role} - {a.authorizer} - {a.reference}\n"
            f"  documents: {', '.join(a.evidence)}\n  This records a clearance that already exists in writing; it does not "
            "create one. Changing the claim, the script or the documents makes it stale.")
    conf = confirm_in_terminal(subject, desc)
    decide(s, a.project, a.claim_id, conf, evidence_ids=a.evidence, role=a.role, authorizer=a.authorizer,
           reference=a.reference, notes=a.notes)
    print("Recorded.")


def cmd_claims_clear_all(s, a):
    """OWNER ONLY: the person confirms every open claim of one ad with a single code."""
    from .claims_clearance import decide_all, prepare_all
    subject, plan = prepare_all(s, a.project)
    if plan is None:
        return print("Every claim is already cleared (or prohibited). Nothing to do.")
    desc = (f"CLEAR {len(plan['claims'])} claim(s) of '{a.project}':\n"
            + "\n".join(f"  - {c.get('text')} (lines {', '.join(c.get('line_ids', []))})" for c in plan["claims"])
            + "\n  By typing the code you confirm that the EverWell brand owner has approved these claims.\n"
              "  If one of them is new or looks wrong, cancel and ask the team lead first.")
    print(f"Recorded. {len(decide_all(s, a.project, confirm_in_terminal(subject, desc)))} claim(s) cleared. "
          "Go back to Claude and send: continue")


def register(sub):
    cl = sub.add_parser("claims", help="claim clearance (owner-confirmed)").add_subparsers(dest="clcmd", required=True)
    x = cl.add_parser("status", help="clearance status of every claim in the register")
    x.add_argument("project"); x.set_defaults(fn=cmd_claims_status)  # noqa: E702
    x = cl.add_parser("clear-all", help="OWNER ONLY: confirm every open claim of an ad with one code")
    x.add_argument("project"); x.set_defaults(fn=cmd_claims_clear_all)  # noqa: E702
    x = cl.add_parser("clear", help="OWNER ONLY: record an existing written clearance of one claim")
    x.add_argument("project"); x.add_argument("claim_id")  # noqa: E702
    x.add_argument("--evidence", nargs="+", required=True, help="registered claims_evidence asset id(s)")
    x.add_argument("--role", required=True, choices=["brand", "compliance", "legal"])
    x.add_argument("--authorizer", required=True, help="who signed off")
    x.add_argument("--reference", required=True, help="reference to their written sign-off (date, document)")
    x.add_argument("--notes"); x.set_defaults(fn=cmd_claims_clear)  # noqa: E702
    ct = sub.add_parser("continuity", help="Phase 7 continuity engine").add_subparsers(dest="ctcmd", required=True)
    x = ct.add_parser("register-segments", help="create production segment records from the plan's segment map")
    x.add_argument("project"); x.set_defaults(fn=cmd_register_segments)  # noqa: E702
    x = ct.add_parser("status", help="reconstruct the continuity state after a restart; next action")
    x.add_argument("project"); x.set_defaults(fn=cmd_status)  # noqa: E702
    x = ct.add_parser("state", help="inspect continuity state (planned / observed / intended / entities)")
    x.add_argument("project"); x.add_argument("--segment", type=int); x.add_argument("--shot")  # noqa: E702
    x.add_argument("--layer", choices=["planned", "observed", "intended", "entities"], default="planned")
    x.set_defaults(fn=cmd_state)
    x = ct.add_parser("contracts", help="inspect transition contracts")
    x.add_argument("project"); x.add_argument("--segment", type=int); x.add_argument("--id")  # noqa: E702
    x.add_argument("--brief", action="store_true", help="one line per contract"); x.set_defaults(fn=cmd_contracts)  # noqa: E702
    x = ct.add_parser("check", help="validate planned continuity across every transition")
    x.add_argument("project"); x.set_defaults(fn=cmd_check)  # noqa: E702
    x = ct.add_parser("draft-observation", help="write a blank (all 'unknown') observation draft for a segment version")
    x.add_argument("project"); x.add_argument("segment", type=int); x.add_argument("--version", type=int)  # noqa: E702
    x.add_argument("--extract-frame", action="store_true"); x.set_defaults(fn=cmd_draft)  # noqa: E702
    x = ct.add_parser("observe", help="record an evidence-backed observation (JSON)")
    x.add_argument("project"); x.add_argument("--file", required=True)  # noqa: E702
    x.add_argument("--recorded-by", default="claude"); x.set_defaults(fn=cmd_observe)  # noqa: E702
    x = ct.add_parser("discrepancies", help="classify planned-vs-observed differences for an observation")
    x.add_argument("project"); x.add_argument("observation"); x.set_defaults(fn=cmd_discrepancies)  # noqa: E702
    x = ct.add_parser("accept", help="OWNER ONLY: accept an observation (and its plan adjustments)")
    x.add_argument("project"); x.add_argument("observation"); x.add_argument("--notes")  # noqa: E702
    x.set_defaults(fn=cmd_accept)
    x = ct.add_parser("brief", help="compile the continuity-aware generation brief for a segment")
    x.add_argument("project"); x.add_argument("segment", type=int); x.add_argument("--profile")  # noqa: E702
    x.add_argument("--provider", choices=["revana"], help="use the verified provider capability registry profile")
    x.set_defaults(fn=cmd_brief)
    x = ct.add_parser("references", help="show the selected references for a segment (no records written)")
    x.add_argument("project"); x.add_argument("segment", type=int); x.add_argument("--profile")  # noqa: E702
    x.add_argument("--provider", choices=["revana"])
    x.set_defaults(fn=cmd_references)
    x = ct.add_parser("preview", help="FFmpeg transition preview: end of segment N-1 + start of segment N (direct cut)")
    x.add_argument("project"); x.add_argument("segment", type=int)  # noqa: E702
    x.add_argument("--tail", type=float); x.add_argument("--head", type=float)  # noqa: E702
    x.add_argument("--prev-file"); x.add_argument("--next-file"); x.set_defaults(fn=cmd_preview)  # noqa: E702
    x = ct.add_parser("stale", help="list stale observations, briefs and approvals")
    x.add_argument("project"); x.set_defaults(fn=cmd_stale)  # noqa: E702
    x = ct.add_parser("impact", help="what later segments need after segment N changed")
    x.add_argument("project"); x.add_argument("segment", type=int); x.set_defaults(fn=cmd_impact)  # noqa: E702
    x = ct.add_parser("ready", help="dry-run the mandatory pre-generation gate for a segment")
    x.add_argument("project"); x.add_argument("segment", type=int); x.set_defaults(fn=cmd_ready)  # noqa: E702
    x = ct.add_parser("review-record", help="persist a subjective continuity review (continuity-reviewer agent)")
    x.add_argument("project"); x.add_argument("--subject", required=True); x.add_argument("--subject-sha")  # noqa: E702
    x.add_argument("--reviewer-type", required=True, choices=["ai_independent", "ai_self", "human"])
    x.add_argument("--reviewer", required=True)
    x.add_argument("--result", required=True, choices=["pass", "issues", "blocked"])
    x.add_argument("--file", required=True); x.add_argument("--synthetic", action="store_true")  # noqa: E702
    x.set_defaults(fn=cmd_review_record)

    asx = sub.add_parser("asset", help="asset approvals (Phase 7)").add_subparsers(dest="acmd", required=True)
    x = asx.add_parser("status", help="owner-approval status of every asset")
    x.add_argument("project"); x.set_defaults(fn=cmd_asset_status)  # noqa: E702
    for name, dec in (("approve", "approved"), ("reject", "rejected")):
        x = asx.add_parser(name, help=f"OWNER ONLY: {name} one exact asset file")
        x.add_argument("project"); x.add_argument("asset_id"); x.add_argument("--notes")  # noqa: E702
        x.set_defaults(fn=lambda s, a, dec=dec: cmd_asset_decide(s, a, dec))


__all__ = ["register"]
_ = sys
