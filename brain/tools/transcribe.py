#!/usr/bin/env python3
"""Recordings become project updates.

The loop this replaces, by hand, every time: copy the file path into a
shell script, edit the language and the prompt, run it, wait, find the
.txt, read it, and type the to-do list it implies into the right place.

Here: pick a recording, say which room it belongs to, and the brain does
the rest — converts, transcribes locally (mlx_whisper on the Mac's own
GPU, nothing uploaded), files the transcript into brain/transcripts/,
and queues Claude to turn what was said into that project's tasks.

    python3 brain/tools/transcribe.py --list
    python3 brain/tools/transcribe.py "~/Downloads/Voice 260815.m4a" \
        --room renovation --language fr

Flag names have shifted between mlx_whisper releases, so the quality
flags are probed against --help and only passed if this build advertises
them (the lesson from her own script — a hard-coded flag list fails on
upgrade, and the failure looks like a transcription bug).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(HERE)
OUT = os.path.join(BRAIN, "transcripts")
LEDGER = os.path.join(BRAIN, ".transcribed.json")
AUDIO_EXT = (".m4a", ".mp3", ".wav", ".mp4", ".aac", ".m4b", ".mov", ".opus")
MODEL = "mlx-community/whisper-large-v3-mlx"

# Where recordings land. Configurable (config.json "recordings"), because
# hers arrive via Downloads today and a synced Drive folder tomorrow.
DEFAULT_DIRS = ["~/Downloads"]


def _cfg():
    try:
        with open(os.path.join(BRAIN, "config.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def watch_dirs():
    d = _cfg().get("recordings") or DEFAULT_DIRS
    if isinstance(d, str):
        d = [d]
    return [os.path.expanduser(x) for x in d]


def _ledger():
    try:
        with open(LEDGER, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _remember(src, out_name):
    led = _ledger()
    led[os.path.abspath(src)] = {"transcript": out_name,
                                 "at": datetime.now().isoformat(timespec="seconds")}
    tmp = LEDGER + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(led, f, indent=2)
    os.replace(tmp, LEDGER)


def duration_min(path):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                            "format=duration", "-of", "csv=p=0", path],
                           capture_output=True, text=True, timeout=30)
        return round(float(r.stdout.strip()) / 60, 1)
    except Exception:
        return None


def recordings():
    """Every audio file in the watched folders, newest first, each saying
    whether it has already been through here."""
    led, out = _ledger(), []
    lens, seen = _lengths(), {}
    for d in watch_dirs():
        if not os.path.isdir(d):
            continue
        for fn in os.listdir(d):
            if not fn.lower().endswith(AUDIO_EXT) or fn.startswith("."):
                continue
            p = os.path.join(d, fn)
            try:
                st = os.stat(p)
            except OSError:
                continue
            # A recording's length never changes, and asking ffprobe for
            # every file on every page build was most of a second.
            sig = [st.st_mtime_ns, st.st_size]
            hit = lens.get(p)
            if hit and hit[:2] == sig:
                mins = hit[2]
            else:
                mins = duration_min(p)
            if mins is not None:
                seen[p] = sig + [mins]
            # Anything under a minute is a sound effect or a mascot clip,
            # not a conversation worth 20 minutes of GPU.
            if mins is not None and mins < 1:
                continue
            done = led.get(os.path.abspath(p))
            out.append({"path": p, "name": fn, "mb": round(st.st_size / 1e6, 1),
                        "when": datetime.fromtimestamp(st.st_mtime)
                                        .strftime("%Y-%m-%d %H:%M"),
                        "mtime": st.st_mtime,
                        "minutes": mins,
                        "done": bool(done),
                        "transcript": (done or {}).get("transcript", "")})
    if seen != lens:
        _save_lengths(seen)
    out.sort(key=lambda x: x["mtime"], reverse=True)
    return out


LENGTHS = os.path.join(BRAIN, ".transcribe-lengths.json")


def _lengths():
    """path -> [mtime_ns, size, minutes] from the last scan."""
    try:
        with open(LENGTHS, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_lengths(d):
    try:
        tmp = LENGTHS + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, LENGTHS)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# The twice-daily pass: new recordings become transcripts and queued asks,
# unattended. serve.py runs it on a timer (it holds the Full Disk Access
# Voice Memos needs); nothing here sends anything or leaves the Mac.

VOICE_MEMOS = "~/Library/Group Containers/group.com.apple.VoiceMemos.shared/Recordings"
AUTO_STATE = os.path.join(BRAIN, ".recordings-auto.json")
AUTO_DEFAULTS = {
    "on": False,
    "times": ["12:30", "19:30"],
    "voice_memos": True,
    "since": "",           # nothing older: switching on never eats a backlog
    "max_files": 4,        # per pass; the rest waits for the next one
    "max_minutes": 150,    # of audio per pass, so the GPU is not held all day
    "long_minutes": 25,    # from here a recording is a meeting, not a note
}


def auto_cfg(cfg=None):
    c = dict(AUTO_DEFAULTS)
    c.update((cfg or _cfg()).get("recordings_auto") or {})
    return c


def auto_dirs(ac=None):
    ac = ac or auto_cfg()
    dirs = watch_dirs()
    vm = os.path.expanduser(VOICE_MEMOS)
    if ac.get("voice_memos") and sys.platform == "darwin" and vm not in dirs:
        dirs.append(vm)
    return dirs


def _memo_titles(folder):
    """Voice Memos names its files by timestamp; the title she typed lives in
    the app's own index. Read-only and best effort: without it the file name
    stands in, and the confidential check sees only that."""
    db = os.path.join(folder, "CloudRecordings.db")
    if not os.path.exists(db):
        return {}
    import sqlite3
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True)
        try:
            rows = con.execute(
                "SELECT ZPATH, ZCUSTOMLABEL FROM ZCLOUDRECORDING").fetchall()
        finally:
            con.close()
    except Exception:
        return {}
    return {os.path.basename(p): t.strip() for p, t in rows
            if p and isinstance(t, str) and t.strip()}


def auto_candidates(ac=None, now=None):
    """New recordings the pass may take, oldest first, and the folders it
    could not read (Voice Memos without Full Disk Access)."""
    import school
    ac = ac or auto_cfg()
    now = now or time.time()
    try:
        cutoff = (datetime.fromisoformat(ac["since"]).timestamp()
                  if ac.get("since") else now - 86400)
    except ValueError:
        cutoff = now - 86400
    led, found, blocked = _ledger(), [], []
    vm = os.path.expanduser(VOICE_MEMOS)
    for d in auto_dirs(ac):
        if not os.path.isdir(d):
            continue
        try:
            names = os.listdir(d)
        except OSError:
            blocked.append(d)
            continue
        titles = _memo_titles(d) if d == vm else {}
        for fn in names:
            if not fn.lower().endswith(AUDIO_EXT) or fn.startswith("."):
                continue
            p = os.path.join(d, fn)
            if os.path.abspath(p) in led:
                continue
            try:
                st = os.stat(p)
            except OSError:
                continue
            # Before the pass was switched on, or still being recorded.
            if st.st_mtime < cutoff or now - st.st_mtime < 300:
                continue
            title = titles.get(fn, "")
            if school.is_confidential(fn) or school.is_confidential(title):
                continue
            found.append({"path": p, "title": title, "mtime": st.st_mtime})
    found.sort(key=lambda r: r["mtime"])
    return found, blocked


def _auto_state():
    try:
        with open(AUTO_STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def auto_due(ac=None, now=None):
    """Has a scheduled time passed since the last pass? A slot missed while
    the Mac slept runs once on waking, not once per slot missed."""
    ac = ac or auto_cfg()
    if not ac.get("on"):
        return False
    now = now or datetime.now()
    try:
        last = datetime.fromisoformat(_auto_state().get("at") or "")
    except ValueError:
        last = None
    slots = []
    for t in ac.get("times") or []:
        try:
            hh, mm = (int(x) for x in str(t).split(":"))
            s = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        except ValueError:
            continue
        slots.append(s if s <= now else s - timedelta(days=1))
    return bool(slots) and (last is None or last < max(slots))


def auto_run(queue, say=print):
    """One pass: transcribe what is new, locally, and queue each transcript
    for Claude to file — a short note sorted like a dump, a long recording
    worked like a meeting. `queue(text, mode)` is serve.py's queue_request.
    One bad file never stops the pass; the summary says what happened."""
    ac = auto_cfg()
    todo, blocked = auto_candidates(ac)
    done, failed, minutes = [], [], 0.0
    for r in todo:
        if len(done) >= int(ac["max_files"]) or minutes >= float(ac["max_minutes"]):
            break
        name_in = os.path.basename(r["path"])
        mins = duration_min(r["path"])
        if mins is not None and mins < 1:
            _remember(r["path"], "")      # a sound effect; never look again
            continue
        # Made during a class on her calendar: it is that class, named
        # for it, and read as a lecture rather than a meeting.
        cls = None
        try:
            import school
            cls = school.class_at(recorded_at(r["path"], mins), mins or 0)
        except Exception:                                # noqa: BLE001
            cls = None
        title, extra = r["title"], None
        if cls:
            title = title or "%s, %s" % (
                cls["short"], cls["start"].strftime("%-d %b %H:%M"))
            extra = {"class": cls["course"],
                     "session": cls["start"].strftime("%Y-%m-%d %H:%M")}
        try:
            dest = transcribe(r["path"], language="", title=title,
                              progress=say, extra=extra)
        except Exception as exc:
            failed.append(f"{name_in}: {exc}")
            continue
        name = os.path.basename(dest)
        long = (mins or 0) >= float(ac["long_minutes"])
        if cls:
            queue(lecture_ask_text(name, cls), "just-do-it")
            kind = "class"
        else:
            queue(ask_text(name) if long else dump_ask_text(name),
                  "just-do-it" if long else "dump")
            kind = "meeting" if long else "note"
        done.append({"transcript": name, "minutes": mins, "as": kind})
        minutes += mins or 0
    summary = {"at": datetime.now().isoformat(timespec="seconds"),
               "transcribed": done, "failed": failed, "blocked": blocked,
               "waiting": max(len(todo) - len(done) - len(failed), 0)}
    try:
        tmp = AUTO_STATE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=1)
        os.replace(tmp, AUTO_STATE)
    except OSError:
        pass
    return summary


def _bin(name):
    """mlx_whisper often lives in a conda env that isn't on the server's
    PATH — look there too rather than failing with 'not found'."""
    p = shutil.which(name)
    if p:
        return p
    for c in (os.path.expanduser(f"~/miniconda3/bin/{name}"),
              os.path.expanduser(f"~/anaconda3/bin/{name}"),
              f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}"):
        if os.path.exists(c):
            return c
    return ""


# The alphabets of the languages not written in Latin letters. A language
# missing here is read as Latin, which only ever keeps more text.
SCRIPTS = {"ru": "CYRILLIC", "uk": "CYRILLIC", "be": "CYRILLIC",
           "bg": "CYRILLIC", "sr": "CYRILLIC", "mk": "CYRILLIC",
           "kk": "CYRILLIC", "mn": "CYRILLIC", "el": "GREEK",
           "ar": "ARABIC", "fa": "ARABIC", "ur": "ARABIC", "he": "HEBREW",
           "yi": "HEBREW", "zh": "CJK", "ja": "CJK HIRAGANA KATAKANA",
           "ko": "HANGUL", "hi": "DEVANAGARI", "mr": "DEVANAGARI",
           "ne": "DEVANAGARI", "bn": "BENGALI", "ta": "TAMIL", "th": "Micah",
           "ka": "GEORGIAN", "hy": "ARMENIAN"}
# Alphabets with no language above count too: Telugu, Khmer and Ethiopic
# got through when only the listed ones did (9 Oct audit).
_FOREIGN = {s for v in SCRIPTS.values() for s in v.split()} | {
    "TELUGU", "KANNADA", "MALAYALAM", "GUJARATI", "GURMUKHI", "ORIYA",
    "SINHALA", "LAO", "TIBETAN", "MYANMAR", "KHMER", "ETHIOPIC", "SYRIAC",
    "THAANA", "MONGOLIAN", "YI", "BOPOMOFO", "CHEROKEE", "CANADIAN", "RUNIC",
    "OGHAM", "NKO", "TIFINAGH", "JAVANESE", "BALINESE", "SUNDANESE",
    "SAMARITAN", "COPTIC", "GLAGOLITIC", "VAI", "BAMUM"}


def _script(ch):
    """The alphabet a letter belongs to, by its Unicode name: "HALFWIDTH
    KATAKANA LETTER A" is Katakana, not "HALFWIDTH"."""
    try:
        words = unicodedata.name(ch).split()
    except ValueError:
        return ""
    if words[0] in ("HALFWIDTH", "FULLWIDTH") and len(words) > 1:
        return words[1]
    return words[0]


