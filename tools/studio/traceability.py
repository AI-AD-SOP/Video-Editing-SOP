"""Requirements traceability register: validation and Markdown rendering.

    python -m studio.traceability          -> rewrites docs/sop/REQUIREMENTS_TRACEABILITY.md
The JSON (docs/sop/requirements.json) is authoritative; the Markdown is generated from it.
"""

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGISTER = ROOT / "docs" / "sop" / "requirements.json"
RENDERED = ROOT / "docs" / "sop" / "REQUIREMENTS_TRACEABILITY.md"

STATUSES = ("enforced", "validator_ready", "partial", "specified", "pending")
NEEDS_TESTS = ("enforced", "validator_ready", "partial")
LEVELS = ("mandatory", "advisory")
SCOPES = ("universal", "everwell", "project")
ENFORCEMENT = ("code", "ai", "human")
SECTIONS = ("Status", "01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12", "13", "14", "15",
            "Appendix A", "Appendix B", "Owner decisions")
FIELDS = ("id", "section", "requirement", "purpose", "level", "scope", "enforcement", "components", "phase",
          "verification", "status", "tests")


def load(path=REGISTER):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _test_names(tests_dir: Path):
    names = {}
    for f in tests_dir.glob("test_*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        names[f.name] = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    return names


def check(register: dict, root: Path = ROOT) -> list:
    """Return a list of problems (empty = register is complete and honest)."""
    problems = []
    tests = _test_names(root / "tests")
    seen = set()
    covered = set()
    for r in register.get("requirements", []):
        rid = r.get("id", "?")
        for f in FIELDS:
            if f not in r:
                problems.append(f"{rid}: missing field '{f}'")
        if rid in seen:
            problems.append(f"{rid}: duplicate ID")
        seen.add(rid)
        if r.get("status") not in STATUSES:
            problems.append(f"{rid}: bad status {r.get('status')!r}")
        if r.get("level") not in LEVELS:
            problems.append(f"{rid}: bad level")
        if r.get("scope") not in SCOPES:
            problems.append(f"{rid}: bad scope")
        if not r.get("enforcement") or any(e not in ENFORCEMENT for e in r.get("enforcement", [])):
            problems.append(f"{rid}: bad enforcement {r.get('enforcement')}")
        if not isinstance(r.get("phase"), int) or not 2 <= r["phase"] <= 14:
            problems.append(f"{rid}: phase must be 2..14")
        covered.add(r.get("section"))
        if r.get("status") in NEEDS_TESTS and not r.get("tests"):
            problems.append(f"{rid}: status '{r['status']}' requires at least one existing test")
        if r.get("status") == "enforced" and "code" not in r.get("enforcement", []):
            problems.append(f"{rid}: 'enforced' requires code enforcement")
        for t in r.get("tests", []):
            file, _, name = t.partition("::")
            if name not in tests.get(file, set()):
                problems.append(f"{rid}: referenced test does not exist: {t}")
        for c in r.get("components", []):
            if not (root / c.rstrip("/")).exists():
                problems.append(f"{rid}: component path does not exist: {c}")
    for s in SECTIONS:
        if s not in covered:
            problems.append(f"SOP section {s} has no requirements")
    return problems


def render(register: dict) -> str:
    reqs = register["requirements"]
    counts = {s: sum(1 for r in reqs if r["status"] == s) for s in STATUSES}
    out = [
        "# SOP requirements traceability",
        "",
        "<!-- GENERATED from docs/sop/requirements.json by `python -m studio.traceability`. Do not edit by hand. -->",
        "",
        f"SOP: {register['sop']['sop_id']} v{register['sop']['version']} (sha256 `{register['sop']['sha256'][:16]}...`)",
        "",
        f"**{len(reqs)} requirements.** " + " | ".join(f"{s}: {counts[s]}" for s in STATUSES),
        "",
        "Status meanings:",
    ]
    out += [f"- **{k}**: {v}" for k, v in register["status_definitions"].items()]
    out += ["", "Requirement text is a close paraphrase. The registered PDF is authoritative.", ""]
    for section in SECTIONS:
        rows = [r for r in reqs if r["section"] == section]
        if not rows:
            continue
        title = section if section.startswith(("Appendix", "Status", "Owner")) else f"Section {section}"
        out += [f"## {title}", "",
                "| ID | Requirement | Level / scope | Enforced by | Phase | Status | Verification / tests |",
                "|---|---|---|---|---|---|---|"]
        for r in rows:
            tests = "<br>".join(f"`{t}`" for t in r["tests"]) or "none yet"
            note = f"<br>Note: {r['notes']}" if r.get("notes") else ""
            comp = ", ".join(f"`{c}`" for c in r["components"]) or "not built"
            out.append(
                f"| {r['id']} | {r['requirement']}<br>*Purpose:* {r['purpose']} | {r['level']} / {r['scope']} | "
                f"{'+'.join(r['enforcement'])}<br>{comp} | {r['phase']} | **{r['status']}** | "
                f"{r['verification']}<br>{tests}{note} |")
        out.append("")
    return "\n".join(out)


def main():
    reg = load()
    problems = check(reg)
    if problems:
        print("Register problems:", *problems, sep="\n  ")
        return 1
    RENDERED.write_text(render(reg), encoding="utf-8")
    print(f"Wrote {RENDERED.relative_to(ROOT)} ({len(reg['requirements'])} requirements)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
