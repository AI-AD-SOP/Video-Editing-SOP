# Rule: Change Control (protected)

- Files in `sop/` and `.claude/rules/` are protected. Never modify them silently.
- To change one: show the owner the exact proposed text, get explicit approval, apply it, and add a
  `CHANGELOG.md` entry noting what changed and that the owner approved it.
- Never claim a feature or integration works unless it has been tested; report what was and wasn't tested.
- Update `ROADMAP.md` whenever a task is completed or the plan changes.
