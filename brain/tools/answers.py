#!/usr/bin/env python3
"""Mechanical answers, so the phone rarely needs to spend anything.

    python3 brain/tools/answers.py "what's on tomorrow"

Most of what she asks a phone is a lookup, not a thought: what is on
tomorrow, who is owed a reply, what is overdue, where am I, what is on the
shopping list. Every one of those is already sitting in a markdown file, and
sending it to a model to be re-read is paying for a grep.

So the Telegram bridge tries this module FIRST and only falls through to
`ask:` when nothing here matches. Each route is a plain function over the
files; there is no model call anywhere in this file, and there must not be.

Adding a route: write the matcher into ROUTES with a phrase list and a
function returning text (or None to fall through). Keep the answers phone
shaped — short lines, no markdown furniture, no tables.
"""
import json
import os
import re
import sys
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
BRAIN = os.path.dirname(HERE)

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday",
        "Sunday"]


def _read(name):
    try:
        with open(os.path.join(BRAIN, name), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _model():
    import model
    return model


def _tasks_of(w):
    """Open task texts of a workstream, deadline suffixes kept."""
    out = []
    for t in w.get("tasks") or []:
        txt = t.get("text") if isinstance(t, dict) else str(t)
        done = t.get("done") if isinstance(t, dict) else False
        if txt and not done:
            out.append(txt)
    return out


def _workstreams():
    M = _model()
    return M.parse(_read("workstreams.md"))


def _clean(s):
    """Strip the markdown furniture a phone should never see."""
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"^\s*[-*]\s+\[([ xX])\]\s*", lambda m:
               "done: " if m.group(1).lower() == "x" else "- ", s)
    return s.strip()


# ---------------------------------------------------------------- routes

def r_tomorrow(_q):
    """Tomorrow, from the week sketch plus anything actually dated to it."""
    M = _model()
    tm = date.today() + timedelta(days=1)
    iso, label = tm.isoformat(), DAYS[tm.weekday()]
    lines = []

    body = _read("week-plan.md")
    block = re.search(rf"^##\s+.*{re.escape(iso)}.*$(.*?)(?=^##\s|\Z)",
                      body, re.M | re.S)
    if not block:
        block = re.search(rf"^##\s+{label}\b.*$(.*?)(?=^##\s|\Z)",
                          body, re.M | re.S)
    if block:
        for ln in block.group(1).strip().splitlines():
            if ln.strip():
                lines.append(_clean(ln))

    dated = []
    for w in _workstreams():
        for t in _tasks_of(w):
            d = M.parse_due(t, today=date.today())
            end = None
            if isinstance(d, dict):
                end = d.get("end") or d.get("date")
            elif d:
                end = d
            if end and str(end)[:10] == iso:
                dated.append(f"- {M._plain(t)}  ({w['name']})")
    if dated:
        lines.append("")
        lines.append("Dated to tomorrow:")
        lines += dated

    if not lines:
        return (f"Nothing written for {label} {tm.strftime('%d %b')} yet. "
                "Sunday's plan sketches the week; the morning run fills the "
                "day in.")
    return f"{label} {tm.strftime('%d %b')}\n\n" + "\n".join(lines)


def r_today(_q):
    from telegram_bridge import _plan_text
    return _plan_text()


def r_week(_q):
    body = _read("week-plan.md")
    if not body.strip():
        return None
    out = []
    for ln in body.splitlines():
        if ln.startswith("# ") or not ln.strip():
            continue
        out.append(_clean(ln) if not ln.startswith("## ")
                   else "\n" + ln[3:].strip())
    return "The week\n" + "\n".join(out[:40])


def r_overdue(_q):
    M = _model()
    today = date.today()
    late = []
    for w in _workstreams():
        due = (w["fields"].get("Due") or "").strip()
        if due:
            d = M.parse_date(due)
            if d and d < today:
                late.append(f"- {w['name']} — due {due}, "
                            f"{(today - d).days}d ago")
        for t in _tasks_of(w):
            d = M.parse_due(t, today=today)
            end = d.get("end") if isinstance(d, dict) else d
            if end and str(end)[:10] < today.isoformat():
                late.append(f"- {M._plain(t)}  ({w['name']})")
    if not late:
        return "Nothing is past its date. "
    return f"{len(late)} past their date\n\n" + "\n".join(late[:20])


def r_chase(_q):
    out = []
    for w in _workstreams():
        f = w["fields"]
        ball = (f.get("Ball") or "").strip()
        since = (f.get("Since") or "").strip()
        if ball.lower().startswith("them"):
            days = ""
            d = _model().parse_date(since)
            if d:
                days = f", {(date.today() - d).days}d"
            out.append(f"- {w['name']} — {ball}{days}")
    rows = []
    body = _read("waiting.md")
    for ln in body.splitlines():
        if ln.startswith("|") and "---" not in ln and "Waiting for" not in ln:
            cells = [c.strip() for c in ln.strip("|").split("|")]
            if len(cells) >= 3 and cells[0]:
                rows.append(f"- {cells[0]} — {cells[1]} (since {cells[2]})")
    parts = []
    if out:
        parts.append("Ball with them\n" + "\n".join(out))
    if rows:
        parts.append("Waiting on\n" + "\n".join(rows))
    return "\n\n".join(parts) if parts else "Nothing is sitting with anyone else."


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
           "Oct", "Nov", "Dec")
PEOPLE_CAP = 6


def _person_line(ln):
    """model.py's "- Name  (Circle, every fortnightly, last 2026-09-23, …)"
    as a line for a phone: the name and when they last spoke."""
    m = re.match(r"\s*-\s*(.+?)\s{2,}\((.*)\)\s*$", ln)
    if not m:
        return _clean(ln)
    name, rest = m.group(1).strip(), m.group(2)
    d = re.search(r"\blast (\d{4})-(\d{2})-(\d{2})\b", rest)
    if d:
        when = f"last {int(d.group(3))} {_MONTHS[int(d.group(2)) - 1]}"
        if d.group(1) != str(date.today().year):
            when += " " + d.group(1)
    else:
        when = "no last date"
    return f"- {name}, {when}"