def languages():
    """The owner's languages, config voice.languages: en, fr and es when
    unset; an empty list lets any language through."""
    try:
        with open(os.path.join(BRAIN, "config.json"), encoding="utf-8") as f:
            langs = ((json.load(f) or {}).get("voice") or {}).get("languages")
    except Exception:
        langs = None
    return [str(x).lower() for x in (["en", "fr", "es"] if langs is None
                                     else langs)]


def drop_foreign(text, langs=None):
    """Text without the words written in an alphabet none of her languages
    use. Whisper turns noise and silence into Russian (a word on repeat, a
    film's subtitle credit), and a line of Cyrillic on screen makes people
    think the computer was hacked (her ask, 9 Oct 2026). Line by line, so a
    transcript keeps its shape; a line left with no letters goes."""
    langs = languages() if langs is None else langs
    if not langs or not text:
        return text
    ok = {s for code in langs for s in SCRIPTS.get(code, "").split()}

    bad = _FOREIGN - ok

    def foreign(word):
        greek = 0
        for ch in word:
            if ch.isalpha():
                sc = _script(ch)
                if sc == "GREEK" and sc in bad:
                    greek += 1      # one Greek letter is maths: μ, π, Δx
                elif sc in bad:
                    return True
        return greek > 1

    out = []
    for line in text.split("\n"):
        words = line.split()
        if not any(foreign(w) for w in words):
            out.append(line)
            continue
        kept = " ".join(w for w in words if not foreign(w))
        if any(ch.isalpha() for ch in kept):
            out.append(kept)
    return "\n".join(out).strip() if out else ""


