"""The areas of her life, set from the page: their order, hours and end date.

Every project in workstreams.md carries `- **Area:** <name>`, and the Plate
and Today group by it. Until Dec 2026 the only way to re-cut the areas was to
edit files by hand: rename one in every project, its colour in config
`lines`, the rooms that name it, the season's lifted areas. This module is the
one place that knows all of those, so a rename from the page and one from the
command line change the same things.

Config `areas` holds what she chose:

    "areas": {"order": ["Work", "Home"],
              "info": {"Work": {"hours": 5, "until": "2027-04-30"}},
              "phase_seen": "<the now.phase last asked about>"}

A brain without the key keeps the old order (colours first, then the rest
alphabetically) and the page builds exactly as before.

The planners (rename, merge, add, remove, colour, move, set_info) are pure:
they take the workstreams text and the config and return the new ones, and
never write. The server writes them under its lock (serve.py /api/areas);
the command line writes them here. Presenting mode's hidden areas live in the
privacy settings, which only the server writes: this module never touches
them.

    python3 brain/tools/areas.py                     the areas, in order
    python3 brain/tools/areas.py rename A B          rename an area everywhere
    python3 brain/tools/areas.py merge A B           fold A into B
    python3 brain/tools/areas.py move A up|down      change the order
    python3 brain/tools/areas.py hours A 5           hours a week (0 clears)
    python3 brain/tools/areas.py until A 2027-04-30  end date ("" clears)
"""

import copy
import json
import os
import re
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(HERE)
CONFIG = os.path.join(BRAIN, "config.json")
WORKSTREAMS = os.path.join(BRAIN, "workstreams.md")

_AREA_RX = re.compile(r"^(\s*-\s+\*\*Area:\*\*\s*)(.*?)(\s*)$")
_HEAD_RX = re.compile(r"^##\s+\S")


# ---- reading -------------------------------------------------------------

def _load_config():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            return json.load(f) or {}
    except (OSError, ValueError):
        return {}


