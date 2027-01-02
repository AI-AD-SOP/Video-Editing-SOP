"""Targeted completion of an incomplete plan draft (Phase 11, section 12; live finding of Phase 10).

Phase 10 live test: GPT's detailed plan kept the script byte for byte but omitted 6 required fields and left 4
transition contracts incomplete, so it was not adoptable. Instead of re-drafting everything:

  1. analyze(draft)    -> the EXACT problems from the deterministic validators, and the field paths allowed to change
  2. task(...)         -> ONE structured correction request with only those problems + the draft as context
  3. merge(...)        -> apply ONLY patches whose path is allowed; never anything under audio.lines (the script);
                          re-run script integrity + plan validation + continuity reasoning; store as a NEW proposal
                          with provenance (original result + completion result)
Rounds are capped (MAX_ROUNDS). If problems remain, the result is a blocked state with the actionable list; an
incomplete plan is never accepted. Adoption still needs the usual independent reviews and owner approval.
No model call happens here: the task is dispatched by the normal routed path (or run by Claude), and tests use
simulated results.
"""

import copy
import json
import re

from . import runner
from .bundle import text_item

MAX_ROUNDS = 2
PROTECTED = re.compile(r"(^|\.)audio\.lines|\.text$|(^|\.)speaker$|line_id")


def analyze(studio, draft_result_uid):
    r = runner.get_result(studio, draft_result_uid)
    t = runner.get_task(studio, r["task_uid"])
    if t["role"] not in ("creative_director", "shot_planner", "plan_completer"):
        raise runner.ModelTaskError("WRONG_ROLE", "only plan drafts can be completed")
    if not r["schema_valid"]:
        raise runner.ModelTaskError("INVALID_DRAFT", "the draft itself is invalid (e.g. it changed the script)")
    v = r["validation"]
    plan = json.loads(r["output"]["plan_json"])
    allowed, problems = set(), []
    for m in v.get("validator_blockers", []):
        problems.append(m)
        allowed |= paths_for_issue(m, plan)
    for m in v.get("continuity_blockers", []):
        problems.append(m)
        mm = re.search(r"(S\d+)\s*->\s*(S\d+)", m)
        if mm:
            allowed.add(f"transitions[from_shot={mm.group(1)},to_shot={mm.group(2)}]")
            allowed.add("segments")                         # fallback-split definitions live on segments
        mm = re.search(r"\b(CHAR_[A-Z0-9_]+)", m)
        if mm and "DEVELOPMENT" in m:
            allowed.add(f"character_development[character_id={mm.group(1)}]")
    return {"draft": draft_result_uid, "problems": problems, "allowed_paths": sorted(allowed), "plan": plan, "task": t}


def paths_for_issue(message, plan):
    """Map one validator blocker ("CODE ref: message", see planning/validate.py) to the plan paths a completion may
    patch. Unknown shapes map to nothing: the problem is still listed, it just cannot be patched automatically."""
    m = re.match(r"^([A-Z_]+) (.*?): ", message)
    if not m:
        return set()
    code, ref = m.groups()
    out = set()
    tm = re.search(r"(S\d+) -> (S\d+)", message)
    if code == "MISSING_TRANSITION" and tm:
        return {f"transitions[from_shot={tm.group(1)},to_shot={tm.group(2)}]"}
    if code in ("TRANSITION_INCONSISTENT", "BOUNDARY_PLAN_INCOMPLETE") and re.fullmatch(r"S\d+", ref):
        for t in plan.get("transitions", []):
            if isinstance(t, dict) and t.get("to_shot") == ref:
                out.add(f"transitions[from_shot={t.get('from_shot')},to_shot={ref}]")
        return out
    head, _, rest = ref.partition(".")
    im = re.fullmatch(r"([a-z_]+)\[(\d+)\]", head)
    if head == "plan":
        out.add(rest or "plan")
    elif im:                                            # e.g. transitions[3].must_match -> a selector on that item
        lst, idx = plan.get(im.group(1)), int(im.group(2)) - 1
        key = {"transitions": None, "characters": "character_id", "scenes": "scene_id", "segments": "segment_id",
               "character_development": "character_id"}.get(im.group(1), "")
        if isinstance(lst, list) and 0 <= idx < len(lst) and isinstance(lst[idx], dict):
            it = lst[idx]
            sel = (f"from_shot={it.get('from_shot')},to_shot={it.get('to_shot')}" if key is None
                   else f"{key}={it.get(key)}" if key and it.get(key) else None)
            if sel:
                out.add(f"{im.group(1)}[{sel}]" + (f".{rest}" if rest else ""))
    elif re.fullmatch(r"S\d+", head):
        out.add(f"shots[shot_id={head}]" + (f".{rest}" if rest else ""))
    elif re.fullmatch(r"SC\d+", head):
        out.add(f"scenes[scene_id={head}]" + (f".{rest}" if rest else ""))
    elif head.startswith("CHAR_"):
        out.add(f"characters[character_id={head}]" + (f".{rest}" if rest else ""))
    elif code == "CHRONOLOGY_MISMATCH":
        out.add("chronology")
    return {p for p in out if p != "plan"}


