"""The switch for the network share, and the script that does the work as root, with stand-ins for all programs."""

from configparser import ConfigParser
import os
from pathlib import Path
import re
import subprocess
import time

import pytest

from pi_home import files, network, share
from pi_home.share import Share

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "share.sh"
BASH = "/bin/bash" if os.name == "posix" else "C:/Program Files/Git/bin/bash.exe"      # never the one of Windows, which would start a virtual machine
WORDS = "ruba mito kesa nolu"
bash = pytest.mark.skipif(not Path(BASH).exists(), reason="needs bash")


# -- the switch -------------------------------------------------------------------------------------
@pytest.fixture()
def switch(monkeypatch):
    """A share whose helper only remembers what it was told. ``answers``: what it says, by command."""
    share.HELPER.write_text("")
    said, answers = [], {"on": 0, "off": 0, "is-enabled": 1, "missing": []}

    def run(command, input="", **_):
        said.append((command[-1] if "is-enabled" not in command else "is-enabled", input))
        return subprocess.CompletedProcess(command, answers[said[-1][0]], "", "a reason")

    monkeypatch.setattr(share.subprocess, "run", run)
    monkeypatch.setattr(share, "missing", lambda _: answers["missing"])
    found = Share()
    found.said, found.answers = said, answers
    wait(lambda: said)
    said.clear()
    return found


def wait(until):
    end = time.monotonic() + 5
    while not until() and time.monotonic() < end:
        time.sleep(0.005)
    assert until()


def turn(share, on, **more):
    share.switch(on, **more)
    wait(lambda: not share.now.busy)


def test_it_is_off_and_not_there_without_the_installer():
    found = Share()
    assert not found.now.there and not found.now.on
    found.switch(True)
    assert not found.now.busy and not found.file.exists()


def test_turning_it_on_and_off(switch):
    turn(switch, True)
    password = switch.now.password
    assert switch.now.on and re.fullmatch(r"([a-z]{4} ){3}[a-z]{4}", password) and switch.said == [("on", f"{password}\n")], "nobody sees it in the list of processes"
    turn(switch, False)
    assert not switch.now.on and switch.said[1:] == [("off", "")]
    turn(switch, True)
    assert switch.now.password == password and Share().now.password == password, "computers that know it need not ask again"
    turn(switch, True, renew=True)
    assert switch.now.password != password and switch.said[-1] == ("on", f"{switch.now.password}\n") and Share().now.password == switch.now.password
    if os.name == "posix":
        assert switch.file.stat().st_mode & 0o777 == 0o600


def test_the_system_knows_whether_it_is_on(switch):
    switch.answers["is-enabled"] = 0
    again = Share()
    wait(lambda: again.now.on)


def test_what_goes_wrong_is_told(switch):
    for code, text in (share.NO_PACKAGES, "connected to the internet"), (share.TAKEN, "shares files already"), (1, "install.sh"):
        switch.answers["on"] = code
        turn(switch, True)
        assert text in switch.now.note and not switch.now.on and not switch.now.busy
    switch.answers["on"] = 0
    turn(switch, True)
    assert switch.now.on and not switch.now.note


def test_only_one_thing_at_a_time_and_the_first_time_is_told(switch, monkeypatch):
    switch.answers["missing"] = ["samba"]
    seen, run = [], share.subprocess.run

    def slow(command, **more):
        seen.append(switch.now.busy)
        switch.switch(False)
        return run(command, **more)

    monkeypatch.setattr(share.subprocess, "run", slow)
    turn(switch, True)
    assert seen == ["Getting Samba. This takes some minutes the first time"] and [what for what, _ in switch.said] == ["on"]


def test_passwords_are_easy_to_type_and_all_different():
    found = {share.invent() for _ in range(500)}
    assert len(found) == 500 and all(re.fullmatch(r"([a-z]{4} ){3}[a-z]{4}", word) for word in found)
    assert (17 * 5) ** 8 > 2 ** 51


