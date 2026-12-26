# memory/ — Persistent production lessons

Claude forgets between sessions; this folder doesn't.

| File | Contents |
|---|---|
| `universal-lessons.md` | Lessons that apply to **every** ad project |
| `decisions.md` | Important system decisions and why they were made |
| `lessons/` | Every lesson from past ads, one file each; start at `lessons/README.md` |

Project-specific corrections go in `projects/<id>/lessons/`, not here.

> **Since Phase 4, production lessons, feedback, defects and successes are stored in `state/studio.db`** and
> retrieved with `studio learning context`. See `docs/production/LEARNING_ENGINE.md`. This folder keeps the system
> decisions log (`decisions.md`) and the lesson files in `lessons/`. The database stays on one computer and starts empty on
> a new one, so Claude also reads `lessons/README.md` at the start of every session, and every lesson in the database gets
> a file there.

## Lesson scopes (original Phase 3 layout, superseded by the database)
| Scope | Location |
|---|---|
| universal | `memory/universal-lessons.md` |
| Everwell-specific | `knowledge/everwell/lessons/` |
| project-specific | `projects/<id>/lessons/` |
| model-specific | `memory/model-specific/` |
Corrections start as project-scoped candidates. Wider scope needs evidence **and** owner confirmation.

## How a lesson is recorded
When the owner identifies a mistake or gives a correction:
1. Decide: universal or project-specific? If unclear, ask the owner.
2. Add an entry using the format below.
3. Mention in chat which file the lesson was saved to.

```
### L-0001 — <short title>
- Date: YYYY-MM-DD
- Source: <project name / owner correction>
- Problem: <what went wrong>
- Lesson: <what to do instead, stated as a rule>
- Applies to: <universal | stage, e.g. prompting, QC, assembly>
- Status: active | retired (reason)
```
