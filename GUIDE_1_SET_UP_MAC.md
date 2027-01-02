# Guide 1 (Mac): Set up your computer

**You do this once.** Most of it is waiting for downloads. You don't need to know any code.

On Windows? Use the [Windows version](GUIDE_1_SET_UP_WINDOWS.md) instead.

Do the steps in order, and check **You should see** before you go on.

## Before you start
- [ ] A **Mac with an Apple chip** (M1 or newer). To check: Apple menu, then **About This Mac**.
      Older Macs with an Intel chip don't work.
- [ ] Your invite to the company's **Claude Team plan**, accepted. No invite? Check your spam folder, then ask the team lead.
      Already paying for Claude yourself? Keep that plan until you are in the team, then cancel it.
- [ ] Your own **Revana account with credits**, and an **API key** from it (revana.si). The key is like a password: never share it.
- [ ] Optional: a paid **ChatGPT plan**. ChatGPT then double-checks every clip.

## Step 1. Install Claude
1. Go to **claude.com/download** and download the Mac app.
2. Open the downloaded file and drag Claude into **Applications**.
3. Open Claude and sign in with the email that got the invite. If it asks which account to use, pick the company's team.

**You should see:** the Claude app, signed in to the company's team.

## Step 2. Download the project
1. Open the [project page](https://github.com/AI-AD-SOP/Video-Editing-SOP) and click the green **Code** button.
2. Click **Download ZIP**.
3. Open your **Downloads** folder. If you see a `.zip` file, double-click it. It turns into a folder.
4. In Finder, click **Go**, then **Home**. Drag the folder there. **Not** Desktop or Documents, because iCloud may sync those.

**You should see:** a normal folder with many files in it, including one called `CLAUDE.md`. If you only see one more folder,
open that one: it is the real project folder.

## Step 3. Open it in Claude
1. In the Claude app, open the **Code** tab.
2. Choose the project folder: the one with `CLAUDE.md` directly inside it.
3. If Claude asks whether you trust the folder, its hook or its tools, **accept**. The hook is what records
   your approvals. You don't need to add any skills or plugins: they come with the folder.

**You should see:** an empty chat with your folder's name.

## Step 4. Let Claude install everything
**First, install Homebrew:**

1. Press **Command + Space**, type `Terminal`, and press **Enter**. A window opens.
2. Copy this line, paste it into the window, and press **Enter**. It installs Homebrew, the tool Macs use to install programs:

   ```bash
   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   ```
3. Type your Mac password and press **Enter**. Nothing appears while you type. That is normal.
4. Press **Enter** again when it asks. Wait until it says **Installation successful**.

**Then let Claude do the rest.** Copy this, paste it into the chat, and send it:

> Set up this computer. Follow "Setup checklist for Claude" in EDITOR_SOP.md.

- Click **Allow** when it asks.
- If your computer asks for permission to install something, say yes.
- The downloads are several GB, so this can take a while. Keep the computer on and awake.

**You should see:** a message from Claude that lists what is ready and what you still have to do.

## Step 5. Connect your accounts
**Open a command window in your project folder:**

1. Open **Terminal** (Command + Space, type `Terminal`, press **Enter**).
2. Type `cd` and a space. Drag your project folder from Finder into the window. Press **Enter**.

Then paste each line below into that window and press **Enter**.

**1. Your Revana key**

```bash
bash studio.sh provider set-key
```

Paste your key and press **Enter**, then do it once more. Nothing appears while you paste: the window hides your key on purpose.
**You should see:** a message that the key was saved. If it says the two didn't match, paste the line again.

**Never paste your key into the Claude chat.**

**2. Turn on video making.** From now on, making videos uses your Revana credits.

```bash
echo "ALLOW_PAID_REQUESTS=true" >> .env
```

**You should see:** nothing new, just the next empty line. That means it worked.

**3. ChatGPT (optional)**

```bash
bash studio.sh reasoning chatgpt-login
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
| The window can't find `studio.sh` | It is open in the wrong folder. Close it and start Step 5 again. |
| The window can't find `.venv/bin/python` | Step 4 is not finished. Finish it, then do Step 5 again. |
| Claude says Homebrew is missing | Do the Homebrew part of Step 4, then send the Step 4 message again. |
| Something else | Copy the message into the Claude chat and ask: *"What does this mean and how do I fix it?"* Leave out your key. |
