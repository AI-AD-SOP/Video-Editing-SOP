"""The mandatory entry point for generating footage.

generate_segment() always runs, in this order:
    0. pre-generation continuity gate (studio.continuity.gate; Phase 7): SOP, script, plan + asset approvals,
       preflight, claims, previous approvals, accepted previous ending, opening compatibility, transition contracts,
       planned continuity, lessons, current brief, references, provider capabilities. Cannot be skipped.
    1. approval gate   (previous segments validly approved? this segment allowed to generate?)
    2. budget guard    (all spending rules; credits reserved)
    3. state -> GENERATING / REPAIRING
    4. provider.submit (which re-verifies the reservation)
    5. record result   (cost reconciled, new version registered, or failure recorded)

A failure at any step leaves the segment locked (FAILED never counts as approved) and releases
or records the reserved credits.
"""

import math
from pathlib import Path

from . import sop
from .errors import BudgetBlocked, GenerationFailed, GenerationPending, StudioError
from .providers import GenerationProvider, GenerationRequest, ProviderFailure, ProviderPending, ProviderUncertain


def generate_segment(studio, provider: GenerationProvider, project: str, index: int, *, model: str,
                     params: dict, reason: str = "initial", purpose: str = "", owner_confirmation=None):
    """Generate one new version of a segment. Returns the new version number."""
    if not isinstance(provider, GenerationProvider):
        raise StudioError("BAD_PROVIDER", "provider must be a GenerationProvider")
    sop.verify_active(studio.root)                                         # 0. official SOP present & unchanged
    seg = studio.segments.assert_can_generate(project, index)            # 1. approval gate (read-only check)
    from .continuity.gate import assert_ready
    assert_ready(studio, project, index, provider=provider, params={**params, "model": model})  # 1b. continuity gate
    target_version = seg.current_version + 1
    request = GenerationRequest(project, index, target_version, model, dict(params))
    estimate = provider.estimate_cost(request)

    notice = cost_notice(studio, provider, request, estimate, reason=reason, purpose=purpose)   # OD-011: inform
    try:
        reservation = studio.budget.reserve(                              # 2. budget (standing limits)
            project=project, segment_index=index, target_version=target_version, provider=provider.name,
            model=model, params=request.params, estimated_cost=estimate, reason=reason, purpose=purpose,
            owner_confirmation=owner_confirmation,
        )
    except BudgetBlocked as e:
        record_notice(studio, notice, None, f"blocked:{e.code}")
        raise
    record_notice(studio, notice, reservation.id, "proceeding")
    try:
        studio.segments.begin_generation(project, index)                  # 3. gate re-checked atomically
    except Exception:
        studio.budget.cancel(reservation.id)
        raise

    output_path = studio.segments.footage_path(project, index, target_version)
    try:
        result = provider.submit(studio, reservation, request, output_path)  # 4. send
    except ProviderUncertain as e:                                         # 4a. may exist: hold everything
        raise GenerationPending("SUBMISSION_UNCERTAIN", f"Segment {index}: the provider may or may not have accepted "
                                f"the request ({e}). Credits stay reserved; NOTHING is resubmitted. The owner checks "
                                f"the provider log and runs `studio provider reconcile {e.task_uid}`.") from e
    except ProviderPending as e:                                           # 4b. submitted, not finished
        raise GenerationPending("GENERATION_PENDING", f"Segment {index}: submitted and still in progress ({e}). Resume "
                                f"with `studio provider resume {e.task_uid}`.") from e
    except BudgetBlocked:
        try:
            studio.budget.cancel(reservation.id)      # never sent -> release credits
        except BudgetBlocked:
            studio.budget.mark_failed(reservation.id, error="blocked after submission")
        studio.segments.mark_generation_failed(project, index, "budget verification failed before sending")
        raise
    except Exception as e:                                                 # 5a. failure
        actual = getattr(e, "actual_cost", None) if isinstance(e, ProviderFailure) else None
        studio.budget.mark_failed(reservation.id, actual_cost=actual, error=str(e))
        studio.segments.mark_generation_failed(project, index, str(e))
        raise GenerationFailed("GENERATION_FAILED", f"Segment {index} generation failed: {e}") from e

    studio.budget.mark_completed(reservation.id, actual_cost=result.actual_cost)   # 5b. success
    version = studio.segments.register_generated_version(project, index, result.file_path, reservation.id)
    provider.on_registered(project, index, version, result)
    return version


