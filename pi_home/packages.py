"""Packages of Raspberry Pi OS: which ones are missing, what they cost, and which ones nobody needs any more.

All questions go to dpkg and apt as an ordinary user, and apt only plays through what it
would do. Two small helpers of the installer do it for real: get-packages.sh and storage.sh.
"""

import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

log = logging.getLogger(__name__)

HELPER = "/usr/local/lib/pi-home/storage"           # storage.sh puts itself there. It knows exactly two words, "clean" and "packages"
LIST = Path("/var/lib/pi-home/packages")            # what get-packages.sh has brought. Nothing else is ever removed
STATES = Path("/var/lib/apt/extended_states")       # what apt knows about who wanted a package
SLOW = 180                                          # seconds for a question
OWN = frozenset("""git ca-certificates python3-numpy python3-pil python3-pygame python3-qrcode python3-nacl iw nftables dnsmasq-base polkitd wireless-regdb
pipewire pipewire-bin pipewire-alsa wireplumber rtkit libspa-0.2-bluetooth samba wsdd2""".split())      # those of Pi Home itself. storage.sh has the same ones
COMES = re.compile(r"^Inst (\S+) (\[\S*\] )?\((\S+)", re.M)
GOES = re.compile(r"^Remv (\S+)", re.M)


def missing(packages):
    """Those packages of Raspberry Pi OS that are not installed. None on other systems."""
    if not packages or shutil.which("dpkg-query") is None:
        return []
    answer = subprocess.run(["dpkg-query", "-W", "-f", "${Package} ${db:Status-Status}\n", *packages], capture_output=True, text=True, check=False)  # noqa: S607
    there = {line.split()[0] for line in answer.stdout.splitlines() if line.endswith(" installed")}
    return [name for name in packages if name not in there]


def _ask(*words):
    """What a program of the system says, or None if it could not tell."""
    try:
        answer = subprocess.run(words, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=SLOW, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired) as error:
        log.warning("%s: %s", words[0], error)
        return None
    if answer.returncode:
        log.info("%s: %s", " ".join(words[:3]), answer.stderr.strip()[-300:])
        return None
    return answer.stdout


def has_helper():
    return Path(HELPER).exists()


def clean(what):
    """Let the helper remove something: with "clean" downloaded packages and old logs, with "packages" those that no app needs. Returns whether that has worked."""
    try:
        answer = subprocess.run(["/usr/bin/sudo", "-n", HELPER, what], stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=10 * SLOW)
    except (OSError, subprocess.TimeoutExpired) as error:
        log.error("%s could not be done: %s", what, error)
        return False
    if answer.returncode:
        log.error("%s: %s", what, (answer.stderr or answer.stdout).strip()[-600:])
    return not answer.returncode


# -- what an app costs ------------------------------------------------------------------------
def cost(packages):
    """(bytes to download, bytes on the card afterwards) of those that are missing, with all that they need. None if apt cannot tell."""
    wanted = missing(packages)
    if not wanted:
        return 0, 0
    said = _ask("apt-get", "-s", "install", "--no-install-recommends", "--no-remove", "--", *wanted)
    coming = {(name.split(":")[0], version): bool(old) for name, old, version in COMES.findall(said or "")}
    facts = _ask("apt-cache", "show", *(f"{name}={version}" for name, version in coming)) if coming else None
    if not facts:
        return None
    sizes = {}
    for part in facts.split("\n\n"):
        found = dict(re.findall(r"^(Package|Version|Size|Installed-Size): (\S+)$", part, re.M))
        if (key := (found.get("Package"), found.get("Version"))) in coming and "Size" in found:
            sizes[key] = int(found["Size"]), int(found.get("Installed-Size", 0)) * 1024
    if len(sizes) < len(coming):
        return None
    return sum(size for size, _ in sizes.values()), sum(size for key, (_, size) in sizes.items() if not coming[key])     # one that is only renewed takes no more room than before


# -- what nobody needs ------------------------------------------------------------------------
def brought():
    """The packages that Pi Home has installed for apps."""
    try:
        return set(LIST.read_text(encoding="utf-8").split()) - OWN
    except (OSError, UnicodeDecodeError):
        return set()


def unneeded(apps, without=""):
    """Those of them that no app needs. ``without``: the id of an app that is about to go."""
    rest = brought() - {package for app in apps if app.id != without for package in app.packages}
    return sorted(rest - set(missing(sorted(rest)))) if rest else []


def going(names, apps=(), without=""):
    """(all packages that would go with these, how many bytes that frees). apt decides that: what others need stays. ``apps``, ``without``: as above. What they need stays as well, even if it has come with one of these."""
    if not names:
        return (), 0
    kind = (_ask("dpkg", "--print-architecture") or "").strip()
    try:
        known = [part for part in STATES.read_text(encoding="utf-8").split("\n\n") if part.strip()] if STATES.exists() else []
    except (OSError, UnicodeDecodeError):
        return (), 0
    wanted = OWN | {package for app in apps if app.id != without for package in app.packages}
    known = [part.strip("\n") for part in known if (found := re.search(r"^Package: (\S+)$", part, re.M)) and found[1] not in wanted | set(names)]      # one without a mark is there because somebody wants it
    marks = [f"Package: {name}\nArchitecture: {kind}\nAuto-Installed: 1" for name in names]
    found = []
    with tempfile.TemporaryDirectory(dir=os.environ.get("RUNTIME_DIRECTORY")) as folder:
        for number, parts in enumerate((known, known + marks)):       # once as it is, and once as if nobody had wanted them
            file = Path(folder) / f"states{number}"
            file.write_text("\n\n".join(parts) + "\n\n", encoding="utf-8")
            said = _ask("apt-get", "-s", "-o", f"Dir::State::extended_states={file}", "autoremove")
            if said is None:
                return (), 0
            found.append(set(GOES.findall(said)))
    gone = sorted(found[1] - found[0])      # what was not needed before is not our business
    if not gone:
        return (), 0
    sizes = re.findall(r"^\S+ (\d+)$", _ask("dpkg-query", "-W", "-f", "${Package} ${Installed-Size}\n", *gone) or "", re.M)
    return tuple(gone), sum(map(int, sizes)) * 1024
