"""Chat-first owner review (OD-012 / OD-013, Everwell_Claude_Code_Master_Workflow.md).

The owner's recurring checkpoints are (1) the character sheet and (2) each completed segment. Claude PRESENTS the exact
item (a presentation record bound to the exact asset/version, listing everything the approval covers), the owner
replies in chat, and Claude applies the reply:
  * approve(): the owner's most recent message after the presentation must pass the strict approval classifier; the
    confirmation is issued by human.confirm_from_chat from the hook-recorded message (never from model text);
  * request_changes(): the owner's exact words are saved as feedback immediately; the segment/sheet moves to
    changes-requested; a repaired version that the owner rejects is recorded as a failed correction.
Approval of a corrected segment is recorded as evidence that the correction worked (learning). Questions and
anything ambiguous decide nothing. Each owner message decides at most one item.
"""

import json
import re
from pathlib import Path

from . import db, human, owner_chat
from .errors import StudioError


class ReviewError(StudioError):
    pass


def _utcnow():
    """Presentations use the same real UTC clock as the chat hook, so 'after the presentation' is comparable."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _synthetic(studio, project):
    f = Path(studio.root) / "projects" / project / "project.json"
    return bool(json.loads(f.read_text(encoding="utf-8")).get("synthetic")) if f.is_file() else False


def _open(studio, project=None):
    q = ("SELECT p.* FROM owner_presentations p WHERE NOT EXISTS (SELECT 1 FROM owner_presentation_outcomes o "
         "WHERE o.presentation_uid=p.uid)")
    args = ()
    if project:
        q += " AND p.project=?"
        args = (project,)
    rows = studio.conn.execute(q + " ORDER BY p.id DESC", args).fetchall()
    return [dict(r) for r in rows]


def _outcome(studio, uid, outcome, entry_id=None, detail=None):
    studio.conn.execute("INSERT INTO owner_presentation_outcomes(created_at, presentation_uid, outcome, chat_entry_id, "
                        "detail) VALUES (?,?,?,?,?)", (studio.now_iso(), uid, outcome, entry_id, detail))


def _record(studio, project, kind, item_ref, subject, covers, text):
    with db.transaction(studio.conn):
        for old in _open(studio):                       # only ONE item is ever awaiting the owner
            _outcome(studio, old["uid"], "superseded", detail="a newer item was presented")
        n = studio.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM owner_presentations").fetchone()["n"]
        uid = f"PR-{n:06d}"
        studio.conn.execute("INSERT INTO owner_presentations(id, uid, created_at, project, kind, item_ref, subject, "
                            "covers_json, displayed_text, synthetic) VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (n, uid, _utcnow(), project, kind, item_ref, subject, json.dumps(covers, default=str),
                             text, int(_synthetic(studio, project))))
    return get(studio, uid)


def get(studio, uid):
    r = studio.conn.execute("SELECT * FROM owner_presentations WHERE uid=?", (uid,)).fetchone()
    if r is None:
        raise ReviewError("NOT_FOUND", uid)
    d = dict(r)
    d["covers"] = json.loads(d.pop("covers_json"))
    o = studio.conn.execute("SELECT * FROM owner_presentation_outcomes WHERE presentation_uid=? ORDER BY id DESC LIMIT 1",
                            (uid,)).fetchone()
    d["outcome"] = dict(o) if o else None
    return d


# ============================================================================ presenting
def present_character_sheet(studio, project, asset_id):
    from .continuity.approvals import asset_subject
    pdir = Path(studio.root) / "projects" / project
    man = json.loads((pdir / "assets" / "manifest.json").read_text(encoding="utf-8"))
    a = next((x for x in man["assets"] if x["asset_id"] == asset_id), None)
    if a is None or a.get("type") != "character_sheet":
        raise ReviewError("NOT_A_CHARACTER_SHEET", f"{asset_id} is not a registered character sheet")
    from .inspection.media import sha256
    if sha256(pdir / a["path"]) != a["sha256"]:
        raise ReviewError("ASSET_FILE_CHANGED", "the file differs from its registered hash")
    text = (f"CHARACTER SHEET {asset_id} (version {a.get('version')}) — {pdir / a['path']}\n"
            "Reply 'approve' to approve this exact sheet, or describe what should change.")
    return _record(studio, project, "character_sheet", asset_id, asset_subject(project, asset_id, a["sha256"], "approved"),
                   {"asset_id": asset_id, "sha256": a["sha256"], "path": a["path"]}, text)


def _video_models(root):
    """The video models that may make an ad's clips: {model id: registry entry}."""
    from .revana import registry
    return {k: m for k, m in registry.load(root)["models"].items()
            if m.get("kind") == "video" and m.get("authorized_for_production")}


