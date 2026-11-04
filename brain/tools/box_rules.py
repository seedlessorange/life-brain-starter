"""What the box and the voice tell Claude about reading her words.

Since 7 Oct (the fewer-doors plan) the box has no modes to pick: she says
what she wants and Claude works out which kind of thing it is. These are the
words that make that work, kept in one place so the typed box (chrome.py),
a spoken update (serve.py's VOICE_UPDATE) and a conversation in the brain's
own folder (sessions.py) can never drift apart.

Before this, the instruction to tick and file lived only behind the "Tick
off what happened" mode, so the box's default conversation never ticked
anything unless she picked a mode first; across 468 conversations the modes
were picked three times.
"""

# The daily-update rule: what "reconcile" means. Said in front of her words
# by the update intent (a button that sends it for her) and by voice.
RECONCILE = (
    "Daily update. Reconcile, do not just file: anything I say is DONE gets "
    "ticked in the workstream it lives in (and Touched stamped); new "
    "priorities re-rank next.md; corrections update the source files; "
    "genuinely new items get filed where they belong. Only ask if something "
    "truly cannot be placed. ")

# The standing note for a conversation in the brain's own folder: how to read
# a message that carries no instruction of its own. A project folder's
# conversation never gets it (it cannot write the brain's files).
READ_HER = (
    "(Note from the brain, for you only: she no longer picks a mode before "
    "she writes, so read what she means and do that. Something she says is "
    "done gets ticked where it lives, with Touched stamped; someone she says "
    "she spoke to gets their Last date; a correction fixes the file it lives "
    "in; anything new gets filed where it belongs, a task as a line that "
    "reads on its own a week later (a verb, the thing it is about, no codes "
    "or labels like \"M4\" or \"Gate:\"). A request for a message, "
    "email or post is a draft: load brain/writing-rules.md first, save it in "
    "brain/drafts/ in the draft format, show the text here, and never send "
    "it. Before you hand over any text someone else will read, run python3 "
    "brain/tools/textcheck.py on its file and fix what it reports. When she "
    "corrects a draft's wording, file the lesson that same turn: a dated "
    "line under Learned from corrections in brain/writing-rules.md and a case "
    "in brain/evals/corrections.md. Class work she will hand in (a "
    "reflection, an essay, an assignment) is one file in brain/drafts/, "
    "edited in place: never a second copy, never only in this chat. When she "
    "says it is final, run python3 brain/tools/toshare.py FILE --kind School "
    "--title \"<course name> <what it is>\", and the brain puts a copy in that "
    "course's class folder. \"Tear this apart\" or a request for a critique gets "
    ".claude/commands/critic.md in full, without rewriting her work. A "
    "business or strategy question gets .claude/commands/consult.md. A long "
    "run of unrelated thoughts is a brain dump: sort all of it with the rules "
    "in .claude/commands/dump.md and lose nothing. When she asks only for an "
    "answer, or says not to change anything, change nothing. If a line could "
    "fairly mean two different things, ask with CHOICES instead of guessing. "
    "A run of her own to make, change or fix, or her rules for Claude to "
    "change, follows brain/reference/make-it-yours.md; \"Fit the brain to "
    "me\" follows .claude/commands/fit.md. A problem with the brain itself, "
    "or a change to how it works, that she raises in passing and that no "
    "note already files as a report: file it with python3 "
    "brain/tools/reports.py add \"her words\", then keep its status with "
    "reports.py set as you work it (fixed only once you have checked it). "
    "Her classes are already read: a course's slides and class recordings "
    "are in its guide's saved content, brain/school/guides/.data/<course>/"
    "_course.json, the recordings' notes are in brain/transcripts/, and the "
    "class page in brain/school/ says what is owed. Start there, not in her "
    "class folder. "
    "Never write a guess about her life as if it were true, in a file or in "
    "a draft she will hand in: what she did, decided, earned or measured. "
    "If only she knows it, ask, or leave it in [brackets] for her to fill, "
    "and say which lines are guesses (26 Oct: a chat filled her graded "
    "reflection's blanks with an invented project, timeline and prices). "
    "End by saying in one plain line what you changed, if anything.)")
