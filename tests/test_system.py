"""What the installer sets up, as far as that can be tested without a Raspberry Pi."""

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
    assert asked[0][:2] == ["/usr/bin/sudo", "-n"] and asked[0][-1].endswith("scripts/install.sh") and said == ([system.BY_HAND] if code else [])


def test_the_installer_finds_the_level():
    line = next(line for line in (SCRIPTS / "install.sh").read_text(encoding="utf-8").splitlines() if "LEVEL =" in line)
    code = re.search(r"-c '(.+?)' ", line)[1]
    answer = subprocess.run([sys.executable, "-I", "-c", code, str(Path(system.__file__))], capture_output=True, text=True, check=True)
    assert answer.stdout.strip() == str(system.LEVEL)


@posix
@pytest.mark.parametrize(("names", "good"), [
    (["python3-opencv", "g++", "libstdc++6", "gcc"], True), ([], False), (["openssh-server-"], False), (["-o", "x"], False), (["--reinstall"], False), (["./x.deb"], False),
    (["/tmp/x.deb"], False), (["a=1"], False), (["a/b"], False), (["x*"], False), (["A"], False), (["gcc", "sudo-"], False), (["a b"], False), (["gcc\nx"], False), (["x"] * 41, False),
])
def test_only_names_of_packages_become_root(names, good):
    answer = subprocess.run(["/bin/bash", "-p", str(SCRIPTS / "get-packages.sh"), *names], env={**os.environ, "PI_HOME_CHECK_ONLY": "1"}, capture_output=True, text=True, check=False)
    assert (answer.returncode == 0) == good, answer.stderr


@posix
@pytest.mark.skipif(shutil.which("visudo") is None, reason="needs sudo")
def test_the_rights_are_exactly_these(tmp_path):
    text = (SCRIPTS / "install.sh").read_text(encoding="utf-8")
    rule = re.search(r'echo "(\$\{WHO\} ALL=.+?)" >"\$DRAFT"', text)[1].replace("${WHO}", "pi").replace("${HELPER}", re.search(r"^HELPER=(.+)$", text, re.M)[1])
    assert rule == "pi ALL=(root) NOPASSWD: /usr/bin/systemctl poweroff, /usr/bin/systemctl reboot, /usr/local/lib/pi-home/get-packages"
    (tmp_path / "rule").write_text(rule + "\n")
    (tmp_path / "rule").chmod(0o440)
    subprocess.run(["visudo", "-cqf", str(tmp_path / "rule")], check=True)
