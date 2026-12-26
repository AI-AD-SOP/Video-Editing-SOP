"""Cut a reference frame from an owner-APPROVED segment and register it (owner decision OD-028: frames cut from approved
footage need no separate approval). One command instead of a manual ffmpeg + manifest + plan edit, so every returning
location and every recurring background gets its exact look attached before the next generation.

Usage:
  .venv\\Scripts\\python.exe tools\\env_ref.py <project> <segment> <seconds> <location_id> <asset_id> "<what it shows>"
      [--shot S123 ...]   also name the new frame in those shots' generation.env_refs_only
      [--type environment_reference|wardrobe_reference]
      [--crop W:H:X:Y]        keep only this part of the frame (e.g. to leave out burned-in corner text); enlarged to the providers' 300 px minimum side

Never covers character sheets, products or claims (OD-028). Refuses when the segment is not approved.
"""
import argparse, hashlib, json, re, sqlite3, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def approved(project, idx):
    db = sqlite3.connect(f"file:{ROOT / 'state' / 'studio.db'}?mode=ro", uri=True)
    return db.execute("SELECT s.approved_version, s.approved_hash FROM segments s JOIN projects p ON p.id = s.project_id "
                      "WHERE p.name = ? AND s.idx = ?", (project, idx)).fetchone()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("project"); ap.add_argument("segment", type=int); ap.add_argument("seconds", type=float)
    ap.add_argument("location_id"); ap.add_argument("asset_id"); ap.add_argument("purpose")
    ap.add_argument("--shot", action="append", default=[])
    ap.add_argument("--type", default="environment_reference", choices=["environment_reference", "wardrobe_reference"])
    ap.add_argument("--crop", type=lambda v: v if re.fullmatch(r"\d+:\d+:\d+:\d+", v) else ap.error("--crop needs W:H:X:Y"))
    a = ap.parse_args(argv)
    if a.crop:
        w, h = map(int, a.crop.split(":")[:2])
        if not h or not 0.4 <= w / h <= 2.5:  # the generator refuses such a picture only when the paid request is sent
            ap.error("--crop needs a width/height between 0.4 and 2.5")
    pdir = ROOT / "projects" / a.project
    row = approved(a.project, a.segment)
    if not row or not row[0]:
        sys.exit(f"SEG{a.segment:02d} has no owner approval: OD-028 only covers frames from approved footage")
    ver, footage_sha = row
    src = pdir / "footage" / f"seg-{a.segment:02d}" / f"v{ver}.mp4"
    if not src.is_file() or sha(src) != footage_sha:
        sys.exit(f"{src} is missing or differs from the approved footage hash")
    man_p, plan_p = pdir / "assets" / "manifest.json", pdir / "plan" / "shot-plan.json"
    man = json.loads(man_p.read_text(encoding="utf-8"))
    if any(x["asset_id"] == a.asset_id for x in man["assets"]):
        sys.exit(f"{a.asset_id} already exists; pick a new id")
    rel = f"inputs/{a.asset_id.lower()}_seg{a.segment:02d}v{ver}_{a.seconds:g}s.png"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{a.seconds}", "-i", str(src), "-frames:v", "1",
                    *(["-vf", f"crop={a.crop},scale=w='ceil(iw*max(1,300/min(iw,ih)))':h='ceil(ih*max(1,300/min(iw,ih)))':flags=lanczos"] if a.crop else []), str(pdir / rel)], check=True)
    man["assets"].append({
        "asset_id": a.asset_id, "type": a.type, "path": rel, "sha256": sha(pdir / rel), "version": 1,
        "source": "owner", "permission_to_use": "granted", "approval_status": "approved",
        "purpose": f"{a.purpose} ({a.seconds:g} s of owner-approved SEG{a.segment:02d} v{ver}{f', crop {a.crop}' if a.crop else ''})",
        "derived_from": None, "role": None,
        "derived_from_segment": {"segment": a.segment, "version": ver, "footage_sha256": footage_sha, "at_s": a.seconds},
        "permission_note": "OD-028: cut from owner-approved footage; no separate approval (owner 2026-11-28)"})
    man_p.write_text(json.dumps(man, indent=2), encoding="utf-8")
    plan = json.loads(plan_p.read_text(encoding="utf-8"))
    env = next((e for e in plan.get("environments", []) if e["location_id"] == a.location_id), None)
    if env is None:
        sys.exit(f"registered {a.asset_id}, but the plan has no environment {a.location_id}; add it there by hand")
    if a.type == "environment_reference":
        env.setdefault("reference_asset_ids", []).append(a.asset_id)
    shots = {s["shot_id"]: s for s in plan["shots"]}
    for sid in a.shot:
        if sid not in shots:
            sys.exit(f"unknown shot {sid}")
        shots[sid].setdefault("generation", {}).setdefault("env_refs_only", []).append(a.asset_id)
    plan_p.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    print(f"{a.asset_id} -> {rel}; added to {a.location_id}" + (f" and {', '.join(a.shot)}" if a.shot else ""))
    print("next: studio plan record-version (the plan changed)")


if __name__ == "__main__":
    main()
