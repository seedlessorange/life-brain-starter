#!/usr/bin/env python3
"""Old Claude chats, brought in from the page (21 Dec 2026, page-only C5).

    python3 brain/tools/oldchats.py status                what is unpacked, as JSON
    python3 brain/tools/oldchats.py chunk [--since YYYY-MM-DD] [--size BYTES]
                                                          split conversations.json for reading

The Fit it to you card's "Bring in old Claude chats" uploads a claude.ai
export zip (Settings, Privacy, Export data). The server streams it to disk
and receive() keeps only the JSON the import reads: conversations.json,
projects.json, memories.json and design_chats.json, and the .json files of
a projects/, memories/ or design_chats/ folder. users.json (the account's
email and phone) and everything else stays in the zip, which is removed
once unpacked.

Where: brain/.old-chats/. A box conversation runs as the `attended`
profile, which reads and writes the brain folder; a Haiku probe on 21 Dec
read a file there with Bash, Python and the Read tool and wrote a notes
file beside it. Downloads and the session scratchpad are not reliably
inside a fenced run's reach, which is why the export is brought in here.
git ignores the folder, share.py never walks it (a dot folder outside
BRAIN_DIRS), and privacy.FLOOR_PATHS keeps every run nobody watches out of
it at every privacy level, as with the journal and the fit digest.

The guards, each because a zip is untrusted input:
- size: the upload is capped (ZIP_CAP) before a byte is read; each kept
  member and the whole unpack are capped by the bytes actually written,
  not the sizes the zip declares, so a zip bomb stops at the cap;
- zip slip: a member name with "..", an absolute path or a drive is
  skipped, names are reduced to plain characters, and every destination is
  checked to resolve inside the folder after links are followed; files are
  written to a temp name and renamed, so a link planted at the destination
  is replaced, never followed;
- the confidential guard (config school.confidential) on the zip's name and
  each member's: a blocked name is never opened;
- a ChatGPT export's conversations.json is refused: import-history reads
  claude.ai's shape.

The reading is .claude/commands/import-history.md, in a conversation she
is in. "Forget old chats" on the card is forget(): her click, after a
confirm, removes the folder and nothing else. No run deletes it.
"""
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import zipfile
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(HERE)
FOLDER = os.path.join(BRAIN, ".old-chats")
REL = "brain/.old-chats"
ZIP_CAP = 2_000_000_000          # bytes uploaded: fit.py's line for "not an export"
MEMBER_CAP = 1_500_000_000       # bytes written for one kept file
TOTAL_CAP = 3_000_000_000        # bytes written for one upload
KEEP = {"conversations.json", "projects.json", "memories.json", "design_chats.json"}
KEEP_DIRS = {"projects", "memories", "design_chats"}
CHUNK = 100_000                  # characters per chunk: one Read each
ASSIST = 300                     # characters kept of each reply
ATTACH = 1_500                   # characters kept of each attachment's text

_lock = threading.Lock()


def _blocked(name):
    try:
        import school
        return bool(school.is_confidential(name))
    except Exception:                                   # noqa: BLE001
        low = (name or "").lower()
        return any(p in low for p in ("nda", "confidential", "patent", "unpublished"))


def _part(p):
    return re.sub(r"[^A-Za-z0-9._ -]+", "-", p).strip(" .-") or "file"


def dest_of(member):
    """Where a zip member goes, relative to the folder, or None to skip it.
    A single wrapper folder ("data-2026-12-21/conversations.json") is
    allowed; anything deeper, or anything not on the keep list, is not."""
    n = str(member or "").replace("\\", "/")
    if not n or n.endswith("/") or n.startswith("/") or re.match(r"^[A-Za-z]:", n):
        return None
    parts = [p for p in n.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts) or any(":" in p for p in parts):
        return None
    if parts[0] == "__MACOSX" or parts[-1].startswith("._"):
        return None
    if not parts[-1].lower().endswith(".json"):
        return None
    if len(parts) <= 2 and parts[-1] in KEEP:
        return _part(parts[-1])
    for i in (0, 1):
        if (i < len(parts) - 1 and parts[i] in KEEP_DIRS
                and len(parts) - i == 2):
            return parts[i] + "/" + _part(parts[-1])
    return None


def _inside(path):
    """True when `path`, links followed, is in the folder, and the folder
    itself is a real folder inside the real brain (not a planted link)."""
    if os.path.islink(FOLDER):
        return False
    root = os.path.join(os.path.realpath(BRAIN), ".old-chats")
    return os.path.realpath(path).startswith(root + os.sep)


