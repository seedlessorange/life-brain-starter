#!/usr/bin/env python3
"""What someone said was wrong with the brain, or should change in it, and
what became of it (her ask, 26 Oct 2026).

    python3 brain/tools/reports.py                     the reports, newest first
    python3 brain/tools/reports.py add "what is wrong" [--by NAME] [--kind fix|change]
    python3 brain/tools/reports.py set ID STATUS --what "what changed" [--checked "how"]
    python3 brain/tools/reports.py show ID

Her words: "how would someone that doesn't use claude code with the brain,
like they just use the brain itself, be able to report these fixes and see
their status?" A conversation has no status, so a complaint and its outcome
lived only in a chat. Each report is now one file in brain/reports/, shaped
like a queue ask (frontmatter, the words as said, then what happened), and
Make it yours lists them under Fix and improve.

Where one starts: the page's Something's wrong? and Change how it works
send with a report (serve.py's _report_hook files it and tells the
conversation its id); a problem with the brain said in passing in the box is
filed by the conversation itself (box_rules.READ_HER); a Claude Code session
can file and close one with this file.

The statuses, as the page says them: open "Waiting", looking "Being looked
at", needs-you "Needs you", fixed "Fixed", cant "Can't fix here". Fixed
needs --checked: how the run reproduced the problem and saw it gone (her
audit's most common correction was "fixed" when it wasn't). Only her own
"It works now" on the page closes one without it. A report is never
deleted: Still broken reopens it, with the new words in its history.
"""
import json
import os
import re
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(HERE)
DIR = os.path.join(BRAIN, "reports")
STATUSES = {"open": "Waiting", "looking": "Being looked at",
            "needs-you": "Needs you", "fixed": "Fixed", "cant": "Can't fix here"}
CLOSED = ("fixed", "cant")
ID_RX = re.compile(r"^R-\d{8}-\d{6}$")
TITLE_CAP = 90
SAID_CAP = 20_000


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def path_of(rid):
    if not ID_RX.match(rid or ""):
        raise ValueError("a report's id looks like R-20261026-123456")
    return os.path.join(DIR, rid + ".md")


def _title(text):
    """The first line she wrote, cut at a word, for the list."""
    line = next((ln.strip() for ln in str(text or "").splitlines() if ln.strip()), "")
    line = re.sub(r"\s+", " ", line)
    if len(line) <= TITLE_CAP:
        return line or "A report"
    cut = line[:TITLE_CAP].rsplit(" ", 1)[0]
    return cut.rstrip(",;:.") + "…"


def _parse(text):
    m = re.match(r"\A---\n(.*?)\n---\n?(.*)\Z", text, re.S)
    fields, body = {}, text
    if m:
        for ln in m.group(1).splitlines():
            if ":" in ln:
                k, v = ln.split(":", 1)
                fields[k.strip()] = v.strip()
        body = m.group(2)
    said, _, hist = body.partition("\n## What happened\n")
    history = [ln[2:].strip() for ln in hist.splitlines() if ln.startswith("- ")]
    return fields, said.strip(), history


def _write(rid, fields, said, history):
    os.makedirs(DIR, exist_ok=True)
    head = "".join(f"{k}: {str(v).replace(chr(10), ' ')}\n" for k, v in fields.items())
    text = (f"---\n{head}---\n{said.strip()}\n\n## What happened\n"
            + "".join(f"- {h}\n" for h in history))
    tmp = path_of(rid) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path_of(rid))


def load(rid):
    with open(path_of(rid), encoding="utf-8") as f:
        fields, said, history = _parse(f.read())
    fields.setdefault("status", "open")
    return {"id": rid, "fields": fields, "said": said, "history": history,
            "title": fields.get("title") or _title(said),
            "status": fields.get("status", "open")}


def all_reports():
    try:
        names = sorted((n[:-3] for n in os.listdir(DIR)
                        if n.endswith(".md") and ID_RX.match(n[:-3])), reverse=True)
    except OSError:
        return []
    out = []
    for n in names:
        try:
            out.append(load(n))
        except (OSError, ValueError):
            continue
    return out


def add(text, by="you", kind="fix", convo="", status="open"):
    """A new report from the words as said. Returns its id."""
    said = str(text or "").strip()[:SAID_CAP]
    if not said:
        raise ValueError("say what is wrong first")
    if kind not in ("fix", "change"):
        kind = "fix"
    stamp = datetime.now()
    rid = "R-" + stamp.strftime("%Y%m%d-%H%M%S")
    while os.path.exists(path_of(rid)):            # two in one second
        stamp = stamp.replace(second=(stamp.second + 1) % 60)
        rid = "R-" + stamp.strftime("%Y%m%d-%H%M%S")
    now = _now()
    fields = {"title": _title(said), "status": status, "kind": kind,
              "created": now, "updated": now, "by": by}
    if convo:
        fields["convo"] = convo
    _write(rid, fields, said,
           [f"{now} · Reported" + (f" by {by}" if by != "you" else "")])
    return rid


