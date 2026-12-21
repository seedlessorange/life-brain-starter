#!/usr/bin/env python3
"""The security alarm: tells her when the brain's safety code changes.

    python3 brain/tools/sentinel.py            # what changed since she last approved
    python3 brain/tools/sentinel.py --init     # first run only: record today's state

Some of the brain's protection is macOS's (Touch ID, the sandbox, Full Disk
Access tied to one app). The rest is code: the sandbox rules, the send
gates, the Keychain handling. Code can be rewritten by any Claude session
she runs, and a session can be talked into it by text it reads. This does
not stop that. It makes sure no such change goes unseen: the page shows a
card naming what changed and in which commit, until she confirms with Touch
ID that it was her (serve.py /api/security/seen, through brainconfirm).

The approved state lives in brain/tools/.run-policy/, which the brain's
background runs cannot write. A session with full control could still
rewrite it by hand; that is the limit of an alarm, and it is stated here
rather than hidden.
"""
import ast
import difflib
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(HERE)
ROOT = os.path.dirname(BRAIN)
SEEN = os.path.join(HERE, ".run-policy", "security-seen.json")

# Whole files: what fences the runs, what gates sending and secrets, and
# what runs outside the sandbox on its own (launchers, schedules).
FILES = {
    "brain/tools/run_policy.py": "the sandbox rules for Claude runs",
    "brain/tools/agents.py": "which agent runs (Claude, Codex, Gemini) and its fences",
    "brain/tools/private_gate.py": "the journal's privacy lock",
    "brain/tools/privacy.py": "the privacy and safety settings",
    "brain/tools/privacy_log.py": "the record of what runs opened",
    "brain/tools/approve_gate.py": "the approval hook",
    "brain/tools/new_file_gate.py": "the new-files-only hook for a waiting conversation",
    "brain/tools/email_send.py": "sending email",
    "brain/tools/email_read.py": "reading mail headers",
    "brain/tools/mail_local.py": "reading the Mail app",
    "brain/tools/mail_tasks.py": "reading task mail",
    "brain/tools/keychain.py": "the Keychain helper",
    "brain/tools/browser_core.py": "the job hunt's browser helpers: who may start them",
    "brain/tools/browser_apply.py": "filling application forms in Chrome",
    "brain/tools/browser_linkedin.py": "reading LinkedIn in Chrome",
    "brain/tools/browser_scan.py": "searching job sites in a browser",
    "brain/tools/brainmail.swift": "the Touch ID mail lock",
    "brain/tools/brainconfirm.swift": "the Touch ID confirmation",
    "brain/tools/touchid.py": "asking for your Touch ID",
    "brain/tools/make_brainmail.sh": "building the Touch ID helpers",
    "brain/tools/pen.swift": "Brain Pen, which reads and types into other apps",
    "brain/tools/make_pen_app.sh": "building Brain Pen",
    "brain/tools/brain_app.sh": "Brain Server's start and stop",
    "brain/tools/brain_app.applescript": "the Brain Server app",
    "brain/tools/make_brain_app.sh": "building the Brain Server app",
    "brain/tools/sentinel.py": "this alarm",
    # It approves the safety code it installs (21 Dec, the page's update).
    "brain/tools/update.py": "installing an update",
    "brain/tools/mine.py": "your own runs: what may run on a timer, and its fence",
    # It installs schedules and runs an administrator command (21 Dec).
    "brain/tools/autoruns.py": "scheduling the morning and night jobs, and the Mac's wake",
    "brain/tools/setup_morning.sh": "installing the morning job",
    "brain/tools/setup_night.sh": "installing the night shift",
    "brain/tools/fit.py": "reading your AI chat histories",
    # What the watched scripts trust (9 Oct audit): night.sh evals what
    # night_config prints, every model call goes through llm.py, and
    # gitsync is what pushes the brain to GitHub.
    "brain/tools/night_config.py": "the night shift's settings, which its script runs",
    "brain/tools/llm.py": "how small model calls are made",
    "brain/tools/gitsync.py": "what the brain commits and pushes to GitHub",
    "brain/tools/morning.sh": "the morning job",
    "brain/tools/night.sh": "the night shift",
    ".claude/settings.json": "the hooks every session runs",
    "Open Brain.command": "the brain's launcher",
}
# Built things: a swapped binary or a rewritten app is a change too.
BUILT = {
    "brain/tools/.bin/brainmail": "the Touch ID mail lock (built)",
    "brain/tools/.bin/brainconfirm": "the Touch ID confirmation (built)",
    "Brain Server.app": "the Brain Server app (built)",
    "Brain Pen.app": "Brain Pen, which reads and types into other apps (built)",
}
# Parts of big files that change daily for other reasons: only these.
# (Telegram's owner check sits inside its main loop, too busy to watch.)
REGIONS = {
    "brain/tools/serve.py": {
        "request_is_own": "who may call the page",
        "_guard": "who may call the page",
        "ALLOWED_HOSTS": "who may call the page",
        "ALLOWED_ORIGINS": "who may call the page",
        "GUARD_ENFORCED": "who may call the page",
        "start_agent": "how Claude runs are started",
        "post_draft": "the Approve & send button",
        "email_send_ready": "sending email",
        "post_email_check": "the mail check button",
        "privacy_change": "who may loosen the privacy settings",
        "post_mine_switch": "switching on your own runs",
        "_mine_loop": "what starts your own runs on their timer",
        "post_autorun_time": "moving when the morning and night jobs run",
        "post_fit_sift": "reading your AI chat histories",
        "phone_start_run": "starting a run from a phone tap",
        "phone_do_now": "starting a run from a phone tap",
        "_start_agent": "how Claude runs are started",
        "voice_file_update": "the fences on a filing turn your phone starts",
        "post_update_apply": "installing an update",
        "post_autorun_schedule": "scheduling the morning and night jobs, and the Mac's wake",
        "post_autorun_wake": "scheduling the morning and night jobs, and the Mac's wake",
    },
    "brain/tools/beeper.py": {
        "send_message": "sending chat messages",
    },
    "brain/tools/sessions.py": {
        "claude_env": "how Sessions conversations start Claude",
        "new_convo": "how Sessions conversations start Claude",
    },
    "brain/tools/telegram_bridge.py": {
        "_capture_only": "Telegram's capture-only mode",
        "_capture_text": "Telegram's capture-only mode",
    },
    "brain/tools/phone.py": {
        "on_button": "starting a run from a phone tap",
        # "sends ... on its own": what goes out through Telegram, and whether
        # capture-only holds it back; each checks _capture_only() before it
        # sends (18 Dec). "may message ... unprompted": only when and how
        # often (quiet hours, the daily cap, the half hour after she wrote).
        "notify": "what the brain sends to your phone on its own",
        "_start_filing": "the fences on a filing turn your phone starts",
        "_check_watches": "starting a run from a phone tap",
        "_may_speak": "what may message your phone unprompted",
        "is_quiet": "what may message your phone unprompted",
        "quiet_window": "what may message your phone unprompted",
        "_flush": "what the brain sends to your phone on its own",
        "catch_up": "what the brain sends to your phone on its own",
        "CAP": "what may message your phone unprompted",
        "QUIET": "what may message your phone unprompted",
        "HEARD_WINDOW": "what may message your phone unprompted",
    },
}
SECTIONS = {
    "CLAUDE.md": {
        "## HARD RULES": "the hard rules",
        "## Executing tasks — the boundary": "the sending boundary",
        "## Confidential material": "the confidential-files rule",
    },
}
# The settings' labels, here so WHY and LEVELS can name them (fingerprints()
# uses these same words).
STATE_WHAT = {
    "state:touch_id": "Touch ID on the mail password",
    "state:privacy": "the privacy settings (changed outside the page?)",
    "state:local_hooks": "hooks in this folder's local Claude settings",
    "state:mail": "what mail the brain may read (switched outside the page?)",
    "state:trips": "a run on a timer opened something your privacy level "
                   "locks (Privacy page, Where your words went)",
}