def r_people(q=""):
    """Who is owed a reply, and who has gone quiet. Straight off model.py, so
    it costs a parse and nothing else. A question about replies gets the
    replies; each list stops at a phone's length and counts the rest."""
    import subprocess
    try:
        out = subprocess.run(
            [sys.executable, os.path.join(HERE, "model.py"), "--people"],
            capture_output=True, text=True, timeout=60).stdout
    except Exception:
        return None
    groups, section = [], None
    for ln in out.splitlines():
        if ln and not ln.startswith(" ") and ln.isupper():
            section = (ln, [])
            groups.append(section)
            continue
        if ln.strip().startswith("-") and section:
            section[1].append(_person_line(ln))
    groups = [g for g in groups if g[1]]
    if not groups:
        return "Nobody is overdue. "
    ql = (q or "").lower()
    want = None
    if re.search(r"\bowe\b|\brepl", ql):
        want = [g for g in groups if "REPLY" in g[0] or "PROMISE" in g[0]]
    elif "quiet" in ql:
        want = [g for g in groups if "QUIET" in g[0]]
    left = [g for g in groups if want and g not in want]
    keep = []
    for head, rows in (want or groups):
        keep.append("\n" + head.capitalize())
        keep += rows[:PEOPLE_CAP]
        if len(rows) > PEOPLE_CAP:
            keep.append(f"and {len(rows) - PEOPLE_CAP} more, on the People page")
    if left:
        keep.append("\nNot shown: " + ", ".join(
            f"{h.lower()} ({len(r)})" for h, r in left) + ". Send \"people\" for all.")
    return "\n".join(keep).strip()


def r_next(_q):
    body = _read("next.md")
    items = re.findall(r"^\s*\d+\.\s+(.+?)(?=^\s*\d+\.|\n---|\Z)",
                       body, re.M | re.S)
    if not items:
        return None
    out = []
    for i, it in enumerate(items[:5], 1):
        out.append(f"{i}. " + _clean(re.sub(r"\s+", " ", it)).strip())
    return "Worth your next hour\n\n" + "\n\n".join(out)


def r_where(_q):
    """Where she is, and what that makes of the day.

    The brain already changes its plan with the house — the weather place,
    the kitchen mode, the people near her — but all of that was only visible
    on the page. This is that answer, on the phone."""
    bits = []
    place = ""
    try:
        w = json.loads(_read(".weather.json") or "{}")
        place = w.get("place") or ""
        t = w.get("today") or {}
        if place:
            bits.append(f"You are set to {place}.")
        if t:
            bits.append(f"Today there: {t.get('low')}–{t.get('high')}°C, "
                        f"rain {t.get('rain')}%, sunset {t.get('sunset')}.")
        tm = w.get("tomorrow") or {}
        if tm:
            bits.append(f"Tomorrow: {tm.get('low')}–{tm.get('high')}°C, "
                        f"rain {tm.get('rain')}%.")
    except Exception:
        pass
    try:
        import cook
        p = cook.load_pantry()
        bits.append("Kitchen is on " +
                    ("dorm — two burners, no oven." if p.get("kitchen") == "dorm"
                     else "full kitchen."))
    except Exception:
        pass
    near = []
    if place:
        town = place.split(",")[0].strip().lower()
        for blk in re.split(r"^## ", _read("people.md"), flags=re.M)[1:]:
            name = blk.splitlines()[0].strip()
            m = re.search(r"^-\s+\*\*Where:\*\*\s*(.+)$", blk, re.M)
            if m and town and town[:5] in m.group(1).strip().lower():
                near.append(name)
    if near:
        bits.append("Near you: " + ", ".join(near[:8]) + ".")
    cap = ""
    try:
        cfg = json.loads(_read("config.json") or "{}")
        mins = ((cfg.get("capacity") or {}).get("daily_minutes"))
        if mins:
            cap = (f"A normal day here is about {mins // 60}h{mins % 60 or ''} "
                   "of real work.")
    except Exception:
        pass
    if cap:
        bits.append(cap)
    if not bits:
        return None
    bits.append("\nIf that is the wrong house, say “here: <place>” and I will "
                "move the weather and the plan with you.")
    return "\n".join(bits)


def r_habits(_q):
    body = _read("habits.md")
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    out = []
    for blk in re.split(r"^## ", body, flags=re.M)[1:]:
        name = blk.splitlines()[0].strip()
        tgt = re.search(r"^-\s+\*\*Target:\*\*\s*(\d+)", blk, re.M)
        log = re.search(r"^-\s+\*\*Log:\*\*\s*(.*)$", blk, re.M)
        if not tgt:
            continue
        dates = re.findall(r"\d{4}-\d{2}-\d{2}", log.group(1) if log else "")
        n = sum(1 for d in dates if d >= monday.isoformat())
        out.append(f"- {name}: {n}/{tgt.group(1)} this week")
    return "Habits\n\n" + "\n".join(out) if out else None


def r_shopping(_q):
    body = _read("cooking/shopping.md")
    items = [_clean(ln) for ln in body.splitlines()
             if re.match(r"^\s*[-*]\s+\[ \]", ln)]
    if not items:
        return "The shopping list is empty. Build one from a week's plan on "\
               "the Cook page."
    return f"Shopping — {len(items)} left\n\n" + "\n".join(items[:40])


def r_cooking(_q):
    body = _read("cooking/plan.md")
    today = date.today()
    monday = (today - timedelta(days=today.weekday())).isoformat()
    blk = re.search(rf"^##\s+Week of {monday}(.*?)(?=^##\s|\Z)",
                    body, re.M | re.S)
    if not blk or not blk.group(1).strip():
        return "No dinners planned this week. Plan my week on the Cook page "\
               "picks a set that shares its shopping."
    lines = [_clean(re.sub(r"\{id:[^}]*\}", "", ln))
             for ln in blk.group(1).strip().splitlines() if ln.strip()]
    return "Dinners this week\n\n" + "\n".join(lines)


def r_countdowns(_q):
    M = _model()
    out = []
    for ln in _read("countdowns.md").splitlines():
        m = re.match(r"^-\s+(.+?)\s+—\s+(.+)$", ln.strip())
        if not m:
            continue
        d = M.parse_date(m.group(2).strip())
        if d and d >= date.today():
            out.append(f"- {m.group(1)}: {(d - date.today()).days}d "
                       f"({d.strftime('%d %b')})")
    return "Counting down\n\n" + "\n".join(out) if out else None


def r_voice(q):
    """What she asked out loud, and what it answered: today, or yesterday."""
    import voice as VO
    back = 1 if re.search(r"yesterday|hier", q) else 0
    day = date.today() - timedelta(days=back)
    rows = VO.recent_turns(day)
    when = "yesterday" if back else "today"
    if not rows:
        return f"Nothing said out loud {when}."
    return (f"Out loud {when}\n\n" + "\n".join(
        f"{t} ({w}) you: {a}\n   it: {b}" for t, w, a, b in rows))


