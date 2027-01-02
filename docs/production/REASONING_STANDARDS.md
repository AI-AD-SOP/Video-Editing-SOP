# Production reasoning standards

Source: SOP v2.0 Sections 01, 04, 05, 07, 08, 09, 11 and Appendix A.
Each standard is split into **objectively testable** rules (deterministic code, `method: deterministic`) and
**judgment** rules (AI or human, `method: ai_judgment` / `human`). Judgment results are evidence-linked opinions,
never presented as certainty, and they never replace owner approval.

| Domain | Objectively testable (code) | Judgment (AI/human) |
|---|---|---|
| **Temporal logic** | Story day never decreases without `flashback: true`. A new day has a `day_change_cue`. The next segment starts on the line after the last line actually spoken. | Elapsed time is plausible; flashbacks are readable to a viewer; no one reacts to an event before it happens. |
| **Physical logic** | A held prop persists to the next shot of the same moment unless an intentional change records how it was put down. Every shot has `object_handling`. | Hands grip objects plausibly; weight and motion look real; no impossible simultaneous actions. |
| **Spatial consistency** | Location changes within a moment need a reason. `screen_direction` and `environment.layout` are recorded per shot. | Screen-direction axis respected; entrances and exits consistent; positions and light direction match the environment bible. |
| **Character identity** | Every character in a shot references an approved, hash-current identity asset. Derived assets come from an approved parent. | Face, hair, silhouette, proportions, skin tone and age impression match the approved sheet with no drift. |
| **Character behaviour** | Every shot states `purpose`, `new_information`, performance fields and supporting behaviour. | Reactions are appropriate to what was said or seen; mannerisms are consistent; no blank prolonged reactions. |
| **Emotional appropriateness** | Emotional state recorded per character per shot. | Progression is supported by preceding events; no unmotivated mood swings. |
| **Cause and effect** | (structure only: `actions[]` ordered with stated causes) | Each action has a visible cause; effects follow causes; nothing is reset. |
| **Wardrobe continuity** | Same continuous scene: wardrobe changes are BLOCKED unless planned with a reason. New day, same outfit: questioned (MINOR). Observed wardrobe of the accepted ending must match the plan in a continuous moment. | Whether a new day plausibly calls for a change; accessory, grooming and makeup consistency in the actual frames. |
| **Dialogue assignment** | Every spoken line exactly once, in order, exact text, correct speaker; stage directions are never spoken; speaking characters have a voice ID; ambiguous lines block. | Delivery matches intent; lip sync matches the visible speaker; voice identity is stable. |
| **Object permanence** | As in physical logic, plus observed `held_objects` and `props[]` carried into the next plan. | Objects don't appear, vanish or change in the actual footage. |
| **Cinematic continuity** | Each shot declares its transition type (reaction / motivated angle change / insert / scene change / continuity extension / end). Motivated movement needs a motivation. | Cuts are intentional; no unexplained zooms, camera teleports or jump cuts; consistent with the reference style. |
| **Audience engagement** | Shots without a real purpose are blocked; dialogue can't be crammed into too-short shots; the final segment can't be padded. | The hook is clear; pacing gives important beats time; variety without arbitrary rapid cuts; no visual boredom or repetitive compositions. |
| **Product accuracy** | A product shot references an approved packaging asset. Unknown product facts stay `unknown`. | The label isn't distorted or mirrored; geometry, colours and typography match the approved image. |
| **Truthful advertising** | Any claim not `approved_substantiated` blocks the affected production. A claim-accuracy QC failure of any severity forces repair (it can't be waived). | No implied health outcome, before/after, rejuvenation or medical recovery; no fake testimonials or urgency. |
| **Script immutability** | Ledger locked and hash-bound to the registered script; plan text must equal ledger text. | The generated audio says exactly the line (ASR plus listening; ambiguous evidence goes to the owner). |

## Worked rules (from the SOP and owner examples)
- A new day **may** require a wardrobe change. The validator questions an unchanged outfit, and the story decides.
- Consecutive moments in the same scene **require** the same wardrobe unless a change is planned and motivated.
- An object held in one shot must not inexplicably disappear in the next.
- Characters must not react to events before they occur (temporal and cause-effect judgment).
- Physical identity stays constant. Posture, expression, grooming and behaviour change only gradually and with
  narrative motivation.
- Visual transformations must not imply unsupported health benefits or fabricated product results.
- Camera cuts must be intentional and cinematographically coherent.
- The final script must remain unchanged, always.

## Recording judgments
A judgment finding must record:
- the shot or segment ID,
- the evidence (frame/timecode or plan reference),
- severity (BLOCKER/MAJOR/MINOR),
- `method` (ai_judgment or human),
- what was **not** inspected.

If a reviewer could not inspect audio or video, the status is `UNVERIFIED` or `REQUIRES_HUMAN_INSPECTION`,
never PASS.