def _quality_flags(exe):
    """Only the flags this build advertises. Each one is here to stop a
    known failure: a hallucinated loop seeding the next window, a
    repetitive window surviving, silence being read as speech."""
    try:
        helptext = subprocess.run([exe, "--help"], capture_output=True,
                                  text=True, timeout=60).stdout
    except Exception:
        helptext = ""
    want = [("--condition-on-previous-text", "False"),
            ("--compression-ratio-threshold", "2.2"),
            ("--no-speech-threshold", "0.5"),
            ("--logprob-threshold", "-1.0"),
            ("--word-timestamps", "True"),
            ("--hallucination-silence-threshold", "2.0")]
    flags = []
    for name, val in want:
        if name in helptext:
            flags += [name, val]
    return flags


def slug(s, n=48):
    s = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")
    return (s[:n].rstrip("-") or "recording")


def whisper_busy():
    """True when a transcription is already running — hers from a terminal
    or the brain's own. Two whisper runs share one GPU and both crawl, so
    the brain waits rather than competing with a job she started."""
    try:
        r = subprocess.run(["pgrep", "-f", "mlx_whisper"],
                           capture_output=True, text=True, timeout=10)
        pids = [p for p in r.stdout.split() if p.strip()
                and p.strip() != str(os.getpid())]
        return bool(pids)
    except Exception:
        return False


def existing_transcripts():
    """Transcripts already produced outside the brain — her own script's
    output. Adopting one costs nothing and skips a 20-minute re-run."""
    # A whisper run leaves .txt/.vtt/.srt of the SAME conversation; she wants
    # one row per recording, and the plain text is the one to read.
    best, roots = {}, [os.path.expanduser(d) for d in
                       (list(watch_dirs()) + ["~/Downloads", "~/Documents"])]
    rank = {".txt": 0, ".vtt": 1, ".srt": 2}
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            if dirpath.count(os.sep) - root.count(os.sep) > 3:
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for fn in filenames:
                if not fn.lower().endswith((".txt", ".vtt", ".srt")):
                    continue
                p = os.path.join(dirpath, fn)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                if st.st_size < 2000:          # too small to be a conversation
                    continue
                # a transcript, not a README: mostly prose, and sitting in a
                # folder whose name says what it is
                hay = (dirpath + "/" + fn).lower()
                if not any(k in hay for k in ("transcript", "whisper", "voice",
                                              "recording", "audio")):
                    continue
                stem, ext = os.path.splitext(fn)
                key = (dirpath, stem)
                if key in best and rank.get(ext.lower(), 9) >= best[key][0]:
                    continue
                folder = os.path.basename(dirpath)
                # "audio_16k" says nothing; the folder is the real name
                label = folder if stem.lower().startswith(
                    ("audio", "out", "full", "transcript")) else stem
                best[key] = (rank.get(ext.lower(), 9),
                             {"path": p, "name": fn, "folder": folder,
                              "label": label,
                              "kb": round(st.st_size / 1000),
                              "mtime": st.st_mtime,
                              "when": datetime.fromtimestamp(st.st_mtime)
                                              .strftime("%Y-%m-%d %H:%M")})
    out = [v[1] for v in best.values()]
    out.sort(key=lambda x: x["mtime"], reverse=True)
    return out[:12]


def adopt(src, room="", language="fr"):
    """File a transcript that already exists into the brain, unchanged."""
    src = os.path.expanduser(src)
    with open(src, encoding="utf-8", errors="replace") as f:
        body = f.read().strip()
    if not body:
        raise ValueError("that file is empty")
    os.makedirs(OUT, exist_ok=True)
    stem = os.path.basename(os.path.dirname(src)) or "transcript"
    if os.path.splitext(os.path.basename(src))[0].lower() not in ("out", "full",
                                                                 "audio", "transcript"):
        stem = os.path.splitext(os.path.basename(src))[0]
    name = f"{date.today().isoformat()}-{slug(stem)}.md"
    dest = os.path.join(OUT, name)
    head = ["---", f"source: {src}",
            f"filed: {datetime.now().isoformat(timespec='minutes')}",
            f"language: {language}", "transcribed-by: her own whisper run"]
    if room:
        head.append(f"room: {room}")
    for k, v in (extra or {}).items():
        head.append(f"{k}: {v}")
    head += ["---", "", f"# {stem}", "",
             "*Transcribed on this Mac before it got here. Raw.*", "",
             body, ""]
    tmp = dest + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(head))
    os.replace(tmp, dest)
    _remember(src, name)
    return dest


