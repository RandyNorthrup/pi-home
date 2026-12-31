"""What the installer sets up, as far as that can be tested without a Raspberry Pi."""

from configparser import ConfigParser
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

import pytest

from pi_home import clean, packages, system

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
REAL_HELPER, BASH = packages.HELPER, "/bin/bash"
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
  "dpkg-query"*) if [[ -e there ]]; then echo "good installed"; fi; exit 1 ;;
esac
"""


@posix
@pytest.mark.parametrize(("names", "files", "code", "installs"), [
    (["good"], [], 0, True), (["good"], ["locked"], 0, True), (["good"], ["there"], 0, True), (["good"], ["broken"], 1, True), (["good", "go.+"], [], 3, False), (["goo"], [], 3, False),
])
def test_how_packages_are_installed(tmp_path, names, files, code, installs):
    """With programs that only write down what they are asked for."""
    for name in "dpkg", "dpkg-query", "apt-get", "apt-cache", "sleep":
        (tmp_path / name).write_text(FAKE)
        (tmp_path / name).chmod(0o755)
    for name in files:
        (tmp_path / name).write_text("")
    script = (SCRIPTS / "get-packages.sh").read_text(encoding="utf-8")
    assert script.count("\nexport PATH=") == script.count("\ncd /\n") == 1
    script = script.replace("export PATH=", f"export PATH={tmp_path}:").replace("\ncd /\n", f"\ncd {tmp_path}\n").replace("/var/lib/pi-home", str(tmp_path / "state"))
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "packages").write_text("before\n")
    answer = subprocess.run(["/bin/bash", "-p", "-c", script, "x", *names], capture_output=True, text=True, check=False)
    said = (tmp_path / "said").read_text().splitlines()
    assert answer.returncode == code and said.count("apt-get update") == (2 if "locked" in files else 1) and ("sleep 5" in said) == ("locked" in files)
    assert (f"apt-get install -y --no-install-recommends --no-remove -- {' '.join(names)}" in said) == installs and said[0] == "dpkg --configure -a"
    assert said[-1].startswith("apt-get clean") == (code == 0), "what has been downloaded goes, but not after a failure"
    assert (tmp_path / "state" / "packages").read_text() == ("before\ngood\n" if code == 0 and "there" not in files else "before\n"), "what somebody else has installed is not ours"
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


def test_after_a_fault_in_the_kernel_nobody_has_to_pull_the_plug():
    text = (SCRIPTS / "install.sh").read_text(encoding="utf-8")
    place, rule = re.search(r"^RESCUE=(.+)$", text, re.M)[1], re.search(r"printf '(.+)' >\"\$RESCUE\"", text)[1]
    assert re.fullmatch(r"/etc/sysctl\.d/[0-9a-z-]+\.conf", place) and rule.split("\\n") == ["kernel.panic_on_oops = 1", "kernel.panic = 10", ""]
    assert "$RESCUE" in next(line for line in text.splitlines() if line.startswith("  rm -f \"$UNIT\"")), "--remove takes it away"


# -- the sound, and who has Bluetooth ----------------------------------------------------------
SYSTEM = """#!/bin/bash
# Only knows the service of BlueALSA, as Debian has it, and writes down what gets started again.
cd "${0%/*}"
name="${0##*/}"
[[ "$name" != sudo ]] || while [[ $# -gt 0 && "$1" != systemctl ]]; do shift; done
echo "$name $*" >>said
case "$name $*" in
  "systemctl cat bluealsa.service") cat unit etc/systemd/system/bluealsa.service.d/*.conf 2>/dev/null; [[ -e unit ]] ;;
  "systemctl try-restart bluealsa.service") [[ -e unit ]] ;;
  "id -un"*) echo pi ;;
  "id -u"*) echo 1000 ;;
  dpkg-query*) echo "install ok installed" ;;
  "loginctl show-user"*) echo yes ;;
  "systemctl show"*) echo 0 ;;
esac
"""
UNIT = "[Service]\nType=dbus\nExecStart=/usr/bin/bluealsa -S -p a2dp-source -p a2dp-sink\nRestart=on-failure\n"


class Mixed:
    """A system on which Pi Home and Motion Studio get installed."""

    def __init__(self, folder):
        self.folder, self.root = folder, re.sub(r"^(\w):", lambda drive: f"/{drive[1].lower()}", folder.as_posix())      # as bash sees it
        for name in "systemctl", "sudo", "id", "dpkg-query", "loginctl", "prlimit", "sleep":
            (folder / name).write_text(SYSTEM, encoding="utf-8", newline="\n")
            (folder / name).chmod(0o755)
        text = (SCRIPTS / "sound.sh").read_text(encoding="utf-8").replace("[[ $EUID == 0 ]]", "true").replace("set -euo pipefail", f"set -euo pipefail\nexport PATH={self.root}:/usr/bin:/bin", 1)
        assert text.count("{1..50}") == 1
        text = text.replace("{1..50}", "1")     # nobody logs in here, so there is nothing to wait for
        self.text = re.sub(r"^(\w+)=/(etc|usr)/", rf"\1={self.root}/\2/", text, flags=re.M)

    def home(self, *words):
        """The installer of Pi Home, also after an update. Returns what has been started again."""
        (self.folder / "said").write_text("")
        script = self.folder / "sound.sh"
        script.write_text(self.text, encoding="utf-8", newline="\n")
        answer = subprocess.run([TOOL, script.as_posix(), *words], capture_output=True, text=True, check=False, env={**os.environ, "HOME_USER": "pi"})
        assert answer.returncode == 0, answer.stderr
        return re.findall(r"restart (.+)", (self.folder / "said").read_text())

    def studio(self):
        """Debian's package comes with Motion Studio, also after an update."""
        (self.folder / "unit").write_text(UNIT, encoding="utf-8", newline="\n")

    @property
    def runs(self):
        """What systemd would start: an empty line takes back all lines before it."""
        found = []
        for file in (self.folder / "unit", *sorted(self.folder.glob("etc/systemd/system/bluealsa.service.d/*.conf"))):
            for line in file.read_text().splitlines():
                if line.startswith("ExecStart="):
                    found = [*found, line[10:]] if line[10:] else []
        assert len(found) == 1
        return found[0]


TOOL = BASH if os.name == "posix" else "C:/Program Files/Git/bin/bash.exe"
tool = pytest.mark.skipif(not Path(TOOL).exists(), reason="needs bash")
ONLY_RECEIVES, MIXER = "bluealsa -S -p a2dp-sink", "pipewire.service wireplumber.service"


@tool
def test_only_pi_home(tmp_path):
    system = Mixed(tmp_path)
    assert MIXER in system.home() and system.home() == [], "and nothing starts again without a reason"
    rules = (tmp_path / "etc/wireplumber/wireplumber.conf.d/50-pi-home.conf").read_text()
    assert "a2dp_source" in rules and "a2dp_sink" not in rules and "monitor.bluez = disabled" not in rules
    assert re.search(r"name = (\S+),", rules)[1] == next(tmp_path.glob("usr/local/share/wireplumber/scripts/*")).name


@tool
def test_only_motion_studio(tmp_path):
    system = Mixed(tmp_path)
    system.studio()
    assert system.runs == "/usr/bin/bluealsa -S -p a2dp-source -p a2dp-sink", "as Debian has it: nobody else wants to send"


@tool
@pytest.mark.parametrize("order", ["home studio", "studio home", "home studio home", "studio home studio", "studio home home", "home studio studio home"])
def test_headphones_belong_to_pipewire_in_every_order(tmp_path, order):
    """Installed first or last, and after an update of one of them."""
    system, there = Mixed(tmp_path), set()
    for step in order.split():
        if step == "studio":
            system.studio()
        else:
            again = system.home()
            assert ("bluealsa.service" in again) == ("home" not in there and "studio" in there), "music of a phone stops only if it has to"
            assert (MIXER in again) == ("home" not in there)
        there.add(step)
    assert system.runs == ONLY_RECEIVES
    assert system.home("--remove") == ["bluealsa.service"]
    assert system.runs.endswith("-p a2dp-source -p a2dp-sink") and not [file for part in ("etc", "usr") for file in (tmp_path / part).rglob("*") if file.is_file()]


@tool
def test_a_change_of_somebody_else_counts_more(tmp_path):
    system = Mixed(tmp_path)
    system.studio()
    system.home()
    (tmp_path / "etc/systemd/system/bluealsa.service.d/override.conf").write_text("[Service]\nExecStart=\nExecStart=/opt/mine\n")
    assert system.runs == "/opt/mine"


# -- a tidy card ------------------------------------------------------------------------------
def _own(text):
    return set(re.search(r'^OWN="(.+?)"', text, re.M | re.S)[1].split())


def test_what_pi_home_itself_needs_never_goes():
    """Both lists are the same, and have everything in them that one of the scripts gets."""
    texts = {file.name: file.read_text(encoding="utf-8") for file in SCRIPTS.glob("*.sh")}
    assert _own(texts["storage.sh"]) == packages.OWN
    lists = [re.search(r"^get_missing (python3.+)$", texts["install.sh"], re.M)[1], re.search(r"\bget (git .+)$", texts["install.sh"], re.M)[1]]
    lists += [re.search(r"^ *for package in ([a-z][^;]+); do", texts[file], re.M)[1] for file in ("network.sh", "sound.sh", "share.sh")]
    assert {word for words in lists for word in words.split()} == packages.OWN


def test_both_sides_mean_the_same_logs():
    text = (SCRIPTS / "storage.sh").read_text(encoding="utf-8")
    assert int(re.search(r"^STAYS=(\d+)M", text, re.M)[1]) * 1_000_000 == clean.JOURNAL and int(re.search(r"^DAYS=(\d+)", text, re.M)[1]) * 86_400 == clean.OLD
    assert re.search(r"^HELPER=(.+)$", text, re.M)[1] == REAL_HELPER and re.search(r"^LIST=(.+)$", text, re.M)[1] == re.search(r"^LIST=(.+)$", (SCRIPTS / "get-packages.sh").read_text(encoding="utf-8"), re.M)[1]


APT = """#!{python}
# A small world of packages: "kodi" needs "libkodi", "old-kernel" is not needed by anybody, and "tool" of somebody else needs "libtool".
import pathlib, sys
here = pathlib.Path(__file__).resolve().parent
name, words = pathlib.Path(sys.argv[0]).name, sys.argv[1:]
read = lambda file: set((here / file).read_text().split())
write = lambda file, names: (here / file).write_text(" ".join(sorted(names)))
with open(here / "said", "a") as said:
    print(name, *words, file=said)
there, auto, needs = read("installed"), read("auto"), {"kodi": {"libkodi"}, "tool": {"libtool"}}
targets = [word for word in words[1:] if not word.startswith("-") and word not in ("remove", "autoremove")]
if name == "dpkg-query":
    print(*(f"{word} installed" for word in words[3:] if word in there), sep="\\n")
    sys.exit(any(word not in there for word in words[3:]))
if name == "apt-mark":
    write("auto", auto | set(targets) if words[0] == "auto" else auto - set(targets))
elif name == "apt-get" and "autoremove" in words:
    kept = there - auto
    kept |= {other for one in kept for other in needs.get(one, ())}
    print(*(f"Remv {one} [1]" for one in sorted(there - kept)), sep="\\n")
elif name == "apt-get" and "remove" in words:
    goes = set(targets) | ({"surprise"} if (here / "greedy").exists() else set())
    if "-s" in words:
        print(*(f"Remv {one} [1]" for one in sorted(goes)), sep="\\n")
    elif (here / "broken").exists():
        sys.exit("E: dpkg was interrupted")
    else:
        write("installed", there - goes)
elif name == "sudo":
    print((here / "needed").read_text())
    sys.exit((here / "wrong").exists())
"""


@pytest.fixture()
def tidy(tmp_path):
    """Runs storage.sh with made-up programs, and with all of its files in one folder."""
    for name in "apt-get", "apt-mark", "dpkg", "dpkg-query", "journalctl", "sudo", "systemctl", "systemd-analyze", "visudo", "renice", "ionice", "getent", "sleep":
        (tmp_path / name).write_text(APT.replace("{python}", Path(sys.executable).as_posix()))
        (tmp_path / name).chmod(0o755)
    for name, text in {"installed": "git kodi libkodi libtool old-kernel shared tool", "auto": "libkodi libtool old-kernel", "needed": "", "said": ""}.items():
        (tmp_path / name).write_text(text)
    for folder in "log/apt", "log/journal/x", "lib", "etc/sudoers.d", "usr":
        (tmp_path / folder).mkdir(parents=True)
    root = tmp_path.as_posix()
    text = (SCRIPTS / "storage.sh").read_text(encoding="utf-8")
    text = text.replace("export PATH=", f"export PATH={root}:").replace("[[ $EUID == 0 ]]", "true").replace("-o root -g root ", "")
    for start, place in ("/usr/local/lib", "usr"), ("/etc", "etc"), ("/var/lib", "lib"), ("/var/log", "log"):
        text = re.sub(rf"^(\w+)={start}", rf"\1={root}/{place}", text, flags=re.M)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "storage.sh").write_text(text, encoding="utf-8", newline="\n")

    def run(*words):
        answer = subprocess.run([BASH, "-p", f"{root}/scripts/storage.sh", *words], capture_output=True, text=True, check=False, env={**os.environ, "HOME_USER": "pi"})
        run.said = (tmp_path / "said").read_text().splitlines()
        run.error = answer.stderr
        (tmp_path / "said").write_text("")
        return answer.returncode
    return run


HISTORY = """
Start-Date: 2026-12-01  10:00:00
Commandline: apt-get install -y --no-install-recommends --no-remove -- kodi shared
Requested-By: pi (1000)
Install: libkodi:armhf (3:21.2+dfsg-4, automatic), kodi:armhf (3:21.2+dfsg-4), shared:armhf (1.0), libx:armhf (2, automatic)
End-Date: 2026-12-01  10:01:00

Start-Date: 2026-12-02  10:00:00
Commandline: apt install tool shared
Install: tool:armhf (1), shared:armhf (1.0), libtool:armhf (1, automatic)
End-Date: 2026-12-02  10:01:00
"""


@posix
def test_the_helper_is_set_up_again_without_harm(tidy, tmp_path):
    (tmp_path / "log" / "apt" / "history.log").write_text(HISTORY)
    assert tidy() == 0, tidy.error
    assert (tmp_path / "lib" / "pi-home" / "packages").read_text() == "kodi\n", "only what Pi Home has brought, and what nobody else has asked for"
    rights = (tmp_path / "etc" / "sudoers.d" / "pi-home-storage").read_text()
    helper = tmp_path / "usr" / "pi-home" / "storage"
    assert rights == f"pi ALL=(root) NOPASSWD: {helper} clean, {helper} packages\n" and helper.stat().st_mode & 0o777 == 0o755
    assert "SystemMaxUse=50M" in (tmp_path / "etc" / "systemd" / "journald.conf.d" / "60-pi-home.conf").read_text() and "systemctl restart systemd-journald" in tidy.said
    assert (tmp_path / "etc" / "pi-home" / "storage").read_text() == f"pi\n{tmp_path}\n"
    (tmp_path / "lib" / "pi-home" / "packages").write_text("other\n")
    assert tidy() == 0 and (tmp_path / "lib" / "pi-home" / "packages").read_text() == "other\n" and "systemctl restart systemd-journald" not in tidy.said, "a second time changes nothing"
    assert not any(line.startswith("apt") for line in tidy.said), "setting it up removes nothing"
    assert tidy("--remove") == 0 and not [file for folder in ("etc", "usr", "lib") for file in (tmp_path / folder).rglob("*") if file.is_file()]


@posix
@pytest.mark.parametrize("words", [["clean", "x"], ["packages", "git"], ["-o", "x"], ["; reboot"], ["cleanup"]])
def test_the_helper_takes_nothing_else(tidy, words):
    assert tidy(*words) == 2 and not any(line.startswith(("apt", "journal")) for line in tidy.said)


@posix
def test_old_logs_and_downloads_go(tidy, tmp_path):
    old = time.time() - 15 * 86400
    names = {"syslog.1": True, "dpkg.log.2.gz": True, "apt/term.log.1.xz": True, "syslog": False, "journal/x/system@1.journal": False, "journal/x/a.old": False, "apt/history.log": False, "a/b/c.gz": False}
    for name in names:
        (tmp_path / "log" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "log" / name).write_text("x")
        os.utime(tmp_path / "log" / name, (old, old))
    (tmp_path / "log" / "young.gz").write_text("x")
    assert tidy("clean") == 0, tidy.error
    assert "apt-get clean -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache=" in tidy.said and "journalctl --quiet --vacuum-size=20M" in tidy.said
    assert {name: not (tmp_path / "log" / name).exists() for name in names} == names and (tmp_path / "log" / "young.gz").exists()


@posix
def test_only_packages_go_that_pi_home_has_brought_and_that_no_app_needs(tidy, tmp_path):
    (tmp_path / "log" / "apt" / "history.log").write_text(HISTORY)
    listed = tmp_path / "lib" / "pi-home" / "packages"
    assert tidy() == 0
    (tmp_path / "needed").write_text("kodi")
    assert tidy("packages") == 0 and "kodi" in (tmp_path / "installed").read_text().split() and not any("remove" in line for line in tidy.said)
    (tmp_path / "needed").write_text("")
    for trouble, code in ("wrong", 3), ("greedy", 4), ("broken", 1):
        (tmp_path / trouble).write_text("")
        assert tidy("packages") == code and listed.read_text() == "kodi\n" and "kodi" not in (tmp_path / "auto").read_text().split(), trouble
        (tmp_path / trouble).unlink()
    assert tidy("packages") == 0, tidy.error
    assert (tmp_path / "installed").read_text() == "git libtool old-kernel shared tool" and listed.read_text() == "", "what was not needed before is not our business"
    assert tidy("packages") == 0 and not any("remove" in line for line in tidy.said)


@posix
def test_what_pi_home_needs_stays_even_if_it_came_with_an_app(tidy, tmp_path):
    assert tidy() == 0
    (tmp_path / "lib" / "pi-home" / "packages").write_text("git\nkodi\n; reboot\n")
    (tmp_path / "auto").write_text("git libkodi libtool old-kernel")
    assert tidy("packages") == 0
    assert (tmp_path / "installed").read_text() == "git libtool old-kernel shared tool" and (tmp_path / "lib" / "pi-home" / "packages").read_text() == "git\n"
