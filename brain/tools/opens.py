"""Count which views, folds and controls she opens, on this Mac only.

Her decision of 10 Oct (decisions.md, "Brain building is frozen until 15
December"): count what you open, and on 15 December remove what you never
used. page.js sends keys like "view:today", "fold:finished", "tap:askopen";
serve.py's one route (/api/opens) hands them to merge() here. The keys are
control names the code chose, never her text, so nothing she wrote can end up
in the file. brain/.opens.json is gitignored and never leaves the Mac.

File: {"since": "YYYY-MM-DD", "k": {key: [count, "YYYY-MM-DD last"]}}
"""

import html
import json
import os
import re
import threading
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(HERE)
PATH = os.path.join(BRAIN, ".opens.json")

KEY = re.compile(r"^[a-z0-9:_-]{1,60}$")
MAX_KEYS = 600          # distinct keys kept; a new one past this is dropped
MAX_COUNT = 500         # one request's count for one key
_LOCK = threading.Lock()

# A fold's id is a name the code chose ("finished", "tray-mail") only when it
# is plain letters in at most three short parts. An id with a colon, a digit
# or a dot is made per item (a person, a file), so it says something about her
# and is never counted. Same test in page.js (brainKeyId).
ID = re.compile(r"^[a-z]{1,12}(-[a-z]{1,12}){0,2}$")

# What a view is called in the bar; the page's own words.
VIEW_NAMES = {"today": "Today", "school": "School", "jobs": "Jobs",
              "plate": "Plate", "week": "Week", "people": "People",
              "everyone": "Everyone", "life": "Life", "season": "Season",
              "news": "News", "hood": "Settings", "yours": "Make it yours"}

# A fold whose summary is a count that changes daily gets a fixed name.
FOLD_NAMES = {"behind": "Late tasks"}


def valid_key(k):
    return isinstance(k, str) and bool(KEY.match(k))


def load(path=None):
    try:
        with open(path or PATH, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("k"), dict):
            return d
    except (OSError, ValueError):
        pass
    return {"since": "", "k": {}}


def merge(incoming, path=None, today=None):
    """Add one batch of counts. Returns how many keys were taken."""
    path = path or PATH
    today = today or date.today().isoformat()
    if not isinstance(incoming, dict):
        return 0
    take = {}
    for k, n in list(incoming.items())[:200]:
        if (valid_key(k) and isinstance(n, int) and not isinstance(n, bool)
                and 1 <= n <= MAX_COUNT):
            take[k] = n
    if not take:
        return 0
    with _LOCK:
        d = load(path)
        if not d.get("since"):
            d["since"] = today
        kept = 0
        for k, n in take.items():
            row = d["k"].get(k)
            if row is None and len(d["k"]) >= MAX_KEYS:
                continue
            old = row[0] if (isinstance(row, list) and row
                             and isinstance(row[0], int)) else 0
            d["k"][k] = [old + n, today]
            kept += 1
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, path)
    return kept


# ---- the fold on the Settings view -----------------------------------------

def _dm(iso):
    try:
        d = date.fromisoformat((iso or "")[:10])
    except ValueError:
        return ""
    return f"{d.day} {d:%b}"


def _text(frag):
    """The fold's own name: the tray title when there is one, else the summary
    without its counts and dates (they sit in spans)."""
    m = re.search(r'<span class="trt"[^>]*>(.*?)</span>', frag, re.S)
    t = m.group(1) if m else re.sub(r"<span\b.*?</span>", "", frag, flags=re.S)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+([,.;:?])", r"\1", " ".join(html.unescape(t).split()))


def _row(name, n, last):
    what = "never" if not n else (f"{n} time{'' if n == 1 else 's'}, "
                                  f"last {_dm(last)}")
    return (f'<div class="connrow"><b>{html.escape(name)}</b>'
            f'<span>{what}</span></div>')


def fold_html(page, path=None, today=None):
    """The closed "What you open" fold. `page` is the built page's HTML: it
    says what views and folds exist, so a never-opened one can be listed."""
    d = load(path)
    counts = d.get("k") or {}
    head = ('<section id="opens" class="hoodsec"><details class="ghost qgroup'
            ' hoodfold" id="opensfold"><summary>What you open')
    if not counts:
        return (head + '</summary><p class="lcfaint">Nothing counted yet</p>'
                "</details></section>")
    try:
        t = date.fromisoformat(today) if today else date.today()
        days = (t - date.fromisoformat(d.get("since") or "")).days + 1
    except ValueError:
        days = 0
    sub = (f' <span class="csub">{days} day{"" if days == 1 else "s"}</span>'
           if days > 0 else "")

    def get(k):
        r = counts.get(k)
        return ((r[0], r[1]) if isinstance(r, list) and len(r) == 2
                and isinstance(r[0], int) else (0, ""))

    views = re.findall(r'<div class="view" data-view="([a-z]+)"', page)
    if "people" in views and "everyone" not in views:
        views.append("everyone")
    vrows = sorted(((get("view:" + v), VIEW_NAMES.get(v, v)) for v in views),
                   key=lambda x: (x[0][0], x[1]))

    names = {}
    for m in re.finditer(r'<details\b[^>]*?\sid="([^"]+)"[^>]*>\s*<summary[^>]*>'
                         r'(.*?)</summary>', page, re.S):
        if ID.match(m.group(1)) and m.group(1) != "opensfold":
            names.setdefault("fold:" + m.group(1), FOLD_NAMES.get(m.group(1))
                             or _text(m.group(2)) or m.group(1))
    for m in re.finditer(r'<(?:button|a)\b[^>]*?\sid="([^"]+)"[^>]*>(.*?)</(?:button|a)>',
                         page, re.S):
        if ID.match(m.group(1)):
            names.setdefault("tap:" + m.group(1), _text(m.group(2)))
    # Only what has words she would recognise is listed. A control counted
    # under a bare class ("tap:row") stays in the file for the review.
    keys = {k for k in counts if names.get(k)} \
        | {k for k in names if k.startswith("fold:")}
    krows = sorted(((get(k), names[k]) for k in keys),
                   key=lambda x: (x[0][0], x[1]))

    body = ('<div class="connlist">'
            + "".join(_row(n, c[0], c[1]) for c, n in vrows + krows) + "</div>")
    since = _dm(d.get("since"))
    return (head + sub + "</summary>" + body
            + f'<p class="lcfaint">Counted on this Mac since {since}.</p>'
            "</details></section>")
