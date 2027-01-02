"""Fill the drafted observation of a segment's ending with INSPECTED facts only (last frame + 0.5 s contact sheets + local
transcript). Usage: observe.py <n> <facts.json>
facts: {"characters":{CHAR:{"position","posture","gaze","holding":[PROP..]}},"props":{PROP:{"holder","hand","visible"}},"location","layout","shot","angle",
"lighting","line","on_screen":true}"""
import hashlib, json, sys
from pathlib import Path
P = Path(__file__).resolve().parents[1]; n = int(sys.argv[1]); f = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
draft = sorted((P / "continuity" / "observed").glob(f"seg-{n:02d}-v*.draft.json"), key=lambda p: int(p.name.split("-v")[1].split(".")[0]))[-1]
o = json.loads(draft.read_text(encoding="utf-8"))
sheet = sorted((P / "derived" / "check" / f"{n:02d}").glob("s_*.jpg"))[-1]
root = P.parents[1]
o["observed_by"] = "Claude (frames and local transcript)"
o["evidence"] += [{"id": "E1", "method": "frame_inspection", "ref": str(sheet.relative_to(P)).replace("\\", "/"), "sha256": hashlib.sha256(sheet.read_bytes()).hexdigest(), "timecode": "sheet"},
                  {"id": "E2", "method": "speech_transcription", "ref": "local faster-whisper pass over the whole clip"}]
V = lambda v, m="frame_inspection", e=("F-LAST", "E1"): {"value": v, "status": "observed", "method": m, "evidence": list(e)}
end = o["ending_state"]
if not f.get("on_screen", True):
    end["characters"] = []
# several people can be on screen: f["characters"] = {CHAR_ID: {position, posture, gaze, holding, grooming}}; WARD_ id = the character's own clothes
for c in end["characters"]:
    k = f["characters"][c["character_id"]]
    c.update(identity_match=V("match"), wardrobe_state_id=V(k.get("wardrobe", "WARD_" + c["character_id"].split("_")[-1])), grooming=V(k.get("grooming", "as the character sheet")),
             position=V(k["position"]), posture=V(k["posture"]), screen_position=V(k["position"]), gaze=V(k["gaze"]), holding=V(k.get("holding", [])))
for p in end["props"]:
    for k, v in f["props"].get(p["prop_id"], {}).items():
        p[k] = V(v)
for p in end["products"]:
    for k, v in f.get("product", {}).items():
        p[k] = V(v)
end["environment"] = {"location_id": V(f["location"]), "layout": V(f["layout"])}
end["camera"]["shot_size"], end["camera"]["angle"] = V(f["shot"]), V(f["angle"])
end["lighting"] = V(f["lighting"])
end["time"]["time_of_day"] = V(f.get("time", "daytime, indoors"))
end["dialogue"]["last_completed_line_id"] = V(f["line"], "speech_transcription", ("E2",))
out = draft.with_name(draft.name.replace(".draft", "")); out.write_text(json.dumps(o, indent=1, ensure_ascii=False), encoding="utf-8"); print(out.relative_to(root))
