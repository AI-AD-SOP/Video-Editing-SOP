---
name: real-artwork-on-packets
description: Muse redraws a printed packet differently in every take - put the real product picture on the packets locally (free) instead of filming again; how to do it cleanly
metadata:
  type: feedback
---

Learned on the Dewly bed sheets ad (Muse Video 2, 720p, five packets in three scents plus Fragrance Free):

- **Name each product picture by its scent in the prompt.** A short refilm of one shot does not carry those names, so its packets come out with an invented look. Use a whole-clip take for the names, and take only the wanted shot out of it.
- **Three refilms still gave wrong artwork.** Best fix, and free: keep the take with the steadiest picture and right count, and lay the real product pictures on the packets, tracked frame by frame (`projects/dewly-bed-sheets/derived/real_packets.py`).
- **Start the artwork while the packets are still moving.** Fading it in after they land shows the packet changing its print. Give the corners by eye per frame and blur the artwork along the movement.
- **A hand passing over the packets:** measure how much of each pixel is glove against the same packet without a hand, then lay the glove over the new artwork. A simple difference mask leaves see-through fingers and a pale line.
- **Scent tab misprinted:** redraw only the tab (`fix_tabs.py`). **Packet missing from the box:** copy one in, tracked (`fifth_packet.py`). **Green sky instead of blue:** shift only the pale green (`blue_sky.py`).
- **A stray packet edge at the picture's border:** a small fixed zoom on that shot.
- Say in prompts only what should be there. Compare every packet with the real picture at full size.
- Captions stay off packets, wait for the cut, and end before the closing card. Muse edits need 9:16 stated.
- Footage here is BT.601: do not convert it as bt709 in local scripts, the colours shift.

**Why:** most of the repair money in this ad went into refilming packets that a free local fix got right.
**How to apply:** for any shot where a packet's print is wrong but its place and count are right, go straight to the local artwork. Related: [[muse-product-packet-and-offer-shots]], [[repair-takes-and-packet-leaks]], [[look-at-every-shot-full-size]].
