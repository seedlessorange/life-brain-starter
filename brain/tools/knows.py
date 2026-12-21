#!/usr/bin/env python3
"""What the owner already knows, field by field: the `## What you know`
section of about-me.md, which the card carries as its Knows line so every
explanation is pitched at their level (her ask, 21 Dec 2026).

The page sets it (Make it yours, and the buttons under a news breakdown),
the For you questions ask for a missing one, and nobody needs Claude Code
for any of it. One line per field:

    - **Finance:** knows the words but shaky on the mechanics, so explain ...

A line in one of the four LEVELS' wordings is one the page can show as a
level and change; any other wording is the owner's own and is shown and
kept as written until they pick a level for it.

    python3 brain/tools/knows.py                 # the fields and levels
    python3 brain/tools/knows.py set Finance solid
    python3 brain/tools/knows.py nudge Finance up   # one step, up or down
    python3 brain/tools/knows.py remove Finance
"""
import os
import re
import sys
import threading

BRAIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(BRAIN, "about-me.md")
HEADING = "What you know"

# Lowest to highest. The sentence is what the model reads on the card.
LEVELS = (
    ("new", "New to it",
     "new to it, so explain the main mechanics briefly"),
    ("words", "Know the words",
     "knows the words but shaky on the mechanics, so explain the mechanism "
     "behind a term in a phrase"),
    ("solid", "Solid",
     "solid, so explain only specialist terms"),
    ("expert", "Expert",
     "expert, so define nothing in this field"),
)
KEYS = [k for k, _l, _s in LEVELS]
LABEL = {k: lab for k, lab, _s in LEVELS}
SENTENCE = {k: s for k, _l, s in LEVELS}

LINE = re.compile(r"^\s*[-*]\s+\*\*(?P<field>[^*]+?):\*\*\s*(?P<says>.*)$")
_LOCK = threading.RLock()


