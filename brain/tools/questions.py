#!/usr/bin/env python3
"""The brain's questions for her: what kind each one is, what each answer
does, and the one door new ones come through.

Why (17 Dec 2026, design/update-loop-2026-12-17.md): a tap on "Park it"
started a full Claude run and changed nothing she could see, and the brain
asked in bursts of questions that said nothing about why they mattered.
Answering stopped. So a question now knows its kind, an answer the code
understands takes effect at once with a receipt and an Undo, and nothing
gets in without a reason, a check that it is not a repeat, and a place in
the day's three.

    python3 brain/tools/questions.py add "Is X still true?" --why "…"
    python3 brain/tools/questions.py add "Finances hasn't moved since 20 Aug. Is it still live?" \\
            --kind still_live --front Finances --why "Parking it takes 3 tasks off your list."
    python3 brain/tools/questions.py add "Follow recipe-box? It looks like a web app's repo." \\
            --kind follow --path ~/recipe-box --why "Following it puts its open tasks on your page."
    python3 brain/tools/questions.py add "Sam Reyes turned up in your chats. Keep them?" \\
            --kind newcomer --person "Sam Reyes" --seen 2026-12-20 \\
            --why "Kept, they get a rhythm and show up when they go quiet."
    python3 brain/tools/questions.py list        # open questions, kind, rank, why
    python3 brain/tools/questions.py waiting     # the holding list, in order
    python3 brain/tools/questions.py admit       # let today's room in from it
    python3 brain/tools/questions.py answer KEY "Park it"   # from a session
    python3 brain/tools/questions.py undo TOKEN

Plain code, no model.

The kinds and their fixed answers:

  still_live     a front (front=)          Still live | Park it | Drop it
  let_go         a sweep's clearing (day=) All fine | Bring them all back
  did_it_happen  a task (task=, src=)      Yes… | Not yet  ("No" leaves it open)
  switch         a part (part=, value=)    Yes… | No…      (config `parts`)
  date           one of front= (its Due), task= (its due), config=now.next
                 (with place=)             a typed date
  follow         a folder (path=)          Yes | No        (config `sources`)
  newcomer       a chat name (person=,     one of her circles | Not someone
                 seen= optional)           to keep         (people.md)
  free           anything else             no effect in code: the queue files it

The kind, target and reason ride on the question's own line as a trailing
HTML comment, so a run that rewords the visible words keeps them, a person
can read them in the file, and the page never shows them (MD.plain strips
tags, so the tick key is the same with or without it):

  - [ ] Finances hasn't moved since 20 Aug. Is it still live? (options: …) <!-- q kind=still_live front=Finances asked=2026-12-17 rank=plan why="Parking it takes 3 tasks off your list." -->

Values are percent-encoded for ( ) < > " % so no suffix parser ever reads
inside a tag. The sweep's untagged questions from before this file are
recognised by their fingerprint in .cache/sweep.json and by their wording.

The rules from the review (17 Dec):
  - Only exact answers apply: a button's own words, or a bare yes, "yes,
    done", no or "not yet" where the kind takes them. Her own words go to
    the queue.
  - A tag counts only when the visible words name its front (by name) or
    task (two thirds of its longer words); otherwise the line is free.
  - An applied answer stamps `applied=YYYY-MM-DD` into the tag (an
    untagged line gets `<!-- q applied=… -->`); a stamped line never
    applies again.
  - Answers apply from the page's tap or a session's `answer`. The file
    catch-up (`apply_answered`, the sweep's) covers only the sweep's own
    fingerprinted questions. `answer` and `undo` refuse inside a Claude
    run; `add` does not.
  - Undo and a failed apply take back this change's own lines only.
  - A waiting question is checked again when admitted; a still_live one
    whose front is no longer Moving or Stalled is let go.
  - One writer at a time: a thread lock and .cache/questions.lock.

What is kept, where: .cache/questions.json holds what was applied (so an
answer never applies twice), the Undo data (the line-level change of every
file the answer touched) and the holding list. evals/ask-log.jsonl gets one
line per question admitted, answered and undone, and per task tick.

Folders (page-only C4, 21 Dec 2026): a scan finds more folders than she
wants to read about, so at most three follow questions are in flight (open
or waiting) at once. Another one is held in .cache/questions.json's "held"
list, in the order it came, and each answered follow question lets the next
one through the door, where the day's three still apply on top.

Never on silence: nothing here acts without her answer, and only her "Drop
it" ever marks a front Dropped.
"""
import argparse
import difflib
import fcntl
import hashlib
import json
import os
import re
import sys
import threading
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import md as MD  # noqa: E402
import model as M  # noqa: E402

DAILY = 3            # new questions admitted per day
DATED_DAYS = 14      # a need dated inside this many days ranks first
RANKS = ("dated", "plan", "house")
KEEP_UNDO = 60       # undo records kept

KINDS = {
    "still_live": {"targets": ("front",), "rank": "plan",
                   "options": ["Still live", "Park it", "Drop it"]},
    "let_go": {"targets": ("day",), "rank": "plan",
               "options": ["All fine", "Bring them all back"]},
    "did_it_happen": {"targets": ("task",), "rank": "plan",
                      "options": ["Yes", "Not yet"]},
    "switch": {"targets": ("part",), "rank": "house",
               "options": ["Yes, switch it on", "No, leave it off"]},
    # How well she knows a field (21 Dec): the answer sets its line in
    # about-me.md's "What you know", which pitches every explanation.
    "know": {"targets": ("value",), "rank": "house",
             "options": ["New to it", "Know the words", "Solid", "Expert"]},
    "date": {"targets": (), "rank": "plan", "options": []},
    # A folder a scan found (21 Dec, page-only C4): Yes follows it the way
    # the project-folder editor does, No is the page's "Not a project".
    "follow": {"targets": ("path",), "rank": "house",
               "options": ["Yes", "No"]},
    # A name seen in her chats who is not in people.md. The options are her
    # own circles, read when the question is shown, in her order, none
    # picked for her (a circle is her judgement), plus the one way out.
    "newcomer": {"targets": ("person",), "rank": "house", "options": []},
    "free": {"targets": (), "rank": "house", "options": []},
}
TARGET_KEYS = ("front", "day", "task", "src", "part", "value", "config",
               "place", "due", "path", "person", "seen")
FOLLOW_CAP = 3       # follow questions open or waiting at once
NOT_KEEP = "Not someone to keep"

_LOCK = threading.RLock()
TAG = re.compile(r"\s*<!--\s*q\s+(.*?)\s*-->")
ATTR = re.compile(r'(\w+)=(?:"([^"]*)"|(\S+))')
LINE = re.compile(r"^(\s*[-*]\s+)\[([ xX])\]\s+(.*)$")
OPTS = re.compile(r"\s*\(options?:\s*([^)]*)\)", re.I)
SAID = re.compile(r"^\s+\*\*You said:\*\*\s*(.*)$")


