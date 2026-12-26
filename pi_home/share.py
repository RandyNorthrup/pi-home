"""The switch "Share files in the network": the folder of files.py for every computer, as a network drive.

Samba does the work, and scripts/share.sh sets it up: with only this folder, only for
the networks that the Raspberry Pi is in, and with a name and a password of its own.
Samba is not even installed until somebody uses the switch for the first time, and it
does not run while the switch is off.

The installer allows the user of Pi Home exactly two commands for this: "share on",
which reads the password, and "share off".
"""

from dataclasses import dataclass, replace
import json
import logging
import os
from pathlib import Path
import secrets
import socket
import subprocess
import threading

from .store import missing

log = logging.getLogger(__name__)

HELPER = Path("/usr/local/lib/pi-home/share")
UNIT = "pi-home-share"
USER = "files"                      # the name that people type. share.sh has the same one
FOLDER = "Files"
SLOW = 1_800                        # seconds that getting Samba may take
NO_PACKAGES, TAKEN = 3, 4           # how share.sh says what went wrong
SAY = {
    NO_PACKAGES: "Samba could not be installed. Is this Raspberry Pi connected to the internet?",
    TAKEN: "Another program on this Raspberry Pi shares files already. So Pi Home leaves that to it.",
}
FAILED = "That did not work. Please run once: sudo pi-home/scripts/install.sh"


@dataclass(frozen=True)
class Now:
    there: bool = False             # whether the installer has set it up
    on: bool = False
    busy: str = ""                  # what happens right now
    note: str = ""                  # what went wrong
    password: str = ""


def invent():
    """A password that is easy to type with a phone: four words that do not exist, without capitals, digits and signs.

    It has 51 bits, because somebody in the same network could listen and then try passwords at home."""
    return " ".join("".join(secrets.choice(letters) for letters in ("bdfghjklmnprstvwz", "aeiou") * 2) for _ in range(4))


class Share:
    """Others read ``now`` and call ``switch``."""

    def __init__(self, file=None):
        self.file, self.now = Path(file or Path.home() / ".pi_home_share.json"), Now()
        self._lock = threading.Lock()
        self.now = Now(there=HELPER.exists(), password=self._read())
        if self.now.there:
            self._start(self._ask)

    @staticmethod
    def _start(work, *words):
        threading.Thread(target=work, args=words, daemon=True, name="share").start()

    def _change(self, **facts):
        self.now = replace(self.now, **facts)

    def _ask(self):
        """After a start: whether it is on. The system knows that, and nobody else."""
        try:
            answer = subprocess.run(["/usr/bin/systemctl", "is-enabled", "--quiet", UNIT], capture_output=True, check=False)
            self._change(on=answer.returncode == 0)
        except OSError as error:
            log.error("nobody knows whether files are shared: %s", error)

    # -- the password ---------------------------------------------------------------------------
    def _read(self):
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
            return data["password"] if isinstance(data["password"], str) else ""
        except (OSError, ValueError, KeyError, TypeError):
            return ""

    def _keep(self, password):
        """Only the user of Pi Home can read it."""
        fresh = self.file.with_suffix(".new")
        fresh.unlink(missing_ok=True)
        with open(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
            json.dump({"password": password}, file)
        fresh.replace(self.file)

    # -- the switch ----------------------------------------------------------------------------------
    def switch(self, on, *, renew=False):
        """``renew``: with another password, so that those who know the old one stay outside."""
        with self._lock:
            if not self.now.there or self.now.busy:
                return
            self._change(busy="Turning it on" if on else "Turning it off", note="")
        self._start(self._work, on, renew)

    def _work(self, on, renew):
        try:
            password = self.now.password
            if on and (renew or not password):
                password = invent()
                self._keep(password)
            if on and missing(("samba",)):
                self._change(busy="Getting Samba. This takes some minutes the first time")
            code = self._run("on" if on else "off", password)
            self._change(on=on, password=password)
            if code:
                self._change(note=SAY.get(code, FAILED))
                self._ask()
        except OSError as error:
            log.error("the share: %s", error)
            self._change(note=FAILED)
        finally:
            self._change(busy="")

    @staticmethod
    def _run(what, password):
        try:
            answer = subprocess.run(["/usr/bin/sudo", "-n", str(HELPER), what], input=f"{password}\n" if what == "on" else "", capture_output=True, text=True, check=False, timeout=SLOW)
        except subprocess.TimeoutExpired:
            return NO_PACKAGES
        if answer.returncode:
            log.error("the share: %s", answer.stderr.strip()[-600:])
        return answer.returncode


# -- what people have to type ---------------------------------------------------------------------
def name():
    return socket.gethostname().split(".")[0]


def windows(host):
    return rf"\\{host}\{FOLDER}"


def others(host):
    """On a Mac, an iPhone, an iPad, Android and Linux."""
    return f"smb://{host}/{FOLDER}"


def addresses(now):
    """Of this Raspberry Pi, for whoever cannot find it by its name. ``now``: network.Now"""
    return [address for address in dict.fromkeys((now.wifi_address, now.cable_address.split(":")[0], now.portal.split(":")[0] if now.hotspot else "", now.bluetooth)) if address]


def describe(share, net):
    """For the page. Only those who know the code from the display get this."""
    now = share.now
    facts = {"there": now.there, "on": now.on, "busy": now.busy, "note": now.note}
    if now.on:
        near = addresses(net.now) if net is not None else []
        facts.update(user=USER, password=now.password, windows=windows(name()), others=others(f"{name()}.local"), near=[[windows(address), others(address)] for address in near])
    return facts