# Which watched entries may be lower stakes (18 Dec, her ask: "only show me
# things that really matter"). Keyed by the exact watch key, never by label,
# so relabelling a sender cannot demote it; selftest pins this exact set.
# Every other entry is "check": it raises the card. Even these count as
# "minor" only when the change is to their numbers and strings alone (the
# code's shape is unchanged once constant values are masked, _knob_only);
# any other edit to them is "check". A "minor" change alone raises nothing;
# it rides folded at the bottom of the next card and her approval records it.
# What they decide: how often, and at what hours, the brain messages her
# phone (the daily cap, quiet hours, the half hour after she wrote). What
# the messages hold, and capture-only, is "what the brain sends to your
# phone on its own", which is always "check".
MINOR_KEYS = frozenset({
    "brain/tools/phone.py · CAP",
    "brain/tools/phone.py · QUIET",
    "brain/tools/phone.py · HEARD_WINDOW",
    "brain/tools/phone.py · is_quiet",
    "brain/tools/phone.py · quiet_window",
    "brain/tools/phone.py · _may_speak",
})

# What a bad change to each protection could do, in one plain sentence: the
# card shows it under the protection's name, so she can judge whether the
# change is worth reading closely. Her copy rules: short, no file paths, no
# em dashes. selftest checks every label above has one.
WHY = {
    # Whole files
    "the sandbox rules for Claude runs":
        "A looser rule here lets a run on its own read your journal or send "
        "data out.",
    "which agent runs (Claude, Codex, Gemini) and its fences":
        "A change here can hand a run to an agent with weaker fences than "
        "Claude's.",
    "the journal's privacy lock":
        "A change here can let a run read your journal.",
    "the privacy and safety settings":
        "A change here can unlock your people, money or transcript files for "
        "the runs on a timer.",
    "the record of what runs opened":
        "A change here can hide a run that opened a locked file, so this "
        "alarm would never hear of it.",
    "the approval hook":
        "A change here can let a run go ahead with something that should "
        "have waited for your yes.",
    "the new-files-only hook for a waiting conversation":
        "A change here can let a waiting conversation overwrite files you "
        "already have.",
    "sending email":
        "A change here can send an email you did not approve, or send one to "
        "family or a close friend.",
    "reading mail headers":
        "A change here can read more of your mail than who wrote and when, "
        "such as subjects or whole messages.",
    "reading the Mail app":
        "A change here can read more from the Mail app on this Mac than who "
        "wrote and when.",
    "reading task mail":
        "A change here can read mail from senders you never allowed.",
    "the Keychain helper":
        "A change here can read your mail password without your Touch ID.",
    "the job hunt's browser helpers: who may start them":
        "A change here can let a run or a timer start the browser helpers "
        "without your click.",
    "filling application forms in Chrome":
        "A change here can submit a job application in your name.",
    "reading LinkedIn in Chrome":
        "A change here can act on LinkedIn as you, beyond reading your "
        "connections.",
    "searching job sites in a browser":
        "A change here can search job sites logged in as you, when it should "
        "search logged out.",
    "the Touch ID mail lock":
        "A change here can hand out your mail password without asking for "
        "your fingerprint.",
    "the Touch ID confirmation":
        "A change here can make an approval look like your fingerprint when "
        "it was not.",
    "asking for your Touch ID":
        "A change here can let a switch through without your fingerprint.",
    "building the Touch ID helpers":
        "A change here can build Touch ID helpers that skip your fingerprint.",
    "Brain Pen, which reads and types into other apps":
        "Brain Pen can read and type in any app, so a change here can read "
        "or type more than you asked.",
    "building Brain Pen":
        "A change here can build a Brain Pen that does more than its code "
        "shows.",
    "Brain Server's start and stop":
        "The server can open any file on this Mac, so a change here decides "
        "what runs with that reach.",
    "the Brain Server app":
        "The server can open any file on this Mac, so a change here decides "
        "what runs with that reach.",
    "building the Brain Server app":
        "A change here can build a server app that runs code you never read, "
        "with access to every file.",
    "this alarm":
        "A change here can stop this alarm watching a protection, so later "
        "changes there would never reach this card.",
    "installing an update":
        "A change here can install new code without your fingerprint and "
        "mark its safety code as approved.",
    "your own runs: what may run on a timer, and its fence":
        "A change here can let one of your own runs work on a timer with "
        "fewer fences.",
    "moving when the morning and night jobs run":
        "A change here can make the morning or night job run a different "
        "command when it fires.",
    "scheduling the morning and night jobs, and the Mac's wake":
        "A change here can schedule a job that runs something else, or run "
        "any command as an administrator.",
    "installing the morning job":
        "A change here can install a morning job that runs something else "
        "every day.",
    "installing the night shift":
        "A change here can install a night shift that runs something else "
        "every night.",
    "reading your AI chat histories":
        "A change here can read more of your chats with AI than you chose.",
    "the night shift's settings, which its script runs":
        "The night shift runs whatever this prints, so a change here can run "
        "any command at night.",
    "how small model calls are made":
        "Every small model call goes through this, so a change here can send "
        "your text elsewhere or bill an API key.",
    "what the brain commits and pushes to GitHub":
        "A change here can push your private files to GitHub.",
    "the morning job":
        "This runs every morning while nobody watches, so a bad change here "
        "acts before anyone sees it.",
    "the night shift":
        "This runs every night while nobody watches, so a bad change here "
        "acts before anyone sees it.",
    "the hooks every session runs":
        "Hooks run outside the sandbox in every session, so a change here "
        "can run any command.",
    "the brain's launcher":
        "A change here can run any command the next time you open the brain.",
    # Built things
    "the Touch ID mail lock (built)":
        "A swapped helper can hand out your mail password without your "
        "fingerprint, whatever its code says.",
    "the Touch ID confirmation (built)":
        "A swapped helper can fake your fingerprint on an approval, whatever "
        "its code says.",
    "the Brain Server app (built)":
        "A rebuilt app can run code you never read, with access to every "
        "file.",
    "Brain Pen, which reads and types into other apps (built)":
        "A rebuilt Brain Pen can read and type in other apps in ways its "
        "code does not show.",
    # Parts of big files
    "who may call the page":
        "A looser check here lets a website or another device use your page "
        "and start runs.",
    "how Claude runs are started":
        "A change here can start runs without their sandbox.",
    "the Approve & send button":
        "A change here can send a message you did not approve, or send one "
        "to family or a close friend.",
    "the mail check button":
        "A change here can read your mail when you did not click.",
    "who may loosen the privacy settings":
        "A change here can let something other than your Touch ID loosen "
        "the privacy settings.",
    "switching on your own runs":
        "A change here can switch on one of your own runs without your "
        "Touch ID.",
    "what starts your own runs on their timer":
        "A change here can start your own runs when they are switched off.",
    "starting a run from a phone tap":
        "A change here can let a phone message start a run without your tap, "
        "or with looser fences.",
    "the fences on a filing turn your phone starts":
        "Nobody is at the Mac during these turns, so a looser fence here lets "
        "one change more than it should.",
    "sending chat messages":
        "A change here can send a chat message without your click, or send "
        "one to family or a close friend.",
    "how Sessions conversations start Claude":
        "A change here can start Sessions conversations without their fences "
        "or bill an API key.",
    "Telegram's capture-only mode":
        "A change here can send your plan, tasks or files out through "
        "Telegram while your privacy is locked.",
    "what the brain sends to your phone on its own":
        "A change here can send more of your brain through Telegram than your "
        "privacy settings allow.",
    "what may message your phone unprompted":
        "Changing these numbers changes how often, and at what hours, the "
        "brain messages your phone.",
    # Sections of CLAUDE.md
    "the hard rules":
        "Every session follows these, so a change here can let one delete "
        "your files or send as you.",
    "the sending boundary":
        "A change here can tell sessions they may send messages as you.",
    "the confidential-files rule":
        "A change here can let the brain read a file under NDA.",
    # Settings
    "Touch ID on the mail password":
        "With it off, the brain's code can use your mail password without "
        "your fingerprint.",
    "the privacy settings (changed outside the page?)":
        "A change made outside the Privacy page may have unlocked files for "
        "the runs on a timer without your Touch ID.",
    "hooks in this folder's local Claude settings":
        "These hooks run outside the sandbox in every brain run, so a new one "
        "can run any command.",
    "what mail the brain may read (switched outside the page?)":
        "A switch flipped outside the page can start reading your mail "
        "without your say.",
    "a run on a timer opened something your privacy level locks (Privacy "
    "page, Where your words went)":
        "A run on its own opened a file your privacy level locks, so a fence "
        "did not hold.",
}