def _model_resolution(m):
    vals = m["fields"]["resolution"]["values"]
    return "480p" if "480p" in vals else vals[0]


def _named_model(text, models):
    """The model a short, clear reply asks for ("use Muse instead"), or None: questions and anything unclear decide nothing."""
    family = {k.split("-")[0]: k for k in models}
    m = re.fullmatch(r"(?:(?:ok|okay|yes|no|please|let'?s|i want|i'd like|i prefer)[, ]+)*(?:to )?(?:(?:use|go with|take|pick|do) )?"
                     rf"({'|'.join(map(re.escape, family))})(?: video)?(?: \d[\d.]*)?(?:[, ]+(?:instead|please|for this ad|for this one))*",
                     owner_chat._norm(text))
    return family[m[1]] if m else None


def present_video_model(studio, project, model, reason):
    """OD-080: Claude suggests the video model for this ad; no clip is generated until the person has answered."""
    from .revana import registry
    models = _video_models(studio.root)
    if model not in models:
        raise ReviewError("NOT_A_VIDEO_MODEL", f"{model} is not a video model in config/providers/revana.json: {sorted(models)}")
    if not (reason or "").strip():
        raise ReviewError("NO_REASON", "say in one plain sentence why this model fits this ad")
    if not (Path(studio.root) / "projects" / project / "project.json").is_file():
        raise ReviewError("NO_PROJECT", f"create the project first (studio plan init {project})")
    reg, names = registry.load(studio.root), {}
    for k, m in models.items():
        res = _model_resolution(m)
        est, _ = registry.estimate_video_credits(reg, k, resolution=res, duration=30, today=studio.now().date())
        names[k] = f"{m['display'].split(' (')[0]}, {res}, " + (f"about ${est['usd_estimate']:.2f} per 30 s clip before fixes"
                                                               if est else "price must be checked again")
    text = "\n".join([f"VIDEO MODEL for {project}: I suggest {names[model]}.", f"Why: {reason.strip()}",
                      *[f"Other choice: {v}." for k, v in names.items() if k != model],
                      "Reply 'approve' to use it, or name the one you want. No clip is made before your answer."])
    return _record(studio, project, "video_model", model, f"video-model:{project}:{model}", {"models": sorted(models)}, text)


