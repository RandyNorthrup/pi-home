"""What install.sh has set up in the system, and doing that again when a new version of Pi Home needs more.

Pi Home can replace its own files, but not the service, the rights and the network
that the installer has made. When one of those changes, LEVEL grows by one. The next
start then runs the installer. On most Raspberry Pis the first user may do that
without a password. Where that is not so, somebody has to run it once by hand.
"""

import logging
import os
from pathlib import Path
import subprocess
import threading

log = logging.getLogger(__name__)

LEVEL = 11
DONE, UNIT = Path("/etc/pi-home/level"), Path("/etc/systemd/system/pi-home.service")
SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "install.sh"
BY_HAND = "Pi Home has a new version of itself. Please run this once: sudo pi-home/scripts/install.sh"


def is_old():
    """Whether the installer has to run again. Never for a copy that has not been installed."""
    if not _is_installed():
        return False
    try:
        return int(DONE.read_text()) < LEVEL
    except (OSError, ValueError):
        return True


def _is_installed():
    """Whether the service that starts with the Raspberry Pi is this copy, and not only some copy that somebody tries."""
    try:
        text = UNIT.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    folder = next((line.partition("=")[2].strip() for line in text.splitlines() if line.startswith("WorkingDirectory=")), "")
    return bool(folder) and Path(folder).resolve() == SCRIPT.parent.parent


def renew(tell):
    """Run the installer in the background. ``tell`` gets "" when Pi Home may start again, or what somebody has to do."""
    def work():
        log.info("the installer runs again")
        # Not a part of this service, so that it goes on if the service ends. It does not start
        # the service again: somebody may just have started an app.
        answer = subprocess.run(["/usr/bin/sudo", "-n", "/usr/bin/systemd-run", "--quiet", "--collect", "--pipe", "--wait", f"--setenv=HOME_USER={_me()}", "--setenv=NO_RESTART=1", str(SCRIPT)],
                                capture_output=True, text=True, check=False)
        if answer.returncode:
            log.error("the installer did not work: %s", (answer.stderr or answer.stdout).strip()[-600:])
        tell(BY_HAND if answer.returncode else "")

    thread = threading.Thread(target=work, daemon=True, name="installer")
    thread.start()
    return thread


def _me():
    import pwd
    return pwd.getpwuid(os.getuid()).pw_name
