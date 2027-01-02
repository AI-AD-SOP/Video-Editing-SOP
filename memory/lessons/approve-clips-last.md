---
name: approve-clips-last
description: Owner 2027-01-01 - every ad: approve no clip until the joined, full ad has been watched and is clean, so nothing is locked and no unlock command is needed
metadata:
  type: feedback
---

Every ad: keep all clips unapproved while filming, repairing, joining and watching. Approve them all in order only when the joined ad has no known flaw, right before showing the finished videos.

**Why:** an approved clip is locked and only the owner can unlock it (`studio reopen-many`). The owner does not want to be asked for unlocks.
**How to apply:** the code allows repairs of any clip while the others are unapproved (OD-088, when the owner's recorded message says to make all the clips first). Record each clip's checks and ending as usual, but do not run `studio review approve --delegated` yet. A voice sample or room frame can only be cut from an approved clip: film without it, or approve just that one clip after checking it very carefully. Edits the owner asks for after seeing the finished videos still need one unlock command. Never run the unlock command or weaken the lock. Refines [[repair-all-clips-together]]; see also [[standard-fast-process]].
