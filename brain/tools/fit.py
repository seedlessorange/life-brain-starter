#!/usr/bin/env python3
"""What someone already asks AI for, again and again: the chat half of
"Fit it to you" (Make it yours, 26 Oct 2026).

    python3 brain/tools/fit.py find              which chat histories it can see
    python3 brain/tools/fit.py sift [--days 365] [PATH ...]   read them, write the digest
    python3 brain/tools/fit.py status            the digest and the last fit, as JSON
    python3 brain/tools/fit.py clear             forget the digest

Her ask: "asking for the claude or ai chats to see what they are already
using ai for repeatedly". Three sources, all read where they already are:

- a claude.ai export (Settings, Privacy, Export data): a zip or folder in
  Downloads or on the Desktop holding conversations.json;
- a ChatGPT export (Settings, Data controls, Export data): the same file
  name, another shape;
- Claude Code on this Mac: the interactive sessions corrections.py already
  reads (~/.claude/projects, and the page's own conversations), never a run
  the brain launched, never the journal.

Plain code, no model. From each conversation it keeps the title, the
opening ask (200 characters, cleaned) and the date; from Claude Code, the
slash commands typed too. It counts which words come back across many
weeks, and when in the week AI gets used, and writes that to
brain/mine/fit-digest.md: kept on this Mac (git ignores it), private to
every run nobody watches (privacy.FLOOR_PATHS), replaced by the next sift,
and gone with `clear`. A conversation whose title or opening touches
health, money details, relationships or a password is counted and never
shown. A file whose name the confidential guard blocks (config
`school.confidential`) is never opened. The digest is then read in a
conversation the person is in (.claude/commands/fit.md), which proposes
runs, rules and switches for them to accept one by one.
"""
import json
import os
import re
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(HERE)
DIGEST = os.path.join(BRAIN, "mine", "fit-digest.md")
FITLOG = os.path.join(BRAIN, "mine", "fit.md")
LOOK_IN = ("~/Downloads", "~/Desktop", "~/Documents")
ZIP_CAP = 2_000_000_000          # bytes: a bigger zip is not an export
JSON_CAP = 1_500_000_000         # bytes of conversations.json read into memory
SAMPLE = 150                     # opening asks shown, newest first
DIGEST_CAP = 40_000              # characters

# Held back: counted, never shown. A rough net on purpose, in English and
# French; the conversation that reads the digest keeps the same line.
SENSITIVE = re.compile(
    r"\b(health|medical|medic|doctor|m[ée]decin|symptom|diagnos|therap|psych|"
    r"depress|anxi|medication|m[ée]dicament|pregnan|enceinte|fertil|sex|"
    r"dating|tinder|hinge|bumble|breakup|rupture|divorce|password|mot de passe|"
    r"passport|passeport|iban|bank account|compte bancaire|salary|salaire|"
    r"debt|dette|lawsuit|proc[èe]s|police|addiction|alcohol|alcool|weight loss|"
    r"perte de poids)", re.I)

STOP = set("""a an and are as at be but by can could do does for from had has have
how i if in into is it its just me my of on or our please should so than that the
their them then there these they this to up us was we what when where which who why
will with would you your yes no not can't don't i'm it's let's make help need want
like get give use using write create also more some any about one two new very
le la les un une des du de et est pour pas sur dans avec que qui en au aux ce cette
mon ma mes ton ta tes son sa ses nous vous ils elles je tu il elle on se ne plus
peux peut faire fais fait comment quoi est-ce merci stp svp bonjour hello hi hey ok
okay thanks thank claude chatgpt gpt ai can you could you all here now still
out think know really thing things lets let's look see go going got been being
well right much many even only same other another each every way something
did done said tell show give take put keep try trying something anything
voici voilà ça cela avoir être aussi bien très tout tous toute comme mais donc""".split())
WORD = re.compile(r"[a-zà-ÿ][a-zà-ÿ'-]{2,}", re.I)


# ── finding them ──────────────────────────────────────────────────────────

def _blocked(name):
    """The confidential guard, on the name alone (CLAUDE.md, school.py)."""
    try:
        import school
        return bool(school.is_confidential(name))
    except Exception:                                   # noqa: BLE001
        pats = ("nda", "confidential", "patent", "unpublished")
        low = name.lower()
        return any(p in low for p in pats)


def _kind_of(first):
    if isinstance(first, dict):
        if "chat_messages" in first:
            return "claude.ai"
        if "mapping" in first:
            return "ChatGPT"
    return None


def _peek(fh):
    """The kind of a conversations.json from its first few kilobytes."""
    head = fh.read(20000)
    if isinstance(head, bytes):
        head = head.decode("utf-8", "replace")
    if '"chat_messages"' in head:
        return "claude.ai"
    if '"mapping"' in head:
        return "ChatGPT"
    return None


