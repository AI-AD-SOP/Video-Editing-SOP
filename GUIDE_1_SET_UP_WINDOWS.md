# Guide 1 (Windows): Set up your computer

**You do this once.** Most of it is waiting for downloads. You don't need to know any code.

On a Mac? Use the [Mac version](GUIDE_1_SET_UP_MAC.md) instead.

Do the steps in order, and check **You should see** before you go on.

## Before you start
- [ ] A **Windows** computer
- [ ] Your invite to the company's **Claude Team plan**, accepted. No invite? Check your spam folder, then ask the team lead.
      Already paying for Claude yourself? Keep that plan until you are in the team, then cancel it.
- [ ] Your own **Revana account with credits**, and an **API key** from it (revana.si). The key is like a password: never share it.
- [ ] Optional: a paid **ChatGPT plan**. ChatGPT then double-checks every clip.

## Step 1. Install Claude
1. Go to **claude.com/download** and download the Windows app.
2. Open the downloaded file and follow the steps.
3. Open Claude and sign in with the email that got the invite. If it asks which account to use, pick the company's team.

**You should see:** the Claude app, signed in to the company's team.

## Step 2. Download the project
1. Open the [project page](https://github.com/AI-AD-SOP/Video-Editing-SOP) and click the green **Code** button.
2. Click **Download ZIP**.
3. Right-click the downloaded file and choose **Extract All**.
4. Put the folder somewhere simple, such as `C:\AI-Ad-Studio`. **Not** in OneDrive or Google Drive.

**You should see:** a normal folder with many files in it, including one called `CLAUDE.md`. If you only see one more folder,
open that one: it is the real project folder.

## Step 3. Open it in Claude
1. In the Claude app, open the **Code** tab.
2. Choose the project folder: the one with `CLAUDE.md` directly inside it.
3. If Claude asks whether you trust the folder, its hook or its tools, **accept**. The hook is what records
   your approvals. You don't need to add any skills or plugins: they come with the folder.

**You should see:** an empty chat with your folder's name.

## Step 4. Let Claude install everything
Copy this, paste it into the chat, and send it:

> Set up this computer. Follow "Setup checklist for Claude" in EDITOR_SOP.md.

- Click **Allow** when it asks.
- If Windows asks for permission to install something, click **Yes**.
- The downloads are several GB, so this can take a while. Keep the computer on and awake.

**You should see:** a message from Claude that lists what is ready and what you still have to do.

## Step 5. Connect your accounts
**Open a command window in your project folder:**

1. Open your project folder in File Explorer.
2. Click the address bar at the top, type `powershell`, and press **Enter**.

Then paste each line below into that window and press **Enter**.

**1. Your Revana key**

```powershell
.\studio.cmd provider set-key
```

Paste your key and press **Enter**, then do it once more. Nothing appears while you paste: the window hides your key on purpose.
**You should see:** a message that the key was saved. If it says the two didn't match, paste the line again.

**Never paste your key into the Claude chat.**

**2. Turn on video making.** From now on, making videos uses your Revana credits.

```powershell
Add-Content .env "ALLOW_PAID_REQUESTS=true"
```

**You should see:** nothing new, just the next empty line. That means it worked.

**3. ChatGPT (optional)**

```powershell
.\studio.cmd reasoning chatgpt-login
```

Your browser opens. Check that the address starts with **auth.openai.com**, sign in, and approve **AI Ad Studio (local)**.
**You should see:** a page that says you can close the tab.

## Step 6. Check that it works
Start a **new chat** in the same folder and send this:

> Check that this computer is ready to make an ad. Don't spend any credits.

**You are done when** Claude says all three:
- [ ] the SOP is verified
- [ ] your messages are being recorded
- [ ] your Revana key is set

Next: [Guide 2: Make an ad](GUIDE_2_MAKE_AN_AD.md).

## If you get stuck
| Problem | Do this |
|---|---|
| Claude says it can't find a program it just installed | Close the Claude app, open it again, and send the Step 4 message again. |
| The window can't find `studio.cmd` | It is open in the wrong folder. Close it and start Step 5 again. |
| The window says "The system cannot find the path specified" | Step 4 is not finished. Finish it, then do Step 5 again. |
| Something else | Copy the message into the Claude chat and ask: *"What does this mean and how do I fix it?"* Leave out your key. |
