"""Continuity-aware generation briefs (extends the Phase 6 compiler) with recorded sources and staleness detection.

A brief for segment N contains the Phase 6 essential/supporting context PLUS:
  * the ACTUAL accepted ending of segment N-1 (observed values with status/method/confidence; unknown stays unknown)
  * the required next opening = planned opening with the owner-accepted adjustments applied (marked as adjusted)
  * the incoming transition contract (classification, must-match, may-change, failure modes, checks)
  * scoped instructions (global / character / environment / scene / segment / shot / transition)
  * selected references and why; dropped optional references and why
  * lessons retrieved for continuity + prompt preparation, with the decision taken for each (critical ones must be
    applied or excluded with a reason: decisions live in plan/briefs/SEGnn.lessons.json)
  * relevant research principles (advisory, with their evidence limits), known risks, prohibited inconsistencies
  * the mega context sections that govern this segment

Previous footage never overrides the script or protected requirements: dialogue, identity, product and claims rules
come from the plan/ledger/approvals, and adjustments may only change state carried across the cut (positions,
held objects, posture), never script, identity, product or approved creative decisions.

Every compiled brief is stored with the fingerprints of everything it used (generation_briefs). The gate recompiles
the source fingerprint and refuses a brief whose sources changed (STALE_BRIEF).
"""

import json
from pathlib import Path

from .. import db
from ..learning import learning_context
from ..learning.retrieval import RetrievalContext, retrieve
from ..learning.store import LearningError, LearningStore, is_production_root
from ..planning.compiler import UNVERIFIED_PROFILE, compile_segment
from ..planning.state import (assets_fingerprint, current_version, ledger_fingerprint, plan_fingerprint,
                              settings_fingerprint)
from . import references as refsel
from .approvals import all_asset_status
from .contracts import build_contracts
from ..human import all_clips_first
from .observations import canonical, gate_view, sha
from .scopes import for_segment

ADJUSTABLE = {"position", "posture", "holding", "holder", "screen_position"}

# words that mark a join requirement as a lasting rule (kept throughout), not a moment's state (true at the cut only)
_LASTING = ("identit", "wardrobe", "light", "screen sides", "no glasses", "grooming", "voice")


def join_rule(m):
    """A join requirement compiled into the prompt. Lasting rules (identities, wardrobe, light, screen sides) hold for
    the whole segment; a state (where people stand, what they hold) holds AT THE CUT and the planned shots may change it
    afterwards - "do not change: both standing across the island" fought scripted movement (Robert SEG06 v147, SEG08 v164)."""
    low = str(m).lower()
    return f"keep: {m}" if any(w in low for w in _LASTING) else f"at the start: {m}"


def _load(pdir, rel):
    p = pdir / rel
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def shot_tags(plan, seg, incoming_class):
    shots = [s for s in plan["shots"] if s["segment_id"] == seg["segment_id"]]
    tags = {"dialogue"} if any((s.get("audio") or {}).get("lines") for s in shots) else set()
    if incoming_class in ("same_scene_continuation", "cut_on_action", "motivated_angle_change", "reaction_cut"):
        tags.add("continuation")
    if incoming_class == "new_story_day":
        tags.add("new_day")
    if any((s.get("product") or {}).get("appears") for s in shots):
        tags.add("product")
    if any(len(s.get("characters", [])) >= 2 for s in shots):
        tags.add("two_character")
    if seg.get("is_final"):
        tags.add("final_segment")
    return sorted(tags)


LESSON_STAGES = ("continuity_analysis", "prompt_preparation", "pre_generation_validation")


def lesson_queries(plan, seg, incoming_class, brand, project, provider=None, model=None):
    tags = shot_tags(plan, seg, incoming_class)
    return [(stage, {"brand": brand, "project": project, "shot_tags": tuple(tags),
                     **({"provider": provider} if provider else {}), **({"model": model} if model else {})})
            for stage in LESSON_STAGES]


