#!/usr/bin/env python3
"""The Touch ID helpers, set up from the page (21 Dec, the page-only plan).

    python3 brain/tools/touchid.py          # which helpers are built

brainconfirm is the bare "is it her?" check behind switching on a run or a
browser helper and approving a safety change. It holds no secret, so the
server builds it on its first start when the Mac has Apple's developer tools
(serve.main, before the security alarm records its first state). Until it
exists those switches refuse on a Mac: her decision of 21 Dec, so a missing
helper never quietly turns a fingerprint into a click.

brainmail guards the mail password, and the Keychain trusts its exact build,
so it is built only on her click and never rebuilt here (make_brainmail.sh
says why). Building is make_brainmail.sh, the one script the alarm watches.
"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HELPERS = ("brainconfirm", "brainmail")
NOT_SET_UP = ("Touch ID isn't set up yet. Press Set up Touch ID under the "
              "hood, in Connections, then try again.")


def path(name):
    return os.path.join(HERE, ".bin", name)


def built(name="brainconfirm"):
    return os.access(path(name), os.X_OK)


def tools_ready():
    """Apple's developer tools are installed. /usr/bin/swiftc is there on
    every Mac, and without the tools it pops an install dialog instead of
    compiling, so xcode-select is asked first."""
    if sys.platform != "darwin" or not shutil.which("swiftc"):
        return False
    try:
        r = subprocess.run(["xcode-select", "-p"], capture_output=True,
                           timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def build(name):
    """Build one helper. True when it is built; raises with a sentence she
    can act on otherwise."""
    if name not in HELPERS:
        raise ValueError("no such helper")
    if sys.platform != "darwin":
        raise ValueError("Touch ID exists only on a Mac")
    if name == "brainmail" and built(name):
        # A rebuild locks her out of the password until she re-trusts it.
        raise ValueError("the mail lock is already built")
    if not tools_ready():
        raise ValueError("Apple's developer tools aren't installed")
    r = subprocess.run(["zsh", os.path.join(HERE, "make_brainmail.sh"), name],
                       capture_output=True, text=True, timeout=600)
    if r.returncode != 0 or not built(name):
        last = ((r.stderr or r.stdout or "").strip().splitlines() or [""])[-1]
        raise ValueError("the build failed" + (": " + last[:160] if last else ""))
    return True


def install_tools():
    """Open Apple's own installer for the developer tools (a macOS window
    she clicks through, about ten minutes). Never waits for it."""
    subprocess.Popen(["xcode-select", "--install"], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def ensure_confirm():
    """At the server's start: build brainconfirm if it is missing and can be
    built. Never raises; a Mac without the tools gets the page's button."""
    if sys.platform != "darwin" or built("brainconfirm"):
        return False
    try:
        return tools_ready() and build("brainconfirm")
    except Exception:                                   # noqa: BLE001
        return False


def confirm(reason):
    """Her fingerprint. True when she touched, False when she didn't. Off a
    Mac there is no fingerprint and this returns None, so the caller keeps
    its own confirm step. On a Mac without the helper it refuses."""
    if sys.platform != "darwin":
        return None
    if not built("brainconfirm"):
        raise ValueError(NOT_SET_UP)
    r = subprocess.run([path("brainconfirm"), reason], capture_output=True,
                       timeout=180)
    return r.returncode == 0


if __name__ == "__main__":
    for n in HELPERS:
        print(f"  {n:<13} {'built' if built(n) else 'not built'}")
    print(f"  developer tools {'ready' if tools_ready() else 'missing'}")
