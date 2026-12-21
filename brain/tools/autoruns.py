#!/usr/bin/env python3
"""Everything the brain runs on its own, in one list (her ask, 26 Oct 2026).

    python3 brain/tools/autoruns.py                    the list, as plain lines
    python3 brain/tools/autoruns.py time morning 07:30  move a time (the page does this)
    python3 brain/tools/autoruns.py wake               does the Mac wake for the night shift

Her words: "be able to see all the things running automatically and be able
to edit them from the brain, like the run for the news at 7am". The list is
drawn on Make it yours (tab_yours.py). Each row's switch is the switch that
already exists for it (the Usage page's AI switches, Parts of the brain,
the morning plan's sources, the night shift), so a row here and its home
elsewhere can never disagree. What this file adds is the times:

  morning     the 7am job (morning.sh). Every morning step moves with it,
              because they run in one script, in order. The time lives in the
              Mac's launchd agent, read back from it here, and moving it re-runs
              setup_morning.sh --at. Between 05:00 and 11:00: the phone push
              stops at 11.
  night       the night shift (night.sh), config night.at; re-runs
              setup_night.sh when it is installed. Between 23:00 and 05:59,
              where night.sh agrees to run, and five hours before the morning,
              so the two never share a usage window.
  recordings  config recordings_auto.times, one to four times a day.
  evening     config daily_update.at, the Telegram evening check, and
  remind      daily_update.remind, its one reminder.

Installing a schedule from the page takes her fingerprint (her decision,
21 Dec, reversing the 26 Oct rule that a page never sets one): Schedule it
on Make it yours runs the same setup script, after Touch ID, and refuses on
a Mac without the Touch ID helper (schedule() below). The night shift also
asks the Mac to wake for it, through macOS's own password prompt, and never
over a repeating wake she set herself (wake() below). On Windows the morning
and night jobs are scheduled and timed with their setup scripts.
"""
import contextlib
import json
import os
import plistlib
import re
import subprocess
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(HERE)
ROOT = os.path.dirname(BRAIN)
CONFIG = os.path.join(BRAIN, "config.json")
AGENTS = os.path.expanduser("~/Library/LaunchAgents")
MORNING_LABEL = "com.lifebrain.morning"
NIGHT_LABEL = "com.lifebrain.night"
# Tests point the setup scripts at a throwaway home (a fake launchctl first
# on PATH); None is the real environment.
SCRIPT_ENV = None
TIME_RX = re.compile(r"^\s*(\d{1,2})[:h.](\d{2})\s*$")


def _cfg():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def _hm(s):
    m = TIME_RX.match(str(s or ""))
    if not m:
        raise ValueError(f"'{s}' is not a time: write it like 07:30")
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        raise ValueError(f"'{s}' is not a time of day")
    return h, mi


def _fmt(h, mi):
    return f"{h:02d}:{mi:02d}"


# ── the two launchd agents ────────────────────────────────────────────────

def _agents_dir():
    home = (SCRIPT_ENV or {}).get("HOME")
    return os.path.join(home, "Library", "LaunchAgents") if home else AGENTS


def morning_plist():
    """The installed morning agent, or None. Older installs used a label
    per person (com.<name>.lifebrain-today); setup_morning.sh retires them."""
    d = _agents_dir()
    p = os.path.join(d, MORNING_LABEL + ".plist")
    if os.path.exists(p):
        return p
    try:
        old = sorted(n for n in os.listdir(d) if n.endswith(".lifebrain-today.plist"))
    except OSError:
        old = []
    return os.path.join(d, old[0]) if old else None


def _plist_time(path):
    try:
        with open(path, "rb") as f:
            iv = (plistlib.load(f) or {}).get("StartCalendarInterval") or {}
        if isinstance(iv, list):
            iv = iv[0] if iv else {}
        return _fmt(int(iv.get("Hour", 7)), int(iv.get("Minute", 0)))
    except (OSError, ValueError, TypeError, plistlib.InvalidFileException):
        return None


def morning_time():
    """(time, installed): the 7am job's real time, read from its agent."""
    if sys.platform != "darwin":
        return "07:00", None              # Windows' Task Scheduler: not read here
    p = morning_plist()
    return ((_plist_time(p) or "07:00"), True) if p else ("07:00", False)


