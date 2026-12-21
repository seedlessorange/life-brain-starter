"""Home views: which blocks of Today show, saved under a name.

Someone in a busy month wants less on Today than someone in a quiet one. Each
block of home can be hidden, a set of choices is saved as a named view, and
each phase (config `now.phase`) remembers its view. Hiding a block only
changes home: the part behind it keeps running and keeps its own page.
Switching a whole part off is parts.py; a block whose part is off is hidden
here too.

Config `home` holds only what is hidden:

    "home": {"view": "Lighter",
             "views": {"Lighter": {"hide": ["skills", "meter"]}},
             "by_phase": {"A busy month": "Lighter"}}

No `home`, a config that cannot be read, an unknown block or an unknown view
all mean: everything shows. "Everything" is built in, hides nothing, and is
never stored in `views`.

    python3 brain/tools/home.py                 the current view and what it hides
    python3 brain/tools/home.py toggle skills   hide or show one block
    python3 brain/tools/home.py pick Lighter    switch to a saved view
"""

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(HERE)
CONFIG = os.path.join(BRAIN, "config.json")

EVERYTHING = "Everything"

# id, name, the one faint line, the part it belongs to (or None).
# Order is the page's order: the deck first, then what sits under it.
BLOCKS = (
    ("meter", "Claude this week", "How much of the week's allowance is used", None),
    ("countdown", "Counting down", "Days until the dates you look forward to", "season"),
    ("next", "After the three", "What comes next once the three are done", None),
    ("skills", "Skills", "Quick buttons for the jobs Claude runs", None),
    ("dayline", "The day line", "Weather, sunset and the place", None),
    ("alsodue", "Also due", "Tasks due soon, with the late ones folded", None),
    ("replies", "Quick replies", "Chases and replies you owe", None),
    ("calendar", "The calendar", "Today's hours, with what fits where", None),
    ("rhythm", "Today's rhythm", "Habits, dinner and routine lines", None),
    ("sofar", "Today so far", "What the day held, from the evening", None),
)
NAMES = {b: n for b, n, _l, _p in BLOCKS}
PART = {b: p for b, _n, _l, p in BLOCKS}

# Never hideable: the three, the plan, For you, and the count of late tasks.
FIXED = ("three", "plan", "foryou", "late")


def load():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            return json.load(f) or {}
    except (OSError, ValueError):
        return {}


def _cfg(cfg):
    c = load() if cfg is None else cfg
    return c if isinstance(c, dict) else {}


def _home(cfg):
    h = _cfg(cfg).get("home")
    return h if isinstance(h, dict) else {}


def views(cfg=None):
    """The saved views: {name: [block ids hidden]}, unknown ids dropped,
    in the page's block order."""
    raw = _home(cfg).get("views")
    out = {}
    if not isinstance(raw, dict):
        return out
    for name, v in raw.items():
        if not isinstance(name, str) or name == EVERYTHING:
            continue
        hide = v.get("hide") if isinstance(v, dict) else None
        hide = hide if isinstance(hide, list) else []
        out[name] = [b for b in NAMES if b in hide]
    return out


def phase(cfg=None):
    now = _cfg(cfg).get("now")
    p = now.get("phase") if isinstance(now, dict) else None
    return p if isinstance(p, str) and p.strip() else ""


def _exists(name, vs):
    return name == EVERYTHING or name in vs


def current(cfg=None):
    """The view in force: the phase's own, else the chosen one, else
    Everything."""
    h, vs = _home(cfg), views(cfg)
    bp = h.get("by_phase")
    p = phase(cfg)
    if p and isinstance(bp, dict):
        want = bp.get(p)
        if isinstance(want, str) and _exists(want, vs):
            return want
    want = h.get("view")
    if isinstance(want, str) and _exists(want, vs):
        return want
    return EVERYTHING


def hidden(cfg=None):
    """The block ids the current view hides (not counting parts that are off)."""
    return list(views(cfg).get(current(cfg), []))


def shown(block, cfg=None):
    """Whether a block shows on home. A fixed or unknown block always does."""
    if block not in NAMES:
        return True
    c = _cfg(cfg)
    if block in hidden(c):
        return False
    part = PART.get(block)
    if part:
        import parts
        if not parts.on(part, c):
            return False
    return True


def part_off(block, cfg=None):
    part = PART.get(block)
    if not part:
        return False
    import parts
    return not parts.on(part, _cfg(cfg))


def mark(html, block, cfg=None):
    """`html` with data-home on its outermost (first) tag; data-home-off too
    when the block is hidden, and data-home-gone when its part is off. The
    attributes go at the end of the opening tag, so the markup the page
    already matches on still starts the same way."""
    if not html or block not in NAMES:
        return html
    m = re.match(r"\s*<[A-Za-z][^\s>/]*", html)
    if not m:
        return html
    i, q = m.end(), ""
    while i < len(html):
        ch = html[i]
        if q:
            if ch == q:
                q = ""
        elif ch in "\"'":
            q = ch
        elif ch == ">":
            break
        i += 1
    else:
        return html
    attrs = ' data-home="%s"' % block
    if not shown(block, cfg):
        attrs += " data-home-off"
        if part_off(block, cfg):
            attrs += " data-home-gone"
    return html[:i] + attrs + html[i:]


