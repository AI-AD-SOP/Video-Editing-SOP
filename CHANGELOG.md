# CHANGELOG

Every change to the system, newest first. What each entry needs: `.claude/rules/change-control.md`.

## 2026-12-29: all clips first, one review at the end (OD-082)
- After the character sheet, Claude makes, checks and approves every clip without stopping; the person reviews the full set at the end. One
  clip at a time only on request. The start message in Guide 2 now gives the permission.
- Clips are about 30 seconds and only the last may be shorter. The plan check refuses shorter ones (`SEGMENT_UNDER_TARGET`,
  `min_segment_seconds` in `config/settings.json`).
- Protected rule `.claude/rules/approval-gates.md`, first line, changed with the owner's approval: a segment may also be approved by Claude
  after its full check, when the owner's recorded message for that ad allows it.

## 2026-12-28: voice tool, Atria videos, claims in one step (OD-081)
- `tools/voice_convert.py`: Seed-VC gives a recording another voice, on the computer and for free; part of the setup on Windows and Mac.
- Claude fetches a reference video from an Atria link when the person can't, and says so when it can't either.
- `studio claims clear-all <project>`: one typed code confirms every open claim and writes the sign-off record (was one command per claim).

## 2026-12-25: first public version
- One clip at a time, a suggested video model the person approves (OD-080), Muse and Seedance on Revana, Ponytail in every chat.
- Decisions, changes and notes about single ads are not part of this copy.
