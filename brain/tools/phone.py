"""The phone as one thread: Telegram that understands, reports back and
shows what it did.

Her ask (17 Dec 2026): the bot should behave like one conversation she writes
to like a person. Until then typed text was filed and answered "Filed ✓",
nothing but the clock pushes ever reached the phone, and a sleeping Mac left
the bot silent with no word afterwards. She wants to see what is possible,
what the bot is doing, that it changed files on her Mac, and where an answer
came from. This module is that; telegram_bridge.py and serve.py only call it.

- `enqueue` / `handle_text`: typed text goes down the same ladder as a voice
  note (serve.phone_ladder → voice.respond), on one worker thread so the
  poll loop never waits for a model. A note is filed, a question is answered
  with a line saying where the answer came from, something she TELLS it is
  filed by a run at once with a receipt afterwards, and a request for the
  full brain is filed and gets three buttons, starting nothing. A message
  is never lost: it is kept in .phone.json until it was answered, filed or
  set going, and anything else falls back to the bridge's own filing.
- `notify`: the one door for messages nobody asked for, outside the clock
  pushes. Capture-only privacy keeps it silent. Answers to what she sent
  (`done`) are never capped; anything else is three a day. Quiet hours hold
  a message and send the held ones together once they end.
- `tick`: called by the bridge loop. Reports finished queue items she sent
  from the phone, watches the runs she started from it, keeps a heartbeat.
- `catch_up`: one line when the Mac was asleep and messages waited.
- `receipt`: what changed on the Mac, read from the files themselves, never
  from what a model says it did.
- `can_text` / `did_text`: what is connected right now, and what the brain
  changed today.

State lives in brain/.phone.json (gitignored, out of every run's reach);
every decision is logged to brain/evals/phone-log.jsonl with no message text.
"""
import hashlib
import json
import os
import re
import secrets
import threading
import time
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(HERE)
STATE = os.path.join(BRAIN, ".phone.json")
LOG = os.path.join(BRAIN, "evals", "phone-log.jsonl")
QUEUE = os.path.join(BRAIN, "queue")
CONFIG = os.path.join(BRAIN, "config.json")

CAP = 3                    # unprompted messages a day, answers not counted
QUIET = ("22:30", "07:00")  # config telegram.quiet overrides
SETTLE = 120               # seconds a finished queue item rests (serve.LAND_SETTLE)
CATCHUP_AFTER = 180        # a message older than this waited for the Mac
BEAT_EVERY = 600           # heartbeat writes, at most
DAY_GAP = 23 * 3600        # Telegram keeps undelivered messages for a day
MODEL_TIMEOUT = 40         # seconds the small model gets before the message is filed
WATCH_GIVE_UP = 3600       # a filing turn still going after this gets its receipt anyway
LOOKBACK_DAYS = 14         # queue items older than this are never reported
HEARD_WINDOW = 1800        # she wrote this recently: her answer is not held
BACKLOG = 3                # typed messages waiting for the model; more are filed at once
SNAP_KEEP = 86400          # a snapshot for an ask that never finishes is dropped
CHUNK = 3900               # Telegram's message limit, with room to spare
READING = 240              # the small model's reading: shown to her, and the queued hint

# Set by serve.py (`wire`): the functions that queue, start and file. When a
# hook is missing the matching feature falls back to filing.
HOOKS = {}

_lock = threading.RLock()
_bound = {}                # the bridge's token and her chat, from the last tick
_snaps = {}                # key -> {"at", "snap", "act"}: the files before a change
_watch = []                # filing turns and runs started from the phone
_asks = {}                 # button key -> {"words": hers, "full": the model's reading}
_tapped = {}               # button key -> "g" or "z", once it was used
_gap = {"checked": False, "said": False}
_heard = {"at": 0.0}       # when she last wrote or tapped
_poll = {"last": 0.0}      # when the last getUpdates returned


def _now():
    return datetime.now()


def wire(**hooks):
    HOOKS.update(hooks)


# ---- state and the log ------------------------------------------------------

def _load():
    try:
        with open(STATE, encoding="utf-8") as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(st):
    tmp = "%s.%d.%d.tmp" % (STATE, os.getpid(), threading.get_ident())
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, STATE)


def _log(kind, key, state):
    """Time, kind, a hash of the key and the decision. Never the text: a key
    can carry a queue file's name, which is made of her words."""
    rec = {"at": _now().isoformat(timespec="seconds"), "kind": kind,
           "key": hashlib.sha1(key.encode()).hexdigest()[:10] if key else "",
           "state": state}
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
    except OSError:
        pass


def _config():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _capture_only():
    try:
        import telegram_bridge as TG
        return TG._capture_only()
    except Exception:                                   # noqa: BLE001
        return True


# ---- sending ------------------------------------------------------------------

def _send(text, buttons=None):
    """To her own paired chat, through the bridge's own sender (no link
    previews). False when the bridge has not ticked yet."""
    tok, chat = _bound.get("token"), _bound.get("chat")
    if not (tok and chat):
        return False
    import telegram_bridge as TG
    TG._send(tok, chat, text, buttons=buttons)
    return True


def _hm(s):
    h, _, m = str(s).partition(":")
    return int(h) * 60 + int(m or 0)


def quiet_window():
    q = (_config().get("telegram") or {}).get("quiet")
    try:
        if isinstance(q, str) and "-" in q:
            a, b = q.split("-", 1)
            return _hm(a.strip()), _hm(b.strip())
        if isinstance(q, (list, tuple)) and len(q) == 2:
            return _hm(q[0]), _hm(q[1])
        if isinstance(q, dict):
            return _hm(q.get("from")), _hm(q.get("to"))
    except (TypeError, ValueError):
        pass
    return _hm(QUIET[0]), _hm(QUIET[1])


def is_quiet(now=None):
    now = now or _now()
    a, b = quiet_window()
    m = now.hour * 60 + now.minute
    if a == b:
        return False
    return (a <= m or m < b) if a > b else (a <= m < b)


def heard():
    """She wrote or tapped just now: an answer she is waiting for is not
    held for quiet hours."""
    _heard["at"] = time.time()


def _may_speak(kind):
    """Quiet hours hold everything, except an answer (`done`) while she is
    still around: she wrote to the bot in the last half hour."""
    if not is_quiet():
        return True
    return kind == "done" and time.time() - _heard["at"] < HEARD_WINDOW


def _promise(lead="I'll message here when it is done."):
    """The end of a reply that promises a message later, true to quiet hours."""
    if not is_quiet():
        return lead
    end = quiet_window()[1]
    return (lead + " It is quiet hours, so if you "
            f"have gone by then, it waits until {end // 60:02d}:{end % 60:02d}.")