def _apply_video_model(studio, project, pres, m):
    models = _video_models(studio.root)
    chosen = pres["item_ref"] if owner_chat.classify(m["text"]) == "approve" else _named_model(m["text"], models)
    if chosen not in models:
        raise ReviewError("NOT_AN_ANSWER", "the reply neither approves the suggestion nor clearly names another model; answer it, "
                          "then suggest again")
    f = Path(studio.root) / "projects" / project / "project.json"
    proj = json.loads(f.read_text(encoding="utf-8"))
    st, res, ref = proj["settings"], _model_resolution(models[chosen]), f"video model {pres['uid']}"
    mine = lambda e: e.get("setting") == "resolution" and str(e.get("owner_approval_ref", "")).startswith("video model ")  # noqa: E731
    if st.get("resolution") not in models[chosen]["fields"]["resolution"]["values"] or any(
            mine(e) for e in proj.get("settings_exceptions", [])):       # a resolution the person chose separately stays
        proj["settings_exceptions"] = [e for e in proj.get("settings_exceptions", []) if e.get("setting") != "resolution"]
        st["resolution"] = res
        if res != "480p":
            proj["settings_exceptions"].append({"setting": "resolution", "value": res, "owner_approval_ref":
                                                f"{ref}: {chosen} does not make 480p"})
    st["video_model"] = chosen
    with db.transaction(studio.conn):
        _consume(studio, m["id"], "video_model", f"video-model:{project}:{chosen}")
        _outcome(studio, pres["uid"], "approved", m["id"], chosen)
        f.write_text(json.dumps(proj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"approved": chosen, "kind": "video_model", "resolution": st["resolution"], "owner_words": m["text"]}


def video_model_status(studio, project):
    """(ok, reason) for the generation gate: the project's model is the one the person agreed to last."""
    from .revana import registry
    proj = json.loads((Path(studio.root) / "projects" / project / "project.json").read_text(encoding="utf-8"))
    model = (proj.get("settings") or {}).get("video_model", registry.PREFERRED_VIDEO_MODEL)
    r = studio.conn.execute("SELECT o.detail FROM owner_presentation_outcomes o JOIN owner_presentations p ON p.uid="
                            "o.presentation_uid WHERE p.project=? AND p.kind='video_model' AND o.outcome='approved' "
                            "ORDER BY o.id DESC LIMIT 1", (project,)).fetchone()
    if r is None:
        return False, f"nobody has agreed to a video model yet: studio review present-model {project} <model> --reason \"...\""
    if r["detail"] != model:
        return False, f"the person agreed to {r['detail']}, but the project is set to {model}; suggest the change first"
    return True, model


def observation_problems(studio, project, uid):
    """Discrepancies that would make the owner's approval fail to accept this recorded ending (the same test as
    continuity.observations.accept_observation), so they are fixed BEFORE the owner is asked."""
    from .continuity.observations import assess, get_observation
    pdir = Path(studio.root) / "projects" / project
    plan = json.loads((pdir / "plan" / "shot-plan.json").read_text(encoding="utf-8"))
    ledger = json.loads((pdir / "script" / "ledger.json").read_text(encoding="utf-8"))
    _row, rec = get_observation(studio, uid)
    a = assess(plan, ledger, rec)
    return [f"{d.category}: {d.code} {d.entity}.{d.field}" for d in a["self"] + a["next"]
            if d.category in ("blocking", "requires_repair", "requires_human_inspection")]


def present_segment(studio, project, index):
    """Bind the exact segment version, its QC report, the human checks it covers and its recorded ending."""
    from .dashboard.api import review_package
    seg = studio.segments.get(project, index)
    pkg = review_package(studio, project, index)
    if not pkg["can_approve"]:
        raise ReviewError("NOT_READY", "not ready for the owner: " + "; ".join(pkg["reasons"]))
    if pkg["blocking_defects"]:
        raise ReviewError("QC_DEFECTS_OPEN", f"confirmed/blocking defects {pkg['blocking_defects']} must be repaired "
                          "before the owner reviews the segment")
    from .multimodel.consult import gpt_step
    ok_gpt, gpt_qc = gpt_step(studio, project, "visual_qc_reviewer", f"footage:{project}:{index}:v{pkg['version']}")
    if not ok_gpt:
        raise ReviewError("GPT_CHECK_MISSING", gpt_qc)
    gpt_prompt = gpt_step(studio, project, "prompt_specialist", f"prompt:{project}:SEG{index:02d}")[1]
    last = max(s.index for s in studio.segments.list(project))
    if index < last and not pkg["observation"]:
        raise ReviewError("NO_OBSERVATION", "record the evidence-backed observed ending of this version first "
                          "(continuity skill); the owner's approval also accepts it")
    if pkg["observation"]:
        hard = observation_problems(studio, project, pkg["observation"])
        if hard:
            raise ReviewError("OBSERVATION_NOT_ACCEPTABLE", "the recorded ending could not be accepted with the "
                              "owner's approval; fix the observation first (studio continuity discrepancies): "
                              + "; ".join(hard))
    ver = studio.segments.version(seg, seg.current_version)
    path = studio.segments.abs_path(ver["file_path"])
    from .inspection.media import probe
    dur = (probe(path) or {}).get("duration")
    cost = studio.conn.execute("SELECT COALESCE(SUM(COALESCE(actual_micro, estimated_micro)), 0) AS m FROM "
                               "budget_transactions WHERE project=? AND segment_index=?", (project, index)).fetchone()["m"]
    checks = [c["question"] for c in pkg["human_checks"]]
    issues = [f"{d['uid']} ({d['severity']}, {d['verification']}): {d['description'][:140]}" for d in pkg["open_defects"]]
    text = "\n".join([f"SEGMENT {index} — version {pkg['version']} — {path}",
                      f"Duration {dur:.2f} s; credits spent on this segment so far: {cost / 1e6:.1f}" if dur else "",
                      f"ChatGPT: prompt {gpt_prompt}; final check {gpt_qc}",
                      "By replying 'approve' you confirm you watched it with sound and that:",
                      *[f"  - {q}" for q in checks],
                      "and you accept its recorded ending as the start of the next segment." if pkg["observation"]
                      else "",
                      "Points to look at: " + ("; ".join(issues) if issues else "none flagged"),
                      "Reply 'approve', or describe what should change."])
    covers = {"version": pkg["version"], "content_sha256": pkg["content_sha256"], "qc_report": pkg["qc_report"],
              "human_checks": [c["category"] for c in pkg["human_checks"]], "observation": pkg["observation"],
              "open_defects": [d["uid"] for d in pkg["open_defects"]], "path": str(path)}
    return _record(studio, project, "segment", f"{index}:v{pkg['version']}", pkg["subject"], covers,
                   "\n".join(x for x in text.splitlines() if x))


# ============================================================================ the owner's reply
def _current(studio, project):
    opens = _open(studio)
    if not opens:
        raise ReviewError("NOTHING_PRESENTED", "nothing is awaiting the owner's review")
    pres = opens[0]
    if pres["project"] != project:
        raise ReviewError("OTHER_ITEM", f"the item most recently presented is in project {pres['project']}")
    return get(studio, pres["uid"])


def owner_reply(studio, pres, entry_id=None):
    """The owner's message to use: the given one, or the most recent verified message after the presentation."""
    msgs = owner_chat.entries_after(studio.root, pres["created_at"])
    used = {r["entry_id"] for r in studio.conn.execute("SELECT entry_id FROM owner_chat_consumed")}
    msgs = [m for m in msgs if m["id"] not in used]
    if entry_id:
        m = next((x for x in msgs if x["id"] == entry_id), None)
        if m is None:
            raise ReviewError("NO_SUCH_REPLY", "that message is not an unused owner reply to this item")
        return m
    if not msgs:
        raise ReviewError("NO_OWNER_REPLY", "no owner message has been recorded since the item was presented "
                          "(the chat hook records messages; see `studio chat status`)")
    return msgs[-1]


def _consume(studio, entry_id, used_for, subject):
    try:
        studio.conn.execute("INSERT INTO owner_chat_consumed(created_at, entry_id, used_for, subject) VALUES (?,?,?,?)",
                            (studio.now_iso(), entry_id, used_for, subject))
    except Exception as e:  # noqa: BLE001
        if "UNIQUE" in str(e):
            raise ReviewError("REUSED", "that owner message was already used for a decision")
        raise


def approve(studio, project, *, entry_id=None):
    pres = _current(studio, project)
    m = owner_reply(studio, pres, entry_id)
    if pres["kind"] == "video_model":
        return _apply_video_model(studio, project, pres, m)
    if pres["kind"] == "character_sheet":
        from .continuity.approvals import decide_asset
        conf = human.confirm_from_chat(studio.root, m["id"], pres["subject"], kind="approve",
                                       presented_at=pres["created_at"])
        with db.transaction(studio.conn):
            _consume(studio, m["id"], "approve_character_sheet", pres["subject"])
        decide_asset(studio, project, pres["item_ref"], conf, decision="approved",
                     notes=f"approved in chat: {m['text'][:200]}")
        with db.transaction(studio.conn):
            _outcome(studio, pres["uid"], "approved", m["id"])
        return {"approved": pres["item_ref"], "kind": "character_sheet", "owner_words": m["text"]}
    index = int(pres["item_ref"].split(":")[0])
    from .dashboard.api import apply_segment_approval, review_package
    pkg = review_package(studio, project, index)
    if pkg["subject"] != pres["subject"]:
        with db.transaction(studio.conn):
            _outcome(studio, pres["uid"], "superseded", detail="the segment, its QC or its ending changed after it was "
                                                               "presented")
        raise ReviewError("STALE_PRESENTATION", "what was presented changed; present the current version again")
    conf = human.confirm_from_chat(studio.root, m["id"], pres["subject"], kind="approve",
                                   presented_at=pres["created_at"], segment_index=index)
    with db.transaction(studio.conn):
        _consume(studio, m["id"], f"approve_segment_{index}", pres["subject"])
    done = apply_segment_approval(studio, project, index, pkg, conf, (), reviewer="owner (chat)")
    with db.transaction(studio.conn):
        _outcome(studio, pres["uid"], "approved", m["id"])
    done["learning"] = learn_from_approval(studio, project, index, pkg["version"], m)
    done["owner_words"] = m["text"]
    return done


def approve_delegated(studio, project):
    """OD-066: Claude applies the approval itself for the segment it just presented, under the owner's project-scoped
    delegation (human.confirm_from_delegation). Segments only: a character sheet always needs the owner's own reply.
    Everything else is the normal path: the presented version, QC state and ending must be unchanged."""
    pres = _current(studio, project)
    if pres["kind"] != "segment":
        raise ReviewError("OWNER_ONLY", "only segments can be approved under the delegation")
    index = int(pres["item_ref"].split(":")[0])
    from .dashboard.api import apply_segment_approval, review_package
    pkg = review_package(studio, project, index)
    if pkg["subject"] != pres["subject"]:
        with db.transaction(studio.conn):
            _outcome(studio, pres["uid"], "superseded", detail="the segment, its QC or its ending changed after it was "
                                                               "presented")
        raise ReviewError("STALE_PRESENTATION", "what was presented changed; present the current version again")
    conf = human.confirm_from_delegation(studio.root, pres["subject"], project=project)
    done = apply_segment_approval(studio, project, index, pkg, conf, (), reviewer=conf.operator)
    with db.transaction(studio.conn):
        _outcome(studio, pres["uid"], "approved", detail=conf.operator)
    return done


def revalidate_delegated(studio, project):
    """OD-066 (owner's 'Let Claude re-approve'): re-approve, unchanged, every approved segment that needs
    revalidation because an earlier segment got a new approved version. Same exact version and file hash as before
    (approval_status already checks the file on disk); nothing new is ever approved here."""
    done = []
    for g in studio.segments.list(project):
        if not studio.segments.needs_revalidation(project, g.index):
            continue
        ver = studio.segments.version(g, g.approved_version)
        sub = studio.segments.decision_subject("approve", project, g.index, ver["version_no"], ver["content_hash"])
        conf = human.confirm_from_delegation(studio.root, sub, project=project, revalidation=True)
        studio.segments.approve(project, g.index, ver["version_no"], ver["content_hash"], conf)
        done.append({"segment": g.index, "version": ver["version_no"], "by": conf.operator})
    return {"revalidated": done}


def request_changes(studio, project, *, entry_id=None):
    pres = _current(studio, project)
    if pres["kind"] == "video_model":
        raise ReviewError("USE_APPROVE", "a reply that names a model is applied with `studio review approve`; otherwise answer it "
                          "and suggest again")
    m = owner_reply(studio, pres, entry_id)
    syn = _synthetic(studio, project)
    if pres["kind"] == "character_sheet":
        from .continuity.approvals import asset_subject, decide_asset
        sha = pres["covers"]["sha256"]
        sub = asset_subject(project, pres["item_ref"], sha, "rejected")
        conf = human.confirm_from_chat(studio.root, m["id"], sub, kind="changes", presented_at=pres["created_at"])
        fb = studio.learning.record_feedback(m["text"], project=project, source="owner", recorded_by="owner-chat",
                                             synthetic=syn)
        with db.transaction(studio.conn):
            _consume(studio, m["id"], "changes_character_sheet", sub)
        decide_asset(studio, project, pres["item_ref"], conf, decision="rejected", notes=f"feedback {fb['uid']}")
        with db.transaction(studio.conn):
            _outcome(studio, pres["uid"], "changes_requested", m["id"], fb["uid"])
        return {"feedback": fb["uid"], "kind": "character_sheet", "owner_words": m["text"]}
    index = int(pres["item_ref"].split(":")[0])
    v = pres["covers"]["version"]
    seg = studio.segments.get(project, index)
    sub = studio.segments.decision_subject("request-changes", project, index, v, pres["covers"]["content_sha256"])
    conf = human.confirm_from_chat(studio.root, m["id"], sub, kind="changes", presented_at=pres["created_at"],
                                   segment_index=index)
    fb = studio.learning.record_feedback(m["text"], project=project, segment_index=index, version_no=v, source="owner",
                                         recorded_by="owner-chat", synthetic=syn)
    with db.transaction(studio.conn):
        _consume(studio, m["id"], f"changes_segment_{index}", sub)
    if seg.state == "AWAITING_APPROVAL":
        studio.segments.request_changes(project, index, v, pres["covers"]["content_sha256"], conf, m["text"][:2000])
    else:
        studio.segments.owner_feedback_changes(project, index, f"owner feedback {fb['uid']} (chat)")
    with db.transaction(studio.conn):
        _outcome(studio, pres["uid"], "changes_requested", m["id"], fb["uid"])
    failed = learn_from_rejection(studio, project, index, v, m, fb["uid"])
    return {"feedback": fb["uid"], "segment": index, "version": v, "owner_words": m["text"],
            "repairs_marked_failed": failed,
            "next": "analyse the feedback (LEARNING_ENGINE §3): defect + cause hypothesis + lesson, then the least "
                    "destructive repair; present the corrected version"}


# ============================================================================ learning links
def _repairs_for(studio, project, index, version):
    return [dict(r) for r in studio.conn.execute(
        "SELECT r.* FROM repairs r JOIN defects d ON d.uid=r.defect_uid WHERE d.project=? AND d.segment_index=? AND "
        "r.result_version_no=?", (project, index, version))]


def learn_from_approval(studio, project, index, version, msg):
    """The owner's approval is evidence: a correction that produced this version worked; a first version approved
    without repairs is a success of the original setup. Lessons linked to those repairs gain owner evidence."""
    L, syn = studio.learning, _synthetic(studio, project)
    ev = [f"owner chat approval {msg['id']}", f"segment {index} v{version}"]
    out = {"repairs_confirmed": [], "successes": [], "lessons_supported": []}
    for rep in _repairs_for(studio, project, index, version):
        prior = json.loads(rep.get("verification_evidence") or "[]")
        L.verify_repair(rep["uid"], outcome="succeeded", evidence=prior + ev, verified_by="owner segment approval (chat)")
        out["repairs_confirmed"].append(rep["uid"])
        for les in studio.conn.execute("SELECT uid FROM lessons WHERE repair_uid=?", (rep["uid"],)).fetchall():
            L.add_evidence(les["uid"], kind="owner_observation", ref=msg["id"], project=project,
                           description=f"owner approved the corrected segment {index} v{version}")
            out["lessons_supported"].append(les["uid"])
    kind = "repair_strategy" if out["repairs_confirmed"] else ("first_attempt_approval" if version == 1 else "other")
    gen = studio.conn.execute("SELECT uid FROM generation_records WHERE project=? AND segment_index=? AND version_no=? "
                              "ORDER BY rowid DESC LIMIT 1", (project, index, version)).fetchone()
    w = L.record_success(kind=kind, project=project, segment_index=index, version_no=version,
                         generation_uid=gen["uid"] if gen else None, synthetic=syn,
                         description=f"owner approved segment {index} v{version} in chat"
                                     + (f" after repair(s) {out['repairs_confirmed']}" if out["repairs_confirmed"] else ""),
                         evidence=ev)
    out["successes"].append(w["uid"])
    return out


def learn_from_rejection(studio, project, index, version, msg, feedback_uid):
    """A rejected REPAIRED version means that correction did not satisfy the owner: recorded, never hidden."""
    failed = []
    for rep in _repairs_for(studio, project, index, version):
        prior = json.loads(rep.get("verification_evidence") or "[]")
        studio.learning.verify_repair(rep["uid"], outcome="failed",
                                      evidence=prior + [f"owner rejected segment {index} v{version} in chat {msg['id']}",
                                                        f"feedback {feedback_uid}"],
                                      verified_by="owner segment review (chat)")
        for les in studio.conn.execute("SELECT uid FROM lessons WHERE repair_uid=?", (rep["uid"],)).fetchall():
            studio.learning.add_evidence(les["uid"], kind="feedback", ref=feedback_uid, project=project,
                                         stance="contradicts",
                                         description=f"owner rejected the corrected segment {index} v{version}")
        failed.append(rep["uid"])
    return failed


# ============================================================================ owner-supplied references
def accept_supplied_asset(studio, project, asset_id, *, entry_id, original_name):
    """An owner-supplied reference file (product photo, style reference) is accepted from the owner's own chat
    message that supplied it (the message must mention the file). Not a creative review; rights/claims rules apply."""
    from .continuity.approvals import asset_subject, decide_asset
    pdir = Path(studio.root) / "projects" / project
    man = json.loads((pdir / "assets" / "manifest.json").read_text(encoding="utf-8"))
    a = next((x for x in man["assets"] if x["asset_id"] == asset_id), None)
    if a is None:
        raise ReviewError("NO_SUCH_ASSET", asset_id)
    if a.get("type") == "character_sheet":
        raise ReviewError("NEEDS_REVIEW", "character sheets are approved by the owner after review, not on supply")
    sub = asset_subject(project, asset_id, a["sha256"], "approved")
    conf = human.confirm_from_chat(studio.root, entry_id, sub, kind="supply", presented_at="1970-01-01T00:00:00+00:00",
                                   must_mention=[original_name, a["path"]])
    with db.transaction(studio.conn):
        _consume(studio, entry_id + f":supply:{asset_id}", "supply", sub)
    decide_asset(studio, project, asset_id, conf, decision="approved",
                 notes=f"owner-supplied in chat ({entry_id[:12]}); accepted as supplied, not a creative review")
    return {"accepted": asset_id}


# ============================================================================ status
def status(studio, project=None):
    opens = _open(studio, project)
    out = {"awaiting_owner": None, "chat_log": owner_chat.status(studio.root)}
    if opens:
        p = get(studio, opens[0]["uid"])
        msgs = owner_chat.entries_after(studio.root, p["created_at"])
        used = {r["entry_id"] for r in studio.conn.execute("SELECT entry_id FROM owner_chat_consumed")}
        last = next((m for m in reversed(msgs) if m["id"] not in used), None)
        out["awaiting_owner"] = {"presentation": p["uid"], "project": p["project"], "kind": p["kind"],
                                 "item": p["item_ref"], "presented_at": p["created_at"],
                                 "latest_owner_reply": {"id": last["id"], "text": last["text"][:300],
                                                        "classified": owner_chat.classify(last["text"])} if last else None}
    return out


__all__ = ["present_character_sheet", "present_segment", "present_video_model", "video_model_status", "approve", "request_changes", "accept_supplied_asset",
           "status", "get", "owner_reply"]