def _ready():
    if os.path.islink(FOLDER) or (os.path.exists(FOLDER) and not os.path.isdir(FOLDER)):
        raise ValueError("brain/.old-chats is not a plain folder, so nothing "
                         "was unpacked. Forget old chats clears it")
    os.makedirs(FOLDER, exist_ok=True)


def _peek_kind(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            head = fh.read(20000)
    except OSError:
        return None
    if '"chat_messages"' in head:
        return "claude.ai"
    if '"mapping"' in head:
        return "ChatGPT"
    return None


def unpack(zpath, label=""):
    """Copy the kept members of one zip into the folder. Returns
    {"kept": [rel paths], "skipped": n}. Raises ValueError for a zip it
    will not read."""
    label = label or os.path.basename(zpath)
    if _blocked(label):
        raise ValueError(f"{label}: the confidential guard holds that name, "
                         "so the brain won't open it")
    if not zipfile.is_zipfile(zpath):
        raise ValueError(f"{label} is not a zip. The claude.ai export arrives "
                         "as a .zip by email")
    _ready()
    kept, skipped, total = [], 0, 0
    with zipfile.ZipFile(zpath) as z:
        infos = z.infolist()
        want = []
        for info in infos:
            rel = dest_of(info.filename)
            if not rel or info.is_dir() or _blocked(info.filename):
                skipped += 1
                continue
            if info.file_size > MEMBER_CAP:
                raise ValueError(f"{info.filename} unpacks to more than "
                                 f"{MEMBER_CAP // 1_000_000_000} GB")
            want.append((info, rel))
        need = sum(i.file_size for i, _ in want)
        if need > TOTAL_CAP:
            raise ValueError(f"{label} unpacks to more than "
                             f"{TOTAL_CAP // 1_000_000_000} GB")
        if want and shutil.disk_usage(FOLDER).free < need + 500_000_000:
            raise ValueError("Not enough free space on this Mac to unpack it")
        for info, rel in want:
            dst = os.path.join(FOLDER, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if not _inside(dst):
                skipped += 1
                continue
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dst), prefix=".part-")
            wrote = 0
            try:
                with os.fdopen(fd, "wb") as out, z.open(info) as src:
                    while True:
                        buf = src.read(1 << 20)
                        if not buf:
                            break
                        wrote += len(buf)
                        total += len(buf)
                        if wrote > MEMBER_CAP or total > TOTAL_CAP:
                            raise ValueError(f"{label} unpacks to more than it says; "
                                             "stopped at the cap")
                        out.write(buf)
                if rel == "conversations.json" and _peek_kind(tmp) == "ChatGPT":
                    raise ValueError(f"{label} is a ChatGPT export. This reads "
                                     "the claude.ai one; Read my AI chats takes "
                                     "ChatGPT's")
                os.replace(tmp, dst)
                kept.append(rel)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
    return {"kept": kept, "skipped": skipped}


def receive(stream, length, name="export.zip"):
    """Stream an upload of `length` bytes to a temp file in the folder,
    unpack it, and remove the zip. The cap is checked before reading."""
    name = os.path.basename(str(name or "export.zip"))[:200] or "export.zip"
    if length <= 0:
        raise ValueError("that upload was empty")
    if length > ZIP_CAP:
        raise ValueError(f"{name} is {length // 1_000_000} MB; the brain takes "
                         f"an export up to {ZIP_CAP // 1_000_000_000} GB")
    if _blocked(name):
        raise ValueError(f"{name}: the confidential guard holds that name, "
                         "so the brain won't open it")
    if not _lock.acquire(blocking=False):
        raise ValueError("Another export is unpacking. Try again when it is done")
    try:
        _ready()
        fd, tmp = tempfile.mkstemp(dir=FOLDER, prefix=".upload-", suffix=".zip")
        try:
            left = length
            with os.fdopen(fd, "wb") as out:
                while left > 0:
                    buf = stream.read(min(1 << 20, left))
                    if not buf:
                        raise ValueError("the upload stopped before the end")
                    out.write(buf)
                    left -= len(buf)
            got = unpack(tmp, name)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    finally:
        _lock.release()
    return {**got, **status()}