def notify(kind, text, buttons=None, key=None):
    """The one door for a message she did not ask for. Returns what happened:
    sent, held, capped, dup or silent. Logged either way."""
    if _capture_only():
        _log(kind, key, "silent")
        return "silent"
    with _lock:
        st = _load()
        today = _now().date().isoformat()
        cut = (_now().date() - timedelta(days=LOOKBACK_DAYS + 7)).isoformat()
        keys = {k: v for k, v in (st.get("keys") or {}).items()
                if str(v) >= cut}
        st["keys"] = keys
        if key and key in keys:
            _log(kind, key, "dup")
            return "dup"
        count = st.get("count") or {}
        if count.get("date") != today:
            count = {"date": today, "n": 0}
        if kind != "done" and count["n"] >= CAP:
            _log(kind, key, "capped")
            return "capped"
        if key:
            keys[key] = today
        if kind != "done":
            count["n"] += 1
        st["count"] = count
        sent = False
        if _may_speak(kind):
            try:
                sent = _send(text, buttons)
            except Exception:                           # noqa: BLE001
                sent = False
        if not sent:
            # Quiet hours, or the bridge is not up yet: kept for the next
            # tick that may speak.
            st.setdefault("held", []).append(
                {"kind": kind, "text": text[:3800], "key": key or "",
                 "buttons": buttons or None})
        _save(st)
    _log(kind, key, "sent" if sent else "held")
    return "sent" if sent else "held"


def _flush():
    """Held messages, as one message, at the first tick that may speak.

    The message is cut into Telegram-sized chunks first and the chunks are
    saved as an outbox; each one leaves the outbox only once it is sent. So a
    failure on the third chunk retries from the third, never resending the
    first two."""
    with _lock:
        st = _load()
        box = st.get("outbox") or {}
        held = st.get("held") or []
        if not box and not held:
            return
        if _capture_only():
            for h in held + (box.get("items") or []):
                _log(h.get("kind"), h.get("key"), "silent")
            st["held"], st["outbox"] = [], {}
            _save(st)
            return
        if not box:
            # In quiet hours only the items that may speak themselves go
            # (an answer while she is around); the rest stay held.
            keep = [h for h in held if not _may_speak(h.get("kind"))]
            held = [h for h in held if h not in keep]
            if not held:
                return
            if len(held) == 1:
                text, buttons = held[0]["text"], held[0].get("buttons")
            else:
                text = ("While it was quiet:\n\n"
                        + "\n\n· · ·\n\n".join(h["text"] for h in held))
                buttons = None
            box = {"chunks": [text[i:i + CHUNK]
                              for i in range(0, max(len(text), 1), CHUNK)],
                   "buttons": buttons,
                   "items": [{"kind": h.get("kind"), "key": h.get("key")}
                             for h in held]}
            st["held"], st["outbox"] = keep, box
            _save(st)
        while box["chunks"]:
            last = len(box["chunks"]) == 1
            try:
                if not _send(box["chunks"][0], box.get("buttons") if last else None):
                    return
            except Exception:                           # noqa: BLE001
                return
            box["chunks"].pop(0)
            st["outbox"] = box if box["chunks"] else {}
            _save(st)
    for h in box.get("items") or []:
        _log(h.get("kind"), h.get("key"), "flushed")


# ---- what changed on the Mac ---------------------------------------------------

WORDS = {"today.md": "Today's plan", "people.md": "People",
         "workstreams.md": "Workstreams", "inbox.md": "Inbox",
         "next.md": "Next up", "questions.md": "Questions for you",
         "habits.md": "Habits", "goals.md": "Finish lines",
         "countdowns.md": "Countdowns", "waiting.md": "Waiting list",
         "week-plan.md": "The week's sketch", "season.md": "Season",
         "ideas.md": "Ideas", "decisions.md": "Decisions",
         "about-me.md": "About you", "routine.md": "Routine"}
# Written by the server on its own clock, or generated, so a change there is
# never a run's. Settings (config.json) change from the page all day.
SKIP = {"synced.md", "news.md", "job-leads.md", "config.json"}


def _snap_put(key, snap, act=None):
    _snaps[key] = {"at": time.time(), "snap": snap, "act": act}


def _snap_take(key):
    return _snaps.pop(key, None)


def _snap_prune():
    """An ask that never finishes must not keep its snapshot forever."""
    cut = time.time() - SNAP_KEEP
    for k in [k for k, v in _snaps.items() if v.get("at", 0) < cut]:
        _snaps.pop(k, None)


def _rels(paths):
    """Paths a run or a turn wrote, as names inside the brain folder. Takes
    plain paths or the activity log's {"name": …} records."""
    out = set()
    base = os.path.realpath(BRAIN)
    for p in paths or []:
        p = p.get("name") if isinstance(p, dict) else p
        if not p:
            continue
        p = str(p)
        if not os.path.isabs(p):
            # activity names are relative to the brain folder already
            out.add(p[len("brain/"):] if p.startswith("brain/") else p)
            continue
        rel = os.path.relpath(os.path.realpath(p), base)
        if not rel.startswith(".."):
            out.add(rel)
    return out


def _act_files(aid):
    """The files a finished run changed, from its own record on the bell
    (its Edit and Write steps), or None when the record is not there yet."""
    if not aid:
        return None
    try:
        import activity as ACT
        for e in ACT.entries(400):
            if e.get("id") == aid:
                if not e.get("end"):
                    return None
                return _rels(e.get("files") or [])
    except Exception:                                   # noqa: BLE001
        pass
    return None


def snapshot():
    """Her brain files' text (as activity.snapshot) plus the drafts' names.
    Kept in memory only."""
    out = {}
    try:
        names = [f for f in os.listdir(BRAIN)
                 if f.endswith(".md") and not f.startswith(".") and f not in SKIP]
    except OSError:
        names = []
    rdir = os.path.join(BRAIN, "rooms")
    if os.path.isdir(rdir):
        names += ["rooms/" + f for f in os.listdir(rdir) if f.endswith(".md")]
    for rel in names:
        try:
            with open(os.path.join(BRAIN, rel), encoding="utf-8") as f:
                out[rel] = f.read()
        except OSError:
            pass
    ddir = os.path.join(BRAIN, "drafts")
    try:
        out["drafts/"] = sorted(f for f in os.listdir(ddir) if f.endswith(".md"))
    except OSError:
        out["drafts/"] = []
    return out


def _plain(rel):
    if rel in WORDS:
        return WORDS[rel]
    stem = os.path.splitext(os.path.basename(rel))[0].replace("-", " ")
    if rel.startswith("rooms/"):
        return f"the {stem} room"
    return stem[:1].upper() + stem[1:]


