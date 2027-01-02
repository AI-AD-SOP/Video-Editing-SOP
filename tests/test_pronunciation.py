"""OD-014 tests: the owner's pronunciation guide (SOP supplement) — deterministic spoken rendering, gating behind the
owner's approval of the script-integrity amendment, voice directives in Everwell prompts, supplement hash checks.
Offline; no provider calls."""

import json

from helpers import ROOT, StudioTestCase
from test_media_provider import FakeRevana, ProviderBase
from studio import pronunciation as P, sop
from studio.revana.prompt import compile_prompt

G = P.load_guide(ROOT)


def brief_with(lines):
    return {"phase6": {"essential": {"characters": [], "exact_dialogue": lines, "style_rules": [],
                                     "shot_sequence": [{"shot": "S01", "seconds": 5, "camera": "c", "action": "a",
                                                        "expression": "e", "lines": [l["line_id"] for l in lines]}]},
                       "supporting": {"environments": [], "audio": {"ambience": ["room tone"]}}},
            "instructions": {"transition": {}, "global": [], "segment": [], "character": {}, "environment": {},
                             "scene": {}}, "lessons": [], "prohibited_inconsistencies": []}


LINES = [{"line_id": "L001", "text": "Black garlic has S-allyl cysteine and CoQ10.", "speaker": "CHAR_A",
          "presence": "on_screen", "delivery": "warm"},
         {"line_id": "L002", "text": "My BP went from 128/79 to normal on 200mg.", "speaker": "CHAR_A",
          "presence": "on_screen", "delivery": "proud"}]


class Rendering(StudioTestCase):
    def test_guide_examples_render_exactly(self):
        cases = {"S-allyl cysteine": "ess-alley-sis-teen", "S-Allylcysteine": "ess-alley-sis-teen",   # OD-050 one word
                 "CoQ10": "co Q ten", "SAC": "S. A. C.", "200mg": "two hundred milligrams", "5 MG": "five milligrams", "70%": "seventy percent",
                 "128/79": "one twenty-eight over seventy-nine", "250 to 620": "two fifty to six twenty",
                 "90-day": "ninety-day", "1910": "nineteen-ten", "1997": "nineteen ninety-seven",
                 "68-year-old": "sixty-eight-year-old", "19 kids": "nineteen kids", "K2": "K two", "FDA": "F. D. A.",
                 "Dr. Lee": "Doctor Lee", "7 a.m.": "seven A. M.", "Prostate": "Pross-tate", "plaque": "plack",
                 "GLP-1": "G. L. P. one", "BP": "blood pressure"}
        for src, want in cases.items():
            self.assertEqual(P.render(src, G)["rendered"], want, src)

    def test_case_sensitive_abbreviations_and_no_double_full_stop(self):
        self.assertEqual(P.render("I said Ed, not ED.", G)["rendered"], "I said Ed, not E. D.")
        self.assertEqual(P.render("No statins. No amlodipine.", G)["rendered"], "No Stat-ins. No am-Low-dih-peen.")

    def test_only_if_wrong_and_backup_spellings(self):
        self.assertEqual(P.render("arteries", G)["rendered"], "arteries")
        self.assertEqual(P.render("arteries", G, include_only_if_wrong={"Arteries"})["rendered"], "Are-ter-ees")
        self.assertEqual(P.render("S-allyl cysteine", G, use_backup={"S-allyl cysteine"})["rendered"],
                         "ess-AL-il-SIS-teen")

    def test_singular_alias_keeps_singular_respelling(self):
        self.assertEqual(P.render("Take two softgels.", G)["rendered"], "Take two soft-jells.")
        self.assertEqual(P.render("so a softgel is just garlic", G)["rendered"], "so a soft-jell is just gar-lick")

    def test_ordinary_text_is_untouched(self):
        t = "Grandpa? Your front door was open."
        self.assertEqual(P.render(t, G), {"rendered": t, "substitutions": []})


