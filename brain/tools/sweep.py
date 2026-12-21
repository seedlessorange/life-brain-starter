#!/usr/bin/env python3
"""The morning sweep: what has clearly gone out of date is cleared, and she
is asked about the rest.

Why (her words, 13 Dec 2026): "if it's been a while and it's clear that this
is no longer relevant, it should sort of clear it out and ask for updates."
The page had asked about late work every day since October (model.asks) and
not one of those asks was ever answered, so by December the brain still
planned a finished term: thirty late tasks, a jury three days gone, a season
ending with nothing asking what came next. Asking alone does not work for
her. So the clearly dead goes by default, with one question to bring it back.

    python3 brain/tools/sweep.py                 # sweep and ask
    python3 brain/tools/sweep.py --dry           # show what it would do
    python3 brain/tools/sweep.py --restore DATE  # undo the clearing of DATE

Plain code, no model. Four things, in this order:

  legs     config now.next lists places already booked, in order. On its
           date the first one becomes now.place and now.since.
  answers  an answer to one of the sweep's own questions that a tap did
           not already apply (a hand edit, an old page) is applied by
           questions.py, which knows what each answer
           does: "Bring them all back" restores what that sweep cleared;
           "Park it" / "Drop it" / "Still live" set the front's Status and
           Touched. A tap applies at once; this only catches the rest.
  clear    in every live front (batched ones too), an open task is let go,
           as "(dropped DATE)" with a note saying the brain did it, when
           its day passed 7+ days ago (an event, model.py's "expired") or
           its date passed 60+ days ago. Never a task on today's plan.
           One question lists them all: "All fine | Bring them all back".
  ask      the season (now.until) has ended: where is she, what is this
           stretch for. A Moving or Stalled front untouched for 45+ days:
           still live? At most three fronts a morning. Every question
           goes in through questions.add, the one door: three new a day,
           the rest wait there for a later morning.

Each question is remembered by a fingerprint in brain/.cache/sweep.json and
never asked twice. What was cleared is kept there too, line for line, so
"bring back" restores exactly what was there.
"""
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import model as M  # noqa: E402
import md as MD  # noqa: E402

WORKSTREAMS = os.path.join(BRAIN, "workstreams.md")
QUESTIONS = os.path.join(BRAIN, "questions.md")
CONFIG = os.path.join(BRAIN, "config.json")
CACHE = os.path.join(BRAIN, ".cache", "sweep.json")

EVENT_DAYS = 7      # an event this many days past its day is let go
EVENTS_WS = "Upcoming events"
PREP_VERBS = ("book", "buy", "rsvp", "reply", "pay", "send", "order",
              "confirm", "renew", "apply", "get", "plan", "pack", "ask")
EVENTS_DAYS = 1    # a task in EVENTS_WS is let go this many days past its date
LATE_DAYS = 60      # a dated task this many days past its date is let go
QUIET_DAYS = 45     # a front untouched this long gets "still live?"
QUIET_MAX = 3       # fronts asked about per morning
TASK = re.compile(r"^(\s*[-*]\s+)\[([ xX])\]\s+(.*)$")
BACK = "Bring them all back"
FINE = "All fine"


def _read(p):
    try:
        with open(p, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _write(p, s):
    with open(p, "w", encoding="utf-8") as f:
        f.write(s)


def _cache():
    try:
        d = json.loads(_read(CACHE) or "{}")
    except ValueError:
        d = {}
    d.setdefault("asked", {})
    d.setdefault("cleared", {})
    d.setdefault("kept", [])
    return d


def _save_cache(d):
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    _write(CACHE, json.dumps(d, indent=1, ensure_ascii=False) + "\n")


def _fp(*parts):
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:16]


def _day(d):
    return f"{d.day} {d:%b}"


def _key(raw):
    return MD.taskkey(MD.bare(raw))


# ── legs ────────────────────────────────────────────────────────────────────
def legs(cfg, today, dry):
    now = cfg.get("now") or {}
    nxt = now.get("next") or []
    moved = []
    while nxt and (M.parse_date(str(nxt[0].get("since") or "")) or
                   date.max) <= today:
        leg = nxt.pop(0)
        now["place"], now["since"] = leg.get("place"), leg.get("since")
        moved.append(f"{leg.get('place')} since {leg.get('since')}")
    if moved and not dry:
        now["next"] = nxt
        raw = json.loads(_read(CONFIG))
        raw["now"] = now
        _write(CONFIG, json.dumps(raw, indent=2, ensure_ascii=False) + "\n")
    return moved