def resume_generation(studio, provider: GenerationProvider, project: str, index: int):
    """Continue a submitted generation after an interruption (status polling + download), then finish the normal
    pipeline steps. Never submits anything new. Returns the new version number, or raises GenerationPending."""
    from .revana import tasks as T
    seg = studio.segments.get(project, index)
    if seg.state not in ("GENERATING", "REPAIRING"):
        raise StudioError("NOTHING_TO_RESUME", f"segment {index} is {seg.state}")
    tx = studio.conn.execute("SELECT * FROM budget_transactions WHERE project=? AND segment_index=? AND status="
                             "'submitted' ORDER BY id DESC LIMIT 1", (project, index)).fetchone()
    if tx is None:
        raise StudioError("NO_SUBMITTED_TRANSACTION", f"segment {index} has no submitted request to resume")
    task = T.for_transaction(studio, tx["id"])
    if task is None:
        raise StudioError("NO_TASK_RECORD", f"transaction {tx['id']} has no provider task record")
    if task["state"] == "uncertain":
        raise GenerationPending("SUBMISSION_UNCERTAIN", f"{task['uid']} is uncertain; the owner reconciles it first")
    # a repair's download is only the replaced piece: it is spliced into its source version, never registered as the
    # whole scene (Reunion SEG17 RP-000527: a 6 s edit that outlasted the wait became "version 2" of a 29 s scene)
    rp = None
    if tx["reason"] == "repair" and (tx["purpose"] or "").startswith("repair RP-"):
        from .inspection import repair as R
        rp = R.get_plan(studio, tx["purpose"].split()[1])
    output_path = studio.segments.footage_path(project, index, seg.current_version + 1)
    if rp:
        output_path = (studio.root / "projects" / project / "derived" / "repairs" / rp["uid"]
                       / f"replacement-v{seg.current_version + 1}.mp4")
    try:
        result = provider.resume(task["uid"], output_path)
    except ProviderPending as e:
        raise GenerationPending("GENERATION_PENDING", f"{task['uid']} still in progress ({e})") from e
    except ProviderFailure as e:
        studio.budget.mark_failed(tx["id"], actual_cost=e.actual_cost, error=str(e))
        studio.segments.mark_generation_failed(project, index, str(e))
        raise GenerationFailed("GENERATION_FAILED", f"Segment {index} generation failed: {e}") from e
    studio.budget.mark_completed(tx["id"], actual_cost=result.actual_cost)
    if rp:
        from .inspection import loop, repair as R
        src, a, b, fps, edit_s = _repair_source(studio, project, index, rp)
        version, edit_uid = _splice_repair(studio, project, index, rp["uid"], src, a, b, fps, result.file_path,
                                           seg.current_version + 1, tx["id"], edit_seconds=edit_s)
        provider.on_registered(project, index, version, result)
        R.set_status(studio, rp["uid"], "applied", result_version_no=version)
        loop.verify_repair(studio, project, index, rp["uid"], version, kind="generation", edit_uid=edit_uid,
                           transaction_id=tx["id"])
        return version
    version = studio.segments.register_generated_version(project, index, result.file_path, tx["id"])
    provider.on_registered(project, index, version, result)
    return version


