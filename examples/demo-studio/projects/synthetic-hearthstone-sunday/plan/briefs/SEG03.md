# Segment brief SEG03 (plan v5)

plan_sha256: dd5f23631949d16a059c220b8d46183a6fbadb1d6cb21f9c11b6139ca898038a  
status: **UNVERIFIED_PROVIDER** · provider profile: unverified (verified: False) · essential size: 10158 chars

## ESSENTIAL

Segment: 8.0s · FINAL · single_request · 9:16 480p

### Exact dialogue (verbatim, in order; no other speech)
- L016 CHAR_NARRATOR [narration; warm, unhurried narrator; no hard sell]: “Hearthstone Tea. Some rituals are worth keeping.”
- L017 CHAR_NARRATOR [narration; clear, friendly call to action; no urgency]: “Find your tin at hearthstone tea dot example.”

### Characters and identity
- **Maya** (CHAR_MAYA) refs AST_CHARSHEET_V1; never change: face, eyes, skin tone and mole; height relative to Otis; gold hoops; voice: warm mid-range female voice, natural conversational pace, light humour
- **Otis** (CHAR_OTIS) refs AST_CHARSHEET_V1; never change: face shape and smile lines; glasses; height and stoop; voice: soft, slightly gravelly older male voice, slower pace, dry humour

### Wardrobe now
- CHAR_MAYA: light-wash denim jacket over a navy-and-white striped top, black trousers; gold hoops
- CHAR_OTIS: the same heather-grey cardigan (his habit) over a pale blue collared shirt, dark brown trousers; wire glasses

### Start state
- own first frame: both already seated at the table with full cups, tin at the front-right corner (not seeded from SEG02's last frame)
- must match previous: Day 8 wardrobe and grooming; identities; kitchen layout and bright light; screen sides; the violet cup is the same Day 1 cup; the new tin at the front-right corner of the table
- Phase 7: the ACCEPTED observed ending of the previous segment overrides this plan

### Shot sequence (one continuous generation; internal cuts as listed)
- **S14** ~4.0s · medium two-shot, three-quarter diagonal from the front-left (same as S05), seated eye level, static (medium two-shot → medium two-shot) · seated with full cups → cups lift → first sip begins · expression: relaxed smiles · lines L016 · then audio_bridge
  - S14 only — critical: the same violet cup as Day 1
  - S14 only — critical: no lip movement during narration
  - S14 only — prohibited: no product claims
  - S14 only — prohibited: no text
- **S15** ~4.0s · close shot, table level, table height, motivated (tin slightly soft → tin sharp) · focus on the couple → focus pulls to the tin → tin sharp; 1 s hold · expression: soft smiles (background) · lines L017 · then end
  - S15 only — critical: the tin must match AST_PRODUCT_V1 exactly, label legible
  - S15 only — critical: end 1 s after the line
  - S15 only — prohibited: no label redesign
  - S15 only — prohibited: no on-screen URL or added text
  - S15 only — prohibited: no extra time after 1 s

### End state
- tin in sharp focus, couple soft behind, 1 s hold after L017

### Instructions: global (universal, brand, project)
- [prohibited, mandatory] no captions, subtitles, watermarks or added on-screen text
- [prohibited, mandatory] no dialogue other than the exact scripted lines, in order
- [prohibited, mandatory] no implied product effects, benefit claims or before/after transformation imagery
- [prohibited] no crying sounds, no sobbing, no music swell (restrained emotion)
- [prohibited, mandatory] no redesign or invented label text
- [prohibited, mandatory] no benefit claims or implied effects
- [prohibited, mandatory] no before/after or transformation imagery
- [critical] identical style in all three segments
- [critical] same kitchen layout on Day 1 and Day 8
- [critical] characters must match AST_CHARSHEET_V1
- [critical] no style drift toward 3D or photoreal

### Instructions: whole segment
- [critical] Day 8 wardrobe: Maya light denim jacket over navy-white striped top; Otis grey cardigan over pale blue shirt

### Instructions: character CHAR_MAYA (wherever the character appears)
- [critical] Maya must match AST_CHARSHEET_V1 exactly (face, hair, proportions)
- [critical] face, eyes, skin tone and mole
- [critical] height relative to Otis
- [critical] gold hoops

### Instructions: character CHAR_OTIS (wherever the character appears)
- [critical] Otis must match AST_CHARSHEET_V1 exactly (face, hair, proportions)
- [critical] face shape and smile lines
- [critical] glasses
- [critical] height and stoop

### Instructions: environment LOC_KITCHEN (wherever the location is used)
- [critical] layout identical on Day 1 and Day 8
- [critical] window always back-left
- [critical] the shelf stays above the counter

### Instructions: transition S13->S14 only
- [critical] elliptical cut: segment 3 opens on its own planned first frame, tin already at the front-right corner

(Shot-only instructions are listed under each shot in the sequence above.)

### Product: REQUIRED: AST_PRODUCT_V1
- label turned toward camera (at least three-quarter) whenever the tin is visible; fully legible in S15
- Maya carries it level in two hands
- never opened on camera (contents unknown)

### Style rules
- identical style in all three segments
- same kitchen layout on Day 1 and Day 8
- characters must match AST_CHARSHEET_V1
- no style drift toward 3D or photoreal

### Reference assets: AST_CHARSHEET_V1, AST_PRODUCT_V1

### QC criteria
- no lip sync on narration
- no padding
- product accuracy
- visual rhyme with S05

## SUPPORTING

### Environment
- LOC_KITCHEN: doorway on the left wall; small square wooden table centre; counter and stove along the right wall with an open shelf above; window on the back wall, left of centre · light: back-left window (sun); no practical lamps · ambience: fridge hum, distant clock tick

- previous context: Otis smiling and nodding
- next context: advertisement ends here

### Knowledge used
- CP-00004 Visualise the script's story spine
- CP-00018 Hold the payoff, not the clarity
- CP-00020 Show the product clearly, in short repeated moments
- CP-00021 In-scene branding over hard packshot cuts
- CP-00028 End on one clear, readable next step
- CP-00029 A brief resolution image before the brand moment
- LES-000001 SYNTHETIC: restate wardrobe in every segment
