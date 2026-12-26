"""Summary, knowledge gaps and the Everwell creative playbook — all generated from the database.

The playbook (knowledge/everwell/creative-playbook.md) is a VIEW of creative_principles; edit principles, not the file.
"""

import json
from collections import Counter

from .store import PLAYBOOK_AREAS

AREA_TITLES = {a: a.replace("_", " ").capitalize() for a in PLAYBOOK_AREAS}
AREA_TITLES.update(ai_generation_feasibility="AI-generation feasibility", advertisement_endings="Professional endings",
                   compliance_boundaries="Compliance boundaries (constraints, not creative licence)")


def summary(store) -> dict:
    syn = "" if not store.production else " WHERE synthetic = 0"
    c = store.conn

    def grp(table, col):
        return dict(c.execute(f"SELECT {col}, COUNT(*) FROM {table}{syn} GROUP BY {col}").fetchall())

    return {
        "sources": grp("research_sources", "access_status"),
        "source_types": grp("research_sources", "source_type"),
        "ads": grp("ad_records", "inspection_level"),
        "findings_by_evidence": grp("research_findings", "evidence_type"),
        "findings_by_status": grp("research_findings", "status"),
        "principles_by_area": grp("creative_principles", "playbook_area"),
        "principles_by_confidence": grp("creative_principles", "confidence"),
        "flagged_instruction_text": c.execute(
            f"SELECT COUNT(*) FROM research_findings WHERE suspicious_instructions = 1"
            f"{' AND synthetic = 0' if store.production else ''}").fetchone()[0],
    }


def gaps(store) -> list:
    c = store.conn
    syn = " AND synthetic = 0" if store.production else ""
    out = []
    areas = Counter(r[0] for r in c.execute(
        f"SELECT playbook_area FROM creative_principles WHERE status='active'{syn}"))
    for a in PLAYBOOK_AREAS:
        if areas[a] == 0:
            out.append(f"playbook area '{a}' has no active principles")
    low = c.execute(f"SELECT uid FROM creative_principles WHERE confidence='low' AND status='active'{syn}").fetchall()
    if low:
        out.append(f"{len(low)} principles are low confidence (hypotheses to test): {', '.join(r[0] for r in low)}")
    blocked = c.execute(f"SELECT title, access_status FROM research_sources WHERE access_status IN "
                        f"('login_required','blocked','not_accessed','search_snippet_only'){syn}").fetchall()
    for t, s in blocked:
        out.append(f"source not fully accessible ({s}): {t}")
    direct = c.execute(f"SELECT COUNT(*) FROM ad_records WHERE inspection_level IN "
                       f"('full_frame_inspection','sampled_frames'){syn}").fetchone()[0]
    if direct == 0:
        out.append("no advertisement has been inspected frame-by-frame (needs video/frame access tooling)")
    if c.execute(f"SELECT COUNT(*) FROM performance_records WHERE 1=1{syn}").fetchone()[0] == 0:
        out.append("no proprietary Everwell campaign data (retention, CTR, CVR, CPA, ROAS) has been imported")
    perf = c.execute(f"SELECT COUNT(*) FROM research_findings WHERE evidence_type IN "
                     f"('platform_reported_performance','advertiser_reported_performance'){syn}").fetchone()[0]
    if perf and not c.execute(f"SELECT COUNT(*) FROM research_findings WHERE evidence_type='academic_research'"
                              f"{syn}").fetchone()[0]:
        out.append("performance evidence is only self-reported; no independent research")
    due = c.execute(f"SELECT uid FROM research_sources WHERE status='needs_revalidation'{syn}").fetchall()
    if due:
        out.append(f"{len(due)} sources need revalidation")
    return out


def render_playbook(store, generated_on: str) -> str:
    syn = " AND synthetic = 0" if store.production else ""
    rows = [dict(r) for r in store.conn.execute(
        f"SELECT * FROM creative_principles WHERE status NOT IN ('superseded','retired'){syn} ORDER BY playbook_area, "
        f"CASE confidence WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, id")]
    label = "" if store.production else "\n> **SYNTHETIC / TEST DATA. Not the real playbook.**\n"
    lines = [
        "# Everwell creative intelligence playbook",
        "",
        f"<!-- GENERATED from state/studio.db by `studio research playbook` on {generated_on}. Do not edit by hand. -->",
        label,
        "**How to use it.** Retrieve what fits the task with `studio learning context` or `studio research context`.",
        "This file is the browsable view. Every entry is advisory:",
        "- It shapes **how scripted material is shown**, never the script, claims, SOP, budget or approvals.",
        "- Confidence reflects evidence quality. Most sources are platform guidance, craft convention or correlational studies.",
        "",
        "**Everwell facts are still UNKNOWN** (see `knowledge/everwell/brand-profile.md`): target audience, brand",
        "voice, product specifications, approved claims and campaign performance. Nothing here is a confirmed",
        "Everwell preference unless it is marked `owner_preference`. Research never authorizes health claims.",
        "",
        f"Principles: {len(rows)} ({', '.join(f'{k}: {v}' for k, v in Counter(r['confidence'] for r in rows).items())})",
        "",
    ]
    for area in PLAYBOOK_AREAS:
        items = [r for r in rows if r["playbook_area"] == area]
        lines.append(f"## {AREA_TITLES[area]}")
        if not items:
            lines += ["", "_No principles yet. Knowledge gap._", ""]
            continue
        for r in items:
            ev = store.principle_evidence(r["uid"])
            srcs = sorted({f"{e['source_uid']} ({e['reliability']})" for e in ev if e["stance"] == "supports"})
            flag = "" if r["status"] == "active" else f" — **{r['status']}**"
            basis = "confirmed Everwell preference" if r["basis"] == "owner_preference" else (
                "Everwell production experience" if r["basis"] == "production_experience" else "research-based")
            lines += [
                "",
                f"### {r['uid']} · {r['title']}{flag}",
                f"*{basis} · confidence {r['confidence']} · Everwell applicability {r['everwell_applicability']} · "
                f"stages: {', '.join(json.loads(r['stages']))}*",
                "",
                f"- **Technique:** {r['technique']}",
                f"- **Why it may work:** {r['why_it_may_work']}",
                f"- **Use when:** {r['use_cases']}",
                f"- **Avoid when:** {r['avoid_when']}",
                f"- **How to implement:** {r['implementation_guidance']}",
                f"- **Mega context:** {r['mega_context_application']}",
                f"- **QC check:** {r['qc_application']}",
                f"- **Everwell note:** {r['everwell_note']}",
                f"- **AI-generation limits:** {r['generation_limitations']}",
                f"- **Evidence:** {len(ev)} finding(s) from {', '.join(srcs) or 'n/a'}",
            ]
        lines.append("")
    return "\n".join(lines)
