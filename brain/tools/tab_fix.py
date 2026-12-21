"""Under the hood: Fix and improve (8 Oct 2026).

The page's doors to what used to need a Claude Code chat: check the brain
when something is wrong, ask Claude to change how it works, take a change
back, and pack your improvements for whoever shared the brain with you. The
work happens in fix.py and the box; this file only draws the section.

Since 26 Oct it also lists the reports (reports.py): each thing said to be
wrong or worth changing, its status, and what became of it, with Still
broken to reopen one and It works now to close it.
"""
from datetime import datetime

import agents as AG
import fix
import reports as REP
from build import e, glance_row

DOTS = {"looking": "wait", "needs-you": "wait", "fixed": "on"}


def _day(stamp):
    try:
        d = datetime.strptime(str(stamp)[:16], "%Y-%m-%d %H:%M")
        return f"{d.day} {d:%b}"
    except ValueError:
        return ""


def _report(r):
    rid, st = r["id"], r["status"]
    chips = [{"icon": "flag" if st in REP.CLOSED else "alert" if st == "needs-you"
              else "clock", "text": REP.STATUSES.get(st, st),
              "kind": "warn" if st == "needs-you" else "",
              "title": (r["history"][-1] if r["history"] else "")},
             {"icon": "calendar", "text": _day(r["fields"].get("created")),
              "title": "Reported " + r["fields"].get("created", "")
              + (f" by {r['fields']['by']}" if r["fields"].get("by", "you") != "you"
                 else "")}]
    btns = []
    convo = r["fields"].get("convo")
    if convo:
        btns.append(f'<button class="mini needs-server" data-repopen="{e(convo)}"'
                    ' title="The conversation that worked on it">Open</button>')
    if st in REP.CLOSED or st == "needs-you":
        btns.append(f'<button class="mini needs-server" data-repagain="{e(rid)}">'
                    "Still broken</button>")
    if st != "fixed":
        btns.append(f'<button class="mini needs-server" data-repfixed="{e(rid)}">'
                    "It works now</button>")
    if st == "cant":
        btns.append(f'<button class="mini needs-server" data-reppack="{e(rid)}"'
                    ' title="One file for whoever shared the brain. Sending it is'
                    ' up to you.">Pack it</button>')
    hist = "".join(f"<li>{e(h)}</li>" for h in r["history"])
    return (f'<div class="minerun reportrow" id="rep-{e(rid)}"><div class="minehead">'
            f'<i class="cdot {DOTS.get(st, "")}"></i><b>{e(r["title"])}</b>'
            + glance_row(chips, cls="minechips")
            + '<span class="mineacts">' + "".join(btns[:3]) + "</span></div>"
            '<details class="minelast"><summary>What happened</summary>'
            f'<ul class="rephist">{hist}</ul>'
            f'<p class="lcfaint repsaid">You said: {e(r["said"][:600])}'
            + ("\u2026" if len(r["said"]) > 600 else "") + "</p></details>"
            f'<span class="mshelp" id="rep-said-{e(rid)}"></span></div>')


def _reports():
    rs = REP.all_reports()
    if not rs:
        return ""
    live = [r for r in rs if r["status"] not in REP.CLOSED]
    done = [r for r in rs if r["status"] in REP.CLOSED]
    out = '<h4 class="replabel">Your reports</h4>'
    if live:
        out += '<div class="minelist">' + "".join(_report(r) for r in live) + "</div>"
    if done:
        out += ('<details class="hoodfold"><summary>Done'
                f' <span class="agn">{len(done)}</span></summary>'
                '<div class="minelist">' + "".join(_report(r) for r in done)
                + "</div></details>")
    return out


def section():
    hist = fix.history()
    rows = "".join(
        '<li class="fixh">'
        f'<span class="fixwhat">{e(h["what"])}'
        f'<i>{e(h["when"])} &middot; {e(h["nfiles"])}, {e(h["where"])}</i></span>'
        + (f'<button class="mini needs-server" data-fixundo="{e(h["sha"][:12])}"'
           f' data-fixwhat="{e(h["what"])}">Undo</button>'
           if h["undoable"] else "")
        + "</li>"
        for h in hist)
    changes = (
        '<details class="hoodfold"><summary>Recent changes'
        f' <span class="agn">{len(hist)}</span></summary>'
        '<p class="fixnote">Undo takes one back and keeps a record, so an '
        'undo can be undone too.</p>'
        f'<ul class="fixlist">{rows}</ul>'
        '<span class="mshelp" id="fixundo-said"></span></details>'
        if hist else "")
    return (
        '<section id="fix" class="hoodsec"><h3 class="area">Fix and improve</h3>'
        '<div class="fixrow">'
        '<button class="mini needs-server" id="fixcheck">Something&rsquo;s '
        'wrong?</button>'
        f'<span class="fixsub">The brain checks itself, then {AG.short()} looks for '
        'the cause with you.</span>'
        '<span class="mshelp" id="fixcheck-said"></span></div>'
        '<div class="fixrow">'
        '<button class="mini needs-server" data-box data-box-fresh '
        'data-box-report="new" data-box-report-kind="change" '
        'data-box-text="Change how the brain works: ">Change how it works'
        '</button>'
        f'<span class="fixsub">Say what should be different; {AG.short()} changes '
        'the brain, and it goes on your reports below.</span></div>'
        + _reports() + changes +
        '<div class="fixrow">'
        '<input id="fixnote" class="fixin" autocomplete="off" '
        'placeholder="What your change does, and why">'
        '<button class="mini needs-server" id="fixshare">Pack my changes'
        '</button>'
        '<span class="fixsub">One file with your changes to the brain&rsquo;s '
        'code and your runs, never your notes, for whoever shared the brain '
        'with you. '
        'Sending it is up to you.</span>'
        '<span class="mshelp" id="fixshare-said"></span></div>'
        "</section>")