class Prompt(StudioTestCase):
    def test_respelling_only_inside_quotes_and_checked(self):
        cache = {}
        pron = lambda t: cache.setdefault(t, P.render(t, G))      # noqa: E731
        pr = compile_prompt(brief_with(LINES), {"slots": []}, fmt={"aspect_ratio": "9:16", "resolution": "480p",
                                                                    "duration": 10}, pronounce=pron,
                            voice_directives=G["voice_directives"])
        self.assertEqual(pr["missing_lines"], [])
        self.assertIn('"Black gar-lick has ess-alley-sis-teen and co Q ten."', pr["prompt"])   # OD-048 garlic -> gar-lick
        self.assertIn("one twenty-eight over seventy-nine", pr["prompt"])
        self.assertNotIn("S-allyl", pr["prompt"])                    # never two versions (rule 1)
        self.assertIn("American accent", pr["prompt"])
        plain = compile_prompt(brief_with(LINES), {"slots": []}, fmt={"aspect_ratio": "9:16", "resolution": "480p",
                                                                       "duration": 10})
        self.assertIn('"Black garlic has S-allyl cysteine and CoQ10."', plain["prompt"])
        self.assertEqual(plain["missing_lines"], [])

    def test_prerecorded_narration_is_never_voiced(self):
        b = brief_with(LINES[:1])
        b["phase6"]["essential"]["narration_prerecorded"] = True
        pr = compile_prompt(b, {"slots": []}, fmt={"aspect_ratio": "9:16", "resolution": "480p", "duration": 5},
                            voice_directives=G["voice_directives"])
        self.assertIn("NOBODY speaks and there is NO voice-over", pr["prompt"])
        self.assertIn("pre-recorded, do not voice", pr["prompt"])
        self.assertNotIn("American accent", pr["prompt"])
        self.assertEqual(pr["missing_lines"], [])         # the text stays as a timing guide

    def test_line_with_inner_quotes_gets_typographic_outer_quotes(self):
        # Robert SEG12 L106: straight inner quotes inside straight outer quotes made the spoken text ambiguous
        text = 'I said, "I\'m married." And I went to my car.'
        q = [{"line_id": "L001", "text": text, "speaker": "CHAR_A", "presence": "on_screen", "delivery": "quiet"}]
        r = compile_prompt(brief_with(q), {"slots": []}, fmt={"aspect_ratio": "9:16", "resolution": "480p",
                                                              "duration": 5})
        self.assertIn("“" + text + "”", r["prompt"])
        self.assertEqual(r["missing_lines"], [])       # the gate's exact-dialogue check accepts the outer quotes
        plain = compile_prompt(brief_with(LINES[:1]), {"slots": []}, fmt={"aspect_ratio": "9:16", "resolution": "480p",
                                                                          "duration": 5})["prompt"]
        self.assertIn('"Black garlic has S-allyl cysteine and CoQ10."', plain)

    def test_previous_ending_is_history_after_a_time_jump(self):
        # Robert SEG24 review v341: the Week 1 ending read as the Week 4 opening state
        fmt = {"aspect_ratio": "9:16", "resolution": "480p", "duration": 6}
        prev = {"ending_state": {"characters": [{"character_id": "CHAR_A", "posture": "seated at breakfast"}]}}
        for cls, label in (("new_story_day", "EARLIER MOMENT, for identity only"),
                           ("time_compression", "EARLIER THE SAME DAY (keep identity and grooming"),
                           ("cut_on_action", "PREVIOUS SEGMENT ACTUALLY ENDED WITH")):
            b = brief_with(LINES[:1])
            b["previous_actual_ending"] = prev
            b["incoming_transition"] = {"classification": cls}
            text = compile_prompt(b, {"slots": []}, fmt=fmt)["prompt"]
            self.assertIn(label, text, cls)
            others = {"EARLIER MOMENT, for identity only", "EARLIER THE SAME DAY", "PREVIOUS SEGMENT ACTUALLY ENDED WITH"}
            for o in others - {label.split(" (")[0]} - {label}:
                self.assertNotIn(o, text, cls)

    def test_same_day_same_clothes_keeps_the_wardrobe(self):
        # Robert SEG26 review v398: later the same night, still dressed from the night out
        fmt = {"aspect_ratio": "9:16", "resolution": "480p", "duration": 6}
        prev = {"ending_state": {"characters": [{"character_id": "CHAR_A", "wardrobe_state_id": {"value": "W1"}}]}}
        b = brief_with(LINES[:1])
        b["previous_actual_ending"] = prev
        b["incoming_transition"] = {"classification": "new_location", "story_time": "later the same day"}
        b["required_next_opening"] = {"characters": {"CHAR_A": {"wardrobe_state_id": "W1"}}}
        text = compile_prompt(b, {"slots": []}, fmt=fmt)["prompt"]
        self.assertIn("EARLIER THE SAME DAY (keep identity, grooming and wardrobe", text)
        b["required_next_opening"] = {"characters": {"CHAR_A": {"wardrobe_state_id": "W2"}}}
        text = compile_prompt(b, {"slots": []}, fmt=fmt)["prompt"]
        self.assertIn("EARLIER THE SAME DAY (keep identity and grooming; never keep its wardrobe", text)

    def test_single_shot_request_never_invites_cuts(self):
        # Robert SEG09 v3: an unplanned extra shot appeared inside one planned shot
        fmt = {"aspect_ratio": "9:16", "resolution": "480p", "duration": 6}
        one = compile_prompt(brief_with(LINES[:1]), {"slots": []}, fmt=fmt)["prompt"]
        self.assertIn("one single continuous shot with no cuts", one)
        self.assertNotIn("hard cuts between them", one)
        b = brief_with(LINES[:1])
        b["phase6"]["essential"]["shot_sequence"].append(dict(b["phase6"]["essential"]["shot_sequence"][0], shot="S02",
                                                              lines=[]))
        two = compile_prompt(b, {"slots": []}, fmt=fmt)["prompt"]
        self.assertIn("hard cuts between them", two)


