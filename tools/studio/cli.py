"""Command-line interface. Run from the project folder:  studio <command>

Owner-only commands (approve, request-changes, reopen, budget authorize) require an interactive
terminal and a typed one-time code. Claude must never run them on the owner's behalf.
"""

import argparse
import json
import sys

from . import Studio
from .budget import from_micro
from .errors import StudioError
from .human import confirm_in_terminal


def _print_json(obj):
    print(json.dumps(obj, indent=2, default=str))


def cmd_status(s, a):
    if a.project:
        for seg in s.segments.list(a.project):
            ok, why = s.segments.approval_status(a.project, seg.index)
            print(f"  segment {seg.index:2d}  {seg.state:18s} version {seg.current_version}"
                  f"  {'APPROVED-VALID' if ok else ''}")
    else:
        rows = s.conn.execute("SELECT name, created_at FROM projects ORDER BY id").fetchall()
        print("Projects:" if rows else "No projects yet.")
        for r in rows:
            print(f"  {r['name']}  (created {r['created_at']})")


def cmd_budget_show(s, a):
    cfg = s.budget.load_config()
    current, last = s.budget.pending_authorization_diff()
    print("Budget configuration (config/budget.json):")
    _print_json(current)
    from .budget import is_safe_baseline, is_tightening_or_equal
    if last == current:
        print("Authorized: yes")
    elif last is None and is_safe_baseline(cfg):
        print("Authorized: not needed (safe default: paid generation off, all limits 0)")
    elif last is not None and is_tightening_or_equal(cfg, last):
        print("Authorized: not needed (stricter than the last authorized limits)")
    else:
        print("Authorized: NO - limits were loosened; the owner must run 'studio budget authorize'")
    summ = s.budget.summary()
    print(f"Total committed: {summ['total_committed']} credits | today: {summ['today_committed']}")
    print(f"Pending requests: {summ['pending_count']} (reserved {summ['pending_reserved']} credits)")
    if not cfg["paid_generation_enabled"]:
        print("Paid generation: DISABLED")


def cmd_budget_authorize(s, a):
    current, last = s.budget.pending_authorization_diff()
    if last == current:
        print("The current budget.json is already authorized. Nothing to do.")
        return
    lines = ["You are authorizing these spending limits:"]
    for k, v in current.items():
        old = None if last is None else last.get(k)
        mark = "" if old == v else f"   (was {old})"
        lines.append(f"  {k}: {v}{mark}")
    cfg = s.budget.load_config()
    conf = confirm_in_terminal(s.budget.authorization_subject(cfg), "\n".join(lines))
    s.budget.authorize_current_config(conf)
    print("Authorized and recorded.")


def _review(s, a, action, verb):
    seg, ver = s.segments.review_target(a.project, a.segment)
    if ver is None:
        raise StudioError("NO_FOOTAGE", f"Segment {a.segment} has no footage yet.")
    qc = s.segments.latest_qc(seg)
    outcome = {}
    if qc:
        try:
            outcome = json.loads(qc["report_json"]).get("outcome", {}) or {}
        except (ValueError, AttributeError):
            outcome = {}
    desc = [
        f"{verb} segment {seg.index} of project '{seg.project}'",
        f"  version: {ver['version_no']}",
        f"  file:    {ver['file_path']}",
        f"  sha256:  {ver['content_hash'][:16]}...",
        f"  QC:      {outcome.get('result') or ('ready' if qc and qc['passed'] else ('NOT READY' if qc else 'no report'))}",
    ]
    for item in outcome.get("human_inspection", []):
        desc.append(f"  YOU MUST CHECK: {item}")
    for item in outcome.get("minor_issues", []):
        desc.append(f"  minor issue:   {item}")
    if s.segments.needs_revalidation(seg.project, seg.index):
        desc.append("  NOTE: an earlier segment changed. You are revalidating this segment's boundary.")
    subject = s.segments.decision_subject(action, seg.project, seg.index, ver["version_no"], ver["content_hash"])
    conf = confirm_in_terminal(subject, "\n".join(desc))
    return seg, ver, conf


def cmd_approve(s, a):
    seg, ver, conf = _review(s, a, "approve", "APPROVE")
    s.segments.approve(seg.project, seg.index, ver["version_no"], ver["content_hash"], conf)
    print(f"Segment {seg.index} version {ver['version_no']} approved.")


def cmd_request_changes(s, a):
    seg, ver, conf = _review(s, a, "request-changes", "REQUEST CHANGES for")
    s.segments.request_changes(seg.project, seg.index, ver["version_no"], ver["content_hash"], conf, a.notes)
    print("Changes requested and recorded.")


def cmd_reopen(s, a):
    seg, ver, conf = _review(s, a, "reopen", "REOPEN (withdraw approval of)")
    s.segments.reopen_approved(seg.project, seg.index, ver["version_no"], ver["content_hash"], conf, a.reason)
    print("Approval withdrawn. Later segments are locked until this one is approved again.")


def _many(s, project, indexes, action, verb, check):
    """ONE owner terminal confirmation covering several exact segment decisions (human.derive per segment)."""
    from .human import confirm_in_terminal, derive
    import hashlib
    rows, lines = [], [f"{verb} these segments of project '{project}':"]
    for i in indexes:
        seg, ver = s.segments.review_target(project, i)
        if ver is None:
            raise StudioError("NO_FOOTAGE", f"Segment {i} has no footage yet.")
        check(seg)
        rows.append((seg, ver, s.segments.decision_subject(action, project, i, ver["version_no"], ver["content_hash"])))
        lines.append(f"  segment {i:>2}  version {ver['version_no']:>2}  {ver['file_path']}  sha256 {ver['content_hash'][:12]}...")
    parent = f"{action}-many:" + hashlib.sha256("|".join(r[2] for r in rows).encode()).hexdigest()
    conf = confirm_in_terminal(parent, "\n".join(lines))
    return [(seg, ver, derive(conf, parent, sub)) for seg, ver, sub in rows]