def rounds_used(studio, draft_result_uid):
    """How many plan_completer rounds lie in this draft's ancestry (draft <- completion <- merged draft <- ...)."""
    row = studio.conn.execute("SELECT task_uid FROM model_results WHERE uid=?", (draft_result_uid,)).fetchone()
    n, tuid, seen = 0, row["task_uid"] if row else None, set()
    while tuid and tuid not in seen:
        seen.add(tuid)
        t = studio.conn.execute("SELECT role, parent_task_uid FROM model_tasks WHERE uid=?", (tuid,)).fetchone()
        if not t:
            break
        n += t["role"] == "plan_completer"
        tuid = t["parent_task_uid"]
    return n


def build_task(studio, draft_result_uid, *, provider=None, model=None):
    a = analyze(studio, draft_result_uid)
    if not a["problems"]:
        raise runner.ModelTaskError("NOTHING_TO_COMPLETE", "the draft has no validator or continuity blockers")
    used = rounds_used(studio, draft_result_uid)
    if used >= MAX_ROUNDS:
        raise runner.ModelTaskError("ROUNDS_EXHAUSTED", f"{used} completion rounds already used; the draft stays "
                                    "blocked with these problems: " + "; ".join(a["problems"][:8]))
    items = [text_item("PROBLEMS", "exact problems found by the deterministic validators", "plan",
                       {"problems": a["problems"], "allowed_paths": a["allowed_paths"]}),
             text_item("DRAFT", "the plan draft to complete (keep everything not listed unchanged)", "plan", a["plan"])]
    specifics = ("Return ONLY patches for the listed problems. Each patch: a path from allowed_paths (or a child of one) "
                 "and value_json (the complete JSON value for that path). Never change any dialogue line, speaker, "
                 "line_id, the hook, the offer or the CTA; never add claims. If you cannot fix something, list it in "
                 "'unresolved'.",)
    t = a["task"]
    return runner.new_model_task(studio, "plan_completer", t["project"], subject_ref=t["subject_ref"],
                                 subject_sha256=t["subject_sha256"], items=items, specifics=specifics,
                                 provider=provider, model=model, synthetic=bool(t["synthetic"]),
                                 parent_task_uid=t["uid"], requested_mode=None,
                                 factors={"first_plan_version": True, "complex_dialogue": True})