def find(extra=()):
    """Every export in reach: [{path, inner, kind, size, when}]. `inner` is
    the conversations.json path inside a zip, or "" for a plain file."""
    out, seen = [], set()
    places = [os.path.expanduser(p) for p in LOOK_IN] + [
        os.path.expanduser(p) for p in extra]
    for base in places:
        cands = []
        if os.path.isfile(base):
            cands = [base]
        elif os.path.isdir(base):
            for root, dirs, files in os.walk(base):
                depth = root[len(base):].count(os.sep)
                if depth >= 2:
                    dirs[:] = []
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                cands += [os.path.join(root, f) for f in files
                          if f.lower().endswith(".zip") or f == "conversations.json"]
        for p in cands:
            rp = os.path.realpath(p)
            if rp in seen or _blocked(os.path.basename(p)):
                continue
            seen.add(rp)
            try:
                st = os.stat(p)
            except OSError:
                continue
            kind, inner = None, ""
            try:
                if p.lower().endswith(".zip"):
                    if st.st_size > ZIP_CAP:
                        continue
                    with zipfile.ZipFile(p) as z:
                        names = [n for n in z.namelist()
                                 if os.path.basename(n) == "conversations.json"]
                        if not names:
                            continue
                        inner = names[0]
                        if z.getinfo(inner).file_size > JSON_CAP:
                            continue
                        with z.open(inner) as fh:
                            kind = _peek(fh)
                else:
                    if st.st_size > JSON_CAP:
                        continue
                    with open(p, encoding="utf-8", errors="replace") as fh:
                        kind = _peek(fh)
            except (OSError, zipfile.BadZipFile, KeyError, RuntimeError):
                continue
            if kind:
                out.append({"path": p, "inner": inner, "kind": kind,
                            "size": st.st_size,
                            "when": datetime.fromtimestamp(st.st_mtime)})
    out.sort(key=lambda x: x["when"], reverse=True)
    return out


# ── reading them ──────────────────────────────────────────────────────────

def _load(exp):
    if exp["inner"]:
        with zipfile.ZipFile(exp["path"]) as z, z.open(exp["inner"]) as fh:
            return json.load(fh)
    with open(exp["path"], encoding="utf-8") as fh:
        return json.load(fh)


# What the page wraps round a spoken turn: the person's words follow it.
VOICE_WRAP = re.compile(r"^Said out loud to the voice.*?(?:What I said:|write the "
                        r"spelling found there\.)\s*", re.S)