def transcribe(src, language="fr", prompt="", room="", model=MODEL,
               progress=None, title="", extra=None):
    """Convert → transcribe → file. Returns the transcript's path.
    `progress` is called with short human sentences as it goes. `language`
    empty lets whisper detect it; `title` names the transcript when the file
    name is only a timestamp (Voice Memos)."""
    def say(msg):
        if progress:
            progress(msg)

    src = os.path.expanduser(src)
    if not os.path.exists(src):
        raise FileNotFoundError(f"no recording at {src}")

    # Two local engines, one output. mlx_whisper (the Mac's own GPU) wins
    # where it exists; faster-whisper covers every other machine — CPU works,
    # an NVIDIA GPU makes it quick. Both run here; audio never leaves.
    if sys.platform == "darwin" and _bin("mlx_whisper"):
        body, mins = _run_mlx(src, language, prompt, model, say)
    elif _has_fw():
        body, mins = _run_fw(src, language, prompt, say)
    elif sys.platform == "darwin":
        raise RuntimeError("no transcriber on this Mac — install mlx_whisper "
                           "(Apple Silicon), or `pip install faster-whisper`")
    else:
        raise RuntimeError("no transcriber on this machine — run "
                           "`pip install faster-whisper` once and retry")
    body = drop_foreign(body)

    os.makedirs(OUT, exist_ok=True)
    base = title or os.path.splitext(os.path.basename(src))[0]
    name = f"{date.today().isoformat()}-{slug(base)}.md"
    dest = os.path.join(OUT, name)
    head = ["---", f"recording: {os.path.basename(src)}",
            f"transcribed: {datetime.now().isoformat(timespec='minutes')}",
            f"language: {language or 'detected'}", f"minutes: {mins if mins else ''}"]
    if room:
        head.append(f"room: {room}")
    # A class recording's `class:` and `session:` are how its guide finds it.
    # Until 26 Oct they were passed in and never written, so no recording
    # since 30 Sep reached a guide on its own.
    for k, v in (extra or {}).items():
        head.append(f"{k}: {v}")
    head += ["---", "",
             f"# {title or os.path.basename(src)}", "",
             "*Transcribed on this machine. Raw — nobody has read it yet.*", ""]
    # The class notes go above this heading; the guide reads up to it.
    if (extra or {}).get("class"):
        head += ["## Transcript", ""]
    head += [body, ""]
    tmp = dest + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(head))
    os.replace(tmp, dest)
    _remember(src, name)
    say(f"transcript saved — {len(body.split())} words")
    return dest


def _run_mlx(src, language, prompt, model, say):
    """The original engine: mlx_whisper's CLI on the Mac's GPU."""
    if whisper_busy():
        raise RuntimeError("a transcription is already running on this Mac — "
                           "wait for it rather than sharing the GPU")
    whisper, ff = _bin("mlx_whisper"), _bin("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg isn't installed on this Mac")

    os.makedirs(OUT, exist_ok=True)
    work = os.path.join(OUT, ".work")
    os.makedirs(work, exist_ok=True)
    wav = os.path.join(work, "audio_16k.wav")

    mins = duration_min(src)
    say(f"converting the audio{f' — {mins:g} minutes of it' if mins else ''}")
    r = subprocess.run([ff, "-y", "-v", "error", "-i", src, "-ar", "16000",
                        "-ac", "1", "-c:a", "pcm_s16le", wav],
                       capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg couldn't read that file: "
                           + (r.stderr or "").strip()[-200:])

    est = f"roughly {max(2, int((mins or 20) * 0.3))}–{max(5, int((mins or 20) * 0.6))} minutes"
    say(f"transcribing locally, {est} — nothing leaves this Mac")
    # No language: whisper detects it from the opening, which is what an
    # unattended pass wants — her notes come in French and in English.
    cmd = [whisper, wav, "--model", model] + (
        ["--language", language] if language else []) + [
           "--task", "transcribe", "--output-format", "txt",
           "--output-dir", work, "--output-name", "out"]
    if prompt:
        cmd += ["--initial-prompt=" + prompt]      # "=": a caption may start with "-"
    cmd += _quality_flags(whisper)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=6 * 3600)
    if r.returncode != 0:
        raise RuntimeError("mlx_whisper failed: "
                           + ((r.stderr or r.stdout or "").strip()[-300:]))

    txt_path = os.path.join(work, "out.txt")
    if not os.path.exists(txt_path):
        raise RuntimeError("the transcriber wrote nothing")
    with open(txt_path, encoding="utf-8") as f:
        body = f.read().strip()
    shutil.rmtree(work, ignore_errors=True)
    return body, mins


def fw_audio(src):
    """A recording as faster-whisper wants it: 16 kHz mono float32 samples.
    Read here rather than by faster-whisper, whose own reader (1.2.1) passes
    PyAV an option that PyAV 15 and later refuse, so a fresh install read
    nothing at all (8 Oct 2026). PyAV comes with faster-whisper and reads
    the browser's WebM and MP4 without ffmpeg."""
    import av
    import numpy as np
    rs = av.audio.resampler.AudioResampler(format="s16", layout="mono",
                                           rate=16000)
    parts = []
    with av.open(src, mode="r") as box:
        frames = box.decode(audio=0)
        while True:
            try:
                frame = next(frames)
            except StopIteration:
                break
            except av.error.InvalidDataError:
                continue                # a damaged frame, as the original skips
            parts += [f.to_ndarray() for f in rs.resample(frame)]
        parts += [f.to_ndarray() for f in rs.resample(None)]
    if not parts:
        return np.zeros(0, np.float32)
    return np.concatenate(parts, axis=1).reshape(-1).astype(np.float32) / 32768.0


