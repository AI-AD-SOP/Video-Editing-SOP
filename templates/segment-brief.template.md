# Segment brief: {{project_id}} {{SEG##}} (layer 3: focused generation prompt source)

Extracted from mega context v{{context_version}} / shot plan v{{plan_version}}. Regenerate it for every attempt;
never edit a brief by hand after extraction. See `docs/production/MEGA_CONTEXT_SPEC.md`.

## Request header (records only, never sent as text to render)
- Model / endpoint: {{verified model ID}} (capability record dated {{date}})
- Duration: {{seconds}} (regular ~30 s when supported; final segment = remaining content only)
- Resolution / aspect ratio: 480p / {{approved aspect ratio}}
- Reference assets (IDs, versions, reason): {{AST_... why}}
- Estimated cost: {{credits}} (budget reservation required)

## Fixed rules for this segment
- Approved animation style: {{short style summary from Style bible 3.1}}
- Do not render captions, subtitles, on-screen text, timestamps, watermarks or logos other than genuine product-label text.
- {{model-specific constraints from verified capability record and validated model lessons}}

## Characters and identity (only those in this segment)
{{CHAR_*: identity reference asset, wardrobe state, grooming, accessories, starting emotional state}}

## Start state (from the ACCEPTED observed ending of the previous segment, not from the plan)
{{story day/time, location, positions, gaze, held objects, camera, last completed action}}

## Exact speech (separate from visual direction; verbatim from the ledger)
| Line | Speaker | On/off-screen | Text |
|---|---|---|---|
| {{L###}} | {{CHAR}} | {{on_screen}} | {{exact text}} |

## Ordered shots and actions
{{S##: camera (size, angle, movement start → end), actions in order with causes, expressions, object handling, timing relative to lines}}

## Allowed state changes in this segment
{{field: from → to, reason}}

## End state (boundary contract)
{{last visual/audio state, completed action and line, prop positions, gaze, camera relationship}}

## Product requirements (only if the product appears)
{{approved packaging asset, legibility, orientation; no invented label text}}

## Specific negative constraints (compatible with the scene)
{{e.g. "recipe card stays in A's right hand until S03"}}

## Excluded on purpose
{{later plot points and characters not in this segment, to avoid premature scenes}}

## Length check
Prompt length {{n}} / verified limit {{max}}. If it exceeds the limit, restructure the brief or the plan and document
the compromise. **Do not truncate.**