def cmd_reopen_many(s, a):
    def check(seg):
        if seg.state != "APPROVED":
            raise StudioError("WRONG_STATE", f"Segment {seg.index} is {seg.state}, not APPROVED.")
    for seg, ver, conf in _many(s, a.project, sorted(set(a.segments)), "reopen", "REOPEN (withdraw approval of)", check):
        s.segments.reopen_approved(seg.project, seg.index, ver["version_no"], ver["content_hash"], conf, a.reason)
        print(f"Segment {seg.index}: approval withdrawn.")


def cmd_revalidate_all(s, a):
    todo = [g.index for g in s.segments.list(a.project) if s.segments.needs_revalidation(a.project, g.index)]
    if not todo:
        print("No approved segment needs revalidation.")
        return
    for seg, ver, conf in _many(s, a.project, todo, "approve", "REVALIDATE (approve again, unchanged footage)",
                                lambda seg: None):
        s.segments.approve(seg.project, seg.index, ver["version_no"], ver["content_hash"], conf)
        print(f"Segment {seg.index} version {ver['version_no']} revalidated.")


def cmd_history(s, a):
    _print_json(s.segments.history(a.project, a.segment))


def cmd_next(s, a):
    from .status import next_action
    r = next_action(s, a.project)
    print(f"Project: {a.project}")
    print(f"Current segment: {r['segment']}  state: {r['state']}")
    print(f"Next action ({r['actor']}): {r['action']}")
    for b in r["blockers"]:
        print(f"  BLOCKER: {b}")


def cmd_sop_verify(s, a):
    from . import sop
    active = sop.verify_active(s.root)
    print(f"OK: {active['title']} v{active['version']}")
    print(f"    {active['path']}  sha256 {active['sha256']}")
    for sup in active.get("supplements", []):
        print(f"    + supplement: {sup['title']}  ({sup['path']}, sha256 {sup['verified_sha256'][:16]}..., verified)")


def cmd_validate(s, a):
    from .project import preflight_summary, run_preflight
    issues = run_preflight(s.root, a.project)
    for i in sorted(issues, key=lambda x: ("BLOCKER", "MAJOR", "MINOR", "INFO").index(x.severity)):
        print(f"  {i.severity:7s} {i.code:30s} {i.ref:28s} {i.message}")
    summ = preflight_summary(issues)
    print(f"Deterministic preflight: {'PASSED' if summ['passed'] else 'BLOCKED'}  {summ['counts']}")
    print("Note: creative/judgment checks (resemblance, acting, pacing, style) are not covered by this command.")
    if not summ["passed"]:
        raise StudioError("PREFLIGHT_BLOCKED", "resolve BLOCKER and MAJOR issues before production")


def _split(v):
    return [x.strip() for x in (v or "").split(",") if x.strip()]


def cmd_feedback_add(s, a):
    fb = s.learning.record_feedback(
        a.text, project=a.project, brand=a.brand, segment_index=a.segment, version_no=a.version,
        shot_ids=_split(a.shots), timecodes=a.at or [], feedback_type=a.type,
        categories=a.category if a.category else None, owner_confirmed=a.owner_confirmed)
    print(f"Recorded {fb['uid']}  type={fb['feedback_type']} ({fb['type_basis']}, {fb['interpretation_status']})")
    print(f"  categories: {json.loads(fb['categories'])}")
    print(f"  original text (verbatim): {fb['original_text']}")
    if fb["uncertainty"]:
        print(f"  UNCERTAIN: {fb['uncertainty']} -- confirm with the owner before turning this into a lesson")


def cmd_feedback_list(s, a):
    for fb in s.learning.list_feedback(a.project):
        print(f"{fb['uid']}  {fb['feedback_type']:11s} {fb['interpretation_status']:15s} "
              f"{fb['project'] or '-'}:{fb['segment_index'] or '-'} v{fb['version_no'] or '-'}  {fb['original_text']}")


def cmd_feedback_show(s, a):
    _print_json({"record": s.learning.get("feedback", a.uid), "history": s.learning.history(a.uid)})


def cmd_feedback_confirm(s, a):
    fb = s.learning.confirm_feedback(a.uid, feedback_type=a.type, categories=a.category or [],
                                     interpretation=a.interpretation)
    print(f"{fb['uid']} interpretation recorded as owner-confirmed; original text unchanged.")


def cmd_lesson_list(s, a):
    for l in s.learning.list_lessons(a.status, a.scope):
        flag = " [synthetic]" if l["synthetic"] else ""
        print(f"{l['uid']} v{l['version']}  {l['status']:16s} {l['scope']:10s} {l['criticality']:9s} "
              f"{l['confidence']:6s} {l['title']}{flag}")


def cmd_lesson_show(s, a):
    st = s.learning
    _print_json({"lesson": st.get("lessons", a.uid), "evidence": st.evidence(a.uid), "versions": st.versions(a.uid),
                 "conflicts": st.conflicts(a.uid, unresolved_only=False)})