def _read():
    try:
        with open(PATH, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _write(text):
    tmp = PATH + ".knows.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, PATH)


def level_of(says):
    """The level key a line's wording is, or None for the owner's own."""
    s = says.strip().rstrip(".").lower()
    for k in KEYS:
        if s == SENTENCE[k].lower():
            return k
    return None


def key_for(word):
    """A level from a key, a label or a loose word ("solid", "New to it")."""
    w = re.sub(r"[\s.!?]+$", "", (word or "").strip().lower())
    for k, lab, _s in LEVELS:
        if w in (k, lab.lower()):
            return k
    return None


def _span(text):
    """(start, end) of the section's body, or None when it is missing."""
    m = re.search(r"^## " + re.escape(HEADING) + r"[ \t]*\n", text, re.M)
    if not m:
        return None
    nxt = re.search(r"^## ", text[m.end():], re.M)
    return m.end(), (m.end() + nxt.start()) if nxt else len(text)


def fields():
    """[{field, level (key or None), says}] in file order."""
    text = _read()
    sp = _span(text)
    if not sp:
        return []
    out = []
    for ln in text[sp[0]:sp[1]].split("\n"):
        m = LINE.match(ln)
        if m:
            says = m.group("says").strip()
            out.append({"field": m.group("field").strip(),
                        "level": level_of(says), "says": says})
    return out


def find(field):
    want = (field or "").strip().lower()
    return next((f for f in fields() if f["field"].lower() == want), None)


def _rewrite(edit):
    """Apply `edit(rows) -> rows` to the section, creating it when missing.
    Rows are the section's lines; field lines are matched by LINE."""
    with _LOCK:
        text = _read()
        if not text.strip():
            raise ValueError("there is no about-me.md to write to yet")
        sp = _span(text)
        if not sp:
            # New section: after Education when there is one, else at the end.
            m = re.search(r"^## Education[ \t]*\n", text, re.M)
            at = len(text)
            if m:
                nxt = re.search(r"^## ", text[m.end():], re.M)
                at = m.end() + nxt.start() if nxt else len(text)
            block = f"## {HEADING}\n\n"
            pre = text[:at]
            if not pre.endswith("\n\n"):
                pre = pre.rstrip("\n") + "\n\n"
            text = pre + block + text[at:]
            sp = _span(text)
        body = text[sp[0]:sp[1]]
        rows = [r for r in body.split("\n")]
        rows = edit(rows)
        lines = [r for r in rows if r.strip()]
        new_body = "\n" + "\n".join(lines) + "\n\n" if lines else "\n"
        tail = text[sp[1]:]
        _write(text[:sp[0]] + new_body + tail.lstrip("\n")
               if tail.strip() else text[:sp[0]] + new_body.rstrip("\n") + "\n")


def _clean_field(field):
    f = re.sub(r"\s+", " ", (field or "")).strip().strip("*:").strip()
    if not f or len(f) > 60 or "\n" in f or "*" in f:
        raise ValueError("a field is a short name, like Finance")
    return f[0].upper() + f[1:]


def set_level(field, level):
    """Set (or add) a field at a level. Returns the receipt sentence."""
    k = key_for(level)
    if not k:
        raise ValueError("pick one of: " + ", ".join(LABEL.values()))
    field = _clean_field(field)
    line = f"- **{field}:** {SENTENCE[k]}."

    def edit(rows):
        for i, r in enumerate(rows):
            m = LINE.match(r)
            if m and m.group("field").strip().lower() == field.lower():
                rows[i] = line
                return rows
        return [r for r in rows if r.strip()] + [line]
    _rewrite(edit)
    return f"{field}: {LABEL[k].lower()}. Explanations follow it from now on."


def nudge(field, direction):
    """One step up ("too basic": she knows more) or down ("too hard").
    A field with no level yet starts from the middle of the scale."""
    cur = find(field)
    i = KEYS.index(cur["level"] if cur and cur["level"] else "words")
    j = max(0, min(len(KEYS) - 1, i + (1 if direction == "up" else -1)))
    return set_level(cur["field"] if cur else field, KEYS[j])


def remove(field):
    want = (field or "").strip().lower()
    hit = []

    def edit(rows):
        keep = []
        for r in rows:
            m = LINE.match(r)
            if m and m.group("field").strip().lower() == want:
                hit.append(m.group("field").strip())
                continue
            keep.append(r)
        return keep
    _rewrite(edit)
    if not hit:
        raise ValueError(f"there is no field called {field}")
    return f"{hit[0]} is off the list."


def ask_missing(topics, today=None):
    """Ask, through the For you questions, for the level of each learning
    topic that has none. `topics` are names (the news interests with a
    breakdown). questions.add refuses repeats and admits three a day, so
    calling this every morning is safe. Returns how many it asked."""
    try:
        import questions as Q
    except Exception:                                    # noqa: BLE001
        return 0
    have = {f["field"].lower() for f in fields()}
    n = 0
    for t in topics:
        t = (t or "").strip()
        if not t or t.lower() in have:
            continue
        try:
            Q.add("know", f"How well do you know {t}?",
                  "Its news breakdown, and every other explanation on it, "
                  "is pitched at the level you pick.",
                  by="news", today=today, value=t)
            n += 1
        except ValueError:
            continue
    return n


def main(argv):
    if not argv:
        for f in fields():
            lab = LABEL.get(f["level"], "in your own words")
            print(f"{f['field']}: {lab}" + ("" if f["level"] else
                                             f" ({f['says']})"))
        return 0
    cmd, rest = argv[0], argv[1:]
    try:
        if cmd == "set" and len(rest) >= 2:
            print(set_level(" ".join(rest[:-1]), rest[-1]))
        elif cmd == "nudge" and len(rest) >= 2 and rest[-1] in ("up", "down"):
            print(nudge(" ".join(rest[:-1]), rest[-1]))
        elif cmd == "remove" and rest:
            print(remove(" ".join(rest)))
        else:
            print(__doc__)
            return 2
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