def critical_lessons_now(studio, plan, seg, incoming_class, brand, project, provider=None, model=None):
    """Critical lessons that apply right now (read-only retrieval, nothing logged)."""
    store = LearningStore(studio)
    out = set()
    for stage, facts in lesson_queries(plan, seg, incoming_class, brand, project, provider, model):
        res = retrieve(store, RetrievalContext(stage=stage, **facts), record=False)
        out |= {l["uid"] for l in res["lessons"] if l["must_address"]}
    return out


def sources_fingerprint(studio, project, index, *, profile=None):
    """Everything a brief depends on, EXCEPT the lesson task ids (lessons are re-checked separately)."""
    pdir = Path(studio.root) / "projects" / project
    plan, man = _load(pdir, "plan/shot-plan.json"), _load(pdir, "assets/manifest.json") or {"assets": []}
    cur = current_version(studio, project)
    prev = gate_view(studio, project, index, plan, _load(pdir, "script/ledger.json")) if index > 1 else {}
    kc = _load(pdir, "plan/knowledge-context.json")
    decisions = _load(pdir, f"plan/briefs/SEG{index:02d}.lessons.json") or {}
    prev_seg = studio.segments.get(project, index - 1) if index > 1 else None
    src = {"plan_version": cur["version"] if cur else None, "plan_sha256": plan_fingerprint(plan) if plan else None,
           "ledger_sha256": ledger_fingerprint(pdir), "assets_sha256": assets_fingerprint(man),
           "settings_sha256": settings_fingerprint(pdir),
           "asset_approvals": {k: v["approval_id"] for k, v in all_asset_status(studio, project).items() if v["valid"]},
           "previous_approved": ({"version": prev_seg.approved_version, "sha256": prev_seg.approved_hash}
                                 if prev_seg else None),
           "previous_observation": prev.get("observation"), "previous_observation_sha256": prev.get("record_sha256"),
           "accepted_adjustments_sha256": sha(prev.get("adjustments", [])) if index > 1 else None,
           "knowledge_context_sha256": sha(kc) if kc else None, "lesson_decisions_sha256": sha(decisions),
           "provider_profile": (profile or UNVERIFIED_PROFILE).get("name")}
    return src, sha(src)