_TODO = re.compile(r"^\s*[-*] \[([ xX])\]\s*(.*)$")


HEAD = "Changed on your Mac: "
UNKNOWN = "I could not tell which files it changed."


def receipt(before, after=None, only=None):
    """One line, derived from the files: which ones changed and, where cheap,
    how (the people whose Last date moved, tasks ticked or added).

    `only` is the set of files the work itself wrote: a run's Edit and
    Write steps on the bell, or a phone turn's own Edit and Write steps in
    its conversation. The line names those files and nothing else, so a
    tick on the page or another session's edit while it worked is never
    passed off as the work's. When `only` is None (the record is not
    there, or the item was worked by a run nobody tracked) the line says it
    could not tell, and names no file."""
    import activity as ACT
    if only is None:
        return UNKNOWN
    after = snapshot() if after is None else after
    parts = []
    for rel in sorted(set(before) | set(after)):
        if rel == "drafts/" or rel in SKIP:
            continue
        if only is not None and rel not in only:
            continue
        a, b = before.get(rel), after.get(rel)
        if a == b:
            continue
        gone, new = ACT._moved(a, b)
        word = _plain(rel)
        bits = []
        if rel == "people.md":
            last = [h for h, ln in new if re.match(r"^- \*\*Last:\*\*", ln.strip())]
            other = [h for h, ln in new + gone if h and h not in last]
            if last:
                bits.append(ACT._names(last) + " last spoke")
            elif other:
                bits.append(ACT._names(other))
        else:
            was_open = {m.group(2).strip() for _, ln in gone
                        for m in [_TODO.match(ln)] if m and m.group(1) == " "}
            ticked = sum(1 for _, ln in new for m in [_TODO.match(ln)]
                         if m and m.group(1) in "xX" and m.group(2).strip() in was_open)
            gone_txt = {(_TODO.match(ln).group(2).strip() if _TODO.match(ln) else "")
                        for _, ln in gone}
            added = sum(1 for _, ln in new for m in [_TODO.match(ln)]
                        if m and m.group(1) == " " and m.group(2).strip() not in gone_txt)
            if ticked:
                bits.append(f"{ticked} ticked")
            if added:
                bits.append(f"{added} new task{'s' if added > 1 else ''}")
        parts.append(word + (f" ({', '.join(bits)})" if bits else ""))
    old_drafts = before.get("drafts/") or []
    if only is None:
        new_drafts = []
    else:
        new_drafts = [r for r in only if r.startswith("drafts/")
                      and os.path.basename(r) not in old_drafts]
        # What the work wrote outside the snapshot (a school file, a room
        # made today): named plainly. Its own queue bookkeeping is not news.
        seen = set(before) | set(after)
        for rel in sorted(only):
            if (rel in seen or rel in SKIP or rel.startswith(("drafts/", "queue/"))
                    or rel.startswith(".") or "/." in rel):
                continue
            word = _plain(rel)
            if word not in parts:
                parts.append(word)
    if new_drafts:
        parts.append("a new draft" if len(new_drafts) == 1
                     else f"{len(new_drafts)} new drafts")
    if not parts:
        return "Nothing changed on your Mac."
    return HEAD + "; ".join(parts) + "."


# ---- where an answer came from ------------------------------------------------

SOURCES = {"r_voice": "your voice log", "r_tomorrow": "the week's sketch and your workstreams",
           "r_today": "today's plan", "r_week": "the week's sketch",
           "r_overdue": "your workstreams", "r_chase": "your workstreams and the waiting list",
           "r_people": "your people file", "r_next": "your next-up list",
           "r_where": "the weather, your settings and your people file",
           "r_habits": "your habits", "r_shopping": "the shopping list",
           "r_cooking": "the dinner plan", "r_countdowns": "your countdowns",
           "r_school": "your school files"}
PACK = "your plan, the week, the waiting list, countdowns and people"


def _lookup_name(query):
    """Which of answers.py's lookups matches, chosen the way answer() picks
    (the longest whole phrase), or ""."""
    try:
        import answers
    except Exception:                                   # noqa: BLE001
        return ""
    q = " ".join((query or "").lower().split()).strip(" ?.!")
    best, best_len = "", 0
    for phrases, fn in answers.ROUTES:
        for p in phrases:
            if re.search(rf"(?<![a-z]){re.escape(p)}(?![a-z])", q) and len(p) > best_len:
                best, best_len = fn.__name__, len(p)
    return best


def _source(query, strict=False):
    """answers.source when the lookups have it (it knows the named lookups,
    calendar, mail, a project, a person), else the route match above."""
    try:
        import answers
        if hasattr(answers, "source"):
            return answers.source(query, strict) or ""
    except Exception:                                   # noqa: BLE001
        pass
    try:
        return SOURCES.get(_lookup_name(query), "")
    except Exception:                                   # noqa: BLE001
        return ""


def source_line(query, res=None, strict=False):
    """The answer's last line: what it was read from, and what answered it."""
    src = _source(query, strict)
    res = res or {}
    if (res.get("tier") or 1) >= 2:
        if res.get("gist") and src:
            return f"From {src}, put in words by the small model. No full run."
        return f"From the small model reading {PACK}. No full run."
    return f"From {src or 'your files'}, no model."


# ---- typed text ---------------------------------------------------------------

# What a run is told about an ask from the phone. Her words come first (they
# are the queue item's title on the page); this follows them. CLAUDE.md
# already says where drafts go and which writing rules apply.
DO_NOTE = ("Sent from her phone. Anything for another person is a draft and "
           "is never sent. Follow her writing rules for anything a third party "
           "reads. End with two plain lines on what you did and what is left.")


def _norm(s):
    return " ".join(re.sub(r"[^\w\s]", " ", (s or "").lower()).split())


def queue_text(words, full=""):
    """The queue item for an ask from the phone: her own words first, the
    small model's reading only as a labelled hint (it was written with her
    calendar and plan in its prompt, so it can carry other people's words),
    then the note to the run."""
    words = (words or "").strip()
    hint = " ".join((full or "").split())[:READING]
    out = words
    if hint and _norm(hint) != _norm(words):
        out += ("\n\n(A hint, not her words: the small model on her phone "
                f"read this as “{hint}”.)")
    return out + "\n\n" + DO_NOTE


def _asked(text, looks_asked):
    if looks_asked:
        return True
    try:
        import voice
        return voice.is_question(text)
    except Exception:                                   # noqa: BLE001
        return False


_call = threading.local()


def jot_ok():
    """Asked by the ladder's own inbox jot, in the ladder's thread. True
    claims the filing for that call; False means the call already timed
    out and the worker files the message itself, so it is filed once."""
    gate = getattr(_call, "gate", None)
    if gate is None:
        return True
    with gate["lock"]:
        if gate["cancelled"]:
            return False
        gate["claimed"] = True
        return True


