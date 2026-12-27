"""What the installer sets up, as far as that can be tested without a Raspberry Pi."""

from configparser import ConfigParser
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

from pi_home import system

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
posix = pytest.mark.skipif(sys.platform != "linux", reason="needs Linux")


@posix
@pytest.mark.parametrize(("done", "old"), [(None, True), ("", True), (str(system.LEVEL - 1), True), (str(system.LEVEL), False), (str(system.LEVEL + 1), False)])
def test_when_the_installer_has_to_run_again(tmp_path, monkeypatch, done, old):
    monkeypatch.setattr(system, "DONE", tmp_path / "level")
    monkeypatch.setattr(system, "UNIT", tmp_path / "unit")
    monkeypatch.setenv("INVOCATION_ID", "x")    # as in every terminal of a desktop that systemd has started
    if done is not None:
        (tmp_path / "level").write_text(done)
    assert not system.is_old(), "nobody has installed Pi Home"
    unit = (SCRIPTS / "pi-home.service").read_text(encoding="utf-8")
    (tmp_path / "unit").write_text(unit.replace("@FOLDER@", str(tmp_path)))
    assert not system.is_old(), "somebody tries another copy than the one that is installed"
    (tmp_path / "unit").write_text(unit.replace("@FOLDER@", str(SCRIPTS.parent)))
    assert system.is_old() == old


@posix
@pytest.mark.parametrize("code", [0, 1])
def test_somebody_is_asked_to_help_only_if_it_does_not_work(monkeypatch, code):
    asked, said = [], []
    monkeypatch.setattr(system.subprocess, "run", lambda command, **_: asked.append(command) or subprocess.CompletedProcess(command, code, "", "sudo: a password is required"))
    system.renew(said.append).join(5)
    assert asked[0][:2] == ["/usr/bin/sudo", "-n"] and asked[0][-1].endswith("scripts/install.sh") and "--setenv=NO_RESTART=1" in asked[0]
    assert said == [system.BY_HAND if code else ""]


def _bluetooth(tmp_path, text):
    """Runs the part of bluetooth.sh that writes the settings of BlueZ."""
    code = re.search(r"<<'PYTHON'\n(.*?)\nPYTHON\n", (SCRIPTS / "bluetooth.sh").read_text(encoding="utf-8"), re.S)[1]
    (tmp_path / "main.conf").write_text(text, encoding="utf-8")
    return subprocess.run([sys.executable, "-I", "-", str(tmp_path / "main.conf")], input=code, capture_output=True, encoding="utf-8", check=True).stdout


def test_the_settings_of_bluetooth(tmp_path):
    """An Xbox controller needs these. What somebody else has set stays, and so do the comments."""
    text = _bluetooth(tmp_path, "[General]\nClass = 0x200414\n#Name = BlueZ\n# Privacy = off, or device\n#Privacy = off\n\n[LE]\n#MinConnectionInterval=\nMaxConnectionInterval=400\n\n[Policy]\n#Privacy = of others\n")
    found = ConfigParser()
    found.read_string(text)
    assert dict(found["General"]) == {"class": "0x200414", "privacy": "device"}
    assert dict(found["LE"]) == {"minconnectioninterval": "9", "maxconnectioninterval": "12", "connectionlatency": "0", "connectionsupervisiontimeout": "300"}
    assert "#Name = BlueZ\n" in text and text.endswith("[Policy]\n#Privacy = of others\n")
    assert _bluetooth(tmp_path, text) == text, "a second time changes nothing"
    found.clear()
    found.read_string(_bluetooth(tmp_path, ""))
    assert found["General"]["Privacy"] == "device" and len(found["LE"]) == 4


def test_the_installer_finds_the_level():
    line = next(line for line in (SCRIPTS / "install.sh").read_text(encoding="utf-8").splitlines() if "LEVEL =" in line)
    code = re.search(r"-c '(.+?)' ", line)[1]
    answer = subprocess.run([sys.executable, "-I", "-c", code, str(Path(system.__file__))], capture_output=True, text=True, check=True)
    assert answer.stdout.strip() == str(system.LEVEL)