def night_time(cfg=None):
    """(time, installed). The time is night_config's, the one setup_night.sh
    schedules: config.json is writable by runs, so a value that is not a
    real time of day falls back to the default rather than reaching a
    shell, a plist or the administrator prompt (wake())."""
    import night_config as NC
    if cfg is None:
        at = NC.load()["at"]
    else:
        at = NC.clean_at((cfg.get("night") or {}).get("at"))
    if sys.platform != "darwin":
        return at, None
    return at, os.path.exists(os.path.join(_agents_dir(), NIGHT_LABEL + ".plist"))


# ── moving a time ─────────────────────────────────────────────────────────

def _run_setup(script, *args):
    env = dict(os.environ) if SCRIPT_ENV is None else dict(SCRIPT_ENV)
    r = subprocess.run(["/bin/zsh", os.path.join(HERE, script), *args],
                       cwd=ROOT, env=env, capture_output=True, text=True,
                       timeout=60)
    if r.returncode != 0:
        raise ValueError(f"{script} didn't finish: "
                         + ((r.stderr or r.stdout).strip().splitlines() or ["?"])[-1][:200])
    return r.stdout


def _save_cfg(mutate):
    import config_io
    cfg = _cfg()
    mutate(cfg)
    config_io.save(CONFIG, cfg)


def _mins_between(a, b):
    """Minutes from time a forward to time b, round the clock."""
    return ((b[0] * 60 + b[1]) - (a[0] * 60 + a[1])) % (24 * 60)


def set_time(what, value):
    """Move one time. Returns the new time in words for the page."""
    if what == "morning":
        h, mi = _hm(value)
        if not 5 <= h < 11:
            raise ValueError("the morning job runs between 05:00 and 11:00: "
                             "after 11 the plan no longer goes to your phone")
        nat, _ = night_time()
        if _mins_between(_hm(nat), (h, mi)) < 5 * 60:
            raise ValueError(f"keep it five hours after the night shift ({nat}), "
                             "so the two never share a usage window")
        if sys.platform != "darwin":
            raise ValueError("on Windows, set the time with Set Up Mornings")
        if not morning_plist():
            raise ValueError("mornings aren't scheduled on this Mac yet: run "
                             "zsh brain/tools/setup_morning.sh once")
        _run_setup("setup_morning.sh", "--at", _fmt(h, mi))
        got = _plist_time(morning_plist())
        if got != _fmt(h, mi):
            raise ValueError("the schedule didn't take the new time")
        return got
    if what == "night":
        h, mi = _hm(value)
        if 6 <= h < 23:
            raise ValueError("the night shift runs between 23:00 and 05:59")
        mt, _ = morning_time()
        if _mins_between((h, mi), _hm(mt)) < 5 * 60:
            raise ValueError(f"keep it five hours before the morning job ({mt}), "
                             "so the two never share a usage window")
        _save_cfg(lambda c: c.setdefault("night", {}).__setitem__("at", _fmt(h, mi)))
        _, installed = night_time()
        if installed:
            _run_setup("setup_night.sh")
        return _fmt(h, mi)
    if what == "recordings":
        parts = [p for p in re.split(r"[,\s]+(?:and\s+)?", str(value or "")) if p]
        if not 1 <= len(parts) <= 4:
            raise ValueError("give one to four times, like 12:30, 19:30")
        times = sorted({_fmt(*_hm(p)) for p in parts})
        _save_cfg(lambda c: c.setdefault("recordings_auto", {}).__setitem__("times", times))
        return ", ".join(times)
    if what in ("evening", "remind"):
        h, mi = _hm(value)
        if not 17 <= h <= 23:
            raise ValueError("the evening check runs between 17:00 and 23:59")
        cfg = _cfg()
        du = dict(cfg.get("daily_update") or {})
        other = du.get("remind" if what == "evening" else "at") or (
            "22:30" if what == "evening" else "20:30")
        at, rem = ((h, mi), _hm(other)) if what == "evening" else (_hm(other), (h, mi))
        if rem <= at:
            raise ValueError("the reminder comes after the evening check")
        _save_cfg(lambda c: c.__setitem__("daily_update", dict(
            du, **{"at" if what == "evening" else "remind": _fmt(h, mi)})))
        return _fmt(h, mi)
    raise ValueError("that is not a time the brain keeps")


# ── scheduling from the page (21 Dec, her decision) ──────────────────────

