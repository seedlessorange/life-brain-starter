"""Under the hood: Make it yours (24 Oct 2026).

Her ask: one place of its own for adapting the brain to the person using it,
and for the brain improving itself. A tab in the gear's row, after Settings
(chrome.HOOD_PAGES), in four parts:

- Your runs: things the brain does for you on a timer (mine.py). Each row
  says when, where its result goes and how its last run went; Try now runs
  it once, and Switch on puts it on the timer, with Touch ID on a Mac.
- Your rules for Claude: brain/mine/rules.md, which CLAUDE.md loads, edited
  here in place or through the box. An update never touches them.
- Learned from you: the lessons kept from the weekly tray (lessons.py), the
  parts switched off and what the morning plan checks, moved here from
  Settings so each choice has one home.
- Fix and improve (tab_fix.py), moved here from Settings.

The work is in mine.py, fix.py and the box; this file only draws.
"""
from datetime import datetime, timedelta

import agents as AG
import md as MD
import mine as MINE
from build import _tid, conn_allow, e, glance_row, linkify_html, tray_item

SHOW_WORDS = {"here": "Shows here", "today": "Shows in For you",
              "inbox": "Goes to your inbox"}
KIND_WORDS = {"script": "Plain code", "ask": "One AI answer",
              "command": "A brain job"}


def _ago(iso, now):
    try:
        t = datetime.fromisoformat(str(iso or ""))
    except ValueError:
        return ""
    d = now - t
    if d < timedelta(minutes=2):
        return "just now"
    if d < timedelta(hours=1):
        return f"{int(d.total_seconds() // 60)} min ago"
    if t.date() == now.date():
        return "today " + t.strftime("%H:%M")
    if t.date() == (now - timedelta(days=1)).date():
        return "yesterday " + t.strftime("%H:%M")
    return f"{t.day} {t:%b}"


def _kind(run):
    if run.get("kind") == "command":
        return "/" + run.get("command", "")
    if run.get("kind") == "script" and run.get("ask"):
        return "Plain code, then one AI answer"
    return KIND_WORDS.get(run.get("kind"), "")