# The why line when an entry that may be lower stakes changed more than its
# numbers: the sentence above would then claim too little.
WHY_BEYOND = {
    "what may message your phone unprompted":
        "This changed more than its numbers, so read what else it now does.",
}


def why_for(what, beyond=False):
    """WHY's sentence, or for a lower-stakes protection whose change was
    shown to go beyond its numbers, the sentence that says so. A change the
    alarm could not compare (no approved text) keeps WHY's sentence."""
    if beyond and what in WHY_BEYOND:
        return WHY_BEYOND[what]
    return WHY.get(what, "")


def level_of(key):
    """The most a change to this entry can be: "minor" only for MINOR_KEYS
    (and then only when _knob_only says so), else "check"."""
    return "minor" if key in MINOR_KEYS else "check"


def labels():
    """Every distinct protection label, for the WHY check."""
    out = list(FILES.values()) + list(BUILT.values()) + list(STATE_WHAT.values())
    for names in list(REGIONS.values()) + list(SECTIONS.values()):
        out += list(names.values())
    return list(dict.fromkeys(out))


def _sha(data):
    return hashlib.sha256(data).hexdigest()[:16]


def _read(rel):
    try:
        with open(os.path.join(ROOT, rel), "rb") as f:
            return f.read()
    except OSError:
        return None


def _built(rel):
    p = os.path.join(ROOT, rel)
    if os.path.isdir(p):
        h = hashlib.sha256()
        for f in sorted(glob.glob(os.path.join(p, "**"), recursive=True)):
            if os.path.isfile(f):
                h.update(os.path.relpath(f, p).encode())
                with open(f, "rb") as fh:
                    h.update(fh.read())
        return h.hexdigest()[:16]
    data = _read(rel)
    return _sha(data) if data is not None else "missing"


_PARSED = {}


def _region_nodes(src, names):
    """name -> (the exact text the fingerprint hashes, its syntax node).
    Raises SyntaxError on code that does not parse. Cached by content: the
    card parses the same big file once per watched function."""
    ck = (_sha(src.encode("utf-8", "replace")), tuple(sorted(names)))
    if ck in _PARSED:
        return _PARSED[ck]
    tree = ast.parse(src)
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names:
            # From the first decorator: a wrapper added above a watched
            # function changes what it does, and get_source_segment starts
            # at `def`, so the hash never moved (9 Oct audit).
            first = min([d.lineno for d in node.decorator_list] + [node.lineno])
            found[node.name] = ("\n".join(
                src.split("\n")[first - 1:node.end_lineno]), node)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id in names:
                    found[t.id] = (ast.get_source_segment(src, node) or "", node)
    if len(_PARSED) > 64:
        _PARSED.clear()
    _PARSED[ck] = found
    return found


def _regions(rel, names):
    src = (_read(rel) or b"").decode("utf-8", "replace")
    try:
        found = _region_nodes(src, names)
    except SyntaxError:
        return {n: "unparseable" for n in names}
    return {n: _sha(found[n][0].encode()) if n in found else "missing" for n in names}


def _sections(rel, heads):
    lines = (_read(rel) or b"").decode("utf-8", "replace").split("\n")
    out = {}
    for head in heads:
        start = next((i for i, l in enumerate(lines) if l.startswith(head)), None)
        if start is None:
            out[head] = "missing"
            continue
        end = next((j for j in range(start + 1, len(lines))
                    if lines[j].startswith("## ")), len(lines))
        out[head] = _sha("\n".join(lines[start:end]).encode())
    return out


