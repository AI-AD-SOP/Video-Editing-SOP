---
name: captions-after-final-assembly
description: "Owner workflow (2026-12-21): when the owner drops the final assembled ad into the folder, burn captions matching the project's reference video"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-21T05:24:37.774Z
---

Owner (2026-12-21, approved wording): after the final assembled ad is dropped into the folder, captions go onto it in the reference video's style. Written into docs/production/CHAT_FIRST_WORKFLOW.md ("Final assembled ad → captions") + CHANGELOG.

**Why:** the owner wants every finished ad captioned the same way as its reference ad, without having to ask.

**How to apply:** reference = `projects/<p>/inputs/ref video.mp4` (treelot: white bold on a translucent dark box, ~79% down, short one/two-line phrases, no closing full stops/commas, keep ?/!). Text = locked script words; timing = local Whisper on the final ad; drop words the owner removed in editing (treelot: 'has' in L040); check every spoken line is covered; output `<Ad name> - captions.mp4` next to the ad. Tool: projects/everwell-black-treelot/derived/final-captions/. Related: [[follow-script-visual-cues-exactly]].

**Word-highlight style (factory ad, 2026-12-22):** white Montserrat capitals, red rounded box on the spoken word:
`projects/everwell-black-factory/derived/final-captions/styled.py` (font: CapCut's own Montserrat-Bold in its cache folder).
No commas are shown, so a card must break at every comma: "not regular CoQ10 | ubiquinol", "not 30 days | 90".

**Clean white style (Water's Perfect, 2026-12-25):** Inter SemiBold 60 px at 1080x1920, thin white outline to match the weight, soft
blurred shadow, no box, centred at 80% height, normal punctuation. Recipe:
`projects/everwell-black-pool-seedance/derived/final-captions/`. Time the words clip by clip (one long file smears the times) and
divide the cards by hand in `cards.txt`: automatic splits cut names ("Dr. | Patel").
