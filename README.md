# AI Ad Studio

One way of making EverWell ads for the whole team, running right inside Claude. You bring the final script and a reference video.
You approve the characters, then Claude makes and checks all the clips. You review them together at the end, ask for fixes, and put the
ad together in your own editing app.

## Start here
1. **Set up your computer (once):** [Windows](GUIDE_1_SET_UP_WINDOWS.md) or [Mac](GUIDE_1_SET_UP_MAC.md) (M1 or newer)
2. **[Make an ad](GUIDE_2_MAKE_AN_AD.md)** (every time)

Those two guides are all you need. The other files and folders are for Claude.

## What you need
- Your seat on the company's **Claude Team plan** (the team lead sends the invite; you don't pay for it)
- A **Revana account** with credits, and its API key
- The **editing app** you like, such as CapCut
- Optional: a paid **ChatGPT plan**

## Good to know
- **Give Claude feedback, especially on your first few videos.** It is the most important part:
  [how to do it](GUIDE_2_MAKE_AN_AD.md#teach-claude-your-style).
- **EverWell work only.** The [team rules](EDITOR_SOP.md#rules) are short.
- **Keep your key private.** Never put it in the chat, a screenshot or GitHub.
- **Want to work differently?** Tell Claude. Your copy is yours to change.
- **Rules, costs, and how to get a newer version:** [EDITOR_SOP.md](EDITOR_SOP.md)

<details>
<summary>For whoever maintains the system</summary>

| Where | What |
|---|---|
| `CLAUDE.md` | The rules Claude reads at the start of every chat |
| `sop/` | The official production SOP (protected; generation is blocked if it is changed) |
| `docs/production/CHAT_FIRST_WORKFLOW.md` | How the workflow is carried out, step by step |
| `memory/lessons/` | Lessons from past ads, shared with every editor |
| `knowledge/` | Research, EverWell brand information, product photo |
| `config/` | Settings, spending limits, owner decisions |
| `tools/` | The software: budget guard, approval gate, Revana connection, inspection |
| `docs/SETUP.md`, `docs/ARCHITECTURE.md` | Technical setup, and how the safeguards work and where they stop |
| `projects/` | One folder per ad |
| `state/`, `secrets/`, `.env` | Private to each computer; never share them |

Run the tests with `.\tools\run_tests` (simulated: no network, no credits).

</details>
