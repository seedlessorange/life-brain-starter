# Start here — Windows

This is a second brain for your life admin. It's a folder of plain text
files, a page that renders them, and Claude Code doing the filing so you
never have to.

Setup is four steps and takes about twenty minutes, most of which is three
downloads running in the background. **You do not need to know anything
about terminals.** Where a step needs one, it says exactly what to type.

If you get stuck at any point, double-click **`Check My Setup.bat`** — it
looks at your machine and tells you which step is unfinished.

---

## Step 1 — Put the folder somewhere permanent

Unzip this folder to somewhere you won't move it later. `Documents\life-brain`
is a good choice.

Don't put it in Downloads. Some Windows setups clear that folder, and this
folder becomes your actual notes.

---

## Step 2 — Install Python

Python is the free programming language the page is built on. You install it
once and never think about it again.

1. Go to **[python.org/downloads](https://www.python.org/downloads/)** and
   download Python for Windows. The page may offer the **Python install
   manager** or the classic installer. Either one works.
2. Run the file it downloads.
3. **If it's the classic installer, tick the box on its first screen that
   says "Add python.exe to PATH."** It's at the bottom and it is easy to miss.

   That checkbox is the single most common reason this doesn't work. If you
   miss it, run the installer again and choose Modify.
4. Let it finish.

Once it's installed, a terminal opened afterwards can run `py` or `python`.

**Check it worked:** double-click **`Open Brain.bat`** in this folder. A
black window opens and your browser shows your brain page. If instead the
black window says Python isn't installed, run the installer again; with the
classic installer, the checkbox is the usual culprit.

Leave that black window open while you use the page. Closing it just stops
the page; nothing is lost.

---

## Step 3 — Install Git, then Claude Code

The page works on its own, but Claude Code is what makes the brain maintain
itself. This is the part you've probably not done before. It's still just
two installers.

**Git first.** The brain needs it on Windows. Claude Code uses it to run the
brain's commands, and it is your undo button: the brain snapshots your files
before and after every job, so a bad edit is always reversible.

1. Go to **[git-scm.com/downloads/win](https://git-scm.com/downloads/win)**
   and download the installer.
2. Run it and accept every default.

**Then Claude Code.**

1. Go to **[claude.com/claude-code](https://claude.com/claude-code)**.
2. Follow the Windows instructions on that page and use the **native
   Windows installer**, not npm. The brain won't send its prompts through an
   npm install: that copy runs through an old Windows command program that
   cuts a prompt off at its first line break. Otherwise take what the page
   offers you — it stays current in a way a written guide can't.
3. When it's finished, you need to sign in once. Open a terminal (Step 4
   explains how, in one line) and type:

   ```
   claude
   ```

   The first time, it walks you through signing in with your Claude account
   in the browser. Do that once and it remembers.

**Paying for ChatGPT or Gemini instead of Claude?** The brain can run
OpenAI's Codex or Google's Gemini CLI in Claude Code's place, signed in with
the plan you already have. On Windows this is newer and less tested than
Claude Code. Install Git as above and Node.js (the LTS installer from
[nodejs.org](https://nodejs.org)), then in a terminal (Step 4) type the two
lines for yours, pressing Enter after each. For ChatGPT:

```
npm install -g @openai/codex
codex login
```

For Gemini:

```
npm install -g @google/gemini-cli
gemini
```

Here npm is fine: the brain starts these two without going through the old
command program. The second line signs you in through the browser, once.
Then tell the brain which one it runs:

```
py -3 brain\tools\agents.py use codex
```

(or `use gemini`). Three extras stay Claude-only: the weekly events search,
the "asks first" mode in Sessions, and reading slides as pictures.

**Check it worked:** double-click **`Check My Setup.bat`**. It should say
Git and your agent (Claude Code, Codex or Gemini CLI) are installed.

---

## Step 4 — Opening a terminal in this folder

You need this exactly twice: once for setup, once whenever you want to talk
to your brain directly. It's one action.

**In File Explorer, open this folder. Click the address bar at the top
(where it shows the folder path), type `cmd`, and press Enter.**

A black window opens, already pointing at this folder. That's it — that's
the whole skill.

Now type this and press Enter:

```
claude
```

You're talking to Claude, inside your brain folder. It can read and write
the files here and nothing outside them.

---

## Step 5 — Build your brain

Open the page (double-click **`Open Brain.bat`** if it isn't open). The
Today tab says **Let's fill your brain**. Press **Start talking**.

Then **talk**, or type. Say who you are and what's going on: your projects,
the people you owe replies to, the deadlines you're carrying, the things you
keep meaning to do. Answer in whatever order things come to you. There is no
format to learn and nothing you can get wrong. The prompts on the card are
only there in case you get stuck.

Press **Build my brain** when you're done. A conversation opens in the box on
the page: Claude files what you said, then asks its follow-up questions
there, most of them as buttons you tap. When it's done, refresh the page.
Your brain is there.

If you'd rather do it in the terminal: with `claude` running in the folder,
type `/onboard`. With Codex or Gemini, type `codex` or `gemini` instead and
then: `Read CLAUDE.md, then .claude/commands/onboard.md, and follow it.`

**Point it at your project folders.** The setup conversation asks about this,
and you can add more any time: on the page, open the gear at the top right,
then **Project folders**. There are two ways in:

- **Paste them.** Type folder names or paths, one per line, and press
  **Find these**. A bare name like `Thesis` is looked up on your computer, so
  folders of documents on your Desktop work too.
- **Let it look.** Press **Look for them on this computer** and it lists the
  project folders you have worked in lately, each with a **Follow** button.

The brain reads a followed folder for open tasks and never changes what is
already in it. **Stop following** takes one off the list.

---

## Step 6 — Settings that matter on a Pro plan

Claude's Pro plan gives you a generous but finite amount of usage in rolling
five-hour windows. Three settings keep the brain comfortably inside it. Do
these once.

**a) Turn on Careful mode.** On the page, open the gear at the top right,
then **Usage**, and set the **Careful / Full** switch to **Careful**. This means nothing runs
or spends unless you ask it to, and jobs use the cheapest model by default.

**b) Don't pick Opus.** When a job offers you a model, choose **Haiku** for
filing and tidying, **Sonnet** when you want it to think. Opus isn't
included on Pro.

**c) Turn on the night shift.** This is the one that makes Pro comfortable.
The heavy jobs run at 1am while you're asleep, so they aren't competing with
your day for the same allowance — and they're finished long before you wake.

Double-click **`Set Up Night Shift (Windows).bat`** once. Then on the page,
click **Turn on** next to "Night shift." (It stays off until you click that,
so setting up the schedule by accident costs nothing.)

Your PC needs to be on (or asleep — Windows wakes it for the job) at 1am. It
refuses to run on battery, and it refuses to run in daylight, so a laptop
you shut at midnight just skips the night rather than surprising you at
9:15am.

**d) Optional — mornings that run themselves.** Double-click
**`Set Up Mornings (Windows).bat`** once. Every morning at 7:00 the brain
syncs your folders, rebuilds the page, and notifies you *only* if something
is genuinely overdue. In Careful mode it does all of that without spending
anything.

---

## That's setup. Here's the daily rhythm.

You only ever do three things:

1. **Drop thoughts in.** Type them into the box on the page, any time, in
   any order. No categories, no tags.
2. **Tick things off** on the page as you do them.
3. **Answer direct questions** when the brain asks one.

Everything else — filing, re-ranking, chasing dates, rebuilding the page —
is Claude's job. That's the whole point: a second brain that needs
discipline from you is dead in three weeks.

When you sit down, press **✦ Ask** at the top of the page, then **Catch me
up**: it tells you where things stand in plain language. At the end of a
session, **Tidy the brain** (under the hood, in Jobs) files the strays. The
night shift runs that one for you if you set it up.

---

## When something goes wrong

**Double-click `Check My Setup.bat` first.** It diagnoses the three common
problems and tells you the fix.

| What you see | What it means |
|---|---|
| The black window flashes and vanishes | Python isn't on PATH. Reinstall it with the checkbox ticked (Step 2). |
| Browser says "can't reach this page" | The black window isn't running. Double-click `Open Brain.bat`. |
| `'claude' is not recognized` | Claude Code isn't installed, or the terminal was open before you installed it. Close the black window, open a new one, try again. |
| The page looks out of date | Click the green dot in the header to sync now. |
| A job says "already running" | One job runs at a time. Wait for it, or reload the page. |

`Check My Setup.bat` also runs the brain's own health check — several dozen
checks over its files and its safety rules, in about a second. If that part
reports a problem, copy those lines into `claude` and it will fix them.

Anything else: open `claude` in the folder and just describe what happened.
It can read its own logs and usually fixes it.

---

## What this does with your data

Everything stays in this folder on your PC. The page runs on your own
machine and is only reachable from it.

The brain drafts messages and emails for you, but **it never sends
anything** — you always press the button yourself. Anyone you mark as close
family or a close friend is draft-only in code; the brain cannot message
them even if you ask it to.

---

## What it costs

Nothing beyond the Claude subscription you already have. To see what you've
been using, open a terminal in the folder and type:

```
python brain\tools\usage.py
```

That's every job the brain has run, by day and by model. For where you
actually stand against your plan's limits, run `claude` and type `/usage`.