def r_school(_q):
    import school_brief as SB
    return SB.on_demand()


# ------------------------------------------------- named lookups (17 Dec)
#
# Nothing below calls a model, the network, the mail server or Calendar.app.
# The readers are tiny module-level functions so a test can swap them.

import unicodedata

NO_MONEY = re.compile(r"financ|money|bank|\btax|budget|salary|invoice", re.I)
PHONE = re.compile(r"\+?\d[\d\s().\-]{7,}\d")
EMAILADDR = re.compile(r"\S+@\S+")
URLS = re.compile(r"(?:https?://|www\.)\S+", re.I)
CURRENCY = re.compile(r"[€$£]|\b(?:eur|euros?|usd|gbp)\b", re.I)
# Every task or request verb (English and French, accents stripped). A message
# holding one is something to file, not something to look up.
TASKV = {"call", "text", "email", "message", "ask", "send", "remind", "buy",
         "book", "tell", "write", "pay", "see", "meet", "visit", "invite",
         "thank", "ping", "whatsapp", "dm", "chase", "follow", "please",
         "give", "show", "make", "add", "fix", "reply", "respond", "forward",
         "share", "print", "sign", "submit", "renew", "cancel", "confirm",
         "bring", "pick", "arrange", "organise", "organize", "prepare",
         "finish", "finalize", "finalise", "draft", "check", "buy", "get",
         "appeler", "appelle", "envoyer", "envoie", "rappeler", "rappelle",
         "acheter", "reserver", "demander", "demande", "dire", "dis",
         "ecrire", "ecris", "relancer", "relance", "repondre", "reponds",
         "payer", "voir", "inviter", "remercier", "prevenir", "organiser",
         "planifier", "fixer", "ajouter", "ajoute", "noter", "preparer",
         "finir", "finaliser", "donner", "donne", "montre", "faire", "fais",
         "prendre", "prends", "verifier", "verifie", "annuler", "confirmer",
         "partager", "imprimer", "signer", "renouveler", "rappelle"}
STRICT_EXTRA = {"status", "update", "news", "statut"}
ALIAS_STOP = {"decide", "upcoming events", "personal", "urgent", "help",
              "school", "class lead", "respond", "tasks", "call", "family",
              "health", "next", "today", "week"}
# An ordinary word is never a name on its own: months, weekdays, seasons and
# a few common words that double as first names.
COMMON_WORDS = {
    "january", "february", "march", "april", "may", "june", "july", "august",
    "september", "october", "november", "december", "jan", "feb", "mar",
    "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "sunday", "spring", "summer", "autumn", "fall", "winter", "house",
    "home", "cleaners", "cleaner", "mark", "max", "will", "rose", "grace",
    "hope", "joy", "bill", "dawn", "faith", "grant", "art", "page", "pat",
    "rob", "sue", "van", "don", "ray", "bob", "jack", "kit", "guy", "mat",
    "dad", "mum", "mom", "maman", "papa", "work", "school", "class", "plan",
    "list", "task", "tasks", "bank", "tax", "car", "kitchen", "garden"}
KIN = {"dad", "mum", "mom", "maman", "papa"}
# Route phrases a name outranks ("where is <project>" is not "where am I").
WEAK = {"where", "here", "next", "plan", "today", "week", "late", "people",
        "what now", "what should i do"}