def _run_card(run, now):
    name, title = run["name"], run.get("title") or run["name"]
    st = run.get("state", "off")
    last = run.get("last") or {}
    probs = run.get("problems") or []
    dot = ("on" if st == "on" else "wait" if st == "changed" else "")
    chips = []
    if run.get("when_words"):
        chips.append({"icon": "clock", "text": run["when_words"],
                      "title": ("Next " + run["next"].strftime("%a %d %b, %H:%M")
                                if run.get("next") else
                                "Runs at this time once it is switched on")})
    if run.get("kind") == "command":
        chips.append({"icon": "play", "text": "Runs /" + run.get("command", ""),
                      "title": "The same job as its button under Settings, on "
                               "its own at this time"})
    elif run.get("show") in SHOW_WORDS:
        chips.append({"icon": "doc", "text": SHOW_WORDS[run["show"]],
                      "title": _kind(run)})
    if last.get("at"):
        ok = last.get("ok")
        chips.append({"icon": "play" if ok else "alert",
                      "text": ("Ran " if ok else "Failed ") + _ago(last["at"], now),
                      "kind": "" if ok else "bad",
                      "title": (last.get("error") or
                                f"Took {last.get('took', 0)}s"
                                + (f", {last['model']}" if last.get("model") else "")
                                + (" (the timer)" if last.get("by") == "timer"
                                   else " (you tried it)"))})
    if st == "changed":
        chips.append({"icon": "alert", "text": "Changed", "kind": "warn",
                      "title": "Changed since you switched it on. It waits "
                               "until you switch it on again."})
    btns = []
    box = (f'<button class="mini needs-server" data-box data-box-fresh'
           f' data-box-text="{e("Change my run “" + title + "” (brain/mine/runs/" + name + ".md): ")}"'
           '>Change</button>')
    if probs:
        btns.append(f'<button class="mini needs-server" data-box data-box-fresh'
                    f' data-box-text="{e("Fix my run “" + title + "” (brain/mine/runs/" + name + ".md). It says: " + probs[0])}"'
                    '>Fix it</button>')
    else:
        if run.get("kind") != "command":
            btns.append(f'<button class="mini needs-server" data-minetry="{e(name)}"'
                        f' title="Runs it once now and shows the result. '
                        'Nothing is switched on.">Try now</button>')
        if st == "on":
            btns.append(f'<button class="mini needs-server" data-mineswitch="{e(name)}"'
                        ' data-on="0">Switch off</button>')
        else:
            btns.append(f'<button class="mini go needs-server" data-mineswitch="{e(name)}"'
                        f' data-title="{e(title)}" data-on="1"'
                        ' title="Puts it on its timer. A Mac asks for your Touch ID.">'
                        + ("Switch on again" if st == "changed" else "Switch on")
                        + "</button>")
        btns.append(box)
    face = (f'<div class="minehead"><i class="cdot{(" " + dot) if dot else ""}"></i>'
            f'<b title="{e(run.get("about") or "")}">{e(title)}</b>'
            + glance_row(chips, cls="minechips")
            + '<span class="mineacts">' + "".join(btns) + "</span></div>")
    if probs:
        face += f'<p class="lcfaint mineprob">Needs a fix: {e(probs[0])}</p>'
    res = run.get("result") or ""
    if res.strip():
        meta = run.get("result_meta") or {}
        face += ('<details class="minelast"><summary>Last result'
                 f'<span class="lcfaint"> {e(_ago(meta.get("ran"), now))}</span>'
                 f'</summary><div class="wrbody">{linkify_html(MD.render(res))}'
                 "</div></details>")
    face += f'<span class="mshelp" id="mine-said-{e(name)}"></span>'
    return f'<div class="minerun" id="run-{e(name)}">{face}</div>'


def _runs_section(runs, now):
    make = ('<div class="fixrow"><button class="mini go needs-server" data-box'
            ' data-box-fresh data-box-text="Make me a run: ">Make a new run'
            f'</button><span class="fixsub">Say what you want done and when. '
            f'{AG.short()} writes it, you try it, then switch it on.</span></div>')
    if not runs:
        body = ('<p class="lcfaint">For example: every Sunday at 9, look at '
                'my habits and tell me which one slipped.</p>')
    else:
        body = '<div class="minelist">' + "".join(_run_card(r, now) for r in runs) + "</div>"
    n_on = sum(r.get("state") == "on" for r in runs)
    return ('<section id="myruns" class="hoodsec"><h3 class="area">Your runs'
            + (f' <span class="csub">{n_on} on</span>' if n_on else "")
            + "</h3>" + make + body + "</section>")


def _rules_section():
    text = MINE.rules_text()
    n = sum(1 for ln in text.splitlines() if ln.strip().startswith(("-", "*"))
            or (ln.strip() and ln.strip()[0].isdigit() and ". " in ln[:5]))
    n = n or (1 if text else 0)
    label = (f"{n} rule" + ("" if n == 1 else "s")) if text else "None yet"
    shown = (MD.render(text) if text else
             '<p class="lcfaint">Write how you want Claude to work with you, '
             "one rule per line. For example: answer me in French, or never "
             "plan anything before 10.</p>")
    return ('<section id="myrules" class="hoodsec"><h3 class="area">Your rules'
            ' for Claude</h3><section class="wrmini"><details class="wrules"'
            # Open unless long: a few rules read faster than a fold.
            + (" open" if len(text.splitlines()) <= 15 else "")
            + '><summary><span class="wrsum">'
            f'{label}</span></summary><div class="wrbody">{shown}</div>'
            '<div class="acts needs-server">'
            '<button class="mini" id="mr-edit">Edit them</button>'
            '<button class="mini" data-box data-box-fresh data-box-text="Change'
            f' my rules for Claude: ">Ask {AG.short()} to change them</button>'
            "</div>"
            '<form class="wredit needs-server" id="mr-form" hidden>'
            f'<textarea id="mr-text" spellcheck="true">{e(text)}</textarea>'
            '<div class="acts"><button type="submit" class="act send">Save</button>'
            '<button type="button" class="mini" id="mr-cancel">Cancel</button>'
            '<span class="wrnote" id="mr-note"></span></div></form>'
            "</details></section>"
            f'<p class="lcfaint">{AG.short()} reads these in every conversation '
            "and run in this brain. An update never changes them.</p></section>")


