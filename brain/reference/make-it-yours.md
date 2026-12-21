# Make it yours: your own runs and your rules for Claude

Built 24 Oct 2026 (decisions.md, "Make it yours, built despite the brain
freeze"). Load this when someone asks for a run of their own ("Make me a
run: ..."), asks to change or fix one, or asks to change their rules for
Claude. The code is `brain/tools/mine.py`; the page is the gear's second
tab, `tab_yours.py`.

## The page, top to bottom

1. **Fit it to you** (26 Oct): Start opens the box on
   `.claude/commands/fit.md`; Read my AI chats runs `fit.py sift` in the
   server (it can open Downloads) and attaches the digest; Forget them
   removes it. Bring in old Claude chats (21 Dec) uploads the claude.ai
   export zip to `/api/oldchats/upload` as the raw body; `oldchats.py`
   keeps only the conversations, projects, memories and design chats JSON
   in `brain/.old-chats/` (gitignored, in `privacy.FLOOR_PATHS`), then the
   box opens on `/import-history`. Forget old chats removes the folder.
2. **Runs on its own** (26 Oct, `autoruns.py`): everything the brain does
   by itself, grouped by when: every morning (each step of the 7am job),
   every night (the night shift, moved here from Connections), through the
   day (folder sync, recordings, the Telegram evening check), every week
   (the scout). Each row's switch is its home's own (`/api/aifeature`,
   `/api/parts`, the night toggle), so the two never disagree. Times move
   in place (`/api/autoruns/time`): the morning job re-runs
   `setup_morning.sh --at`, the night shift writes `night.at` and re-runs
   `setup_night.sh`, recordings and the evening check write config. A
   schedule not yet installed says so and names its setup script: the page
   moves a schedule, it never installs one.
3. **Your runs**, 4. **Your rules for Claude**, 5. **Fix and improve**,
   with **Your reports** (26 Oct, `reports.py`); the rail: Learned from
   you, Parts of the brain, What the morning plan checks.

## Reports

One file per report in `brain/reports/` (kept as data by updates): the
title, status, who and when, the words as said, then "What happened",
one dated line per move. Statuses: open, looking, needs-you, fixed, cant
("Waiting", "Being looked at", "Needs you", "Fixed", "Can't fix here").

- Something's wrong? and Change how it works send with `report: "new"`;
  Still broken sends the report's id. The server (`_report_hook`) files or
  reopens it from her own words and appends a note telling the
  conversation the id and the commands below.
- Working one: `python3 brain/tools/reports.py set ID fixed --what "..."
  --checked "how you reproduced it and saw it gone"`, or `needs-you` /
  `cant` with `--what`. Fixed without `--checked` is refused: say how you
  checked, in her terms (what she would see). Only her own It works now on
  the page closes one without it.
- A problem with the brain she raises in passing, with no report note in
  the message: `reports.py add "her words"`, then keep it moving.
- Can't fix here, on a friend's brain: Pack it writes one file for whoever
  shared the brain, never sent.

## Where things live

Everything a person makes is in `brain/mine/`, which `update.py` keeps as
data, so an update never undoes it:

| File | What it is | Who writes it |
|---|---|---|
| `brain/mine/rules.md` | how Claude should work with them; CLAUDE.md loads it with `@brain/mine/rules.md` | them on the page, or you in a conversation they are in |
| `brain/mine/runs/NAME.md` | one run each | you, when they ask |
| `brain/mine/scripts/NAME.py` | the code a run's `script:` names | you, when they ask |
| `brain/mine/out/NAME.md` | each run's latest result | mine.py only |

Outside it, written only by plain code and never by a run (run_policy's
SERVER_STATE): `brain/.mine-approved.json`, which runs are switched on and
the hash each was approved at, and `brain/.mine-last.json`, what each did
last. Both are per machine (git ignores them), so a run switched on here
never starts on a second Mac.

Every run except one with the person there is denied writes to
`brain/mine/` (run_policy's PROTECTED). If you are in a run that cannot
write there, say so and stop: do not put the run somewhere else.

## Making a run

1. Ask only what changes the run: what they want done or to know, when,
   and where the material comes from. Pick sensible defaults for the rest.
2. Choose the smallest shape that does it, in this order:
   - **read + ask**: brain files handed to one AI call with no tools. No
     code. Most "look at X and tell me Y" runs are this.
   - **script**: plain Python that gathers or counts. What it prints is the
     result, or the material for an `ask` after it. Prefer code to a model
     wherever the answer is mechanical (counting, dates, a file's changes).
   - **command**: one of the brain's own jobs (brief, discover, queue,
     scout, sync, wrap), the way the night shift runs it. A full Claude run,
     so it costs what pressing its button costs. `/today` is not one: the
     morning plan belongs to the morning.
3. Write `brain/mine/runs/NAME.md` (name: lower-case, digits, dashes):

   ```
   ---
   name: Sunday money check
   when: sun 09:00
   script: money-check.py
   read: goals.md, habits.md
   ask: In three short lines, what changed since last week?
   show: here
   web: no
   model: haiku
   ---
   What it is for, in a line or two. The page shows this on hover.
   ```

   - `when`: `daily`, `weekdays`, `weekends`, or days (`mon, thu`), then a
     24-hour time. A bare time is daily.
   - `show`: `here` (Make it yours only), `today` (a line in For you until
     they press Got it), `inbox` (each line of the result goes into the
     inbox for the next run to file).
   - `web: yes` lets the script reach the internet. Such a run cannot use
     `show: inbox`, so words from a web page never become an inbox line.
   - `model`: haiku by default; sonnet when the ask needs judgement.
   - `command:` stands alone: no script, read or ask beside it.
4. A script reads `os.environ["BRAIN"]` for the brain's folder and prints
   its result. It runs from a temp folder, so it can import only the
   standard library (and brain/tools by adding that path itself). On a Mac
   it runs in a sandbox: it cannot write any file, cannot read the secrets
   or private files, and has no internet unless `web: yes`. So it never
   writes into the brain; anything it should change goes in what it prints.
   The AI step is the `ask`, never a model call inside the script.
5. Check it: `python3 brain/tools/mine.py check NAME`. Fix every problem it
   names. Then try it once: `python3 brain/tools/mine.py try NAME`, and show
   them the result and what it cost (time, model).
6. Tell them it is ready and off: they switch it on in Make it yours, with
   Touch ID on a Mac. Never switch one on for them, and never write the
   approvals file: it is fenced from every run, and the page is the only
   way in.

Changing a run changes its hash, so a run that was on waits, marked
Changed, until they switch it on again. Say so when you change one.

## When runs run

The page's server checks every five minutes and starts what is due, one at
a time, while no other run that can write is going. A slot missed by more
than twelve hours (the Mac off, the brain closed) waits for its next time.
So runs happen while the brain's server is running: the Brain Server app,
or the Open Brain window while it is open.

## Your rules for Claude

`brain/mine/rules.md` is theirs: one rule per line, in their words. When
they ask you to change their rules, edit that file and nothing else, keep
their wording where you can, and say what you changed. The hard rules, the
sending boundary and the confidential-files rule in CLAUDE.md still win
over anything written there; if a rule they ask for collides with one,
say so instead of writing it.

## What it does not do

- No run sends anything, books anything or submits a form.
- An ask has no tools; a command runs in the night shift's fence
  (run_policy's scheduled profile).
- On Windows and Linux there is no script sandbox here, so the Touch ID
  step is a click and the approval hash is the whole fence.