def test_what_people_type():
    now = network.Now(wifi_address="192.168.1.50", cable_address="10.0.0.5:8080", hotspot=True, portal="192.168.4.1:8080", bluetooth="192.168.5.1")
    assert share.addresses(now) == ["192.168.1.50", "10.0.0.5", "192.168.4.1", "192.168.5.1"] and not share.addresses(network.Now())
    assert share.windows("pi2") == "\\\\pi2\\Files" and share.others("pi2.local") == "smb://pi2.local/Files"


# -- the script ---------------------------------------------------------------------------------------
STAND_INS = r"""
name="$(basename "$0")"
echo "$name $*" >>"$WORLD/said"
case "$name" in
  systemctl)
    case "$*" in
      "is-active --quiet pi-home-share") [[ -e "$WORLD/active" ]] ;;
      "restart pi-home-share") "$WORLD/usr/local/lib/pi-home/share" config && touch "$WORLD/active" ;;
      *disable*--now*pi-home-share*) rm -f "$WORLD/active" ;;
    esac ;;
  dpkg-query) grep -qx "${*: -1}" "$WORLD/installed" && echo "install ok installed" ;;
  get-packages) [[ ! -e "$WORLD/offline" ]] || exit 1; for one in "$@"; do echo "$one"; done >>"$WORLD/installed" ;;
  ip) cat "$WORLD/networks" ;;
  ss) cat "$WORLD/ports" ;;
  id) echo pat ;;
  getent) grep "^$2:" "$WORLD/users" ;;
  useradd) echo "${*: -1}:x:990:990::/nonexistent:/usr/sbin/nologin" >>"$WORLD/users" ;;
  userdel) grep -v "^$1:" "$WORLD/users" >"$WORLD/users.new"; mv "$WORLD/users.new" "$WORLD/users" ;;
  smbpasswd) cat >"$WORLD/password" ;;
  visudo) grep -q NOPASSWD "$2" ;;
  install) args=(); while (($#)); do case "$1" in -o | -g) shift 2 ;; -m) [[ "$OSTYPE" == msys ]] || args+=(-m "$2"); shift 2 ;; *) args+=("$1"); shift ;; esac; done; /usr/bin/install "${args[@]}" ;;
esac
"""


class World:
    """A Raspberry Pi that only exists in a folder."""

    def __init__(self, folder):
        self.folder = folder
        for name in "bin", "usr/local/lib/pi-home", "etc/sudoers.d", "etc/systemd/system", "etc/NetworkManager/dispatcher.d", "var/lib", "run", "home/pat":
            (folder / name).mkdir(parents=True)
        for name in "systemctl", "dpkg-query", "ip", "ss", "id", "getent", "useradd", "userdel", "smbpasswd", "visudo", "install":
            self.program(folder / "bin" / name)
        self.program(folder / "usr/local/lib/pi-home/get-packages")
        self.write(installed="", ports="", said="", users=f"root:x:0:0::/root:/bin/bash\npat:x:1000:1000::{self.path()}/home/pat:/bin/bash\n",
                   networks="2: eth0    inet 192.168.1.50/24 brd 192.168.1.255 scope global eth0\n3: wlan0    inet 192.168.4.1/24 scope global wlan0\n3: wlan0    inet6 fd12:3456::1/64 scope global\n5: tun0    inet 10.8.0.2/32 scope global tun0\n")
        text = SCRIPT.read_text(encoding="utf-8").replace("[[ $EUID == 0 ]]", "true").replace("export PATH=", f"export PATH={self.path('bin')}:")
        self.script = folder / "share.sh"
        self.script.write_text(re.sub(r"^([A-Z]+=)(/.*)$", lambda found: f"{found[1]}{self.path()}{found[2]}", text, flags=re.M), encoding="utf-8", newline="\n")

    def path(self, name=""):
        """As bash sees it."""
        path = (self.folder / name).as_posix()
        return re.sub(r"^([A-Za-z]):", lambda found: f"/{found[1].lower()}", path)

    def program(self, file):
        file.write_text(f"#!/bin/bash\nWORLD={self.path()}{STAND_INS}", encoding="utf-8", newline="\n")
        file.chmod(0o755)

    def write(self, **files):
        for name, text in files.items():
            (self.folder / name).write_text(text, encoding="utf-8", newline="\n")

    def read(self, name):
        return (self.folder / name).read_text(encoding="utf-8")

    def run(self, *words, script=None, typed="", **more):
        environment = {**os.environ, "SUDO_USER": "pat", **more}
        environment.pop("HOME_USER", None)
        return subprocess.run([BASH, str(script or self.script), *words], input=typed.encode(), capture_output=True, check=False, env=environment, timeout=60)

    def helper(self, *words, typed=f"{WORDS}\n"):
        """What the user of Pi Home may call."""
        return self.run(*words, script=self.folder / "usr/local/lib/pi-home/share", typed=typed)

    @property
    def files(self):
        return {path.relative_to(self.folder).as_posix() for path in self.folder.rglob("*") if path.is_file() and path.relative_to(self.folder).parts[0] in ("etc", "var", "run", "usr")}

    def settings(self):
        found = ConfigParser(interpolation=None, delimiters=("=",), strict=True)
        found.read_string(self.read("run/pi-home-share/smb.conf"))
        return found