def _learned_section():
    try:
        import lessons as L
        st = L.load()
    except Exception:                                   # noqa: BLE001
        return ""
    kept = [x for x in st.get("lessons") or [] if x.get("status") == "kept"]
    kept.sort(key=lambda x: x.get("decided") or "", reverse=True)
    waiting = len([x for x in st.get("lessons") or [] if x.get("status") == "open"])

    def _row(x):
        try:
            where = L.target_words(x.get("target"))
        except Exception:                               # noqa: BLE001
            where = x.get("target") or ""
        when = str(x.get("decided") or "")[:10]
        return (f'<li><span>{e(x.get("lesson") or "")}</span>'
                f'<i class="lcfaint">{e(where)}'
                + (f" &middot; {e(when)}" if when else "") + "</i></li>")
    rows = "".join(_row(x) for x in kept[:6])
    more = ""
    if len(kept) > 6:
        more = ('<details class="minemore"><summary>'
                f'{len(kept) - 6} more</summary><ul class="minelearn">'
                + "".join(_row(x) for x in kept[6:]) + "</ul></details>")
    body = (f'<ul class="minelearn">{rows}</ul>{more}' if kept else
            '<p class="lcfaint">Each week the brain reads your corrections and '
            "proposes up to five lessons. The ones you keep show here.</p>")
    wait = (f'<p class="minewait"><a href="#/today" data-nav="today">{waiting} '
            f'waiting for you in For you &rarr;</a></p>' if waiting else "")
    return ('<section id="learned" class="hoodsec"><h3 class="area">Learned '
            'from you' + (f' <span class="csub">{len(kept)}</span>' if kept else "")
            + '</h3>'
            + wait + body + "</section>")


def tray_reads(runs, cfg, now):
    """A run that shows in For you: its latest result, until Got it."""
    seen = set(cfg.get("tray_seen") or [])
    out = []
    for r in runs:
        if r.get("show") != "today" or not (r.get("result") or "").strip():
            continue
        ran = (r.get("result_meta") or {}).get("ran") or ""
        try:
            if now - datetime.fromisoformat(ran) > timedelta(days=3):
                continue
        except ValueError:
            continue
        tid = _tid("m", r["name"] + "-" + ran)
        if tid in seen:
            continue
        out.append(tray_item(
            tid, "read", r.get("title") or r["name"],
            '<div class="qout">' + linkify_html(MD.render(r["result"]))
            + '</div><div class="tracts needs-server">'
            f'<button class="mini" data-trayseen="{e(tid)}">Got it</button>'
            '<a class="mini" href="#/yours">Your runs &rarr;</a></div>',
            sub="your run", chip="Run"))
    return out