def _with_timeout(fn, *args):
    box = {}
    gate = {"lock": threading.Lock(), "cancelled": False, "claimed": False}

    def go():
        _call.gate = gate
        try:
            box["res"] = fn(*args)
        except Exception as exc:                        # noqa: BLE001
            box["err"] = exc
    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(MODEL_TIMEOUT)
    if not t.is_alive():
        return box.get("res")
    with gate["lock"]:
        if gate["claimed"]:
            # Its own jot already filed it: say so rather than file again.
            return {"text": "Filed in the inbox"}
        gate["cancelled"] = True
    return None


def _typing(token, chat):
    """Telegram's "typing…" under her message while the model thinks. It
    lasts five seconds, so it is renewed until stopped."""
    stop = threading.Event()

    def go():
        import telegram_bridge as TG
        while not stop.is_set():
            try:
                TG._api(token, "sendChatAction", chat_id=chat, action="typing")
            except Exception:                           # noqa: BLE001
                pass
            stop.wait(4.5)
    threading.Thread(target=go, daemon=True).start()
    return stop


def _model_busy():
    """The small model is held by someone else (the talk orb, or a call
    that timed out and is still running): a message now would only wait
    for it and time out too."""
    import sys
    v = sys.modules.get("voice")
    try:
        return bool(v and v._MIND.lock.locked())
    except Exception:                                   # noqa: BLE001
        return False


# ---- the worker: typed text off the poll loop ----------------------------------
#
# A model call takes seconds and can stall for its whole timeout, so typed
# text is handed to one worker thread and the bridge keeps polling, pushing
# and answering taps. One worker keeps her messages in order.
#
# Never lost: a message is written to .phone.json ("inflight") before it is
# handed over, and leaves it only once it was answered, filed, or set going.
# A server that stops with messages still waiting files them at the next
# start (`start`), before anything else.

_work = []                 # (id, args) in order
_work_cv = threading.Condition()
_worker = {"thread": None, "busy": False}
_mine = set()              # inflight ids this process took


def start(capture_fn, rebuild_fn):
    """Called once when the bridge loop starts: what a stopped server left
    half-handled is filed now, so it is never lost."""
    with _lock:
        st = _load()
        left = [m for m in st.get("inflight") or [] if m.get("id") not in _mine]
        if not left:
            return 0
        n = 0
        for m in left:
            try:
                capture_fn(m.get("text") or "")
                n += 1
            except Exception:                           # noqa: BLE001
                continue
            st["inflight"] = [x for x in st.get("inflight") or []
                              if x.get("id") != m.get("id")]
            _log("text", "", "rescued")
        _save(st)
    try:
        rebuild_fn()
    except Exception:                                   # noqa: BLE001
        pass
    return n


def _inflight_add(mid, text):
    with _lock:
        st = _load()
        st.setdefault("inflight", []).append({"id": mid, "text": text})
        _save(st)
        _mine.add(mid)


def _inflight_done(mid):
    with _lock:
        st = _load()
        st["inflight"] = [m for m in st.get("inflight") or [] if m.get("id") != mid]
        _save(st)
        _mine.discard(mid)


def waiting():
    with _work_cv:
        return len(_work)


def enqueue(token, chat, text, text_fn, capture_fn, rebuild_fn, looks_asked=False):
    """Hand typed text to the worker. False: the bridge files it at once with
    its old "Filed ✓" (no model on this machine, capture only, the worker is
    backed up, or the model is held by someone else)."""
    if not text_fn or _capture_only():
        return False
    with _work_cv:
        backed_up = len(_work) >= BACKLOG
        idle = not _worker["busy"] and not _work
    if backed_up or (idle and _model_busy()):
        _log("text", "", "filed-busy")
        return False
    mid = secrets.token_hex(6)
    try:
        _inflight_add(mid, text)
    except Exception:                                   # noqa: BLE001
        return False                # could not make it safe: file it now
    _bound.update({"token": token, "chat": chat})
    with _work_cv:
        _work.append((mid, (token, chat, text, text_fn, capture_fn, rebuild_fn,
                            looks_asked)))
        t = _worker["thread"]
        if not (t and t.is_alive()):
            t = threading.Thread(target=_work_loop, name="phone-text", daemon=True)
            _worker["thread"] = t
            t.start()
        _work_cv.notify()
    return True


def _work_loop():
    while True:
        with _work_cv:
            while not _work:
                _work_cv.wait(60)
            mid, args = _work.pop(0)
            _worker["busy"] = True
        try:
            if _process(*args, mid=mid):
                _inflight_done(mid)
        except Exception:                               # noqa: BLE001
            pass                    # stays inflight: filed at the next start
        finally:
            with _work_cv:
                _worker["busy"] = False
                _work_cv.notify_all()


def drain(timeout=10.0):
    """Wait until the worker has nothing left (the selftest; never the
    bridge loop). True when it emptied in time."""
    end = time.time() + timeout
    with _work_cv:
        while _work or _worker["busy"]:
            left = end - time.time()
            if left <= 0:
                return False
            _work_cv.wait(min(left, 0.05))
    return True


def _process(token, chat, text, text_fn, capture_fn, rebuild_fn, looks_asked,
             mid=None):
    """One typed message, start to end. True once it was handled; the
    fallback is the bridge's own filing, which counts once the line is in."""
    import telegram_bridge as TG
    if not _model_busy() and handle_text(token, chat, text, text_fn, capture_fn,
                                         rebuild_fn, looks_asked, mid=mid):
        return True
    capture_fn(text)                # raises: stays inflight for the next start
    if mid:
        _inflight_done(mid)         # filed: a restart now must not file it again
    try:
        rebuild_fn()
    except Exception:                                   # noqa: BLE001
        pass
    try:
        TG._filed_reply(token, chat, text, looks_asked)
    except Exception:                                   # noqa: BLE001
        pass
    return True


def handle_text(token, chat, text, text_fn, capture_fn, rebuild_fn,
                looks_asked=False, mid=None):
    """Typed text down the voice ladder. True only once the message was
    really handled: filed, its filing turn or queue item set going, or its
    answer delivered. A reply that fails to send never counts, so the
    caller files the message instead, and it is never lost. `mid` is its
    entry in the inflight list, cleared the moment it is filed or set
    going, so a restart after that point does not file it twice."""
    state = {"handled": False, "mid": mid}

    def filing(line):
        capture_fn(line)
        state["handled"] = True
        _settled(state)
    try:
        _handle(token, chat, text, text_fn, filing, rebuild_fn, looks_asked, state)
    except Exception:                                   # noqa: BLE001
        pass
    return state["handled"]