def generate_reference_asset(studio, provider: GenerationProvider, project: str, asset_id: str, *, model: str,
                             params: dict, purpose: str = "character reference", owner_confirmation=None):
    """Generate a NEW (unapproved) reference asset, e.g. a character sheet. Gate profile `reference_asset` (SOP,
    project records, locked script) + the unchanged budget guard. The result is registered as `pending`: it must be
    approved by the owner (studio asset approve) before any segment can use it. No circular dependency: nothing has
    to be approved before the FIRST sheet is generated."""
    if not isinstance(provider, GenerationProvider):
        raise StudioError("BAD_PROVIDER", "provider must be a GenerationProvider")
    sop.verify_active(studio.root)
    from .continuity.gate import assert_ready
    assert_ready(studio, project, 0, provider=provider, params=params, profile="reference_asset")
    from pathlib import Path
    import json
    pdir = Path(studio.root) / "projects" / project
    man = json.loads((pdir / "assets" / "manifest.json").read_text(encoding="utf-8"))
    version = 1 + max([int(a.get("version") or 0) for a in man["assets"] if a["asset_id"].startswith(asset_id)] or [0])
    request = GenerationRequest(project, 0, version, model, {**params, "asset_id": asset_id, "category": "character_asset"})
    estimate = provider.estimate_cost(request)
    notice = cost_notice(studio, provider, request, estimate, reason="initial", purpose=purpose)
    try:
        reservation = studio.budget.reserve(project=project, segment_index=0, target_version=version,
                                            provider=provider.name, model=model, params=request.params,
                                            estimated_cost=estimate, reason="initial", purpose=purpose,
                                            owner_confirmation=owner_confirmation)
    except BudgetBlocked as e:
        record_notice(studio, notice, None, f"blocked:{e.code}")
        raise
    record_notice(studio, notice, reservation.id, "proceeding")
    out = pdir / "assets" / "generated" / asset_id / f"v{version}.png"
    if out.exists():
        studio.budget.cancel(reservation.id)
        raise StudioError("OUTPUT_EXISTS", f"{out} already exists; generated assets are never overwritten")
    try:
        result = provider.submit(studio, reservation, request, out)
    except ProviderPending as e:
        raise GenerationPending("GENERATION_PENDING", f"asset {asset_id}: {e}") from e
    except ProviderFailure as e:
        studio.budget.mark_failed(reservation.id, actual_cost=e.actual_cost, error=str(e))
        raise GenerationFailed("GENERATION_FAILED", f"asset {asset_id}: {e}") from e
    studio.budget.mark_completed(reservation.id, actual_cost=result.actual_cost)
    return _register_reference_asset(studio, provider, project, asset_id, version, params, purpose, result)


def resume_reference_asset(studio, provider: GenerationProvider, uid: str, *, params: dict,
                           purpose: str = "character reference"):
    """Finish a generate_reference_asset task that outlasted the wait: poll + download (never a new submission), close
    its held reservation and register the image as `pending`. params/purpose: the same values as the original call."""
    from .revana import tasks as T
    t = T.get(studio, uid)
    if t["category"] != "character_asset":
        raise StudioError("NOT_AN_IMAGE_TASK", f"{uid} is {t['category']}")
    project, asset_id, version = t["project"], t["asset_id"], t["target_version"]
    out = studio.root / "projects" / project / "assets" / "generated" / asset_id / f"v{version}.png"
    if out.exists():
        raise StudioError("OUTPUT_EXISTS", f"{out} already exists; generated assets are never overwritten")
    result = resume_music(studio, provider, uid, out)
    return _register_reference_asset(studio, provider, project, asset_id, version, params, purpose, result)


def _register_reference_asset(studio, provider, project, asset_id, version, params, purpose, result):
    from pathlib import Path
    import json
    from .validation import file_sha256
    pdir = Path(studio.root) / "projects" / project
    new_id = f"{asset_id}_V{version}"
    # re-read: another image may have been registered while this one was being made
    man = json.loads((pdir / "assets" / "manifest.json").read_text(encoding="utf-8"))
    man["assets"].append({"asset_id": new_id, "type": params.get("asset_type", "character_sheet"),
                          "path": str(Path(result.file_path).relative_to(pdir)).replace("\\", "/"),
                          "sha256": file_sha256(Path(result.file_path)), "version": version, "source": f"generated:{provider.name}",
                          "permission_to_use": "unknown", "approval_status": "pending", "purpose": purpose,
                          # the manifest schema holds ONE parent id (str); the first input image is the parent
                          "derived_from": (params.get("input_asset_ids") or [None])[0], "role": None})
    (pdir / "assets" / "manifest.json").write_text(json.dumps(man, indent=2, ensure_ascii=False), encoding="utf-8")
    return new_id


