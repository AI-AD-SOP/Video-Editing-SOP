---
name: muse-product-packet-and-offer-shots
description: Muse Video 2 ads with a printed packet - how to keep the packet, counts, voices and washers right, and which repair works first
metadata:
  type: feedback
---

Learned on the Dewly laundry ad (8 clips, 3 hooks, Muse Video 2, 720p):

- **Packet redesigned (wrong shape, colour, load count) in a shot without lips:** use a picture-only edit of that shot with the packet described in words (flat pouch, straight edges, tabs, flag badge, the exact number). It keeps people and movement. Filming the shot again often changes the person or the number of packets.
- **A failed edit cannot be repeated:** edit the neighbouring correct shot and the wrong one together (wider interval) and say "the same packets as in the first shot".
- **A normal repair retake uses a shorter automatic prompt** without the packet description and camera wording, and redrew every packet with an invented design. For packet shots do not use it: keep the first take's picture, take only the correct speech from the retake (local re-cut), then fix colours with one picture-only edit that names each packet by place and colour (worked first time, two shots in one edit).
- **Scent colours swap when many packets are in one box:** say per scent which colours it always has and never has, already in the first prompt.
- **Counts (buy 3 get 2):** say what stands there on the first frame and how many stand at the end.
- **Turquoise instead of blue on the packet:** a colour table on that shot is free.
- **Small misprint at the edge:** a slight zoom in the final edit hides it for free; a caption does not.
- **Voice of someone off screen drifts:** convert the line to the approved voice sample (free), then compare the match again.
- **Long lines repeat their last words or an earlier picture:** film only that shot again; line up the shot boundary with the line first, so the price stays small.
- Say "no brand logo" for washers; say "no gloves", "mouth closed" per shot.
- **Final edit:** level the clips to each other, move captions off signs and packets, and reuse the word times of another version when the listener stops early.

**Why:** most of the repair money went into packets and counts.
**How to apply:** put the packet wording into the first prompt of every product shot, and choose the repair from this list. Related: [[talking-shots-never-picture-only-edit]], [[fix-by-editing-the-shot]], [[one-locked-voice-per-character]].

**One wrong packet beside a correct twin (free fix):** lay the correct packet from the same frame over the wrong one, tracked frame by frame, with the box edge found per frame, gloves kept in front and blur matched to the camera. Recipe: `projects/dewly-little-sheets/derived/fix_packet.py`. Start the cover at the first frame where the wrong label can be read, including the last frames of the shot before and the first of the shot after.

**Check short words alone:** a transcript of the whole clip can "correct" a wrong word from context (it printed "Calming" where the voice said "I mean"). Transcribe the first words of every line again in a 2 s window of their own. An earlier take of the same line, spliced in silence under a hands-only shot, fixes it for free.
