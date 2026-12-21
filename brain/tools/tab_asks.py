"""The page's questions: at most three a day, one tap each (8 Oct audit).

model.asks() decides what to ask and marks a guess only when it has a
reason on disk; serve.py ask_answer() does what the answer says. This file
only draws them, each as its own line in For you, like the questions in
questions.md: the question on the line, the reason and the buttons one
click down.
"""
from datetime import date, timedelta
import model as M
from build import _tid, e, tray_item

# One ranked list with the questions.md lines (17 Dec, loop plan 1.4): a need
# dated inside two weeks first, then what shapes this week's plan, then
# housekeeping; oldest first inside a rank. Three show.
RANKS = ("dated", "plan", "house")
SHOWN = 3
# A pile or a task a fortnight late is a dated need; a task planned three
# days running shapes the week; a front with nothing left is housekeeping,
# and so is checking the areas still fit a new phase.
ASK_RANK = {"pile": "dated", "late": "dated", "carry": "plan",
            "finished": "house", "phase": "house"}


def _rank_key(rank, asked):
    return (RANKS.index(rank) if rank in RANKS else 1, asked or "")


def order_entries(entries):
    """questions.md entries (questions.entries()) in the one list's order."""
    return sorted(entries, key=lambda x: _rank_key(x.get("rank"),
                                                   x.get("asked")))


def rank_items(items, today):
    """Tray items carrying `rank` and `asked`, in the list's order. The
    first three are shown; every dated one is shown even past three, so the
    fold's "none urgent" stays true. The rest carry `quiet`, which
    tray_card folds. A shown line gets today as its birthday, so the age
    fold cannot hide it."""
    out = sorted(items, key=lambda i: _rank_key(i.get("rank"), i.get("asked")))
    dated = sum(1 for i in out if i.get("rank") == "dated")
    for n, i in enumerate(out):
        if n < max(SHOWN, dated):
            i["born"] = i.get("born") or today
        else:
            i["quiet"] = True
    return out


def question_why(ent, live, today):
    """The one faint line under a question: its own reason, else for a
    question about a front, how many tasks it holds and the nearest date."""
    if (ent.get("why") or "").strip():
        return ent["why"].strip()
    front = (ent.get("front") or "").strip().lower()
    if not front:
        return ""
    w = next((w for w in live if w["name"].strip().lower() == front), None)
    if not w:
        return ""
    ts = [t for t in w["tasks"] if not t["done"] and not t.get("parked")
          and not t.get("dropped")]
    out = (f"{len(ts)} open task{'s' if len(ts) != 1 else ''}" if ts
           else "No open tasks")
    ahead = [t["due_days"] for t in ts if t.get("due_days") is not None
             and t["due_days"] >= 0]
    if ahead:
        from build import dayfirst
        out += ", one due " + dayfirst(
            (today + timedelta(days=min(ahead))).isoformat(), today)
    return out


def _title(q):
    """The line in For you, worded as the question it is."""
    if q["kind"] == "finished":
        return q["ws"] + ": finished?", ""
    if q["kind"] in ("pile", "phase"):
        return q["text"], ""
    if q["kind"] == "late":
        return q["text"] + ": still on?", ""
    if q["src"] == "today.md":
        return q["text"] + ": did you talk?", ""
    return q["text"], "keeps slipping"


def ask_items(live, cfg=None, today=None):
    """For you lines, one per question, most useful first."""
    out = []
    for q in M.asks(live, cfg):
        title, sub = _title(q)
        btns = "".join(
            f'<button class="mini{" primary" if a == q["guess"] else ""}"'
            f' data-askact="{e(a)}"'
            + (f' data-askgo="{e(q["go"][a])}"' if a in (q.get("go") or {}) else "")
            + (' title="The brain&rsquo;s guess"' if a == q["guess"] else "")
            + f">{e(label)}</button>"
            for a, label in q["buttons"])
        items = "".join(f"<li>{e(x)}</li>" for x in q.get("items") or [])
        body = (f'<div class="pqrow needs-server" data-qid="{e(q["qid"])}">'
                f'<p class="pqwhy">{e(q["why"])}</p>'
                + (f'<ul class="pqlist">{items}</ul>' if items else "")
                + f'{btns}'
                '<span class="mshelp pq-help"></span></div>')
        it = tray_item(_tid("ask", q["qid"]), "answer", title, body, sub=sub)
        it["rank"] = ASK_RANK.get(q["kind"], "plan")
        it["asked"] = (today or date.today()).isoformat()
        out.append(it)
    return out