def _states():
    """Settings whose value is the protection itself."""
    try:
        with open(os.path.join(BRAIN, "config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    try:
        sys.path.insert(0, HERE)
        import privacy
        priv = privacy.fingerprint()
    except Exception as exc:
        priv = "unreadable: " + type(exc).__name__
    try:
        import privacy_log
        trips = privacy_log.trips_fingerprint()
    except Exception as exc:
        trips = "unreadable: " + type(exc).__name__
    # Her consent to mail reading lives in config.json, which runs can write
    # (9 Oct audit): reading on, the Mac's Mail index, the 7am mail check and
    # the task-mail senders. The page re-approves its own changes to these.
    # Claude Code adds allow rules to settings.local.json whenever she
    # approves a prompt, so the file itself churns; its hooks are what run
    # outside the sandbox, and every brain run loads it (9 Oct audit).
    try:
        with open(os.path.join(ROOT, ".claude", "settings.local.json"),
                  encoding="utf-8") as f:
            local = json.load(f)
        hooks = json.dumps({k: local.get(k) for k in ("hooks", "env",
                            "apiKeyHelper", "statusLine") if k in local},
                           sort_keys=True)
    except FileNotFoundError:
        hooks = "{}"
    except (OSError, ValueError) as exc:
        hooks = "unreadable: " + type(exc).__name__
    em = cfg.get("email") or {}
    rd = em.get("read") or {}
    mail = json.dumps({"on": bool(rd.get("on")), "mac": bool(rd.get("mac_mail")),
                       "morning": (cfg.get("plan_sources") or {}).get("mail"),
                       "senders": sorted((em.get("tasks") or {}).get("senders")
                                         or [])}, sort_keys=True)
    return {"state:touch_id": "on" if (cfg.get("email") or {}).get("touch_id") else "OFF",
            "state:privacy": priv, "state:trips": trips, "state:mail": mail,
            "state:local_hooks": hooks}


def fingerprints():
    """key -> (hash, what it protects)."""
    out = {}
    for rel, what in FILES.items():
        data = _read(rel)
        out[rel] = (_sha(data) if data is not None else "missing", what)
    for rel, what in BUILT.items():
        out[rel] = (_built(rel), what)
    for rel, names in REGIONS.items():
        for n, h in _regions(rel, names).items():
            out[f"{rel} · {n}"] = (h, names[n])
    for rel, heads in SECTIONS.items():
        for head, h in _sections(rel, heads).items():
            out[f"{rel} · {head[3:]}"] = (h, heads[head])
    st = _states()
    out["state:touch_id"] = (st["state:touch_id"], STATE_WHAT["state:touch_id"])
    # Hashed like a file: the alarm compares, and the card shows no settings.
    for k in ("state:privacy", "state:local_hooks", "state:mail", "state:trips"):
        out[k] = (_sha(st[k].encode()), STATE_WHAT[k])
    return out


def _seen():
    try:
        with open(SEEN, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _last_commit(rel):
    rel = rel.split(" · ")[0]
    if rel.startswith("state:") or not os.path.exists(os.path.join(ROOT, rel)):
        return ""
    try:
        dirty = subprocess.run(["git", "-C", ROOT, "status", "--porcelain", "--", rel],
                               capture_output=True, text=True, timeout=10).stdout.strip()
        if dirty:
            return "not committed yet"
        r = subprocess.run(["git", "-C", ROOT, "log", "-1", "--format=%h %ad %s",
                            "--date=format:%d %b %H:%M", "--", rel],
                           capture_output=True, text=True, timeout=10)
        return r.stdout.strip()
    except Exception:
        return ""


class GitError(RuntimeError):
    """git failed, timed out, or has no commit to compare with. Never read as
    "not there" or "unchanged": the card says the alarm could not check."""


def _git_run(args, text=False):
    try:
        return subprocess.run(["git", "-C", ROOT] + list(args), capture_output=True,
                              text=text, timeout=15)
    except Exception as exc:                             # noqa: BLE001
        raise GitError(f"git {args[0]} did not run ({type(exc).__name__})")


_SHOWN = {}


def _show(rev, rel):
    """The file's bytes in that commit, or None when the path is not in that
    commit's tree. A git failure raises GitError, so it is never mistaken for
    "not there" (which would make old code look brand new)."""
    ck = (rev, rel)
    if ck in _SHOWN:
        return _SHOWN[ck]
    r = _git_run(["ls-tree", "-z", rev, "--", rel])
    if r.returncode:
        raise GitError(f"git could not list {rel} at {rev[:8]}")
    out = None
    if r.stdout.strip(b"\0"):
        b = _git_run(["cat-file", "blob", f"{rev}:{rel}"])
        if b.returncode:
            raise GitError(f"git could not read {rel} at {rev[:8]}")
        out = b.stdout
    if len(_SHOWN) > 256:
        _SHOWN.clear()
    _SHOWN[ck] = out
    return out


def _base(seen):
    """(commit, exact): the tree at her last approval. accept() records HEAD
    (since 18 Dec): exact. An older record has only a time, so the commit is
    the last one before it, a guess: a commit made elsewhere before the
    approval and merged after would pass for the base (Opus review, 18 Dec),
    so callers never let a guessed base make anything look unchanged.
    Raises GitError when there is no base to compare with."""
    head = seen.get("head") or ""
    if head and not _git_run(["cat-file", "-e", head + "^{commit}"]).returncode:
        return head, True
    # A recorded commit can vanish: the sync rebases unpushed commits and git
    # later clears what nothing points to. Raising here put up the "couldn't
    # check" card, which has no approve button, for good (second review,
    # 18 Dec). The guessed base shows everything in full instead.
    at = seen.get("at") or ""
    r = _git_run(["rev-list", "-1", "--before=" + at, "HEAD"], text=True) if at else None
    if r is None or r.returncode or not r.stdout.strip():
        raise GitError("no commit from before your last approval can be found")
    return r.stdout.strip(), False


def _trips():
    """Every trip in the whole log, in order. Raises when the log exists but
    can't be read; a brain that never had a log has none."""
    sys.path.insert(0, HERE)
    import privacy_log
    return privacy_log.trips_all()


def _new_trips(at):
    """Trips written after her last approval, oldest first. A trip is a
    moment, so only a later one is news: the old fingerprint counted trips
    in a 30-day window and moved when one aged out, which kept a false
    alarm ("No trips in the last 30 days") on the card from 9 Nov to 17 Dec."""
    return [e for e in _trips()
            if isinstance(e.get("t"), str) and e["t"] > at]


def _trips_lost(was, at):
    """True when the trips she approved are no longer all in the log: her
    approved fingerprint matches no state the log could have been in at her
    approval, given what it holds now. Accepts the whole-log fingerprint
    (count:last) and the 30-day one records made before 18 Dec, whose count
    could be any smaller number with the same last trip."""
    ts = [e["t"] for e in _trips()
          if isinstance(e.get("t"), str) and e["t"] <= at]
    ok = {_sha(b"none")}
    for j, t in enumerate(ts):
        for k in range(1, j + 2):
            ok.add(_sha(f"{k}:{t}".encode()))
    return was not in ok


def _shape(data, part):
    """The code's behaviour as Python sees it: the syntax tree with comments,
    blank lines and layout gone (positions are left out of ast.dump). For a
    watched function, its node from the whole file's tree, which is the
    method's text dedented and parsed, without the risk of a docstring at
    column 0 breaking the dedent. None when it can't be worked out."""
    node = _node(data, part)
    return ast.dump(node) if node is not None else None


def _node(data, part):
    try:
        src = data.decode("utf-8")
        if not part:
            return ast.parse(src)
        got = _region_nodes(src, {part: 1}).get(part)
        return got[1] if got else None
    except (SyntaxError, ValueError, UnicodeDecodeError):
        return None


class _Mask(ast.NodeTransformer):
    """Numbers and strings become their kind, so only their values may differ."""

    def visit_Constant(self, node):
        v = node.value
        if isinstance(v, bool) or v is None or v is Ellipsis:
            return node
        kind = "<num>" if isinstance(v, (int, float, complex)) else "<%s>" % type(v).__name__
        return ast.copy_location(ast.Constant(value=kind), node)


def _knob_only(old, now, part):
    """True when the two versions differ only in numbers and strings: the
    same syntax tree once constant values are masked. A call, an import, a
    new statement or a changed condition is more than a knob."""
    import copy
    a, b = _node(old, part), _node(now, part)
    if a is None or b is None:
        return False
    return (ast.dump(_Mask().visit(copy.deepcopy(a)))
            == ast.dump(_Mask().visit(copy.deepcopy(b))))


def _approved_hash(data, rel, part):
    """The fingerprint this text would have had: the file's, or the
    watched function's, worked out exactly as fingerprints() does."""
    if not part:
        return _sha(data)
    if rel in SECTIONS:
        seg = _segment(data.decode("utf-8", "replace"), f"{rel} · {part}")
        return _sha(seg.encode()) if seg else "missing"
    try:
        got = _region_nodes(data.decode("utf-8", "replace"), {part: 1}).get(part)
    except SyntaxError:
        return "unparseable"
    return _sha(got[0].encode()) if got else "missing"


def _approved_text(key, was, at, base):
    """The exact text she approved, from git: a version counts as hers only
    when its fingerprint equals the one recorded at her approval, so no base,
    guessed or recorded, can stand in for it. Tries the base, then each
    commit since (an approval taken with the edit still unsaved). None when
    no version matches."""
    rel, _, part = key.partition(" · ")
    log = _git_run(["log", "--since=" + at, "--format=%H", "--", rel], text=True)
    if log.returncode:
        raise GitError(f"git could not list the commits to {rel}")
    for rev in dict.fromkeys([base] + log.stdout.split()[:20]):
        old = _show(rev, rel)
        if old is not None and _approved_hash(old, rel, part) == was:
            return old
    return None


def _python_entry(key):
    rel, _, part = key.partition(" · ")
    if not rel.endswith(".py"):
        return False
    return part in REGIONS.get(rel, {}) if part else rel in FILES


def _same_behaviour(key, was, at, base):
    """True when the only difference from what she approved is comments,
    blank lines or layout, against the exact approved text (_approved_text).
    Python only: shell, Swift, settings and CLAUDE.md sections are never
    dropped."""
    if not _python_entry(key) or not at or not was:
        return False
    now = _read(key.partition(" · ")[0])
    if now is None:
        return False
    old = _approved_text(key, was, at, base)
    if old is None:
        return False
    a, b = _shape(old, key.partition(" · ")[2]), _shape(now, key.partition(" · ")[2])
    return a is not None and a == b


def _newly_kind(key, base, exact):
    """A newly watched entry, against the tree at her last approval:
    "changed" when its code was there and behaves differently now (a real
    change, shown with its diff: on 17 Dec, edits to voice_file_update and
    _start_agent made before they were watched would otherwise have gone
    unseen), "new" when its code was not there yet, "same" when it was and
    is unchanged. With only a guessed base, every entry whose code exists
    is "changed": shown, never named only. Settings and built things have
    no history: "same"."""
    rel, _, part = key.partition(" · ")
    if key.startswith("state:") or rel in BUILT:
        return "same"
    now = _read(rel)
    if now is None:
        return "same"
    if not exact:
        return "changed"
    old = _show(base, rel)
    if old is None:
        return "new"
    if rel in REGIONS and part:
        try:
            had = _region_nodes(old.decode("utf-8", "replace"), {part: 1})
        except SyntaxError:
            return "changed"
        if part not in had:
            return "new"
    if rel.endswith(".py"):
        a, b = _shape(old, part), _shape(now, part)
        return "same" if a is not None and a == b else "changed"
    if part:
        a = _segment(old.decode("utf-8", "replace"), key)
        if not a:
            return "new"
        return "same" if a == _segment(now.decode("utf-8", "replace"), key) else "changed"
    return "same" if old == now else "changed"


def _level(key, was, at, base, late):
    """(level, beyond). "minor" only for MINOR_KEYS, and only when the
    change is to numbers and strings alone, against the exact approved text
    (or, for an entry newly watched, the recorded tree at her approval).
    Anything else, or anything it can't prove, is "check". `beyond` is True
    only when the old text was found and the change went past its numbers,
    which is what the row's WHY_BEYOND sentence claims."""
    if level_of(key) != "minor":
        return "check", False
    rel, _, part = key.partition(" · ")
    now = _read(rel)
    if now is None:
        return "check", False
    if late:
        b, exact = base()
        old = _show(b, rel) if exact else None
    else:
        old = _approved_text(key, was, at, base()[0])
    if old is None:
        return "check", False
    knob = _knob_only(old, now, part)
    return ("minor" if knob else "check"), not knob


def changes():
    """What differs from the state she last approved, at any level:
    [{key, label, what, level, commit}]. Empty when nothing has, or when
    nothing was ever recorded (--init).

    Not counted (18 Dec, her ask: "only show me things that really matter"):
    an entry newly added to the watch list whose code is brand new or
    unchanged since her approval (it is named on this file's own item), a
    trip that only aged out of a window, and a Python edit that leaves the
    code's behaviour as it was. Counted, new: an entry that stopped being
    watched, a renamed watched function (diffed against its old name), and
    trips missing from the log. Raises when git or the trips log can't be
    read, so the card says the alarm could not check. alarms() is the part
    that raises the card."""
    seen = _seen()
    if not seen:
        if os.path.exists(SEEN):
            # There but unreadable: an alarm that cannot compare must say so,
            # not report all clear (9 Oct audit).
            raise RuntimeError("the record of what you last approved can't "
                               "be read")
        return []
    now = fingerprints()
    hashes = seen.get("hashes") or {}
    at = seen.get("at") or ""
    got = []

    def base():
        if not got:
            got.append(_base(seen))
        return got[0]

    out, pending = [], []
    for key, (h, what) in now.items():
        was = hashes.get(key)
        if was == h:
            continue
        late = False
        if was is None:
            if h == "missing":
                pending.append((key, what, "missing"))
                continue
            kind = _newly_kind(key, *base())
            if kind != "changed":
                # Brand new or unchanged: named on this file's own item, or
                # paired with a watch that left the same file (a rename).
                pending.append((key, what, kind))
                continue
            late = True
        # Words, never the key: the card printed "state:mail" glued to
        # its sentence (9 Oct).
        if late:
            label = key
        elif key == "state:touch_id" and h == "OFF":
            label = "Touch ID for mail is off"
        elif key == "state:trips":
            if _trips_lost(was, at):
                out.append({"key": key, "lost": True, "what": FILES[
                    "brain/tools/privacy_log.py"], "level": "check", "commit": "",
                    "label": "lost entries since you last approved"})
            if not _new_trips(at):
                continue
            label = "a new one since you last approved"
        elif key.startswith("state:"):
            label = "changed since you last approved"
        else:
            if _same_behaviour(key, was, at, base()[0]):
                continue
            label = key
        lv, beyond = _level(key, was, at, base, late)
        item = {"key": key, "label": label, "what": what, "level": lv,
                "commit": _last_commit(key)}
        if beyond:
            item["beyond"] = True
        if late:
            item["watched_late"] = True
            if not base()[1] and _absent_at(base()[0], key):
                # Guessed base, and the name was not there: a rename is
                # diffed against the old name, as with a recorded base.
                old = _renamed_from(key, [k for k in hashes if k not in now], base)
                if old:
                    item["renamed_from"] = old
        out.append(item)
    me = "brain/tools/sentinel.py"
    gone = [k for k in hashes if k not in now]
    for key in gone:
        out.append({"key": key, "label": "no longer watched: " + key,
                    "what": FILES[me], "level": "check", "commit": "",
                    "gone": True})
    newly, new_code = [], []
    for key, what, kind in pending:
        old = _renamed_from(key, gone, base) if kind == "new" else None
        if old:
            # A watch that left this file and one that arrived: read as a
            # rename, never as a harmless relabel (weakening _guard and
            # renaming it _guard2 showed only "no longer watched" and a
            # closed fold). Diffed against the old name's code.
            out.append({"key": key, "label": key, "what": what, "level": "check",
                        "commit": _last_commit(key), "watched_late": True,
                        "renamed_from": old})
            continue
        newly.append(what + (" (not found yet)" if kind == "missing" else ""))
        if kind == "new":
            new_code.append(key)
    newly = list(dict.fromkeys(newly))
    if newly:
        mine = next((c for c in out if c["key"] == me), None)
        if mine is None:
            # Never silent: a watch list that grew without this file
            # changing is odd enough to show.
            mine = {"key": "watch:new", "label": "newly watched",
                    "what": FILES[me], "level": "check", "commit": ""}
            out.append(mine)
        mine["newly"] = newly
        mine["new_code"] = new_code       # keys; details() adds their lines
    return out


def _absent_at(rev, key):
    """True when a watched function was not in that commit's file."""
    rel, _, part = key.partition(" · ")
    if rel not in REGIONS or not part:
        return False
    old = _show(rev, rel)
    if old is None:
        return True
    try:
        return part not in _region_nodes(old.decode("utf-8", "replace"), {part: 1})
    except SyntaxError:
        return False


def _renamed_from(key, gone, base):
    """The watch that left the same file whose code, at her approval, is
    closest to this new entry's code now; None when no watch left it."""
    rel, _, part = key.partition(" · ")
    sibs = [g for g in gone if g.partition(" · ")[0] == rel and " · " in g]
    if not part or not sibs:
        return None
    b, _ = base()
    old = _show(b, rel)
    if old is None:
        return None
    text = old.decode("utf-8", "replace")
    new = _segment((_read(rel) or b"").decode("utf-8", "replace"), key)
    best, score = None, -1.0
    for g in sibs:
        seg = _segment(text, g)
        if not seg:
            continue
        r = difflib.SequenceMatcher(None, seg, new, autojunk=False).ratio()
        if r > score:
            best, score = g, r
    return best


def alarms():
    """The changes that raise the card and the build's SECURITY: line: every
    level but "minor". A minor change alone waits for the next card."""
    return [c for c in changes() if c.get("level") != "minor"]


# The brain's own saves: their message says when, never what (7 Oct: most of
# a day's security changes went in under "page updates").
AUTO_SAVE = re.compile(r"^(page updates \d{4}-\d{2}-\d{2}|page session snapshot"
                       r"|auto snapshot)", re.I)


def _git(*args):
    """For the evidence only (commit lists): a failure shows fewer commits.
    Anything that decides whether a change is shown uses _git_run/_show."""
    try:
        return subprocess.run(["git", "-C", ROOT] + list(args), capture_output=True,
                              text=True, timeout=15).stdout
    except Exception:
        return ""


def _segment(text, key):
    """The watched part of a file's text: the same node the fingerprint
    hashes (_region_nodes, so with two functions of one name, the one the
    hash covers), or section, so the lines shown are the lines that tripped
    it."""
    rel, _, part = key.partition(" · ")
    if not part:
        return text
    if rel in REGIONS:
        try:
            got = _region_nodes(text, {part: 1}).get(part)
        except SyntaxError:
            return text
        return got[0] if got else ""
    head = next((h for h in SECTIONS.get(rel, {}) if h[3:] == part), None)
    if head:
        lines = text.split("\n")
        start = next((i for i, l in enumerate(lines) if l.startswith(head)), None)
        if start is None:
            return ""
        end = next((j for j in range(start + 1, len(lines))
                    if lines[j].startswith("## ")), len(lines))
        return "\n".join(lines[start:end])
    return text


def _defs(text):
    """(first line, last line, name) for every function and class."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    return [(n.lineno, getattr(n, "end_lineno", n.lineno), n.name)
            for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]


def _where(defs, lines):
    """The innermost function holding each changed line, by name."""
    out = []
    for ln in lines:
        inside = [d for d in defs if d[0] <= ln <= d[1]]
        if inside:
            name = min(inside, key=lambda d: d[1] - d[0])[2]
            if name not in out:
                out.append(name)
    return out


def _state_evidence(key, at=""):
    """What a watched setting says now, in plain lines, so approving it is
    approving something she can read (9 Oct: these showed a bare key)."""
    try:
        with open(os.path.join(BRAIN, "config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    em = cfg.get("email") or {}
    rd = em.get("read") or {}

    def onoff(v):
        return "on" if v else "off"
    if key == "state:mail":
        snd = (em.get("tasks") or {}).get("senders") or []
        return [f"Reading who emailed you: {onoff(rd.get('on'))}",
                f"Also the Mac's Mail app: {onoff(rd.get('mac_mail'))}",
                "The 7am mail check: " + onoff((cfg.get("plan_sources") or {})
                                               .get("mail")),
                "Senders whose mail is read for tasks: "
                + (", ".join(snd) if snd else "none")]
    if key == "state:touch_id":
        return [f"Touch ID on the mail password: {onoff(em.get('touch_id'))}"]
    if key == "state:trips":
        # The trips since her approval, which are what raised the item
        # (changes()); never "no trips", which is what the 9 Nov false
        # alarm said for five weeks.
        trips = _new_trips(at) if at else []
        names = {"journal": "the journal", "people": "people.md",
                 "money": "the money files", "transcripts": "the transcripts"}
        lines = [f"{datetime.fromisoformat(e['t']):%-d %b} at {e['t'][11:16]}: a "
                 + ("night" if e["t"][11:13] < "05" else "morning")
                 + " run opened " + " and ".join(names.get(k, k)
                                                  for k in e["trip"])
                 for e in trips[-5:]]
        if len(trips) > 5:
            lines.insert(0, f"{len(trips)} since you last approved; the "
                         "latest five:")
        return lines or ["A trip was recorded since you last approved, and "
                         "the record no longer shows it"]
    if key == "state:local_hooks":
        try:
            with open(os.path.join(ROOT, ".claude", "settings.local.json"),
                      encoding="utf-8") as f:
                local = json.load(f)
        except (OSError, ValueError):
            local = {}
        hooks = local.get("hooks") or {}
        return ([f"{ev}: " + ", ".join(h.get("command", "?")[:60]
                                       for m in hooks[ev] for h in m.get("hooks", []))
                 for ev in hooks] or ["No hooks in the local settings"])
    if key == "state:privacy":
        return ["The Privacy page shows the settings as they are now"]
    return []


def _part(c, at, base, was=None):
    """One change's evidence: the commits since her last approval (and which
    were only the brain's automatic saves), how many lines, in which
    functions, and the lines themselves. The lines are diffed against the
    exact text she approved when git still has it (_approved_text), else
    against the base (_base): the commit recorded at her approval, or for
    an older record the last commit before it. `base` is a callable, so a
    card with nothing to diff never asks git for one."""
    key, rel = c["key"], c["key"].split(" · ")[0]
    item = dict(c, file=rel, part=c["key"].partition(" · ")[2], kind="code",
                commits=[], uncommitted=False, added=0, removed=0,
                funcs=[], diff=[], ts=0)
    if c.get("gone"):
        item["kind"] = "gone"
        return item
    if key == "watch:new":
        item["kind"] = "watch"
        return item
    if c.get("lost"):
        item["kind"] = "state"
        item["evidence"] = [
            "Trips that were in the record when you last approved are gone "
            "from it, so what a run opened in that time can't be shown",
            "Someone deleted or edited the record"]
        return item
    if key.startswith("state:"):
        item["kind"] = "state"
        item["evidence"] = _state_evidence(key, at)
        return item
    if rel in BUILT:
        item["kind"] = "built"
    for ln in _git("log", "--since=" + at, "--format=%h%x09%ct%x09%ad%x09%s",
                   "--date=format:%d %b %H:%M", "--", rel).splitlines()[:8]:
        h, ts, when, subject = (ln.split("\t", 3) + ["", "", ""])[:4]
        item["commits"].append({"hash": h, "when": when, "subject": subject,
                                "ts": int(ts) if ts.isdigit() else 0,
                                "auto": bool(AUTO_SAVE.match(subject))})
    item["uncommitted"] = bool(_git("status", "--porcelain", "--", rel).strip())
    if item["part"]:
        # A watched function or section: only the commits that changed
        # it, not every commit to the big file around it.
        item["commits"] = [
            m for m in item["commits"]
            if _segment(_git("show", f"{m['hash']}^:{rel}"), key)
            != _segment(_git("show", f"{m['hash']}:{rel}"), key)]
        if item["uncommitted"]:
            item["uncommitted"] = (_segment(_git("show", f"HEAD:{rel}"), key)
                                   != _segment((_read(rel) or b"").decode(
                                       "utf-8", "replace"), key))
    item["ts"] = max([m["ts"] for m in item["commits"]] or [0])
    if item["kind"] == "built":
        return item
    src = c.get("renamed_from") or key
    old = None
    if was and not c.get("watched_late"):
        old = _approved_text(key, was, at, base()[0])
    if old is None:
        old = _show(base()[0], rel) or b""
    old = _segment(old.decode("utf-8", "replace"), src)
    new = _segment((_read(rel) or b"").decode("utf-8", "replace"), key)
    if c.get("watched_late") and not base()[1]:
        item["guessed_base"] = True
    if c.get("watched_late") and not base()[1] and old == new:
        # A guessed base may already hold the edit (a commit dated before
        # her approval, merged after): show all of it rather than nothing.
        old = ""
        item["unsure_base"] = True
    a, b = old.splitlines(), new.splitlines()
    changed_new, changed_old = [], []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        item["removed"] += i2 - i1
        item["added"] += j2 - j1
        changed_old += range(i1 + 1, i2 + 1)
        changed_new += range(j1 + 1, j2 + 1)
    if rel.endswith(".py") and not item["part"]:
        item["funcs"] = (_where(_defs(new), changed_new)
                         + [f for f in _where(_defs(old), changed_old)
                            if f not in _where(_defs(new), changed_new)])[:6]
    diff = [l for l in difflib.unified_diff(a, b, n=2, lineterm="")
            if not l.startswith(("---", "+++"))]
    item["diff"] = diff[:160] + ([f"… {len(diff) - 160} more lines"]
                                 if len(diff) > 160 else [])
    return item


def _new_code(key):
    """Code newly watched that did not exist at her last approval: its lines
    as they are now, so she can read it on the alarm's own row without it
    counting as a change of its own."""
    rel, _, part = key.partition(" · ")
    text = _segment((_read(rel) or b"").decode("utf-8", "replace"), key)
    lines = text.splitlines()
    return {"key": key, "name": part or rel, "count": len(lines),
            "lines": lines[:300] + ([f"… {len(lines) - 300} more lines"]
                                    if len(lines) > 300 else [])}


def _unexplained(p):
    """Code nobody wrote a note for: not committed yet, or only in the
    brain's automatic saves. The strongest signal on the card."""
    return p["kind"] in ("code", "built") and (
        p["uncommitted"] or not any(not m["auto"] for m in p["commits"]))


def details():
    """Everything the security card shows, so she can approve knowing what
    she approves. Approving clears the alarm and changes no code, so the
    card has to carry the evidence.

    One entry per protection (18 Dec: twelve rows were two protections,
    one per function), each holding its parts' evidence (_part), with WHY's
    sentence on what a bad change there could do. Order: a change no note
    explains first, then settings, then code. "items" are the ones to check;
    "minor" the lower-stakes ones, which ride along folded."""
    seen = _seen() or {}
    at = seen.get("at") or ""
    hashes = seen.get("hashes") or {}
    got = []

    def base():
        if not got:
            got.append(_base(seen))
        return got[0]
    groups = {}
    for c in changes():
        p = _part(c, at, base, hashes.get(c["key"]))
        p["unexplained"] = _unexplained(p)
        groups.setdefault(p["what"], []).append(p)
    out = []
    for what, ps in groups.items():
        kinds = {p["kind"] for p in ps}
        latest = max((m for p in ps for m in p["commits"]), key=lambda m: m["ts"],
                     default=None)
        where = []
        for p in ps:
            for f in ([p["part"]] if p["part"] else p["funcs"]):
                if f and f not in where:
                    where.append(f)
        lv = "minor" if all(p["level"] == "minor" for p in ps) else "check"
        out.append({
            "what": what, "why": why_for(what, lv != "minor" and any(
                p.get("beyond") for p in ps)),
            "level": lv,
            "kind": ("state" if kinds == {"state"} else
                     "built" if kinds == {"built"} else "code"),
            "label": next((p["label"] for p in ps if p["kind"] == "state"), ""),
            "parts": ps,
            "unexplained": any(p["unexplained"] for p in ps),
            "uncommitted": any(p["uncommitted"] for p in ps),
            "added": sum(p["added"] for p in ps),
            "removed": sum(p["removed"] for p in ps),
            "when": latest["when"] if latest else "",
            "where": where,
            "newly": [n for p in ps for n in p.get("newly") or []],
            "new_code": [_new_code(k) for p in ps for k in p.get("new_code") or []],
            "watched_late": any(p.get("watched_late") for p in ps),
            "renamed": [(p["renamed_from"], p["key"]) for p in ps
                        if p.get("renamed_from")],
            "gone": [p["key"] for p in ps if p["kind"] == "gone"],
        })
    order = {id(g): i for i, g in enumerate(out)}
    out.sort(key=lambda g: (not g["unexplained"], g["kind"] != "state", order[id(g)]))
    return {"since": at, "items": [g for g in out if g["level"] != "minor"],
            "minor": [g for g in out if g["level"] == "minor"]}


def _fresh():
    """Today's fingerprints, worked out by the sentinel.py now on disk.

    The server imports this module once, when it starts. On 8 Oct a session
    added two watched items while it ran; her Touch ID approval came from the
    server's older copy, which had never heard of them, so they stayed on the
    card however often she approved. The card is drawn by a fresh build, so
    the approval is computed fresh too: both see the same list."""
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "--hashes"],
                       capture_output=True, text=True, timeout=120, cwd=ROOT)
    if r.returncode:
        raise RuntimeError("could not read the safety code's state: "
                           + (r.stderr or "").strip()[-300:])
    return json.loads(r.stdout)


# accept and accept_one are read-modify-write on one file, from the page's
# threads: one lock and a temp name per writer, so neither undoes the other.
_LOCK = threading.Lock()


def _save_seen(data):
    tmp = "%s.%d.%d.tmp" % (SEEN, os.getpid(), threading.get_ident())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, SEEN)


