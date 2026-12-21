#!/usr/bin/env python3
"""Update a brain's code from a newer share package, keeping every data file.

    # from inside your brain, pointing at the new zip (or unzipped folder):
    python3 brain/tools/update.py ~/Downloads/life-brain-2026-08-19.zip
    python3 brain/tools/update.py ~/Downloads/life-brain-2026-08-19.zip --yes

    # or from inside the NEW unzipped package, pointing at your brain
    # (this is the route when your current version predates this script):
    python3 brain/tools/update.py --into ~/Documents/life-brain --yes

Code and data live in the same folder but are different things. This
replaces CODE — the tools, the commands, the pages, the launchers, the
reference docs — and never touches DATA: your workstreams, people, habits,
config values, queue, rooms, daily digests, drafts, files, transcripts, or
your git history. New config settings the update introduces are added with
their defaults; every value you already have keeps yours.

Safety, in order: without --yes it only prints what would change; your git
gets a snapshot commit before anything moves (when git is available); and
every file it replaces is copied first to brain/archive/update-<stamp>/,
so even without git nothing is ever lost.

After it runs, restart the brain (close the black window, double-click the
launcher again) so the server picks up its own new code.

The page can do the same (21 Dec, the page-only plan): Under the hood,
Updates takes the zip, the server unpacks it under brain/tools/.run-policy/
(a folder no run may write) with the guards below, and shows this preview, including which of the security
alarm's watched files would change. Nothing from the upload runs before
she approves with her Touch ID (serve.py /api/update/apply; her decision
of 21 Dec). From then on it is the same apply() as `--yes`.
"""

import argparse
import filecmp
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime

# What is DATA (kept, always). Everything else in the package is code and
# gets copied over. Paths are package-relative, / separated.
DATA_FILES = {
    "brain/workstreams.md", "brain/people.md", "brain/habits.md", "brain/habits-retired.md",
    "brain/goals.md", "brain/inbox.md", "brain/next.md", "brain/waiting.md",
    "brain/questions.md", "brain/decisions.md", "brain/today.md",
    "brain/about-me.md", "brain/writing-rules.md", "brain/interests.md",
    "brain/routine.md", "brain/synced.md", "brain/config.json",
    "brain/people-ignored.json", "brain/sessions.json", "brain/season.md",
    "brain/countdowns.md", "brain/week-plan.md", "brain/journal-trace.md",
    "brain/reference/history.md",
}
DATA_DIRS = ("brain/queue/", "brain/rooms/", "brain/daily/", "brain/drafts/",
             "brain/files/", "brain/transcripts/", "brain/sessions/",
             "brain/archive/", "brain/avatars/", "brain/journal/",
             "brain/finance/", "brain/templates/",
             # Make it yours (24 Oct): their own rules, runs and scripts.
             "brain/mine/",
             # What they reported and what became of it (26 Oct).
             "brain/reports/")
SKIP = {".share-package"}          # package bookkeeping, not code or data

# What a zip may hold before anything in it is unpacked (21 Dec, the page's
# upload). The starter is about 30 MB zipped and 35 MB unpacked, in under a
# thousand files: these leave room to grow and stop a zip bomb.
MAX_ZIP_BYTES = 80 * 1024 * 1024
MAX_UNPACKED_BYTES = 400 * 1024 * 1024
MAX_MEMBERS = 20000


# The dot paths a share package legitimately ships (share.py gather():
# ROOT_FILES' two git files, the generic commands, the TodoWrite switch and
# the templates' copy of the commands). Every other path with a part that
# starts with "." is the machine's own state, never code: brain/.cache,
# brain/.old-chats, brain/tools/.run-policy (the alarm's approvals),
# brain/tools/.bin (the Touch ID helpers). An update never copies one.
DOT_FILES = {".gitignore", ".gitattributes", ".claude/settings.json"}
DOT_DIRS = (".claude/commands/", "brain/tools/share-templates/.claude/commands/")
# A package that carries these is refused whole: they are the compiled
# Touch ID helpers, and a swapped one would approve anything.
REFUSE_DIRS = ("brain/tools/.bin/",)