def cmd_lesson_create(s, a):
    with open(a.json, encoding="utf-8") as f:
        spec = json.load(f)
    if spec.pop("synthetic", False):
        raise StudioError("SYNTHETIC_IN_PRODUCTION", "synthetic lessons are for tests only")
    res = s.learning.create_lesson(**spec)
    print(f"Created {res['lesson']['uid']} (status proposed)")
    for w in res["warnings"]:
        print(f"  WARNING: {w}")
    for c in res["conflicts"]:
        print(f"  CONFLICT with {c} (recorded)")


def cmd_lesson_status(s, a):
    l = s.learning.transition(a.uid, a.to, a.note)
    print(f"{l['uid']} is now {l['status']} (v{l['version']})")


def cmd_lesson_evidence(s, a):
    euid = s.learning.add_evidence(a.uid, kind=a.kind, ref=a.ref, description=a.desc,
                                   stance="contradicts" if a.contradicts else "supports", project=a.project)
    print(f"Added {euid} to {a.uid}")


def cmd_lesson_approve(s, a):
    st = s.learning
    l = st.get("lessons", a.uid)
    desc = (f"APPROVE lesson {l['uid']} v{l['version']} ({l['scope']}, {l['status']})\n  {l['title']}\n  "
            f"{l['statement']}\n  Evidence items: {len(st.evidence(a.uid))}. Approval does not make it a protected rule.")
    conf = confirm_in_terminal(st.approval_subject(a.uid), desc)
    st.owner_approve(a.uid, conf)
    print("Lesson approved.")


def cmd_lesson_promote(s, a):
    st = s.learning
    ref = json.loads(a.ref)
    l = st.get("lessons", a.uid)
    conf = confirm_in_terminal(st.promotion_subject(a.uid, a.scope, ref),
                               f"PROMOTE lesson {l['uid']} from {l['scope']} to {a.scope} {ref}\n  {l['statement']}")
    st.owner_promote(a.uid, a.scope, ref, conf)
    print("Scope changed.")


def cmd_learning_context(s, a):
    from .learning import learning_context
    facts = {k: getattr(a, k) for k in ("brand", "project", "scene_type", "provider", "model", "model_version",
                                        "repair_task", "ad_format", "objective", "product_visibility",
                                        "creative_problem") if getattr(a, k)}
    for k in ("characters", "shot_tags", "continuity", "defect_categories", "keywords", "emotional_effect",
              "interactions", "script_traits"):
        if getattr(a, k):
            facts[k] = tuple(_split(getattr(a, k)))
    ctx = learning_context(s, a.stage, **facts)
    if a.json:
        _print_json(ctx)
        return
    print(f"Task {ctx['task_uid']}  stage {ctx['stage']}  ({ctx['counts']})")
    print(f"NOTE: {ctx['notice']}")
    for l in ctx["lessons"]:
        mark = "MUST ADDRESS " if l["must_address"] else ""
        print(f"- {mark}{l['uid']} v{l['version']} [{l['scope']}/{l['status']}/{l['confidence']}] {l['title']}")
        print(f"    {l['statement']}")
        print(f"    why: {'; '.join(l['relevance'])}  evidence: {len(l['evidence'])}")
        for w in l["warnings"]:
            print(f"    ! {w}")
    for c in ctx["conflicts"]:
        print(f"CONFLICT {c['lessons']}: {c['resolution']} (preferred: {c['preferred']})")
    research = ctx.get("research") or {}
    if research.get("principles"):
        print("RESEARCH PRINCIPLES (advisory):")
        for p in research["principles"]:
            print(f"- {p['uid']} [{p['area']} · {p['confidence']}] {p['title']}")
            print(f"    do: {p['implementation_guidance']}")
            for w in p["warnings"]:
                print(f"    ! {w}")
    for g in research.get("gaps", []):
        print(f"RESEARCH GAP: {g}")
    print(f"Record decisions: studio learning apply {ctx['task_uid']} <LESSON> --applied \"...\" | --excluded \"...\"")


def cmd_learning_apply(s, a):
    if bool(a.applied) == bool(a.excluded):
        raise StudioError("BAD_DECISION", "give exactly one of --applied or --excluded")
    s.learning.record_application(a.task, a.lesson, decision="applied" if a.applied else "excluded",
                                  influenced=a.applied, exclusion_reason=a.excluded)
    print("Recorded.")


def cmd_learning_close(s, a):
    s.learning.close_task(a.task)
    print(f"{a.task} closed.")


def cmd_learning_report(s, a):
    from .learning import format_report, learning_report
    print(format_report(learning_report(s.learning)))


def cmd_learning_propose(s, a):
    created = s.learning.propose_checks()
    print(f"{len(created)} new check proposal(s): {created}" if created else "No new proposals.")


def cmd_check_accept(s, a):
    st = s.learning
    p = st.get("check_proposals", a.uid)
    conf = confirm_in_terminal(f"check-accept:{a.uid}:{p['category']}",
                               f"ACCEPT check proposal {a.uid} ({p['category']})\n  {p['reason']}\n  {p['rule_sketch']}")
    st.accept_check_proposal(a.uid, conf)
    print("Accepted for implementation (it still needs code, tests and review).")


def _research(s):
    from .research import ResearchStore
    return ResearchStore(s)


def cmd_research_sources(s, a):
    r = _research(s)
    where, params = ("source_type = ?", (a.type,)) if a.type else ("1=1", ())
    for src in r.list("research_sources", where, params):
        print(f"{src['uid']}  {src['source_type']:18s} {src['access_status']:20s} {src['reliability']:7s} "
              f"{src['status']:18s} {src['title']}")