def generate_music(studio, provider: GenerationProvider, project: str, name: str, *, model: str, params: dict,
                   purpose: str = "background music", owner_confirmation=None, subdir: str = "music", ext: str = "mp3"):
    """Generate instrumental background music (or, with subdir="speech" and RevanaSpeechProvider, a speech sample) for a finished ad (owner request 2026-12-01). Gate profile
    `reference_asset` (SOP, project records, locked script) + the unchanged budget guard and cost notice. Files go to
    projects/<p>/outputs/music/revana/<name>-v<N>-<k>.mp3 (one per variation) and are never overwritten. Returns the
    list of downloaded files. Music never touches footage or dialogue; mixing is a separate local step."""
    if not isinstance(provider, GenerationProvider):
        raise StudioError("BAD_PROVIDER", "provider must be a GenerationProvider")
    sop.verify_active(studio.root)
    from .continuity.gate import assert_ready
    assert_ready(studio, project, 0, provider=provider, params=params, profile="reference_asset")
    out_dir = Path(studio.root) / "projects" / project / "outputs" / subdir / "revana"
    version = 1 + len({p.name.rsplit("-", 1)[0] for p in out_dir.glob(f"{name}-v*-*.{ext}")}) if out_dir.is_dir() else 1
    request = GenerationRequest(project, 0, version, model, {**params, "category": "music"})
    estimate = provider.estimate_cost(request)
    notice = cost_notice(studio, provider, request, estimate, reason="initial", purpose=purpose)
    try:
        reservation = studio.budget.reserve(project=project, segment_index=0, target_version=version,
                                            provider=provider.name, model=model, params=request.params,
                                            estimated_cost=estimate, reason="initial", purpose=purpose,
                                            owner_confirmation=owner_confirmation)
    except BudgetBlocked as e:
        record_notice(studio, notice, None, f"blocked:{e.code}")
        raise
    record_notice(studio, notice, reservation.id, "proceeding")
    out = out_dir / f"{name}-v{version}.{ext}"
    if any(out_dir.glob(f"{name}-v{version}-*.{ext}")):
        studio.budget.cancel(reservation.id)
        raise StudioError("OUTPUT_EXISTS", f"{out} already exists; generated music is never overwritten")
    try:
        result = provider.submit(studio, reservation, request, out)
    except ProviderPending as e:
        raise GenerationPending("GENERATION_PENDING", f"music {name}: {e}") from e
    except ProviderFailure as e:
        studio.budget.mark_failed(reservation.id, actual_cost=e.actual_cost, error=str(e))
        raise GenerationFailed("GENERATION_FAILED", f"music {name}: {e}") from e
    studio.budget.mark_completed(reservation.id, actual_cost=result.actual_cost)
    return sorted(out_dir.glob(f"{name}-v{version}-*.{ext}"))


def resume_music(studio, provider: GenerationProvider, uid: str, output_path):
    """Finish a generate_music task that was still running when the wait ran out (state timed_out/succeeded): download
    it (never a new submission) and close its held budget reservation with the provider's actual credits."""
    from .revana import tasks as T
    t = T.get(studio, uid)
    try:
        result = provider.resume(uid, output_path)
    except ProviderPending as e:
        raise GenerationPending("GENERATION_PENDING", f"{uid}: {e}") from e
    except ProviderFailure as e:
        studio.budget.mark_failed(t["transaction_id"], actual_cost=e.actual_cost, error=str(e))
        raise GenerationFailed("GENERATION_FAILED", f"{uid}: {e}") from e
    studio.budget.mark_completed(t["transaction_id"], actual_cost=result.actual_cost)
    return result


def separate_audio(studio, provider: GenerationProvider, project: str, name: str, *, model: str, params: dict,
                   purpose: str = "audio separation", owner_confirmation=None):
    """Split a registered audio asset (params['input_asset_id']) into stems (owner request 2026-12-02: drop the
    background music outside the bar). Same gate profile, budget guard and cost notice as generate_music. Stems go to
    projects/<p>/outputs/audio-separation/revana/<name>-v<N>-<layer>.<ext> and are never overwritten. Returns the files."""
    if not isinstance(provider, GenerationProvider):
        raise StudioError("BAD_PROVIDER", "provider must be a GenerationProvider")
    sop.verify_active(studio.root)
    from .continuity.gate import assert_ready
    assert_ready(studio, project, 0, provider=provider, params=params, profile="reference_asset")
    out_dir = Path(studio.root) / "projects" / project / "outputs" / "audio-separation" / "revana"
    version = 1
    while out_dir.is_dir() and any(out_dir.glob(f"{name}-v{version}-*")):
        version += 1
    request = GenerationRequest(project, 0, version, model, {**params, "category": "audio_separation"})
    estimate = provider.estimate_cost(request)
    notice = cost_notice(studio, provider, request, estimate, reason="initial", purpose=purpose)
    try:
        reservation = studio.budget.reserve(project=project, segment_index=0, target_version=version,
                                            provider=provider.name, model=model, params=request.params,
                                            estimated_cost=estimate, reason="initial", purpose=purpose,
                                            owner_confirmation=owner_confirmation)
    except BudgetBlocked as e:
        record_notice(studio, notice, None, f"blocked:{e.code}")
        raise
    record_notice(studio, notice, reservation.id, "proceeding")
    try:
        result = provider.submit(studio, reservation, request, out_dir / f"{name}-v{version}.wav")
    except ProviderPending as e:
        raise GenerationPending("GENERATION_PENDING", f"separation {name}: {e}") from e
    except ProviderFailure as e:
        studio.budget.mark_failed(reservation.id, actual_cost=e.actual_cost, error=str(e))
        raise GenerationFailed("GENERATION_FAILED", f"separation {name}: {e}") from e
    studio.budget.mark_completed(reservation.id, actual_cost=result.actual_cost)
    return sorted(p for p in out_dir.glob(f"{name}-v{version}-*") if p.suffix != ".corrupt")


