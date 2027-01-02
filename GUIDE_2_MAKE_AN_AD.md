# Guide 2: Make an ad

First time? Set up your computer first: [Windows](GUIDE_1_SET_UP_WINDOWS.md) or [Mac](GUIDE_1_SET_UP_MAC.md).

**The whole job:** start → pick the video model → approve the characters → Claude makes all the clips → review them together → edit → captions → finish.

**You need:**
- [ ] The **final script**. Claude never changes the words.
- [ ] A **reference video**: an ad with the look you want. Only its style is copied, not its story. Can't download it from Atria? The
      **Atria link** is enough: Claude tries to get the video itself, and tells you if it can't.

## Step 1. Start
1. In the Claude app, open the **Code** tab, then your project folder.
2. Start a **new chat** (one chat per ad) and attach the script and the reference video.
3. Send this, with your own ad name:

> For the record: this is a new EverWell Black ad called **[ad name]**. Make all the clips first and approve them yourself after
> checking. I review them all at the end. The script and the reference video are attached. Use the product photo in
> knowledge/everwell/product.

Keep the words *"For the record"* at the start. They save your permission, so Claude can make every clip without stopping to ask.

If the script has several hooks, say which one to use.

Claude may ask a question or two, or give you a few commands to run. Paste those into the command window
(Guide 1, Step 5 shows how to open it).

**Does the script make health claims?** Claude lists them and gives you one command. Run it, read the list, type the code it shows, and
send Claude *"continue"*. The claims in approved EverWell scripts are already cleared with the brand.

## Step 2. Pick the video model
Claude reads your script, suggests a video model, and says why and what it costs. **It makes no clip until you answer.**

- **Agree?** Send `approve`
- **Want the other one?** Send *"Use Muse"* or *"Use Seedance"*

| Kind of ad | Model for now |
|---|---|
| AI UGC and founder ads | **Muse** |
| Dramas (stories with characters) and everything else | **Seedance** |

Don't use Muse for dramas yet: it needs more testing there. The team lead tells you when this changes.

## Step 3. Approve the characters
Claude shows you a picture of all the characters. Check faces, ages, bodies and clothes.

- **Good?** Send `approve`
- **Not good?** Say what to change: *"Make the grandmother older and give her grey hair."*

Every clip copies this picture, so fix mistakes **now**.

## Step 4. Review all the clips
Claude now makes every clip without stopping, checks each one and fixes what it finds. Each clip is about 30 seconds long; only the last
one may be shorter. Keep the computer awake while it works.

When all of them are done, Claude tells you. They are in `projects/everwell-black-[ad name]/outputs/approved-segments`, numbered in order.
Watch each one once with sound and once looking only at the picture:

- [ ] Every word of the script is there and said correctly
- [ ] Voices, faces, hair, clothes and rooms match in all the clips
- [ ] Hands, objects and movement look real
- [ ] The product looks like the real bag
- [ ] You can see everything the script says we should see

Then reply:

- **All good?** Say *"All the clips are approved."*
- **Needs fixes?** Send them **all in one message**, with the clip, the second and what you want: *"Clip 2 at 0:12: her jacket turns blue. Keep it
  red. Clip 4 at 0:05: he says the name wrong."* Claude gives you one command to open those clips again, fixes them, and shows them to you.

**Want to check every clip before the next one is made?** Tell Claude: *"One clip at a time for this ad."*

### Teach Claude your style
Claude already knows the common mistakes from past ads. It still has to learn how **you** like things, so your feedback on the
first few videos matters most:

- **Say everything** you would fix or change. Don't let small things slide.
- **Be specific:** what is wrong, at what second, and what you want instead.
- **Is it true for all your ads?** Say so: *"I always want faster cuts in the first 5 seconds. Remember that for all my ads."*

## Step 5. Put it together in your editing app
Use the app you like: CapCut, Premiere or another one.

1. Import the clips in order: `01.mp4`, `02.mp4` and so on, from the same folder as in Step 4.
2. Trim, add music, and export. **Don't add captions.** Claude does that next.

## Step 6. Get your captions
1. Put your exported video into `projects/everwell-black-[ad name]`.
2. Send: *"The final video is in the folder."*
3. Claude saves a new video with `- captions` in its name. Watch it once and check the spelling.

Need 1080p? Send: *"Upscale the final video to 1080p."* This costs credits.

## Step 7. Finish
1. Save the final video to your Google Drive.
2. Tell Claude the ad is finished and approved.
3. Claude asks before it deletes the leftover files. Say yes once your video is safely in Drive.

## Want to do it differently?
These steps are the normal way, not a strict rule. Tell Claude what you want to change, for this ad or for all your ads.

## If something goes wrong
| Problem | Send this |
|---|---|
| You closed the app | Open a new chat: *"Continue the [ad name] ad."* Everything is saved. |
| Your approval didn't count | Only `approve`, after Claude has shown you the model or the characters |
| Claude stops after every clip | *"For the record: make all the clips first for this ad and approve them yourself after checking."* |
| The clips are too short | *"Regroup the shots into clips of about 30 seconds. Only the last one may be shorter."* Say it before the clips are made: making them again costs credits. |
| Claude stops because of a health claim | *"Give me the clear-all command for the claims."* Run it and type the code. Don't change the script. If a claim is new or looks wrong, ask the team lead first. |
| Claude can't open the Atria link | Sign in to Atria in Claude's browser pane if it asks, or attach the MP4 or a screen recording. |
| A voice or one word sounds wrong | Say who, at what second, and what it should sound like. Claude can fix just that part. |
| It seems stuck | *"Check the pending request. Don't resubmit it."* |
| The same mistake keeps coming back | *"Stop. Explain why this keeps failing and give me two different ways to fix it."* |
| Claude says you hit your usage limit | Wait until the time it shows, then: *"Continue the [ad name] ad."* If it keeps happening on EverWell work, tell the team lead. |
| You want to know the cost | *"How much has this ad cost so far?"* |

## Three rules
1. **Never put your key in the chat,** in a screenshot or on GitHub.
2. **Never ask for pictures that promise a medical result.** Use only the approved script.
3. **Check the characters carefully before you approve them.** Every clip copies them, so a mistake there means making clips again.
