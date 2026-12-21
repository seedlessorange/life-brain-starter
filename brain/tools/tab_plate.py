"""The Plate tab: build()'s PLATE section, in its own file.

build() calls render() where the section used to sit, passing what the
sections above it worked out; render() returns what the ones below read.
The page helpers come from build.py, so run the page with build.py.
"""

from datetime import datetime
import agents as AG
import lines as LN
import md as MD
import metro as METRO
import model as M
import os

from build import (BRAIN, _legend_html, calmrow, dayfirst, e, finish_lines,
                   ico, iso_prose, plate_foot, read, room_labels, stackrow)
import areas as AREAS


def _area_head(area, cfg, today):
    """An area's small heading over its projects, with her hours a week and
    end date beside it when she set them under Make it yours (areas.py)."""
    try:
        bits = AREAS.chips(area, cfg, today)
    except Exception:                                   # noqa: BLE001
        bits = []
    tips = {"h": "The hours a week you gave this area",
            "u": "When this area ends", "e": "This area's end date has passed"}
    chips = "".join(
        f'<span class="gl{" gl-ended" if b.startswith("ended") else ""}"'
        f' title="{tips["h" if b.endswith("week") else "e" if b.startswith("ended") else "u"]}">'
        + ico("clock" if b.endswith("week") else "flag")
        + f"<span>{e(b)}</span></span>" for b in bits)
    return (f'<h3 class="area"{LN.attrs(area)}>{e(area)}'
            + (f'<span class="glance achips">{chips}</span>' if chips else "")
            + "</h3>")


def _mark_chase(html_s, today):
    """In a rendered table, a "Chase when" date before today gets class
    waitlate and ", time to chase" after it. Cells are found by the column's
    header; a cell that is not a plain ISO date is left alone."""
    import re
    from datetime import date as _d
    try:
        t = _d(today.year, today.month, today.day)
    except Exception:
        return html_s

    def one(m):
        tbl = m.group(0)
        heads = re.findall(r"<th>(.*?)</th>", tbl)
        idx = [i for i, h in enumerate(heads)
               if re.sub(r"<[^>]+>", "", h).strip().lower() == "chase when"]
        if not idx:
            return tbl
        k = idx[0]

        def row(rm):
            spans = list(re.finditer(r"<td>.*?</td>", rm.group(0), flags=re.S))
            if len(spans) <= k:
                return rm.group(0)
            c = spans[k].group(0)
            dm = re.fullmatch(r"<td>\s*(\d{4})-(\d\d)-(\d\d)\s*</td>", c)
            if not dm:
                return rm.group(0)
            try:
                late = _d(int(dm.group(1)), int(dm.group(2)), int(dm.group(3))) < t
            except ValueError:
                return rm.group(0)
            if not late:
                return rm.group(0)
            new = f'<td class="waitlate">{c[4:-5].strip()}, time to chase</td>'
            # Splice by position: another cell can hold the same date.
            r = rm.group(0)
            return r[:spans[k].start()] + new + r[spans[k].end():]
        return re.sub(r"<tr>.*?</tr>", row, tbl, flags=re.S)
    return re.sub(r"<table>.*?</table>", one, html_s, flags=re.S)