def _dot_path(rel):
    return any(seg.startswith(".") for seg in rel.split("/"))


def is_data(rel):
    rel = rel.replace(os.sep, "/")
    if rel in DATA_FILES or rel in SKIP:
        return True
    if _dot_path(rel):
        # brain/.tokens, caches, logs, the alarm's state, the helpers: theirs
        if rel in DOT_FILES:
            return False
        return not any(rel.startswith(d) and not _dot_path(rel[len(d):])
                       for d in DOT_DIRS)
    return any(rel.startswith(d) for d in DATA_DIRS)


def looks_like_brain(path):
    return (os.path.isdir(os.path.join(path, "brain", "tools"))
            and os.path.exists(os.path.join(path, "brain", "config.json")))


def package_root(path):
    """The folder inside `path` that holds the package (zips wrap one dir)."""
    if looks_like_brain(path):
        return path
    kids = [os.path.join(path, k) for k in os.listdir(path)
            if not k.startswith("__MACOSX")]
    dirs = [k for k in kids if os.path.isdir(k)]
    if len(dirs) == 1 and looks_like_brain(dirs[0]):
        return dirs[0]
    return None


def check_zip(z):
    """Refuse a zip that could write outside the folder it is unpacked
    into, or fill the disk. zipfile already strips `..` and a leading `/`,
    silently; a package never needs either, so here they refuse it."""
    infos = z.infolist()
    if len(infos) > MAX_MEMBERS:
        raise ValueError(f"that zip holds {len(infos)} files, more than a "
                         "brain package has")
    total = 0
    for i in infos:
        name = i.filename.replace("\\", "/")
        parts = name.split("/")
        if name.startswith("/") or ":" in parts[0] or ".." in parts:
            raise ValueError(f"{i.filename}: points outside the package")
        if stat.S_ISLNK(i.external_attr >> 16):
            raise ValueError(f"{i.filename}: a link, which a package never holds")
        if i.flag_bits & 0x1:
            raise ValueError(f"{i.filename}: locked with a password")
        total += i.file_size
        if total > MAX_UNPACKED_BYTES:
            raise ValueError("that zip unpacks to more than "
                             f"{MAX_UNPACKED_BYTES // 1048576} MB")


def safe_extract(zpath, dest):
    if not zipfile.is_zipfile(zpath):
        raise ValueError("that file isn't a zip")
    with zipfile.ZipFile(zpath) as z:
        check_zip(z)
        z.extractall(dest)


def code_files(src):
    """Package-relative paths of every CODE file in the source package.
    A link refuses the package: copy2 would follow it to whatever file it
    names, anywhere on the machine."""
    out = []
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = [d for d in dirnames
                       if d not in ("__pycache__", ".git")]
        for name in dirnames + filenames:
            full = os.path.join(dirpath, name)
            if os.path.islink(full):
                raise ValueError(os.path.relpath(full, src).replace(os.sep, "/")
                                 + ": a link, which a package never holds")
        for fn in filenames:
            rel = os.path.relpath(os.path.join(dirpath, fn), src)
            rel = rel.replace(os.sep, "/")
            if rel.startswith(REFUSE_DIRS):
                raise ValueError(rel + ": the Touch ID helpers, which a package "
                                 "never holds")
            if fn.endswith(".pyc") or is_data(rel):
                continue
            out.append(rel)
    return sorted(out)


def plan(src, target):
    """What an update would do, without doing it."""
    files = code_files(src)
    changed, new = [], []
    for rel in files:
        dst = os.path.join(target, rel.replace("/", os.sep))
        s = os.path.join(src, rel.replace("/", os.sep))
        if not os.path.exists(dst):
            new.append(rel)
        elif not filecmp.cmp(s, dst, shallow=False):
            changed.append(rel)
    return {"files": files, "changed": changed, "new": new}


