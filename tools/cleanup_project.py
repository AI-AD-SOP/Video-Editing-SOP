"""Free disk space after an ad is finished, keeping everything the studio learns from.

Usage:  .venv\\Scripts\\python.exe tools\\cleanup_project.py <project> [--apply] [--skip-segment N ...]
                                     [--keep-output NAME ...] [--backups-keep 2] [--finished]
Without --apply it only prints what WOULD be deleted (dry run). Deletion is permanent.

ALWAYS KEPT (never listed; --finished also removes the pictures and videos named below):
  - every git-tracked file (plans, reviews, observations, QC/inspection JSON, briefs, manifests, scripts)
  - the approved footage version and the current version of every segment, and their inspection folders
    (QC evidence frames for the takes that matter)
  - segments passed with --skip-segment (e.g. one still waiting for the owner), entirely
  - inputs/, assets/ (character sheets, product photos, environment/voice references), plan/, reviews/, continuity/,
    script/, claims/  -> needed for future ads and for the learning system
  - outputs/approved-segments (the numbered CapCut clips), any outputs file named with --keep-output,
    and the generated music (outputs/music/revana) chosen for the final ad (also named with --keep-output)
  - state/studio.db (lessons, feedback, defects, decisions, spending) and the newest N database backups
REMOVED (regenerable working files):
  - footage versions that are neither approved nor current, and their inspection folders
  - repair intermediates (derived/repairs/**.mp4|.wav|.png|.jpg), untracked
  - every other file directly in outputs/ and under outputs/music (candidates, previews, voice samples,
    intermediate ad versions) unless kept above
  - older database backups beyond --backups-keep
ALSO REMOVED with --finished (only when the ad is completely done; every segment approved, or named with --skip-segment):
  - all pictures, videos and sound of the ad: reference videos, character sheets, place pictures, check images, mixes, test
    renders. Pictures that were committed stay in the git history and can be restored from there.
  These stay: the approved clips in footage/, outputs/edited-clips, --keep-output files, approved-segments clips that are not
  byte-for-byte copies of a clip in footage/, voice samples in inputs/ and assets/, and the recipe folders in RECIPES.
"""
import argparse
import hashlib
import re
import os
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
AUDIO = {".wav", ".mp3", ".m4a", ".aac"}
MEDIA = AUDIO | {".mp4", ".mov", ".png", ".jpg", ".jpeg", ".webp"}
RECIPES = {"final-captions", "upscale-full"}     # folders in derived/ that the lessons point to


def tracked_files():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    return {(ROOT / p).resolve() for p in out.decode("utf-8").split("\0") if p}


def keep_versions(studio, project, skip):
    """{segment_index: set(kept version numbers)} from the studio's own records."""
    keep = {}
    for i in range(1, 500):
        try:
            g = studio.segments.get(project, i)
        except Exception:
            break
        keep[i] = {v for v in (g.approved_version, g.current_version) if v}
        if i in skip:
            keep[i] = None          # None = keep everything for this segment
    return keep


def sha(p):
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def finished_media(pdir, keepset, skip=()):
    """Media of a completely finished ad that no later ad needs: (path, why)."""
    clips = {sha(f) for f in (pdir / "footage").rglob("*.mp4")}
    for f in pdir.rglob("*"):
        ext = f.suffix.lower()
        if ext not in MEDIA or not f.is_file() or f.name.lower() in keepset:
            continue
        top, sub = (f.relative_to(pdir).parts + ("",))[:2]
        if top == "footage" or (top == "derived" and sub in RECIPES):
            continue
        if top in ("inputs", "assets") and ext in AUDIO and sub != "audio":     # voice samples
            continue
        if sub == "inspection" and any(f"seg-{i:02d}-" in f.as_posix() for i in skip):
            continue
        if top == "outputs" and (sub == "edited-clips" or (sub == "approved-segments" and sha(f) not in clips)):
            continue
        yield f, ("copy of a clip kept in footage/" if top == "outputs" and sub == "approved-segments" else
                  "reference or source video" if top == "inputs" and ext in (".mp4", ".mov") else f"media in {top}/ of a finished ad")


