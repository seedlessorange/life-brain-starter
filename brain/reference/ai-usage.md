# What the brain spends, and how to keep it cheap

Load this when changing anything that starts a model run, when she asks what
the brain costs, or when setting the brain up for someone on a smaller plan.

## Where AI actually runs

Most of this system runs no model at all — `sync.py`, `beeper.py`, `model.py`,
`graph.py`, `build.py`, `map.py`, `rooms.py`, `import_chats.py`,
`calendar_read.py`, `transcribe.py` and `people_update.py` are plain code, and
that is the design. Eight paths reach a model:

| Path | Started by | Model | Typical size |
|---|---|---|---|
| Page runs (`/queue`, `/brief`, `/today`, `/wrap`, `/sync`, `/discover`, audit) | her tap | careful→haiku, full→sonnet | ~1.4M tokens, 3–5 min |
| Room / map / drawer "Quick run" | her tap | same | same shape |
| Morning `/today` | 7am schedule, **full mode only** | default | ~570k tokens, ~70s |
| Night shift | 01:00 schedule, off by default | config | one run per job |
| Sessions conversations | her typing | her pick | one turn each, context grows |
| Draft revise | "Revise" on a draft | `llm` block: haiku, or local Ollama | ~3k tokens |
| Naming a conversation | first exchange of a Sessions convo | `llm` block: haiku, or local Ollama | ~1k tokens |
| News breakdowns (finance, entrepreneurship) | morning job / first `--explain` of the day, then cached | `llm` block: haiku, or local Ollama | ~2k tokens per learning topic per day, + one each on Sundays for the weekly recaps |
| Voice turns (the talk orb, a spoken question on Telegram) | her speaking | `voice.model`: Haiku, no tools; the full brain only when she asks it to do something | ~3k tokens, ~6s; a lookup or a page-open spends nothing |
| Draft eval (`drafteval.py`) | her ask, never scheduled | revise on the `llm` model, judge on opus | 2 calls per case, ~5k tokens each; 13 cases ≈ 3 min |
| `recall_hook.py` in her app repos | every prompt there; since 26 Oct 2026 each block goes out once per session, again only when its text changed | none — it only injects text | first prompt of a session: the room card (300 to 900 chars, caps 1200-char notes and 8 tasks per workstream) plus the card (~1.2k) and rulings; a writing ask adds the writing slice (~1.8k) once; later prompts usually add nothing |

## The number that matters is turns, not tokens

Every tool call is a full API round-trip that re-reads the whole context. A
1.4M-token `/queue` run is not 1.4M tokens of thinking; it is roughly 45 turns
of ~40k context each. So the two levers are **fewer turns** and **less context
riding on every turn**, in that order.

This is why:

- **CLAUDE.md is kept lean and this file exists.** Everything in CLAUDE.md is
  re-read on every turn of every run. A paragraph moved here costs nothing
  until a session actually needs it. When you add to CLAUDE.md, ask whether
  every run needs it on every turn; if not, it belongs in `brain/reference/`.
- **TodoWrite is off in this repo** (`.claude/settings.json`,
  `todoFeatureEnabled: false`). A measured `/queue` run spent 8 of its 47
  turns writing a scratch list nobody read — about 17% of the run.
- **Edits are batched.** Five separate `Edit` calls on five queue items are
  five turns. Read what you need, decide, then write.
- **`draft_revise` is the shape to copy** for any narrow job: one no-tool
  call, `--tools ""`, run from a temp dir so no CLAUDE.md and no file reads
  happen. Seconds, and a small share of the window. Which Claude answers is
  config, not code — `llm.model` (and `llm.models` per job) in config.json.
  It is on **sonnet** here: on a Max plan these jobs are reading and judgement,
  and Haiku was the wrong economy. The shipped default stays haiku for anyone
  cloning the repo on a smaller plan. Never route a draft reword through
  `/queue`, which reloads everything.
- **`people.md` is large.** Reading it pins ~17k tokens for the rest of a run.
  Prefer `python3 brain/tools/model.py --people` (owed replies, due promises,
  birthdays, gone-quiet — a few hundred bytes) when you need the flagged
  subset rather than the whole file.

## Local models (Ollama)