def digest(src, files):
    """One hash over every code file the update would copy. The page's
    approval names this exact package, so a file swapped in the temporary
    folder after the preview makes the apply refuse."""
    h = hashlib.sha256()
    for rel in files:
        h.update(rel.encode() + b"\0")
        with open(os.path.join(src, rel.replace("/", os.sep)), "rb") as f:
            h.update(hashlib.sha256(f.read()).digest())
    return h.hexdigest()


def _text(path):
    try:
        with open(path, "rb") as f:
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _section_texts(text, heads):
    """sentinel._sections, on text instead of a file under its root."""
    lines = text.split("\n")
    out = {}
    for head in heads:
        start = next((i for i, l in enumerate(lines) if l.startswith(head)), None)
        if start is None:
            out[head] = None
            continue
        end = next((j for j in range(start + 1, len(lines))
                    if lines[j].startswith("## ")), len(lines))
        out[head] = "\n".join(lines[start:end])
    return out


def watched(src, target, rels):
    """Which of `rels` the security alarm watches, and what each protects,
    by the installed alarm's own lists. In the big files only the watched
    parts count, as on the Security card. Reads the package's text and runs
    none of it."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import sentinel as S

    def regions(path, names):
        try:
            return {n: t for n, (t, _) in
                    S._region_nodes(_text(path), names).items()}
        except SyntaxError:
            return {}
    out = []
    for rel in rels:
        old = os.path.join(target, rel.replace("/", os.sep))
        new = os.path.join(src, rel.replace("/", os.sep))
        whats = []
        if rel in S.FILES:
            whats.append(S.FILES[rel])
        whats += [w for k, w in S.BUILT.items()
                  if rel == k or rel.startswith(k + "/")]
        if rel in S.REGIONS:
            names = S.REGIONS[rel]
            was, now = regions(old, names), regions(new, names)
            whats += [w for n, w in names.items()
                      if was.get(n) != now.get(n)]
        if rel in S.SECTIONS:
            heads = S.SECTIONS[rel]
            was = _section_texts(_text(old), heads)
            now = _section_texts(_text(new), heads)
            whats += [w for h, w in heads.items() if was[h] != now[h]]
        for w in dict.fromkeys(whats):
            out.append({"file": rel, "what": w})
    return out


def preview(src, target):
    """The plan, the alarm's part of it and the package's hash: what the
    page shows before her fingerprint."""
    p = plan(src, target)
    p["same"] = len(p["files"]) - len(p["changed"]) - len(p["new"])
    p["watched"] = watched(src, target, p["changed"] + p["new"])
    p["digest"] = digest(src, p["files"])
    return p


def stage_root(target):
    """Where the page's upload is unpacked: inside brain/tools/.run-policy/,
    which every run profile is denied writing (run_policy.py), and which
    git ignores. $TMPDIR is writable by a sandboxed run, so a file swapped
    there between the preview and her fingerprint would be what installs."""
    return os.path.join(target, "brain", "tools", ".run-policy", "update-stage")


def clear_stage(target):
    """Remove every staged upload: on the server's start, and when one
    expires unapplied."""
    shutil.rmtree(stage_root(target), ignore_errors=True)


def stage(blob, target):
    """An uploaded zip, unpacked into a new folder under stage_root() and
    previewed. Returns the preview plus `dir` (the caller removes it) and
    `src`."""
    if len(blob) > MAX_ZIP_BYTES:
        raise ValueError(f"that file is over {MAX_ZIP_BYTES // 1048576} MB, "
                         "bigger than a brain package")
    if not blob.startswith(b"PK"):
        raise ValueError("that file isn't a zip")
    os.makedirs(stage_root(target), mode=0o700, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="brain-update-", dir=stage_root(target))
    try:
        zpath = os.path.join(tmp, "upload.zip")
        with open(zpath, "wb") as f:
            f.write(blob)
        pkg = os.path.join(tmp, "pkg")
        os.mkdir(pkg)
        safe_extract(zpath, pkg)
        os.remove(zpath)
        src = package_root(pkg)
        if not src or not looks_like_brain(src):
            raise ValueError("that zip isn't a brain package")
        if os.path.realpath(src) == os.path.realpath(target):
            raise ValueError("that is this brain's own folder")
        p = preview(src, target)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    p.update(dir=tmp, src=src)
    return p


def merge_config(target, src):
    """New settings arrive with their defaults; existing values are never
    changed. Returns the list of added key paths."""
    tpath = os.path.join(target, "brain", "config.json")
    spath = os.path.join(src, "brain", "config.json")
    try:
        with open(tpath, encoding="utf-8") as f:
            mine = json.load(f)
        with open(spath, encoding="utf-8") as f:
            new = json.load(f)
    except Exception as exc:
        return [f"(config merge skipped: {exc})"]
    added = []

    def walk(mine_d, new_d, prefix):
        for k, v in new_d.items():
            if k not in mine_d:
                mine_d[k] = v
                added.append(prefix + k)
            elif isinstance(v, dict) and isinstance(mine_d[k], dict):
                walk(mine_d[k], v, prefix + k + ".")

    walk(mine, new, "")
    if added:
        tmp = tpath + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(mine, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, tpath)
    return added


def snapshot(target, msg):
    """A commit in the brain's own git, or False. A folder without git of
    its own would make `git -C` climb to any repo holding it and commit
    there, and the old version said "snapshot taken" either way."""
    try:
        top = subprocess.run(["git", "-C", target, "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=30)
        if top.returncode != 0 or \
                os.path.realpath(top.stdout.strip()) != os.path.realpath(target):
            return False
        subprocess.run(["git", "-C", target, "add", "-A"],
                       capture_output=True, timeout=30)
        r = subprocess.run(["git", "-C", target, "commit", "-m", msg],
                           capture_output=True, text=True, timeout=30)
        return r.returncode == 0 or "nothing to commit" in (r.stdout + r.stderr)
    except Exception:
        return False


APPROVE = """
import sys
sys.path.insert(0, sys.argv[1])
import sentinel as S
with S._LOCK:
    seen = S._seen()
    if not seen:
        sys.exit(1)                 # never started: first start records it
    fresh = S._fresh()
    seen.setdefault("hashes", {}).update(
        {k: v for k, v in fresh.items() if not k.startswith("state:")})
    seen["via"] = "the update"
    S._save_seen(seen)