def _apply(plan, path, value):
    """Set `value` at a path like 'creative_direction.narrative_structure' or
    'transitions[from_shot=S08,to_shot=S09].must_match'. List selectors match existing items (or append)."""
    cur = plan
    tokens = re.findall(r"([A-Za-z0-9_]+)(\[[^\]]+\])?", path)
    for i, (name, sel) in enumerate(tokens):
        last = i == len(tokens) - 1
        if sel:
            conds = dict(kv.split("=", 1) for kv in sel[1:-1].split(","))
            lst = cur.setdefault(name, [])
            item = next((x for x in lst if all(str(x.get(k)) == v for k, v in conds.items())), None)
            if last:
                if item is None:
                    lst.append({**conds, **(value if isinstance(value, dict) else {})})
                else:
                    if not isinstance(value, dict):
                        raise ValueError("a selected list item must be replaced by an object")
                    item.update(value)
                return
            if item is None:
                item = dict(conds)
                lst.append(item)
            cur = item
        else:
            if last:
                cur[name] = value
                return
            cur = cur.setdefault(name, {})


def merge(studio, draft_result_uid, completion_result_uid, *, decided_by="claude-controller"):
    """Apply allowed patches and store the merged plan as a NEW validated proposal (source claude_local, provenance
    recorded). Returns the new result (with eligible_for_adoption) or raises with the remaining problems."""
    from .integrations import decide
    a = analyze(studio, draft_result_uid)
    c = runner.get_result(studio, completion_result_uid)
    ct = runner.get_task(studio, c["task_uid"])
    if ct["role"] != "plan_completer" or ct["parent_task_uid"] != a["task"]["uid"]:
        raise runner.ModelTaskError("WRONG_RESULT", "this completion does not belong to that draft")
    if not c["schema_valid"]:
        raise runner.ModelTaskError("INVALID_RESULT", "the completion result is invalid")
    plan = copy.deepcopy(a["plan"])
    applied, refused = [], []
    for p in c["output"]["patches"]:
        path = p["path"]
        ok = any(path == al or path.startswith(al + ".") or path.startswith(al + "[") for al in a["allowed_paths"])
        if not ok or PROTECTED.search(path):
            refused.append({"path": path, "why": "not an allowed path" if not ok else "touches the locked script"})
            continue
        try:
            _apply(plan, path, json.loads(p["value_json"]))
            applied.append(path)
        except (ValueError, KeyError, TypeError) as e:
            refused.append({"path": path, "why": f"could not apply: {e}"})
    # store as a new proposal; the creative-director validator re-checks script integrity and every plan rule
    t = runner.new_model_task(studio, "creative_director", a["task"]["project"], subject_ref=a["task"]["subject_ref"],
                              subject_sha256=a["task"]["subject_sha256"],
                              items=[text_item("PROV", "merge provenance", "plan",
                                               {"draft": draft_result_uid, "completion": completion_result_uid,
                                                "applied": applied, "refused": refused})],
                              synthetic=bool(a["task"]["synthetic"]), parent_task_uid=ct["uid"])
    out = {"plan_json": json.dumps(plan, ensure_ascii=False),
           "rationale": f"targeted completion of {draft_result_uid} with {completion_result_uid}: {len(applied)} "
                        f"patch(es) applied, {len(refused)} refused",
           "line_allocation": [], "intentional_changes": [], "sources_used": [draft_result_uid, completion_result_uid],
           "open_questions": c["output"]["unresolved"]}
    r = runner.submit_output(studio, t["uid"], out, source="claude_local", provider="plan_completion", model="merge")
    decide(studio, completion_result_uid, "partially_accepted" if refused else "accepted",
           f"merged into {r['uid']}: applied {applied}; refused {refused}", decided_by=decided_by)
    return {"result": r["uid"], "applied": applied, "refused": refused,
            "eligible_for_adoption": r["validation"].get("eligible_for_adoption", False),
            "remaining": r["validation"].get("validator_blockers", []) + r["validation"].get("continuity_blockers", []),
            "next": "independent review + owner approval" if r["validation"].get("eligible_for_adoption") else
                    ("another bounded completion round" if rounds_used(studio, r["uid"]) < MAX_ROUNDS
                     else "BLOCKED: report the remaining problems to the owner")}


__all__ = ["analyze", "build_task", "merge", "MAX_ROUNDS"]