def _load_ws():
    try:
        with open(WORKSTREAMS, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _field_lines(ws_text):
    """(line index, area) for each Area field inside a `## ` project. The
    file's own header explains the fields with an example Area line before
    the first project; that one is never an area."""
    out, inside = [], False
    for i, line in enumerate((ws_text or "").split("\n")):
        if _HEAD_RX.match(line):
            inside = True
            continue
        if inside:
            m = _AREA_RX.match(line)
            if m and m.group(2).strip():
                out.append((i, m.group(2).strip()))
    return out


def counts(ws_text=None):
    """{area: number of projects carrying it}, finished ones included."""
    ws_text = _load_ws() if ws_text is None else ws_text
    out = {}
    for _i, a in _field_lines(ws_text):
        out[a] = out.get(a, 0) + 1
    return out


def in_use(cfg, ws_text=None):
    """Every area a project names. A room's own area is left out: rooms
    follow their projects, and the one room-only area (the big questions
    shelf) is not something the Plate groups by."""
    return list(counts(ws_text))


def _key(name):
    return str(name or "").strip().lower()


def _find(name, names):
    """The spelling of `name` in `names`, case-insensitively, or None."""
    k = _key(name)
    return next((n for n in names if _key(n) == k), None)


def _areas(cfg):
    """Config `areas` as a dict. Anything else there (a string, a list, a
    hand edit gone wrong) reads as nothing set: it never breaks a build."""
    a = (cfg or {}).get("areas") if isinstance(cfg, dict) else None
    return a if isinstance(a, dict) else {}


def _order_raw(cfg):
    o = _areas(cfg).get("order")
    return [x for x in o if isinstance(x, str)] if isinstance(o, list) else []


def has_order(cfg):
    """True only when she set an order (a non-empty areas.order)."""
    return any(x.strip() for x in _order_raw(cfg))


def order(cfg, ws_text=None):
    """Her areas in order: areas.order first, then the coloured ones in
    config `lines` not yet listed, then every other area in use,
    alphabetically."""
    cfg = cfg or {}
    out = []

    def put(n):
        n = str(n or "").strip()
        if n and _find(n, out) is None:
            out.append(n)
    for n in _order_raw(cfg):
        put(n)
    for n in (cfg.get("lines") or {}):
        put(n)
    for n in sorted(in_use(cfg, ws_text), key=str.lower):
        put(n)
    return out


def index(cfg, ws_text=None):
    """{lowercased area: its place in the order}, for sorting."""
    return {_key(n): i for i, n in enumerate(order(cfg, ws_text))}


def info(area, cfg):
    """{"hours": number or None, "until": ISO date or ""} for one area."""
    all_info = _areas(cfg).get("info")
    all_info = all_info if isinstance(all_info, dict) else {}
    got = all_info.get(_find(area, list(all_info)) or "", {})
    got = got if isinstance(got, dict) else {}
    h = got.get("hours")
    hours = h if isinstance(h, (int, float)) and not isinstance(h, bool) and h > 0 \
        else None
    until = str(got.get("until") or "")
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", until):
        until = ""
    return {"hours": hours, "until": until}


def chips(area, cfg, today=None):
    """The words the Plate shows beside an area's heading: "5h a week",
    "until 30 Apr" or, once that day has passed, "ended 30 Apr"."""
    i = info(area, cfg)
    out = []
    if i["hours"] is not None:
        h = i["hours"]
        out.append(("%g" % h) + "h a week")
    if i["until"]:
        d = date.fromisoformat(i["until"])
        words = "%d %s" % (d.day, d.strftime("%b"))
        out.append(("ended " if d < (today or date.today()) else "until ") + words)
    return out


# ---- the planners: pure, they return what to write -------------------------

def clean_name(name):
    """A name she typed, trimmed and checked. Raises ValueError."""
    n = re.sub(r"[ \t]+", " ", str(name or "")).strip()
    if not n:
        raise ValueError("give the area a name")
    if len(n) > 40:
        raise ValueError("an area name is 40 characters at most")
    if re.search(r"[\r\n|*]", n):
        raise ValueError("an area name can't hold a line break, | or *")
    return n


def _known(name, cfg, ws_text):
    hit = _find(name, order(cfg, ws_text))
    if hit is None:
        raise ValueError("there is no area called %r" % str(name or "").strip())
    return hit


def _swap_key(d, old, new, drop=False):
    """A dict with key `old` renamed `new`, keeping its position. With
    drop (a merge), `old` simply goes: the area it joins keeps its own."""
    if not isinstance(d, dict):
        return d
    out = {}
    for k, v in d.items():
        if _key(k) == _key(old):
            if drop:
                continue
            out[new] = v
        else:
            out[k] = v
    return out


def _swap_list(lst, old, new):
    """A list with `old` replaced by `new` in place, no name twice."""
    if not isinstance(lst, list):
        return lst
    out = []
    for x in lst:
        y = new if isinstance(x, str) and _key(x) == _key(old) else x
        if not (isinstance(y, str) and _find(y, [z for z in out if isinstance(z, str)])):
            out.append(y)
    return out


def _rewrite(ws_text, old, new):
    lines = (ws_text or "").split("\n")
    n = 0
    for i, a in _field_lines(ws_text):
        if _key(a) == _key(old):
            m = _AREA_RX.match(lines[i])
            lines[i] = m.group(1) + new + m.group(3)
            n += 1
    return "\n".join(lines), n


def _carry(cfg, old, new, merging):
    c = copy.deepcopy(cfg or {})
    rooms = c.get("rooms")
    if isinstance(rooms, dict) and isinstance(rooms.get("list"), list):
        for r in rooms["list"]:
            if isinstance(r, dict) and _key(r.get("area")) == _key(old):
                r["area"] = new
    if isinstance(c.get("lines"), dict):
        c["lines"] = _swap_key(c["lines"], old, new, drop=merging)
    now = c.get("now")
    if isinstance(now, dict) and isinstance(now.get("areas"), list):
        now["areas"] = _swap_list(now["areas"], old, new)
    a = c.get("areas")
    if isinstance(a, dict):
        if isinstance(a.get("order"), list):
            a["order"] = _swap_list(a["order"], old, new)
        if isinstance(a.get("info"), dict):
            a["info"] = _swap_key(a["info"], old, new, drop=merging)
    return c


def rename(old, new, ws_text, cfg):
    """(new workstreams text, new config) for renaming an area everywhere:
    each project's Area field (finished ones too), the rooms, its colour
    (keeping its place in `lines`), the season's lifted areas, her order and
    its hours. Onto a name already in use is a merge, so it is refused."""
    old = _known(old, cfg, ws_text)
    new = clean_name(new)
    clash = _find(new, order(cfg, ws_text))
    if clash is not None and _key(clash) != _key(old):
        raise ValueError("there is already an area called %s: merge into it "
                         "instead" % clash)
    if new == old:
        raise ValueError("that is already its name")
    text, _n = _rewrite(ws_text, old, new)
    return text, _carry(cfg, old, new, merging=False)


def merge(old, into, ws_text, cfg):
    """(new workstreams text, new config) for folding `old` into an area
    that exists: its projects and rooms move over, its colour and its hours
    go."""
    old = _known(old, cfg, ws_text)
    into = _known(into, cfg, ws_text)
    if _key(old) == _key(into):
        raise ValueError("pick a different area to merge into")
    text, _n = _rewrite(ws_text, old, into)
    return text, _carry(cfg, old, into, merging=True)


def _areas_block(cfg):
    c = copy.deepcopy(cfg or {})
    a = c.get("areas")
    c["areas"] = dict(a) if isinstance(a, dict) else {}
    return c


def add(name, colour, ws_text, cfg):
    """New config with one more area: given a colour in `lines` so it shows
    in the new-project form, and put last in her order when she has one."""
    import lines as LN
    name = clean_name(name)
    if _find(name, order(cfg, ws_text)) is not None:
        raise ValueError("there is already an area called %s" % name)
    c = copy.deepcopy(cfg or {})
    lines = dict(c.get("lines") or {})
    if colour not in LN.COLOURS:
        used = set(lines.values())
        colour = next((x for x in LN.COLOURS if x not in used), LN.COLOURS[-1])
    lines[name] = colour
    c["lines"] = lines
    if has_order(c):
        c = _areas_block(c)
        c["areas"]["order"] = order(cfg, ws_text) + [name]
    return c


def remove(name, ws_text, cfg):
    """New config without an area no project carries any more: its colour,
    its place in the order and its hours go. Refused while one still has it."""
    name = _known(name, cfg, ws_text)
    n = sum(v for k, v in counts(ws_text).items() if _key(k) == _key(name))
    if n:
        raise ValueError("%d project%s still in %s: move or merge %s first"
                         % (n, "" if n == 1 else "s", name,
                            "it" if n == 1 else "them"))
    c = copy.deepcopy(cfg or {})
    if isinstance(c.get("lines"), dict):
        c["lines"] = {k: v for k, v in c["lines"].items() if _key(k) != _key(name)}
    rooms = c.get("rooms")
    if isinstance(rooms, dict) and isinstance(rooms.get("list"), list):
        for r in rooms["list"]:
            if isinstance(r, dict) and _key(r.get("area")) == _key(name):
                r.pop("area", None)
    now = c.get("now")
    if isinstance(now, dict) and isinstance(now.get("areas"), list):
        now["areas"] = [x for x in now["areas"] if _key(x) != _key(name)]
    a = c.get("areas")
    if isinstance(a, dict):
        a = c["areas"] = dict(a)
        if isinstance(a.get("order"), list):
            a["order"] = [x for x in a["order"] if _key(x) != _key(name)]
        if isinstance(a.get("info"), dict):
            a["info"] = {k: v for k, v in a["info"].items() if _key(k) != _key(name)}
    return c


def colour(name, new_colour, ws_text, cfg):
    """New config with the area's colour in `lines` (its place kept)."""
    import lines as LN
    name = _known(name, cfg, ws_text)
    if new_colour not in LN.COLOURS:
        raise ValueError("pick one of the colours: " + ", ".join(LN.COLOURS))
    c = copy.deepcopy(cfg or {})
    lines = dict(c.get("lines") or {})
    hit = _find(name, list(lines))
    lines[hit or name] = new_colour
    c["lines"] = lines
    return c


def move(name, step, ws_text, cfg):
    """New config with the area one place up (-1) or down (+1). Writes the
    whole order, so from then on the page follows it."""
    if step not in (-1, 1):
        raise ValueError("move an area up or down")
    name = _known(name, cfg, ws_text)
    names = order(cfg, ws_text)
    i = names.index(name)
    j = i + step
    if 0 <= j < len(names):
        names[i], names[j] = names[j], names[i]
    c = _areas_block(cfg)
    c["areas"]["order"] = names
    return c


def set_info(name, hours, until, ws_text, cfg):
    """New config with the area's hours a week and end date. None or ""
    leaves a value out (0 hours clears it too)."""
    name = _known(name, cfg, ws_text)
    one = {}
    if hours not in (None, ""):
        try:
            h = float(hours)
        except (TypeError, ValueError):
            raise ValueError("hours a week is a number")
        if not 0 <= h <= 168:
            raise ValueError("a week has 168 hours")
        if h:
            one["hours"] = int(h) if h == int(h) else round(h, 1)
    if until not in (None, ""):
        u = str(until).strip()
        try:
            date.fromisoformat(u)
        except ValueError:
            raise ValueError("the end date is a date, like 2027-04-30")
        one["until"] = u
    c = _areas_block(cfg)
    infos = {k: v for k, v in (c["areas"].get("info") or {}).items()
             if _key(k) != _key(name)}
    if one:
        infos[name] = one
    c["areas"]["info"] = infos
    return c


def seen_phase(cfg):
    """New config noting the current phase as asked about."""
    c = _areas_block(cfg)
    c["areas"]["phase_seen"] = str(((cfg or {}).get("now") or {}).get("phase") or "")
    return c


def phase_unseen(cfg):
    """The current phase when she has not been asked about it yet, else ""."""
    ph = str(((cfg or {}).get("now") or {}).get("phase") or "").strip()
    seen = str(_areas(cfg).get("phase_seen") or "").strip()
    return ph if ph and ph != seen else ""


def renamed_list(names, old, new):
    """A list of area names (presenting mode's hidden ones) with `old`
    replaced by `new` in its place. Nothing else leaves the list; a merge
    whose target is already there keeps one copy."""
    return _swap_list(list(names or []), old, new)


# ---- the command line ------------------------------------------------------

def _write(ws_text, cfg, old_ws):
    if ws_text != old_ws:
        tmp = WORKSTREAMS + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(ws_text)
        os.replace(tmp, WORKSTREAMS)
    tmp = CONFIG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(cfg, indent=2) + "\n")     # as serve.py writes it
    os.replace(tmp, CONFIG)