def _fit_section():
    """Fit it to you (26 Oct): three questions and, if they like, their AI
    chats, read by fit.py; the conversation is .claude/commands/fit.md."""
    try:
        import fit as FIT
        st = FIT.status()
    except Exception:                                   # noqa: BLE001
        st = {}
    chips = []
    if st.get("fitted"):
        chips.append({"icon": "flag", "text": "Fitted " + _day(st["fitted"]),
                      "title": "What was proposed and what you kept is in "
                               "brain/mine/fit.md"})
    if st.get("digest"):
        chips.append({"icon": "doc", "text": "Chats read " + _day(st["digest"]),
                      "title": "Titles and opening lines only, on this Mac, out "
                               "of every run nobody watches. Forget them any time."})
    # Old Claude chats (page-only C5, 21 Dec): the export zip, unpacked by
    # the server into brain/.old-chats/ (oldchats.py), read by a box
    # conversation running .claude/commands/import-history.md.
    try:
        import oldchats as OC
        old = OC.status()
    except Exception:                                   # noqa: BLE001
        old = {}
    if old.get("files"):
        chips.append({"icon": "doc", "text": "Old chats in " + _day(old["when"]),
                      "title": "Your claude.ai export, unpacked on this Mac and "
                               "kept out of every run nobody watches. Forget "
                               "old chats removes it."})
    return ('<section id="fitit" class="hoodsec"><h3 class="area">Fit it to you'
            "</h3>"
            '<div class="fixrow"><button class="mini go needs-server" data-box'
            ' data-box-fresh data-box-text="Fit the brain to me.">Start</button>'
            '<button class="mini needs-server" id="fitsift" title="Reads the '
            "claude.ai and ChatGPT exports in Downloads and Claude Code's own "
            'history, on this Mac, by plain code">Read my AI chats</button>'
            + ('<button class="mini needs-server" id="fitclear">Forget them'
               "</button>" if st.get("digest") else "")
            + '<button class="mini needs-server" id="oldchats" title="Upload '
            "the zip claude.ai emails you (Settings, Privacy, Export data). "
            'The brain learns your history from it, in a conversation">'
            "Bring in old Claude chats</button>"
            '<input type="file" id="oldchatsfile" accept=".zip,application/zip"'
            " multiple hidden>"
            + ('<button class="mini needs-server" id="oldchatsforget">Forget '
               "old chats</button>" if old.get("files") else "")
            + '<span class="fixsub">Three questions about your week and your '
            "ideal day, and your AI chats if you like. The brain proposes runs, "
            "rules and switches; you pick.</span></div>"
            + glance_row(chips, cls="minechips fitchips")
            + '<span class="mshelp" id="fitsaid"></span></section>')


def _day(iso):
    try:
        d = datetime.fromisoformat(str(iso)[:10])
        return f"{d.day} {d:%b}"
    except ValueError:
        return str(iso)


def _switch(row):
    """The row's own switch: the same control, the same endpoint, as its
    home (Usage, Parts of the brain, the night shift), so they can never
    disagree."""
    sw, on = row.get("switch"), row.get("on")
    if not sw:
        return ""
    lab = "Turn off" if on else "Turn on"
    flip = "0" if on else "1"
    if sw[0] == "ai":
        return (f'<button class="mini needs-server" data-aifeat="{e(sw[1])}"'
                f' data-on="{flip}">{lab}</button>')
    if sw[0] == "part":
        return (f'<button class="mini needs-server" data-part="{e(sw[1])}"'
                f' data-on="{flip}">{lab}</button>')
    if sw[0] == "night":
        return (f'<button class="mini needs-server" id="nighttoggle"'
                f' data-on="{"1" if on else "0"}">{lab}</button>')
    return ""


def _time_form(what, value, label, kind="time"):
    return (f'<form class="autotime needs-server" data-autotime="{e(what)}">'
            f'<input type="{kind}" value="{e(value)}" aria-label="{e(label)}"'
            + (' placeholder="12:30, 19:30"' if kind == "text" else "")
            + '><button class="mini" type="submit">Move</button></form>')


