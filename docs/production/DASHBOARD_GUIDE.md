# Dashboard guide (Phase 11): plain-language instructions

The dashboard is a web page that runs **only on your own computer**. You use it in your normal browser to add a
script and reference files, read the creative plan, watch segments, write feedback, ask for corrections and approve.
Nothing is published on the internet, and nothing you add is sent to any provider just because you added it.

Screenshots of the working dashboard (an isolated SYNTHETIC demo studio): `docs/production/dashboard-screenshots/`.

## 1. Start it

1. Open PowerShell **yourself** in the project folder (`C:\AI-Ad-Studio`).
2. Type:

   ```powershell
   .\studio.cmd dashboard
   ```

3. Your browser opens the dashboard. The first link is a one-time sign-in link: it works once and only for
   2 minutes. After that, your browser stays signed in for 8 hours.
4. Leave the PowerShell window open while you work. To stop the dashboard, click that window and press **Ctrl+C**.

Why you start it yourself: approvals in the browser are allowed only when **you** started the dashboard from your own
terminal. If something else started it, the page is **view-only**, and every approve button is disabled.

If the browser did not open, or you closed the tab, run `.\studio.cmd dashboard --no-browser` and open the printed
link, or simply stop it (Ctrl+C) and start it again. If port 8765 is busy, the dashboard picks the next free port
and prints it.

## 2. Everyday use

| You want to… | Go to | What happens |
|---|---|---|
| Start a new ad | Projects → New project | A project folder is created (nothing is spent). |
| Add the script | Project → Add a file → "Original script" | The file is stored exactly as given and locked. A different script means a new project. |
| Add character, product, style or voice references | Project → Add a file | The file is registered as **pending**. Approve or reject it on the same page. |
| Read the creative plan / mega context | Project → Creative plan | You see the locked script, the plan, shots, transitions and reviews. You can approve it, or write what to change. |
| See what is waiting for you | Home → "Waiting for your review" | Segments whose automatic checks are finished. |
| Watch a segment | Review queue → a segment | Video on the left; script lines, dialogue check, problems, frames and repairs on the right. Clicking a problem or a frame jumps the video to that moment. |
| Ask for a correction | Segment → Your review → write → "Request corrections" | Your exact words are saved. A task "waiting for Claude" is queued; Claude plans the smallest repair. |
| Approve a segment | Segment → tick each check you verified → "Approve & continue" | **One** click records everything that approval covers (see section 3). |
| See costs | Spending | Revana credits, the paid OpenAI API (disabled) and ChatGPT-plan call counts, each shown separately. |
| See what GPT and Claude did | Model activity | Local records of each consult (the studio never reads your ChatGPT history). |
| See queued work | Work queue | Local checks run by themselves. "Waiting for Claude" tasks wait for a Claude Code session. |

## 3. What one approval covers

When you press **Approve & continue** on a segment, the dashboard checks again that the page you were looking at is
still current: the same video version, QC report, problems and observation. Then it records, in one go:

- your confirmation of each check you ticked (for example voices, lip-sync, product look, claims). **Nothing is
  ticked for you**, and the button refuses if one is missing;
- the dismissal of any suspected problem you marked as "not a real problem" or "acceptable variation", with your
  reason;
- the segment approval itself, bound to that exact video file;
- the acceptance of the recorded "how this segment ends" observation, if one exists. If none exists yet, a task is
  queued for Claude to record it. The next segment cannot be generated before that.

The button stays disabled while required automatic checks are missing, while serious problems are still open, or
when the previous segment is not validly approved. The page tells you why.

## 4. What still needs a Claude session

The dashboard runs **local** work by itself: inspection, QC report, transition preview, free local repairs, plan
rendering and validation. The following work needs Claude (a Claude Code session in this folder), because it involves
creative judgment, paid generation, or GPT:

- writing or revising the creative plan, and completing an incomplete GPT plan draft;
- turning your feedback into defects and a repair plan;
- the independent **visual review** of sampled frames (button "Ask Claude for the visual review");
- generating a segment or a paid repair (Revana credits, within your standing limits, with a cost notice);
- consulting GPT through your ChatGPT plan;
- recording the observed ending of an approved segment.

These appear in the work queue as **waiting for Claude**. In Claude Code, say "pick up the dashboard tasks", or run
`.\studio.cmd tasks next`. The dashboard never starts Claude for you: automatic `claude -p` runs would use your Claude
plan, and they are not enabled without your authorization.

## 7. Finishing the advertisement (Phase 12)

Open **Project → Final review**.

- **Production: Start / Pause / Stop.**
  - While production runs, the studio prepares the next step by itself: inspection and QC after a segment is
    generated; recording the segment's ending after you approve it; the next segment after you accept that ending; a
    draft of the whole ad once every segment is approved.
  - It never approves anything for you.
  - Work that needs Claude still waits for a Claude Code session (see `CONTROLLER_EXECUTION.md`).
- **Accept the recorded ending.** After you approve a segment, its page shows "Recorded ending — needs your
  acceptance". Look at the end of the video, then press **Accept this ending**. The next segment starts from it.
- **Timeline.** The exact order, versions, frames and lines. **Build draft advertisement** assembles the approved
  segments on this computer. Nothing is spent, and no captions, music or end cards are added.
- **The draft** is labelled **"DRAFT — not approved"**. Watch it with sound, open **Join previews** for each cut, and
  read the automatic checks:
  - green = measured and passed;
  - purple = needs you;
  - red = blocking.
- **Your final review:** tick only what you checked yourself, then press **Approve final advertisement** (or write
  what to change and press **Request changes**).
- **Export approved MP4** copies exactly the approved file to `outputs/<project>/`, together with an audit report.
  Nothing is uploaded.
- If a segment changes after a draft was made, the draft is marked **stale**. Build a new one.

## 5. If something goes wrong

- **"This launch link was already used or has expired"**: stop the dashboard (Ctrl+C) and start it again.
- **"The review package changed after the page loaded"**: someone (or a local check) changed the segment. Reload the
  page, look again, then approve. Nothing was recorded.
- **Page says "view-only"**: start the dashboard yourself from your own PowerShell window.
- **A local check failed**: the work queue shows the reason. Fix it, or ask Claude.
- **Computer restarted mid-task**: queued work stays queued. Interrupted local checks restart automatically the next
  time the dashboard starts. A paid request that was already submitted is **never** sent again automatically; it
  waits for you to reconcile it (`studio provider reconcile`, owner only).

## 6. Trying it safely on the demo studio

A fictional demo studio is included (`examples/dashboard-demo`, built by `tests/demo_phase11.py`; its owner
confirmations were simulated by the test harness). To open it without touching your real studio:

```powershell
$env:STUDIO_HOME = "examples\dashboard-demo"; .\studio.cmd dashboard --synthetic-owner
```

Close that PowerShell window afterwards, so `STUDIO_HOME` doesn't stay set. `--synthetic-owner` is refused on your
real studio.