The small no-tool jobs — draft revise, conversation naming — can run on a
local model instead of Haiku. `brain/tools/llm.py` reads the `llm` block in
config.json: `provider` picks the default route, `jobs` overrides per job
(`{"revise": "ollama"}`), `ollama.model` names the model. Setup is: install
Ollama (one step, ollama.com), `ollama pull llama3.2`, put that name in
config, flip the provider. Every call falls back to Claude when Ollama can't
answer, so a machine without it never notices the setting — which is also why
the shared package can carry this code to friends without a GPU. Local calls
land in the ledger at $0 under `ollama:<model>`.

The heavy runs (`/queue`, `/wrap`, `/today`) stay Claude on purpose. That
trade would be the life-admin quietly rotting to save a subscription-covered
call — the one failure this system exists to prevent.

## The ledger

`brain/tools/usage.py` is the one account. Every model call writes a line to
`brain/.usage.jsonl` — page runs, the morning plan, the night shift, Sessions
turns, draft revisions.

```
python3 brain/tools/usage.py            # today, this week, by job, by model
python3 brain/tools/usage.py --days 30
python3 brain/tools/usage.py --json     # what the page reads
```

Recording never breaks the thing being recorded: `record()` swallows every
error. The dollar figures are what the tokens would have cost at published API
rates — a size signal for comparing a Haiku run against an Opus one, which is
why the Usage page shows none of them. On a subscription nothing is billed.
Where she stands is `plan_usage.py`: the weekly and five-hour percentages
`/usage` shows in Claude Code (how it reads them: voice.md), at the top of
the Usage page.

**Runs and small calls** (8 Oct). `usage.is_run()`: a page run, the morning
plan, a night job or a conversation turn is a run; every llm.py call (a Pen
rewrite, a task-wording check, a draft reword) is a small call. The Usage
page's cards and the run limit count runs. Before the split, a hand-run
task-wording batch made 8 Oct read 179 "runs", 145 of them 100-token calls.

**A run's share of the week.** Every run's ledger line carries `plan` when
it can: `{"w": [before, after], "h": [before, after]}`, the weekly and
five-hour readings at its start and end, each only when both fall in the
same window. The start reading is taken by `activity.start()` for kind
`run` (page runs, the 7am plan, the night shift) and at a Sessions turn's
start, and lands in `brain/.plan-history.jsonl` (a week, gitignored);
`record()` takes the end reading and pairs them. `summary()` averages the
weekly change per job (`week_pct`, once three runs are measured), and the
page shows it as "about N% of your week each". Her own Claude use in the
same minutes counts in, so the shares run high; night runs are the
cleanest.

## The night shift

Subscriptions meter usage in rolling five-hour windows. The night shift moves
the heavy jobs into a window that would otherwise go unused, and finishes long
before anyone is awake.

`night.enabled` in config.json switches it on; Schedule it on Make it yours
(her Touch ID, Mac only, 21 Dec), `zsh brain/tools/setup_night.sh` or
`setup_night.ps1` schedules it. On a Mac, Schedule it also asks macOS (its
own password prompt) to wake the Mac at that time, unless the Mac already
has a repeating wake she set. The 7am plan's button works the same way.
Without a scheduled morning, the page's server runs the lesson tray and the
stale-fact sweep itself once a day (serve.py `_sweeps_loop`); morning.sh
stamps `brain/.cache/daily-sweeps` so the two never both run them. Defaults to 01:00 for a specific reason:
that window closes at 06:00, before the 07:00 morning plan opens a fresh one.
Move it later and the two compete, which is the whole thing it exists to
avoid.

It refuses to run outside 23:00–06:00 (a laptop opened at 09:15 must not
suddenly start a twenty-minute run), refuses on battery unless told otherwise,
runs once a night, and snapshots git before and after. `/today` is deliberately
not an allowed night job — the morning plan is written in the morning, against
the day it is planning. Its report lands in `brain/.night-report.md`.

**It has the same boundary as everything else**, and more need of it because
nobody is watching: it drafts, files and tidies; it sends nothing, submits
nothing, buys nothing.