def _p(*parts):
    return os.path.join(BRAIN, *parts)


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _write(path, text):
    """Every write this file makes. While an answer is being applied, the
    lines it changes are recorded (`_REC`), so Undo and a failed apply take
    back this change's own lines and nothing another session wrote."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    old = _read(path) if _REC.on else None
    tmp = f"{path}.{threading.get_ident()}.q.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    if old is not None:
        _note_change(path, old, text)


# ── one writer at a time ────────────────────────────────────────────────────
# The thread lock covers the server's threads; the file lock covers the
# sweep, a session's CLI and the server running at once (review, 17 Dec).
_DEPTH = [0]


class _locked:
    def __enter__(self):
        _LOCK.acquire()
        if _DEPTH[0] == 0:
            os.makedirs(_p(".cache"), exist_ok=True)
            self.f = open(_p(".cache", "questions.lock"), "a")
            fcntl.flock(self.f, fcntl.LOCK_EX)
            _locked.f = self.f
        _DEPTH[0] += 1
        return self

    def __exit__(self, *exc):
        _DEPTH[0] -= 1
        if _DEPTH[0] == 0:
            fcntl.flock(_locked.f, fcntl.LOCK_UN)
            _locked.f.close()
        _LOCK.release()


# ── the record of this change's own lines ───────────────────────────────────
class _Rec(threading.local):
    on = False
    changes = None


_REC = _Rec()


def _rel(path):
    return os.path.relpath(os.path.abspath(path), BRAIN)


def _hunks(old, new):
    a, b = old.split("\n"), new.split("\n")
    out = []
    for tag_, i1, i2, j1, j2 in difflib.SequenceMatcher(
            None, a, b, autojunk=False).get_opcodes():
        if tag_ != "equal":
            out.append({"at": j1, "old": a[i1:i2], "new": b[j1:j2],
                        "ctx": b[max(0, j1 - 2):j1]})
    return out


def _note_change(path, old, new):
    if old != new and _REC.changes is not None:
        _REC.changes.append({"file": _rel(path), "hunks": _hunks(old, new)})


def _around(fn, *a, **kw):
    """Call code that writes through its own writer (serve's task_action,
    the sweep's restore) and record what it changed in the watched files,
    read just before and just after the call."""
    before = {f: _read(_p(f)) for f in WATCHED} if _REC.on else None
    try:
        return fn(*a, **kw)
    finally:
        if before is not None:
            for f, old in before.items():
                _note_change(_p(f), old, _read(_p(f)))


def _day(d):
    return f"{d.day} {d:%b}"


def _today(today=None):
    if isinstance(today, date):
        return today
    return M.parse_date(str(today)) if today else date.today()


# ── the tag ─────────────────────────────────────────────────────────────────
def _enc(v):
    v = re.sub(r"\s+", " ", str(v)).strip()
    for ch in '%()<>"':
        v = v.replace(ch, "%%%02X" % ord(ch))
    return v


def _dec(v):
    return re.sub(r"%([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), v)


def tag(kind, why, asked, rank="", **target):
    """The comment that rides on a question's line."""
    parts = [f"kind={kind}"]
    for k in TARGET_KEYS:
        if target.get(k) not in (None, ""):
            parts.append(f"{k}=" + _q(target[k]))
    parts.append(f"asked={asked}")
    if rank:
        parts.append(f"rank={rank}")
    parts.append("why=" + _q(why))
    return "<!-- q " + " ".join(parts) + " -->"


def _q(v):
    v = _enc(v)
    return v if re.fullmatch(r"[\w.:\-]+", v) else f'"{v}"'


def parse_tag(text):
    m = TAG.search(text or "")
    if not m:
        return None
    return {a.group(1): _dec(a.group(2) if a.group(2) is not None
                             else a.group(3))
            for a in ATTR.finditer(m.group(1))}


def strip_tag(text):
    return TAG.sub("", text or "").rstrip()


def options_of(raw):
    mo = OPTS.search(strip_tag(raw))
    return [o.strip() for o in (mo.group(1).split("|") if mo else [])
            if o.strip()][:4]


def visible(raw):
    """The words the page shows: no tag, no options, no markup."""
    t = strip_tag(raw)
    mo = OPTS.search(t)
    if mo:
        t = t.replace(mo.group(0), "")
    return MD.plain(MD.UNTIL.sub("", t)).strip()


def key_of(raw):
    """The tick key, computed the way the page and serve.py compute it."""
    return MD.taskkey(MD.bare(raw))


# ── reading the file ────────────────────────────────────────────────────────
def _sweep_cache():
    try:
        d = json.loads(_read(_p(".cache", "sweep.json")) or "{}")
    except ValueError:
        d = {}
    for k, v in (("asked", {}), ("cleared", {}), ("kept", [])):
        d.setdefault(k, v)
    return d


def _store():
    try:
        d = json.loads(_read(_p(".cache", "questions.json")) or "{}")
    except ValueError:
        d = {}
    d.setdefault("applied", {})
    d.setdefault("undo", {})
    d.setdefault("waiting", [])
    d.setdefault("held", [])
    return d


def _save_store(d):
    toks = sorted(d["undo"], key=lambda t: d["undo"][t].get("at", ""))
    for t in toks[:-KEEP_UNDO]:
        d["undo"].pop(t, None)
    _write(_p(".cache", "questions.json"),
           json.dumps(d, indent=1, ensure_ascii=False) + "\n")


QUIET = re.compile(r"^(?P<front>.+?) hasn't moved (?:since [^.]+|in a long "
                   r"while)\. Is it still live\?")
LETGO = re.compile(r"^On (?P<d>\d{1,2} \w{3}) the brain let go of (?P<n>\d+) "
                   r"things? ")


def _legacy(raw, sweep, today):
    """The sweep's untagged questions: by fingerprint first, then wording."""
    text = strip_tag(raw).strip()
    for fp, q in sweep["asked"].items():
        if q.get("text") == text:
            if q.get("kind") == "quiet" and q.get("ws"):
                return {"kind": "still_live", "front": q["ws"],
                        "asked": q.get("on", ""), "qid": "sweep:" + fp}
            if q.get("kind") == "cleared" and q.get("day"):
                return {"kind": "let_go", "day": q["day"],
                        "asked": q.get("on") or q["day"], "qid": "sweep:" + fp}
            return {"kind": "free", "asked": q.get("on", ""),
                    "qid": "sweep:" + fp}
    m = QUIET.match(text)
    if m:
        return {"kind": "still_live", "front": m.group("front").strip()}
    m = LETGO.match(text)
    if m:
        d = M.parse_due(m.group("d"), today)
        d = d["start"] if d else None
        if d and d > today:
            d = d.replace(year=d.year - 1)
        if d:
            return {"kind": "let_go", "day": d.isoformat()}
    return None


def _qid(t, raw):
    if t.get("qid"):
        return t["qid"]
    if t.get("tagged"):
        bits = [t["kind"]] + [f"{k}={t[k]}" for k in TARGET_KEYS
                              if t.get(k)] + [t.get("asked", "")]
        return "q:" + hashlib.sha1("|".join(bits).encode()).hexdigest()[:12]
    return "line:" + key_of(raw)


def entries(text=None, today=None):
    """Every question in questions.md, open or answered, with what the code
    knows about it. Fields a page card can read: key, text, options, kind,
    why, rank, asked, open, answer, qid, plus the target (front, day, task,
    src, part, value, config, place, due, path, person, seen)."""
    today = _today(today)
    text = _read(_p("questions.md")) if text is None else text
    lines = text.split("\n")
    sweep = _sweep_cache()
    ws = {}
    out = []
    fps = {q.get("text"): fp for fp, q in sweep["asked"].items()}
    for i, line in enumerate(lines):
        m = LINE.match(line)
        if not m or not m.group(3).strip():
            continue
        raw = m.group(3)
        t = parse_tag(raw) or {}
        stamp = t.get("applied", "")
        if t.get("kind") in KINDS:
            t["tagged"] = True
            # A tag is honoured only when the words she reads name what it
            # acts on; a reworded line that no longer does is a plain
            # question, filed by the queue (review, 17 Dec).
            if not _names_target(t, visible(raw), ws):
                t = {"kind": "free", "tagged": True, "mismatch": True,
                     "asked": t.get("asked", ""), "why": t.get("why", "")}
        else:
            t = _legacy(raw, sweep, today) or {"kind": "free"}
            t["tagged"] = False
        t["applied_on"] = stamp
        fp = fps.get(strip_tag(raw).strip())
        if fp:
            t["fp"] = fp
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        a = SAID.match(nxt)
        if t["kind"] == "newcomer":
            # Her circles as they are now, not as they were when asked.
            if "circles" not in ws:
                ws["circles"] = circle_names() + [NOT_KEEP]
            opts = list(ws["circles"])
        else:
            opts = options_of(raw) or list(KINDS[t["kind"]]["options"])
        e = dict(t, line=i, raw=raw, key=key_of(raw), text=visible(raw),
                 options=opts,
                 open=m.group(2) == " ", answer=a.group(1).strip() if a else "")
        e["qid"] = _qid(t, raw)
        e["rank"] = _rank(e, today)
        if not e.get("why"):
            e["why"] = _default_why(e, ws)
        out.append(e)
    return out


def _rank(e, today):
    due = M.parse_date(str(e.get("due") or ""))
    if due and (due - today).days <= DATED_DAYS:
        return "dated"
    r = e.get("rank")
    return r if r in RANKS else KINDS.get(e.get("kind"), KINDS["free"])["rank"]


def _default_why(e, memo):
    if e["kind"] == "still_live" and e.get("front"):
        if "t" not in memo:
            memo["t"] = _read(_p("workstreams.md"))
        n = _open_tasks(memo["t"], e["front"])
        if not n:
            return "It has no open tasks; parking it takes it out of the plan."
        return (f"Parking it takes its {n} open task{'s' if n != 1 else ''} "
                "off your list.")
    if e["kind"] == "let_go":
        return "Bringing them back puts those tasks on your list again."
    return ""


STOP = set("a an and are for from have into that the their them then this "
           "with your you was were will what when been about over".split())


def _words(s):
    return [w for w in re.findall(r"[a-z0-9]+", MD.plain(s).lower())
            if len(w) >= 4 and w not in STOP]


def _names_target(t, text, memo):
    """Do the visible words name the front or task the tag acts on? A front
    by its name; a task by at least two thirds of its words (four letters
    or more), so "Did you send the invoice to Devon?" names "Send Devon the
    invoice" and "Did you call the bank?" does not."""
    low = " " + re.sub(r"\s+", " ", MD.plain(text).lower()) + " "
    if t.get("front"):
        name = re.sub(r"\s+", " ", t["front"].strip().lower())
        if not name or name not in low:
            return False
    if t.get("task"):
        src = t.get("src") or "workstreams.md"
        m = _task_line(src, t["task"])
        if not m:
            return True     # the task is gone: the effect refuses on its own
        want = _words(MD.bare(m.group(3)))
        have = set(_words(text))
        hit = sum(1 for w in want if w in have)
        if not want or hit < -(-2 * len(want) // 3):
            return False
    if t.get("path"):
        name = _folder_name(t["path"]).lower()
        if not name or name not in low:
            return False
    if t.get("person"):
        names = {re.sub(r"\s+", " ", n.strip().lower())
                 for n in (t["person"], M.spelled_name(t["person"]))}
        if not any(n and n in low for n in names):
            return False
    return True


def _folder_name(path):
    return os.path.basename(os.path.normpath(
        os.path.expanduser(str(path or "").strip())))


# ── circles, people and the chats she let go, for the newcomer kind ────────
def circle_names(cfg=None):
    """Her circles' names in her own order (config.json, else the defaults
    the rest of the brain falls back to). Read straight from the config, not
    through model.circles, which also pins personal circles into the tools
    folder: a question being shown must write nothing."""
    if cfg is None:
        try:
            cfg = json.loads(_read(_p("config.json")) or "{}")
        except ValueError:
            cfg = {}
    cs = cfg.get("circles") or M._DEFAULT_CIRCLES
    return [c["name"].strip() for c in cs if (c.get("name") or "").strip()]


def _cadence(cfg, circle):
    for c in cfg.get("circles") or M._DEFAULT_CIRCLES:
        if (c.get("name") or "").strip().lower() == circle.lower():
            return (c.get("every") or "").strip()
    return ""


IGNORED = "people-ignored.json"     # beeper.IGNORE_FILE: chats not to track


def _ignored_people():
    try:
        return set(json.loads(_read(_p(IGNORED)) or "[]"))
    except ValueError:
        return set()


def _on_people_list(name):
    """The person on people.md this chat name already is, through names and
    `Also:` aliases, or ""."""
    import person_add as PA
    path = _p("people.md")
    return (PA.existing(name, path)
            or PA.existing(M.spelled_name(name), path))


def find(key, today=None):
    hits = [e for e in entries(today=today) if e["key"] == key]
    return hits[0] if len(hits) == 1 else None


# ── workstreams.md, read and written by plain code ─────────────────────────
def _section(lines, front):
    start = None
    for i, line in enumerate(lines):
        h = re.match(r"^##\s+(.*)$", line.strip())
        if h and MD.plain(h.group(1)).lower() == (front or "").strip().lower():
            start = i
            break
    if start is None:
        return None, None
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if re.match(r"^##\s+", lines[j].strip()):
            end = j
            break
    return start, end


def _field(text, front, field):
    lines = text.split("\n")
    s, e = _section(lines, front)
    if s is None:
        return None
    pat = re.compile(r"^\s*-\s+\*\*" + re.escape(field) + r":\*\*\s*(.*)$", re.I)
    for j in range(s + 1, e):
        m = pat.match(lines[j])
        if m:
            return m.group(1).strip()
    return None


def _set_field(front, field, value):
    """`- **Field:** value` inside a front, added after the field block when
    absent (the same rule as serve.set_field)."""
    path = _p("workstreams.md")
    lines = _read(path).split("\n")
    s, e = _section(lines, front)
    if s is None:
        raise ValueError(f"there is no front called {front}")
    pat = re.compile(r"^\s*-\s+\*\*" + re.escape(field) + r":\*\*", re.I)
    for j in range(s + 1, e):
        if pat.match(lines[j]):
            lines[j] = f"- **{field}:** {value}"
            break
    else:
        at = s + 1
        for j in range(s + 1, e):
            if re.match(r"^\s*-\s+\*\*[A-Za-z ]+:\*\*", lines[j]):
                at = j + 1
        lines.insert(at, f"- **{field}:** {value}")
    _write(path, "\n".join(lines))


def _open_tasks(text, front):
    lines = text.split("\n")
    s, e = _section(lines, front)
    if s is None:
        return 0
    return sum(1 for j in range(s + 1, e)
               if re.match(r"^\s*[-*]\s+\[ \]\s+\S", lines[j]))


def _task_line(src, key):
    for line in _read(_p(src)).split("\n"):
        m = LINE.match(line)
        if m and key_of(m.group(3)) == key:
            return m
    return None


def _short(text, n=60):
    t = MD.plain(MD.bare(text))
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"


# ── what an answer means ────────────────────────────────────────────────────
def _norm(s):
    return re.sub(r"[\s.!?,;:]+$", "",
                  re.sub(r"\s+", " ", (s or "").strip().lower()))


# The bare words a kind takes besides its own buttons (review, 17 Dec).
BARE = {"did_it_happen": {"yes": "yes", "yes, done": "yes",
                          "no": "notyet", "not yet": "notyet"},
        "switch": {"yes": "set", "no": "keep", "not yet": "keep"}}
DATE_WORD = re.compile(
    r"^(\d{1,4}(st|nd|rd|th)?|\d{4}-\d{2}-\d{2}|jan(uary)?|feb(ruary)?|"
    r"mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sept?(ember)?|oct(ober)?|"
    r"nov(ember)?|dec(ember)?|mon(day)?|tue(sday)?|wed(nesday)?|"
    r"thu(rsday)?|fri(day)?|sat(urday)?|sun(day)?|to|on|the|of|from|"
    r"until|-|–|\.\.)$")


def _label_act(k, label, names):
    """What one of the question's own buttons does."""
    a = _norm(label)
    if k == "still_live":
        return {"still live": "live", "park it": "park",
                "drop it": "drop"}.get(a)
    if k == "let_go":
        return {"all fine": "fine", "bring them all back": "back"}.get(a)
    if k == "did_it_happen":
        if a == "yes" or a.startswith("yes,") or a.startswith("yes "):
            return "yes"
        if a in ("no", "not yet") or a.startswith(("no,", "not yet,")):
            return "notyet"
    if k == "know":
        import knows
        return knows.key_for(a)
    if k == "follow":
        return {"yes": "yes", "no": "no"}.get(a)
    if k == "newcomer":
        if a == _norm(NOT_KEEP):
            return "skip"
        hit = [c for c in circle_names() if _norm(c) == a]
        return "circle:" + hit[0] if hit else None
    if k == "switch":
        m = re.match(r"^only (.+)$", a)
        if m:
            hit = [p for p, n in names if n.lower() == m.group(1).strip()]
            return "only:" + hit[0] if len(hit) == 1 else None
        if a == "yes" or a.startswith("yes,") or a.startswith("yes "):
            return "set"
        if a in ("no", "not yet") or a.startswith(("no,", "no ")):
            return "keep"
    return None


def classify(e, answer, today=None):
    """The code's reading of her answer to question `e`: an action word, or
    None when the code has no effect for it (the queue files it).

    Exact answers only: one of the question's own buttons (case and
    trailing punctuation aside), or a bare "yes", "yes, done", "no" or
    "not yet" where the kind takes them. Anything she types in her own
    words goes to the queue, because "Never back on please" reads like
    "back on" to a pattern and means the opposite."""
    a = _norm(answer)
    k = e["kind"]
    if not a or e.get("applied_on"):
        return None
    if k == "date":
        words = [w for w in re.split(r"[\s,]+", a) if w]
        if not words or not all(DATE_WORD.match(w) for w in words):
            return None
        d = M.parse_due(answer.strip(), _today(today))
        if d and not d.get("fuzzy"):
            if e.get("config") == "now.next" and d["start"] != d["end"]:
                return None
            return "date:" + d["start"].isoformat() + (
                ".." + d["end"].isoformat() if d["end"] != d["start"] else "")
        return None
    names = _part_names(e) if k == "switch" else []
    for label in e.get("options") or []:
        if _norm(label) == a:
            return _label_act(k, label, names)
    return BARE.get(k, {}).get(a)


def _part_names(e):
    import parts as P
    ids = [p.strip() for p in str(e.get("part") or "").split(",") if p.strip()]
    return [(p, P.NAMES.get(p, p)) for p in ids]


def _and(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


LIVE = ("moving", "stalled")


def _config_read():
    raw = _read(_p("config.json"))
    try:
        return json.loads(raw) if raw.strip() else {}
    except ValueError:
        raise ValueError("config.json can't be read (a typo in it?), so the "
                         "brain won't write over it. Fix the file first")


def _config_write(cfg):
    """config.json through serve.py's own guard (`_config_guard`): an
    unreadable file is never written over, and a write that drops most of
    its keys is refused. The guard only knows serve's BRAIN, so it is
    called with that BRAIN pointed here."""
    path = _p("config.json")
    text = json.dumps(cfg, indent=2) + "\n"
    import serve
    was = serve.BRAIN
    serve.BRAIN = BRAIN
    try:
        serve._config_guard(path, text)
    finally:
        serve.BRAIN = was
    _write(path, text)


def _effect(e, act, today, channel, ops):
    """Do what the answer says. Returns the receipt sentence, which always
    names what it acted on."""
    k = e["kind"]
    iso = today.isoformat()
    if k == "still_live":
        front = e["front"]
        ws = _read(_p("workstreams.md"))
        status = _field(ws, front, "Status")
        if status is None:
            raise ValueError(f"there is no front called {front}")
        status = status.strip()
        n = _open_tasks(ws, front)
        word = {"park": "Parked", "drop": "Dropped"}.get(act, "")
        if status.lower() not in LIVE and (act == "live"
                                           or status.lower() == word.lower()):
            # Its status changed since the question: say what is true and
            # change nothing.
            return f"{front} is {status}, so it stays as it is."
        # She acted on the front, so it counts as touched. Ball does not
        # change, so Since stays as it is (the two only move together).
        if act == "live":
            _set_field(front, "Touched", iso)
            return f"Kept. {front} stays on your list."
        _set_field(front, "Status", word)
        _set_field(front, "Touched", iso)
        if not n:
            return f"{word} {front}. It had no open tasks."
        return f"{word} {front}. {n} task{'s' if n != 1 else ''} left your list."
    if k == "let_go":
        import sweep as SW
        cache = _sweep_cache()
        entry = cache["cleared"].get(e["day"]) or {}
        n = len(entry.get("items") or [])
        d = M.parse_date(str(e["day"]))
        on = _day(d) if d else e["day"]
        if act == "fine":
            if n == 1:
                return (f"Kept as it is. The one thing let go on {on} stays "
                        "off your list.")
            return (f"Kept as it is. The {n} things let go on {on} stay off "
                    "your list." if n else
                    f"Kept as it is. Nothing let go on {on} comes back.")
        if not entry:
            raise ValueError("the record of what was let go is not on this "
                             "computer")
        got = _around(SW.restore, cache, e["day"])
        _save_sweep(cache)
        return (f"Brought back {got} thing{'s' if got != 1 else ''} let go on "
                f"{on} to your list.")
    if k == "know":
        import knows
        return _around(knows.set_level, e["value"], act)
    if k == "did_it_happen":
        src = e.get("src") or "workstreams.md"
        m = _task_line(src, e["task"])
        if not m:
            raise ValueError("that task has changed since the question")
        if act == "notyet":
            return f"Left open: {_short(m.group(3))}."
        if m.group(2) == " ":
            _around(ops["task_action"], src, e["task"], "done",
                    channel=channel)
        return f"Ticked off: {_short(m.group(3))}."
    if k == "switch":
        names = dict(_part_names(e))
        ids = [act[5:]] if act.startswith("only:") else list(names)
        shown = [names.get(p, p) for p in ids]
        val = str(e.get("value") or "on").lower() != "off"
        if act == "keep":
            return (f"Left as it is: {_and(shown)} "
                    f"{'stays' if len(shown) == 1 else 'stay'} "
                    f"{'off' if val else 'on'}.")
        import parts as P
        cfg = _config_read()
        for pid in ids:
            key, v = P.setting(cfg, pid, val)
            cfg[key] = v
        _config_write(cfg)
        state = "on again" if val else "off"
        return f"{_and(shown)} {'is' if len(shown) == 1 else 'are'} {state}."
    if k == "date":
        val = act[5:]
        d = M.parse_date(val.split("..")[0])
        when = _day(d) + ("" if ".." not in val else
                          " to " + _day(M.parse_date(val.split("..")[1])))
        if e.get("front"):
            if _field(_read(_p("workstreams.md")), e["front"], "Status") is None:
                raise ValueError(f"there is no front called {e['front']}")
            _set_field(e["front"], "Due", val)
            return f"Filed. {e['front']} is due {when}."
        if e.get("task"):
            src = e.get("src") or "workstreams.md"
            m = _task_line(src, e["task"])
            if not m:
                raise ValueError("that task has changed since the question")
            _around(ops["task_action"], src, e["task"], "due", val,
                    channel=channel)
            return f"Filed. {_short(m.group(3))} is due {when}."
        if e.get("config") == "now.next":
            place = (e.get("place") or "").strip()
            if not place:
                raise ValueError("this question names no place")
            cfg = _config_read()
            now = cfg.setdefault("now", {})
            nxt = [x for x in (now.get("next") or [])
                   if not (x.get("place") == place and x.get("since") == val)]
            nxt.append({"place": place, "since": val})
            now["next"] = sorted(nxt, key=lambda x: str(x.get("since")))
            _config_write(cfg)
            return f"Filed. The brain moves you to {place} on {when}."
        raise ValueError("this date question names nowhere to file it")
    if k == "follow":
        import discover as DISC
        cfg = _config_read()
        name = _folder_name(e["path"])
        if act == "no":
            # The page's "Not a project": the scans stop proposing it.
            d = cfg.setdefault("discover", {})
            d["ignored"] = sorted(set(d.get("ignored") or []) | {name})
            _config_write(cfg)
            return f"Left out. The brain won't propose {name} again."
        src = DISC.add_source(cfg, e["path"])
        _config_write(cfg)
        return f"Following {src['name']}. Its open tasks come in on the next sync."
    if k == "newcomer":
        chat = e["person"]
        if act == "skip":
            # The list Beeper's "hide" writes, so no chat check asks again.
            _write(_p(IGNORED), json.dumps(
                sorted(_ignored_people() | {chat.strip()}), indent=2) + "\n")
            return f"Left out. {chat} won't come up as someone new again."
        circle = act[7:]
        if _on_people_list(chat):
            raise ValueError(f"{chat} is already on your people list")
        import serve
        cfg = _config_read()
        was = serve.PEOPLE
        serve.PEOPLE = _p("people.md")
        try:
            # The page's own add (Beeper's "adopt"): a spelled-out chat name
            # is filed as the word, the chat's name kept as Also.
            name = _around(serve.add_person, M.spelled_name(chat),
                           _cadence(cfg, circle), circle, "nobody", "", False,
                           also=chat)
            seen = M.parse_date(str(e.get("seen") or ""))
            if seen and seen <= today:
                _around(serve.set_person_field, name, "Last", seen.isoformat())
        finally:
            serve.PEOPLE = was
        return f"Added {name} to {circle}."
    raise ValueError("the code does nothing for this question")


def _default_ops():
    """Outside the server (the sweep, a session), ticks go through serve.py's
    own task_action all the same, so the tick path is the one path."""
    import serve
    return {"task_action": serve.task_action}


# ── the change record behind Undo ───────────────────────────────────────────
# The files an answer's effect can reach through code that is not this
# file's (serve's task_action, the sweep's restore); people.md because a
# task tick can touch a person (review, 17 Dec). This file's own writes are
# recorded whatever file they go to.
WATCHED = ("questions.md", "workstreams.md", "today.md", "config.json",
           "people.md", "about-me.md", os.path.join(".cache", "sweep.json"))


def _start():
    _REC.on, _REC.changes = True, []


def _stop():
    ch = _REC.changes or []
    _REC.on, _REC.changes = False, None
    return ch


def _unhunk(cur, hunks):
    """`cur` (a list of lines) with these hunks taken back, or None when a
    hunk's lines can't be found exactly where it left them or, failing
    that, at one unique place with the same lines before it."""
    cur = list(cur)
    for h in sorted(hunks, key=lambda h: -h["at"]):
        new, ctx = h["new"], h["ctx"]

        def fits(p):
            return (cur[p:p + len(new)] == new and p >= len(ctx)
                    and cur[p - len(ctx):p] == ctx)
        if fits(h["at"]):
            p = h["at"]
        else:
            ps = [p for p in range(len(cur) + 1) if fits(p)]
            if len(ps) != 1:
                return None
            p = ps[0]
        cur[p:p + len(new)] = h["old"]
    return cur


def _take_back(changes):
    """Reverse recorded changes, newest first: only those lines, so a line
    another session wrote meanwhile stays. All or nothing: returns the
    files' new texts, or None when any hunk no longer fits."""
    files = {}
    for c in reversed(changes):
        f = c["file"]
        if f not in files:
            files[f] = _read(_p(f)).split("\n")
        got = _unhunk(files[f], c["hunks"])
        if got is None:
            return None
        files[f] = got
    return {f: "\n".join(lines) for f, lines in files.items()}


def _put_back(texts):
    for f, text in texts.items():
        if _read(_p(f)) != text:
            _write(_p(f), text)


# ── the log (unit 1.6) ──────────────────────────────────────────────────────
def log(event, path=None, **fields):
    """One line in evals/ask-log.jsonl (or `path`). `on` stays for the older
    readers of the page's own asks."""
    now = datetime.now()
    row = {"at": now.isoformat(timespec="seconds"), "on": now.date().isoformat(),
           "event": event}
    row.update({k: v for k, v in fields.items() if v not in (None, "")})
    try:
        path = path or _p("evals", "ask-log.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _days_open(e, today):
    d = M.parse_date(str(e.get("asked") or ""))
    return (today - d).days if d else None


# ── answering ───────────────────────────────────────────────────────────────
def apply(key, answer, channel="page", ops=None, today=None):
    """Her answer to the question whose tick key is `key`.

    Returns {"applied": True, "receipt", "undo", "kind", "qid"} when the code
    did what the answer says (the line is ticked with **You said:** and its
    tag stamped `applied=`), or {"applied": False, "kind", ...} when it has
    no effect for this answer and the caller keeps the old way (write it,
    queue it). Raises ValueError when the question is gone or was already
    answered and applied."""
    today = _today(today)
    answer = (answer or "").strip()
    with _locked():
        hits = [e for e in entries(today=today) if e["key"] == key]
        if not hits:
            raise ValueError("that question has changed. Reload the page")
        e = hits[0]
        store = _store()
        if e.get("applied_on") or (not e["open"] and (
                e["qid"] in store["applied"] or _sweep_applied(e))):
            raise ValueError("that question is already answered")
        if not e["open"]:
            return {"applied": False, "kind": e["kind"], "entry": e}
        act = classify(e, answer, today)
        if not act:
            return {"applied": False, "kind": e["kind"], "entry": e}
        r = _apply_one(e, answer, act, channel, ops, today, store, tick=True)
        if r.get("applied") and e["kind"] == "follow":
            r["followed"] = act == "yes"
            # One folder answered: the next held one comes through the door,
            # outside this answer's Undo (it is a question, not its effect).
            admit(today)
        return r


def _apply_one(e, answer, act, channel, ops, today, store, tick):
    _start()
    try:
        receipt = _effect(e, act, today, channel, ops or _default_ops())
        _stamp_line(e["key"], answer, today, tick)
        _sweep_mark(e, today)
    except Exception as exc:                            # noqa: BLE001
        back = _take_back(_stop())
        if back is not None:
            _put_back(back)
        if isinstance(exc, ValueError):
            return {"applied": False, "kind": e["kind"], "entry": e,
                    "error": str(exc)}
        raise
    return _record(e, answer, act, receipt, _stop(), channel, today, store)


def _stamp_line(key, answer, today, tick):
    """Tick the line (when the tap did not already), add **You said:**, and
    stamp `applied=` into its tag so nothing applies it a second time."""
    path = _p("questions.md")
    lines = _read(path).split("\n")
    for i, line in enumerate(lines):
        m = LINE.match(line)
        if not m or key_of(m.group(3)) != key or (tick and m.group(2) != " "):
            continue
        raw = m.group(3)
        stamp = f"applied={today.isoformat()}"
        if TAG.search(raw):
            raw = TAG.sub(lambda t: t.group(0)[:-3].rstrip() + f" {stamp} -->",
                          raw, count=1)
        else:
            raw = raw.rstrip() + f" <!-- q {stamp} -->"
        lines[i] = f"{m.group(1)}[x] {raw}"
        if tick:
            lines.insert(i + 1, f"      **You said:** {answer}")
        _write(path, "\n".join(lines))
        return
    raise ValueError("that question has changed. Reload the page")


def _sweep_applied(e):
    return bool(e.get("fp")) and bool(
        (_sweep_cache()["asked"].get(e["fp"]) or {}).get("applied"))


def _sweep_mark(e, today):
    """The sweep's own record, inside the change Undo takes back, so an
    undone answer is one the sweep will take again."""
    if not e.get("fp"):
        return
    cache = _sweep_cache()
    q = cache["asked"].get(e["fp"])
    if q is not None and not q.get("applied"):
        q["applied"] = today.isoformat()
        _save_sweep(cache)


def _save_sweep(d):
    _write(_p(".cache", "sweep.json"),
           json.dumps(d, indent=1, ensure_ascii=False) + "\n")


def _what(e):
    """The thing an answer acted on, for the Undo receipt."""
    if e.get("front"):
        return e["front"]
    if e.get("task"):
        m = _task_line(e.get("src") or "workstreams.md", e["task"])
        return _short(m.group(3)) if m else "That task"
    if e.get("part"):
        return _and([n for _p_, n in _part_names(e)])
    if e.get("day"):
        d = M.parse_date(str(e["day"]))
        return f"What was let go on {_day(d) if d else e['day']}"
    if e.get("place"):
        return f"Your move to {e['place']}"
    if e.get("kind") == "know" and e.get("value"):
        return f"What you know about {e['value']}"
    if e.get("path"):
        return f"The {_folder_name(e['path'])} folder"
    if e.get("person"):
        return M.spelled_name(e["person"])
    return "It"


def _record(e, answer, act, receipt, changes, channel, today, store):
    tok = hashlib.sha1(f"{e['qid']}|{datetime.now().isoformat()}|{answer}"
                       .encode()).hexdigest()[:12]
    store["undo"][tok] = {"at": datetime.now().isoformat(timespec="seconds"),
                          "qid": e["qid"], "key": e["key"], "kind": e["kind"],
                          "answer": answer, "what": _what(e),
                          "changes": changes}
    store["applied"][e["qid"]] = {"on": today.isoformat(), "answer": answer,
                                  "act": act, "token": tok}
    _save_store(store)
    log("answered", kind=e["kind"], channel=channel, answer=answer,
        days_open=_days_open(e, today), qid=e["qid"], text=e["text"][:90],
        applied=True, receipt=receipt, token=tok)
    return {"applied": True, "receipt": receipt, "undo": tok,
            "kind": e["kind"], "qid": e["qid"]}


def note_answer(e, answer, channel="page", today=None):
    """Log an answer the code does not apply (the queue files it)."""
    today = _today(today)
    log("answered", kind=e["kind"], channel=channel, answer=answer[:200],
        days_open=_days_open(e, today), qid=e["qid"], text=e["text"][:90],
        applied=False)


def apply_answered(today=None, dry=False, ops=None):
    """The sweep's catch-up: an answer to one of the sweep's own questions
    (known by its fingerprint) that is in the file but was not applied (a
    hand edit, an old page). Every other question applies only through the
    page's tap or a session's `answer`, never from the file (review, 17
    Dec). Returns the receipts."""
    today = _today(today)
    done = []
    with _locked():
        store = _store()
        for e in entries(today=today):
            if e["open"] or not e["answer"] or not e.get("fp"):
                continue
            if e.get("applied_on") or e["qid"] in store["applied"]:
                continue
            if _sweep_applied(e):
                continue
            act = classify(e, e["answer"], today)
            if not act:
                continue
            if dry:
                done.append(f"{e['kind']}: {e['answer']} ({e['text'][:60]})")
                continue
            r = _apply_one(e, e["answer"], act, "file", ops, today, store,
                           tick=False)
            if not r["applied"]:
                done.append(f"not applied ({r.get('error')}): {e['text'][:60]}")
                continue
            store = _store()
            done.append(r["receipt"])
    return done


def undo(token, channel="page"):
    """Take an applied answer back: the lines it changed, as they were, and
    nothing else. Refused whole when any of those lines changed since."""
    with _locked():
        store = _store()
        rec = store["undo"].get(token)
        if not rec:
            raise ValueError("there is nothing to undo for that")
        if rec.get("undone"):
            raise ValueError("that was already undone")
        back = _take_back(rec.get("changes") or [])
        if back is None:
            raise ValueError("something changed it since, so it can't be "
                             "put back exactly")
        _put_back(back)
        rec["undone"] = datetime.now().isoformat(timespec="seconds")
        e = next((x for x in entries() if x["qid"] == rec["qid"]), None)
        if e is not None and e["open"]:
            store["applied"].pop(rec["qid"], None)
        else:
            (store["applied"].get(rec["qid"]) or {})["undone"] = rec["undone"]
        _save_store(store)
    log("undone", kind=rec["kind"], channel=channel, qid=rec["qid"],
        answer=rec["answer"], token=token)
    return {"ok": True,
            "receipt": f"Undone. {rec.get('what') or 'It'} is back as it was."}


# ── the one door ────────────────────────────────────────────────────────────
SIMILAR = 0.95       # how alike two questions' words must be to be one


def _similar(a, b):
    na = re.sub(r"[^a-z0-9 ]+", "", a.lower())
    nb = re.sub(r"[^a-z0-9 ]+", "", b.lower())
    return na == nb or difflib.SequenceMatcher(None, na, nb).ratio() > SIMILAR


def _target_id(kind, t):
    return (kind,) + tuple((k, str(t.get(k)).lower()) for k in TARGET_KEYS
                           if k not in ("due", "src", "seen") and t.get(k))


def _repeat(kind, text, tid, others):
    """Is this the same question as one of `others`? Same kind and target,
    or near-identical words. Two questions that each have a kind and
    differ in target are never the same question, however alike the words
    ("Is Finances still live?" and "Is Fitness still live?")."""
    for kind2, t2, text2 in others:
        if kind != "free" and _target_id(kind2, t2) == tid:
            return True
        if kind != "free" and kind2 != "free" and _target_id(kind2, t2) != tid:
            continue
        if _similar(visible(text2), visible(text)):
            return True
    return False


def _check(kind, text, why, target, today):
    if kind not in KINDS:
        raise ValueError(f"there is no question kind called {kind}")
    text = re.sub(r"\s+", " ", (text or "")).strip()
    why = re.sub(r"\s+", " ", (why or "")).strip()
    if not text:
        raise ValueError("a question needs its words")
    if not why:
        raise ValueError("a question needs a why: one line on what her "
                         "answer changes")
    if "<!--" in text or "-->" in text:
        raise ValueError("a question's words can't hold an HTML comment")
    t = {k: re.sub(r"\s+", " ", str(v)).strip() for k, v in target.items()
         if v not in (None, "")}
    unknown = set(t) - set(TARGET_KEYS)
    if unknown:
        raise ValueError("a question can't carry " + ", ".join(sorted(unknown)))
    if kind == "know" and not t.get("value"):
        raise ValueError("a know question needs its field")
    ws = _read(_p("workstreams.md"))
    if kind == "still_live":
        if not t.get("front"):
            raise ValueError("a still_live question needs its front")
        status = _field(ws, t["front"], "Status")
        if status is None:
            raise ValueError(f"there is no front called {t['front']}")
        if status.strip().lower() not in LIVE:
            raise ValueError(f"{t['front']} is {status.strip()}, so there is "
                             "nothing to ask")
    if kind == "let_go" and not M.parse_date(str(t.get("day") or "")):
        raise ValueError("a let_go question needs the day it cleared")
    if kind in ("did_it_happen", "date") and t.get("task"):
        src = t.get("src") or "workstreams.md"
        if not re.fullmatch(r"[0-9a-f]{12}", str(t["task"])):
            t["task"] = key_of(str(t["task"]))
        if not _task_line(src, t["task"]):
            raise ValueError("that task is not in " + src)
    if kind == "did_it_happen" and not t.get("task"):
        raise ValueError("a did_it_happen question needs its task")
    if kind == "switch":
        import parts as P
        ids = [p.strip() for p in str(t.get("part") or "").split(",")
               if p.strip()]
        if not ids or any(p not in P.NAMES for p in ids):
            raise ValueError("a switch question needs a part the brain has")
    if kind == "date":
        n = sum(1 for k in ("front", "task", "config") if t.get(k))
        if n != 1:
            raise ValueError("a date question needs one place to file it: a "
                             "front, a task or now.next")
        if t.get("config") and (t["config"] != "now.next" or not t.get("place")):
            raise ValueError("a date for config files only to now.next, "
                             "with its place")
        if t.get("front") and _field(ws, t["front"], "Status") is None:
            raise ValueError(f"there is no front called {t['front']}")
    if kind == "follow":
        import discover as DISC
        if not t.get("path"):
            raise ValueError("a follow question needs its folder's path")
        # The same checks Yes will make, on a copy, so a folder that can't
        # be followed (outside home, already followed) is never asked about.
        try:
            cfg = json.loads(_read(_p("config.json")) or "{}")
        except ValueError:
            cfg = {}
        t["path"] = DISC.add_source(json.loads(json.dumps(cfg)),
                                    t["path"])["path"]
        if _folder_name(t["path"]) in set(
                (cfg.get("discover") or {}).get("ignored") or []):
            raise ValueError("she said that folder is not a project")
    if kind == "newcomer":
        if not t.get("person"):
            raise ValueError("a newcomer question needs the chat's name")
        if _looks_like_number(t["person"]):
            raise ValueError("a newcomer is a person's name, not a phone "
                             "number: ask about the chat once it has a name")
        who = _on_people_list(t["person"])
        if who:
            raise ValueError(f"{t['person']} is already on her people list"
                             + (f" as {who}" if who != t["person"] else ""))
        if t["person"] in _ignored_people():
            raise ValueError(f"she said {t['person']} is not someone to keep")
        if t.get("seen") and not M.parse_date(str(t["seen"])):
            raise ValueError("seen must be a date, YYYY-MM-DD")
    if kind != "free" and not _names_target(t, text, {}):
        raise ValueError("the question's words must name what it acts on: "
                         "the front, task, folder or person")
    if t.get("due") and not M.parse_date(str(t["due"])):
        raise ValueError("due must be a date, YYYY-MM-DD")
    return text, why, t


def _looks_like_number(name):
    """A chat name that is a phone number, or mostly digits: Beeper names an
    unsaved contact by its number, and that is no one she can file."""
    name = str(name or "")
    digits = sum(c.isdigit() for c in name)
    letters = sum(c.isalpha() for c in name)
    return digits >= 3 and digits > letters


def add(kind, text, why, options=None, by="session", rank=None, today=None,
        **target):
    """The one way a new question gets in. Refuses one without a why, and a
    repeat of an open (or waiting) question, same kind and target or
    near-identical words. Admits at most three a day; the rest wait in rank
    order (a need dated inside 14 days, then what shapes the plan, then
    housekeeping). Returns {"status": "asked"|"waiting", "qid", "text"}."""
    today = _today(today)
    with _locked():
        text, why, t = _check(kind, text, why, target, today)
        if kind == "newcomer":
            # Her circles are the options, read when the page shows it.
            if options:
                raise ValueError("a newcomer's options are her circles; "
                                 "give none")
            options = []
        if options is None:
            options = KINDS[kind]["options"]
        if isinstance(options, str):
            options = [o.strip() for o in options.split("|")]
        options = [o for o in options if o][:4]
        if options and not OPTS.search(text):
            text = f"{text} (options: {' | '.join(options)})"
        tid = _target_id(kind, t)
        store = _store()
        if _repeat(kind, text, tid, [(e["kind"], e, e["raw"])
                                     for e in entries(today=today)
                                     if e["open"]]):
            raise ValueError("that question is already open")
        if _repeat(kind, text, tid, [(w["kind"], w, w["text"])
                                     for w in store["waiting"]
                                     + store["held"]]):
            raise ValueError("that question is already waiting its turn")
        if rank not in RANKS:
            rank = KINDS[kind]["rank"]
        item = dict(t, kind=kind, text=text, why=why, rank=rank, by=by,
                    queued=datetime.now().isoformat(timespec="seconds"))
        if kind == "follow" and _follows_in_flight(store, today) >= FOLLOW_CAP:
            # Three folders are already in front of her: this one is held
            # until she answers one of them (decisions.md, 21 Dec).
            store["held"].append(item)
            _save_store(store)
            return {"status": "held", "text": text, "qid": ""}
        store["waiting"].append(item)
        _save_store(store)
        got = admit(today)
        status = "asked" if any(g["text"] == text for g in got) else "waiting"
        return {"status": status, "text": text,
                "qid": next((g["qid"] for g in got if g["text"] == text), "")}


def _follows_in_flight(store, today):
    """Follow questions open in questions.md or waiting for a day's room."""
    return (sum(1 for e in entries(today=today)
                if e["open"] and e["kind"] == "follow")
            + sum(1 for w in store["waiting"] if w.get("kind") == "follow"))


def _release_held(store, today):
    """Move held folders onto the holding list until three are in flight,
    oldest first, each checked again (a folder followed or turned down
    meanwhile is let go). Saves the store when anything moved; returns the
    let-go items for the log."""
    if not store["held"]:
        return []
    room = FOLLOW_CAP - _follows_in_flight(store, today)
    dropped, moved = [], False
    while room > 0 and store["held"]:
        w = store["held"].pop(0)
        moved = True
        t0 = {k: w[k] for k in TARGET_KEYS if w.get(k)}
        try:
            _check(w["kind"], w["text"], w["why"], t0, today)
        except ValueError as exc:
            dropped.append((w, str(exc)))
            continue
        store["waiting"].append(w)
        room -= 1
    if moved:
        _save_store(store)
    return dropped


def held(today=None):
    return list(_store()["held"])


def admitted_today(today=None, text=None):
    today = _today(today).isoformat()
    return sum(1 for e in entries(text=text) if e.get("tagged")
               and e.get("asked") == today)


def _order(w, today):
    due = M.parse_date(str(w.get("due") or ""))
    r = "dated" if due and (due - today).days <= DATED_DAYS else w.get("rank")
    return (RANKS.index(r) if r in RANKS else 2,
            (due or date.max).isoformat(), w.get("queued", ""))


def waiting(today=None):
    today = _today(today)
    return sorted(_store()["waiting"], key=lambda w: _order(w, today))


def admit(today=None):
    """Move today's room from the holding list into questions.md, best
    first. Each one is checked again as it comes in, since it may have
    waited days: one whose front is no longer live, whose task is gone, or
    that is now a repeat is let go, not asked. Returns what got in."""
    today = _today(today)
    dropped = []
    with _locked():
        store = _store()
        dropped += _release_held(store, today)
        room = DAILY - admitted_today(today)
        if room <= 0 or not store["waiting"]:
            for w, why in dropped:
                log("discarded", kind=w["kind"], channel="file",
                    by=w.get("by"), text=MD.plain(visible(w["text"]))[:90],
                    reason=why)
            return []
        order = sorted(store["waiting"], key=lambda w: _order(w, today))
        pool = [(e["kind"], e, e["raw"]) for e in entries(today=today)
                if e["open"]]
        take, keep = [], []
        for w in order:
            if len(take) >= room:
                keep.append(w)
                continue
            t0 = {k: w[k] for k in TARGET_KEYS if w.get(k)}
            try:
                _, _, t = _check(w["kind"], w["text"], w["why"], t0, today)
            except ValueError as exc:
                dropped.append((w, str(exc)))
                continue
            if _repeat(w["kind"], w["text"], _target_id(w["kind"], t), pool):
                dropped.append((w, "that question is already open"))
                continue
            pool.append((w["kind"], t, w["text"]))
            take.append(dict(w, **t))
        path = _p("questions.md")
        add_lines, got = [], []
        for w in take:
            t = {k: w[k] for k in TARGET_KEYS if w.get(k)}
            line = (f"- [ ] {w['text']} "
                    + tag(w["kind"], w["why"], today.isoformat(), w["rank"], **t))
            add_lines.append(line)
            e = dict(t, kind=w["kind"], asked=today.isoformat(), tagged=True)
            got.append({"text": w["text"], "qid": _qid(e, line[6:]),
                        "kind": w["kind"], "by": w.get("by")})
        if add_lines:
            q = _read(path)
            _write(path, q + ("" if q.endswith("\n") or not q else "\n")
                   + "\n".join(add_lines) + "\n")
        store["waiting"] = keep
        _save_store(store)
    for w, why in dropped:
        log("discarded", kind=w["kind"], channel="file", by=w.get("by"),
            text=MD.plain(visible(w["text"]))[:90], reason=why)
    for g, w in zip(got, take):
        log("asked", kind=g["kind"], channel="file", by=w.get("by"),
            qid=g["qid"], text=MD.plain(visible(w["text"]))[:90],
            waited=(today - M.parse_date(w["queued"][:10])).days
            if M.parse_date(w.get("queued", "")[:10]) else None)
    return got


# ── command line ────────────────────────────────────────────────────────────
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    a = sub.add_parser("add", help="ask a new question through the door")
    a.add_argument("text")
    a.add_argument("--why", required=True,
                   help="one line on what her answer changes or protects")
    a.add_argument("--kind", default="free", choices=sorted(KINDS))
    a.add_argument("--options", help='"A | B" (defaults to the kind\'s own)')
    for k in TARGET_KEYS:
        a.add_argument("--" + k)
    a.add_argument("--rank", choices=RANKS)
    a.add_argument("--by", default="session",
                   help="who asks: session, sweep, audit, stale_facts, …")
    sub.add_parser("list", help="open questions with kind, rank and why")
    sub.add_parser("waiting", help="the holding list, best first, then the "
                   "held folders")
    sub.add_parser("admit", help="let today's room in from the holding list")
    an = sub.add_parser("answer", help="answer one by its key, from a session")
    an.add_argument("key")
    an.add_argument("answer")
    u = sub.add_parser("undo")
    u.add_argument("token")
    x = ap.parse_args(argv)
    if x.cmd in ("answer", "undo"):
        # An answer is hers. A Claude run may ask (add), never answer or
        # take an answer back (review, 17 Dec).
        import browser_core
        if browser_core.in_claude_run():
            print("questions: answering and undoing are hers; a Claude run "
                  "can only ask", file=sys.stderr)
            return 2
    try:
        if x.cmd == "add":
            t = {k: getattr(x, k) for k in TARGET_KEYS if getattr(x, k)}
            r = add(x.kind, x.text, x.why, options=x.options, by=x.by,
                    rank=x.rank, **t)
            print({"asked": "asked: ",
                   "held": "held (three folders are already asked about; "
                           "it comes in when she answers one): "}.get(
                r["status"], "waiting (today's three are taken): "), r["text"])
        elif x.cmd == "list":
            for e in entries():
                if e["open"]:
                    print(f"{e['key']}  [{e['kind']}, {e['rank']}]  "
                          f"{e['text'][:100]}\n      why: {e['why']}")
        elif x.cmd == "waiting":
            for w in waiting():
                print(f"[{w['kind']}, {w['rank']}] {w['text'][:100]}")
            for w in held():
                print(f"[{w['kind']}, held] {w['text'][:100]}")
        elif x.cmd == "admit":
            for g in admit():
                print("asked:", g["text"])
        elif x.cmd == "answer":
            r = apply(x.key, x.answer, channel="session")
            print(r["receipt"] + f"  (undo: {r['undo']})" if r["applied"] else
                  "The code does nothing for that answer; file it by hand "
                  "or from the page.")
        elif x.cmd == "undo":
            print(undo(x.token, channel="session")["receipt"])
        else:
            ap.print_help()
    except ValueError as exc:
        print(f"questions: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