class RequestGating(ProviderBase):
    def everwell(self, p):
        f = self.root / "projects" / p / "project.json"
        d = json.loads(f.read_text(encoding="utf-8"))
        d["brand"] = "everwell"
        f.write_text(json.dumps(d), encoding="utf-8")

    def decisions(self, flag):
        d = json.loads((ROOT / "config" / "owner_decisions.json").read_text(encoding="utf-8"))
        for x in d["decisions"]:
            if x["id"] == "OD-014":
                x["respelling_in_dialogue_prompts"] = flag
        (self.root / "config" / "owner_decisions.json").write_text(json.dumps(d), encoding="utf-8")

    def test_directives_for_everwell_and_respelling_only_after_owner_approval(self):
        from studio.revana.request import build_video_request
        p = self.ready("pr")
        b = self.brief(p, 1, self.provider(FakeRevana(self.root)))
        r = build_video_request(self.root, p, 1, brief_sha256=b["brief_sha256"])
        self.assertNotIn("American accent", r["body"]["input"]["prompt"])       # not an Everwell project
        self.everwell(p)
        self.decisions("awaiting_owner_approval_of_rule_text")
        r = build_video_request(self.root, p, 1, brief_sha256=b["brief_sha256"])
        self.assertIn("American accent", r["body"]["input"]["prompt"])
        self.assertEqual(r["pronunciation"]["renderings"], {})            # respelling waits for the owner
        self.assertFalse(P.respelling_enabled(self.root))
        self.decisions("approved")
        self.assertTrue(P.respelling_enabled(self.root))
        r = build_video_request(self.root, p, 1, brief_sha256=b["brief_sha256"])
        self.assertFalse([c for c in r["conflicts"] if "exact dialogue" in c])


class SopSupplement(StudioTestCase):
    def test_supplement_hash_is_verified_with_the_sop(self):
        reg = json.loads((self.root / "config" / "sop.json").read_text(encoding="utf-8"))
        (self.root / "sop" / "supplements").mkdir(parents=True)
        f = self.root / "sop" / "supplements" / "guide.pdf"
        f.write_bytes(b"SYNTHETIC GUIDE")
        import hashlib
        reg["supplements"] = [{"id": "g", "title": "Guide", "path": "sop/supplements/guide.pdf",
                               "sha256": hashlib.sha256(b"SYNTHETIC GUIDE").hexdigest()}]
        (self.root / "config" / "sop.json").write_text(json.dumps(reg), encoding="utf-8")
        self.assertEqual(sop.verify_active(self.root)["supplements"][0]["id"], "g")
        f.write_bytes(b"EDITED")
        with self.assertRaises(sop.SopIntegrityError) as e:
            sop.verify_active(self.root)
        self.assertEqual(e.exception.code, "SOP_SUPPLEMENT_CHANGED")

    def test_real_guide_copy_matches_its_registered_hash(self):
        a = sop.verify_active(ROOT)
        self.assertEqual(a["supplements"][0]["id"], "everwell-voice-pronunciation-guide")


class PromptAudio(StudioTestCase):
    def test_audio_line_uses_only_the_printed_shots_ambience(self):
        b = brief_with(LINES[:1])
        b["phase6"]["supporting"].setdefault("audio", {})["ambience"] = ["crowd roar", "muffled as we reach Jordan"]
        for x in b["phase6"]["essential"]["shot_sequence"]:
            x["ambience"] = "crowd roar"
        pr = compile_prompt(b, {"slots": []}, fmt={"aspect_ratio": "9:16", "resolution": "480p", "duration": 5})
        self.assertIn("AUDIO: crowd roar.", pr["prompt"])
        self.assertNotIn("Jordan", pr["prompt"].split("AUDIO:")[1].split("\n")[0])