# ── answers ─────────────────────────────────────────────────────────────────
def restore(cache, day, dry=False):
    """Put back what the sweep of `day` cleared, line for line. A line she
    has changed since is left alone."""
    entry = cache["cleared"].get(day)
    if not entry or entry.get("restored"):
        return 0
    lines = _read(WORKSTREAMS).split("\n")
    n = 0
    for item in entry["items"]:
        for i, line in enumerate(lines):
            if line == item["after"]:
                lines[i] = item["before"]
                if i + 1 < len(lines) and lines[i + 1].strip() == \
                        item["note"].strip():
                    del lines[i + 1]
                n += 1
                break
        # Brought back is her answer that it still matters: never again.
        if item.get("key") and item["key"] not in cache["kept"]:
            cache["kept"].append(item["key"])
    if not dry:
        _write(WORKSTREAMS, "\n".join(lines))
        entry["restored"] = date.today().isoformat()
    return n


def apply_answers(cache, today, dry):
    """An answer a tap did not already apply (a hand edit, an old page) is
    applied by questions.py, the one place that knows what an answer does,
    so the page and the sweep can never disagree or apply twice (17 Dec).
    It writes the sweep's record itself, so `cache` is read again after."""
    import questions as Q
    done = Q.apply_answered(today=today, dry=dry)
    if not dry:
        cache.clear()
        cache.update(_cache())
    return done


# ── clear ───────────────────────────────────────────────────────────────────
def _why_clear(t, ws=""):
    if t["done"] or t.get("dropped") or t.get("parked") or t.get("until"):
        return ""
    dd = t.get("due_days")
    if dd is None:
        return ""
    first = (t.get("text") or "").strip().split(" ")[0].strip(":,.").lower()
    if ws == EVENTS_WS and first not in PREP_VERBS \
            and (t.get("expired") or t.get("overdue")) and dd <= -EVENTS_DAYS:
        return f"its day was {-dd} day{'s' if dd != -1 else ''} ago"
    if t.get("expired") and dd <= -EVENT_DAYS:
        return f"its day was {-dd} days ago"
    if t.get("overdue") and dd <= -LATE_DAYS:
        return f"{-dd} days past its date"
    return ""


def clear(items, cache, today, dry):
    planned = M._plan_words(today)
    want = {}
    for w in items:
        if w["status"].lower() in ("done", "dropped", "parked"):
            continue
        for t in w["tasks"]:
            why = _why_clear(t, w["name"])
            if why and M.task_key(t) not in cache["kept"] and not any(len(M._plan_toks(t["text"]) & p) >= 3
                               for p in planned):
                want[M.task_key(t)] = (w["name"], t["text"], why)
    if not want:
        return []
    lines = _read(WORKSTREAMS).split("\n")
    out, items_log, seen = [], [], set()
    stamp = today.isoformat()
    for line in lines:
        m = TASK.match(line)
        k = _key(m.group(3)) if m and m.group(2) == " " else None
        if k in want and k not in seen:
            seen.add(k)
            ws, text, why = want[k]
            after = f"{m.group(1)}[x] {m.group(3)} (dropped {stamp})"
            note = (f"{' ' * len(m.group(1))}- Cleared by the brain on "
                    f"{_day(today)}: {why}.")
            out += [after, note]
            items_log.append({"key": k, "ws": ws, "text": text, "why": why,
                              "before": line, "after": after, "note": note})
            continue
        out.append(line)
    if items_log and not dry:
        _write(WORKSTREAMS, "\n".join(out))
        prev = cache["cleared"].get(stamp, {"items": []})
        prev["items"] += items_log
        cache["cleared"][stamp] = prev
    return items_log


