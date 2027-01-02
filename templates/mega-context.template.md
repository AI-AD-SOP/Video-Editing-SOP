# Mega context: {{project_id}}

Context version: {{context_version}}  (increment on every change; never silently replace an earlier version)
SOP: everwell-production-sop v{{sop_version}} (sha256 {{sop_sha256}})
Locked script: `script/ledger.json` (source sha256 {{script_sha256}})
Structured records: `plan/shot-plan.json` (plan_version {{plan_version}}), `assets/manifest.json`, `claims/register.json`
Status: {{draft | owner-reviewed}}. Changes after production starts must be listed in the version log at the end.

> **What this file is.** The complete human-readable creative and logical blueprint of the whole advertisement
> (SOP Section 06). It has **no length limit**. It must be clear, non-contradictory and non-redundant.
> **What this file is not.** It is not the prompt sent to the video generator. Focused segment briefs are
> extracted from it (`templates/segment-brief.template.md`).
> **Authority.** Where this file and a structured record disagree, stop and reconcile. The locked script
> always wins for dialogue. Use stable IDs (L###, S##, SEG##, CHAR_*, WARD_*, LOC_*, PROP_*, AST_*, V_*)
> everywhere, so prose and records can be cross-checked.
> **Unknowns.** Write `UNKNOWN (owner to supply)` rather than inventing anything: product facts, claims,
> audience, platform requirements or performance data.

## 1. Project overview
### 1.1 Master creative direction
{{creative objective, the single idea the ad must leave the viewer with, tone}}
### 1.2 Audience and advertising objectives
{{intended audience as supplied by owner or UNKNOWN; platform; aspect ratio; language; intended CTA}}
### 1.3 Narrative summary and emotional arc
{{beginning / turning point / ending, in story order}}
### 1.4 Brand and platform requirements
{{exact requirements from knowledge/everwell/ and the owner; cite file paths. No captions, subtitles, added on-screen text, watermarks or fabricated logos.}}
### 1.5 Approved settings and asset manifest references
{{model (verified?), resolution 480p, aspect ratio, asset IDs + versions}}

## 2. Script interpretation
### 2.1 Full script analysis (line by line)
For every line ID: speaker, on-screen/off-screen/narration, literal meaning, intent, delivery, emotional subtext,
what the viewer must understand, and the visual it needs. **Quote the text from the ledger; never paraphrase in
a way that could replace the line.**
{{L### ...}}
### 2.2 Claims and compliance issues
{{every product mention / claim -> claim ID and status from claims/register.json; open issues hold production}}
### 2.3 Ambiguities flagged (not guessed)
{{line ID, the question, who must answer}}

## 3. Style bible
### 3.1 Animation style bible (observed from the reference video)
{{medium, shading, proportions, texture, depth, palette, lighting, camera grammar, motion quality, expression range,
compositional habits, editing rhythm. Each item is marked OBSERVED (with frame reference) or UNKNOWN.}}
### 3.2 Reference content explicitly excluded
{{story, product, characters, dialogue, branding and shot sequence of the reference that must NOT be copied}}

## 4. Character and voice bible
### 4.1 Character identity bible (immutable)
{{per CHAR_*: approved asset IDs/versions, facial geometry, hair, silhouette, body proportions, skin tone, age
impression, signature features. These never change to simulate a product outcome.}}
### 4.2 Personality and emotional development
{{per character: personality, relationships, natural mannerisms, allowable expressions, emotional arc by scene}}
### 4.3 Appearance progression (deliberately variable states)
{{posture, energy, grooming, expression changes: when, why (story cause), how gradually}}
### 4.4 Voice and audio consistency
{{per V_*: character, accent, pitch range, cadence, pronunciation, age impression, emotional register, approved
sample (if authorized). Note: identical voice reproduction from a video generator is not guaranteed.}}

## 5. Chronological and emotional timeline
### 5.1 Chronological story timeline
{{scene order, story day/time, elapsed time, causal dependencies, flashbacks clearly marked}}
### 5.2 Wardrobe and grooming timeline
{{per character per story day: WARD_* state, accessories, grooming; same-day continuity; reasons for every change}}
### 5.3 Turning points and justified gradual changes
{{...}}

## 6. Environment and prop bible
### 6.1 Environment and location bible
{{per LOC_*: layout, furniture, entrances, windows, light direction, colours, camera geography, screen direction}}
### 6.2 Recurring props and object permanence
{{per PROP_*: where it starts, who holds it, where it ends in each scene}}
### 6.3 Changes between scenes (with reasons)

## 7. Product and claim rules
### 7.1 Product appearance and packaging bible
{{approved asset IDs; shape, scale, label layout, colours, typography, lid/seal. Invent nothing; UNKNOWN where not supplied.}}
### 7.2 Product appearance moments
{{shot IDs where the product appears, legibility requirements, label orientation}}
### 7.3 Permitted representations and prohibited implications
{{only claims marked approved_substantiated; no before/after transformations, medical recovery, rejuvenation or
body changes attributed to the product unless substantiated and cleared}}

## 8. Shot-by-shot breakdown
For **every** shot, including inserts and silent reactions, complete the mandatory specification (SOP Section 07).
The structured copy lives in `plan/shot-plan.json`; the prose here explains intent in full.
### {{S##}}: {{one-line purpose}}
- **Identity and placement:** scene, segment, previous/next shot, story day/time, location, characters + reference
  IDs, wardrobe, grooming, accessories, emotional state, starting pose, screen position, gaze target, body
  orientation, hands, props; environment layout and light direction.
- **Camera composition and movement:** shot size, height, angle, screen direction, focal subject,
  foreground/background, depth, framing, what is visible/excluded; static or motivated movement with start and end
  composition.
- **Performance, facial expressions and body language:** ordered observable actions and their physical causes;
  timing relative to dialogue; gestures, eye movements, natural micro-expressions, breathing, posture, reactions;
  supporting characters' non-speaking behaviour.
- **Physical interactions and object permanence:** how each object is picked up, held, moved and set down; where
  it is at the last frame.
- **Audio:** line IDs with exact text, speaker, delivery, intent, pauses, on/off-screen/narration, lip-sync
  expectations, ambience, sound cues, music (only if approved).
- **Timing and viewer purpose:** approximate duration from speech pacing and needed action; the new information or
  emotion this shot contributes.
- **Boundary contract:** exact first and last visual/audio state, completed action, prop state, gaze, camera
  relationship; what carries forward and what intentionally changes; the type of the next cut (reaction /
  motivated angle change / insert / scene change / continuity extension); highest-risk failure modes and
  pass/fail evidence.
- **Generation restrictions:** {{what must not appear}}

## 9. Audio direction
{{dialogue mapping by line ID, delivery, natural pauses, voice consistency, ambience by location, sound effects,
music if approved, transition audio. No added spoken copy, no captions.}}

## 10. Retention and pacing
### 10.1 Audience engagement and visual pacing
{{why each shot exists; how it advances the story and holds attention; where viewers need time to absorb a beat;
where visual variety helps without breaking continuity; evidence-linked hypotheses from knowledge/advertising/}}
### 10.2 Boredom and repetition risks
{{prolonged blank reactions, repeated identical compositions, gratuitous motion; and how the plan avoids them}}

## 11. Segment map and boundary plan
### 11.1 Script-to-shot-to-segment mapping
{{SEG## -> shots -> line IDs; every spoken line exactly once, in order}}
### 11.2 Segment-to-segment continuity
{{per boundary: planned ending state of SEG N, planned opening of SEG N+1, transition rationale. The ACTUAL
ending of approved footage (continuity/observed/) overrides this plan for sequencing.}}
### 11.3 Exact beginning and ending states
{{per segment}}
### 11.4 Duration plan
{{regular segments near ~30 s at clean boundaries; the final segment sized ONLY to its remaining lines and closing action}}
### 11.5 Reference strategy per segment
{{which approved references go with each request, and why}}

## 12. Validation and repair instructions
### 12.1 Quality-control requirements
{{expected observable outcomes per segment; acceptance criteria; link to docs/production/QC_STANDARDS.md}}
### 12.2 Known risks and disallowed artifacts
{{...}}
### 12.3 Generation restrictions (global)
{{no captions/subtitles/on-screen text/watermarks/fabricated logos; no unsupported product implications; ...}}
### 12.4 Fallback options
{{approved alternatives if a model limit blocks the plan; repair hierarchy reminders}}

## Version log
| Context version | Date | Change | Reason | Approved by |
|---|---|---|---|---|
| {{1}} | {{date}} | Initial | | |