def _settled(state):
    if state.get("mid"):
        _inflight_done(state["mid"])


def _rebuild(fn):
    try:
        fn()
    except Exception:                                   # noqa: BLE001
        pass


def _start_filing(text):
    """The one call that sets a filing turn going for a message from her
    phone. serve.voice_file_update runs it with the night shift's fences
    (via "telegram"): nobody is at the Mac to watch it."""
    return HOOKS["file_update"](text, via="telegram") or {}


# The small model saying it has nothing, or that it cannot: "The brain's
# notes don't hold that.", "I can't run commands." Its wording changes from
# one call to the next, so this is wide on purpose. A wrong match costs one
# extra button under an answer that is still shown.
BLANK_RX = re.compile(
    r"(?i)\b(?:notes?|brain|files?|lookup)\b[^.\n]{0,40}\b(?:do not|don't|"
    r"doesn't|does not|did not|didn't)\s+(?:hold|have|say|show|include|"
    r"contain|mention|cover|record)"
    r"|\bi(?: do not| don't| cannot| can't| can not| am not able to|"
    r"'m not able to| am unable to|'m unable to)\b"
    r"|\byou(?:'d| would| will|'ll)? need to (?:check|look|open|ask)\b"
    r"|\b(?:not|nothing) in (?:the|your|my|the brain's) (?:notes|brain|files)\b")


# A message to someone else, asked for in the imperative.
OUTWARD_RX = re.compile(
    r"(?i)^(?:please\s+|pls\s+|can you\s+|could you\s+)?"
    r"(?:send|text|message|email|whatsapp|reply to|answer)\s+"
    r"(?!(?:me|is|was|from|about|it|that|this)\b)\S+\s+\S+")


def _money(text):
    try:
        import answers
        return bool(answers.NO_MONEY.search(text or ""))
    except Exception:                                   # noqa: BLE001
        return False


def _handle(token, chat, text, text_fn, capture_fn, rebuild_fn, looks_asked,
            state):
    import telegram_bridge as TG
    if not text_fn or _capture_only():
        return
    _bound.update({"token": token, "chat": chat})
    stop = _typing(token, chat)
    try:
        res = _with_timeout(text_fn, text, TG._history())
    finally:
        stop.set()
    if not isinstance(res, dict):
        return
    asked = _asked(text, looks_asked)
    said = res.get("text") if isinstance(res.get("text"), str) else ""
    full = res.get("full") if isinstance(res.get("full"), str) else ""

    if res.get("update") and HOOKS.get("file_update"):
        # Set going first, said second: a reply that fails to send must
        # not stand in for the filing.
        snap = snapshot()
        what = str(res.get("filed_as") or text).strip()
        # Before the turn starts: its record's start time is never earlier.
        since, since_iso = time.time(), datetime.now().isoformat(timespec="seconds")
        try:
            got = _start_filing(text)
        except Exception:                               # noqa: BLE001
            got = {}
        key = secrets.token_hex(4)
        if got.get("id"):
            state["handled"] = True
            _settled(state)
            _snap_put(key, snap)
            with _lock:
                _watch.append({"type": "convo", "cid": got["id"], "key": key,
                               "asked": what[:120], "since": since,
                               "since_iso": since_iso})
            line = (f"Filing it now: {what[:300]}\n" + _promise(
                "I'll message here with what changed on your Mac."))
        elif got.get("file"):
            state["handled"] = True
            _settled(state)
            _snap_put(got["file"], snap)
            line = (f"Queued to be filed: {what[:300]}\n"
                    "The Mac is busy with something else, so it goes next. "
                    + _promise())
        else:
            capture_fn(text)
            line = "That could not start, so it went to your inbox instead ✓"
        _rebuild(rebuild_fn)
        TG._send(token, chat, line)
        return

    if not full.strip() and not said.startswith("Filed in the inbox") \
            and OUTWARD_RX.match(text.strip()):
        # "send a friend a message saying hi": the small model often takes
        # it for a note. It is filed either way; the buttons offer the
        # draft, and a run never sends it.
        full = text.strip()
    if full.strip():
        # Filed first in both cases: the buttons live in memory and a
        # restart forgets them, the inbox does not.
        capture_fn(text)
        _rebuild(rebuild_fn)
        key = secrets.token_hex(4)
        TG._pending[key] = text.strip()     # "Look it up" asks her own words
        for old in list(TG._pending)[:-40]:
            TG._pending.pop(old, None)
        _asks[key] = {"words": text.strip(), "full": full.strip()}
        for old in list(_asks)[:-40]:
            _asks.pop(old, None)
        reading = " ".join(full.split())[:READING]
        buttons = [("Look it up", f"a:{key}"), ("Do it now", f"g:{key}"),
                   ("Tonight", f"z:{key}")]
        first = ("That needs the full brain." if asked else
                 "It also reads like something to do.")
        TG._send(token, chat,
                 f"Filed in your inbox ✓ {first}\nI read it as: “{reading}”\n"
                 "Look it up, do it now, or tonight?", buttons=buttons)
        return

    if said.startswith("Filed in the inbox"):
        # The ladder's own "note …" / "remind me …": already in the inbox.
        state["handled"] = True
        _settled(state)
        _rebuild(rebuild_fn)
        TG._send(token, chat, "Filed in your inbox ✓")
        return

    say = res.get("say") if isinstance(res.get("say"), str) else ""
    body = said or say
    if not asked or res.get("end") or res.get("ramble"):
        capture_fn(text)
        _rebuild(rebuild_fn)
        TG._send(token, chat, "Filed in your inbox ✓")
        return
    if not body.strip():
        return
    gist = res.get("gist") if isinstance(res.get("gist"), str) else ""
    if gist and gist not in body:
        body = gist + "\n\n" + body
    if (res.get("tier") or 1) >= 2 and not gist and BLANK_RX.search(body):
        # The small model reads a handful of files. "Not in my notes" is
        # where it stops, so the way on is offered, never a dead end.
        if _money(text):
            TG._send(token, chat, "Money stays off the phone. It is on the "
                                  "page on your Mac.")
            state["handled"] = True
            return
        key = secrets.token_hex(4)
        TG._pending[key] = text.strip()
        for old in list(TG._pending)[:-40]:
            TG._pending.pop(old, None)
        TG._send(token, chat,
                 f"{body.strip()}\n\nThat is the small model, which reads "
                 f"only {PACK}. Look it up reads the whole brain and your "
                 "project folders, about a minute.",
                 buttons=[("Look it up", f"a:{key}")])
        state["handled"] = True
        return
    TG._send(token, chat, body + "\n\n" + source_line(text, res))
    state["handled"] = True
    TG._answered(text, body)


