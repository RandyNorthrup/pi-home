"""Starts a D-Bus, the stand-in for BlueZ, PipeWire and WirePlumber, and helps to look at them."""
import json, os, re, subprocess, sys, time
from pathlib import Path

RUN = Path("/run/lab")
BUS = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>{kind}</type><listen>unix:path=/run/lab/{kind}</listen><auth>EXTERNAL</auth><policy context="default"><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy></busconfig>"""

class Lab:
    def __init__(self, conf="/rig/60-bt.conf", debug="", more=None, sound_sh=None, early=None):
        RUN.mkdir(parents=True, exist_ok=True)
        os.environ.update(XDG_RUNTIME_DIR=str(RUN), DBUS_SYSTEM_BUS_ADDRESS="unix:path=/run/lab/system", DBUS_SESSION_BUS_ADDRESS="unix:path=/run/lab/session", **(more or {}))
        self.made = []
        for kind in "system", "session":
            (RUN / f"{kind}.conf").write_text(BUS.format(kind=kind))
            self.start("dbus-daemon", f"--config-file={RUN}/{kind}.conf", "--nofork", "--nopidfile")
        self.wait(lambda: (RUN / "system").exists() and (RUN / "session").exists())
        (RUN / "bluez.log").touch()
        self.bluez = subprocess.Popen([sys.executable, "/rig/fakebluez.py"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=(RUN / "bluez.log").open("w"), text=True, bufsize=1)
        assert self.bluez.stdout.readline().strip() == "ready", (RUN / "bluez.log").read_text()
        for place in "/etc/pipewire/pipewire.conf.d", "/etc/wireplumber/wireplumber.conf.d":
            subprocess.run(["rm", "-rf", place]); Path(place).mkdir(parents=True)
        Path("/etc/pipewire/pipewire.conf.d/10-lab.conf").write_text(Path("/rig/outputs.conf").read_text())
        if sound_sh:
            text = Path(sound_sh).read_text()
            parts = re.findall(r'^write "\$(\w+)" <<\'END\'\n(.*?)\nEND$', text, re.M | re.S)
            for name, content in parts:
                if name == "RULES": Path("/etc/wireplumber/wireplumber.conf.d/50-pi-home.conf").write_text(content)
                if name == "MORE": Path("/etc/pipewire/pipewire.conf.d/50-pi-home.conf").write_text(content)
        else:
            Path("/etc/wireplumber/wireplumber.conf.d/50-pi-home.conf").write_text(Path(conf).read_text())
        if early: early(self)
        self.pipewire = self.start("pipewire", log="pipewire.log")
        self.wait(lambda: (RUN / "pipewire-0").exists())
        self.wireplumber = self.start("wireplumber", log="wp.log", env={"WIREPLUMBER_DEBUG": debug or "2"})
        time.sleep(2)

    def start(self, *command, log=None, env=None):
        out = (RUN / log).open("w") if log else subprocess.DEVNULL
        self.made.append(subprocess.Popen(command, stdout=out, stderr=out, env={**os.environ, **(env or {})}))
        return self.made[-1]

    def wait(self, what, seconds=8):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if found := what(): return found
            time.sleep(0.02)
        raise SystemExit(f"never: {what} {''.join((RUN / name).read_text()[-1500:] for name in ('wp.log', 'pipewire.log', 'bluez.log') if (RUN / name).exists())}")

    def ask(self, *words):
        self.bluez.stdin.write(" ".join(map(str, words)) + "\n")
        answer = self.bluez.stdout.readline().strip()
        return json.loads(answer) if answer[:1] in "[{n" else answer

    def dump(self):
        return {thing["id"]: thing for thing in json.loads(subprocess.run(["pw-dump"], capture_output=True, text=True).stdout)}

    def sinks(self):
        found = {}
        for thing in self.dump().values():
            about = (thing.get("info") or {}).get("props") or {}
            if about.get("media.class") == "Audio/Sink": found[about["node.name"]] = thing
        return found

    def links(self):
        return subprocess.run(["pw-link", "-l"], capture_output=True, text=True).stdout

    def log(self, name): return (RUN / name).read_text()

    def close(self):
        self.bluez.kill()
        for one in reversed(self.made): one.kill()