Night runs are not free — they draw on the same weekly allowance. They just
spend it at an hour when nothing else wants it. That trade is good on Max and
arguably better on Pro: a Pro plan's five-hour window is the constraint that
actually bites during a working day, and the night shift keeps the brain's
heaviest runs out of it entirely (on Haiku, in careful mode). Recommend it to
Pro users rather than warning them off it.

## Budget mode, and the per-feature switches

`config.json` has `"ai": "full" | "careful"`, switchable from the page
(the Careful/Full control next to Talk to Claude). The preset means:

**Careful** fits a Pro plan: the 7am job does the free work (Beeper sync,
rebuild, notification) but skips the scheduled Claude run and the morning
extras, page-started runs default to Haiku unless she picks a model, and
nothing is prepared unasked. The news breakdowns still run unless switched
off. **Full** fits Max: the morning plan runs itself with its extras, Sonnet
is the default, and openers get prepared. Respect the effective settings: never start a run she
did not ask for when the settings say not to, and prefer batching several
queue items into one run.

**The preset is not all-or-nothing.** `config.json` may carry an
`ai_features` object that overrides the preset key by key — set from the
**Usage page** (`brain/usage.html`, generated by `build.py`), which also
shows the ledger, explains plan limits to a Pro user, and hosts the
**usage audit**: `/usage-audit` (a page button or a typed command) reads the
ledger, the run logs and a few conversations, then writes
`brain/usage-audit.md` — where the spend went, which habits cost extra, and
what would cost less. The page renders the latest report.

```
"ai_features": {
  "morning": true|false,             // the scheduled 7am Claude run
  "model":  "haiku"|"sonnet"|"opus", // default when no model was picked
  "openers": true|false,             // prepare openers/drafts unasked
  "news":    true|false,             // the daily news breakdowns
  "extras":  true|false,             // the morning's small model calls
  "plan_pct": 75,                    // plan share before a page run asks twice
  "daily_runs": 10                   // runs/day, when the plan can't be read
}
```

A key that is absent follows the preset. The presets live in ONE table,
`usage.PRESETS`; `ai_features()` in serve.py resolves it for the pages, and
`usage.switch(key)` for a tool that gates itself. morning.sh/.ps1,
sessions.py, news.py and the `/today` command read the same config keys. When judging what to do in a
run (openers, model choice), check `ai_features` before falling back to `ai`.

**The morning extras** (`extras`, 8 Oct) are the small calls the morning
job makes besides the plan: task-wording suggestions (`tasklint.py
--suggest`), the weekly writing lessons (`lessons.py propose --if-due`), the
study-guide update (`guide.py --all`) and dates read from new class slides
(`school.py --scan`, which falls back to its no-model reader). Each tool
checks `usage.switch("extras")` itself, because morning.sh is on the
security watch list and a gate there would ask for her Touch ID. Asked for by
hand (a named course, `propose` without `--if-due`), they run regardless.

`news: false` is the last scheduled spend a Careful plan can drop: with the
7am run and the extras off, the daily breakdowns are the only model call
the morning job makes. The briefing itself is free either way — it just stops explaining the
jargon. `news.py` reads the key directly (`_explainers_on`), so the switch
holds for a terminal `news.py fetch --explain` too.

**The plan limit is a percent** (`plan_pct`, 1 to 99; absent means none;
her ask, 8 Oct). Once the five-hour window or the week passes it, a run
started from a page button (`/api/agent`) is refused with a message naming
the meter and when it resets, and the page asks once more before going
ahead (`anyway`). It reads `plan_usage.current()`: a reading at most 30
minutes old, with a window whose reset has passed counted as 0. It counts
all her Claude use, which is the point: past the line, the rest of the
window stays hers. The pages find the refusal by "you set." (the run
limit's by "you set for today"), so keep those words.

**The run limit** (`daily_runs`, a whole number; absent means no limit)
counts runs only (see the ledger, above): what the Usage page's "Today: N
runs" card counts, both through `usage.runs_today()`. With a plan limit
set it only applies while there is no recent reading: another OS than
macOS, or Claude Code's login lapsed. Without a plan limit it applies
always. Scheduled work is never blocked by either.

It used to be dollars (`daily_cap`). On a subscription nothing is billed
per token, so the ledger's dollar figure is only a size signal, and a
limit in dollars measured the wrong thing. The old key is never read: a
leftover `2.0` would otherwise become a two-run limit. It is dropped the
next time any switch is saved.

The page offers 50, 75 and 90% for the plan, and 5, 10 and 20 runs. On
this brain's ledger (30 days to 28 Sep 2026: about 180 runs, 6 a day; small
calls were still counted then), 23 days had 5 or fewer and 28 had 8 or
fewer. The two outliers were a long conversation day (25) and a
draft-eval day (67). So 5 is a quiet week, 10 is an ordinary busy day with
room to spare, and 20 is a heavy working day.