def _norm(s):
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def _has(text, alias):
    return bool(alias) and re.search(
        rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", text) is not None


def _day(d):
    return f"{d.day} {d:%b}"


def _people():
    return _model().load_people()


def _cfg():
    try:
        return json.loads(_read("config.json") or "{}")
    except ValueError:
        return {}


def _mail_on():
    """email.read.on, the way email_read.reading_on() reads it."""
    return bool((((_cfg().get("email") or {}).get("read")) or {}).get("on"))


def _mail_state():
    try:
        with open(os.path.join(BRAIN, ".email-read.json"),
                  encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _cal_entries():
    """The calendar cache as it is on disk: [{at, days, events, err, mins}].
    Never asks Calendar.app and never refreshes anything. Empty while the
    calendar is switched off, as calendar_read.enabled() does."""
    if not _cfg().get("calendar"):
        return []
    try:
        with open(os.path.join(BRAIN, ".calendar-cache.json"),
                  encoding="utf-8") as f:
            ents = (json.load(f).get("entries") or {})
    except (OSError, ValueError):
        return []
    out = []
    for k, v in ents.items():
        try:
            out.append({"at": float(v.get("at") or 0), "days": int(k),
                        "events": [tuple(x[:2]) for x in v.get("events") or []],
                        "err": v.get("err") or "", "mins": v.get("mins") or {}})
        except (TypeError, ValueError):
            continue
    return out


def _bare(q):
    b = q
    for _ in range(3):
        b = FILLER.sub("", b).strip()
    return _norm(b)


PH = "zzname"
_TAIL = (r"(?: going| doing| coming along| these days| lately| now"
         r"| right now| at the moment| today)?")
FORMS_BOTH = [
    rf"^how (?:is|s|are) {PH}{_TAIL}$", rf"^how s it going with {PH}$",
    rf"^what about {PH}$", rf"^what (?:is|s) up with {PH}$",
    rf"^tell me about {PH}$", rf"^comment (?:va|vont) {PH}$", rf"^{PH}$",
]
FORMS_PRJ = [
    rf"^(?:status|update|news) (?:of|on|for) {PH}$",
    rf"^what (?:is|s) the (?:status|latest) (?:of|on|with) {PH}$",
    rf"^where (?:is|are) we (?:on|with|at with) {PH}$",
    rf"^where do we stand (?:on|with) {PH}$", rf"^where (?:is|s) {PH}$",
    rf"^ou en est (?:on avec )?{PH}$", rf"^{PH} (?:status|update|news)$",
]
FORMS_PER = [
    rf"^who (?:is|s) {PH}$", rf"^qui est {PH}$", rf"^c est qui {PH}$",
    rf"^when did i last (?:talk to|speak to|talk with|speak with|see|"
    rf"message|text|hear from|chat with|write to) {PH}$",
    rf"^when (?:is|s) {PH} s birthday$",
    rf"^when (?:is|s) the birthday of {PH}$",
    rf"^do i owe {PH}(?: a (?:reply|message|answer))?$",
    rf"^does {PH} owe me(?: a (?:reply|message|answer))?$",
    rf"^quand ai je (?:parle|vu|ecrit) (?:a|avec) {PH}$",
]


def _fires(q, strict, alias_norms, kind="prj"):
    """Does a name in the message earn a free answer? Lean towards no: a
    message that is not answered is filed or sent on, and a false lookup
    loses a note.
    Strict (the message does not read as a question): only the bare name, or
    the name plus status, update, news.
    Loose: no task or request verb anywhere, and the message must take one
    of the positive lookup forms ("how is <name>", "what about <name>",
    "when did I last talk to <name>", a bare "<name>?")."""
    qn = _norm(q)
    if strict:
        rest = _bare(q)
        for a in alias_norms:
            rest = re.sub(rf"(?<![a-z0-9]){re.escape(a)}(?![a-z0-9])", " ",
                          rest)
        words = [w for w in rest.split() if w != "s"]
        return len(words) == 0 or (len(words) == 1 and words[0] in STRICT_EXTRA)
    if set(qn.split()) & TASKV:
        # "when did i last see <name>" holds "see": judged by its own form
        # below, everything else with a request verb is a task
        if not re.match(r"^(?:when did i last|quand ai je|do i owe|"
                        r"does .{1,40} owe me)\b", qn):
            return False
    t = qn
    for a in sorted(alias_norms, key=len, reverse=True):
        t = re.sub(rf"(?<![a-z0-9]){re.escape(a)}(?![a-z0-9])", PH, t)
    forms = FORMS_BOTH + (FORMS_PRJ if kind == "prj" else FORMS_PER)
    return any(re.match(f, t) for f in forms)


# --- projects

def _aliases_of(name):
    n = re.sub(r"^urgent:\s*", "", name or "", flags=re.I)
    n = re.sub(r"\([^)]*\)", " ", n)
    out = {_norm(n)}
    parts = [x.strip() for x in re.split(r"\s[—–-]\s|:\s", n) if x.strip()]
    if len(parts) > 1:
        for i, x in enumerate(parts):
            # a tail only counts when it is a proper name, not "being there"
            if i == 0 or x[:1].isupper() or any(c.isdigit() for c in x):
                out.add(_norm(x))
    return {a for a in out if len(a) >= 3 and a not in ALIAS_STOP
            and a not in COMMON_WORDS}


def _strict_aliases_of(name):
    """What a bare message may be: the whole name, or the part before the
    dash or colon. A tail ("Lisbon") alone is too loose to take for a lookup."""
    n = re.sub(r"^urgent:\s*", "", name or "", flags=re.I)
    n = re.sub(r"\([^)]*\)", " ", n)
    head = re.split(r"\s[—–-]\s|:\s", n)[0]
    return {a for a in (_norm(n), _norm(head))
            if len(a) >= 3 and a not in ALIAS_STOP and a not in COMMON_WORDS}


def _live_ws():
    out = []
    for w in _workstreams():
        st = (w["fields"].get("status") or "").strip().lower()
        if st == "dropped":
            continue
        if NO_MONEY.search(w["name"]) or NO_MONEY.search(
                w["fields"].get("area") or ""):
            continue
        out.append(w)
    return out


def _match_named(q, items, aliaser):
    """[(item, alias)] for the items the message names, longest alias only."""
    qn = _norm(q)
    hits = []
    for it in items:
        best = ""
        for a in aliaser(it):
            if _has(qn, a) and len(a) > len(best):
                best = a
        if best:
            hits.append((it, best))
    if not hits:
        return []
    top = max(len(a) for _, a in hits)
    return [(it, a) for it, a in hits if len(a) == top]


def _project_hits(q, strict):
    hits = _match_named(q, _live_ws(), lambda w: _aliases_of(w["name"]))
    if strict:
        hits = [(w, a) for w, a in hits if a in _strict_aliases_of(w["name"])]
    if hits and _fires(q, strict, {a for _, a in hits}, "prj"):
        return hits
    return []


def _ball_line(f):
    ball = (f.get("ball") or "").strip()
    if not ball:
        return ""
    who = "you" if ball.lower().startswith(("me", "you")) else ball
    since = _model().parse_date((f.get("since") or "").strip())
    tail = ""
    if since:
        tail = f", {(date.today() - since).days} days (since {_day(since)})"
    return f"Ball: {who}{tail}"


def _project_card(w, short=False):
    M = _model()
    f, today = w["fields"], date.today()
    status = (f.get("status") or "?").strip()
    if short:
        nxt = _clean(M._plain(f.get("next") or ""))[:80]
        ball = _ball_line(f).replace("Ball: ", "ball ")
        return f"- {w['name']}: {status}" + (f", {ball}" if ball else "") + \
            (f". Next: {nxt}" if nxt else "")
    lines = [f"{w['name']}", f"Status: {status}"]
    b = _ball_line(f)
    if b:
        lines.append(b)
    due = (f.get("due") or "").strip()
    if due:
        d = M.parse_date(due)
        lines.append(f"Due: {_day(d)} ({(d - today).days} days)" if d
                     else f"Due: {_clean(due)[:60]}")
    nxt = _clean(M._plain(f.get("next") or ""))
    if nxt:
        lines.append("Next: " + nxt[:160])
    t = M.parse_date((f.get("touched") or "").strip())
    if t:
        lines.append(f"Last touched: {_day(t)} ({(today - t).days} days ago)")
    rows = []
    for i, t_ in enumerate(w.get("tasks") or []):
        if t_.get("done") or t_.get("dropped"):
            continue
        raw = t_.get("due_raw") or t_.get("by_raw") or ""
        d = M.parse_due(raw, today=today) if raw else None
        end = d.get("end") if isinstance(d, dict) else d
        rows.append((end is None, str(end or ""), i, t_["text"], end))
    rows.sort(key=lambda r: r[:3])
    for _u, _k, _i, txt, end in rows[:3]:
        lines.append("- " + _clean(txt)[:110] +
                     (f" (by {_day(end)})" if end else ""))
    return "\n".join(lines)


def r_project(q, strict=False):
    hits = _project_hits(q, strict)
    if not hits:
        return None
    if len(hits) == 1:
        return _project_card(hits[0][0])
    return "\n".join(_project_card(w, short=True) for w, _ in hits[:4])


def r_projects(_q):
    """The live workstreams, one line each, by area."""
    M = _model()
    groups = {}
    for w in _live_ws():
        st = (w["fields"].get("status") or "").strip().lower()
        if st not in M.LIVE:
            continue
        groups.setdefault((w["fields"].get("area") or "Other").strip(),
                          []).append(w)
    if not groups:
        return None
    total = sum(len(v) for v in groups.values())
    out, shown = [], 0
    for area, ws in groups.items():
        # 14 lines of content at most, so "and N more" is the 15th
        if len(out) + 2 > 14:
            break
        out.append(area)
        for w in ws:
            if len(out) >= 14:
                break
            st = (w["fields"].get("status") or "?").strip()
            out.append(f"- {w['name'][:48]}: {st}")
            shown += 1
    if total > shown:
        out.append(f"and {total - shown} more on the page")
    return "\n".join(out)


# --- people

def _person_aliases(p):
    full = _norm(p["name"])
    out = {full}
    first = full.split(" ")[0] if full else ""
    if len(first) >= 3:
        out.add(first)
    # an ordinary word is never a name by itself; the full name still works
    out = {a for a in out if a not in COMMON_WORDS}
    # A parent is filed under the word she calls them, and asked about by
    # it. Safe to match: a bare word never answers under strict, and loose
    # only answers a lookup form ("when did I last talk to …").
    for a in (full, _norm(p.get("how") or "")):
        if a in KIN:
            out.add(a)
    return out


def _scrub(s):
    s = URLS.sub("", EMAILADDR.sub("", PHONE.sub("", s or "")))
    return s.strip(" ,;")


def _person_card(p, short=False):
    M = _model()
    today = date.today()
    name = _scrub(p["name"])
    last = M.parse_date(p.get("last") or "")
    role = " at ".join(x for x in (_scrub(p.get("role")),
                                   _scrub(p.get("company"))) if x)
    if NO_MONEY.search(role) or CURRENCY.search(role):
        role = ""
    if short:
        bits = [f"last spoke {_day(last)}" if last else "no contact date"]
        if p.get("owed"):
            bits.append("you owe a reply")
        return f"- {name}" + (f" ({role})" if role else "") + \
            ": " + ", ".join(bits)
    lines = [name + (f" ({role})" if role else "")]
    if last:
        n = (today - last).days
        ago = "today" if n == 0 else "yesterday" if n == 1 else f"{n} days ago"
    lines.append(f"Last spoke: {_day(last)} ({ago})"
                 if last else "Last spoke: no date kept")
    if p.get("owed"):
        sf = M.parse_date((p["fields"].get("since") or "").strip())
        lines.append("You owe them a reply" +
                     (f", since {_day(sf)}" if sf else
                      (f" (last contact {_day(last)})" if last else "")))
    elif p.get("ball") == "them":
        lines.append("They owe you a reply")
    for pr in (p.get("open_promises") or [])[:2]:
        lines.append("You promised: " + _scrub(pr["text"])[:90])
    if p.get("birthday") and p.get("bday_in") is not None:
        mo, dy = (int(x) for x in p["birthday"].split("-"))
        lines.append(f"Birthday: {dy} {date(2000, mo, 1):%b} "
                     f"(in {p['bday_in']} days)")
    if p.get("reach"):
        lines.append("Reach: " + _scrub(p["reach"])[:60])
    if p.get("held"):
        lines.append("On hold: you are together right now")
    return "\n".join(x for x in lines if x)


def _person_hits(q, strict):
    hits = _match_named(q, _people(), _person_aliases)
    if strict:
        # a one-word message is too thin to take for a lookup
        hits = [(p, a) for p, a in hits
                if a == _norm(p["name"]) and " " in a]
    if hits and _fires(q, strict, {a for _, a in hits}, "per"):
        return hits
    return []


def r_person(q, strict=False):
    hits = _person_hits(q, strict)
    if not hits:
        return None
    if len(hits) == 1:
        return _person_card(hits[0][0])
    return "\n".join(_person_card(p, short=True) for p, _ in hits[:5])


# --- calendar, from the cache only

DAYWORD = (r"today|tomorrow|(?:next |this |on )?(?:monday|tuesday|wednesday|"
           r"thursday|friday|saturday|sunday)|\d{4}-\d{2}-\d{2}|"
           r"\d{1,2}(?:st|nd|rd|th)? (?:jan|feb|mar|apr|may|jun|jul|aug|sep|"
           r"oct|nov|dec)[a-z]*|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|"
           r"nov|dec)[a-z]* \d{1,2}(?:st|nd|rd|th)?")
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep",
          "oct", "nov", "dec"]


def _parse_day(text):
    t = text.lower()
    today = date.today()
    if re.search(r"\btoday\b", t):
        return today
    if re.search(r"\btomorrow\b", t):
        return today + timedelta(days=1)
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = (re.search(r"\b(\d{1,2})(?:st|nd|rd|th)? (jan|feb|mar|apr|may|jun|"
                   r"jul|aug|sep|oct|nov|dec)", t)
         or re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
                      r"[a-z]* (\d{1,2})", t))
    if m:
        a, b = m.group(1), m.group(2)
        day, mon = (int(a), b) if a.isdigit() else (int(b), a)
        try:
            d = date(today.year, MONTHS.index(mon[:3]) + 1, day)
        except ValueError:
            return None
        return d if d >= today - timedelta(days=30) else \
            d.replace(year=today.year + 1)
    for i, name in enumerate(DAYS):
        if re.search(rf"\b{name.lower()}\b", t):
            ahead = (i - today.weekday()) % 7
            if re.search(r"\bnext\b", t) and ahead == 0:
                ahead = 7
            return today + timedelta(days=ahead)
    return None