@posix
@pytest.mark.parametrize(("names", "good"), [
    (["python3-opencv", "g++", "libstdc++6", "gcc"], True), ([], False), (["openssh-server-"], False), (["-o", "x"], False), (["--reinstall"], False), (["./x.deb"], False),
    (["/tmp/x.deb"], False), (["a=1"], False), (["a/b"], False), (["x*"], False), (["A"], False), (["gcc", "sudo-"], False), (["a b"], False), (["gcc\nx"], False), (["x"] * 101, False),
])
def test_only_names_of_packages_become_root(names, good):
    answer = subprocess.run(["/bin/bash", "-p", str(SCRIPTS / "get-packages.sh"), *names], env={**os.environ, "PI_HOME_CHECK_ONLY": "1"}, capture_output=True, text=True, check=False)
    assert (answer.returncode == 0) == good, answer.stderr


FAKE = """#!/bin/bash
echo "$(basename "$0") $*" >>said
case "$(basename "$0") $*" in
  "apt-get update") if [[ -e locked ]]; then rm locked; echo "E: Could not get lock /var/lib/apt/lists/lock. It is held by process 5" >&2; exit 100; fi ;;
  "apt-cache pkgnames good") echo good; echo good-doc ;;
  "apt-get install"*) if [[ -e broken ]]; then echo "E: no internet" >&2; exit 100; fi ;;
esac
"""


@posix
@pytest.mark.parametrize(("names", "files", "code", "installs"), [
    (["good"], [], 0, True), (["good"], ["locked"], 0, True), (["good"], ["broken"], 1, True), (["good", "go.+"], [], 3, False), (["goo"], [], 3, False),
])
def test_how_packages_are_installed(tmp_path, names, files, code, installs):
    """With programs that only write down what they are asked for."""
    for name in "dpkg", "apt-get", "apt-cache", "sleep":
        (tmp_path / name).write_text(FAKE)
        (tmp_path / name).chmod(0o755)
    for name in files:
        (tmp_path / name).write_text("")
    script = (SCRIPTS / "get-packages.sh").read_text(encoding="utf-8")
    assert script.count("\nexport PATH=") == script.count("\ncd /\n") == 1
    script = script.replace("export PATH=", f"export PATH={tmp_path}:").replace("\ncd /\n", f"\ncd {tmp_path}\n")
    answer = subprocess.run(["/bin/bash", "-p", "-c", script, "x", *names], capture_output=True, text=True, check=False)
    said = (tmp_path / "said").read_text().splitlines()
    assert answer.returncode == code and said.count("apt-get update") == (2 if "locked" in files else 1) and ("sleep 5" in said) == ("locked" in files)
    assert (said[-1] == f"apt-get install -y --no-install-recommends --no-remove -- {' '.join(names)}") == installs and said[0] == "dpkg --configure -a"
    assert "broken" not in files or "no internet" in answer.stderr


@posix
@pytest.mark.skipif(shutil.which("visudo") is None, reason="needs sudo")
def test_the_rights_are_exactly_these(tmp_path):
    text = (SCRIPTS / "install.sh").read_text(encoding="utf-8")
    rule = re.search(r'echo "(\$\{WHO\} ALL=.+?)" >"\$DRAFT"', text)[1].replace("${WHO}", "pi").replace("${HELPER}", re.search(r"^HELPER=(.+)$", text, re.M)[1])
    assert rule == "pi ALL=(root) NOPASSWD: /usr/bin/systemctl poweroff, /usr/bin/systemctl reboot, /usr/local/lib/pi-home/get-packages"
    (tmp_path / "rule").write_text(rule + "\n")
    (tmp_path / "rule").chmod(0o440)
    subprocess.run(["visudo", "-cqf", str(tmp_path / "rule")], check=True)