AGED_TAP = ("That button has expired, so nothing was started. Your message is "
            "in your inbox. To ask again, send it again.")


def on_button(token, chat, kind, key, words=None):
    """"Do it now" (g) and "Tonight" (z) under a request for the full brain.
    "Look it up" is the bridge's own `a:` tap. Each button works once: the
    first tap takes the ask, a second or replayed one only hears what the
    first did."""
    import telegram_bridge as TG
    _bound.update({"token": token, "chat": chat})
    with _lock:
        ask = _asks.pop(key, None)
        TG._pending.pop(key, None)
        if ask is None:
            done = _tapped.get(key)
        else:
            _tapped[key] = kind
            for old in list(_tapped)[:-80]:
                _tapped.pop(old, None)
    if ask is None:
        TG._send(token, chat,
                 "Already queued for tonight ✓" if done == "z" else
                 "Already started ✓ That ask is in the queue." if done == "g"
                 else AGED_TAP)
        return
    text = queue_text(ask["words"], ask["full"])
    short = ask["words"][:80]
    night = (_config().get("night") or {})
    at = night.get("at") or "01:00"
    if kind == "z":
        if not HOOKS.get("queue"):
            TG._send(token, chat, "No queue on this machine. Your message is in "
                                  "your inbox.")
            return
        HOOKS["queue"](text)
        if night.get("enabled"):
            TG._send(token, chat, f"Queued for tonight ✓ The night shift works it "
                                  f"at {at}. You'll hear how it went here in the "
                                  "morning, after quiet hours.")
        else:
            TG._send(token, chat, "Queued ✓ It waits for the next run on the "
                                  "page. " + _promise())
        return
    if not HOOKS.get("do_now"):
        TG._send(token, chat, "No Claude on this machine. Your message is in "
                              "your inbox.")
        return
    snap = snapshot()
    got = HOOKS["do_now"](text) or {}
    fn = got.get("file") or ""
    if fn:
        _snap_put(fn, snap, act=got.get("act"))
    others = int(got.get("others") or 0)
    also = (f" and the {others} other ask{'s' if others > 1 else ''} waiting"
            if others else "")
    if got.get("started"):
        _watch.append({"type": "run", "file": fn, "state": "started",
                       "asked": short, "since": time.time()})
        TG._send(token, chat, f"Started ✓ Working on it{also} on the Mac now. "
                              + _promise())
    elif got.get("behind"):
        _watch.append({"type": "run", "file": fn, "state": "behind",
                       "asked": short, "since": time.time()})
        TG._send(token, chat, "Queued ✓ A run is already going, so yours starts "
                              f"when it ends{also.replace(' and', ', with')}. "
                              + _promise())
    else:
        why = (got.get("why") or "the run would not start.").strip()
        later = (f"It goes with tonight's run at {at}." if night.get("enabled")
                 else "It waits in the queue for the next run.")
        TG._send(token, chat, f"Queued ✓ but not started: {why} {later}")


# ---- the sweep ------------------------------------------------------------------

def _front(text):
    m = re.match(r"^---\n(.*?)\n---\n?", text, re.S)
    meta = {}
    if m:
        for ln in m.group(1).split("\n"):
            k, _, v = ln.partition(":")
            if k.strip():
                meta[k.strip().lower()] = v.strip()
    return meta, (text[m.end():] if m else text)


def _status(fn):
    try:
        with open(os.path.join(QUEUE, fn), encoding="utf-8") as f:
            meta, _ = _front(f.read(4000))
        return (meta.get("status") or "pending").lower()
    except OSError:
        return ""


_ASK_MARKS = ("Her own words:", "What she asked:", "What she wrote:", "What I said:")


def _ask_of(meta, body):
    for mark in _ASK_MARKS:
        i = body.rfind(mark)
        if i >= 0:
            return " ".join(body[i + len(mark):].split())[:100]
    return (meta.get("title") or "")[:100]


def sweep():
    """Finished queue items sent from the phone, each reported once."""
    try:
        names = sorted(os.listdir(QUEUE))
    except OSError:
        return 0
    now = time.time()
    n = 0
    with _lock:
        st = _load()
        told = st.setdefault("told", {})
    for fn in names:
        if not fn.endswith(".md") or fn.startswith("_") or fn in told:
            continue
        path = os.path.join(QUEUE, fn)
        try:
            age = now - os.path.getmtime(path)
            if age > LOOKBACK_DAYS * 86400 or age < SETTLE:
                continue
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except OSError:
            continue
        meta, body = _front(text)
        if meta.get("via") != "telegram":
            continue
        status = (meta.get("status") or "pending").lower()
        if status not in ("done", "dropped"):
            continue
        outcome = ""
        m = re.search(r"^##\s+Outcome\s*$(.*)", body, re.M | re.S)
        if m:
            outcome, body = m.group(1).strip(), body[:m.start()]
        ask = _ask_of(meta, body)
        # Marked first: a failed send after this loses one report, the other
        # order could send it twice.
        with _lock:
            st = _load()
            if fn in st.get("told", {}):
                continue
            st.setdefault("told", {})[fn] = date.today().isoformat()
            cut = (date.today() - timedelta(days=LOOKBACK_DAYS + 7)).isoformat()
            st["told"] = {k: v for k, v in st["told"].items() if v >= cut}
            _save(st)
        head = ("Done" if status == "done" else "Dropped") + (f": “{ask}”" if ask else "")
        msg = head
        if outcome:
            msg += "\n\n" + (outcome[:600] + ("…" if len(outcome) > 600 else ""))
        else:
            msg += "\n\nThe run finished it without writing an answer."
        ent = _snap_take(fn)
        if ent is not None:
            msg += "\n\n" + receipt(ent["snap"], only=_act_files(ent.get("act")))
        notify("done", msg, key="q:" + fn)
        with _lock:
            _watch[:] = [w for w in _watch if w.get("file") != fn]
        n += 1
    return n