def cmd_research_show(s, a):
    r = _research(s)
    prefix = a.uid.split("-")[0]
    table = {"SRC": "research_sources", "AD": "ad_records", "RF": "research_findings", "CP": "creative_principles",
             "RO": "research_objectives"}.get(prefix)
    if not table:
        raise StudioError("BAD_ID", "expected SRC-, AD-, RF-, CP- or RO- id")
    out = {"record": r.get(table, a.uid)}
    if table == "research_sources":
        out["findings"] = r.list("research_findings", "source_uid = ?", (a.uid,))
    if table == "ad_records":
        out["observations"] = [dict(x) for x in s.conn.execute(
            "SELECT * FROM ad_observations WHERE ad_uid = ? ORDER BY id", (a.uid,))]
    if table == "creative_principles":
        out["evidence"] = r.principle_evidence(a.uid)
    if table in ("research_findings", "creative_principles"):
        out["versions"] = r.versions(a.uid)
    _print_json(out)


def cmd_research_ads(s, a):
    for ad in _research(s).list("ad_records"):
        print(f"{ad['uid']}  {ad['inspection_level']:22s} {ad['platform'] or '-':10s} {ad['advertiser']}  "
              f"({ad['creative_style'] or '-'})")


def cmd_research_principles(s, a):
    r = _research(s)
    rows = r.list("creative_principles", "status NOT IN ('superseded','retired')")
    if a.area:
        rows = [p for p in rows if p["playbook_area"] == a.area]
    if a.search:
        from .learning.classify import tokens
        q = tokens(a.search)
        rows = [p for p in rows if q & tokens(" ".join(str(p[k]) for k in ("title", "technique", "tags",
                                                                           "implementation_guidance")))]
    for p in rows:
        print(f"{p['uid']}  [{p['playbook_area']}] {p['confidence']:6s} EW:{p['everwell_applicability']:7s} "
              f"{p['status']:10s} {p['title']}")


def cmd_research_context(s, a):
    from .learning.retrieval import RetrievalContext
    from .research import retrieve_research
    facts = {k: getattr(a, k) for k in ("brand", "project", "scene_type", "ad_format", "objective",
                                        "product_visibility", "creative_problem") if getattr(a, k)}
    for k in ("shot_tags", "emotional_effect", "interactions", "script_traits", "keywords"):
        if getattr(a, k):
            facts[k] = tuple(_split(getattr(a, k)))
    res = retrieve_research(_research(s), RetrievalContext(stage=a.stage, **facts), limit=a.limit)
    if a.json:
        _print_json(res)
        return
    print(f"NOTE: {res['notice']}")
    for p in res["principles"]:
        print(f"- {p['uid']} [{p['area']} · {p['confidence']} · EW {p['everwell_applicability']}] {p['title']}")
        print(f"    do: {p['implementation_guidance']}")
        print(f"    mega context: {p['mega_context_application']}")
        print(f"    QC: {p['qc_application']}")
        print(f"    avoid when: {p['avoid_when']}")
        print(f"    why retrieved: {'; '.join(p['relevance'])} | evidence: "
              f"{', '.join(sorted({e['source'] for e in p['evidence']}))}")
        for w in p["warnings"]:
            print(f"    ! {w}")
    for g in res["gaps"]:
        print(f"GAP: {g}")
    print(f"({res['excluded_count']} other principles not relevant or below the limit)")


def cmd_research_summary(s, a):
    from .research import summary
    _print_json(summary(_research(s)))


def cmd_research_gaps(s, a):
    from .research import gaps
    for g in gaps(_research(s)):
        print(f"- {g}")


def cmd_research_import(s, a):
    from .research import import_dataset
    rep = import_dataset(_research(s), a.file)
    print(f"Imported: {rep['created']}  skipped (already present): {rep['skipped']}")


def cmd_research_import_metrics(s, a):
    with open(a.file, encoding="utf-8") as f:
        data = json.load(f)
    created = _research(s).import_campaign_metrics(data["rows"], source_ref=data.get("source_ref"),
                                                   authorized_by=data.get("authorized_by"))
    print(f"Imported {len(created)} metric rows into performance_records: {created}")


def cmd_research_playbook(s, a):
    from pathlib import Path
    from .research import render_playbook
    text = render_playbook(_research(s), s.today())
    out = Path(s.root) / "knowledge" / "everwell" / "creative-playbook.md"
    out.write_text(text, encoding="utf-8")
    print(f"Wrote {out.relative_to(s.root)}")


def cmd_research_outdated(s, a):
    _research(s).mark_outdated(a.uid, a.reason)
    print(f"{a.uid} marked as needing revalidation.")


def _pdir(s, project):
    from .planning.state import project_dir
    return project_dir(s, project)


def cmd_plan_init(s, a):
    from . import sop as sop_mod
    from .planning import init_project
    d = init_project(s.root, a.project, brand=a.brand, title=a.title, sop=sop_mod.verify_active(s.root),
                     synthetic=a.synthetic)
    print(f"Created {d.relative_to(s.root)}")


def cmd_plan_ingest_script(s, a):
    from .planning import ingest_script
    ledger, speakers = ingest_script(_pdir(s, a.project), a.file, selected_variant=a.variant,
                                     cta_line_ids=_split(a.cta))
    amb = [l for l in ledger["lines"] if l["ambiguity"]]
    print(f"Ledger: {len(ledger['lines'])} lines, speakers {speakers}, source sha256 {ledger['source_sha256'][:16]}...")
    for l in amb:
        print(f"  UNRESOLVED {l['line_id']}: {l['ambiguity']}")