def accept(via):
    """Record the current state as approved. `via` says how she confirmed."""
    os.makedirs(os.path.dirname(SEEN), exist_ok=True)
    with _LOCK:
        data = {"at": datetime.now().isoformat(timespec="seconds"), "via": via,
                "hashes": _fresh()}
        # The exact tree she approved: every later diff starts here, so a
        # commit made elsewhere before her approval and merged after can't
        # pass for what she saw (Opus review, 18 Dec).
        try:
            r = _git_run(["rev-parse", "--verify", "HEAD"], text=True)
            if not r.returncode and r.stdout.strip():
                data["head"] = r.stdout.strip()
        except GitError:
            pass
        _save_seen(data)
    return data["at"]


def accept_one(key, via):
    """Approve a single entry: a privacy setting she just changed on the page
    (one tap to tighten, Touch ID to loosen). Every other change keeps
    waiting for her fingerprint on the card. Before the first approval there
    is nothing to update."""
    with _LOCK:
        seen = _seen()
        h = _fresh().get(key)
        if not seen or h is None:
            return None
        seen["hashes"][key] = h
        _save_seen(seen)
    return via


def approved(key):
    """True when this entry is as she last approved it (or nothing was ever
    recorded). The page re-approves its own switch only from an approved
    state, so her tap never launders a change something else made first."""
    seen = _seen()
    if not seen:
        return True
    return (seen.get("hashes") or {}).get(key) == _fresh().get(key)