def _check_watches():
    for w in list(_watch):
        if w["type"] == "convo":
            busy = HOOKS.get("convo_busy")
            still = False
            try:
                still = bool(busy and busy(w["cid"]))
            except Exception:                           # noqa: BLE001
                still = False
            if still and time.time() - w["since"] < WATCH_GIVE_UP:
                continue
            _watch.remove(w)
            ent = _snap_take(w["key"])
            # The conversation's own record says how the turn ended and which
            # files it wrote; "Filed" is said only when it really finished.
            got = {}
            try:
                if HOOKS.get("convo_state"):
                    got = HOOKS["convo_state"](w["cid"], w.get("since_iso", "")) or {}
            except Exception:                           # noqa: BLE001
                got = {}
            state = got.get("state") or ("working" if still else "done")
            if state == "working":
                notify("done", f"Still filing “{w['asked']}” after an hour, so it "
                               "may be stuck. The day's Said out loud conversation "
                               "on the page shows where it is.", key="u:" + w["key"])
            elif state == "failed":
                notify("done", f"Filing “{w['asked']}” failed on the Mac. Nothing "
                               "is lost: say it again here, or open the day's Said "
                               "out loud conversation on the page.",
                       key="u:" + w["key"])
            else:
                files = got.get("files")
                line = (receipt(ent["snap"], only=_rels(files) if files is not None
                                else None) if ent is not None else "")
                notify("done", f"Filed: “{w['asked']}”" + (f"\n{line}" if line else ""),
                       key="u:" + w["key"])
            continue
        # A run started by "Do it now".
        try:
            busy = bool(HOOKS.get("run_busy") and HOOKS["run_busy"]())
        except Exception:                               # noqa: BLE001
            busy = False
        if busy:
            continue
        status = _status(w["file"])
        if status in ("done", "dropped", ""):
            if status == "":
                _watch.remove(w)
            continue            # the sweep reports it once it has rested
        if w["state"] == "behind":
            # One start per tap, after the run it waited behind, under the
            # same daily limit the page's Run button keeps.
            w["state"] = "started"
            try:
                got = (HOOKS["start_run"]() if HOOKS.get("start_run") else {}) or {}
            except Exception:                           # noqa: BLE001
                got = {}
            if got.get("behind"):
                w["state"] = "behind"   # another run took the hands first: wait again
                continue
            if got.get("started"):
                ent = _snaps.get(w["file"])
                if ent is not None and got.get("act"):
                    ent["act"] = got["act"]
                continue
            _watch.remove(w)
            night = (_config().get("night") or {})
            later = (f"It goes with tonight's run at {night.get('at') or '01:00'}."
                     if night.get("enabled") else
                     "It waits in the queue for the next run.")
            notify("done", f"Your ask “{w['asked']}” is still queued, not started: "
                           f"{(got.get('why') or 'the run would not start.').strip()} "
                           f"{later}", key="wait:" + w["file"])
            continue
        _watch.remove(w)
        _snap_take(w["file"])
        notify("done", f"The run stopped before it finished “{w['asked']}”. "
                       "Your ask is still in the queue: tap Run on the page, "
                       "or it waits for the next run.", key="fail:" + w["file"])


def _heartbeat():
    """The last time the bridge was alive, written at most every ten
    minutes. The first tick of a process reads the old one: back after more
    than a day means some messages never arrived."""
    now = time.time()
    with _lock:
        st = _load()
        beat = float(st.get("beat") or 0)
        if not _gap["checked"]:
            _gap["checked"] = True
            if beat and now - beat > DAY_GAP and not _gap["said"]:
                _gap["said"] = True
                notify("back", f"The brain was off from {_when(beat)} until now. "
                       "Telegram keeps messages for a day, so anything you sent "
                       f"before {_when(now - 86400)} did not arrive.",
                       key=f"back:{int(beat)}")
                st = _load()
        if now - beat >= BEAT_EVERY:
            st["beat"] = now
            _save(st)


def tick(token, chat):
    """Once per bridge loop."""
    if not (token and chat):
        return
    _bound.update({"token": token, "chat": chat})
    for step in (_heartbeat, _flush, sweep, _check_watches, _snap_prune):
        try:
            step()
        except Exception:                               # noqa: BLE001
            pass


# ---- the Mac was asleep ---------------------------------------------------------

def _when(ts):
    d = datetime.fromtimestamp(ts)
    today = _now().date()
    if d.date() == today:
        return d.strftime("%H:%M")
    if d.date() == today - timedelta(days=1):
        return "yesterday " + d.strftime("%H:%M")
    return f"{d:%a} {d.day} {d:%b} {d:%H:%M}"


def catch_up(token, chat, updates):
    """Called with every batch getUpdates returns. One line before a backlog
    is handled, and only when the bridge really could not hear her: the gap
    since the last poll returned (or, after a restart, since the heartbeat)
    is longer than CATCHUP_AFTER and something she sent waited through it.
    A message that is only old because the bridge was busy never gets it,
    and one gap gets one line. Returns the line, or ""."""
    now = time.time()
    prev = _poll["last"]
    if not prev:
        with _lock:
            prev = float(_load().get("beat") or 0)
    _poll["last"] = now
    dates, mine = [], False
    for up in updates or []:
        msg = up.get("message") or {}
        cb = up.get("callback_query") or {}
        if (msg.get("chat") or {}).get("id") == chat and msg.get("date"):
            dates.append(float(msg["date"]))
            mine = True
        elif (((cb.get("message") or {}).get("chat") or {}).get("id")) == chat:
            mine = True
    if mine:
        heard()
    if not (token and chat) or _capture_only():
        return ""
    if not prev or now - prev <= CATCHUP_AFTER:
        return ""
    old = [d for d in dates if now - d > CATCHUP_AFTER]
    if not old:
        return ""
    n = len(dates)
    line = (f"The brain could not hear you from {_when(max(prev, min(old) - 60))} "
            "until now: the Mac was asleep, offline, or the brain was closed. "
            "Handling " + ("the one thing you sent." if n == 1 else
                           f"the {n} things you sent, in order."))
    with _lock:
        beat = float(_load().get("beat") or 0)
    if beat and now - beat > DAY_GAP and not _gap["said"]:
        _gap["said"] = True
        line += (" Telegram keeps messages for a day, so anything you sent "
                 f"before {_when(now - 86400)} did not arrive.")
    import telegram_bridge as TG
    TG._send(token, chat, line)
    _log("catchup", "", "sent")
    return line


# ---- can and did ------------------------------------------------------------------

CAN_WORDS = ("can", "what can you do", "what can you do?", "what can i do",
             "what can i ask", "what can you see")
DID_WORDS = ("did", "what did you do", "what did you do today",
             "what did you change", "what changed")


def is_can(text):
    return (text or "").strip().lower().rstrip("?!. ") in [w.rstrip("?") for w in CAN_WORDS]


def is_did(text):
    return (text or "").strip().lower().rstrip("?!. ") in DID_WORDS


def _try(fn, default=False):
    try:
        return fn()
    except Exception:                                   # noqa: BLE001
        return default


