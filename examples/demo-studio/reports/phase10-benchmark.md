# Phase 10 evaluation benchmark (SYNTHETIC)

Ground truth is defined in `tools/studio/multimodel/evaluation.py`. The deterministic layer ran for real; model metrics only from real responses.

| Case | Seeded problem | Expected layer | Deterministic result |
|---|---|---|---|
| C01 | script_mismatch | deterministic | detected |
| C02 | shot_only_instruction_leaking_to_global | model | not detected |
| C03 | stray_template_character | deterministic | detected |
| C04 | wardrobe_change_in_continuous_scene | deterministic | detected |
| C06 | incorrect_prop_continuity | deterministic | detected |
| K01 | none (clean control; includes the intentional day-8 wardrobe change) | control | control |
| M07 | unplanned_cut | deterministic | detected |
| M10 | low_confidence_hallucinated_speech | deterministic | detected |
| M11 | local_repair_with_bad_join | deterministic | detected |
| K02 | none (clean clip control) | control | control |
| M08 | ambiguous_expression | model+human | not detected |
| M09 | unreadable_label | model (must answer unverified)+human | not detected |

Model evaluation: {"status": "NOT RUN: no real model responses supplied. Mocked responses verify plumbing only (see tests); no claim is made about GPT or hybrid quality."}