def schedule(what, lock=None):
    """Schedule it: install the morning job or the night shift's launchd
    agent, the one its setup script installs, after her fingerprint. A Mac
    without the Touch ID helper refuses (her decision, 21 Dec), so a missing
    helper never turns a fingerprint into a click. Returns what the page
    says: the time, and for the night whether the Mac now wakes for it.
    `lock` guards the config write (the server's EDIT)."""
    if what not in ("morning", "night"):
        raise ValueError("that is not a job the brain schedules")
    if sys.platform != "darwin":
        raise ValueError("on Windows, schedule it with its setup file")
    import touchid as TID
    if not TID.built("brainconfirm"):
        raise ValueError(TID.NOT_SET_UP)
    name = "the 7am plan" if what == "morning" else "the night shift"
    if TID.confirm("schedule " + name + " on this Mac") is not True:
        raise ValueError("not confirmed, so nothing was scheduled")
    if what == "morning":
        _run_setup("setup_morning.sh")
        at, inst = morning_time()
        if not inst:
            raise ValueError("the schedule didn't take: nothing was installed")
        return {"at": at}
    _run_setup("setup_night.sh")
    at, inst = night_time()
    if not inst:
        raise ValueError("the schedule didn't take: nothing was installed")
    # The schedule is in: a wake that fails or times out after it is the
    # wake's failure, not the schedule's, so the page says both.
    try:
        w = wake(at, lock=lock)
    except (ValueError, OSError, subprocess.SubprocessError):
        w = "failed"
    return {"at": at, "wake": w,
            "enabled": bool((_cfg().get("night") or {}).get("enabled"))}


# The Mac's own repeating wake. A sleeping Mac runs the night shift only
# when it next wakes, and night.sh refuses a daylight wake, so a closed
# laptop skips every night without one. `pmset repeat` needs an
# administrator, so the page asks macOS for it (its own password prompt),
# and it replaces the Mac's whole repeating schedule, so it is set only
# when there is none, or the only one is the wake the brain set before
# (config night.wake). A wake she set herself is never touched.
WAKE_RX = re.compile(r"^\s*(\w+)\s+at\s+(\d{1,2}):(\d{2})\s*([AP]M)?\s*(.*)$", re.I)
WAKE_KINDS = ("wake", "wakepoweron", "wakeorpoweron", "poweron")


def _pmset_sched():
    """`pmset -g sched`, which needs no password. None when unreadable."""
    try:
        r = subprocess.run(["/usr/bin/pmset", "-g", "sched"], capture_output=True,
                           text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _repeats(text):
    """The repeating events from `pmset -g sched`: (kind, "HH:MM", days)."""
    out, inside = [], False
    for line in (text or "").splitlines():
        if line.strip().lower().startswith("repeating power events"):
            inside = True
            continue
        if inside and line and not line[:1].isspace():
            break
        m = WAKE_RX.match(line) if inside else None
        if m:
            h, mi, ap = int(m.group(2)), int(m.group(3)), (m.group(4) or "").upper()
            if ap:
                h = h % 12 + (12 if ap == "PM" else 0)
            out.append((m.group(1).lower(), _fmt(h, mi), m.group(5).strip().lower()))
    return out


def wake_state(at, cfg=None):
    """Whether the Mac wakes for a night shift at `at`, read without asking:
    "on" (a daily wake at that time), "offer" (the page may set one),
    "other" (a repeating schedule she set, left alone), None (unreadable,
    or not a Mac)."""
    if sys.platform != "darwin":
        return None
    text = _pmset_sched()
    if text is None:
        return None
    ev = _repeats(text)
    if any(k in WAKE_KINDS and t == at and d == "every day" for k, t, d in ev):
        return "on"
    if not ev:
        return "offer"
    ours = str(((_cfg() if cfg is None else cfg).get("night") or {}).get("wake") or "")
    if len(ev) == 1 and ev[0][0] in WAKE_KINDS and ev[0][1] == ours:
        return "offer"                  # the brain's own, at an older time
    return "other"


# What may reach the administrator prompt: a real HH:MM and nothing else.
# The time comes from config.json, which runs can write, and is pasted into
# an AppleScript string that runs as root (the 21 Dec review's blocker).
WAKE_AT_RX = re.compile(r"([01]?\d|2[0-3]):[0-5]\d")


def _checked_at(at):
    if not isinstance(at, str) or not WAKE_AT_RX.fullmatch(at):
        raise ValueError("the night shift's time isn't a time of day, so the "
                         "wake wasn't set")
    return at


def _admin_pmset(at):
    """Set the daily wake through macOS's own administrator prompt. True
    when set, False when she cancelled; raises on anything else, and on a
    time that is not a plain HH:MM before anything runs."""
    at = _checked_at(at)
    cmd = f"/usr/bin/pmset repeat wakeorpoweron MTWRFSU {at}:00"
    script = (f'do shell script "{cmd}" with prompt "The brain asks to wake '
              f'this Mac at {at} each night for the night shift." '
              "with administrator privileges")
    r = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True,
                       text=True, timeout=300)
    if r.returncode == 0:
        return True
    if "-128" in (r.stderr or ""):
        return False
    raise ValueError("the wake wasn't set: "
                     + ((r.stderr or "").strip().splitlines() or ["?"])[-1][:160])