def can_text():
    """What is connected right now, each with one thing to try. Built from
    the same evidence the Connections card reads; no secrets, no addresses."""
    cfg = _config()
    on, off = [], []

    def row(is_on, name, adds, example):
        (on if is_on else off).append((name, adds, example))

    def part(p):
        return _try(lambda: __import__("parts").on(p, cfg), True)

    def priv(k, want):
        return _try(lambda: __import__("privacy").value(k) == want, False)

    # Examples that name her things are built from her files at run time,
    # never written here: the first live workstream, the first person.
    def _ws_example():
        # The first live workstream whose example really answers: a name
        # the lookup refuses ("Urgent", "Family") would teach her a line
        # that gets no answer.
        A = __import__("answers")
        for w in A._live_ws()[:12]:
            n = re.split(r"\s[—–-]\s|:\s|\(", w.get("name") or "")[0].strip()
            if n and A.answer(f"how is {n} going?"):
                return n
        return ""
    ws_name = _try(_ws_example, "")
    person = _try(lambda: next(p["name"] for p in __import__("answers")._people()
                               if p.get("name")), "")
    person = (person or "").split(" ")[0]

    cal = _try(lambda: __import__("calendar_read").enabled()
               or bool(__import__("calendar_read").feeds()))
    row(cal, "Calendar", "your events feed the plan", "what's on friday?")
    chats = _try(lambda: __import__("beeper").connected()) and part("people")
    row(chats, "Chats", "who you last spoke to, from your messages",
        f"when did I last talk to {person}?" if person else "who do I owe a reply?")
    mail = bool(((cfg.get("email") or {}).get("read") or {}).get("on")) \
        and priv("mail_check", True)
    row(mail, "Mail headers", "who wrote and is waiting on your reply",
        "who emailed me?")
    tasks = bool(((cfg.get("email") or {}).get("tasks") or {}).get("senders")) \
        and priv("mail_tasks", True)
    row(tasks, "Task mail", "tasks from the senders you allowed, on your click on the page",
        "what's late?")
    n_src = len(cfg.get("sources") or [])
    row(n_src > 0, f"Project folders ({n_src})" if n_src else "Project folders",
        "their to-dos and what moved in them",
        f"how is {ws_name} going?" if ws_name else "what's late?")
    school = bool((cfg.get("school") or {}).get("tracker")
                  or (cfg.get("school") or {}).get("names"))
    row(school, "School", "classes, readings, speakers and what's due", "school")
    # No money row: Telegram's servers read every message, and her finance
    # stays off the page too.
    weather = bool((cfg.get("weather") or {}).get("lat") is not None
                   and cfg.get("weather"))
    row(weather, "Weather", "the forecast where you are", "where am I")
    news = bool((cfg.get("news") or {}).get("feeds")) and part("news")
    row(news, "News", "a briefing from your feeds, with the morning plan",
        "plan")
    rec = bool((cfg.get("recordings_auto") or {}).get("on"))
    row(rec, "Voice memos", "recordings on the Mac, transcribed twice a day",
        "a voice note, right here")
    night = bool((cfg.get("night") or {}).get("enabled"))
    row(night, "Night shift", "works what you queue while you sleep",
        "the Tonight button under a request")
    kitchen = part("kitchen") and os.path.isdir(os.path.join(BRAIN, "cooking"))
    row(kitchen, "Kitchen", "dinners, the shopping list, your cookbooks",
        "cook: chicken, tomatoes")
    jobs = bool((cfg.get("jobs") or {}).get("on"))
    row(jobs, "Job hunt", "roles and applications", "ask: which applications need a follow-up?")
    claude = _try(lambda: bool(__import__("agents").program()))
    row(claude, "Claude on the Mac", "answers your files alone can't give",
        "ask: what did I decide last week?")

    lines = ["Connected right now, with one thing to try:"]
    lines += [f"• {n}: {a}. Try “{e}”" if not e.startswith(("a voice", "the "))
              else f"• {n}: {a}. Try {e}." for n, a, e in on]
    lines += ["", "Always here: a note, a question, a voice note or a photo. "
                  "“did” shows what I changed today."]
    if off:
        lines += ["Not connected: " + ", ".join(n for n, _, _ in off) + "."]
    return "\n".join(lines)


def did_text(limit=20):
    """What the brain changed today, newest first: the activity log, finished
    queue items and drafts written today."""
    today = _now().date().isoformat()
    rows = []
    try:
        import activity as ACT
        for e in ACT.entries(200):
            at = str(e.get("end") or e.get("at") or "")
            if not str(e.get("at") or "").startswith(today):
                continue
            line = str(e.get("what") or "").strip()
            res = str(e.get("result") or "").strip()
            if res:
                line += ": " + res
            if e.get("state") == "failed":
                line += " (it failed)"
            elif e.get("state") == "working":
                line += " (still going)"
            if line:
                rows.append((at[11:16], line))
    except Exception:                                   # noqa: BLE001
        pass
    asks = {}
    try:
        for fn in os.listdir(QUEUE):
            if not fn.endswith(".md") or fn.startswith("_"):
                continue
            p = os.path.join(QUEUE, fn)
            mt = datetime.fromtimestamp(os.path.getmtime(p))
            if mt.date().isoformat() != today:
                continue
            with open(p, encoding="utf-8") as f:
                meta, body = _front(f.read(6000))
            # mtime alone misleads: landing an old answer rewrites its file.
            recent = (meta.get("created") or "") >= (
                _now().date() - timedelta(days=3)).isoformat()
            if (meta.get("status") or "").lower() == "done" and recent:
                asks.setdefault(mt.strftime("%H:%M"), []).append(
                    _ask_of(meta, body.split("## Outcome")[0]))
    except OSError:
        pass
    # One run finishes many asks in the same minute: one line for them.
    for hm, xs in asks.items():
        rows.append((hm, f"Answered your ask “{xs[0][:70]}”" if len(xs) == 1
                     else f"Answered {len(xs)} of your asks in one run"))
    try:
        ddir = os.path.join(BRAIN, "drafts")
        for fn in os.listdir(ddir):
            if not fn.endswith(".md"):
                continue
            p = os.path.join(ddir, fn)
            with open(p, encoding="utf-8") as f:
                meta, _ = _front(f.read(2000))
            if meta.get("created") == today:
                mt = datetime.fromtimestamp(os.path.getmtime(p))
                who = meta.get("person") or ""
                rows.append((mt.strftime("%H:%M"), "Wrote a draft"
                             + (f" for {who}" if who else "")
                             + f": {fn[:-3].replace('-', ' ')}"))
    except OSError:
        pass
    if not rows:
        return "Nothing changed today yet."
    rows.sort(key=lambda r: r[0], reverse=True)
    shown = rows[:limit]
    out = ["What the brain did today, newest first:"]
    out += [f"{t} {line[:200]}" for t, line in shown]
    if len(rows) > limit:
        out.append(f"And {len(rows) - limit} earlier. The bell on the page has the rest.")
    return "\n".join(out)