def _auto_row(r):
    chips = []
    if r.get("every"):
        chips.append({"icon": "clock", "text": f"every {r['every']} min",
                      "title": "While the page's server is running"})
    if r.get("at") and not r.get("time_edit"):
        chips.append({"icon": "clock", "text": r["at"]})
    if r.get("id") == "night" and r.get("jobs"):
        chips.append({"icon": "play", "text": ", ".join("/" + j for j in r["jobs"]),
                      "title": "Change the night's jobs by asking in the box"})
    edit = ""
    if r.get("time_edit") == "recordings":
        edit = _time_form("recordings", ", ".join(r.get("times") or []),
                          "Recording times", kind="text")
    elif r.get("time_edit") == "evening":
        edit = (_time_form("evening", r.get("at") or "20:30", "Evening check-in")
                + '<span class="lcfaint">reminder</span>'
                + _time_form("remind", r.get("remind") or "22:30", "Reminder"))
    allow = ""
    if r.get("id") == "night":
        allow = conn_allow(
            ("It can", f"Start {AG.short()} while you sleep to do those jobs, "
             f"using your {AG.short()} plan, then save the brain."),
            ("It can&rsquo;t", "Send a message or an email, or change the "
             "brain&rsquo;s own code. Each run is fenced to the brain folder."),
            ("Risk", "Queue items can hold text other people wrote, such as a "
             "pasted email, and that text could try to steer the run; the fence "
             f"keeps it inside the brain. Each night spends from your weekly "
             f"{AG.short()} allowance."))
    return ('<div class="autorow"><div class="minehead">'
            f'<i class="cdot{" on" if r.get("on") else ""}"></i>'
            f'<b title="{e(r.get("what") or "")}">{e(r["name"])}</b>'
            + glance_row(chips, cls="minechips")
            + '<span class="mineacts">' + edit + _switch(r) + "</span></div>"
            + allow + "</div>")


def _auto_section(cfg):
    """Everything that runs on its own (autoruns.py, her ask, 26 Oct)."""
    try:
        import autoruns as AR
        groups = AR.groups(cfg)
    except Exception as exc:                            # noqa: BLE001
        return (f'<section id="autoruns" class="hoodsec"><h3 class="area">Runs '
                f'on its own</h3><p class="lcfaint">Couldn\u2019t read the list: '
                f"{e(str(exc)[:200])}</p></section>")
    out = []
    for g in groups:
        head = f'<b>{e(g["title"])}</b>'
        if g.get("time_edit"):
            if g.get("installed"):
                head += _time_form(g["time_edit"], g.get("at") or "", g["title"])
            elif g.get("installed") is None:
                head += (f'<span class="lcfaint">at {e(g.get("at") or "")}; set '
                         "the time with its setup file</span>")
            else:
                # Not scheduled on this Mac: Schedule it, behind her
                # fingerprint (her decision, 21 Dec; autoruns.schedule).
                head += (f'<button class="mini needs-server" data-autosched='
                         f'"{e(g["id"])}">Schedule it</button>'
                         f'<span class="lcfaint">at {e(g.get("at") or "")}, '
                         "with your Touch ID</span>")
        if g.get("wake") == "offer":
            head += ('<button class="mini needs-server" data-autowake="1">Wake '
                     'the Mac for it</button><span class="lcfaint">asleep, the '
                     "Mac skips the night</span>")
        elif g.get("wake") == "other":
            head += ('<span class="lcfaint" title="A repeating wake or sleep '
                     'you set in the Mac&rsquo;s settings. The brain leaves it '
                     'as it is.">the Mac keeps its own wake times</span>')
        if g.get("last"):
            head += (f'<span class="lcfaint autolast">last ran '
                     f'{e(_day(g["last"]))} {e(g["last"][11:16])}</span>')
        out.append('<div class="autogroup"><div class="autohead">' + head
                   + "</div>" + "".join(_auto_row(r) for r in g["rows"]) + "</div>")
    return ('<section id="autoruns" class="hoodsec"><h3 class="area">Runs on its '
            'own</h3><p class="lcfaint">Everything the brain does by itself, '
            "with its switch and its time.</p>"
            '<div class="autolist">' + "".join(out) + "</div>"
            '<span class="mshelp" id="autosaid"></span></section>')