def _parse_time(text):
    m = (re.search(r"\b(\d{1,2})[:h](\d{2})\b", text)
         or re.search(r"\b(\d{1,2}) ?(am|pm)\b", text)
         or re.search(r"\bat (\d{1,2})\b", text))
    if not m:
        return None
    h = int(m.group(1))
    g2 = m.group(2) if m.lastindex and m.lastindex > 1 else None
    mins = 0
    if g2 in ("am", "pm"):
        h = h % 12 + (12 if g2 == "pm" else 0)
    elif m.re.pattern.startswith(r"\bat") and 1 <= h <= 7:
        h += 12                          # "at 3" means 3 pm
    elif g2:
        mins = int(g2)
    if h > 23 or mins > 59:
        return None
    return h * 60 + mins


QFORM = re.compile(r"^(?:(?:am i|are we) (free|busy)|(?:what'?s|what is|whats)"
                   r" on|anything on|do i have anything(?: on)?)\b")
_FILL = re.compile(r"\b(?:on|at|for|in|the|this|next|morning|afternoon|"
                   r"evening|tonight)\b")
_LOOSE_FILL = {"what", "s", "is", "on", "am", "i", "are", "we", "free", "busy",
               "anything", "do", "have", "schedule", "agenda", "calendar",
               "my", "the", "for", "at", "in", "this", "next", "morning",
               "afternoon", "evening", "tonight", "pm", "a", "to", "whats",
               "or", "of", "day"}
