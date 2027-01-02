"""Claude-path prompt (OD-085). Keeps the code-compiled header, references and quoted lines, and rewrites each
shot with the plan's own place + framing, which the compiled prompt leaves out. Installed only if the request builder accepts it.
Dialogue is copied from the compiled prompt, never typed. Usage: claude_prompt.py <n> [<patches.json>]   patches = [[old, new], ...]"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from studio import Studio  # noqa: E402
from studio.revana.request import build_video_request  # noqa: E402
from studio.multimodel.bundle import sha_text  # noqa: E402

P = "__PROJECT__"
n = int(sys.argv[1])
patches = json.load(open(sys.argv[2], encoding="utf-8")) if len(sys.argv) > 2 else []
PLAN = json.loads((Path(__file__).resolve().parents[1] / "plan" / "shot-plan.json").read_text(encoding="utf-8"))
NAME = {v["character_id"]: v["character_id"].split("_", 1)[1].title() for v in PLAN["voices"]}
VDESC = {NAME[v["character_id"]]: v["description"] for v in PLAN["voices"]}
PRODUCT = ""   # how the real pack looks, in one sentence, for every shot that shows it
SAMPLES = (Path(__file__).resolve().parents[1] / "assets" / "manifest.json").read_text(encoding="utf-8")
VOICE = lambda who: (f"exactly {who}'s reference voice" if f"AST_VOICE_{who.upper()}" in SAMPLES else
                     f"exactly the same voice as {who}'s own on-screen lines in this clip ({VDESC[who]})")
EXTRA = {}   # {shot id: note}: shot notes that need no new plan version


def rewrite(pr, plan):
    shots = {s["shot_id"]: s for s in plan["shots"]}
    envs = {e["location_id"]: e for e in plan["environments"]}
    head, rest = pr.split("SHOT SEQUENCE", 1)
    body, tail = rest.split("\nAUDIO:", 1)
    title, *blocks = re.split(r"\n(?=\[S\d{3}\])", body)
    head = re.sub(r"SETTING LOC_\w+:[^\n]*\n", "", head)
    head = re.sub(r"never change the same face[^.]*\.", "same face, hair, build and clothes in every shot.", head)
    out = []
    for i, b in enumerate(blocks):
        s = shots[b[1:5]]
        c, e, perf = s["camera"], envs[s["location_id"]], s["performance"]
        txt = (f"SHOT {i + 1} [{s['shot_id']}] about {s['timing']['estimated_seconds']:.1f} s. {c['shot_size'].capitalize()}, {c['angle']}, {c['height']}. "
               f"PLACE: {e['name']}: {e['layout']}. Light: {s['environment']['light_direction']}. "
               f"IN THE PICTURE: {re.sub(r' *\[ref [^\]]*\]', '', c['framing'])}. ACTION: {', then '.join(perf['actions'])}. MOOD: {perf['expressions']}.")
        for l in s["audio"]["lines"]:
            q = next(x for x in re.findall(r'"[^"\n]+"', b) if x.strip('"') == l["text"])
            who = NAME[l["speaker"]]
            txt += (f"\n    {who} says to the lens, lips matched ({l['delivery']}): {q}" if l["presence"] == "on_screen" else
                    f"\n    {who}'s voice only, {VOICE(who)} and never another character's, {who} is not seen speaking and no mouth in the picture moves ({l['delivery']}): {q}")
            if "[bleep]" in q:
                txt += f"\n    ({who} says the plain word bleep aloud there, in the same breath.)"
        if s["audio"]["sound_cues"] != "none beyond the ambience":
            txt += f"\n    Sound: {s['audio']['sound_cues']}."
        if s["shot_id"] in EXTRA: txt += f"\n    In this shot: {EXTRA[s['shot_id']]}."
        if s["product"]["appears"] and PRODUCT:
            txt += f"\n    The product is an exact copy of its reference picture, never a redesign: {PRODUCT}"
        for r in s["generation"]["critical_instructions"]:
            txt += f"\n    In this shot: {r}."
        out.append(txt + ((f"\n    HARD CUT to " + ("a new picture in the same place: only the people and objects this next shot names." if shots[blocks[i + 1][1:5]]["location_id"] == s["location_id"] else "a completely different picture.")) if i + 1 < len(blocks) else "\n    The clip ends here, after the last word is finished."))
    tail = re.sub(r"\n- (in LOC_|whenever |people match|no implied)[^\n]*", "", tail)
    return (head + "SHOT SEQUENCE (a fast edit of separate shots; the dialogue is spoken EXACTLY as written, by the named voice, no other words, and a "
            "voice-over runs on without a pause across its cuts):\n" + "\n".join(out) + "\nAUDIO: one steady natural pace, American accents, clean close voices;" + tail
            + "\nEVERYWHERE: no bottle, box, jug or product is in the picture unless its shot names it; appliances and backgrounds carry no brand, label or "
            "readable word unless the shot asks for it; during a voice-over each picture is on screen exactly while its own words are spoken, without silent gaps; every shot appears once, in order, and never comes back; whoever speaks to the lens is on screen from the first word of the line to the last.")


with Studio() as s:
    pdir = Path(s.root) / "projects" / P / "plan"
    brief = json.load(open(pdir / "briefs" / f"SEG{n:02d}.continuity.json", encoding="utf-8"))
    base = build_video_request(s.root, P, n, brief_sha256=brief["brief_sha256"], use_override=False)
    pr = base["body"]["input"]["prompt"]
    quotes = re.findall(r'"[^"\n]{4,}"', pr.split("SHOT SEQUENCE")[1])
    pr = rewrite(pr, PLAN)
    for a, b in patches:
        assert a in pr, ("patch target missing", a[:60])
        pr = pr.replace(a, b)
    assert all(q in pr for q in quotes), "a quoted line changed"
    rec = {"brief_sha256": brief["brief_sha256"], "original_sha256": base["prompt_sha256"], "prompt": pr,
           "prompt_sha256": sha_text(pr), "result_uid": None, "accepted_by": "claude-controller",
           "reason": "Claude path: ChatGPT not used (OD-085); the plan's place and framing added to each shot"
                     + (f" and {len(patches)} controller patch(es)" if patches else ""),
           "controller_edits": [f"{a[:60]} -> {b[:60]}" for a, b in patches]}
    f = pdir / "briefs" / f"SEG{n:02d}.prompt-override.json"
    f.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    after = build_video_request(s.root, P, n, brief_sha256=brief["brief_sha256"])
    if after["conflicts"] or after["prompt_sha256"] != rec["prompt_sha256"]:
        f.unlink()
        raise SystemExit(f"REJECTED: {after['conflicts']}")
    print("installed", f.name, rec["prompt_sha256"][:12], "chars", len(pr), "estimate", after["estimate"]["credits"])
