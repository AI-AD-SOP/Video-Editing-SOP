"""The local worker's operations: thin calls into the EXISTING services (same guards as the CLI).

Inputs come from task payloads created by the dashboard API (validated there); paths are resolved inside the studio
and checked again here. No paid provider and no model inference is ever called from the worker.
"""

from pathlib import Path

from ..errors import StudioError


def _project_dir(studio, project):
    pdir = (Path(studio.root) / "projects" / project).resolve()
    if Path(studio.root).resolve() / "projects" not in pdir.parents or not pdir.is_dir():
        raise StudioError("BAD_PROJECT", f"unknown project {project}")
    return pdir


def run(studio, kind, project, payload):
    if kind == "inspect_segment":
        from ..inspection.engine import inspect_segment
        s = inspect_segment(studio, project, int(payload["segment"]))
        return {"inspection": s["run_uid"], "dialogue": s["dialogue"]["overall"], "defects": s["defects"],
                "frames": (s["frames"] or {}).get("coverage")}
    if kind == "run_qc":
        from ..inspection.qcbuild import run_qc
        r = run_qc(studio, project, int(payload["segment"]))
        return {"outcome": r["outcome"]["result"], "recorded": r["recorded"], "state": r.get("state"),
                "reasons": r["outcome"].get("reasons")}
    if kind == "inspect_transition":
        from ..inspection.transition import inspect_transition
        r = inspect_transition(studio, project, int(payload["segment"]))
        return {"preview": r["preview"], "findings": r["findings"]}
    if kind == "plan_repairs":
        from ..inspection.repair import plan_repairs
        plans = plan_repairs(studio, project, int(payload["segment"]), payload.get("defects") or None)
        return {"plans": [{"uid": p["uid"], "level": p["level"], "status": p["status"]} for p in plans]}
    if kind == "apply_local_repair":
        from ..inspection import loop, repair
        p = repair.get_plan(studio, payload["plan"])
        if p["project"] != project or p["level"] > 2:
            raise StudioError("NOT_EXECUTABLE", "only free local repairs (levels 1-2) run in the worker; paid repairs "
                              "go through the pipeline via the controller")
        r = loop.execute_plan(studio, project, p["segment_index"], p["uid"])
        return {"outcome": r["outcome"], "new_version": r["new_version"], "reasons": r["reasons"]}
    if kind == "render_plan":
        from ..planning import render_all
        return {"rendered": str(render_all(_project_dir(studio, project), studio.now_iso()))[:2000]}
    if kind == "compile_plan":
        from ..planning import UNVERIFIED_PROFILE, compile_all
        out = compile_all(_project_dir(studio, project), dict(UNVERIFIED_PROFILE))
        return {k: {"status": v["status"], "conflicts": v["conflicts"]} for k, v in out.items()}
    if kind == "validate_plan":
        from ..planning.state import readiness
        return readiness(studio, project)
    if kind == "analyze_reference":
        from ..inspection.reference import analyze_reference
        inbox = (Path(studio.root) / "knowledge" / "advertising" / "inbox").resolve()
        f = (inbox / payload["file"]).resolve()
        if inbox not in f.parents or not f.is_file():
            raise StudioError("BAD_PATH", "reference file must be in the research inbox")
        r = analyze_reference(studio, f, advertiser=payload["advertiser"], collection=payload.get("collection"))
        return {k: r[k] for k in ("ad_uid", "inspection_level", "duration", "cuts", "transcribed", "observations_added")}
    if kind == "assemble":
        from ..delivery.assemble import assemble
        a = assemble(studio, project, actor="worker")
        return {"assembly": a["uid"], "state": a["state"], "mode": a["render"]["mode"] if a.get("render") else None,
                "blocking": (a.get("qc") or {}).get("blocking")}
    if kind == "audio_analysis":
        from ..delivery import audio_post, load_profile
        an = audio_post.analyze(studio, project)
        return {"analysis": an, "proposal": audio_post.propose(an, profile=load_profile(studio.root))}
    raise StudioError("UNKNOWN_KIND", kind)


__all__ = ["run"]
