"""Create a local Git checkpoint before a major change.  Usage:  tools\\checkpoint "about to change X"

- Stages everything that .gitignore allows.
- Refuses (and unstages) if anything secret-looking is staged.
- Also backs up the live state database (state/backups/), which Git deliberately does not track.
- Never pushes anywhere. This repository has no remote.
"""

import fnmatch
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRET_PATTERNS = (".env", ".env.*", "*.key", "*.pem", "credentials*.json", "*secret*", "settings.local.json")
ALLOWED = {".env.example"}


def git(*args, check=True):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=check)


def main(argv):
    if not argv or not argv[0].strip():
        print('Usage: tools\\checkpoint "short description of the change you are about to make"')
        return 1
    message = argv[0].strip()
    git("add", "-A")
    staged = [l for l in git("diff", "--cached", "--name-only").stdout.splitlines() if l]
    bad = [p for p in staged if Path(p).name not in ALLOWED
           and any(fnmatch.fnmatch(Path(p).name.lower(), pat) for pat in SECRET_PATTERNS)]
    if bad:
        git("reset", "-q")
        print("REFUSED: these look like secrets and must not be committed:", *bad, sep="\n  ")
        return 2
    sys.path.insert(0, str(ROOT / "tools"))
    from studio import Studio
    with Studio(ROOT) as s:
        print("State backup:", s.backup())
    if not staged:
        print("No file changes to commit (state was still backed up).")
        return 0
    git("commit", "-q", "-m", f"checkpoint: {message}")
    print(git("log", "--oneline", "-1").stdout.strip())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