def report_reads(cfg, now):
    """A report that was fixed, needs her, or can't be fixed here, in For
    you once, until Got it (reports.py, 26 Oct)."""
    try:
        import reports as REP
        rs = REP.all_reports()
    except Exception:                                   # noqa: BLE001
        return []
    seen, out = set(cfg.get("tray_seen") or []), []
    for r in rs:
        st, up = r["status"], r["fields"].get("updated", "")
        if st not in ("fixed", "needs-you", "cant"):
            continue
        try:
            if now - datetime.strptime(up[:16], "%Y-%m-%d %H:%M") > timedelta(days=3):
                continue
        except ValueError:
            continue
        tid = _tid("rp", r["id"] + "-" + up)
        if tid in seen or r["history"][-1:] and "(you said so)" in r["history"][-1]:
            continue
        last = r["history"][-1] if r["history"] else ""
        # Her whole first line, not the list's shortened title: the row's
        # CSS clamps it to two lines, and a title cut in Python with "…"
        # can never be read whole (the page budget's rule).
        whole = next((ln.strip() for ln in (r.get("said") or "").splitlines()
                      if ln.strip()), "") or r["title"]
        out.append(tray_item(
            tid, "read", f'{REP.STATUSES[st]}: {whole}',
            f'<div class="qout"><p>{e(last)}</p></div><div class="tracts needs-server">'
            f'<button class="mini" data-trayseen="{e(tid)}">Got it</button>'
            '<a class="mini" href="#/yours">Your reports &rarr;</a></div>',
            sub="your report", chip="Report"))
    return out


def _home_section(cfg):
    """Home (home.py): the view in force, the way into edit mode, and each
    saved view with Rename and Delete. It sits just above Parts of the brain,
    the other place that decides what the page shows."""
    import home as HOME
    cur = HOME.current(cfg)
    rows = "".join(
        f'<div class="connrow homerow"><b>{e(n)}</b><span></span>'
        f'<button class="mini needs-server" data-homerename="{e(n)}">Rename</button>'
        f'<button class="mini needs-server" data-homedel="{e(n)}">Delete</button></div>'
        for n in HOME.views(cfg))
    return ('<section id="home" class="hoodsec"><h3 class="area">Home</h3>'
            '<div class="connrow homerow"><span class="chip homechip">'
            f'{e(cur)}</span><span></span>'
            '<button class="mini needs-server" data-homeedit>Edit what shows</button></div>'
            + rows +
            '<p class="lcfaint">What shows on Today. Each phase remembers its view.</p>'
            '</section>')