def set_status(rid, status, what="", checked="", by="", convo=""):
    """Move a report on. Fixed needs `checked` unless `by` is "you": her
    own word on the page that it works now is the check."""
    if status not in STATUSES:
        raise ValueError("status is one of " + ", ".join(STATUSES))
    r = load(rid)
    what, checked = str(what or "").strip(), str(checked or "").strip()
    if status == "fixed" and by != "you" and len(checked) < 12:
        raise ValueError("fixed needs --checked: how you reproduced the problem "
                         "and saw it gone")
    if status in ("needs-you", "cant") and not what:
        raise ValueError(f"{status} needs --what: what she should know or do")
    line = f"{_now()} · {STATUSES[status]}"
    if what:
        line += f": {what.rstrip('. ')}."
    if checked:
        line += f" Checked: {checked}"
    if by == "you":
        line += " (you said so)"
    f = dict(r["fields"], status=status, updated=_now())
    if convo:
        f["convo"] = convo
    _write(rid, f, r["said"], r["history"] + [line])
    return load(rid)


def reopen(rid, text, convo=""):
    """Still broken: back to being looked at, her new words in the history."""
    r = load(rid)
    said = re.sub(r"\s+", " ", str(text or "").strip())[:600]
    f = dict(r["fields"], status="looking", updated=_now())
    if convo:
        f["convo"] = convo
    _write(rid, f, r["said"], r["history"] + [
        f"{_now()} · Still broken" + (f": {said}" if said else "")])
    return load(rid)


def link(rid, convo):
    r = load(rid)
    if r["fields"].get("convo") == convo:
        return r
    _write(rid, dict(r["fields"], convo=convo), r["said"], r["history"])
    return load(rid)


def note_for(rid):
    """What the conversation working a report is told, appended to the
    message by the server: its id, and how to say what became of it."""
    tool = "python3 brain/tools/reports.py"
    return (f"\n\n(Note from the brain: this is report {rid}, on her list under "
            "Make it yours, Fix and improve. When you have fixed it, reproduce "
            "the problem and check it is gone, then run: "
            f"{tool} set {rid} fixed --what \"what changed, one sentence\" "
            "--checked \"how you checked\". If it needs her: "
            f"{tool} set {rid} needs-you --what \"what she should do\". If it "
            f"cannot be fixed in this brain: {tool} set {rid} cant --what "
            "\"why\". Say the same in plain words in your answer.)")


def pack(rid):
    """One file with the report and what happened, for whoever shared the
    brain. It never sends anything: the file is shown in its folder."""
    import fix
    r = load(rid)
    os.makedirs(fix.OUT, exist_ok=True)
    path = os.path.join(fix.OUT, f"report-{rid[2:]}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("A report from one person's copy of the brain.\n\n"
                f"What they said ({r['fields'].get('created', '')}):\n\n"
                f"{r['said']}\n\nWhat happened:\n\n"
                + "".join(f"- {h}\n" for h in r["history"])
                + "\nTo work on it, open your brain in Claude Code and say: "
                  "\"Look at this report and fix what is in the brain's code\", "
                  "attaching this file.\n")
    return {"path": os.path.relpath(path, os.path.dirname(BRAIN))}


def main(argv):
    cmd = argv[0] if argv else "list"
    args, opts = [], {}
    it = iter(argv[1:])
    for a in it:
        if a.startswith("--"):
            opts[a[2:]] = next(it, "")
        else:
            args.append(a)
    if cmd == "list":
        rs = all_reports()
        if not rs:
            print("No reports yet.")
        for r in rs:
            print(f"{r['id']}  {STATUSES.get(r['status'], r['status']):16} {r['title']}")
        return 0
    if cmd == "add" and args:
        rid = add(args[0], by=opts.get("by", "you"), kind=opts.get("kind", "fix"),
                  status=opts.get("status", "open"))
        print(rid)
        return 0
    if cmd == "set" and len(args) == 2:
        r = set_status(args[0], args[1], what=opts.get("what", ""),
                       checked=opts.get("checked", ""))
        print(f"{r['id']}: {STATUSES[r['status']]}")
        return 0
    if cmd == "show" and args:
        print(json.dumps(load(args[0]), indent=1, ensure_ascii=False))
        return 0
    print(__doc__.split("Her words")[0].strip())
    return 2


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    try:
        sys.exit(main(sys.argv[1:]))
    except ValueError as exc:
        print(f"reports: {exc}", file=sys.stderr)
        sys.exit(1)