def upscale_video(studio, provider: GenerationProvider, project: str, name: str, *, model: str, params: dict,
                  purpose: str = "video upscale", owner_confirmation=None):
    """Upscale one finished clip inside the project (params['input_path'], params['resolution'] e.g. '1080P'); owner
    request 2026-12-21. Same gate profile, budget guard and cost notice as separate_audio. Output goes to
    projects/<p>/outputs/upscaled/revana/<name>-v<N>.mp4 and is never overwritten. Returns the file."""
    if not isinstance(provider, GenerationProvider):
        raise StudioError("BAD_PROVIDER", "provider must be a GenerationProvider")
    sop.verify_active(studio.root)
    from .continuity.gate import assert_ready
    assert_ready(studio, project, 0, provider=provider, params=params, profile="reference_asset")
    out_dir = Path(studio.root) / "projects" / project / "outputs" / "upscaled" / "revana"
    version = 1
    while (out_dir / f"{name}-v{version}.mp4").exists():
        version += 1
    request = GenerationRequest(project, 0, version, model, {**params, "category": "video_upscale"})
    estimate = provider.estimate_cost(request)
    notice = cost_notice(studio, provider, request, estimate, reason="initial", purpose=purpose)
    try:
        reservation = studio.budget.reserve(project=project, segment_index=0, target_version=version,
                                            provider=provider.name, model=model, params=request.params,
                                            estimated_cost=estimate, reason="initial", purpose=purpose,
                                            owner_confirmation=owner_confirmation)
    except BudgetBlocked as e:
        record_notice(studio, notice, None, f"blocked:{e.code}")
        raise
    record_notice(studio, notice, reservation.id, "proceeding")
    try:
        result = provider.submit(studio, reservation, request, out_dir / f"{name}-v{version}.mp4")
    except ProviderPending as e:
        raise GenerationPending("GENERATION_PENDING", f"upscale {name}: {e}") from e
    except ProviderFailure as e:
        studio.budget.mark_failed(reservation.id, actual_cost=e.actual_cost, error=str(e))
        raise GenerationFailed("GENERATION_FAILED", f"upscale {name}: {e}") from e
    studio.budget.mark_completed(reservation.id, actual_cost=result.actual_cost)
    return result.file_path


def cost_notice(studio, provider, request, estimate, *, reason, purpose):
    """OD-011: an INFORMATIONAL notice before every paid request (what, why, model, duration, resolution, estimated
    credits and dollars, initial or repair, current project spending). It is printed and stored, then the pipeline
    proceeds automatically if every requirement passes. It is not an approval checkpoint."""
    d = provider.describe(request) if hasattr(provider, "describe") else {}
    spent = studio.budget.committed_micro("project = ?", (request.project,)) / 1_000_000
    n = {"what": d.get("what") or (f"segment {request.segment_index}" if request.segment_index else
                                   f"reference asset {request.params.get('asset_id')}"),
         "why": purpose or reason, "project": request.project, "provider": provider.name, "model": request.model,
         "duration_seconds": d.get("duration"), "resolution": d.get("resolution"), "aspect_ratio": d.get("aspect_ratio"),
         "mode": d.get("mode"), "references": d.get("references"), "estimated_credits": estimate,
         "estimated_usd": d.get("usd"), "kind": "repair" if reason in ("repair", "auto_retry") else "initial generation",
         "project_spent_credits": spent}
    n["text"] = (f"Generating {n['what']} of {n['project']} using {n['model']}"
                 + (f" at {n['resolution']}" if n['resolution'] else "")
                 + (f" {n['aspect_ratio']}" if n['aspect_ratio'] else "")
                 + (f". Duration: {n['duration_seconds']} s" if n['duration_seconds'] else "")
                 + f". {n['kind'].capitalize()}. Estimated cost: {estimate} credits"
                 + (f" (about ${n['estimated_usd']})" if n['estimated_usd'] is not None else "")
                 + (f". {n['references']}" if n['references'] else "")
                 + f". Project spending so far: {spent:g} credits. Reason: {n['why']}.")
    notify = getattr(studio, "notify", None) or print
    notify(f"[cost notice] {n['text']}")
    return n