def render(V, b, calm, cfg, closed, today, urgent, ws):
    if not b["live"]:
        V["plate"].append(
            '<section class="firstrun"><p class="eyebrow">Your plate</p>'
            '<span class="wav"></span>'
            '<p class="coach">Everything you have on lives here, with the '
            'most pressing first. Nothing is on it yet.</p>'
            '<div class="frdo"><button class="btnp needs-server" data-job="discover">'
            'Find my projects on this Mac</button>'
            '<button class="mini needs-server" id="frcapture">'
            'or just tell it what you have on</button></div></section>')
    _TILE_TIPS = {"overdue": "Past a date you set",
                  "chase": "Waiting on someone who has gone quiet",
                  "cold": "Untouched by you for a while",
                  "me": "The next move is yours",
                  "them": "The next move is someone else's"}

    def tile(n, label, kind, f):
        if not n:
            return ""                    # a zero filter is noise, not a filter
        return (f'<button class="tile t-{kind}" data-filter="{f}"'
                f' title="{_TILE_TIPS.get(f, "")}">'
                f"<b>{n}</b><span>{label}</span></button>")
    # The plate opens by saying, in words, what shape the whole pile is in \u2014
    # the design's "18 moving \u00b7 3 waiting on others \u00b7 2 past their date",
    # then one coaching sentence naming the genuinely worrying part.
    _mv = len([w for w in b["live"] if w["ball"] != "them"])
    _tr = [f"{_mv} moving"]
    if b["theirs"]:
        _tr.append(f'{len(b["theirs"])} waiting on others')
    if b["overdue"]:
        _tr.append(f'{len(b["overdue"])} past their date')
    # The coaching sentence under it ("4 of these have not been touched in a
    # fortnight…") went on 28 Sep: the chips just below say "4 going cold".
    # The colour key is skin furniture (.skinx): only the Field Manual shows
    # it, as its spec's five-swatch legend, here where the colours are read.
    V["plate"].append(
        '<section class="platehead"><p class="eyebrow">Your plate</p>'
        '<span class="wav"></span>'
        f'<p class="triage">{e(" · ".join(_tr))}.</p>'
        '<p class="skinx skinx-legend" aria-label="What the colours mean">'
        + _legend_html(b, counts=False) + "</p></section>")
    # The plate as a subway map: New York's furniture, hidden in every other
    # style. Each area a line, its projects the stations.
    V["plate"].append(METRO.render(b["live"], urgent or [], b["overdue"],
                                   room_labels(cfg)))
    # The finish lines she set, nearest first — pinned above the list they
    # pull on (the strip used to head the rooms' floor plan).
    V["plate"].append(finish_lines(cfg, today))
    V["plate"].append(
        '<input class="psearch" id="tsearch" type="search" autocomplete="off" '
        'placeholder="Search every task, done ones too" '
        'aria-label="Search tasks">')
    V["plate"].append('<div class="tiles">'
                 + tile(len(b["overdue"]), "overdue", "bad", "overdue")
                 + tile(len(b["chase"]), "to chase", "wait", "chase")
                 + tile(len(b["cold"]), "going cold", "cold", "cold")
                 + tile(len(b["yours"]), "on you", "mine", "me")
                 + tile(len(b["theirs"]), "on others", "unk", "them")
                 + '<button class="tile clearf" data-filter="" hidden>'
                   "<b>&times;</b><span>show all</span></button>"
                 + "</div>")

    if urgent:
        # Grouped by front (her call, 2026-09-10): one flat global stack made
        # "rank 7" read as a scold. The order inside a front is the global
        # one; the rank itself is only the card's tooltip (28 Sep: printed,
        # it ran 1, 6, 7, 8, 2… and looked broken).
        V["plate"].append('<section id="attention"><h2>Needs you</h2>')
        _gidx = {w["name"]: i + 1 for i, w in enumerate(urgent)}
        _red = set(M.red_names(b["live"]))
        _fr = {}
        for w in urgent:
            _fr.setdefault(w["area"], []).append(w)
        # Most pressing area first, or in her order once she set one
        # (areas.py), the same order Ticking over uses below.
        _nx = AREAS.index(cfg) if AREAS.has_order(cfg) else None
        for _area in sorted(_fr, key=lambda a: (
                _nx.get(a.strip().lower(), len(_nx)) if _nx is not None else 0,
                min(_gidx[w["name"]] for w in _fr[a]))):
            V["plate"].append(_area_head(_area, cfg, today)
                              + '<div class="stack">')
            V["plate"].extend(stackrow(w, _gidx[w["name"]], cfg, red=_red)
                              for w in _fr[_area])
            V["plate"].append("</div>")
        V["plate"].append("</section>")

    if calm:
        V["plate"].append('<section id="all"><h2>Ticking over'
                     '<button class="addbutton needs-server" data-addkind="workstream">'
                     '+ New workstream</button></h2><div class="stack quiet">')
        areas = {}
        for w in calm:
            areas.setdefault(w["area"], []).append(w)
        # By name, or in her order once she set one (areas.py).
        _ix = AREAS.index(cfg) if AREAS.has_order(cfg) else None
        for area in (sorted(areas, key=lambda a: (_ix.get(a.strip().lower(), len(_ix)),
                                                   a.lower()))
                     if _ix is not None else sorted(areas, key=str.lower)):
            V["plate"].append(_area_head(area, cfg, today))
            V["plate"].extend(calmrow(w, cfg) for w in areas[area])
        V["plate"].append("</div></section>")

    snoozed = b.get("snoozed", [])
    if snoozed:
        # Asleep on purpose — parked with a wake date, out of every list until
        # then. One fold so the clutter is gone but nothing is hidden for real.
        V["plate"].append(f'<section id="asleep"><details class="ghost"><summary>'
                     f"Asleep until a date you chose &middot; {len(snoozed)}</summary>")
        for w in snoozed:
            when = (f'wakes {e(dayfirst(w["snooze"]))}'
                    + (f' &middot; in {w["snooze_days"]}d'
                       if w.get("snooze_days") is not None else ""))
            V["plate"].append(
                f'<div class="asleeprow"><span class="rowname">{e(w["name"])}</span>'
                f'<span class="meta">{when}</span>'
                f'<button class="mini needs-server" data-wake="{e(w["name"])}">'
                "Wake now</button></div>")
        V["plate"].append("</details></section>")

    if closed:
        V["plate"].append(f'<section id="closed"><details class="ghost"><summary>Finished '
                     f"and dropped &middot; {len(closed)}</summary><div class=\"stack quiet\">")
        V["plate"].extend(calmrow(w, cfg) for w in closed)
        V["plate"].append("</div></details></section>")

    hood_inbox = ""
    for name, tid, add in (("waiting.md", "waiting",
                            '<button class="addbutton needs-server" data-addkind="waiting">'
                            "+ Add someone</button>"),
                           ("inbox.md", "inbox", "")):
        import build as _B
        # Presenting: who she waits on and her raw captures stay off.
        text = "" if _B.PRESENTING else read(name)
        if tid == "inbox":
            # Under the hood since 28 Sep: Claude empties the inbox, and what
            # she sees of it is the receipt each capture gets. The raw file
            # stays readable there, for the times she wants to look.
            body = (MD.render(text, task_source=name, shift=1) if text.strip()
                    else '<p class="empty">Empty. Anything you save with the '
                         f"box lands here until {AG.short()} files it.</p>")
            hood_inbox = (
                '<details class="refblock hoodinbox" id="inbox"><summary>The raw '
                'inbox' + (f'<span class="reffresh">{text.count(chr(10) + "- ")} '
                           'lines</span>' if text.strip() else "")
                + f'</summary><div class="doc">{body}</div></details>')
            continue
        _ls = [ln.lstrip() for ln in text.split("\n")]
        n_owed = (max(0, sum(ln.startswith("|") for ln in _ls) - 2)   # header + rule
                  + sum(ln.startswith(("- ", "* ")) for ln in _ls))
        if tid == "waiting" and not n_owed:
            # Nothing owed: one faint line and the button, not a table of
            # column headers with no rows. The header's "3 waiting on others"
            # counts projects whose ball is with someone, so this line says
            # where those are rather than seeming to contradict it (28 Sep).
            n_theirs = len(b["theirs"])
            where = (f" The {n_theirs} project{'s' if n_theirs != 1 else ''}"
                     " waiting on someone "
                     + ("are" if n_theirs != 1 else "is")
                     + " in the lists above." if n_theirs else "")
            V["plate"].append(f'<section id="{tid}" class="waitempty">'
                              "<h2>Small things owed to you</h2>"
                              f'<p class="waitnone">None open.{where}</p>'
                              + add + "</section>")
        elif text.strip():
            V["plate"].append(f'<section id="{tid}" class="doc">'
                         + iso_prose(_mark_chase(
                             MD.render(text, task_source=name, shift=1), today))
                         + add
                         + "</section>")

    def _fresh(name):
        try:
            mt = os.path.getmtime(os.path.join(BRAIN, name))
            d = (datetime.now() - datetime.fromtimestamp(mt)).days
            return "today" if d == 0 else "yesterday" if d == 1 else f"{d}d ago"
        except Exception:
            return ""

    ref = []
    for name, tid, label in (("next.md", "next", f"{AG.short()}'s ranking, and why"),
                             ("synced.md", "synced", "What your project folders say"),
                             ("decisions.md", "decisions", "Decisions you have made")):
        text = read(name)
        import build as _B
        if _B.PRESENTING and name != "synced.md":
            continue        # presenting: her ranking and her decisions stay off
        if _B.PRESENTING:
            text = _B.present_synced(text)
        if text.strip():
            fr = _fresh(name)
            ref.append(f'<details class="refblock" id="{tid}"><summary>{label}'
                       + (f'<span class="reffresh">updated {fr}</span>' if fr else "")
                       + f'</summary><div class="doc">{MD.render(text, task_source=name, shift=1)}</div>'
                       "</details>")
    # Reference is the brain's memory, not her plate: under the hood.
    hood_ref = "".join(ref)
    # The foot of the plate: pages with no open work, the big questions, the
    # idea shelf, an audit per area.
    V["plate"].append(plate_foot(cfg, ws))
    return hood_inbox, hood_ref