def plan(project, *, skip=(), keep_outputs=(), backups_keep=2, finished=False):
    from studio import Studio
    pdir = ROOT / "projects" / project
    tracked = tracked_files()
    doomed = []

    def add(p, why):
        p = p.resolve()
        if p.is_file() and p not in tracked:
            doomed.append((p, why))

    with Studio() as s:
        keep = keep_versions(s, project, set(skip))
        open_segments = [i for i in keep if i not in skip and not s.segments.get(project, i).approved_version]
    if finished and open_segments:
        raise SystemExit(f"--finished refused: segments not approved: {open_segments} (keep them with --skip-segment)")
    if not keep:
        raise SystemExit(f"no segments found for {project}")
    for f in (pdir / "footage").glob("seg-*/v*.*"):
        m = re.match(r"seg-(\d+)$", f.parent.name)
        v = re.match(r"v(\d+)$", f.stem)
        if m and v:
            k = keep.get(int(m.group(1)), set())
            if k is not None and int(v.group(1)) not in k:
                add(f, "footage take that is neither approved nor current")
    for d in (pdir / "derived" / "inspection").glob("seg-*-v*-*"):
        m = re.match(r"seg-(\d+)-v(\d+)-", d.name)
        if m:
            k = keep.get(int(m.group(1)), set())
            if k is not None and int(m.group(2)) not in k:
                for f in d.rglob("*"):
                    add(f, "QC working files of a discarded take")
    for f in (pdir / "derived" / "repairs").rglob("*"):
        if f.suffix.lower() in MEDIA:
            add(f, "repair intermediate")
    out = pdir / "outputs"
    keepset = {n.lower() for n in keep_outputs}
    for f in list(out.glob("*")) + list((out / "music").rglob("*")):
        if f.is_file() and f.suffix.lower() in MEDIA and f.name.lower() not in keepset:
            add(f, "intermediate output / candidate / preview")
    if finished:
        seen = {p for p, _ in doomed}
        for f, why in finished_media(pdir, keepset, skip):
            if f.resolve() not in seen:
                doomed.append((f.resolve(), why))       # committed pictures too: git history keeps them
    backups = sorted((ROOT / "state" / "backups").glob("studio-*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for f in backups[backups_keep:]:
        add(f, f"database backup older than the newest {backups_keep}")
    return doomed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--skip-segment", type=int, action="append", default=[])
    ap.add_argument("--keep-output", action="append", default=[])
    ap.add_argument("--backups-keep", type=int, default=2)
    ap.add_argument("--finished", action="store_true")
    a = ap.parse_args()
    doomed = plan(a.project, skip=a.skip_segment, keep_outputs=a.keep_output, backups_keep=a.backups_keep,
                  finished=a.finished)
    groups = {}
    for p, why in doomed:
        n, b = groups.get(why, (0, 0))
        groups[why] = (n + 1, b + p.stat().st_size)
    total = sum(b for _, b in groups.values())
    for why, (n, b) in sorted(groups.items(), key=lambda x: -x[1][1]):
        print(f"{b / 1e9:7.2f} GB  {n:6d} files  {why}")
    print(f"{total / 1e9:7.2f} GB  {len(doomed):6d} files  TOTAL ({'deleting' if a.apply else 'dry run, nothing deleted'})")
    if a.apply:
        for p, _ in doomed:
            os.chmod(p, stat.S_IREAD | stat.S_IWRITE)  # studio marks footage read-only (segments.py)
            p.unlink()
        for d in sorted({p.parent for p, _ in doomed}, key=lambda x: len(x.parts), reverse=True):
            try:
                d.rmdir()
            except OSError:
                pass


if __name__ == "__main__":
    main()
