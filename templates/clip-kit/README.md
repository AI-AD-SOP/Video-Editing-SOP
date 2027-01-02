# Clip kit

The scripts that made the fast process (OD-084) fast. They only call the studio's own commands, so the gate, the budget guard, the
approval rules and the checks all still apply. Copy them into a new ad once:

```bash
p=<project>; name="<Ad name>"; model=<video model id from config/providers/revana.json>
d=projects/$p/derived; mkdir -p $d/log $d/work $d/check $d/facts $d/final/out; cp -r templates/clip-kit/* $d/; rm $d/README.md
sed -i "s/__PROJECT__/$p/g; s/__MODEL__/$model/g; s/__AD__/$name/g" $d/*.py $d/*.sh $d/final/*.py
```

On a Mac: `sed -i ''` instead of `sed -i`, and the font path in `check.sh` and `strip.sh` must be a font on that computer. The kit was
only tested on Windows.

| Step | Script |
|---|---|
| New plan version: rebuild (`plan/run.sh` and `plan/build_plan.py` are written per ad), record, briefs, bundles | `newver.sh <version> "<note>"` |
| Reviews recorded, plan ready, brief, prompt, gate | `nextclip.sh <version> <clip>` |
| All of that, then make the clip and check it | `go.sh <version> <clip>` |
| All checks on the newest version of a clip | `check.sh <clip>` |
| Repair: free re-cut | `recut.py`, then it registers itself (`register_local.py`) |
| Repair: one silent shot, picture only | `fix_shot.sh` |
| Repair: film one stretch again | `retake.sh` |
| Sound: speech take, other voice, same-voice check | `tts.py`, `revoice.py`, `spk.py`, `voice.py`; whole joined ad line by line: `voice_audit.py` |
| Record what was seen, join into the clip, ending, approval under the delegation | `pass_qc.py`, `trans.py`, `finish.sh`, or `accept.sh` for all |
| Cut a character's voice sample from an approved clip | `voice_ref.py` |
| Finished videos: join, word times, captions | `final/post.py <hook> join`, `words`, `burn` (settings in `final/config.json`, described at its top) |

Before the first clip, fill in `PRODUCT` in `claude_prompt.py` (how the real pack looks) and add shot notes to `EXTRA` when a shot needs
one. In `final/post.py` and `final/captions.py`, set the caption look to the reference video's and check the line ids of the hooks.
The scripts are set up for 720p (720x1280). For another size, search the kit for `720` and change those places.
Every script says how to use it in its first lines.
