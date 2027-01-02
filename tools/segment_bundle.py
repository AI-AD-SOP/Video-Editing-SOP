"""Compact per-segment bundle: everything needed to write, review or GPT-check ONE segment, and nothing else.

Why (owner 2026-12-01, to save time and tokens): the Robert plan grew to 1.5 MB
and its mega context to 0.95 MB; every reviewer pass read them whole (1,359 review passes over 413 plan versions).
Reviewers, the continuity reviewer and GPT read this bundle instead (typically 20-60 KB).

Contents: the segment and its shots; the previous segment's ending (last shot + accepted observation); the boundary
transitions; only the characters, voices, wardrobe, environments, props and plan instructions the segment touches; its
locked script lines; every EARLIER shot filmed in the same locations (so each angle can copy an approved framing); the
environment notes and the skim sheets to glance at.

Usage:  .venv\\Scripts\\python.exe tools\\segment_bundle.py <project> <segment_index>
Writes  projects/<project>/plan/bundles/SEGnn.json and prints its size.
"""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(pdir, idx):
    plan = json.loads((pdir / "plan" / "shot-plan.json").read_text(encoding="utf-8"))
    ledger = json.loads((pdir / "script" / "ledger.json").read_text(encoding="utf-8"))
    segs = {g["index"]: g for g in plan["segments"]}
    seg = segs[idx]
    by_id = {s["shot_id"]: s for s in plan["shots"]}
    shots = [by_id[i] for i in seg["shot_ids"]]
    prev = segs.get(idx - 1)
    prev_last = by_id[prev["shot_ids"][-1]] if prev else None
    chars = {c["character_id"] for s in shots for c in s.get("characters", [])}
    locs = {s.get("location_id") for s in shots} - {None}
    wards = {c.get("wardrobe_state_id") for s in shots for c in s.get("characters", [])}
    lines = {l["line_id"] for s in shots for l in (s.get("audio") or {}).get("lines", [])}
    props = {p for s in shots for c in s.get("characters", []) for p in c.get("props_held") or []}
    ids = {seg["segment_id"], *seg["shot_ids"], *chars, *locs, *{s.get("scene_id") for s in shots}}
    edge = {seg["shot_ids"][0], seg["shot_ids"][-1]} | ({prev_last["shot_id"]} if prev_last else set())
    trans = [t for t in plan["transitions"] if t["from_shot"] in edge | set(seg["shot_ids"]) or t["to_shot"] in edge]

    def scoped(i):
        tgt = str(i.get("target", ""))
        return i.get("scope") == "project" or tgt in ids or any(x in tgt for x in seg["shot_ids"])

    obs = None
    if prev:
        cands = sorted((pdir / "continuity" / "observed").glob(f"seg-{idx - 1:02d}-v*.json"))
        cands = [c for c in cands if ".draft" not in c.name]
        cands.sort(key=lambda c: int(c.name.split("-v")[1].split(".")[0]))  # numeric: v38 after v4
        obs = json.loads(cands[-1].read_text(encoding="utf-8")) if cands else None
    earlier = [{"shot_id": s["shot_id"], "segment_id": s["segment_id"], "location_id": s.get("location_id"),
                "story_time": s.get("story_time"), "characters": [c["character_id"] for c in s.get("characters", [])],
                "camera": s.get("camera"), "env_refs_only": (s.get("generation") or {}).get("env_refs_only")}
               for g in plan["segments"] if g["index"] < idx for s in (by_id[i] for i in g["shot_ids"])
               if s.get("location_id") in locs]
    notes = pdir / "continuity" / "environment-notes.md"
    skim = sorted({f"continuity/env-skim/{e['segment_id']}.png" for e in earlier})
    return {
        "project": plan["project_id"], "plan_version": plan.get("plan_version"), "segment": seg, "shots": shots,
        "previous_segment_ending": {"segment": prev and prev["segment_id"], "end_state": prev and prev.get("end_state"),
                                    "last_shot": prev_last, "accepted_observation": obs},
        "transitions": trans,
        "script_lines": [l for l in ledger["lines"] if l["line_id"] in lines],
        "characters": [c for c in plan.get("characters", []) if c["character_id"] in chars],
        "voices": [v for v in plan.get("voices", []) if v.get("character_id") in chars],
        "wardrobe": [w for w in plan.get("wardrobe", []) if w.get("wardrobe_state_id") in wards],
        "environments": [e for e in plan.get("environments", []) if e["location_id"] in locs],
        "props": [p for p in plan.get("props", []) if p.get("prop_id") in props or p.get("name") in props],
        "product": plan.get("product") if any((s.get("product") or {}).get("appears") for s in shots) else None,
        "instructions": [i for i in plan.get("instructions", []) if scoped(i)],
        "earlier_shots_same_locations": earlier,
        "environment_notes": notes.read_text(encoding="utf-8") if notes.is_file() else None,
        "skim_sheets": skim,
    }


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    if len(argv) != 2:
        sys.exit(__doc__)
    pdir = ROOT / "projects" / argv[0]
    b = build(pdir, int(argv[1]))
    out = pdir / "plan" / "bundles" / f"SEG{int(argv[1]):02d}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(b, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{out.relative_to(ROOT)}  {out.stat().st_size // 1024} KB  ({len(b['shots'])} shots, "
          f"{len(b['earlier_shots_same_locations'])} earlier shots in the same places)")


if __name__ == "__main__":
    main()
