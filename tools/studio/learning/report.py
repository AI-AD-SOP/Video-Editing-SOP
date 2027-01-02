"""Learning performance report. Every metric is computed from stored records; nothing is estimated.

A metric with no underlying data is reported as {"value": None, "reason": "..."}, never as 0 or 100%.
Reports from a non-production studio, or that include synthetic records, are labelled as test data.
"""

from collections import Counter


def _nodata(reason):
    return {"value": None, "reason": reason}


def _val(v, n=None):
    return {"value": v, "n": n} if n is not None else {"value": v}


def learning_report(store, include_synthetic=None) -> dict:
    c = store.conn
    include_synthetic = (not store.production) if include_synthetic is None else include_synthetic
    syn = "" if include_synthetic else " AND synthetic = 0"
    label = "PRODUCTION DATA" if store.production and not include_synthetic else "SYNTHETIC / TEST DATA"

    def count(table, where="1=1"):
        return c.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}{syn}").fetchone()[0]

    rep = {"data_label": label}
    fb_total = count("feedback")
    rep["feedback_total"] = _val(fb_total)
    rep["feedback_by_type"] = dict(c.execute(
        f"SELECT feedback_type, COUNT(*) FROM feedback WHERE 1=1{syn} GROUP BY feedback_type").fetchall())
    rep["feedback_uncertain"] = _val(count("feedback", "interpretation_status = 'uncertain'"))

    lessons_total = count("lessons")
    rep["lessons_total"] = _val(lessons_total)
    by_status = dict(c.execute(f"SELECT status, COUNT(*) FROM lessons WHERE 1=1{syn} GROUP BY status").fetchall())
    rep["lessons_by_status"] = by_status
    rep["lessons_by_scope"] = dict(c.execute(
        f"SELECT scope, COUNT(*) FROM lessons WHERE 1=1{syn} GROUP BY scope").fetchall())
    rep["lessons_validated_or_approved"] = _val(by_status.get("validated", 0) + by_status.get("approved", 0))
    rep["lessons_unverified"] = _val(by_status.get("proposed", 0) + by_status.get("under_evaluation", 0))
    rep["unresolved_conflicts"] = _val(len(store.conflicts()))

    defects = c.execute(f"SELECT category FROM defects WHERE status != 'duplicate'{syn}").fetchall()
    cat_counts = Counter(r[0] for r in defects)
    rep["defects_total"] = _val(len(defects))
    rep["recurring_defect_categories"] = {k: v for k, v in cat_counts.items() if v >= 2} if defects else \
        _nodata("no defects recorded")

    repairs = dict(c.execute(f"SELECT outcome, COUNT(*) FROM repairs WHERE verified = 1{syn} GROUP BY outcome").fetchall())
    rep["repairs_succeeded"] = _val(repairs.get("succeeded", 0)) if repairs else _nodata("no verified repairs")
    rep["repairs_failed_or_partial"] = _val(repairs.get("failed", 0) + repairs.get("partial", 0)) if repairs else \
        _nodata("no verified repairs")
    rep["repairs_unverified"] = _val(count("repairs", "verified = 0"))

    # production state (segments/approvals live in the Phase 2 tables)
    approved = c.execute(
        "SELECT s.id, s.project_id FROM segments s WHERE EXISTS (SELECT 1 FROM human_decisions d "
        "WHERE d.segment_id = s.id AND d.decision = 'approved')").fetchall()
    if approved:
        first = 0
        for seg in approved:
            d = c.execute("SELECT decision, version_no FROM human_decisions WHERE segment_id = ? ORDER BY id",
                          (seg["id"],)).fetchall()
            first_approval = next(x for x in d if x["decision"] == "approved")
            if first_approval["version_no"] == 1 and d[0]["decision"] == "approved":
                first += 1
        rep["first_attempt_approval_rate"] = _val(round(first / len(approved), 3), len(approved))
    else:
        rep["first_attempt_approval_rate"] = _nodata("no approved segments yet")
    attempts = c.execute("SELECT project, segment_index, COUNT(*) AS n FROM budget_transactions "
                         "WHERE status != 'cancelled' GROUP BY project, segment_index").fetchall()
    rep["average_generation_attempts_per_segment"] = (
        _val(round(sum(a["n"] for a in attempts) / len(attempts), 2), len(attempts)) if attempts
        else _nodata("no generation attempts recorded"))

    tasks = c.execute(f"SELECT uid FROM learning_tasks WHERE 1=1{syn}").fetchall()
    if tasks:
        per = [(c.execute("SELECT COUNT(*) FROM lesson_applications WHERE task_uid = ?", (t[0],)).fetchone()[0],
                c.execute("SELECT COUNT(*) FROM lesson_applications WHERE task_uid = ? AND decision='applied'",
                          (t[0],)).fetchone()[0]) for t in tasks]
        rep["lessons_retrieved_per_task"] = _val(round(sum(p[0] for p in per) / len(per), 2), len(per))
        rep["lessons_applied_per_task"] = _val(round(sum(p[1] for p in per) / len(per), 2), len(per))
    else:
        rep["lessons_retrieved_per_task"] = _nodata("no retrieval tasks recorded")
        rep["lessons_applied_per_task"] = _nodata("no retrieval tasks recorded")
    recurred = c.execute("SELECT lesson_uid, COUNT(*) FROM lesson_applications WHERE recurred = 'yes' "
                         "GROUP BY lesson_uid").fetchall()
    rep["recurring_despite_lessons"] = {r[0]: r[1] for r in recurred} if recurred else \
        _nodata("no recurrence observations recorded")
    rep["repeated_mistakes"] = rep["recurring_defect_categories"]

    costed = c.execute(f"SELECT SUM(cost_micro), COUNT(*) FROM defects WHERE cost_micro IS NOT NULL{syn}").fetchone()
    rep["defect_related_spend_credits"] = (_val(costed[0] / 1_000_000, costed[1]) if costed[1]
                                           else _nodata("no defect cost data available"))
    rep["successes_by_kind"] = dict(c.execute(
        f"SELECT kind, COUNT(*) FROM successes WHERE 1=1{syn} GROUP BY kind").fetchall())
    perf = count("performance_records")
    rep["advertising_performance_records"] = _val(perf) if perf else \
        _nodata("no authorized campaign data; creative approval is not commercial performance")
    rep["open_check_proposals"] = _val(count("check_proposals", "status = 'proposed'"))
    return rep


def format_report(rep: dict) -> str:
    lines = [f"Learning report [{rep['data_label']}]"]
    for k, v in rep.items():
        if k == "data_label":
            continue
        if isinstance(v, dict) and "value" in v:
            shown = v["value"] if v["value"] is not None else f"no data ({v['reason']})"
            n = f"  (n={v['n']})" if v.get("n") is not None else ""
            lines.append(f"  {k}: {shown}{n}")
        else:
            lines.append(f"  {k}: {v if v else '{}'}")
    return "\n".join(lines)
