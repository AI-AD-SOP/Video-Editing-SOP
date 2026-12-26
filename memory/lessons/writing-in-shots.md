---
name: writing-in-shots
description: handwriting in AI video - reference pictures leak their words, edit mode garbles letters; wipe the sheet and draw the words with code
metadata:
  type: feedback
---

A picture attached for an object that carries writing puts its words into later writing shots (a note's old title was rewritten in the next clip). Edit mode replaces written words letter by letter and garbles them, and it can turn gray hair brown.

**Why:** a clip needed 378 credits of edits and a free repair to get four short handwritten notes right.

**How to apply:**
- Attach a picture with writing only to the shot that should show exactly that writing; otherwise crop the writing off.
- For readable notes on a still sheet: wipe the ink along the ruled lines and draw the words with a handwriting font at the sheet's slope (recipe: `projects/everwell-black-pool-seedance/derived/fix10.py`). Fill from the frame where the hand has left the sheet; never copy from pen or ink pixels.
- From a paid edit take only the changed region (glasses, phone) and lay it over the original; check that the edit cuts on the same frame, it can be one or two frames late.
- Accessories such as glasses are a critical line in every shot where the face shows, not only in the first.

Related: [[edit-mode-changes-lips]], [[returning-prop-needs-a-picture]], [[scene-rules-leak-into-shots]]
