"""Read-only service views for the future dashboard (section 14). They change nothing.

The Phase 11 dashboard will show these beside the Phase 9 owner report; footage approval stays a separate human act.
"""

import json

from . import budget as B
from . import data_policy, router, runner


def routing_policy(studio):
    return router.load_policy(studio.root)


def model_usage(studio, project=None):
    q = "SELECT provider, model, status, COUNT(*) AS n, COALESCE(SUM(actual_micro_usd),0)/1e6 AS actual_usd, " \
        "COALESCE(SUM(estimated_max_micro_usd),0)/1e6 AS est_max_usd FROM model_budget_transactions" + \
        (" WHERE project=?" if project else "") + " GROUP BY provider, model, status"
    return {"ledger": [dict(r) for r in studio.conn.execute(q, (project,) if project else ())],
            "budget": B.ReasoningBudget(studio).summary(project)}


def cost_notices(studio, limit=20):
    return [{**dict(r), "notice": json.loads(r["notice_json"])} for r in studio.conn.execute(
        "SELECT * FROM model_cost_notices ORDER BY id DESC LIMIT ?", (limit,))]


def evidence_review(studio, task_uid):
    t = runner.get_task(studio, task_uid)
    b = runner.load_bundle(studio, t)
    return {"task": t, "categories": b["categories"], "images": [{k: i[k] for k in ("id", "t", "category", "sha256")}
                                                                  for i in b["images"]],
            "items": [{k: i[k] for k in ("id", "label", "category", "sha256", "injection_flag")} for i in b["items"]],
            "results": [r for r in runner.results_for(studio, subject_ref=t["subject_ref"])
                        if r["task_uid"] == task_uid]}


def disagreements(studio, project):
    rows = studio.conn.execute("SELECT * FROM arbitration_records WHERE project=? ORDER BY id DESC", (project,))
    out = []
    for r in rows:
        rec = json.loads(r["record_json"])
        out.append({"uid": r["uid"], "subject": r["subject_ref"], "unresolved_major": r["unresolved_major"],
                    "single_source": [g for g in rec["groups"] if g["status"] == "single_source"],
                    "unresolved": [g for g in rec["groups"] if not g["resolved"]]})
    return out


def required_human_checks(studio, project, index):
    from ..inspection.qcbuild import build_report
    rep = build_report(studio, project, index)
    return [c for c in rep["checks"] if c["status"] in ("REQUIRES_HUMAN_INSPECTION", "UNVERIFIED")]


def combined_review(studio, project, index):
    """Version-bound combined view: Phase 9 QC + model reviews of the same footage version + data-sharing state."""
    seg = studio.segments.get(project, index)
    subject = f"footage:{project}:{index}:v{seg.current_version}"
    out = {"segment": {"state": seg.state, "version": seg.current_version},
           "model_results": [{k: r[k] for k in ("uid", "source", "provider", "model", "schema_valid", "response_status")}
                             for r in runner.results_for(studio, subject_ref=subject)],
           "data_sharing": data_policy.status(studio, project)}
    try:
        out["human_checks"] = required_human_checks(studio, project, index)
    except Exception as e:  # noqa: BLE001
        out["human_checks"] = f"not available: {e}"
    return out


def conversations(studio, project=None):
    from .conversations import list_conversations
    return list_conversations(studio, project)


def conversation(studio, uid):
    from .conversations import view
    return view(studio, uid)


def chatgpt_connection(studio):
    from . import chatgpt_plan as C
    return {"connection": C.ChatGPTPlanProvider(studio).available(studio), "sign_in": C.TokenStore(studio.root).status(),
            "models": C.discovered_models(studio.root), "capabilities": C.observed_capabilities(studio.root),
            "paused": C.paused(studio.root)}


__all__ = ["conversations", "conversation", "chatgpt_connection", "routing_policy", "model_usage", "cost_notices", "evidence_review", "disagreements", "required_human_checks",
           "combined_review"]