def cmd_plan_register_asset(s, a):
    from .planning import register_asset
    e = register_asset(_pdir(s, a.project), a.file, asset_id=a.asset_id, asset_type=a.type, purpose=a.purpose,
                       permission=a.permission, role=a.role)
    print(f"Registered {e['asset_id']} ({e['type']}) sha256 {e['sha256'][:16]}... status {e['approval_status']}")


def cmd_plan_knowledge(s, a):
    from .planning import record_applications, run_knowledge_retrieval
    if a.record:
        print(record_applications(s, a.project))
        return
    proj = json.loads((_pdir(s, a.project) / "project.json").read_text(encoding="utf-8"))
    out = run_knowledge_retrieval(s, a.project, brand=proj["brand"])
    crit = [i["uid"] for i in out["items"] if i["must_address"]]
    print(f"{len(out['tasks'])} retrievals -> {len(out['items'])} items "
          f"({sum(i['kind'] == 'research' for i in out['items'])} research, "
          f"{sum(i['kind'] == 'lesson' for i in out['items'])} lessons); must address: {crit or 'none'}")
    print("Written: plan/knowledge-context.json")


def cmd_plan_validate(s, a):
    from .planning import validate_project_plan
    issues = validate_project_plan(s.root, a.project)
    prod = [i for i in issues if i.code.startswith("PRODUCTION_")]
    rest = [i for i in issues if not i.code.startswith("PRODUCTION_")]
    order = ("BLOCKER", "MAJOR", "MINOR", "INFO")
    for i in sorted(rest, key=lambda x: order.index(x.severity)):
        print(f"  {i.severity:7s} {i.code:32s} {i.ref:22s} {i.message}")
    for i in prod:
        print(f"  PRODUCTION-BLOCKER {i.code:32s} {i.message}")
    hard = [i for i in rest if i.severity in ("BLOCKER", "MAJOR")]
    print(f"Plan validation: {'PASSED' if not hard else 'BLOCKED'} ({len(hard)} blocking, {len(prod)} production blockers)")
    if a.record:
        from .planning.state import current_version, record_review, set_stage
        cur = current_version(s, a.project)
        script_issues = [i.as_dict() for i in rest if i.code in ("LINE_NOT_COVERED", "LINE_DUPLICATED", "LINE_ORDER_CHANGED",
                                                                 "SCRIPT_TEXT_CHANGED", "SPEAKER_CHANGED", "UNKNOWN_LINE",
                                                                 "STAGE_DIRECTION_SPOKEN", "AMBIGUOUS_LINE")]
        record_review(s, a.project, review_pass="A", reviewer_type="deterministic", reviewer_id="studio plan validate",
                      result="pass" if not script_issues else "blocked", findings=script_issues)
        set_stage(s, a.project, cur["version"], "deterministic_validation", "completed" if not hard else "blocked",
                  f"{len(hard)} blocking issues")
    if hard:
        raise StudioError("PLAN_BLOCKED", "resolve BLOCKER/MAJOR issues")


def cmd_plan_record_version(s, a):
    from .planning import record_plan_version
    proj = json.loads((_pdir(s, a.project) / "project.json").read_text(encoding="utf-8"))
    v = record_plan_version(s, a.project, note=a.note, authored_by=a.authored_by, synthetic=proj.get("synthetic", False))
    print(f"Recorded plan v{v}")


def cmd_plan_review_record(s, a):
    from .planning import record_review
    with open(a.file, encoding="utf-8") as f:
        findings = json.load(f)
    uid = record_review(s, a.project, review_pass=a.review_pass, reviewer_type=a.reviewer_type, reviewer_id=a.reviewer,
                        result=a.result, findings=findings)
    print(f"Recorded {uid}")


def cmd_plan_stage(s, a):
    from .planning.state import current_version, set_stage
    set_stage(s, a.project, current_version(s, a.project)["version"], a.stage, a.status, a.detail)
    print("ok")


def cmd_plan_render(s, a):
    from .planning import render_all
    print(render_all(_pdir(s, a.project), s.now_iso()))


def cmd_plan_show(s, a):
    from .planning import show
    print(show(_pdir(s, a.project), a.key))


def cmd_plan_compile(s, a):
    from .planning import UNVERIFIED_PROFILE, compile_all
    profile = dict(UNVERIFIED_PROFILE)
    if a.profile:
        with open(a.profile, encoding="utf-8") as f:
            profile.update(json.load(f))
    for k, v in compile_all(_pdir(s, a.project), profile).items():
        print(f"{k}: {v['status']} ({v['essential_chars']} essential chars) {v['conflicts'] or ''}")


def cmd_plan_status(s, a):
    from .planning import plan_status
    _print_json(plan_status(s, a.project))


def cmd_plan_approve(s, a):
    from .planning.state import current_approval_subject, approve_plan, current_version
    cur = current_version(s, a.project)
    if cur is None:
        raise StudioError("NO_PLAN_VERSION", "no recorded plan version")
    subject = current_approval_subject(s, a.project)
    desc = (f"APPROVE creative plan v{cur['version']} for '{a.project}'\n  plan sha256 {cur['plan_sha256'][:16]}...\n"
            "  This approval also binds the current asset set, the locked script ledger and the project settings.\n"
            "  You should have read plan/creative-overview.md. Any later change to the plan, approved assets, script "
            "ledger or settings will require approval again.")
    conf = confirm_in_terminal(subject, desc)
    approve_plan(s, a.project, conf, decision="changes_requested" if a.request_changes else "approved", notes=a.notes)
    print("Recorded.")