@pytest.fixture()
def world(tmp_path):
    (tmp_path / "world").mkdir()
    world = World(tmp_path / "world")
    answer = world.run()
    assert answer.returncode == 0, answer.stderr.decode()
    return world


@bash
def test_the_set_up_installs_nothing_and_leaves_it_off(world):
    said = world.read("said")
    assert "get-packages" not in said and "enable" not in said and "restart" not in said and "useradd" not in said
    assert world.read("etc/pi-home/share").splitlines()[0] == "pat" and world.read("etc/pi-home/share").splitlines()[1].endswith("/home/pat/Files")
    helper = f"{world.path()}/usr/local/lib/pi-home/share"
    assert world.read("etc/sudoers.d/pi-home-share") == f"pat ALL=(root) NOPASSWD: {helper} on, {helper} off\n", "exactly two commands"
    assert "\nWantedBy=multi-user.target\n" in world.read("etc/systemd/system/pi-home-share.service")
    assert world.run().returncode == 0, "a second time"


@bash
def test_the_first_time_brings_samba_but_not_its_own_services(world):
    answer = world.helper("on")
    assert answer.returncode == 0, answer.stderr.decode()
    said = [line for line in world.read("said").splitlines() if line.startswith(("systemctl", "get-packages", "smbpasswd", "useradd"))]
    steps = [next(number for number, line in enumerate(said) if line.startswith(start)) for start in ("systemctl mask --runtime --quiet smbd nmbd wsdd2", "get-packages samba wsdd2", "systemctl disable --quiet smbd nmbd wsdd2", "useradd --system", "smbpasswd", "systemctl enable --quiet pi-home-share pi-home-share-finder", "systemctl restart pi-home-share")]
    assert steps == sorted(steps)
    assert world.read("password") == f"{WORDS}\n{WORDS}\n" and WORDS not in world.read("said"), "nobody sees it in the list of processes"
    assert (world.folder / "active").exists()
    world.write(said="")
    assert world.helper("on").returncode == 0 and "get-packages" not in world.read("said") and "mask" not in world.read("said")
    assert world.helper("off").returncode == 0 and not (world.folder / "active").exists()


@bash
def test_what_samba_is_told(world):
    world.helper("on")
    found = world.settings()
    everything, ours = found["global"], found["Files"]
    assert found.sections() == ["global", "Files"], "no home folders, no printers"
    assert everything["hosts allow"].split() == ["127.0.0.1", "::1", "fe80::/10", "192.168.1.50/24", "192.168.4.1/24", "fd12:3456::1/64"] and everything["hosts deny"] == "ALL", "not through a tunnel"
    assert everything["server min protocol"] == "SMB2" and everything["map to guest"] == "Never" and everything["load printers"] == "no" and everything["usershare max shares"] == "0" and everything["disable netbios"] == "yes"
    assert ours["path"].endswith("/home/pat/Files") and ours["valid users"] == share.USER and ours["force user"] == "pat" and ours["guest ok"] == "no"
    assert ours["follow symlinks"] == "no" and ours["wide links"] == "no" and "/.pi-home-*/" in ours["veto files"]
    world.write(networks="3: wlan0    inet 10.42.0.7/24 scope global wlan0\n")
    assert world.helper("config").returncode == 0 and world.settings()["global"]["hosts allow"].endswith("fe80::/10 10.42.0.7/24")


