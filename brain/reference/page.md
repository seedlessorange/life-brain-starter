# The page: five places and one box

Since 28 Sep 2026 ("The brain, redrawn": the plan is
`design/the-brain-redrawn.html`, the decision is in `decisions.md`). Load this
when a task is about where something shows on the page, or when adding a
card, a tray item or a way to talk to Claude.

## The rules the layout follows

- **Each place answers one question.** A card that does not answer its
  place's question belongs somewhere else. `route_views()` in build.py is
  the one place that moves a card between views.
- **Everything has one home.** A task lives on its front, a person on People,
  a meal in the Kitchen. Anywhere else it shows is a reference that opens the
  same card with the same buttons.
- **One box to talk to Claude**, on every page (chrome.py `ask_block()`).
  Never add a new text box that sends to Claude: open the box instead, with
  `window.brainBox.open({scope, intent, text, paths})` or an element carrying
  `data-box` (`data-box-ws`, `-task`, `-person`, `-src` + `-label`,
  `-intent`, `-text`).
- **One tray for what the brain proposes.** Anything waiting on her decision
  is a `tray_item()` in build.py's For you, in the order send, answer,
  confirm, read. Never a new standalone review card. The page's own
  questions (`model.asks()`, drawn by `tab_asks.py`, answered by serve.py
  `ask_answer`) and the lines of questions.md are one ranked list: dated
  first, then what shapes this week's plan, then housekeeping, oldest first
  inside a rank. Three show, plus any dated one; the rest sit behind "N more,
  none urgent". Each question has one faint reason line. A tap the code can
  apply shows a receipt with Undo. The page's own asks are one tap each, the guess marked `.primary` only when there is evidence for it, and a
  "not yet" quiet for 14 days in config `asked` (8 Oct audit). A project
  with three or more late tasks is one question, not one per task: "Go
  through them" lists each for three days past the daily limit, with Done,
  Still on, Next week (a real new date) and Let it go; "Let them all go"
  drops them. A task on today's plan never joins a pile, and prep for a
  named day that has passed ("ready for its 8 Oct gate",
  `model.event_passed`) goes to Probably done instead (10 Oct).
- **One grouping of fronts: the area.** Rooms carry the `area` of her life;
  wings retired.
- **Machinery lives under the hood**, behind the gear.

Four more since 7 Oct ("Fewer doors": the plan is `design/fewer-doors.html`,
the audit behind it `design/ux-audit-2026-10-07.md`):

- **A second door replaces the first.** When something new does what an
  existing button already does, one of them goes.
- **Her words choose the mode.** Claude works out what she meant. A switch
  exists only when it changes where her words go: kept without AI, kept
  private, masked for another AI.