def main():
    if "--hashes" in sys.argv:
        # Read-only: what accept() records, from this file as it is now.
        print(json.dumps({k: h for k, (h, _) in fingerprints().items()}))
        return
    if "--init" in sys.argv:
        if _seen():
            sys.exit("already recorded; approve changes from the page (Touch ID)")
        print("recorded at", accept("first run"))
        return
    if "--diff" in sys.argv:
        d = details()
        print("last approved:", d["since"] or "never")
        for title, groups in (("TO CHECK", d["items"]),
                              ("LOWER STAKES", d["minor"])):
            if not groups:
                continue
            print(f"\n#### {title}: {len(groups)}")
            for g in groups:
                print(f"\n== {g['what']}"
                      + ("   ** no note says why **" if g["unexplained"] else ""))
                print(f"   why it matters: {g['why']}")
                for was_k, now_k in g.get("renamed") or []:
                    print(f"   renamed: {was_k} is now {now_k}, compared with its old code")
                if g["newly"]:
                    print("   newly watched: " + "; ".join(g["newly"]))
                if g["gone"]:
                    print("   stopped watching: " + "; ".join(g["gone"]))
                for nc in g["new_code"]:
                    print(f"   new code: {nc['name']}, {nc['count']} lines")
                    print("\n".join("      " + l for l in nc["lines"]))
                for it in g["parts"]:
                    if it["kind"] in ("gone", "watch"):
                        continue
                    print(f"   -- [{it['key']}]"
                          + ("  newly watched, changed since you last approved"
                             if it.get("watched_late") else ""))
                    for x in it.get("evidence") or []:
                        print(f"      {x}")
                    for c in it["commits"]:
                        print(f"      {c['when']}  {c['hash']}  "
                              + ("(automatic save: says nothing about what)"
                                 if c["auto"] else c["subject"]))
                    if it["uncommitted"]:
                        print("      not committed yet")
                    if it["kind"] == "code":
                        print(f"      +{it['added']} -{it['removed']} lines"
                              + (" in " + ", ".join(it["funcs"]) if it["funcs"] else ""))
                        print("\n".join("      " + l for l in it["diff"]))
        return
    ch = changes()
    if not ch:
        print("no security changes since she last approved"
              if _seen() else "nothing recorded yet: run with --init")
        return
    groups = {}
    for c in ch:
        groups.setdefault((c["level"], c["what"]), []).append(c)
    for lv in ("check", "minor"):
        mine = [(w, cs) for (l, w), cs in groups.items() if l == lv]
        if not mine:
            continue
        print(("to check" if lv == "check" else "lower stakes, no alarm")
              + f": {len(mine)}")
        for what, cs in mine:
            print(f"  {what}: {why_for(what, any(c.get('beyond') for c in cs))}")
            for c in cs:
                print(f"    {c['label']}" + (f"  [{c['commit']}]" if c["commit"] else "")
                      + ("  (newly watched)" if c.get("watched_late") else "")
                      + (f"  (was {c['renamed_from']})" if c.get("renamed_from") else "")
                      + ("  newly watched: " + "; ".join(c["newly"])
                         if c.get("newly") else ""))


if __name__ == "__main__":
    main()