def _has_fw():
    try:
        import faster_whisper  # noqa: F401
        return True
    except ImportError:
        return False


FW_LOCK = os.path.join(OUT, ".fw-lock")


def _run_fw(src, language, prompt, say):
    """faster-whisper, in-process: any OS, CPU or NVIDIA GPU, no ffmpeg
    needed (it decodes the audio itself). Model size comes from the
    BRAIN_WHISPER_MODEL env var; 'small' is the honest CPU default —
    'medium' or 'large-v3' are better and slower on real GPUs."""
    from faster_whisper import WhisperModel

    # One run at a time, same rule as the Mac engine. A lock file because
    # this engine runs inside the server process; consider it stale after
    # six hours (a crash must not brick transcription forever). Refusing
    # must not clear a lock someone else holds — only ours, in the finally.
    os.makedirs(OUT, exist_ok=True)
    if os.path.exists(FW_LOCK) and \
            time.time() - os.path.getmtime(FW_LOCK) < 6 * 3600:
        raise RuntimeError("a transcription is already running on this "
                           "machine — wait for it rather than sharing "
                           "the processor")
    with open(FW_LOCK, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    try:
        size = os.environ.get("BRAIN_WHISPER_MODEL", "small")
        mins = duration_min(src)
        say(f"loading the '{size}' model — the first run downloads it, "
            f"later runs start instantly")
        try:
            m = WhisperModel(size, device="auto", compute_type="auto")
        except Exception:
            m = WhisperModel(size, device="cpu", compute_type="int8")

        say(f"transcribing locally"
            f"{f' — {mins:g} minutes of audio' if mins else ''} — "
            f"nothing leaves this machine")
        segments, _info = m.transcribe(
            fw_audio(src), language=language or None,
            initial_prompt=prompt or None,
            condition_on_previous_text=False,   # same guard as the Mac flags
            vad_filter=True)                    # silence must not read as speech
        parts, last_beat = [], 0.0
        for s in segments:
            text = s.text.strip()
            if text:
                parts.append(text)
            if s.end - last_beat > 300:         # a heartbeat every ~5 audio-min
                last_beat = s.end
                say(f"...{int(s.end / 60)} minutes in")
        return "\n".join(parts).strip(), mins
    finally:
        try:
            os.remove(FW_LOCK)
        except OSError:
            pass


def recorded_at(path, mins=None):
    """When a recording started. Voice Memos names its files by the moment
    recording began ("20260930 095127.m4a"); anything else is dated by when
    the file was last written, less its length."""
    m = re.search(r"(20\d{6})[ _-]?(\d{6})", os.path.basename(path))
    if m:
        try:
            return datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        except ValueError:
            pass
    try:
        end = datetime.fromtimestamp(os.path.getmtime(path))
    except OSError:
        end = datetime.now()
    return end - timedelta(minutes=mins or 0)


def lecture_ask_text(transcript_name, cls):
    """A class recording: the professor talks and the room discusses. The
    meeting ask looks for who owes whom what and finds nothing, which is how
    a change to half a grade went unfiled (30 Sep). This one looks for what
    the class asks of her."""
    when = cls["start"].strftime("%a %-d %b, %H:%M")
    nxt = cls.get("next")
    nxt_s = (nxt.strftime("%a %-d %b (%Y-%m-%d)") if nxt else
             "not on the calendar yet")
    page = os.path.relpath(cls["page"], os.path.dirname(BRAIN)) \
        if cls.get("page") else ""
    return (
        f"Read brain/transcripts/{transcript_name} — a recording of her "
        f"{cls['course']} class, the session of {when} (matched by her "
        f"calendar). The class next meets {nxt_s}.\n\n"
        "It is a lecture: the professor talks and the room discusses. Do not "
        "look for who owes whom what between people. Look for what the class "
        "asks of HER, and file it:\n"
        "1. At the top of the transcript, under '## What this was', the "
        "session in three to five lines: the topic, the frameworks, and "
        "anything the professor said will count.\n"
        "1b. Under that, a '## Notes' section, written from the whole "
        "recording, above the '## Transcript' heading (add that heading "
        "above the raw text if it is missing). Her study guide is built from "
        "these notes and never reads the raw text, so a session without them "
        "is missing from her revision. A '### ' heading per topic in the "
        "order it was taught, with bullets: each framework and what it is "
        "for, and the real companies, people and numbers the professor used. "
        "Then '### Exercises in class' if there were any, '### Lines worth "
        "keeping' (a few quotes, word for word), and '### What the class "
        "asks of you'. Mark a name or figure the transcription garbled with "
        "(?) rather than guessing it.\n"
        "2. Homework and hand-ins go under the School workstream in "
        "brain/workstreams.md with the date the professor gave; \"next "
        "time\" or \"next session\" means the date above.\n"
        "3. Readings and prep for a coming session go there too, worded "
        "`Read …` with `(due <that session's date>)`. If the file is already "
        "in her class folder, add `  - File: <its file name>` under the task "
        "(python3 brain/tools/reading.py <name> finds it).\n"
        "4. A change to how the class is graded, to a deliverable's format, "
        "or to a deadline: edit the class page"
        + (f" ({page})" if page else "") + " where that fact lives, and add "
        "a note under the matching task. Never a second task for the same "
        "deliverable.\n"
        "5. Open questions about this class in brain/questions.md or in "
        "today's two-minute chases (brain/today.md), such as a due date she "
        "was unsure of: if the recording answers one, tick it with the "
        "answer and fix the task's date.\n"
        "6. If a guest speaker for this session is in "
        "brain/school/speakers.md, add two or three lines under their "
        "heading on what they actually said: the executive summaries of "
        "guest sessions are graded.\n"
        "7. On the class page, under '## Sessions' (add the heading at the "
        "end if it is missing), one line: the date, then the topic in a few "
        "words.\n\n"
        "Mark every new task '(from the recording, confirm)'. Never invent a "
        "date, a reading or a requirement the professor did not say; when "
        "something is ambiguous (\"the paper\" without saying which, a day "
        "without a month), ask in the Outcome instead of filing it.")


def ask_text(transcript_name, room=""):
    """The ask that turns a transcript into project movement. Written so a
    run does the boring half (who owes what, by when) and never invents
    commitments nobody made."""
    where = f'the "{room}" room' if room else "the right project"
    return (
        f"Read brain/transcripts/{transcript_name} — a transcript of a real "
        f"conversation — and turn it into movement in {where}.\n\n"
        "Do this:\n"
        "1. Summarise what was actually decided, in her language, at the top "
        "of the transcript file under '## What this was'. Keep it short.\n"
        "2. Extract TWO task lists, separately: what SHE (or the household) "
        "has to do, and what each OTHER PERSON was asked for — name them "
        "(e.g. Jordan). Add hers as tasks under the matching workstream in "
        "brain/workstreams.md; put the other person's list under '## For "
        "<name>' in the transcript file, ready to send.\n"
        "3. Mark every new task '(from the recording — confirm)' so she can "
        "prune, and put a (due …) on anything the conversation actually "
        "dated. Never invent a date or a commitment that wasn't said.\n"
        "4. If a person came up who isn't in people.md, ask about them "
        "rather than adding them, through the one door: `python3 "
        "brain/tools/questions.py add \"<the question>\" --why \"<what "
        "her answer changes>\"` (never a hand-written line in "
        "questions.md).\n"
        "5. Say plainly what you filed and what you weren't sure about — a "
        "transcript of a rambling conversation will have ambiguities, and "
        "guessing at them is worse than asking.")


def update_ask_text(transcript_name):
    """Her daily update, spoken: the answer to the evening message. Opens
    with the shared sentence so the run reconciles and the habit counts it."""
    import model as M
    return (
        M.DAILY_UPDATE_PRE + "\n\n"
        f"Her words are in brain/transcripts/{transcript_name} — a voice "
        "note answering the evening ask: what happened today and what is "
        "next, above all what happened away from the laptop, which the brain "
        "cannot see any other way. Treat what she says happened as the "
        "evidence: tick it, set Last for anyone she spoke to, stamp Touched. "
        "What she says matters next feeds next.md and tomorrow's plan.\n\n"
        "Summarise the note at the top of the transcript file under '## What "
        "this was', in her language, short. Mark anything NEW you filed "
        "'(from a voice note — confirm)', and never invent a date or a "
        "commitment she did not say.")


def dump_ask_text(transcript_name):
    """The other kind of recording: not a meeting with people and actions in
    it, but her thinking out loud. Sorting it like a dump keeps the half-
    thoughts that a task extractor would throw away."""
    return (
        f"Read brain/transcripts/{transcript_name} — a voice note she recorded "
        "on her own, thinking out loud rather than meeting anyone.\n\n"
        "Treat it exactly as `/dump`: sort every item into the brain, lose "
        "nothing, and put the questions you cannot answer in the Outcome "
        "rather than guessing. Some of it will be tasks, some will be a worry, "
        "a date, a person she owes a reply, or an idea with nowhere to live "
        "yet — file each where it belongs and do not force the rest into a "
        "task list. Anything she says is already done gets ticked where it "
        "lives, never filed as new.\n\n"
        "Summarise what the recording was about at the top of the transcript "
        "file under '## What this was', in her language, short. Mark anything "
        "you filed '(from a voice note — confirm)' so she can prune, and never "
        "invent a date or a commitment she did not say.")


def journal_ask_text(transcript_name):
    """A recording captioned 'journal': her telling the day, to be kept in her
    words. The transcript is the entry; the farming is secondary."""
    return (
        f"Read brain/transcripts/{transcript_name} — she recorded a journal "
        "entry about her day.\n\n"
        "Follow `/journal`: copy the transcript text verbatim into "
        "brain/journal/ dated for the day it describes, then quietly farm it "
        "— people she mentions speaking to get their Last date set, promises "
        "and tasks get filed, done things get ticked. Never rewrite or "
        "summarize the entry itself.")


def met_ask_text(transcript_name):
    """The third kind of recording: she has just met someone and is saying who
    they are while she still remembers. A new contact is warm for about three
    days, so this one is about speed — the entry and its follow-ups exist
    before the evening, and the judgement left over is small enough to confirm
    in a glance."""
    return (
        f"Read brain/transcripts/{transcript_name} — she has just met someone "
        "and is recording who they are while it is fresh.\n\n"
        "For each person in the recording:\n"
        "1. Add them with `python3 brain/tools/person_add.py \"<name>\" "
        "--role --company --how --met --where --linkedin --ladder` — fill only "
        "the flags the recording actually supports, and never invent a job "
        "title or a company. `--ladder` sets the follow-ups at +3 days, +3 "
        "weeks and +3 months, which is the point of doing this today.\n"
        "2. If they are already on the list, re-run with `--update` instead: "
        "it fills the blanks and leaves everything she wrote alone.\n"
        "3. Anything said about them that is not a field — what they are "
        "working on, what to ask next time — goes as plain notes under their "
        "entry, in her words.\n"
        "4. If the recording names something SHE promised to do (send a deck, "
        "make an intro), add it as a checkbox under that person. Those are "
        "promises and they surface in her chases.\n\n"
        "Two things to say in the Outcome rather than decide: the tool files "
        "new people as `Circle: Network`, so list who you added and let her "
        "change it in one tap; and name anything you could not make out, "
        "because a misheard company is worse than a blank one.")



# ── meeting recordings ───────────────────────────────────────────────────
# A voice note is one person talking into their phone; a two-hour meeting is
# four people across a room, one of them always too far from the laptop. That
# needs different handling, and the transcript belongs beside the recording in
# the project's own folder rather than in here, because that folder is what
# she and her team actually open.

MEET_JOBS = os.path.join(BRAIN, ".transcribe-meetings.json")
MEET_LOGS = os.path.join(BRAIN, ".transcribe-logs")
TARGET_CHUNK, SLACK = 25.0, 8.0          # seconds of speech per model call
HALLUCINATION = re.compile(
    r"(?i)sous-titr|amara\.org|merci d'avoir regard|thank you for watching|"
    r"thanks for watching|subtitles by|dimatorzok")


def meeting_dirs():
    """(project, folder) for every source that keeps recordings, from the
    source's own `recordings` key in config.json."""
    out = []
    for src in (_cfg().get("sources") or []):
        rel = (src.get("recordings") or "").strip()
        if not rel:
            continue
        base = os.path.expanduser(src.get("path") or "")
        out.append((src.get("name", ""), os.path.join(base, rel)))
    return out


def transcript_for(path):
    stem = os.path.splitext(path)[0]
    return stem + " - Transcript.md"


def meetings():
    """Every meeting recording the brain knows about, newest first, each with
    its transcript if it has one and its job if one is running."""
    import school
    jobs, out = _meet_jobs(), []
    for project, folder in meeting_dirs():
        if not os.path.isdir(folder):
            continue
        for fn in sorted(os.listdir(folder)):
            if fn.startswith(".") or not fn.lower().endswith(AUDIO_EXT):
                continue
            p = os.path.join(folder, fn)
            if school.is_confidential(fn):
                continue
            job = jobs.get(os.path.abspath(p)) or {}
            running = bool(job.get("pid")) and _alive(job["pid"])
            dest = transcript_for(p)
            try:
                st = os.stat(p)
            except OSError:
                continue
            out.append({
                "path": p, "name": fn, "project": project, "folder": folder,
                "minutes": duration_min(p),
                "mb": round(st.st_size / 1e6, 1), "mtime": st.st_mtime,
                "when": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                "transcript": dest if os.path.exists(dest) else "",
                "running": running,
                "stage": _meet_stage(job.get("log", "")) if running else "",
                "failed": bool(job.get("log")) and not running
                          and not os.path.exists(dest),
            })
    out.sort(key=lambda x: x["mtime"], reverse=True)
    return out


def _meet_jobs():
    try:
        with open(MEET_JOBS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_meet_jobs(d):
    tmp = MEET_JOBS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    os.replace(tmp, MEET_JOBS)


def _alive(pid):
    import procs
    return procs.alive(pid)


def _meet_stage(log):
    """The last thing the job said, for the page's progress line."""
    try:
        with open(log, encoding="utf-8", errors="replace") as f:
            lines = [ln.strip() for ln in f if ln.strip()]
    except OSError:
        return "starting"
    for ln in reversed(lines):
        m = re.search(r"(\d+)\s*/\s*(\d+)", ln)
        if m:
            return "stretch %s of %s" % (m.group(1), m.group(2))
        if "evening out" in ln or "converting" in ln:
            return "evening out the sound"
    return "starting"


def start_meeting(path, act_id=""):
    """Run one meeting transcription in the background, keeping the Mac awake
    for as long as it takes. mlx_whisper lives in a conda env, so the job runs
    under that env's python, which is this file again in --meeting mode."""
    import school
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.exists(path):
        raise ValueError("no such recording")
    # The transcript is written beside the recording, and the brain may only
    # create files inside the project folders config lists (CLAUDE.md, hard
    # rule 3) — the recording has to live in one of them.
    real = os.path.realpath(path)
    try:
        with open(os.path.join(BRAIN, "config.json"), encoding="utf-8") as f:
            roots = [os.path.realpath(os.path.expanduser(s["path"]))
                     for s in json.load(f).get("sources") or [] if s.get("path")]
    except (OSError, ValueError):
        roots = []
    if not any(real.startswith(r + os.sep) for r in roots):
        raise ValueError("that recording isn't inside one of your project folders")
    if school.is_confidential(os.path.basename(path)):
        raise ValueError("that filename is on the confidential list")
    if os.path.exists(transcript_for(path)):
        raise ValueError("that recording already has a transcript beside it")
    jobs = _meet_jobs()
    for other, job in jobs.items():
        if job.get("pid") and _alive(job["pid"]):
            raise ValueError("one recording is already being transcribed — "
                             "two whisper runs share a GPU and both crawl")
    whisper = _bin("mlx_whisper")
    if not whisper:
        raise ValueError("mlx_whisper isn't installed on this Mac")
    py = os.path.join(os.path.dirname(whisper), "python")
    if not os.path.exists(py):
        py = sys.executable
    os.makedirs(MEET_LOGS, exist_ok=True)
    log_path = os.path.join(MEET_LOGS, slug(os.path.basename(path)) + ".log")
    cmd = [py, "-u", os.path.join(HERE, "transcribe.py"), "--meeting", path]
    if act_id:
        # The bell's line for this job (activity.py) ends when the job does:
        # a small runner waits for it, then writes the finish.
        done = [sys.executable, os.path.join(HERE, "activity.py"), "finish", act_id]
        # -I: the job starts in the brain folder, which runs can write, and
        # `-c` puts that folder first on the import path, so a planted
        # brain/subprocess.py would run here, outside the sandbox (9 Oct).
        cmd = [sys.executable, "-I", "-c",
               "import subprocess\n"
               f"c = subprocess.call({cmd!r})\n"
               f"subprocess.call({done!r} + (['--failed', '--result', "
               "'It stopped with an error. Its log is under the hood'] if c else "
               "['--result', 'The transcript is beside the recording', "
               "'--href', 'index.html#/school', '--label', 'Open School']))\n"
               "raise SystemExit(c)\n"]
    if shutil.which("caffeinate"):
        cmd = ["caffeinate", "-ims"] + cmd
    with open(log_path, "w", encoding="utf-8") as log:
        proc = subprocess.Popen(cmd, cwd=BRAIN, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=True)
    jobs[path] = {"pid": proc.pid, "log": log_path, "started": _now_iso()}
    _save_meet_jobs(jobs)
    return {"started": os.path.basename(path), "pid": proc.pid}


def _now_iso():
    return datetime.now().isoformat(timespec="seconds")


def _even_out(src, work, say):
    """One mono 16k file with the level evened out. A laptop on a meeting
    table records some voices 15 dB quieter than others, and the quiet ones
    are either taken for silence or lost entirely."""
    ff = _bin("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg isn't installed on this Mac")
    out = os.path.join(work, "even.wav")
    say("evening out the sound")
    r = subprocess.run([ff, "-y", "-v", "error", "-i", src, "-ac", "1",
                        "-ar", "16000", "-af",
                        "highpass=f=80,dynaudnorm=f=250:g=15:p=0.9:m=30", out],
                       capture_output=True, text=True, timeout=3600)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg couldn't read that file: "
                           + (r.stderr or "").strip()[-200:])
    return out


def _quiet_spans(path):
    ff = _bin("ffmpeg")
    err = subprocess.run([ff, "-hide_banner", "-i", path, "-af",
                          "silencedetect=noise=-38dB:d=0.35", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]
    return list(zip(starts, ends))


def _cuts(total, quiet):
    """Cut points about 25 seconds apart, landing in a pause where there is
    one, so a stretch rarely starts mid-word."""
    points, t = [0.0], 0.0
    mids = [(a + b) / 2 for a, b in quiet]
    while total - t > TARGET_CHUNK + SLACK:
        want = t + TARGET_CHUNK
        near = [m for m in mids if want - SLACK <= m <= want + SLACK and m > t + 5]
        t = min(near, key=lambda m: abs(m - want)) if near else want
        points.append(t)
    points.append(total)
    return list(zip(points[:-1], points[1:]))


def _silent_share(a, b, quiet):
    covered = sum(max(0.0, min(e, b) - max(s, a)) for s, e in quiet)
    return covered / max(0.001, b - a)


def _stamp(sec):
    return "%d:%02d" % (int(sec) // 60, int(sec) % 60)


def transcribe_meeting(src, say=print, force=False):
    """A meeting, stretch by stretch, each one's language detected on its own.

    Whisper decides one language for a whole file, which turns a French
    aside into either English or nonsense. Cutting the recording at pauses
    and asking per stretch keeps both languages intact. Silence is skipped
    because Whisper invents speech to fill it."""
    import tempfile
    import mlx_whisper
    import school
    src = os.path.abspath(os.path.expanduser(src))
    if school.is_confidential(os.path.basename(src)):
        raise RuntimeError("that filename is on the confidential list")
    dest = transcript_for(src)
    if os.path.exists(dest) and not force:
        raise RuntimeError("there is already a transcript beside that recording")
    if whisper_busy():
        raise RuntimeError("a transcription is already running on this Mac")

    pieces, langs, skipped = [], {}, 0
    with tempfile.TemporaryDirectory() as work:
        wav = _even_out(src, work, say)
        total = duration_min(wav) or 0
        total = total * 60
        quiet = _quiet_spans(wav)
        cuts = _cuts(total, quiet)
        say("%d stretches to read" % len(cuts))
        ff = _bin("ffmpeg")
        for i, (a, b) in enumerate(cuts, 1):
            if _silent_share(a, b, quiet) > 0.95:
                skipped += 1
                continue
            part = os.path.join(work, "p%03d.wav" % i)
            subprocess.run([ff, "-v", "error", "-y", "-ss", str(a), "-to", str(b),
                            "-i", wav, "-ac", "1", "-ar", "16000", part],
                           check=True)
            r = mlx_whisper.transcribe(part, path_or_hf_repo=MODEL, language=None,
                                       condition_on_previous_text=False,
                                       temperature=0.0, no_speech_threshold=0.6)
            text = " ".join(seg["text"].strip() for seg in r.get("segments", [])
                            if seg.get("no_speech_prob", 0) < 0.6).strip()
            text = drop_foreign(text)
            if not text or HALLUCINATION.search(text):
                skipped += 1
                continue
            lang = r.get("language") or "?"
            langs[lang] = langs.get(lang, 0) + 1
            pieces.append((a, lang, text))
            say("  %d/%d  %s  %s  %d words"
                % (i, len(cuts), _stamp(a), lang, len(text.split())))

    name = os.path.splitext(os.path.basename(src))[0]
    with open(dest, "w", encoding="utf-8") as f:
        f.write("# %s\n\n" % name)
        f.write("Transcribed on this Mac with Whisper large-v3 on %s; nothing "
                "left the machine. Automatic, so names, numbers and technical "
                "terms can be wrong. Timestamps say where each stretch starts, "
                "and a language tag marks a stretch heard in another language."
                "\n\n" % date.today().isoformat())
        for a, lang, text in pieces:
            tag = "" if lang == "en" else " (%s)" % lang
            f.write("**[%s]**%s %s\n\n" % (_stamp(a), tag, text))
    say("wrote %s" % dest)
    return {"wrote": dest, "stretches": len(pieces), "skipped": skipped,
            "languages": langs,
            "words": sum(len(t.split()) for _, _, t in pieces)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("audio", nargs="?", help="the recording")
    ap.add_argument("--list", action="store_true", help="show what's waiting")
    ap.add_argument("--language", default="fr")
    ap.add_argument("--prompt", default="", help="names/jargon to expect")
    ap.add_argument("--room", default="")
    ap.add_argument("--meetings", action="store_true",
                    help="the meeting recordings in the project folders")
    ap.add_argument("--meeting", metavar="AUDIO",
                    help="transcribe a meeting, beside the recording itself")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if a.meetings:
        for m in meetings():
            mark = "done" if m["transcript"] else ("running" if m["running"] else "    ")
            print("  %-7s %s  %5s  %-28s %s"
                  % (mark, m["when"], ("%gm" % m["minutes"]) if m["minutes"] else "?",
                     m["project"][:28], m["name"]))
        return
    if a.meeting:
        print(json.dumps(transcribe_meeting(a.meeting, force=a.force), indent=2))
        return
    if a.list or not a.audio:
        for r in recordings():
            mark = "done" if r["done"] else "    "
            mins = f'{r["minutes"]:g}m' if r["minutes"] else "?"
            print(f'  {mark}  {r["when"]}  {mins:>6}  {r["name"]}')
        if not a.list:
            print("\nGive me one of those paths to transcribe it.")
        return
    dest = transcribe(a.audio, a.language, a.prompt, a.room,
                      progress=lambda m: print("==", m))
    print("\nSaved:", dest)
    import agents
    print(agents.say("\nNext, hand this to Claude:\n"))
    print(ask_text(os.path.basename(dest), a.room))


if __name__ == "__main__":
    main()