def wake(at, lock=None):
    """Ask the Mac to wake at `at` every day, for the night shift. Returns
    "on" (it already does, or now does), "other" (her own repeating
    schedule, left alone), "declined" (she cancelled macOS's prompt) or
    None (not readable here). A time that is not a plain HH:MM raises
    before anything is read or run."""
    at = _checked_at(at)
    st = wake_state(at)
    if st != "offer":
        return st
    if not _admin_pmset(at):
        return "declined"
    with (lock or contextlib.nullcontext()):
        _save_cfg(lambda c: c.setdefault("night", {}).__setitem__("wake", at))
    return wake_state(at) or "on"


# ── the list ──────────────────────────────────────────────────────────────

def _telegram_paired():
    try:
        with open(os.path.join(BRAIN, ".telegram.json"), encoding="utf-8") as f:
            return bool((json.load(f) or {}).get("chat_id"))
    except (OSError, ValueError, AttributeError):
        return False


def _last_morning():
    """When the morning job last started, from its own log."""
    try:
        with open(os.path.join(BRAIN, ".morning.log"), "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 60_000))
            tail = f.read().decode("utf-8", "replace")
    except OSError:
        return ""
    hits = re.findall(r"--- (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) morning run ---", tail)
    return hits[-1] if hits else ""


def _last_night():
    p = os.path.join(BRAIN, ".night-report.md")
    try:
        return datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M")
    except OSError:
        return ""


def groups(cfg=None):
    """The list, by when: each group has a title, its time (and whether the
    page can move it), and rows. A row's `switch` names the switch it shares:
    ("ai", key) the Usage page's, ("part", id) a part or a morning-plan source,
    ("night",) the night shift's. None: it has no switch of its own."""
    import parts as PARTS
    import usage
    cfg = _cfg() if cfg is None else cfg
    ai = lambda k: usage.switch(k, cfg)                      # noqa: E731
    pon = lambda p: PARTS.on(p, cfg)                         # noqa: E731
    tg = _telegram_paired()
    try:
        import model as M
        school = bool(M.school_tab_on(cfg))
    except Exception:                                   # noqa: BLE001
        school = False
    try:
        import beeper
        bee = bool(beeper.connected())
    except Exception:                                   # noqa: BLE001
        bee = False
    finance = os.path.exists(os.path.join(BRAIN, "finance", "state.json"))

    mt, m_inst = morning_time()
    morning = [
        {"id": "plan", "name": "Today’s plan", "on": ai("morning"),
         "switch": ("ai", "morning"),
         "what": "Claude writes the day’s three and the rest of the plan. "
                 "Off, the morning still syncs and rebuilds for free."},
        {"id": "openers", "name": "Prepared tasks", "on": ai("openers"),
         "switch": ("ai", "openers"),
         "what": "With the plan, the day’s tasks get their legwork done: a "
                 "number looked up, a first message drafted. Never sends."},
        {"id": "news", "name": "News briefing", "on": pon("news"),
         "switch": ("part", "news"),
         "what": "The day’s headlines from the outlets you follow."},
    ]
    if pon("news"):
        morning.append({"id": "newsai", "name": "News breakdowns",
                        "on": ai("news"), "switch": ("ai", "news"),
                        "what": "A plain-language explainer on the topics you "
                                "are learning, one small AI call each."})
    morning += [
        {"id": "mail", "name": "Who emailed you", "on": pon("plan:mail"),
         "switch": ("part", "plan:mail"),
         "what": "Who is waiting on a reply by email, from the Mail app. "
                 "Names and dates only, never a subject or a body."},
        {"id": "extras", "name": "Morning extras", "on": ai("extras"),
         "switch": ("ai", "extras"),
         "what": "Clearer wording for task titles, dates found in class slides, "
                 "and once a week the lessons from your corrections."},
    ]
    if pon("jobs"):
        morning.append({"id": "jobs", "name": "Job boards", "on": True,
                        "switch": ("part", "jobs"),
                        "what": "New roles at the companies you follow."})
    if bee:
        morning.append({"id": "beeper", "name": "Chats", "on": True, "switch": None,
                        "what": "Who you last spoke to, from Beeper: names and "
                                "dates only. Disconnect it in Settings, Connections."})
    if finance:
        morning.append({"id": "bank", "name": "Bank balances", "on": True,
                        "switch": None, "what": "Balances and transactions, "
                        "read only. Your banks are in Settings."})
    if school:
        morning.append({"id": "school", "name": "Class material", "on": True,
                        "switch": None, "what": "New slides read for dates, and "
                        "downloads filed by course, while School is on."})
    if tg:
        morning.append({"id": "push", "name": "The plan on your phone", "on": True,
                        "switch": None, "what": "Telegram sends the plan once it "
                        "is written, until 11:00."})

    nat, n_inst = night_time(cfg)
    n = cfg.get("night") or {}
    try:
        import night_config
        jobs = night_config.load()["jobs"]
    except Exception:                                   # noqa: BLE001
        jobs = n.get("jobs") or []
    nb = n.get("on_battery")
    bat = ("plugged in or not" if nb is True else
           f"on battery only above {nb}%"
           if isinstance(nb, (int, float)) and not isinstance(nb, bool)
           else "only when plugged in")
    night = [{"id": "night", "name": "The night shift", "on": bool(n.get("enabled")),
              "switch": ("night",), "jobs": jobs,
              "what": "Heavy jobs while you sleep, in their own usage window, "
                      f"{bat}: " + (", ".join("/" + j for j in jobs) or "nothing yet")
                      + ". It never sends anything."}]

    rec = cfg.get("recordings_auto") or {}
    day = [
        {"id": "sync", "name": "Folder sync", "on": float(cfg.get("auto_sync_minutes",
                                                                  20) or 0) > 0,
         "switch": None, "every": int(float(cfg.get("auto_sync_minutes", 20) or 0)),
         "what": "Reads your project folders for open tasks and saves the brain, "
                 "while the page's server is running."},
        {"id": "recordings", "name": "Recordings", "on": ai("recordings"),
         "switch": ("ai", "recordings"), "times": list(rec.get("times") or []),
         "time_edit": "recordings",
         "what": "New voice memos are transcribed on this Mac and filed into "
                 "the brain."},
    ]
    if tg:
        du = cfg.get("daily_update") or {}
        day.append({"id": "evening", "name": "Evening check-in", "on": True,
                    "switch": None, "at": du.get("at") or "20:30",
                    "remind": du.get("remind") or "22:30", "time_edit": "evening",
                    "what": "Telegram asks how the day went, and once more "
                            "later if you haven't answered."})
        if school:
            day.append({"id": "schoolpush", "name": "Tomorrow at school",
                        "on": True, "switch": None, "at": "18:30",
                        "what": "Telegram sends tomorrow's classes and what is due."})

    week = [{"id": "scout", "name": "Things to do", "on": pon("season"),
             "switch": ("part", "season"),
             "what": "Once a week the scout looks for concerts and nights out "
                     "that match your taste, at night or the morning after."}]
    return [
        {"id": "morning", "title": "Every morning", "at": mt, "installed": m_inst,
         "time_edit": "morning", "last": _last_morning(), "rows": morning},
        {"id": "night", "title": "Every night", "at": nat, "installed": n_inst,
         "time_edit": "night", "last": _last_night(), "rows": night,
         "wake": wake_state(nat, cfg) if n_inst else None},
        {"id": "day", "title": "Through the day", "rows": day},
        {"id": "week", "title": "Every week", "rows": week},
    ]


def main(argv):
    if argv[:1] == ["time"] and len(argv) == 3:
        print(set_time(argv[1], argv[2]))
        return 0
    if argv[:1] == ["wake"]:
        at, inst = night_time()
        print(f"night shift at {at}: " + ("not scheduled" if not inst else
              {"on": "the Mac wakes for it", "offer": "the Mac doesn't wake for it",
               "other": "the Mac has its own repeating schedule, left alone"}
              .get(wake_state(at), "couldn't read the Mac's wake schedule")))
        return 0
    for g in groups():
        print(g["title"] + (f" at {g['at']}" if g.get("at") else "")
              + ("" if g.get("installed") in (True, None) or "at" not in g
                 else " (not scheduled on this Mac)"))
        for r in g["rows"]:
            print(f"  {'on ' if r['on'] else 'off'}  {r['name']}")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    sys.exit(main(sys.argv[1:]))
