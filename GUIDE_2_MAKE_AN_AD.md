# Guide 2: Make an ad

First time? Set up your computer first: [Windows](GUIDE_1_SET_UP_WINDOWS.md) or [Mac](GUIDE_1_SET_UP_MAC.md).

**The whole job:** start → pick the video model → approve the characters → approve each clip → edit → captions → finish.

**You need:**
- [ ] The **final script**. Claude never changes the words.
- [ ] A **reference video**: an ad with the look you want. Only its style is copied, not its story.

## Step 1. Start
1. In the Claude app, open the **Code** tab, then your project folder.
2. Start a **new chat** (one chat per ad) and attach the script and the reference video.
3. Send this, with your own ad name:

> New EverWell Black ad called **[ad name]**. The script and the reference video are attached.
> Use the product photo in knowledge/everwell/product.

If the script has several hooks, say which one to use.

Claude may ask a question or two, or give you a few commands to run. Paste those into the command window
(Guide 1, Step 5 shows how to open it).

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

## Step 4. Approve each clip
Claude makes one clip of about 25-30 seconds, checks it, fixes what it finds, and shows it to you. Keep the computer awake
while it works.

Watch it once with sound and once looking only at the picture:

- [ ] Every word of the script is there and said correctly
- [ ] Voices, faces, hair, clothes and rooms match the earlier clips
- [ ] Hands, objects and movement look real
- [ ] The product looks like the real bag
- [ ] You can see everything the script says we should see

Then reply:

- **Good?** Send `approve` and nothing else. Claude makes the next clip.
- **Needs a fix?** Say what is wrong, at what second, and what you want: *"At 0:12 her jacket turns blue. Keep it red."*

Repeat until every clip is approved.

### Teach Claude your style
Claude already knows the common mistakes from past ads. It still has to learn how **you** like things, so your feedback on the
first few videos matters most:

- **Say everything** you would fix or change. Don't let small things slide.
- **Be specific:** what is wrong, at what second, and what you want instead.
- **Is it true for all your ads?** Say so: *"I always want faster cuts in the first 5 seconds. Remember that for all my ads."*

## Step 5. Put it together in your editing app
Use the app you like: CapCut, Premiere or another one.

1. Send: *"Deliver the clips."*
2. Import them in order: `01.mp4`, `02.mp4` and so on. They are in
   `projects/everwell-black-[ad name]/outputs/approved-segments`.
3. Trim, add music, and export. **Don't add captions.** Claude does that next.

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
| Your approval didn't count | Only `approve`, after Claude has shown you the clip |
| Claude asks about a health claim | Check with the team lead first. Don't change the script. |
| It seems stuck | *"Check the pending request. Don't resubmit it."* |
| The same mistake keeps coming back | *"Stop. Explain why this keeps failing and give me two different ways to fix it."* |
| Claude says you hit your usage limit | Wait until the time it shows, then: *"Continue the [ad name] ad."* If it keeps happening on EverWell work, tell the team lead. |
| You want to know the cost | *"How much has this ad cost so far?"* |

## Three rules
1. **Never put your key in the chat,** in a screenshot or on GitHub.
2. **Never ask for pictures that promise a medical result.** Use only the approved script.
3. **Watch before you approve.** Going back later is slow and costs more.