def record_notice(studio, notice, transaction_id, outcome):
    import json
    from . import db
    with db.transaction(studio.conn):
        studio.conn.execute("INSERT INTO spending_notices(project, segment_index, transaction_id, notice_json, outcome, "
                            "created_at) VALUES (?,?,?,?,?,?)",
                            (notice["project"], None, transaction_id, json.dumps(notice, default=str), outcome,
                             studio.now_iso()))


def _splice_repair(studio, project, index, plan_uid, src, a, b, fps, raw, target_version, tx_id, *, edit_seconds=None):
    """The local end of a paid repair: splice the downloaded replacement `raw` over [a, b] of `src` and register the
    result as a new version. Shared by generate_repair, a resumed repair and a reused paid replacement."""
    from .inspection import repair, replace
    out = studio.segments.footage_path(project, index, target_version)
    d = Path(studio.root) / "projects" / project / "derived" / "repairs" / plan_uid
    try:
        rfile = raw
        if edit_seconds:
            # Revana's edit output is time-compressed (89 frames for 96): restore the reference's timing before splicing
            rfile = replace.match_duration(raw, d / f"replacement-v{target_version}-timed.mp4", seconds=edit_seconds,
                                           fps=fps)
        # edit mode may re-voice on purpose, so only a plain picture-only repair forces the take's own sound
        keep = bool(repair.get_plan(studio, plan_uid)["plan"].get("picture_only")) and not edit_seconds
        out, report, args = replace.splice(src, rfile, out, start=a, end=b, replacement_in=0.0, keep_sound=keep)
    except Exception as e:
        studio.segments.mark_generation_failed(project, index, f"local splice failed: {e}")
        raise GenerationFailed("SPLICE_FAILED", f"the replacement was generated (credits spent) but could not be "
                               f"spliced: {e}. The replacement is kept at {raw}.") from e
    edit_uid = replace.record_edit(studio, project=project, segment_index=index, operation="splice", source=src,
                                   inputs=[rfile], output=out, args=args, report=report)
    return studio.segments.register_generated_version(project, index, out, tx_id), edit_uid


def _repair_source(studio, project, index, plan):
    """(source file, a, b, fps, edit seconds or None) of a repair plan, from its recorded source version."""
    from .inspection import media as imedia
    seg = studio.segments.get(project, index)
    src = studio.segments.abs_path(studio.segments.version(seg, plan["source_version_no"])["file_path"])
    if imedia.sha256(src) != plan["source_sha256"]:
        raise StudioError("SOURCE_CHANGED", "the footage changed since the plan was made")
    a, b = plan["plan"]["footage_replaced"]
    d = Path(studio.root) / "projects" / project / "derived" / "repairs" / plan["uid"]
    edit = (d / f"edit-clip-{a:.3f}-{b:.3f}.mp4").exists()      # edit mode: the reference was padded to 4 s
    return src, a, b, imedia.probe(src)["video"]["fps"] or 24.0, (round(max(4.0, b - a), 3) if edit else None)