_CLOCK = re.compile(r"\b\d{1,2}(?:[:h]\d{2})?\s?(?:am|pm)?\b")


def _cal_match(q, strict=False):
    """None, or {"kind": free|on|when, ...} when the message is a calendar
    question. Strict (not a question): only "am i free", "what's on",
    "anything on", "do i have anything", with nothing left after the day and
    the time. Loose: also "free <day>", schedule, agenda, calendar and
    "when is <word>", never with a task or request verb in the message."""
    t = " ".join(q.split())
    if set(_norm(t).split()) & TASKV:
        return None
    qf = QFORM.match(t)
    if strict:
        if not qf:
            return None
        d = _parse_day(t)
        rest = t[qf.end():]
        rest = re.sub(DAYWORD, " ", rest)
        rest = _CLOCK.sub(" ", _FILL.sub(" ", rest))
        if not d or rest.strip(" ?.,!"):
            return None
        if qf.group(1):
            return {"kind": "free", "day": d, "time": _parse_time(t)}
        return {"kind": "on", "day": d,
                "plain": bool(re.search(r"\b(today|tomorrow)\b", t))}
    left = _CLOCK.sub(" ", re.sub(DAYWORD, " ", t))
    left = [w for w in _norm(left).split() if w not in _LOOSE_FILL]
    if not qf and left and re.search(r"\b(am i|are we) (free|busy)\b|^free\b|"
                                     r"\b(what'?s on|what is on|whats on|"
                                     r"anything on|do i have anything|agenda|"
                                     r"schedule|calendar)\b", t):
        if len(left) > 1:
            return None
    elif qf and len(left) > 1:
        return None
    if re.search(r"\b(am i|are we) (free|busy)\b|^free\b", t):
        d = _parse_day(t)
        if d:
            return {"kind": "free", "day": d, "time": _parse_time(t)}
    if re.search(r"\b(what'?s on|what is on|whats on|anything on|"
                 r"do i have anything|agenda|schedule|calendar)\b", t):
        d = _parse_day(t)
        if d:
            return {"kind": "on", "day": d,
                    "plain": bool(re.search(r"\b(today|tomorrow)\b", t))}
    m = re.match(r"^when(?:'s| is| are| does| do)?\s+(?:the |my |our |a )?"
                 r"(?:next )?(.+)$", t)
    if m and not re.match(rf"^(?:{DAYWORD})$", m.group(1)):
        word = m.group(1).strip(" ?.!")
        if len(word) >= 3 and len(word.split()) <= 2 and \
                not re.search(r"\b(did|last|i|we)\b", word):
            return {"kind": "when", "word": word}
    return None


def _age(at):
    d = datetime.fromtimestamp(at)
    if d.date() == date.today():
        return f"calendar as of {d:%H:%M}"
    return f"calendar as of {d:%a} {_day(d.date())} {d:%H:%M}"


def _good_entries():
    return [e for e in _cal_entries() if not e["err"] and e["at"]]


def _window(e):
    s = datetime.fromtimestamp(e["at"]).date()
    return s, s + timedelta(days=e["days"])


def _events_on(day):
    """(entry, [(when, title, minutes)]) from the freshest good read that
    covers the day, or (None, []). A read that found no event anywhere in
    its window is passed over: calendar_read.events() treats an empty hit
    as "usually a cached failure, not a free day", and so does this."""
    best = None
    for e in _good_entries():
        if not e["events"]:
            continue
        s, end = _window(e)
        if s <= day < end and (best is None or e["at"] > best["at"]):
            best = e
    if not best:
        return None, []
    out = []
    for w, t in best["events"]:
        if w[:10] == day.isoformat():
            mm = best["mins"].get(w + "\t" + t)
            out.append((w, t, int(mm) if str(mm or "").isdigit() else None))
    return best, sorted(out)


def _no_cover(day):
    ents = _good_entries()
    if not ents:
        return "I have no saved calendar yet, so I cannot say what is on."
    full = [e for e in ents if e["events"]]
    if not full or any(_window(e)[0] <= day < _window(e)[1] for e in ents):
        # Only empty reads reach this day. Calendar.app answers a busy
        # moment with nothing rather than an error, so empty is no proof.
        # The age named is the empty read's that covers the day, not the
        # newest read's, which may have events and cover other days.
        empty = [e for e in ents if not e["events"]]
        cover = [e for e in empty if _window(e)[0] <= day < _window(e)[1]]
        last = max(cover or empty or ents, key=lambda e: e["at"])
        return (f"The last calendar read ({_age(last['at'])[15:]}) came back "
                "with no events at all, which usually means the read failed. "
                f"I will not guess that {DAYS[day.weekday()]} {_day(day)} "
                "is free.")
    ents = full
    lo = min(_window(e)[0] for e in ents)
    hi = max(_window(e)[1] for e in ents) - timedelta(days=1)
    return (f"The saved calendar does not cover {DAYS[day.weekday()]} "
            f"{_day(day)}. It runs from {_day(lo)} to {_day(hi)}. "
            "I will not guess that the day is empty.")


def _ev_line(w, t):
    hm = w[11:16]
    return f"{'all day' if hm == '00:00' else hm}  {t}"


def r_calendar(q, strict=False):
    c = _cal_match(q, strict)
    if not c:
        return None
    if c["kind"] == "when":
        return _cal_when(c["word"])
    day = c["day"]
    ent, evs = _events_on(day)
    head = f"{DAYS[day.weekday()]} {_day(day)}"
    if not ent:
        return _no_cover(day)
    age = _age(ent["at"])
    if c["kind"] == "free" and c.get("time") is not None:
        at = c["time"]
        busy = []
        for w, t, mins in evs:
            if w[11:16] == "00:00":
                continue
            s = int(w[11:13]) * 60 + int(w[14:16])
            if s <= at < s + (mins or 60):
                busy.append(f"{w[11:16]}  {t}")
        hh = f"{at // 60:02d}:{at % 60:02d}"
        if busy:
            return f"Not free at {hh} on {head}.\n" + "\n".join(busy) + \
                f"\n({age})"
        return (f"Free at {hh} on {head}: nothing on the calendar overlaps."
                f"\n({age})")
    if not evs:
        return f"{head}: nothing on the calendar.\n({age})"
    shown = [_ev_line(w, t) for w, t, _m in evs[:10]]
    more = len(evs) - len(shown)
    return (f"{head}\n" + "\n".join(shown) +
            (f"\nand {more} more" if more > 0 else "") + f"\n({age})")