"""


def approve_code(target):
    """Record the installed code as approved, in the target's own alarm."""
    try:
        r = subprocess.run([sys.executable, "-c", APPROVE,
                            os.path.join(target, "brain", "tools")],
                           cwd=target, capture_output=True, timeout=300)
        return r.returncode == 0
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser(
        description="Update a brain's code from a newer share package; "
                    "every data file stays untouched.")
    ap.add_argument("source", nargs="?",
                    help="the new package: a .zip or an unzipped folder "
                         "(omit when running from inside the new package)")
    ap.add_argument("--into", metavar="BRAIN",
                    help="the brain to update (default: the one this "
                         "script runs inside)")
    ap.add_argument("--yes", action="store_true",
                    help="apply the update (otherwise: preview only)")
    args = ap.parse_args()

    here_brain = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    target = os.path.realpath(os.path.expanduser(args.into or here_brain))
    if not looks_like_brain(target):
        sys.exit(f"{target} doesn't look like a brain "
                 "(no brain/tools or brain/config.json)")

    tmpdir = None
    try:
        if args.source:
            srcpath = os.path.realpath(os.path.expanduser(args.source))
            if srcpath.lower().endswith(".zip"):
                tmpdir = tempfile.mkdtemp(prefix="brain-update-")
                safe_extract(srcpath, tmpdir)
                src = package_root(tmpdir)
            else:
                src = package_root(srcpath)
        else:
            src = here_brain if here_brain != target else None
        if not src or not looks_like_brain(src):
            sys.exit("Couldn't find the new package. Point at the zip or the "
                     "unzipped life-brain folder.")
        if os.path.realpath(src) == target:
            sys.exit("Source and target are the same folder — run this from "
                     "the NEW package with --into, or pass the new zip as the "
                     "source.")

        p = plan(src, target)
        files, changed, new = p["files"], p["changed"], p["new"]
        print(f"Updating {target}")
        print(f"  {len(changed)} code file(s) change, {len(new)} arrive new, "
              f"{len(files) - len(changed) - len(new)} identical.")
        print("  Your data — workstreams, people, config values, queue, "
              "transcripts, history — is not touched.")
        for rel in (changed + new)[:25]:
            print(f"    {'update' if rel in changed else 'new   '}  {rel}")
        if len(changed) + len(new) > 25:
            print(f"    … and {len(changed) + len(new) - 25} more")
        safety = watched(src, target, changed + new)
        print("  Safety code that changes (the security alarm's list):"
              if safety else "  No safety code changes.")
        for w in safety:
            print(f"    {w['what']}  ({w['file']})")
        if not args.yes:
            print("\nPreview only — re-run with --yes to apply.")
            return
        if not changed and not new:
            print("Already up to date.")
            return
        apply(src, target, p)
        print("\nDone. Restart the brain (close the black window, "
              "double-click the launcher) so the server runs its new code.")
    except ValueError as exc:
        sys.exit(f"Refused: {exc}")
    finally:
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)