- **One "behind" number per page,** counted one way everywhere.
- **The build keeps count.** `budget.py` holds the limits (header controls,
  the box's ⋯, a task's ⋯, a task row's buttons, page lengths); the
  self-test fails when a count goes over. A cut lowers its limit; raising
  one is her decision, never a fix for a failing build.

Four more from her 8 Oct review of the week ahead ("M4 — the ranking
function, gate readiness and the…", "and 7 more" dropping to a new line):

- **A task shown away from its front names the front.** Wherever a task
  appears outside its project (the week ahead, This week, the When card,
  For you), it carries the project as a `.fc-proj` chip.
- **Whole titles.** A task title wraps or clamps with CSS (`-webkit-line-clamp`,
  the full text in `title`), never `clip()`ped mid-word in Python.
  `budget.py --measure` counts titles that end in "…" and fails above zero.
- **A fold opens in place.** "Show N more" is a `<details>` whose rest
  appears under the shown items, in the same list, never a link that
  lands somewhere else.
- **The words are checked too.** A task line that won't read cold (a code,
  a bare label) is caught by `model.unclear_reason`; `tasklint.py` drafts a
  plainer wording each morning, and For you offers it with "Use this
  wording" or "Keep as is". A task the brain can verify itself goes in
  `model.SETTLED`, so "Probably done?" says what it checked.

## The places

| Place | Question | Views and parts |
|---|---|---|
| Today (`#/today`) | What do I do now? | the day, the three (with "Not today, and why"), the Friday hour on its day, For you, the one list under the three since 20 Dec: Reply (the plan's chases and owed replies, minus anyone a For you draft already answers) first, then its rows, five on show, then "Due by <day after tomorrow>" (every task due by then, by area; the late ones folded behind one figure counted like the Week's "Already late"), then ONE "Show N more" holding the rest, the none-urgent and the 14-day-old lines as labelled runs; "Check mail for tasks" at its foot; rail: the calendar, Today's rhythm (habits as ticks and one line on the week, the squares and the 12-week grid on Life; tonight's dinner, routine lines), and from 17:00 on her clock Today so far. With nothing for the rail, Today is one column at reading width (17 Dec) |
| Plate (`#/plate`) | What's on my plate this week? | List (by area, finish lines on top as rows, the ones past their date as one fold with a "New date" door to the box each; rail: horizons, where attention went; foot: pages with no open work, the big questions, the idea shelf, audit an area) · Week (`#/week`, the week grid and the week ahead, whether the fortnight fits) · Map (`map.html`). "Claude can get ahead" and "What the ranking can't see" are For you lines since 7 Oct |
| Jobs (`#/jobs`) | Where is my job hunt? | the season slot for a search: a tab only while config `jobs.on` is true (`chrome.jobs_on()`). Needs you (chases, stale roles), In play by stage, New roles by company; rail: what you look for, companies you follow, found one yourself. `tab_jobs.py` |
| School (`#/school`) | What does this term need? | the season slot: a tab only while config `now.areas` holds School and `now.until` has not passed (`model.school_tab_on()`) |
| People (`#/people`) | Who needs me? | Needs you (one headline row whose lead is the count to answer, then Focus, Today's five, You owe a reply, Gone quiet, Outreach; rail: Up next; the kept count is a faint line on Everyone) · Everyone (`#/everyone`: search, filters, the shelves, Dormant, archived, duplicates, the sorter) · Circles (`map.html#circles`). Needs you and Everyone are one section with a switch: page.js sets `data-ppl`, page.css shows `.pneedonly` or `.pall` |
| Life (`#/life`) | How am I living? | Overview (the habits lead in the wide column as a table, the last eight weeks then this week day by day; Season and Out there under them (Out there: the scout's starred picks, each with "+ Season"); Tonight, Routine, Learn and Journal in the side column; on a phone Tonight comes first) · Season (`#/season`; Out there at its foot, the picks first under "Top picks") · Kitchen (`cook.html`) · Routine (`routines.html`); Learn and Journal are cards on the overview |
| News (`#/news`) | What is going on out there? | the briefing (`newsview`). A part of Life until 8 Oct, when she asked for it in the bar; the header limit went to 13 for it |
| Under the hood (`#/hood`, the gear) | How does the brain run? | Settings (jobs and runs, the queue, what Claude finished, recordings, the look; rail: connections, AI and spend, the brain's memory) · Make it yours (`#/yours`, tab_yours.py, 24 Oct: Fit it to you and Runs on its own (26 Oct, autoruns.py: the night shift's row moved here from Connections; Schedule it with Touch ID where the morning or night job isn't scheduled, and Wake the Mac for it, 21 Dec), Your runs (mine.py; Try now, Switch on with Touch ID, Change through the box, the last result folded), Your rules for Claude (brain/mine/rules.md, edited in place), Fix and improve (tab_fix.py over fix.py: Something's wrong? runs the self-test and hands the report to the box, Change how it works opens the box, Recent changes with Undo by git revert, Pack my changes writes code and run changes to one file and never sends); rail: Learned from you (kept lessons), Parts of the brain, What the morning plan checks; [make-it-yours.md](make-it-yours.md)) · Usage (`usage.html`) · Privacy (`privacy.html`, privacy_page.py; [privacy.md](privacy.md)) · Conversations (`sessions.html`) |

A project's page is `rooms.html#room/<slug>`, reached from its row ("Its
page") or its finish line. A bare `rooms.html` goes to the Plate. The old
`#/claude` hash lands under the hood.

## Parts of the brain (8 Oct)

Her ask: let someone who wants less of the brain switch parts off. Under
the gear, in Make it yours since 24 Oct, "Parts of the brain" lists People, Habits, Routines, Kitchen,
Season, Learning, Journal, News and the Job hunt, each with Turn off /
Turn on (`/api/parts`, `tools/parts.py`). Off takes the part out of the
bar (People, News; Life once all six of its parts are off), off Life's
switch and cards, off Today's rhythm, out of the tips and the tour, and
stops its own background work. Its view says "<Part> is off" with the way
back, for an old link. Its files stay. A new part-specific card asks
`parts.on(<part>, cfg)` before it draws.

## Home views

Someone in a busy month wants less on Today than someone in a quiet one. The
blocks of home can be switched off, a set of choices is saved under a name (a
view), and each phase (`now.phase`) remembers its view. Hiding a block only
changes home: the part behind it keeps running and keeps its own page. The
rules and the planners are in `tools/home.py`; config `home` is described in
[files.md](files.md).

- **The blocks** (`home.BLOCKS`): on the deck, Claude this week, Counting
  down, After the three and Skills; under it, the day line, Also due, Quick
  replies, the calendar (the When card), Today's rhythm and Today so far. The
  Week strip is not one: it lives on the Plate. Never hideable: the three, the
  plan, For you and the count of late tasks. A block whose part is off
  (`parts.on`) is hidden too.
- **Always in the page.** Each block carries `data-home="<id>"` on its
  outermost element (`home.mark()`), and a hidden one `data-home-off`; page.css
  hides it, or shows it faint and dashed under `body.home-edit`. With Also due
  hidden, one line (`.homelate`) keeps the late figure, linking to the Plate,
  in the fold's own words. With the day line hidden its chips go and the door
  stays. When every card of the rail is hidden Today folds to one column.
- **The door** is the day line's phase chip, now a button; with no phase set a
  faint "Home" chip ends the row. It opens a small menu: the view names with
  the current one ticked, then "Edit what shows". There is no control in the
  top bar.
- **Edit mode** (`body.home-edit`, page.js): a bar at the top of Today,
  "Editing home: <view>", with "Save as…" and "Done"; an eye on every block,
  flipped at once and posted (`/api/home`, `op`: toggle, pick, save_as, rename,
  delete). A failed post puts the block back and shows the quiet hint. Esc or
  Done leaves. Toggling on Everything makes a view called Lighter and binds it
  to the phase.
- **Make it yours** has a Home row just above Parts of the brain: the current
  view as a chip, "Edit what shows", and Rename and Delete for each saved view.
- The state is in config.json only, never in the browser.

## The box

- **Scope:** none (the whole brain, source "The brain"); a task, workstream
  or person (a conversation in the brain's folder opened with context.py's
  pack, source "brain"); or a project folder (`src`: the conversation works
  in that repo). Intents that write into the brain (update, draft, dump)
  move a project scope to the brain's side of the same front.
- **No modes to pick** (7 Oct). Claude reads what she means: a
  conversation in the brain's own folder is told once how (`box_rules.py`
  READ_HER: tick, file, draft with the writing rules, critique, frameworks,
  a brain dump, or just answer), and voice's update reads the same rule.
  The + menu holds three switches, each changing where the words go: just save it
  (`/api/capture`, no model), private journal (`/api/queue` mode journal,
  no model), hide the names (anonymize.py; text carrying its placeholders
  gets the names put back). The other intents stay in code for buttons
  that send them for her (Prepare application drafts, the security card
  looks into it first, a project's brain dump): `brainBox.open({intent})`.
- **The composer** (stage 2): one rounded container (focus ring on the
  whole of it) holding attached files, the words, and one row: (+) on the
  left, chips only when they say something (Reads narrowed, with × to reset;
  what it is about; a mode; Start it for me), the picker "Sonnet · normal"
  (model and thinking, one popover), a round send that is a stop square in a
  turn. (+) opens one menu: Attach files, what it reads, the three switches
  (no paperclip, no ⋯). One short chip sits in the row, more take a line above.
  Reads is kept on the conversation (`/api/sessions/reads`, returned as
  `reads`; an older server 404s and the page keeps it in memory). The
  plain-chat line the box adds when Reads is narrowed is Claude's, not hers:
  the bubble and the title strip it (`said()`, `sessions._her_words`).
- **Talk** is a button in the bar on every page and every style again
  since 9 Oct (`orb.button_html()`, through `data-talk`), just before ✦ Ask.
  Her words: "chatting back and forth is very important and it seems
  hidden". From 7 to 9 Oct it was only the box's mic, which went when the
  button came back (one door). On Orbit's Today it talks through the deck's
  orb while the deck is on screen; elsewhere the spoken conversation opens.
  Space still starts it. Under 1280px it is the orb alone, round; the bar
  also drops the name under 1100px and closes up the tabs at 761 to 860px,
  so seven tabs and a long name fit. An unsent line stays in the box across
  pages (`ask-draft`), which is what the ✎ ramble note did.
- **Start it for me**: opened from a task's ✦, the box offers the legwork
  run (page.js `window.brainStart`, a just-do-it queue item); what she
  types goes with it as precisions.
- **Receipts** come from the turn's own "Wrote"/"Edited" steps, never from
  what the model says it did.
- **The reader** (17 Dec): every document an answer links to, and every
  file chip under an answer, opens in one reader with Copy, Edit, Save a
  copy (a name, then Word, PDF or Markdown, then a To share folder or
  Downloads), Open in its app and Show in Finder. Her complaint: a document
  opened in the chat could not be copied, edited or saved anywhere she
  chose. `convo_doc` in serve.py finds the file from the conversation and
  the name the answer used; Edit off the Files list is only for a draft
  the conversation itself wrote (security.md, 17 Dec). The Conversations
  page's side pane is the same reader (`brainBox.reader`). A chip for a
  file that is not a document shows it in the Finder.
  **Beside the chat** (20 Dec): each file the reader can show is a card
  under the answer (icon, name, page / document / PDF / image / table);
  the rest stay chips. In Full screen from 1100px the reader is a pane
  right of the thread (`.side` on the panel, × closes, the thread keeps
  its scroll); narrower, in the side panel and on the phone it covers the
  thread with "back". A turn she watched that wrote a showable file opens
  it by itself in the pane (never when covering; not again on a file she
  closed; not the brain's own files), and a later edit of the open file
  redraws it. Pages, PDFs, pictures and CSV come from
  `/api/sessions/doc/raw` and `/api/files/raw` (security.md): a page in a
  frame with `sandbox=""` (no scripts; Open in its app runs it in her
  browser), a PDF in a frame with no sandbox attribute, a table cut at 500
  rows, every cell as text. A reply without the raw routes' guard header
  is an older server: `OLDRAW` turns the cards back into open-in-its-app.
  Claude is told (`box_rules.READ_HER`) to write pages as one script-free
  .html in `brain/files/pages/` (gitignored, a `waiting` run may write it
  and creates the folder). docs.py lists that folder as the Files kind
  Pages with no static url, so Files opens each one through the raw route,
  sandboxed like a conversation's page. A table cuts at 100 columns and
  500 characters a cell. On the Conversations page the frame is at least
  70vh tall.
- **Its thinking shows** (21 Dec, her ask): the working line is the newest
  thought while it thinks, and the steps fold has a "Thought" line before
  each step and the answer (`th`, sessions.py; "Thought it through" when
  there were no steps). The 5.5 models send thoughts without words unless
  asked: Claude Code from 2.1.300 gets `--thinking-display summarized`
  (a hidden flag, so gated by version), and the picker's Normal thinks
  briefly, Harder and Hardest map to `--effort high` and `max`, with
  thinking budgets as the fallback on an older Claude Code.
- **The thread keeps what happened** (17 Dec): every step of a turn is
  kept (sessions.py; the newest 40 with their command and output), a step
  opens in place, the working line shows the newest narration, an answer's
  own "Left for later" list is a closed fold whose items only fill the
  box, and the empty box lists the answers she has not read from the last
  two weeks. The header chip counts her own asks; status notes are counted
  apart. A conversation opened by name (`brainBox.openConvo`, a
  `data-box-convo` link) stays open; one older than the list keeps opens
  on the Conversations page.
- **Answers land in the thread** (17 Dec, her decision): a queued ask's
  answer lands once (`land_queue` in serve.py) in the conversation it was
  sent from, or in the day's "Done for you": her ask, the run's steps,
  the outcome. Steps land only when the run had one ask to work, and keep
  one line each. The For you Read line then shows the outcome's first
  line and "Open the conversation"; an ask resting on someone else's
  words keeps "Carry on". Her next message there carries the landed
  answer to the model once (`add_landed`, sessions.py). Spoken and
  Telegram exchanges are kept the same way in "Said out loud" and "On
  Telegram" (`land_exchange`), without an unread mark and never handed to
  a model. Every landed event carries `via`; corrections.py and `fork`
  skip those. Nothing in the box sends `convo` yet: "queue it for later"
  always starts from no conversation.
- **What gets opened is counted** (opens.py, 17 Dec): tabs, folds and
  buttons by name, never content, in `brain/.opens.json` (git-ignored).
  Under the hood lists each with its count, for deciding what to retire.
- **For you** on Today shows five, the rest one click away; the panel reads `/api/tray` (build.py writes
  `brain/.tray.json`); each line is a door to the item on Today. "Got it" on
  a Read item stores its id in config `tray_seen`.
- Attachments ride as `files` (uploads) or `paths` (files already in the
  brain) on `/api/sessions/new` and `/say`; the server names them by full
  path (`attach_note`).
- **Files** is the list pane's second tab (docs.py, 28 Sep): drafts,
  transcripts, study guides, book notes, Word files in the brain, and
  what changed lately in her project folders, newest first. Her question
  was where a transcript or a new document can be seen, opened and fixed.
  The page knows ids only; `/api/files/read`, `/save` and `/open` look the
  id up again in a fresh list, so no path from the page reaches a file
  (security.md, finding 11). Markdown inside the brain edits in place (git
  is the undo); project files, Word files and PDFs open in their own app
  or the Finder, never edited here. Word previews from its own XML, study
  guides show in a frame, a confidential-named file is never previewed,
  and the journal is never listed. New documents from the last three days
  are Read lines in For you with an Open button (`data-openfile`), except
  message drafts (already Send lines) and batch re-renders.

## The task row

Every task, everywhere: the tick, then ✦ and ⋯ (`md.row_buttons`, one
copy for the plan rows and build.py's `taskrow`). On a laptop ⋯ shows when
she points at the row; on a touch screen it always shows.

- **After a tick** a line opens under the row, "Anything follow?" (page.js
  `followLine`). Enter posts `/api/task/follow`; serve.py `task_follow` has
  a small model (llm job "follow") say whether it is a next step (a new task
  under the ticked one, on its front even when ticked from Today), an
  answer (queued to be filed; the task line is left alone), or a hand-off
  (a chase task waiting until the day she named, Ball and Since moved
  together). Unsure, it asks with three buttons. Left empty, the line folds
  away after eight seconds; while it is open the page holds its refresh.
- **⋯** groups the rest: When (deadline, how long, park, block time), Change
  (reword, drop), and On today's three (kick, swap, another day, move).

## Where the code lives

- `build()` in build.py builds the shared state (the ranked workstreams,
  people, the queue, the For you lists), then calls one file per place:
  `tab_today.py`, `tab_plate.py`, `tab_people.py` and `tab_hood.py`, each a
  `render()` that takes only what it needs. Life, Season, News and the page
  assembly stay in `build()`. Shared card helpers (`tray_item`,
  `area_groups`, `route_views`…) stay in build.py and the tabs import them.
- A new card goes in its place's tab file. A helper two tabs need goes in
  build.py. Check the change with `python3 brain/tools/rebuild.py`.
- Server endpoints are named methods in serve.py's `Handler`, each marked
  with its path: `@on_post("/api/tick")`, or `@on_get("/api/tray*")` where
  `*` means a prefix. The first match in definition order wins.

## Your areas

The areas of her life (each project's `Area`) are set on the Your areas
card under Make it yours, straight after Parts of the brain. One row per
area, in order: its colour, its name (typed over, Enter renames it in every
project, room and setting), hours a week, an end date, up and down, Merge
into another area, and Remove once no project is in it. Add an area at the
foot. Every control posts to `/api/areas`; `tools/areas.py` plans the change
and holds the rules (names up to 40 characters, a rename onto a name in use
is a merge).

- **Order.** Once she moves an area, `area_groups()` (Today's lists) and the
  Plate's Ticking over follow her order. Without one they work as before:
  most pressing area first, Ticking over by name. The Plate's Needs you,
  Where your attention went and Audit an area keep their own orders.
- **Hours and end date** show as chips beside the area's heading on the
  Plate: "5h a week", "until 30 Apr", and "ended 30 Apr" once the date
  passes. An area with neither shows nothing.
- **Presenting mode** hides areas by name. A rename or merge from the page
  puts the new name in the old one's place in that list (through the
  server's privacy path), so a hidden area stays hidden. The command line
  (`areas.py rename`) cannot change that list, and says so.
- **A new phase** (`now.phase` unlike `areas.phase_seen`) brings one
  housekeeping question in For you: "New phase: … Same areas?". Both answers
  note the phase; Change them opens Make it yours.
