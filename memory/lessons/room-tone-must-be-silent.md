---
name: room-tone-must-be-silent
description: "Before using any stretch as room tone under a splice, transcribe/measure it; a \"quiet\" span picked by time once carried faint words (ghost voice overlay)"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-21T01:18:11.452Z
---

Treelot clip 8 v11/v12 (2026-12-19): the room tone mixed under a rebuilt "spice rack has" was taken from 9.0-10.0 s, which held "dose you need" at -6 dB, so a ghost voice played under the line; the owner kept hearing a second voice.

**Why:** after earlier edits shifted the timeline, old "silent" times no longer pointed at silence.

**How to apply:** pick room tone only from a span re-measured in the CURRENT source file (20 ms RMS at room level the whole way, e.g. -36..-40 dB) and run one transcript window over it; never reuse room-tone times from an earlier version. Related: [[retime-picture-with-sound]], [[common-words-can-misrender]].

**Looped room tone stutters (Dewly bed sheets ad):** a 0.15 s "quiet" piece that held the tail of a hiss was looped under a pasted word and repeated four times over it. Look at the spectrogram of the finished splice, not only the transcript: every word was recognised while it sounded bad. Measure the loudest 10 ms of the tone, and play it forward then backward instead of looping it.

**Before pasting in one word:** look in the earlier takes for the whole line said in one breath by the same character, and use that over hands-only shots. Also check the word before the splice: a take cut exactly at the shot boundary can lose its last consonant ("touch" without "ch"). Recipe: `projects/dewly-bed-sheets/derived/last_fix.py`.