def _cal_when(word):
    ents = _good_entries()
    if not ents:
        return "I have no saved calendar yet, so I cannot search it."
    today = date.today()
    horizon = today + timedelta(days=60)
    seen = set()
    for e in ents:
        seen.update(e["events"])
    toks = _norm(word).split()
    hits = sorted((w, t) for (w, t) in seen
                  if today.isoformat() <= w[:10] <= horizon.isoformat()
                  and all(x in _norm(t).split() for x in toks))
    fresh = max(e["at"] for e in ents)
    hi = max(_window(e)[1] for e in ents) - timedelta(days=1)
    reach = min(hi, horizon)
    if not hits:
        return None
    out = []
    for w, t in hits[:6]:
        d = date.fromisoformat(w[:10])
        out.append(f"{DAYS[d.weekday()][:3]} {_day(d)} {_ev_line(w, t)}")
    return "\n".join(out) + f"\n({_age(fresh)}, through {_day(reach)})"


# --- mail: one file, never a mail check

MAILQ = re.compile(
    r"^(?:who (?:has |have )?(?:emailed|mailed|written)(?: to)?(?: me)?"
    r"(?: lately| recently| today| this week)?"
    r"|who (?:is|'s|s) waiting on (?:a |my )?(?:reply|answer|response)"
    r"(?: from me)? by (?:email|mail)"
    r"|who (?:is|'s|s) waiting on me by (?:email|mail)"
    r"|do i have (?:any )?(?:new )?(?:mail|emails)"
    r"|(?:any|new) (?:new )?(?:mail|emails)|(?:my )?(?:mail|emails?|inbox))$")
MAILBARE = re.compile(r"^(?:who (?:has )?emailed(?: me)?|mail|emails?|my mail|"
                      r"inbox|any mail|new mail|who is waiting on (?:a )?reply"
                      r"(?: by (?:email|mail))?|who is waiting on me by "
                      r"(?:email|mail))$")


def _mail_match(q, strict):
    q2 = " ".join(q.split())
    if strict:
        return bool(MAILBARE.match(_bare(q)) or MAILBARE.match(q2))
    return bool(MAILQ.match(q2))


def r_mail(_q):
    if not _mail_on():
        return ("Mail reading is switched off, so I cannot say who "
                "emailed.")
    st = _mail_state()
    if not st:
        return "The mail check has not run yet, so I cannot say who emailed."
    raw = str(st.get("checked") or "")
    try:
        d = datetime.fromisoformat(raw)
        when = (f"{d:%H:%M} today" if d.date() == date.today()
                else f"{d:%a} {_day(d.date())} {d:%H:%M}")
    except ValueError:
        when = "an unknown time"
    if st.get("problems"):
        return (f"The last mail check ({when}) had a problem, so I cannot "
                "say who is waiting on you.")
    if st.get("scanned") == 0:
        return (f"The last mail check ({when}) read no mail, so I cannot "
                "say who is waiting on you.")
    names = [str(n) for n in (st.get("owed") or [])]
    days = st.get("days")
    span = f", looking back {days} days" if days else ""
    if not names:
        return (f"Nobody is waiting on an email reply from you.\n"
                f"(last mail check {when}{span})")
    return ("Waiting on your reply by email\n" +
            "\n".join("- " + n for n in names[:12]) +
            f"\n(last mail check {when}{span})")


SOURCES = {
    "r_voice": "your voice log",
    "r_tomorrow": "the week plan",
    "r_today": "today's plan",
    "r_week": "the week plan",
    "r_overdue": "the workstreams file",
    "r_chase": "the workstreams and waiting files",
    "r_people": "the people file",
    "r_next": "the next-hour list",
    "r_where": "your place settings and weather",
    "r_habits": "the habits file",
    "r_shopping": "the shopping list",
    "r_cooking": "the dinner plan",
    "r_countdowns": "the countdowns file",
    "r_school": "the school files",
    "r_projects": "the workstreams file",
    "r_project": "the workstreams file",
    "r_person": "the people file",
    "r_calendar": "your calendar, as cached",
    "r_mail": "the last mail check",
}


ROUTES = [
    (("what did you tell me", "what did you say", "what did i ask",
      "what did i ask you", "voice log", "tu m'as dit", "qu'est-ce que tu m'as dit",
      "je t'ai demandé"), r_voice),
    (("tomorrow", "demain", "what's on tomorrow", "whats on tomorrow"),
     r_tomorrow),
    (("today", "plan", "aujourd'hui"), r_today),
    (("week", "this week", "the week", "week ahead", "week plan"), r_week),
    (("overdue", "late", "past due", "what's late", "whats late", "en retard"),
     r_overdue),
    (("chase", "chasing", "waiting on", "waiting for", "who owes me",
      "ball with them"), r_chase),
    (("who do i owe", "owe a reply", "people", "who is quiet", "gone quiet",
      "who should i message", "replies"), r_people),
    (("next", "next hour", "what should i do", "what now"), r_next),
    (("where am i", "where", "which house", "the day's shape", "here"),
     r_where),
    (("habits", "streak", "streaks"), r_habits),
    (("shopping", "shopping list", "courses", "groceries"), r_shopping),
    (("dinners", "dinner", "meal plan", "what's for dinner",
      "whats for dinner", "cooking"), r_cooking),
    (("countdown", "countdowns", "days until", "how long until"),
     r_countdowns),
    (("projects", "workstreams", "my projects", "live projects"), r_projects),
    (("school", "classes", "class", "assignments", "what's due", "whats due",
      "readings", "reading", "speaker", "speakers", "guest speaker"),
     r_school),
]


FILLER = re.compile(r"^(?:what(?:'s| is|s)?|whats|show me|show|tell me|give me"
                    r"|list|the|my|me|on|for|is|are|do i have|any)\b\s*")