def _clean(text):
    try:
        import corrections
        text = corrections.clean(text) or ""
    except Exception:                                   # noqa: BLE001
        pass
    text = VOICE_WRAP.sub("", str(text or "").strip())
    text = re.sub(r"\[link\]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _when(v):
    if isinstance(v, (int, float)):
        try:
            return datetime.fromtimestamp(v)
        except (OverflowError, OSError, ValueError):
            return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
    except ValueError:
        return None


def _naive(d):
    """Every date as local time without a zone, so all sources sort together."""
    return d.astimezone().replace(tzinfo=None) if d and d.tzinfo else d


def read_claude_ai(data):
    for c in data if isinstance(data, list) else []:
        if not isinstance(c, dict):
            continue
        first = next((m for m in c.get("chat_messages") or []
                      if isinstance(m, dict) and m.get("sender") == "human"), None)
        text = ""
        if first:
            text = first.get("text") or " ".join(
                b.get("text", "") for b in first.get("content") or []
                if isinstance(b, dict) and b.get("type") == "text")
        when = _when((first or {}).get("created_at") or c.get("created_at"))
        if when:
            yield {"src": "claude.ai", "when": when, "title": (c.get("name") or "").strip(),
                   "ask": _clean(text)[:200], "where": ""}


def read_chatgpt(data):
    for c in data if isinstance(data, list) else []:
        if not isinstance(c, dict):
            continue
        users = []
        for node in (c.get("mapping") or {}).values():
            m = (node or {}).get("message") or {}
            if ((m.get("author") or {}).get("role") == "user"
                    and (m.get("content") or {}).get("content_type") == "text"):
                users.append(m)
        users.sort(key=lambda m: m.get("create_time") or 0)
        first = users[0] if users else {}
        parts = (first.get("content") or {}).get("parts") or []
        text = " ".join(p for p in parts if isinstance(p, str))
        when = _when(first.get("create_time") or c.get("create_time"))
        if when:
            yield {"src": "ChatGPT", "when": when, "title": (c.get("title") or "").strip(),
                   "ask": _clean(text)[:200], "where": ""}


COMMAND = re.compile(r"<command-name>(/[\w:.-]+)</command-name>")
# Claude Code's own housekeeping, not work someone repeats.
BUILTIN = set("""/model /compact /clear /config /login /logout /resume /exit /help
/cost /status /init /memory /permissions /mcp /fast /rewind /context /agents
/hooks /ide /doctor /export /add-dir /usage /plugin /plugins /theme /vim
/terminal-setup /release-notes /bug /feedback /upgrade /statusline /output-style
/privacy-settings /todos /bashes /security-review /review /pr-comments
/install-github-app /migrate-installer /keybindings""".split())


def read_claude_code(since):
    """Openers of her interactive sessions, through corrections.py's reader
    (launched runs and the journal never count), and the slash commands
    typed in them."""
    import glob
    import corrections as C
    items, cmds = [], Counter()
    cut = since.timestamp()
    for path in glob.glob(os.path.join(C.PROJECTS, "*", "*.jsonl")):
        try:
            if os.path.getmtime(path) < cut:
                continue
            s = C.read_code_session(path)
        except OSError:
            continue
        if not s:
            continue
        first = s["msgs"][0]
        items.append({"src": "Claude Code", "when": _naive(first["when"]), "title": "",
                      "ask": _clean(first["text"])[:200], "where": s.get("project") or ""})
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if '"type":"user"' in line and "<command-name>" in line:
                        cmds.update(c for c in COMMAND.findall(line)
                                    if c not in BUILTIN)
        except OSError:
            pass
    for path in glob.glob(os.path.join(C.PAGE_SESSIONS, "*.json")):
        try:
            if os.path.getmtime(path) < cut:
                continue
            s = C.read_page_session(path)
        except OSError:
            continue
        if s:
            items.append({"src": "the brain's page", "when": _naive(s["msgs"][0]["when"]),
                          "title": "", "ask": _clean(s["msgs"][0]["text"])[:200],
                          "where": ""})
    return items, cmds


# ── the digest ────────────────────────────────────────────────────────────

def _words(it):
    text = it["title"] or " ".join(it["ask"].split()[:14])
    return {w.lower().strip("'-") for w in WORD.findall(text)} - STOP


def _week(d):
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def digest(items, cmds, sources, held):
    items = [dict(i, when=_naive(i["when"])) for i in items if i["ask"] or i["title"]]
    items.sort(key=lambda i: i["when"], reverse=True)
    groups = defaultdict(lambda: {"n": 0, "weeks": set(), "ex": []})
    for it in items:
        for w in _words(it):
            g = groups[w]
            g["n"] += 1
            g["weeks"].add(_week(it["when"]))
            if len(g["ex"]) < 3:
                g["ex"].append(it["title"] or it["ask"][:70])
    back = sorted(((w, g) for w, g in groups.items()
                   if g["n"] >= 3 and len(g["weeks"]) >= 3),
                  key=lambda x: (-len(x[1]["weeks"]), -x[1]["n"]))[:35]
    days = Counter(i["when"].strftime("%a") for i in items)
    parts = Counter(("night" if h < 6 else "morning" if h < 12 else
                     "afternoon" if h < 18 else "evening")
                    for h in (i["when"].hour for i in items))
    total = len(items) or 1
    lines = [f"# What you ask AI for, sifted {datetime.now():%Y-%m-%d}", ""]
    lines.append("Read on this Mac by plain code. It holds titles and opening "
                 "lines only, is kept off git and out of every run nobody "
                 "watches, and is replaced by the next sift.")
    lines.append("")
    lines.append("## Sources")
    for s in sources:
        lines.append(f"- {s}")
    if held:
        lines.append(f"- Held back: {held} conversations about health, money "
                     "details, relationships or passwords, counted and not shown.")
    lines += ["", "## Asks that come back",
              "Words in titles and opening asks, by how many different weeks they "
              "came up in.", ""]
    for w, g in back:
        ex = "; ".join(f"“{x}”" for x in g["ex"])
        lines.append(f"- **{w}**: {g['n']} conversations over {len(g['weeks'])} "
                     f"weeks. For example {ex}")
    if not back:
        lines.append("- Nothing comes back often enough to count yet.")
    lines += ["", "## When you use it", ""]
    lines.append("- Days: " + ", ".join(
        f"{d} {round(100 * days[d] / total)}%" for d in
        ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")))
    lines.append("- Time of day: " + ", ".join(
        f"{p} {round(100 * parts[p] / total)}%" for p in
        ("morning", "afternoon", "evening", "night")))
    if cmds:
        lines += ["", "## Commands typed in Claude Code", ""]
        lines.append(", ".join(f"{c} {n}" for c, n in cmds.most_common(20)))
    lines += ["", f"## The latest {min(SAMPLE, len(items))} opening asks", ""]
    head = "\n".join(lines)
    out = [head]
    size = len(head)
    for it in items[:SAMPLE]:
        where = f" ({it['where']})" if it["where"] else ""
        t = f"{it['title']}: " if it["title"] else ""
        ln = (f"- {it['when']:%Y-%m-%d} {it['src']}{where}. {t}"
              f"{it['ask'][:160]}")
        if size + len(ln) > DIGEST_CAP:
            break
        out.append(ln)
        size += len(ln) + 1
    return "\n".join(out) + "\n"


def sift(days=365, extra=()):
    """Read every source, write the digest. Returns a summary for the page."""
    since = datetime.now() - timedelta(days=days)
    items, sources, held, cmds = [], [], 0, Counter()
    for exp in find(extra):
        try:
            data = _load(exp)
        except (OSError, ValueError, MemoryError, zipfile.BadZipFile) as exc:
            sources.append(f"{exp['kind']} export, {os.path.basename(exp['path'])}: "
                           f"couldn't be read ({type(exc).__name__})")
            continue
        got = list(read_claude_ai(data) if exp["kind"] == "claude.ai"
                   else read_chatgpt(data))
        del data
        got = [g for g in got if _naive(g["when"]) >= since]
        keep = [g for g in got if not SENSITIVE.search(g["title"] + " " + g["ask"])]
        held += len(got) - len(keep)
        if got:
            span = f"{min(g['when'] for g in got):%b %Y} to {max(g['when'] for g in got):%b %Y}"
            sources.append(f"{exp['kind']} export ({os.path.basename(exp['path'])}): "
                           f"{len(got)} conversations, {span}")
        items += keep
    try:
        code, cmds = read_claude_code(since)
    except Exception as exc:                            # noqa: BLE001
        code = []
        sources.append(f"Claude Code on this Mac: couldn't be read ({type(exc).__name__})")
    code = [c for c in code if c["when"] and c["when"] >= since]
    if code:
        keep = [g for g in code if not SENSITIVE.search(g["ask"])]
        held += len(code) - len(keep)
        sources.append(f"Claude Code and the brain's page on this Mac: {len(code)} "
                       f"conversations you started, last {days} days")
        items += keep
    if not items:
        raise ValueError("no chat history found: put a claude.ai or ChatGPT "
                         "export in Downloads, or use Claude Code on this Mac first")
    text = digest(items, cmds, sources, held)
    os.makedirs(os.path.dirname(DIGEST), exist_ok=True)
    tmp = DIGEST + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, DIGEST)
    return {"path": os.path.relpath(DIGEST, os.path.dirname(BRAIN)),
            "conversations": len(items), "held": held, "sources": sources}


def status():
    out = {"digest": None, "fitted": None}
    try:
        with open(DIGEST, encoding="utf-8") as f:
            head = f.readline()
        m = re.search(r"sifted (\d{4}-\d{2}-\d{2})", head)
        out["digest"] = m.group(1) if m else "yes"
    except OSError:
        pass
    try:
        with open(FITLOG, encoding="utf-8") as f:
            dates = re.findall(r"^## (\d{4}-\d{2}-\d{2})", f.read(), re.M)
        out["fitted"] = max(dates) if dates else None
    except OSError:
        pass
    return out


def clear():
    try:
        os.remove(DIGEST)
        return True
    except FileNotFoundError:
        return False


def main(argv):
    cmd = argv[0] if argv else ""
    if cmd == "find":
        exps = find(argv[1:])
        for x in exps:
            print(f"{x['kind']}: {x['path']}" + (f" ({x['inner']})" if x["inner"] else "")
                  + f", {x['size'] // 1_000_000} MB, {x['when']:%d %b %Y}")
        if not exps:
            print("No claude.ai or ChatGPT export found in Downloads, Desktop "
                  "or Documents. Claude Code's own history is read anyway.")
        return 0
    if cmd == "sift":
        days, extra, args = 365, [], argv[1:]
        while args:
            a = args.pop(0)
            if a == "--days" and args:
                days = int(args.pop(0))
            elif not a.startswith("--"):
                extra.append(a)
        r = sift(days, extra)
        print(json.dumps(r, ensure_ascii=False) if "--json" in argv else
              f"Sifted {r['conversations']} conversations into {r['path']}"
              + (f"; held back {r['held']}" if r["held"] else ""))
        return 0
    if cmd == "status":
        print(json.dumps(status()))
        return 0
    if cmd == "clear":
        print("forgotten" if clear() else "there was nothing to forget")
        return 0
    print(__doc__.split("Her ask")[0].strip())
    return 2


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    sys.exit(main(sys.argv[1:]))