def compile_brief(studio, project, index, *, profile=None, provider=None, model=None, record=True):
    pdir = Path(studio.root) / "projects" / project
    plan, ledger = _load(pdir, "plan/shot-plan.json"), _load(pdir, "script/ledger.json")
    man = _load(pdir, "assets/manifest.json") or {"assets": []}
    proj = _load(pdir, "project.json") or {}
    profile = profile or UNVERIFIED_PROFILE
    seg = next(g for g in plan["segments"] if g["index"] == index)
    kc = _load(pdir, "plan/knowledge-context.json") or {"items": []}
    base = compile_segment(plan, ledger, seg["segment_id"], knowledge_items=kc.get("items", []), profile=profile)
    contracts = {c["contract_id"]: c for c in build_contracts(plan, ledger)}
    first, last = seg["shot_ids"][0], seg["shot_ids"][-1]
    incoming = next((c for c in contracts.values() if c["to"] == first), None)
    outgoing = next((c for c in contracts.values() if c["from"] == last), None)
    inner = [c for c in contracts.values() if c["from"] in seg["shot_ids"] and c["to"] in seg["shot_ids"]]
    conflicts = list(base["conflicts"])

    # ---- previous actual ending and the corrected next opening
    prev = gate_view(studio, project, index, plan, ledger)
    previous_actual, adjustments = None, []
    if index > 1:
        if prev.get("missing"):
            conflicts.append(f"previous actual ending unavailable: {prev['missing']}")
        else:
            row = studio.conn.execute("SELECT record_json FROM continuity_observations WHERE uid=?",
                                      (prev["observation"],)).fetchone()
            rec = json.loads(row["record_json"])
            previous_actual = {"observation": prev["observation"], "version_no": rec["version_no"],
                               "footage_sha256": rec["footage_sha256"], "methods": sorted({e["method"] for e in rec["evidence"]}),
                               "ending_state": rec["ending_state"],
                               "note": "OBSERVED values (status/method/confidence per field). 'unknown' was not inspected."}
            adjustments = [a for a in prev["adjustments"] if a["field"] in ADJUSTABLE]
            for d in prev["stops"]:
                conflicts.append(f"unresolved continuity discrepancy from the previous ending: {d.category} {d.code} "
                                 f"{d.entity}.{d.field}")
    opening = json.loads(json.dumps(incoming["required_opening"])) if incoming else {
        "text": seg.get("start_state"), "characters": {}}
    for a in adjustments:
        if a["entity"] in opening.get("characters", {}):
            opening["characters"][a["entity"]][a["field"]] = a["adopt"]
            opening["characters"][a["entity"]].setdefault("_adjusted", []).append(
                {"field": a["field"], "planned": a["planned_next_opening"], "reason": a["reason"]})
        else:
            opening.setdefault("objects", {})[a["entity"]] = {a["field"]: a["adopt"], "_adjusted_from": a["planned_next_opening"],
                                                             "reason": a["reason"]}

    # ---- references
    av = {k: (v["valid"], v["reason"]) for k, v in all_asset_status(studio, project).items()}
    prev_rec = None
    if previous_actual:
        prev_rec = json.loads(studio.conn.execute("SELECT record_json FROM continuity_observations WHERE uid=?",
                                                  (previous_actual["observation"],)).fetchone()["record_json"])
    prev_footage = None
    if index > 1:
        pver = studio.segments.basis_version(project, index - 1)
        if pver is not None:
            dur = (prev_rec or {}).get("duration_seconds")
            if not dur:   # measured from the approved file: video references are billed by their length
                try:
                    from ..inspection import media as _media
                    dur = _media.probe(studio.segments.abs_path(pver["file_path"]))["duration"]
                except Exception:
                    dur = None
            prev_footage = {"ref": pver["file_path"], "sha256": pver["content_hash"], "duration": dur}
    refs = refsel.select(plan, man, index, incoming_class=incoming["classification"] if incoming else None,
                         prev_observation=prev_rec, asset_valid=av, profile=profile, prev_footage=prev_footage,
                         incoming_contract=incoming, sources_unapproved=all_clips_first(studio.root, project) and not
                         all(studio.segments.approval_status(project, i)[0] for i in range(1, index)))
    conflicts += [c for c in refs["conflicts"] if c not in conflicts]

    # ---- lessons (mandatory retrieval) + research, with recorded decisions
    brand = proj.get("brand", "everwell")
    decisions = _load(pdir, f"plan/briefs/SEG{index:02d}.lessons.json") or {}
    lessons, research, tasks = {}, {}, []
    production = is_production_root(studio.root)
    for stage, facts in lesson_queries(plan, seg, incoming["classification"] if incoming else None, brand, project,
                                       provider, model):
        ctx = learning_context(studio, stage, research_limit=4, **facts) if record else {
            **retrieve(LearningStore(studio), RetrievalContext(stage=stage, **facts), record=False), "research": {"principles": []}}
        tasks.append(ctx.get("task_uid"))
        for l in ctx["lessons"]:
            e = lessons.setdefault(l["uid"], {"uid": l["uid"], "title": l["title"], "statement": l["statement"],
                                              "status": l["status"], "must_address": False, "tasks": [],
                                              "decision": decisions.get(l["uid"])})
            e["must_address"] = e["must_address"] or l["must_address"]
            e["tasks"].append(ctx.get("task_uid"))
        for p in ctx.get("research", {}).get("principles", []):
            research.setdefault(p["uid"], {"uid": p["uid"], "title": p["title"], "confidence": p["confidence"],
                                           "guidance": p["implementation_guidance"], "warnings": p.get("warnings", []),
                                           "limits": "advisory; visual presentation only; see source evidence limits"})
    for l in lessons.values():
        if l["must_address"] and not (l["decision"] or {}).get("decision"):
            conflicts.append(f"critical lesson {l['uid']} has no applied/excluded decision in "
                             f"plan/briefs/SEG{index:02d}.lessons.json")
    if record:
        L = studio.learning
        for l in lessons.values():
            d = l["decision"] or {}
            if d.get("decision") in ("applied", "excluded"):
                for t in l["tasks"]:
                    try:
                        L.record_application(t, l["uid"], decision=d["decision"], influenced=d.get("influenced"),
                                             exclusion_reason=d.get("reason"))
                    except LearningError:
                        pass
        for t in {t for t in tasks if t}:
            try:
                L.close_task(t)
            except LearningError:
                pass  # a critical lesson without a decision keeps the task open (and the brief BLOCKED)

    # ---- mega context sections that govern this segment
    idx = _load(pdir, "plan/mega-context.index.json") or {}
    want = set(seg["shot_ids"]) | {seg["segment_id"]} | {s["scene_id"] for s in plan["shots"] if s["segment_id"] == seg["segment_id"]} \
        | {c["character_id"] for s in plan["shots"] if s["segment_id"] == seg["segment_id"] for c in s["characters"]}
    sections = {k: v for k, v in (idx.get("ids", idx) if isinstance(idx, dict) else {}).items() if k in want}

    must = (incoming or {}).get("must_match", [])
    # after a planned cut to a new angle, camera-relative fields of the previous shot (where he sat in ITS frame, which
    # way he faced ITS camera) describe the old camera, not the new opening: printing "screen_position must start as
    # 'centre, tight close-up'" fights the planned angle change (Robert SEG04 prompt preview)
    from .references import CUT_AWAY_CLASSES
    camera_relative = {"screen_position", "orientation"}
    cut_away = (incoming or {}).get("classification") in CUT_AWAY_CLASSES
    # a join requirement holds AT THE CUT; the segment's own planned moves may change it afterwards. "do not change: both
    # standing across the island" read as segment-wide and fought scripted movement (Robert SEG06 v147, SEG08 v164)
    prohibited_inconsistencies = [join_rule(m) for m in must] + [
        f"{d['entity']}: {d['field']} must start as {d['adopt']!r} (accepted footage), not as planned"
        for d in adjustments if not (cut_away and d.get("field") in camera_relative)]
    status = "BLOCKED" if conflicts else ("READY" if profile.get("verified") else "UNVERIFIED_PROVIDER")
    src, src_sha = sources_fingerprint(studio, project, index, profile=profile)
    brief = {"segment_id": seg["segment_id"], "segment_index": index, "status": status, "conflicts": conflicts,
             "plan_version": src["plan_version"], "sources": src, "sources_sha256": src_sha,
             "phase6": {"essential": base["essential"], "supporting": base["supporting"]},
             "instructions": for_segment(plan, seg["segment_id"]),
             "previous_actual_ending": previous_actual,
             "required_next_opening": opening,
             "accepted_adjustments": adjustments,
             "incoming_transition": incoming, "outgoing_transition": outgoing,
             "internal_transitions": [{k: c[k] for k in ("contract_id", "classification", "must_match",
                                                          "failure_modes")} for c in inner],
             "references": refs, "lessons": sorted(lessons.values(), key=lambda x: x["uid"]),
             "research": sorted(research.values(), key=lambda x: x["uid"]),
             "risks": [r for r in plan.get("risks", [])],
             "prohibited_inconsistencies": prohibited_inconsistencies, "mega_context_sections": sections,
             "authority": "Script, approved assets, claims rules and the SOP outrank previous footage, lessons and "
                          "research. Adjustments only change state carried across the cut."}
    content = {k: v for k, v in brief.items() if k not in ("lessons",)}
    content["lesson_decisions"] = {l["uid"]: l["decision"] for l in brief["lessons"]}
    brief["brief_sha256"] = sha(content)
    out = pdir / "plan" / "briefs"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"SEG{index:02d}.continuity.json").write_text(json.dumps(brief, indent=1, ensure_ascii=False, default=str),
                                                         encoding="utf-8")
    (out / f"SEG{index:02d}.continuity.md").write_text(markdown(brief), encoding="utf-8")
    if record:
        with db.transaction(studio.conn):
            uid = f"BRF-{studio.conn.execute('SELECT COALESCE(MAX(id),0)+1 FROM generation_briefs').fetchone()[0]:05d}"
            studio.conn.execute(
                "INSERT INTO generation_briefs(uid, project, segment_index, brief_sha256, sources_sha256, sources_json, "
                "status, learning_task, synthetic, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (uid, project, index, brief["brief_sha256"], src_sha, canonical(src), status,
                 ",".join(t for t in tasks if t), int(bool(proj.get("synthetic")) and not production), studio.now_iso()))
        brief["uid"] = uid
    return brief