def clean_name(name):
    """A view name: trimmed, 1 to 30 characters, one line."""
    n = str(name if name is not None else "").strip()
    if not n or len(n) > 30 or "\n" in n or "\r" in n:
        raise ValueError("a view's name is 1 to 30 characters on one line")
    if n.lower() == EVERYTHING.lower():
        raise ValueError("%s is built in" % EVERYTHING)
    return n


def _copy(cfg):
    h = _home(cfg)
    return {"view": h.get("view"), "views": {n: {"hide": list(v)} for n, v in views(cfg).items()},
            "by_phase": {k: v for k, v in (h.get("by_phase") or {}).items()
                         if isinstance(k, str) and isinstance(v, str)}
            if isinstance(h.get("by_phase"), dict) else {}}


def _tidy(h):
    """Drop what is empty or says Everything: only what is hidden is stored."""
    out = {}
    if h.get("view") and h["view"] != EVERYTHING:
        out["view"] = h["view"]
    if h.get("views"):
        out["views"] = h["views"]
    bp = {k: v for k, v in (h.get("by_phase") or {}).items() if v != EVERYTHING}
    if bp:
        out["by_phase"] = bp
    return out


def _bind(h, cfg, name):
    p = phase(cfg)
    if p:
        if name == EVERYTHING:
            h["by_phase"].pop(p, None)
        else:
            h["by_phase"][p] = name


def toggle(cfg, block):
    """The new `home` for hiding or showing one block in the current view.
    On Everything it makes a view (Lighter, Lighter 2, ...), picks it and
    binds it to the current phase."""
    if block in FIXED:
        raise ValueError("%s always shows" % block)
    if block not in NAMES:
        raise ValueError("there is no block called %r" % block)
    h, cur = _copy(cfg), current(cfg)
    if cur == EVERYTHING:
        _room(cfg)
        cur, i = "Lighter", 1
        while cur in h["views"]:
            i += 1
            cur = "Lighter %d" % i
        h["views"][cur] = {"hide": []}
        h["view"] = cur
        _bind(h, cfg, cur)
    hide = h["views"][cur]["hide"]
    if block in hide:
        hide.remove(block)
    else:
        hide.append(block)
    h["views"][cur]["hide"] = [b for b in NAMES if b in hide]
    return _tidy(h)


def pick(cfg, view):
    """Switch to a view; a set phase remembers it."""
    if not _exists(view, views(cfg)):
        raise ValueError("there is no view called %r" % view)
    h = _copy(cfg)
    h["view"] = view
    _bind(h, cfg, view)
    return _tidy(h)


MAX_VIEWS = 12      # saved views; the page cannot grow config.json past this


def _room(cfg):
    if len(_copy(cfg)["views"]) >= MAX_VIEWS:
        raise ValueError("that is %d saved views: delete one first" % MAX_VIEWS)


def save_as(cfg, name):
    """A copy of the current view under a new name, picked."""
    name = clean_name(name)
    vs = views(cfg)
    if name in vs:
        raise ValueError("there is already a view called %r" % name)
    _room(cfg)
    h = _copy(cfg)
    h["views"][name] = {"hide": list(vs.get(current(cfg), []))}
    h["view"] = name
    _bind(h, cfg, name)
    return _tidy(h)


def rename(cfg, old, new):
    vs = views(cfg)
    if old not in vs:
        raise ValueError("there is no view called %r" % old)
    new = clean_name(new)
    if new != old and new in vs:
        raise ValueError("there is already a view called %r" % new)
    h = _copy(cfg)
    h["views"] = {(new if n == old else n): v for n, v in h["views"].items()}
    if h.get("view") == old:
        h["view"] = new
    h["by_phase"] = {k: (new if v == old else v) for k, v in h["by_phase"].items()}
    return _tidy(h)


def delete(cfg, view):
    """Remove a saved view; what pointed at it falls back to Everything."""
    if view not in views(cfg):
        raise ValueError("there is no view called %r" % view)
    h = _copy(cfg)
    h["views"].pop(view, None)
    if h.get("view") == view:
        h["view"] = None
    h["by_phase"] = {k: v for k, v in h["by_phase"].items() if v != view}
    return _tidy(h)


def _write(value):
    cfg = load()
    cfg["home"] = value
    tmp = CONFIG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(cfg, indent=2) + "\n")     # as serve.py writes it
    os.replace(tmp, CONFIG)


def summary(cfg=None):
    c = _cfg(cfg)
    cur, gone = current(c), hidden(c)
    if not gone:
        return "Home view: %s. Nothing is hidden." % cur
    return "Home view: %s. Hides: %s." % (cur, ", ".join(NAMES[b] for b in gone))


def main(argv):
    if not argv:
        print(summary())
        return 0
    cmd = argv[0]
    if cmd in ("-h", "--help"):
        print(__doc__)
        return 0
    try:
        if cmd == "toggle" and len(argv) == 2:
            _write(toggle(load(), argv[1]))
        elif cmd == "pick" and len(argv) == 2:
            _write(pick(load(), argv[1]))
        else:
            print(__doc__)
            return 2
    except ValueError as exc:
        print(exc)
        return 2
    print(summary() + " Rebuild the page: python3 brain/tools/rebuild.py")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