def _areas_section(cfg):
    """Your areas (Dec 2026, her ask): the areas the Plate and Today group
    by, in her order, each with its colour, hours a week and end date, and
    ways to rename, merge, move, add and remove them. areas.py plans every
    change and serve.py /api/areas writes it; this only draws."""
    try:
        import areas as AREAS
        import lines as LN
        names = AREAS.order(cfg)
        n = AREAS.counts()
        table = LN.table()
    except Exception:                                   # noqa: BLE001
        return ""
    try:
        from build import PRESENTING
        hide = {a.strip().lower() for a in (PRESENTING or {}).get("areas") or []}
    except Exception:                                   # noqa: BLE001
        hide = set()
    # While presenting, hidden areas stay off this card too.
    names = [a for a in names if a.strip().lower() not in hide]
    rows = []
    for i, a in enumerate(names):
        k = sum(v for x, v in n.items() if x.strip().lower() == a.lower())
        col = (table.get(a) or ("", ""))[1] or LN.COLOURS[-1]
        inf = AREAS.info(a, cfg)
        opts = "".join(
            f'<option value="{c}" data-hex="{LN.HEX[c]}"'
            + (" selected" if c == col else "") + f">{c.capitalize()}</option>"
            for c in LN.COLOURS)
        others = "".join(f'<option value="{e(o)}">{e(o)}</option>'
                         for o in names if o != a)
        hours = "" if inf["hours"] is None else ("%g" % inf["hours"])
        rows.append(
            f'<div class="arearow" data-area="{e(a)}">'
            f'<label class="acol" title="Colour"><i class="adot"'
            f' style="background:{LN.HEX.get(col, "#808183")}"></i>'
            f'<select class="needs-server" data-areacolour aria-label="Colour of {e(a)}">'
            f"{opts}</select></label>"
            f'<input class="aname needs-server" data-areaname value="{e(a)}"'
            f' maxlength="40" aria-label="Name" title="Type a new name, then Enter">'
            f'<span class="lcfaint acount" title="Projects in this area">{k}</span>'
            '<span class="aacts">'
            f'<label class="afield"><input class="needs-server" data-areahours'
            f' type="number" min="0" max="168" step="0.5" value="{e(hours)}"'
            f' aria-label="Hours a week"><span>h a week</span></label>'
            f'<label class="afield"><span>until</span><input class="needs-server"'
            f' data-areauntil type="date" value="{e(inf["until"])}"'
            f' aria-label="Until"></label>'
            f'<button class="mini needs-server" data-areamove="up" title="Up"'
            f' aria-label="Move {e(a)} up"{" disabled" if i == 0 else ""}>&uarr;</button>'
            f'<button class="mini needs-server" data-areamove="down" title="Down"'
            f' aria-label="Move {e(a)} down"'
            f'{" disabled" if i == len(names) - 1 else ""}>&darr;</button>'
            + (f'<select class="needs-server" data-areamerge aria-label="Merge'
               f' {e(a)} into another area"><option value="">Merge into&hellip;'
               f"</option>{others}</select>" if others else "")
            + ('<button class="mini needs-server" data-arearemove>Remove</button>'
               if not k else "")
            + "</span></div>")
    return ('<section id="areas" class="hoodsec"><h3 class="area">Your areas</h3>'
            '<p class="lcfaint">Projects, the Plate and Today group by these</p>'
            '<div class="arealist">' + "".join(rows) + "</div>"
            '<form class="areaadd needs-server" id="areaadd">'
            '<input maxlength="40" placeholder="Add an area" aria-label="New area">'
            '<button class="mini" type="submit">Add</button></form></section>')


def _knows_section():
    """What you know (21 Dec): the fields the owner knows, each at a level,
    which every explanation is pitched from. Set here, asked in For you,
    nudged from under a news breakdown; no Claude Code needed."""
    import knows as KN
    rows = []
    for f in KN.fields():
        fe = e(f["field"])
        chips = "".join(
            f'<button class="mini knlvl{" on" if f["level"] == k else ""}"'
            f' data-knows="{fe}" data-level="{k}"'
            f' aria-pressed="{"true" if f["level"] == k else "false"}">'
            f"{e(lab)}</button>"
            for k, lab, _s in KN.LEVELS)
        own = ("" if f["level"] else
               f'<span class="known lcfaint" title="Pick a level to replace'
               f' it">In your words: {e(f["says"])}</span>')
        rows.append(
            f'<li class="knrow"><b class="knfield">{fe}</b>'
            f'<span class="knchips needs-server">{chips}'
            f'<button class="mini kndel" data-knows="{fe}" data-remove="1"'
            f' title="Take {fe} off the list" aria-label="Remove">&times;'
            "</button></span>" + own + "</li>")
    add = ('<li class="knrow knadd needs-server">'
           '<input id="kn-new" placeholder="Add a field, like Law or '
           'Cooking" autocomplete="off">'
           '<span class="knchips">'
           + "".join(f'<button class="mini" data-knows-add="{k}">{e(lab)}'
                     "</button>" for k, lab, _s in KN.LEVELS)
           + "</span></li>")
    return ('<section id="knows" class="hoodsec"><h3 class="area">What you '
            'know</h3><ul class="knlist">' + "".join(rows) + add + "</ul>"
            f'<p class="lcfaint">{AG.short()} pitches every explanation from '
            "this. It asks in For you when it meets a field with no level, "
            "and the buttons under a news breakdown move a level as you "
            "read.</p></section>")