def cmd_research_ingest_video(s, a):
    from .research.media import ingest_local_video
    out = ingest_local_video(_research(s), a.file, advertiser=a.advertiser, collection=a.collection,
                             every_seconds=a.every, ad_identifier=a.ad_id, permission_note=a.permission)
    print(json.dumps(out, indent=2))


def cmd_terminal_check(s, a):
    confirm_in_terminal("terminal-check", "Terminal check: this records nothing and changes nothing.")
    print("OK: this terminal works for owner confirmations.")


def cmd_backup(s, a):
    print("Backup written to", s.backup())


def build_parser():
    p = argparse.ArgumentParser(prog="studio", description="AI Ad Studio control commands")
    sub = p.add_subparsers(dest="cmd", required=True)
    st = sub.add_parser("status", help="show projects or one project's segments")
    st.add_argument("project", nargs="?")
    st.set_defaults(fn=cmd_status)
    b = sub.add_parser("budget", help="budget commands")
    bsub = b.add_subparsers(dest="bcmd", required=True)
    bsub.add_parser("show").set_defaults(fn=cmd_budget_show)
    bsub.add_parser("authorize", help="OWNER ONLY: authorize the current budget.json").set_defaults(
        fn=cmd_budget_authorize)
    for name, fn, help_ in (("approve", cmd_approve, "OWNER ONLY: approve the current version"),
                            ("request-changes", cmd_request_changes, "OWNER ONLY: reject with notes"),
                            ("reopen", cmd_reopen, "OWNER ONLY: withdraw an approval"),
                            ("history", cmd_history, "show a segment's full history")):
        c = sub.add_parser(name, help=help_)
        c.add_argument("project")
        c.add_argument("segment", type=int)
        if name == "request-changes":
            c.add_argument("--notes", required=True)
        if name == "reopen":
            c.add_argument("--reason", required=True)
        c.set_defaults(fn=fn)
    c = sub.add_parser("reopen-many", help="OWNER ONLY: withdraw several approvals with one confirmation")
    c.add_argument("project"); c.add_argument("segments", type=int, nargs="+")  # noqa: E702
    c.add_argument("--reason", required=True); c.set_defaults(fn=cmd_reopen_many)  # noqa: E702
    c = sub.add_parser("revalidate-all", help="OWNER ONLY: approve again every approved segment an earlier change "
                                               "made stale (footage unchanged), one confirmation")
    c.add_argument("project"); c.set_defaults(fn=cmd_revalidate_all)  # noqa: E702
    sub.add_parser("backup", help="copy the state database to state/backups/").set_defaults(fn=cmd_backup)
    sub.add_parser("terminal-check", help="test that owner confirmations work in this terminal").set_defaults(
        fn=cmd_terminal_check)
    n = sub.add_parser("next", help="show the next authorized action for a project (resume)")
    n.add_argument("project")
    n.set_defaults(fn=cmd_next)
    so = sub.add_parser("sop", help="official SOP commands")
    so.add_subparsers(dest="scmd", required=True).add_parser("verify").set_defaults(fn=cmd_sop_verify)
    v = sub.add_parser("validate", help="run deterministic preflight on a project's records")
    v.add_argument("project")
    v.set_defaults(fn=cmd_validate)

    # ---- Phase 4: learning
    fb = sub.add_parser("feedback", help="record and inspect owner feedback").add_subparsers(dest="fcmd", required=True)
    f_add = fb.add_parser("add", help="record feedback (exact words preserved)")
    f_add.add_argument("--text", required=True, help="the owner's exact words")
    f_add.add_argument("--project")
    f_add.add_argument("--brand")
    f_add.add_argument("--segment", type=int)
    f_add.add_argument("--version", type=int)
    f_add.add_argument("--shots", help="comma-separated shot IDs")
    f_add.add_argument("--at", action="append", help="timecode or range, e.g. 00:12-00:15 (repeatable)")
    f_add.add_argument("--type", help="only if the owner stated it")
    f_add.add_argument("--category", action="append", help="QC category (repeatable)")
    f_add.add_argument("--owner-confirmed", action="store_true", help="the owner confirmed type/categories")
    f_add.set_defaults(fn=cmd_feedback_add)
    f_list = fb.add_parser("list")
    f_list.add_argument("--project")
    f_list.set_defaults(fn=cmd_feedback_list)
    f_show = fb.add_parser("show")
    f_show.add_argument("uid")
    f_show.set_defaults(fn=cmd_feedback_show)
    f_conf = fb.add_parser("confirm", help="record the owner's confirmed interpretation")
    f_conf.add_argument("uid")
    f_conf.add_argument("--type", required=True)
    f_conf.add_argument("--category", action="append")
    f_conf.add_argument("--interpretation", required=True)
    f_conf.set_defaults(fn=cmd_feedback_confirm)

    ls = sub.add_parser("lesson", help="lessons").add_subparsers(dest="lcmd", required=True)
    l_list = ls.add_parser("list")
    l_list.add_argument("--status")
    l_list.add_argument("--scope")
    l_list.set_defaults(fn=cmd_lesson_list)
    l_show = ls.add_parser("show")
    l_show.add_argument("uid")
    l_show.set_defaults(fn=cmd_lesson_show)
    l_new = ls.add_parser("create", help="create a PROPOSED lesson from a JSON file")
    l_new.add_argument("--json", required=True)
    l_new.set_defaults(fn=cmd_lesson_create)
    l_st = ls.add_parser("status", help="lifecycle transition (not approve/supersede)")
    l_st.add_argument("uid")
    l_st.add_argument("to")
    l_st.add_argument("--note", required=True)
    l_st.set_defaults(fn=cmd_lesson_status)
    l_ev = ls.add_parser("evidence", help="add evidence")
    l_ev.add_argument("uid")
    l_ev.add_argument("--kind", required=True)
    l_ev.add_argument("--ref", required=True)
    l_ev.add_argument("--desc", required=True)
    l_ev.add_argument("--project")
    l_ev.add_argument("--contradicts", action="store_true")
    l_ev.set_defaults(fn=cmd_lesson_evidence)
    l_ap = ls.add_parser("approve", help="OWNER ONLY: approve a validated lesson")
    l_ap.add_argument("uid")
    l_ap.set_defaults(fn=cmd_lesson_approve)
    l_pr = ls.add_parser("promote", help="OWNER ONLY: change a lesson's scope")
    l_pr.add_argument("uid")
    l_pr.add_argument("--scope", required=True)
    l_pr.add_argument("--ref", required=True, help='JSON, e.g. {"brand": "everwell"}')
    l_pr.set_defaults(fn=cmd_lesson_promote)

    lg = sub.add_parser("learning", help="retrieval, application tracking, reports").add_subparsers(
        dest="gcmd", required=True)
    g_ctx = lg.add_parser("context", help="retrieve relevant lessons for a production task")
    g_ctx.add_argument("--stage", required=True)
    for opt in ("brand", "project", "scene-type", "provider", "model", "model-version", "repair-task", "characters",
                "shot-tags", "continuity", "defect-categories", "keywords", "ad-format", "objective",
                "product-visibility", "creative-problem", "emotional-effect", "interactions", "script-traits"):
        g_ctx.add_argument(f"--{opt}")
    g_ctx.add_argument("--json", action="store_true")
    g_ctx.set_defaults(fn=cmd_learning_context)
    g_ap = lg.add_parser("apply", help="record applied/excluded for a retrieved lesson")
    g_ap.add_argument("task")
    g_ap.add_argument("lesson")
    g_ap.add_argument("--applied", help="what it influenced")
    g_ap.add_argument("--excluded", help="why it was excluded")
    g_ap.set_defaults(fn=cmd_learning_apply)
    g_cl = lg.add_parser("close")
    g_cl.add_argument("task")
    g_cl.set_defaults(fn=cmd_learning_close)
    lg.add_parser("report").set_defaults(fn=cmd_learning_report)
    lg.add_parser("propose-checks").set_defaults(fn=cmd_learning_propose)
    rs = sub.add_parser("research", help="advertising research and creative intelligence").add_subparsers(
        dest="rcmd", required=True)
    r_src = rs.add_parser("sources", help="list research sources")
    r_src.add_argument("--type")
    r_src.set_defaults(fn=cmd_research_sources)
    r_show = rs.add_parser("show", help="inspect a SRC-/AD-/RF-/CP-/RO- record with evidence and history")
    r_show.add_argument("uid")
    r_show.set_defaults(fn=cmd_research_show)
    rs.add_parser("ads", help="list advertisement analyses").set_defaults(fn=cmd_research_ads)
    r_pr = rs.add_parser("principles", help="search creative principles")
    r_pr.add_argument("--area")
    r_pr.add_argument("--search")
    r_pr.set_defaults(fn=cmd_research_principles)
    r_ctx = rs.add_parser("context", help="research principles for a production task")
    r_ctx.add_argument("--stage", required=True)
    for opt in ("brand", "project", "scene-type", "ad-format", "objective", "product-visibility", "creative-problem",
                "shot-tags", "emotional-effect", "interactions", "script-traits", "keywords"):
        r_ctx.add_argument(f"--{opt}")
    r_ctx.add_argument("--limit", type=int, default=8)
    r_ctx.add_argument("--json", action="store_true")
    r_ctx.set_defaults(fn=cmd_research_context)
    rs.add_parser("summary").set_defaults(fn=cmd_research_summary)
    rs.add_parser("gaps", help="identify knowledge gaps").set_defaults(fn=cmd_research_gaps)
    r_imp = rs.add_parser("import", help="import a reviewed research dataset (JSON)")
    r_imp.add_argument("file")
    r_imp.set_defaults(fn=cmd_research_import)
    r_met = rs.add_parser("import-metrics", help="import owner-authorized campaign analytics (JSON)")
    r_met.add_argument("file")
    r_met.set_defaults(fn=cmd_research_import_metrics)
    rs.add_parser("playbook", help="regenerate knowledge/everwell/creative-playbook.md").set_defaults(
        fn=cmd_research_playbook)
    r_out = rs.add_parser("outdated", help="mark a source/finding/principle as needing revalidation")
    r_out.add_argument("uid")
    r_out.add_argument("--reason", required=True)
    r_out.set_defaults(fn=cmd_research_outdated)

    r_vid = rs.add_parser("ingest-video", help="register a locally supplied ad video, probe it and extract sampled frames")
    r_vid.add_argument("file")
    r_vid.add_argument("--advertiser", required=True)
    r_vid.add_argument("--collection")
    r_vid.add_argument("--ad-id")
    r_vid.add_argument("--every", type=float, default=1.0, help="seconds between sampled frames")
    r_vid.add_argument("--permission", default="owner-supplied for internal creative analysis only")
    r_vid.set_defaults(fn=cmd_research_ingest_video)

    pl = sub.add_parser("plan", help="Phase 6 creative planning (mega context engine)").add_subparsers(
        dest="pcmd", required=True)
    p_init = pl.add_parser("init", help="create a project folder")
    p_init.add_argument("project")
    p_init.add_argument("--brand", required=True)
    p_init.add_argument("--title", required=True)
    p_init.add_argument("--synthetic", action="store_true")
    p_init.set_defaults(fn=cmd_plan_init)
    p_scr = pl.add_parser("ingest-script", help="register the original script and build the locked ledger")
    p_scr.add_argument("project")
    p_scr.add_argument("file")
    p_scr.add_argument("--variant", help="owner-selected alternate opening, if the script has several")
    p_scr.add_argument("--cta", help="comma-separated line IDs that are the CTA")
    p_scr.set_defaults(fn=cmd_plan_ingest_script)
    p_reg = pl.add_parser("register-asset", help="register a reference asset (copied read-only, fingerprinted, pending)")
    p_reg.add_argument("project")
    p_reg.add_argument("file")
    p_reg.add_argument("--asset-id", required=True)
    p_reg.add_argument("--type", required=True)
    p_reg.add_argument("--purpose", required=True)
    p_reg.add_argument("--role")
    p_reg.add_argument("--permission", default="unknown")
    p_reg.set_defaults(fn=cmd_plan_register_asset)
    p_kn = pl.add_parser("knowledge", help="mandatory lesson + research retrieval for planning (or --record applications)")
    p_kn.add_argument("project")
    p_kn.add_argument("--record", action="store_true")
    p_kn.set_defaults(fn=cmd_plan_knowledge)
    p_val = pl.add_parser("validate", help="deterministic plan validation (--record logs review pass A)")
    p_val.add_argument("project")
    p_val.add_argument("--record", action="store_true")
    p_val.set_defaults(fn=cmd_plan_validate)
    p_ver = pl.add_parser("record-version", help="snapshot plan/shot-plan.json as the next plan version")
    p_ver.add_argument("project")
    p_ver.add_argument("--note", required=True)
    p_ver.add_argument("--authored-by", default="claude (creative-director)")
    p_ver.set_defaults(fn=cmd_plan_record_version)
    p_rev = pl.add_parser("review-record", help="record a review pass result from a findings JSON file")
    p_rev.add_argument("project")
    p_rev.add_argument("--pass", dest="review_pass", required=True)
    p_rev.add_argument("--reviewer-type", required=True, choices=["deterministic", "ai_independent", "ai_self", "human"])
    p_rev.add_argument("--reviewer", required=True)
    p_rev.add_argument("--result", required=True, choices=["pass", "issues", "blocked"])
    p_rev.add_argument("--file", required=True)
    p_rev.set_defaults(fn=cmd_plan_review_record)
    p_stg = pl.add_parser("stage", help="mark a planning stage checkpoint")
    p_stg.add_argument("project")
    p_stg.add_argument("stage")
    p_stg.add_argument("status", choices=["pending", "in_progress", "completed", "blocked"])
    p_stg.add_argument("--detail")
    p_stg.set_defaults(fn=cmd_plan_stage)
    p_ren = pl.add_parser("render", help="render mega-context.md, its index and the creative overview")
    p_ren.add_argument("project")
    p_ren.set_defaults(fn=cmd_plan_render)
    p_show = pl.add_parser("show", help="print one indexed section (scene, shot, character, segment or section number)")
    p_show.add_argument("project")
    p_show.add_argument("key")
    p_show.set_defaults(fn=cmd_plan_show)
    p_cmp = pl.add_parser("compile", help="compile segment briefs (optionally against a provider profile JSON)")
    p_cmp.add_argument("project")
    p_cmp.add_argument("--profile")
    p_cmp.set_defaults(fn=cmd_plan_compile)
    p_st = pl.add_parser("status", help="resume: planning state, readiness and next action")
    p_st.add_argument("project")
    p_st.set_defaults(fn=cmd_plan_status)
    p_ap = pl.add_parser("approve", help="OWNER ONLY: approve (or request changes to) the current creative plan")
    p_ap.add_argument("project")
    p_ap.add_argument("--request-changes", action="store_true")
    p_ap.add_argument("--notes")
    p_ap.set_defaults(fn=cmd_plan_approve)

    ck = sub.add_parser("check", help="check proposals").add_subparsers(dest="ccmd", required=True)
    c_acc = ck.add_parser("accept", help="OWNER ONLY: accept a proposed deterministic check")
    c_acc.add_argument("uid")
    c_acc.set_defaults(fn=cmd_check_accept)

    from .cli_continuity import register as register_continuity
    register_continuity(sub)
    from .cli_provider import register as register_provider
    register_provider(sub)
    from .cli_inspect import register as register_inspect
    register_inspect(sub)
    from .cli_reasoning import register as register_reasoning
    register_reasoning(sub)
    from .cli_dashboard import register as register_dashboard
    register_dashboard(sub)
    from .cli_delivery import register as register_delivery
    register_delivery(sub)
    from .cli_chat import register as register_chat
    register_chat(sub, pl)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        with Studio() as s:
            args.fn(s, args)
    except StudioError as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return 2
    return 0
