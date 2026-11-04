#!/usr/bin/env python3
"""Finished class work, also in the class's own folder.

    python3 brain/tools/toclass.py           # copy what is waiting, say where
    python3 brain/tools/toclass.py --dry     # say what it would copy

Her ask (28 Oct 2026): a finished assignment sat inside the brain and she
had to dig for it in the Finder. So a copy in To share/School/ (toshare.py)
also lands in the folder of the course it belongs to, inside her class
folder: "2026-03-02 Ocean Economics essay.docx" goes into
"Ocean Economics and Policy". The course comes from the file's name
(school.course_of: two of the course's words, or its professor's surname);
a name that points at no one course clearly stays in To share only.

The class folder is hers. This only ever creates a new file there. It never
overwrites, edits, moves or deletes one, and a file it placed that she later
deletes is not put back: what it copied is remembered in brain/.toclass.json.
The first run only records what To share/School already holds, so nothing
old turns up in a class folder unannounced.

It runs in the page server (after a conversation's turn, and on each
rebuild), never inside a Claude run: a run's sandbox cannot write outside the
brain folder, which is the point of the sandbox.
"""
import json
import os
import shutil
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import school  # noqa: E402
import toshare  # noqa: E402

STATE = os.path.join(BRAIN, ".toclass.json")
EXTS = (".docx", ".pdf", ".pptx", ".xlsx", ".md", ".txt")


def _src_dir():
    return os.path.join(toshare.SHARE, "School")


def _load():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _save(state):
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1, ensure_ascii=False)
    os.replace(tmp, STATE)


def _files():
    try:
        names = sorted(os.listdir(_src_dir()))
    except OSError:
        return []
    return [n for n in names
            if not n.startswith(".")
            and os.path.splitext(n)[1].lower() in EXTS
            and os.path.isfile(os.path.join(_src_dir(), n))]


def waiting(state=None, known=None):
    """(file in To share/School, the course folder it goes to) for each
    file not yet placed."""
    state = _load() if state is None else state
    done = (state or {}).get("done", {})
    known = school.courses() if known is None else known
    out = []
    for n in _files():
        p = os.path.join(_src_dir(), n)
        if n in done or school.is_confidential(p):
            continue
        course = school.course_of(os.path.splitext(n)[0], known)
        if course:
            out.append((p, os.path.join(school.term_root(), course)))
    return out


def sync(dry=False):
    """Copy what is waiting. Returns the new paths in the class folders."""
    state = _load()
    if state is None:
        # First run: what is already there was shared before this existed.
        if not dry:
            _save({"done": {n: {"seeded": True} for n in _files()}})
        return []
    placed = []
    for src, folder in waiting(state):
        if not os.path.isdir(folder):
            continue
        dest = toshare._free(os.path.join(folder, os.path.basename(src)))
        if dry:
            placed.append(dest)
            continue
        try:
            shutil.copy2(src, dest)
        except OSError:
            continue        # inside a run's sandbox: the server will do it
        state.setdefault("done", {})[os.path.basename(src)] = {
            "to": dest, "at": datetime.now().isoformat(timespec="seconds")}
        placed.append(dest)
    if placed and not dry:
        _save(state)
    return placed


def main():
    dry = "--dry" in sys.argv[1:]
    got = sync(dry=dry)
    for p in got:
        print(("would copy to " if dry else "copied to ") + p)
    if not got:
        print("nothing waiting")


if __name__ == "__main__":
    main()