def _you_section(cfg):
    """You (21 Dec, the page-only plan): the four facts the starter can't
    guess (its owner ships as "My"), and about-me.md opened and saved on
    the page. About-me loads only when the fold opens: it is long and
    never needs to sit in the page. serve.py /api/you writes both."""
    import re as _re
    name = _re.sub(r"['\u2019]s?$", "", str(cfg.get("owner") or "").strip())
    if name.lower() == "my":
        name = ""
    mins = (cfg.get("capacity") or {}).get("daily_minutes")
    hours = ("%g" % (mins / 60)) if isinstance(mins, (int, float)) and mins else ""
    place = str((cfg.get("now") or {}).get("place") or "")

    def field(key, label, val, extra=""):
        return (f'<label class="afield"><span>{label}</span><input name="{key}"'
                f' value="{e(val)}"{extra}></label>')
    return ('<section id="you" class="hoodsec"><h3 class="area">You</h3>'
            '<form class="youform needs-server" id="youform">'
            + field("name", "Name", name, ' maxlength="40" autocomplete="given-name"')
            + field("pronouns", "Pronouns", str(cfg.get("owner_pronouns") or ""),
                    ' maxlength="20" placeholder="they/them"')
            + field("hours", "Hours a day for tasks", hours,
                    ' type="number" min="0.5" max="16" step="0.5"')
            + field("place", "Where you live now", place, ' maxlength="60"')
            + '<button class="mini" type="submit">Save</button>'
            '<span class="wrnote" id="you-note"></span></form>'
            '<section class="wrmini"><details class="wrules" id="you-about">'
            '<summary><span class="wrsum">What the brain knows about you'
            '</span></summary>'
            '<form class="wredit needs-server" id="you-about-form">'
            '<textarea id="you-about-text" spellcheck="true" rows="18"'
            ' placeholder="Opening\u2026"></textarea>'
            '<div class="acts"><button type="submit" class="act send">Save</button>'
            '<span class="wrnote" id="you-about-note"></span></div></form>'
            '</details></section>'
            f'<p class="lcfaint">Plans, drafts and every {AG.short()} run read these</p>'
            '</section>')


def render(V, cfg, today, tray_read, hood_parts):
    """Fill V["yours"] and V["yoursrail"]. `hood_parts` are the two switch
    sections Settings used to draw (parts, the morning plan's sources)."""
    now = datetime.now()
    try:
        runs = MINE.overview(now)
    except Exception:                                   # noqa: BLE001
        runs = []
    tray_read.extend(tray_reads(runs, cfg, now))
    tray_read.extend(report_reads(cfg, now))
    V["yours"].append(
        '<section class="hoodhead"><p class="eyebrow">Under the hood</p>'
        "<h2>Make it yours</h2></section>")
    V["yours"].append(_you_section(cfg))
    V["yours"].append(_fit_section())
    V["yours"].append(_auto_section(cfg))
    V["yours"].append(_runs_section(runs, now))
    V["yours"].append(_rules_section())
    try:
        V["yours"].append(_knows_section())
    except Exception:                                   # noqa: BLE001
        pass
    import tab_fix
    V["yours"].append(tab_fix.section())
    V["yoursrail"].append(_learned_section())
    V["yoursrail"].append(_home_section(cfg))
    # Your areas sits straight after Parts of the brain.
    parts = list(hood_parts)
    at = next((i + 1 for i, s in enumerate(parts) if 'id="parts"' in s),
              len(parts))
    parts.insert(at, _areas_section(cfg))
    V["yoursrail"].extend(parts)