@bash
@pytest.mark.parametrize("typed", ["", "\n", "short\n", "ruba mito kesa nolu x\n", "RUBA mito kesa nolu\n", "ruba mito kesa $(x)\n", "ruba\nmito kesa nolu\n", "../a mito kesa nolu\n"])
def test_only_passwords_of_pi_home_are_taken(world, typed):
    assert world.helper("on", typed=typed).returncode == 2 and "useradd" not in world.read("said")


@bash
def test_nothing_else_can_be_done_with_the_helper(world):
    for words in ("--help",), ("on; id",), ("remove",):
        assert world.helper(*words).returncode == 2


@bash
def test_without_the_internet_nothing_stays_masked(world):
    world.write(offline="")
    assert world.helper("on").returncode == share.NO_PACKAGES
    assert world.read("said").splitlines()[-1] == "systemctl unmask --runtime --quiet smbd nmbd wsdd2" and "smbpasswd" not in world.read("said")


@bash
def test_what_somebody_has_set_up_here_before_stays_as_it_is(world):
    world.write(installed="samba\nwsdd2\n", ports="LISTEN 0 50 0.0.0.0:445 0.0.0.0:*\n")
    assert world.helper("on").returncode == share.TAKEN
    assert "mask" not in world.read("said") and "disable" not in world.read("said") and "smbpasswd" not in world.read("said")
    world.write(ports="", users=world.read("users") + "files:x:1001:1001::/home/files:/bin/bash\n")
    assert world.helper("on").returncode == 1 and "smbpasswd" not in world.read("said"), "somebody is called like that"


@bash
def test_removing_it_leaves_only_the_files_of_people(tmp_path):
    (tmp_path / "world").mkdir()
    world = World(tmp_path / "world")
    before = world.files
    film = world.folder / "home" / "pat" / "Files" / "Film.mkv"
    film.parent.mkdir()
    film.write_text("mine")
    assert world.run().returncode == 0 and world.helper("on").returncode == 0 and world.files > before
    assert world.run("--remove").returncode == 0
    assert {name for name in world.files if not name.startswith("run/")} == before and "\nfiles:" not in world.read("users") and film.read_text() == "mine" and not (world.folder / "active").exists()


@bash
def test_computers_do_not_see_the_last_gigabyte(world):
    """Samba asks this program for the kilobytes of the disk."""
    helper = world.folder / "usr/local/lib/pi-home/free-space"
    for free, seen in (5_000_000, 4_000_000), (999_999, 0):
        (world.folder / "bin" / "df").write_text(f"#!/bin/bash\necho Filesystem 1024-blocks Used Available Capacity Mounted\necho /dev/root 30000000 1 {free} 5% /\n", encoding="utf-8", newline="\n")
        (world.folder / "bin" / "df").chmod(0o755)
        text = helper.read_text(encoding="utf-8").replace("PATH=", f"PATH={world.path('bin')}:")
        (world.folder / "free").write_text(text, encoding="utf-8", newline="\n")
        answer = subprocess.run([BASH, str(world.folder / "free"), "."], capture_output=True, check=True)
        assert answer.stdout.split() == [b"30000000", str(seen).encode(), b"1024"]
    assert files.SPARE == 1_000 * int(re.search(r"^SPARE=(\d+)", SCRIPT.read_text(encoding="utf-8"), re.M)[1])


def test_both_sides_agree():
    text = SCRIPT.read_text(encoding="utf-8")
    assert f"\nNAME={share.USER} " in text and f"\nUNIT={share.UNIT}\n" in text and "\nHELPER=/usr/local/lib/pi-home/share\n" in text
    assert f"\nNO_PACKAGES={share.NO_PACKAGES} TAKEN={share.TAKEN} " in text and f"\n[{share.FOLDER}]\n" in text