## The two recommended shapes

`AI_PLANS` in serve.py names the two known-good states, and `/api/aiplan`
applies one in a single write: the preset, plus the overrides that shape
needs, with every other override cleared.

| | Pro | Max |
|---|---|---|
| Preset | Careful | Full |
| 7am plan | off | on |
| Default model | Haiku | Sonnet |
| Openers | off | on |
| Morning extras | off | on |
| Plan limit | 75% | none |
| Run limit | 10 runs, when the plan can't be read | none |

Pro's 10 leaves room for the comfortable Pro day: one or two batched page
runs plus a conversation's turns. A shape saved before 8 Oct (10 runs and no
plan limit) now reads "your own mix" until Pro is tapped again.

Neither shape touches the **night shift** or **privacy**: turning the
night shift on means a terminal setup command the page cannot run, and
privacy is a choice about what runs may read and send, not about spend. The
night shift keeps its own switch; privacy has its own page
([privacy.md](privacy.md)), which can hold the Recordings switch (never turn
it on) when transcripts are locked.

`ai_features()["plan"]` reports which shape the settings currently match, or
`"custom"` — that is what lets the pages answer "am I set up for Pro?" without
making anyone read seven switches.

**The plan question is asked before the first brain dump**, not after: the
onboarding build run is the biggest single spend of anyone's first day, so
asking afterwards asks after the money is gone. The step lives in the dump
overlay (`_AI_SETUP` in build.py), shows the two cards plus every individual
switch under "Set each one myself", and marks itself answered in
localStorage (`ai-plan-set`) so it appears once. The same screen carries the
style chooser (the ⋯ menu's skin chips) — a tap restyles the page live and
saves through `/api/appearance`, so the first look is also chosen before the
first build. Skipping it (closing the
overlay) leaves it unanswered, so it comes back. Everything in it stays
reachable afterwards on the Usage page.

Two jobs sidestep the preset: `/sync` and `/discover` (`LIGHT_JOBS` in
serve.py) default to Haiku even in Full mode — they are mechanical reads and
Sonnet buys nothing there. An explicit pick, or a default-model override on
the Usage page, still wins.

**Openers are the proactivity dial.** When they are on, don't just list work
— *open* it: look up the number and put it in the task, draft the first
message into `brain/drafts/`, research the train times into the task note
(`/today`'s Openers rule). The boundary never moves with the dial: an opener
is preparation she approves, never a send, purchase, submission, or anything
irreversible. With openers off, prepare nothing unasked.

Queue items may carry a `model:` field (`haiku`, `sonnet`, `opus`, `fable`)
that she picked. Respect it — it is her choosing what to spend. If a job
clearly needs more than it was given, say so in the Outcome rather than
silently deciding. Opus **is** available on Pro plans these days, but it
drains a small allowance fastest — so careful mode never chooses it FOR her;
an explicit pick (a queue card, the Usage page's default-model switch) always
stands.

**Fable** (added 2026-09-10) is the fourth pick, and the one for prose: a
letter to Bay, a school essay, a message that has to land. It costs
roughly twice Opus per token (`RATES` in usage.py), so it is never a default
— careful mode and full mode both ignore it unless she picks it. Two things
to know when touching the code: the list of pickable models and the id each
one needs live in **usage.py** (`PICKABLE`, `cli_model`), and every picker
reads from there — adding a model is one edit. And `claude --model fable`
comes back 404; it goes by `claude-fable-5`, which is what `cli_model`
returns.

`MAX_ASK_CHARS` in serve.py caps a single pasted ask at 200k characters —
about 50k tokens. That is a real ceiling on a small plan, not a formality.