def status():
    """{"folder", "files", "bytes", "when", "conversations"}; files 0 when
    nothing is unpacked. `conversations` says conversations.json is there."""
    files, size, when = 0, 0, None
    for dirpath, dirnames, filenames in os.walk(FOLDER):
        rel = os.path.relpath(dirpath, FOLDER)
        if rel != "." and rel.split(os.sep)[0] in ("chunks", "notes"):
            continue
        for fn in filenames:
            if fn.startswith(".") or not fn.endswith(".json"):
                continue
            p = os.path.join(dirpath, fn)
            try:
                st = os.stat(p)
            except OSError:
                continue
            files += 1
            size += st.st_size
            when = max(when or 0, st.st_mtime)
    conv = os.path.isfile(os.path.join(FOLDER, "conversations.json"))
    return {"folder": REL, "files": files, "bytes": size, "conversations": conv,
            "when": datetime.fromtimestamp(when).date().isoformat() if when else None}


def forget():
    """Her click on the card, after a confirm: the folder goes, whole."""
    if os.path.islink(FOLDER):
        os.remove(FOLDER)
        return True
    if not os.path.isdir(FOLDER):
        return False
    shutil.rmtree(FOLDER)
    return True


# ── reading them: the split import-history starts from ───────────────────

def _text(m):
    t = m.get("text") or ""
    if not t:
        t = " ".join(b.get("text", "") for b in m.get("content") or []
                     if isinstance(b, dict) and b.get("type") == "text")
    return str(t).strip()


def _day(v):
    return str(v or "")[:10]


def render(conv):
    """One conversation as plain text: her messages in full, replies cut."""
    lines = [f"=== {_day(conv.get('created_at'))} · "
             f"{(conv.get('name') or 'untitled').strip()}"]
    for m in conv.get("chat_messages") or []:
        if not isinstance(m, dict):
            continue
        t = _text(m)
        if m.get("sender") == "human":
            lines.append("ME: " + t)
            for a in m.get("attachments") or []:
                if isinstance(a, dict) and a.get("extracted_content"):
                    lines.append("  [attached %s] %s" % (
                        a.get("file_name") or "file",
                        str(a["extracted_content"])[:ATTACH].replace("\n", " ")))
        elif t:
            cut = t[:ASSIST].replace("\n", " ")
            lines.append("CLAUDE: " + cut + ("…" if len(t) > ASSIST else ""))
    return "\n".join(lines) + "\n\n"


def chunk(since=None, size=CHUNK):
    """Split conversations.json, oldest first, into chunks/NNN.txt of about
    `size` characters. Returns {"chunks", "conversations", "first", "last"}.
    A re-split replaces the chunk files; notes/ is left alone."""
    src = os.path.join(FOLDER, "conversations.json")
    if not os.path.isfile(src):
        raise ValueError("No conversations.json in brain/.old-chats/. Bring the "
                         "export in from the Fit it to you card first")
    with open(src, encoding="utf-8") as fh:
        data = json.load(fh)
    convs = [c for c in data if isinstance(c, dict)] if isinstance(data, list) else []
    convs = [c for c in convs if not since or _day(c.get("created_at")) >= since]
    convs.sort(key=lambda c: str(c.get("created_at") or ""))
    out = os.path.join(FOLDER, "chunks")
    os.makedirs(out, exist_ok=True)
    if not _inside(os.path.join(out, "x")):
        raise ValueError("brain/.old-chats/chunks is not inside the brain")
    for fn in os.listdir(out):
        if re.fullmatch(r"\d{3}\.txt", fn):
            os.remove(os.path.join(out, fn))
    n, buf = 0, []
    cur = 0

    def flush():
        nonlocal n, buf, cur
        if buf:
            n += 1
            with open(os.path.join(out, f"{n:03d}.txt"), "w", encoding="utf-8") as f:
                f.write("".join(buf))
            buf, cur = [], 0
    for c in convs:
        t = render(c)
        if cur and cur + len(t) > size:
            flush()
        buf.append(t)
        cur += len(t)
    flush()
    return {"chunks": n, "conversations": len(convs),
            "first": _day(convs[0].get("created_at")) if convs else None,
            "last": _day(convs[-1].get("created_at")) if convs else None}


def main(argv):
    cmd = argv[0] if argv else "status"
    if cmd == "status":
        print(json.dumps(status(), indent=1))
        return 0
    if cmd == "chunk":
        since, size, args = None, CHUNK, argv[1:]
        while args:
            a = args.pop(0)
            if a == "--since" and args:
                since = args.pop(0)
            elif a == "--size" and args:
                size = max(10_000, int(args.pop(0)))
        try:
            r = chunk(since, size)
        except ValueError as exc:
            print(exc)
            return 1
        print(f"{r['conversations']} conversations ({r['first']} to {r['last']}) "
              f"in {r['chunks']} chunks: {REL}/chunks/001.txt onwards")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