def brief_freshness(studio, project, index, brief_sha256, *, profile=None):
    """(ok, reason). The brief must be the latest one for the segment and built from the current sources."""
    row = studio.conn.execute("SELECT * FROM generation_briefs WHERE project=? AND segment_index=? ORDER BY id DESC "
                              "LIMIT 1", (project, index)).fetchone()
    if row is None:
        return False, "no continuity brief has been compiled for this segment (studio continuity brief)"
    if not brief_sha256:
        return False, "the generation request does not name the brief it was built from (params.brief_sha256)"
    if row["brief_sha256"] != brief_sha256:
        return False, "the request uses an older or different brief than the latest compiled one"
    if row["status"] == "BLOCKED":
        return False, "the latest brief is BLOCKED (see its conflicts)"
    _, now = sources_fingerprint(studio, project, index, profile=profile)
    if now != row["sources_sha256"]:
        old, new = json.loads(row["sources_json"]), sources_fingerprint(studio, project, index, profile=profile)[0]
        changed = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
        return False, f"STALE_BRIEF: sources changed since compilation ({', '.join(changed)}); recompile"
    return True, row["uid"]


def markdown(b):
    o = [f"# Continuity brief {b['segment_id']} (plan v{b['plan_version']})", "",
         f"status: **{b['status']}**  ", f"plan_sha256: {b['sources']['plan_sha256']}  ",
         f"brief_sha256: {b['brief_sha256']}  ", f"sources_sha256: {b['sources_sha256']}", ""]
    if b["conflicts"]:
        o += ["## CONFLICTS (generation blocked)"] + [f"- {c}" for c in b["conflicts"]] + [""]
    inc = b["incoming_transition"]
    o += ["## Incoming transition", f"- {inc['contract_id']} · {inc['classification']} · story time: {inc['story_time']}"
          if inc else "- opening segment (no previous footage required)"]
    if inc:
        o += [f"- must match: {'; '.join(inc['must_match']) or '—'}", f"- may change: {'; '.join(inc['may_change']) or '—'}"]
    o += ["", "## Previous ACTUAL ending (accepted footage)"]
    pa = b["previous_actual_ending"]
    if pa:
        o += [f"- observation {pa['observation']} of v{pa['version_no']} ({', '.join(pa['methods'])})"]
        for c in pa["ending_state"].get("characters", []):
            vals = {k: (v["value"] if isinstance(v, dict) else v) for k, v in c.items() if k != "character_id"}
            o += [f"- {c['character_id']}: " + "; ".join(f"{k}={v}" for k, v in vals.items())]
    else:
        o += ["- n/a"]
    o += ["", "## Required opening of this segment"]
    for cid, c in b["required_next_opening"].get("characters", {}).items():
        adj = " **(adjusted to accepted footage)**" if c.get("_adjusted") else ""
        o += [f"- {cid}: position={c.get('position')}; posture={c.get('posture')}; holding={c.get('holding')}; "
              f"wardrobe={c.get('wardrobe_state_id')}{adj}"]
    o += ["", "## References"] + [f"- {'ESSENTIAL' if r['essential'] else 'optional'} {r['type']} {r['ref']} for "
                                   f"{r['for']}: {r['reason']}" for r in b["references"]["selected"]]
    o += [f"- note: {x}" for x in b["references"]["rationale"]]
    o += ["", "## Lessons"] + ([f"- {l['uid']}{' (CRITICAL)' if l['must_address'] else ''} {l['title']}: "
                                f"{(l['decision'] or {}).get('decision', 'no decision')}" for l in b["lessons"]] or ["- none retrieved"])
    o += ["", "## Prohibited inconsistencies"] + [f"- {x}" for x in b["prohibited_inconsistencies"]]
    o += ["", f"_{b['authority']}_", ""]
    return "\n".join(o)


__all__ = ["compile_brief", "brief_freshness", "sources_fingerprint", "critical_lessons_now", "shot_tags"]