def answer(query, strict=False):
    """A string in, a phone-shaped string out, or None when this module
    cannot help and the question deserves a model.

    `strict` is what keeps "call the plumber tomorrow" a task rather than a
    lookup: it demands the message be essentially the phrase itself, so only
    a bare "tomorrow" reaches the route. The bridge uses strict for anything
    that does not already read as a question."""
    q = " ".join((query or "").lower().split()).strip(" ?.!")
    if not q:
        return None
    try:
        picks = _pick(q, strict)
        outs = []
        for f, thunk in picks:
            r = thunk()
            if r:
                r = _finish(r, f.__name__ in _NAMED)
            if r:
                outs.append(r)
    except Exception:                                   # noqa: BLE001
        return None          # a broken lookup is filed, not shown
    return "\n\n".join(outs) if outs else None


# Words that carry no subject of their own. A question made of these and a
# route word IS the route ("what do I still have to do today?"); one that
# names two other things is about those things.
_PLAIN = set("""
a about all am an and any anything are at be can coming could did do does
done due else everything finish for from get going got had has have how i in
is it left like look looking me must my need of on or please should so still
stuff tasks tell that the there things this to up us want was we what when
which who will with would you your
""".split())


def _about_else(q):
    """True when a loose question names two or more things that are neither
    plain words nor route words, so a single route word in it is incidental."""
    routed = {p for phrases, _ in ROUTES for p in phrases if " " not in p}
    left = 0
    for w in re.findall(r"[a-zà-ÿ0-9']+", q):
        w = w.split("'")[0]
        if len(w) < 2 or w in _PLAIN or w in routed or w + "s" in routed \
                or w.rstrip("s") in routed:
            continue
        left += 1
    return left > 1


def _route_pick(q, strict):
    """(function, matched phrase) of the fixed route that wins, or (None, "")."""
    bare = q
    for _ in range(3):
        bare = FILLER.sub("", bare).strip()
    best, best_len, best_p = None, 0, ""
    for phrases, fn in ROUTES:
        for p in phrases:
            # a whole-phrase match, so "next" does not swallow "what's on
            # tomorrow" and "week" does not swallow "weekend"
            if not re.search(rf"(?<![a-z]){re.escape(p)}(?![a-z])", q):
                continue
            if strict:
                # the message must BE the question, not merely contain it
                rest = re.sub(rf"(?<![a-z]){re.escape(p)}(?![a-z])", "",
                              bare).strip(" ?.!,")
                if len(rest.split()) > 1:
                    continue
            elif p in ("where", "here"):
                # Inside a longer question these are ordinary words: "where
                # is the lease?" is not "where am I".
                rest = re.sub(rf"(?<![a-z]){re.escape(p)}(?![a-z])", "",
                              bare).strip(" ?.!,")
                if len(rest.split()) > 1:
                    continue
            elif " " not in p and _about_else(q):
                # One route word inside a question about something else:
                # "what changed in the repo today?" is not "today".
                continue
            if len(p) > best_len:
                best, best_len, best_p = fn, len(p), p
    return best, best_p


def _named_picks(q, strict):
    """The named lookups that apply, project before person:
    [(function, thunk, calendar-match or None)]. Each matcher stands alone,
    so one broken file does not silence the others."""
    out = []
    try:
        cal = _cal_match(q, strict)
        if cal and cal["kind"] == "when":
            # "when is <person>'s birthday" is the person's card, not a search
            named = (_match_named(q, _people(), _person_aliases)
                     or _match_named(q, _live_ws(),
                                     lambda w: _aliases_of(w["name"])))
            if named:
                cal = None
        if cal:
            out.append((r_calendar, lambda: r_calendar(q, strict), cal))
    except Exception:                                   # noqa: BLE001
        pass
    try:
        if _mail_match(q, strict):
            out.append((r_mail, lambda: r_mail(q), None))
    except Exception:                                   # noqa: BLE001
        pass
    try:
        if _project_hits(q, strict):
            out.append((r_project, lambda: r_project(q, strict), None))
    except Exception:                                   # noqa: BLE001
        pass
    try:
        if _person_hits(q, strict):
            out.append((r_person, lambda: r_person(q, strict), None))
    except Exception:                                   # noqa: BLE001
        pass
    return out


def _pick(q, strict):
    """[(function, thunk)] that answer() tries in order. The fixed routes go
    first; a named lookup runs only when no route matched, or when it is
    plainly the better reading."""
    fn, phrase = _route_pick(q, strict)
    named = _named_picks(q, strict)
    if fn and named:
        # a name outranks a generic route word ("where is <project>"), a mail
        # question outranks "waiting on", and a calendar question with "free"
        # or a real date outranks "tomorrow"
        first = named[0]
        if first[0] is r_calendar:
            cal = first[2]
            beats = not (cal["kind"] == "on" and cal.get("plain"))
        elif first[0] is r_mail:
            beats = True
        else:
            beats = phrase in WEAK
        if not beats:
            named = []
    if named:
        return [(f, t) for f, t, _c in named]
    if fn:
        return [(fn, lambda: fn(q))]
    return []


_NAMED = ("r_calendar", "r_mail", "r_project", "r_person")


def _finish(text, named):
    """Phone-shaped, whatever the route said: no dashes, and for the named
    lookups no money line, no address, no link."""
    out = []
    for ln in text.splitlines():
        if named:
            if NO_MONEY.search(ln) or CURRENCY.search(ln):
                continue
            ln = URLS.sub("", EMAILADDR.sub("", ln))
        out.append(ln.rstrip())
    t = "\n".join(out).strip()
    t = re.sub(r"(?<=\d)\s*[\u2013\u2014]\s*(?=\d)", "-", t)
    return re.sub(r"\s*[\u2013\u2014]\s*", ", ", t)


def source(query, strict=False):
    """The plain label of where answer() would take its answer from, or ""
    when it would take none. Reads the files to decide; no model call."""
    q = " ".join((query or "").lower().split()).strip(" ?.!")
    if not q:
        return ""
    labels = []
    for f, _t in _pick(q, strict):
        lab = SOURCES.get(f.__name__, "")
        if lab and lab not in labels:
            labels.append(lab)
    return " and ".join(labels)


if __name__ == "__main__":
    q = " ".join(sys.argv[1:])
    if not q:
        print(__doc__)
        print("routes:", ", ".join(p[0] for p, _ in ROUTES))
        sys.exit(0)
    out = answer(q)
    print(out if out else "(no mechanical answer — this one needs ask:)")