def apply(src, target, p=None, say=print):
    """Copy the code over, as --yes does. `p` is plan(src, target), worked
    out again when not given. Returns what happened, for the page."""
    p = p or plan(src, target)
    changed, new = p["changed"], p["new"]
    stamp = datetime.now().strftime("update-%Y%m%d-%H%M%S")
    snap = snapshot(target, f"before {stamp}")
    if snap:
        say("  git snapshot taken — that is the full undo.")
    arch = os.path.join(target, "brain", "archive", stamp)
    for rel in changed:                       # belt and braces beyond git
        keep = os.path.join(arch, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(keep), exist_ok=True)
        shutil.copy2(os.path.join(target, rel.replace("/", os.sep)), keep)
    for rel in changed + new:
        s = os.path.join(src, rel.replace("/", os.sep))
        d = os.path.join(target, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(d), exist_ok=True)
        shutil.copy2(s, d)
    if changed:
        say(f"  the replaced versions are in brain/archive/{stamp}/")

    added = merge_config(target, src)
    if added:
        say("  new settings added with defaults (yours kept): "
            + ", ".join(added))

    # Trust on update, as on first start (serve.py main): the code they just
    # chose to install is what the security alarm compares against. Without
    # it the Security card listed every safety file the update touched, and
    # on Windows nothing can approve that card. Code only: a changed setting
    # (the alarm's "state:" entries) still waits for them on the card.
    approved = approve_code(target)
    if approved:
        say("  the security alarm now knows this version's safety code")

    say("  rebuilding the pages…")
    # The updated install's own rebuild script, so its own list of pages.
    try:
        built = subprocess.run(
            [sys.executable, os.path.join(target, "brain", "tools",
                                          "rebuild.py")],
            cwd=target, capture_output=True, timeout=300).returncode == 0
    except Exception:
        built = False
    snapshot(target, f"after {stamp}: code updated, data untouched")
    return {"changed": len(changed), "new": len(new), "snapshot": snap,
            "archive": f"brain/archive/{stamp}/" if changed else "",
            "added": added, "approved": approved, "built": built}


if __name__ == "__main__":
    main()