def summary(cfg=None, ws_text=None):
    cfg = _load_config() if cfg is None else cfg
    ws_text = _load_ws() if ws_text is None else ws_text
    n = counts(ws_text)
    rows = []
    for a in order(cfg, ws_text):
        bits = chips(a, cfg)
        k = sum(v for x, v in n.items() if _key(x) == _key(a))
        rows.append("%s (%d project%s)%s" % (a, k, "" if k == 1 else "s",
                                             (": " + ", ".join(bits)) if bits else ""))
    head = "Your order:" if has_order(cfg) else "No order set; the page puts the most pressing first:"
    return head + "\n" + "\n".join("  " + r for r in rows)


def _hidden(name):
    """Whether presenting mode hides this area (its saved list, or the
    default when none is saved). Unreadable settings count as hidden."""
    try:
        import privacy
        data, _problem = privacy._read()
        saved = [a for a in ((data.get("presenting") or {}).get("areas") or [])
                 if isinstance(a, str)]
        return _find(name, saved or list(privacy.PRESENT_AREAS)) is not None
    except Exception:                                       # noqa: BLE001
        return True


def main(argv):
    if not argv:
        print(summary())
        return 0
    cmd = argv[0]
    if cmd in ("-h", "--help"):
        print(__doc__)
        return 0
    ws, cfg = _load_ws(), _load_config()
    try:
        if cmd in ("rename", "merge") and len(argv) == 3 and _hidden(argv[1]):
            # Presenting mode hides this area by name, and only the page's
            # server may change that list: renamed here, its projects would
            # show on a shared screen under the new name.
            print("%s is hidden while presenting: rename or merge it on the "
                  "Your areas card, which carries the hidden list along."
                  % argv[1])
            return 1
        if cmd == "rename" and len(argv) == 3:
            new_ws, new_cfg = rename(argv[1], argv[2], ws, cfg)
        elif cmd == "merge" and len(argv) == 3:
            new_ws, new_cfg = merge(argv[1], argv[2], ws, cfg)
        elif cmd == "move" and len(argv) == 3 and argv[2] in ("up", "down"):
            new_ws, new_cfg = ws, move(argv[1], -1 if argv[2] == "up" else 1, ws, cfg)
        elif cmd == "hours" and len(argv) == 3:
            cur = info(argv[1], cfg)
            new_ws, new_cfg = ws, set_info(argv[1], argv[2], cur["until"], ws, cfg)
        elif cmd == "until" and len(argv) == 3:
            cur = info(argv[1], cfg)
            new_ws, new_cfg = ws, set_info(argv[1], cur["hours"], argv[2], ws, cfg)
        else:
            print(__doc__)
            return 2
    except ValueError as ex:
        print("Not changed: %s." % ex)
        return 2
    _write(new_ws, new_cfg, ws)
    print(summary(new_cfg, new_ws))
    print("Rebuild the page: python3 brain/tools/rebuild.py. Presenting mode's "
          "hidden areas change only from the page.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
