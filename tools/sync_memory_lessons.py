"""Copy Claude's private memory lessons into the project (owner 2026-12-21, so other editors get the same lessons). Source: Claude Code's per-project memory folder; target: memory/lessons/
(one file per lesson, plus README.md as the index, rebuilt from MEMORY.md). Run after any memory change:
    .venv\\Scripts\\python.exe tools\\sync_memory_lessons.py
Only lesson files are copied; nothing is deleted from the project (a lesson removed from memory stays here until a
person removes it), and index lines for lessons this computer's memory does not have are kept."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Claude Code names the folder after the project path, with every other character turned into "-"
SRC = Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(ROOT)) / "memory"
DST = ROOT / "memory" / "lessons"


def merge_index(old, new):
    """The new index plus every old line that links a lesson the new index does not mention."""
    links = set(re.findall(r"\]\(([^)]+\.md)\)", new))
    kept = [l for l in old.splitlines() if (m := re.search(r"\]\(([^)]+\.md)\)", l)) and m[1] not in links]
    return new.rstrip("\n") + "\n" + "".join(l + "\n" for l in kept)


def main():
    if not SRC.is_dir():
        sys.exit(f"memory folder not found: {SRC}")
    DST.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in sorted(SRC.glob("*.md")):
        if f.name == "MEMORY.md":
            continue
        text = f.read_text(encoding="utf-8")
        text = re.sub(r"^\s*originSessionId:.*\n", "", text, flags=re.M)      # session ids mean nothing to editors
        out = DST / f.name
        if not out.exists() or out.read_text(encoding="utf-8") != text:
            out.write_text(text, encoding="utf-8")
            n += 1
    index = (SRC / "MEMORY.md").read_text(encoding="utf-8") if (SRC / "MEMORY.md").exists() else ""
    head = ("# Lessons (copied from Claude's working memory)\n\n"
            "Every lesson Claude learned while making the ads, one file each, linked below.\n"
            "Refreshed by `tools/sync_memory_lessons.py` (run it after any memory change, then commit).\n\n")
    readme = DST / "README.md"
    old = readme.read_text(encoding="utf-8-sig") if readme.exists() else ""
    readme.write_text(head + merge_index(old, index.lstrip("\ufeff")), encoding="utf-8")
    print(f"{n} lesson file(s) written, {len(list(DST.glob('*.md'))) - 1} in memory/lessons/")


if __name__ == "__main__":
    main()
