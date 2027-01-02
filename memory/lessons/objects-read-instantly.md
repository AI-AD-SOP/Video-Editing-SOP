---
name: objects-read-instantly
description: "Owner wants every object instantly recognisable (garlic not chips, orange Rx bottles for \"medicine\") and science visuals that make physical sense"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-06T18:18:32.868Z
---

Owner FB-000090 (2026-12-06, everwell-black-eli5 SEG02): pale garlic slices read as "chips"; plain white bottles didn't read as medicine (use orange prescription bottles); signal dots floating above an artery then flying into its open end makes no physical sense.

**Why:** the plan's own wording caused it ("pale grey limp slices", "a cloud of dots above the artery"), and Seedance renders exactly that.

**How to apply:** when planning, describe objects by their most recognisable silhouette (teardrop cloves with pointed tips + a papery bulb; orange translucent Rx bottle with white cap). For body/science diagrams, show the mechanism where it really happens (the lining makes the signal inside the wall), not decorative particles flying around. Related: [[motivation-and-emotional-logic]], [[props-and-build-consistency]].

Seedance note (SEG02 RP-000358/362): asking for lights "inside the wall" or "under the skin" of a tube made it draw a cut-away window both times, and an attached frame showing an open tube end gets copied. Negative wording ("no open end") does not stop it. To avoid a cut-away, keep open-end frames out of the references and put the glow ON the outer surface. Re-splicing (`studio inspect resplice --from-seconds`) is a free way to fix the timing of a to-end repair that ran long. It places the later part at the window START, so it drops the earlier shots; to keep an earlier shot and take only a later shot from a repair, use `studio inspect composite --piece V:a:b --piece W:b:c`.

SEG03 (2026-12-06): "white two-piece capsule" rendered as a lidded box/tin; describing it as "a long smooth pill shape with two rounded ends, two half-shells" fixed it. A framed photo of "his younger self" came out as an old white-haired man with a "1" on his shirt; name the young features (dark hair, no glasses, plain shirt) and frame so every head fits.