def generate_repair(studio, provider: GenerationProvider, project: str, index: int, plan_uid: str, *, model: str,
                    params: dict, purpose: str = ""):
    """Phase 9 targeted regeneration (repair levels 4-5): the SAME gates as generate_segment (SOP, approval gate,
    continuity gate, OD-011 cost notice, budget guard with reason 'repair'), then a precise local splice of the
    replacement into a NEW version. Approved footage and the source version are never modified.
    Returns (version_no, media_edit_uid)."""
    from .inspection import media as imedia
    from .inspection import repair as R
    from .inspection import replace
    if not isinstance(provider, GenerationProvider):
        raise StudioError("BAD_PROVIDER", "provider must be a GenerationProvider")
    sop.verify_active(studio.root)
    plan = R.get_plan(studio, plan_uid)
    if plan["status"] != "proposed" or plan["level"] not in (4, 5):
        raise StudioError("REPAIR_NOT_EXECUTABLE", f"plan {plan_uid} is {plan['status']} (level {plan['level']}); only a "
                          "proposed level-4/5 plan for confirmed defects can be generated")
    if plan["project"] != project or plan["segment_index"] != index:
        raise StudioError("WRONG_PLAN", "the plan belongs to another segment")
    seg = studio.segments.assert_can_generate(project, index)                     # approval gate
    if seg.current_version != plan["source_version_no"]:
        raise StudioError("STALE_PLAN", "the segment has a newer version than the one this plan repairs")
    ver = studio.segments.version(seg, seg.current_version)
    src = studio.segments.abs_path(ver["file_path"])
    if imedia.sha256(src) != ver["content_hash"] or ver["content_hash"] != plan["source_sha256"]:
        raise StudioError("SOURCE_CHANGED", "the footage changed since the plan was made")
    body = plan["plan"]
    a, b = body["footage_replaced"]
    info = imedia.probe(src)
    fps = info["video"]["fps"] or 24.0
    if params.get("reuse_paid_version"):
        # nothing is sent or charged: an earlier, completed repair of the SAME interval of the SAME footage was
        # downloaded but registered unspliced as its own version (the resume path before this fix); splice that piece
        rv = studio.segments.version(seg, int(params["reuse_paid_version"]))
        tx = studio.conn.execute("SELECT * FROM budget_transactions WHERE id=?", (rv["transaction_id"],)).fetchone()
        paid = tx is not None and tx["status"] == "completed" and tx["reason"] == "repair" \
            and (tx["purpose"] or "").startswith("repair RP-")
        old = R.get_plan(studio, tx["purpose"].split()[1]) if paid else None
        if not old or old["source_sha256"] != plan["source_sha256"] or list(old["plan"]["footage_replaced"]) != [a, b]:
            raise StudioError("NOT_REUSABLE", "that version is not a paid replacement for this exact interval of this "
                              "exact footage")
        edit_s = _repair_source(studio, project, index, old)[4]
        studio.segments.begin_generation(project, index)
        return _splice_repair(studio, project, index, plan_uid, src, a, b, fps,
                              studio.segments.abs_path(rv["file_path"]), seg.current_version + 1, None, edit_seconds=edit_s)
    frames = R.boundary_frames(studio, project, plan_uid, src, a, b, fps)
    if body["continuity"].get("start_time_jump"):
        frames.pop("start_frame", None)   # across a time jump nothing before the cut is attached (Robert SEG25)
    scope = {"plan_uid": plan_uid, "interval": [a, b], "generate_seconds": body["provider"]["generate_seconds"],
             "shot_ids": body["shots"], "picture_only": bool(body.get("picture_only")), "line_ids": [x["line_id"] for x in body["exact_dialogue"]],
             "start_state": body["continuity"]["start_state"], "end_state": body["continuity"]["end_state"],
             "start_on_cut": bool(body["continuity"].get("start_on_cut")),
             "start_time_jump": bool(body["continuity"].get("start_time_jump")),
             "end_on_cut": bool(body["continuity"].get("end_on_cut")), **frames}
    if params.get("no_edge_frames"):
        scope = R.without_edge_frames(scope)
    # optional frames from the KEPT parts of this same take, attached as references for the place (e.g. the frontage a
    # repaired wide shot must match); never from inside the replaced interval
    ctx = []
    for t in params.get("context_times") or []:
        t = float(t)
        if a - 1e-3 <= t <= b + 1e-3:
            raise StudioError("BAD_CONTEXT_FRAME", f"context frame {t}s lies inside the replaced interval {a}-{b}s")
        from .inspection.replace import _frame_png
        d = Path(studio.root) / "projects" / project / "derived" / "repairs" / plan_uid
        d.mkdir(parents=True, exist_ok=True)
        pth = d / f"context-{t:.2f}.png"
        if not pth.exists():
            _frame_png(src, int(round(t * fps)), pth)
        ctx.append(str(pth.relative_to(Path(studio.root) / "projects" / project)).replace("\\", "/"))
    if ctx:
        scope["context_frames"] = ctx
    # edit mode (owner FB-000098): the defective shot itself, padded to 4 s inside the take, is the reference video
    edit_in = 0.0
    if (params.get("edit_instruction") or "").strip():
        from .inspection.media import probe as _probe, ffmpeg as _ff
        # the reference holds ONLY the defective shot: padding with the neighbours made Revana edit the wrong shot (Reunion
        # SEG01 RP-000417 put the kids under the hoop); a shot under 4 s plays forward, backward, forward... to 4 s
        need = max(4.0, b - a)
        ea, eb = a, b
        d = Path(studio.root) / "projects" / project / "derived" / "repairs" / plan_uid
        d.mkdir(parents=True, exist_ok=True)
        clip = d / f"edit-clip-{ea:.3f}-{eb:.3f}.mp4"
        if not clip.exists():
            k = math.ceil(need / (b - a) - 1e-9)
            fc = (f"[0:v]split={k}" + "".join(f"[s{i}]" for i in range(k)) + ";"
                  + "".join(f"[s{i}]{'reverse' if i % 2 else 'null'}[p{i}];" for i in range(k))
                  + "".join(f"[p{i}]" for i in range(k)) + f"concat=n={k}:v=1[v]")
            _ff("-v", "error", "-ss", f"{ea:.3f}", "-t", f"{eb - ea:.3f}", "-i", str(src), "-filter_complex", fc,
                "-map", "[v]", "-t", f"{need:.3f}", "-an", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p",
                "-r", str(int(round(fps))), str(clip))
        scope.update(edit_clip=str(clip.relative_to(Path(studio.root) / "projects" / project)).replace("\\", "/"),
                     edit_clip_interval=[round(ea, 3), round(eb, 3)], edit_clip_seconds=round(need, 3),
                     edit_instruction=params["edit_instruction"].strip())
        # an edit may also re-voice (owner 2026-12-20, treelot SEG19 voice-over): Seedance returns new sound, guided
        # by an optional voice-reference clip (project-relative path); the caller decides which track to keep
        if params.get("edit_with_audio"):
            scope["edit_generate_audio"] = True
            if params.get("edit_reference_audio"):
                scope["edit_reference_audio"] = str(params["edit_reference_audio"]).replace("\\", "/")
    params = {**{k: v for k, v in params.items()
                 if k not in ("context_times", "no_edge_frames", "edit_instruction", "edit_with_audio", "edit_reference_audio")},
              "category": "partial_repair" if plan["level"] == 5 else "shot_repair", "repair_scope": scope}
    from .continuity.gate import assert_ready
    assert_ready(studio, project, index, provider=provider, params={**params, "model": model})   # continuity gate
    target_version = seg.current_version + 1
    request = GenerationRequest(project, index, target_version, model, dict(params))
    estimate = provider.estimate_cost(request)
    notice = cost_notice(studio, provider, request, estimate, reason="repair",
                         purpose=purpose or f"targeted repair {plan_uid} of {a:.2f}-{b:.2f}s")
    try:
        reservation = studio.budget.reserve(
            project=project, segment_index=index, target_version=target_version, provider=provider.name, model=model,
            params=request.params, estimated_cost=estimate, reason="repair", purpose=purpose or f"repair {plan_uid}")
    except BudgetBlocked as e:
        record_notice(studio, notice, None, f"blocked:{e.code}")
        raise
    record_notice(studio, notice, reservation.id, "proceeding")
    try:
        studio.segments.begin_generation(project, index)
    except Exception:
        studio.budget.cancel(reservation.id)
        raise
    repl = studio.root / "projects" / project / "derived" / "repairs" / plan_uid / f"replacement-v{target_version}.mp4"
    try:
        result = provider.submit(studio, reservation, request, repl)
    except ProviderUncertain as e:
        raise GenerationPending("SUBMISSION_UNCERTAIN", f"repair {plan_uid}: the provider may have accepted the request "
                                f"({e}); nothing is resubmitted; the owner reconciles it.") from e
    except ProviderPending as e:
        raise GenerationPending("GENERATION_PENDING", f"repair {plan_uid} still running ({e}).") from e
    except BudgetBlocked:
        studio.budget.cancel(reservation.id)
        studio.segments.mark_generation_failed(project, index, "budget verification failed before sending")
        raise
    except Exception as e:
        actual = getattr(e, "actual_cost", None) if isinstance(e, ProviderFailure) else None
        studio.budget.mark_failed(reservation.id, actual_cost=actual, error=str(e))
        studio.segments.mark_generation_failed(project, index, str(e))
        raise GenerationFailed("GENERATION_FAILED", f"repair {plan_uid} failed: {e}") from e
    studio.budget.mark_completed(reservation.id, actual_cost=result.actual_cost)
    version, edit_uid = _splice_repair(studio, project, index, plan_uid, src, a, b, fps, result.file_path, target_version,
                                       reservation.id, edit_seconds=scope.get("edit_clip_seconds"))
    provider.on_registered(project, index, version, result)
    return version, edit_uid