# ── ask ─────────────────────────────────────────────────────────────────────
def questions(items, cfg, cache, cleared, today):
    qs = []
    if cleared:
        names = "; ".join(MD.plain(c["text"])[:70].rstrip() for c in cleared)
        text = (f"On {_day(today)} the brain let go of {len(cleared)} "
                f"thing{'s' if len(cleared) != 1 else ''} whose dates were "
                f"long past: {names}. (options: {FINE} | {BACK})")
        qs.append(("cleared", _fp("cleared", today.isoformat()), text,
                   {"day": today.isoformat()}))
    now = cfg.get("now") or {}
    until = M.parse_date(str(now.get("until") or ""))
    if until and until < today:
        text = (f"Your season “{now.get('phase') or 'this stretch'}” ended on "
                f"{_day(until)}. Where are you now, what is this stretch "
                "for, and until when?")
        qs.append(("season", _fp("season", str(now.get("phase")),
                                 until.isoformat()), text, {}))
    quiet = sorted((w for w in items
                    if w["status"].lower() in ("moving", "stalled")
                    and (w.get("days_untouched") or 0) >= QUIET_DAYS),
                   key=lambda w: -(w.get("days_untouched") or 0))
    n = sum(1 for q in cache["asked"].values()
            if q.get("kind") == "quiet" and q.get("on") == today.isoformat())
    for w in quiet:
        fp = _fp("quiet", w["name"], str(w.get("touched")))
        if fp in cache["asked"] or n >= QUIET_MAX:
            continue
        n += 1
        t = M.parse_date(str(w.get("touched") or ""))
        since = f"since {_day(t)}" if t else "in a long while"
        text = (f"{w['name']} hasn't moved {since}. Is it still live? "
                "(options: Still live | Park it | Drop it)")
        qs.append(("quiet", fp, text, {"ws": w["name"]}))
    return [q for q in qs if q[1] not in cache["asked"]]


def _door(kind, text, extra, items):
    """(kind, text, why) for questions.add, from one of the sweep's asks."""
    if kind == "cleared":
        return ("let_go", text, "Bringing them back puts those tasks on your "
                "list again.")
    if kind == "quiet":
        w = next((x for x in items if x["name"] == extra.get("ws")), None)
        n = sum(1 for t in (w or {}).get("tasks", [])
                if not t["done"] and not t.get("dropped"))
        why = (f"Parking it takes its {n} open task{'s' if n != 1 else ''} "
               "off your list." if n else
               "It has no open tasks; parking it takes it out of the plan.")
        return ("still_live", text, why)
    return ("free", text, "The plan sizes your days by where you are and "
            "what this stretch is for.")


def _target(kind, extra):
    if kind == "cleared":
        return {"day": extra.get("day"), "rank": "dated"}
    if kind == "quiet":
        return {"front": extra.get("ws")}
    return {"rank": "plan"}


def ask(new, cache, items, today):
    """Through the one door (questions.py): a kind, a reason, no repeat of
    an open question, three new ones a day. What does not fit today waits
    there and comes in on a later morning. The fingerprint is kept only
    for a question asked or waiting: one refused (even as a repeat of a
    different question) is not this one, so the sweep may ask it on a
    later morning (review, 17 Dec). The caller saves `cache`."""
    import questions as Q
    for kind, fp, text, extra in new:
        try:
            got = Q.add(*_door(kind, text, extra, items), by="sweep",
                        today=today, **_target(kind, extra))
            print(f"  {got['status']}: {text[:80]}")
        except ValueError as exc:
            print(f"  not asked ({exc}): {text[:80]}")
            continue
        if got.get("status") in ("asked", "waiting"):
            cache["asked"][fp] = dict(kind=kind, text=text,
                                      on=today.isoformat(), **extra)
    for g in Q.admit(today):
        print(f"  asked from the holding list: {g['text'][:80]}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--today", help="pretend today is YYYY-MM-DD (testing)")
    ap.add_argument("--restore", metavar="DATE",
                    help="put back what the sweep of DATE cleared")
    a = ap.parse_args()
    today = M.parse_date(a.today) if a.today else date.today()
    cache = _cache()

    if a.restore:
        n = restore(cache, a.restore, a.dry)
        if not a.dry:
            _save_cache(cache)
        print(f"sweep: brought back {n} from {a.restore}")
        return 0

    cfg = M.load_config()
    moved = legs(cfg, today, a.dry)
    applied = apply_answers(cache, today, a.dry)
    items = M.load(cfg=M.load_config() if not a.dry else cfg, today=today)
    cleared = clear(items, cache, today, a.dry)
    if cleared and not a.dry:
        items = M.load(today=today)
    new = questions(items, cfg, cache, cleared, today)

    for m in moved:
        print(f"moved: {m}")
    for d in applied:
        print(f"applied: {d}")
    for c in cleared:
        print(f"cleared: [{c['ws']}] {c['text'][:80]} ({c['why']})")
    for kind, fp, text, _ in new:
        print(f"ask [{kind}]: {text[:160]}")

    if not a.dry:
        ask(new, cache, items, today)
        _save_cache(cache)
    print(f"sweep: {len(moved)} moved, {len(applied)} applied, "
          f"{len(cleared)} cleared, {len(new)} asked"
          + (" (dry run)" if a.dry else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
