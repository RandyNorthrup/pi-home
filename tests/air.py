"""A stand-in for ``nmcli`` and ``iw``: radios, cables and Wi-Fis that only exist here.

Its answers have been copied from NetworkManager 1.52 of Debian 13, with four
simulated radios of the kernel (mac80211_hwsim).
"""

import subprocess
from types import SimpleNamespace
import uuid

HINT = "\nHint: use 'journalctl -xe NM_CONNECTION={} + NM_DEVICE={}' to get more details.\n"
WANTS = "Warning: password for '802-11-wireless-security.psk' not given in 'passwd-file' and nmcli cannot ask without '--ask' option.\n"
FAILED = "Error: Connection activation failed: "
STATES = {10: "unmanaged", 20: "unavailable", 30: "disconnected", 50: "connecting (configuring)", 70: "connecting (getting IP configuration)", 100: "connected"}


def escape(text):
    return text.replace("\\", "\\\\").replace(":", "\\:")


class Air:
    """``now`` is the time in seconds, and ``sleep`` lets it pass. ``said`` keeps every command."""

    def __init__(self, folder, radios=("wlan0", "wlan1"), usb=("wlan1",)):
        self.now, self.said, self.typed, self.folder, self.usb = 1000.0, [], [], folder, set(usb)
        self.radios = {name: SimpleNamespace(state=30, con="", ap=True, mac=f"B8:27:EB:00:00:{number:02X}") for number, name in enumerate(radios)}
        self.cable = SimpleNamespace(state=20, plugged=False, address="", gateway="")
        self.kernel, self.lost = {}, {}     # lost: when a Wi-Fi has gone
        self.nets = {}          # name: what there is in the air
        self.cons = {"hot-1": {"id": "pi-hotspot", "ssid": "Pi; Home", "mode": "ap", "psk": "hot: pass", "auto": False, "hidden": False, "band": "bg", "channel": "6", "mac": ""}}
        self.running = self.rights = self.twins = self.hotspots = True      # whether NetworkManager runs, may be used, and what the chip can do
        self.guests, self.wifi, self.deaf = 0, "enabled", 0                 # deaf: how many looks find nothing
        for name in (*radios, "eth0"):
            self._file(name)

    def _file(self, name):
        self.kernel[name] = "down"
        (self.folder / name).mkdir(exist_ok=True)
        (self.folder / name / "operstate").write_text("down\n", encoding="ascii")

    def net(self, ssid, password="", *, signal=70, security=None, channel=6, router=True):
        self.nets[ssid] = SimpleNamespace(password=password, signal=signal, security=("WPA2" if password else "") if security is None else security, channel=channel, router=router)

    def plug(self, address="192.168.88.2/24", gateway=""):
        self.cable = SimpleNamespace(state=100, plugged=True, address=address, gateway=gateway)

    def sleep(self, seconds):
        self.now += seconds
        self._by_itself()

    def _by_itself(self):
        """NetworkManager joins what it knows, as soon as it hears it."""
        for number, since in list(self.lost.items()):
            if self.cons[number]["ssid"] in self.nets and self.now - since > 15:    # a link that the chip has dropped
                del self.lost[number]
        for radio in self.radios.values():
            if radio.con in self.cons and self.cons[radio.con]["mode"] != "ap" and self.cons[radio.con]["ssid"] not in self.nets:
                self.lost.setdefault(radio.con, self.now)
                if self.now - self.lost[radio.con] > 15:  # it hopes for some seconds
                    del self.lost[radio.con]
                    radio.state, radio.con = 30, ""
        for number, con in self.cons.items():
            net = self.nets.get(con["ssid"])
            if con["auto"] and net and net.password == con["psk"] and all(radio.con != number for radio in self.radios.values()):
                free = next((radio for name, radio in sorted(self.radios.items()) if radio.state == 30 and name != "ap0"), None)
                if free:
                    free.state, free.con = 100, number
        for radio in self.radios.values():      # beside a hotspot on another channel it joins, but gets no address
            if radio.con in self.cons and radio.con != "hot-1" and self.cons[radio.con]["ssid"] in self.nets:
                radio.state = 70 if "ap0" in self.radios and self.hotspot == "ap0" and str(self.nets[self.cons[radio.con]["ssid"]].channel) != self.cons["hot-1"]["channel"] else 100
        self._kernel()

    def _kernel(self):
        """What the files in /sys/class/net say."""
        for name, device in (*self.radios.items(), ("eth0", self.cable)):
            state = "up" if device.state == 100 and getattr(device, "con", "") not in self.lost else "down"
            if self.kernel.get(name) != state:
                self.kernel[name] = state
                (self.folder / name / "operstate").write_text(f"{state}\n", encoding="ascii")

    @property
    def hotspot(self):
        """The radio with the hotspot, or nothing."""
        return next((name for name, radio in self.radios.items() if radio.con == "hot-1"), "")

    @property
    def joined(self):
        """{radio: name of its Wi-Fi}"""
        return {name: self.cons[radio.con]["ssid"] for name, radio in self.radios.items() if radio.con and radio.con != "hot-1"}

    # -- the programs -------------------------------------------------------------------------
    def run(self, words, *, input=None, timeout=None, **_):  # noqa: A002 - the name that subprocess uses
        self.said.append(" ".join(words))
        if input:
            self.typed.append(input)
        code, out, error = self._iw(words) if any(word.endswith("/iw") for word in words) else self._nmcli(words[1:], input or "")
        self._kernel()
        return subprocess.CompletedProcess(words, code, out, error)

    def _iw(self, words):
        what = " ".join(words[words.index("dev") + 1:])
        if what.endswith("station dump"):
            return 0, "".join(f"Station 52:dc:ad:a7:6b:{n:02x} (on {words[2]})\n\tinactive time:\t16 ms\n" for n in range(self.guests)), ""
        if what.endswith(" info"):
            con = self.cons.get(self.radios[words[2]].con)
            channel = "" if con is None else con["channel"] if con["mode"] == "ap" else self.nets[con["ssid"]].channel if con["ssid"] in self.nets else ""
            return 0, f"Interface {words[2]}\n\ttype managed\n" + (f"\tchannel {channel} (2412 MHz), width: 20 MHz, center1: 2412 MHz\n" if channel else ""), ""
        assert words[:2] == ["/usr/bin/sudo", "-n"], "nothing else needs root"
        if what.endswith("interface add ap0 type __ap"):
            if not self.twins:
                return 240, "", "command failed: Device or resource busy (-16)\n"
            self.radios["ap0"] = SimpleNamespace(state=30, con="", ap=True, mac="22:40:60:A9:8D:39")
            self._file("ap0")
        elif what == "ap0 del":
            del self.radios["ap0"]
            (self.folder / "ap0" / "operstate").unlink()
            (self.folder / "ap0").rmdir()
        else:
            raise AssertionError(what)
        return 0, "", ""

    def _nmcli(self, words, text):
        if not self.running:
            return 8, "", "Error: NetworkManager is not running.\n"
        words = list(words)
        wait = int(words.pop(words.index("-w") + 1)) if "-w" in words else 0
        words = [word for word in words if word not in ("-w", "-t", "-s", "uuid", "--temporary")]
        fields = words.pop(words.index("-f") + 1).split(",") if "-f" in words else []
        words = [word for word in words if word != "-f"]
        act = getattr(self, "_" + "_".join(words[:2]), None)
        if act is None:
            raise AssertionError(words)
        return act(words[2:], fields, text, wait)

    def _radio_wifi(self, words, *_):
        self.switch(words == ["on"])
        return 0, "", ""

    def switch(self, on):
        """What ``rfkill`` does as well."""
        self.wifi = "enabled" if on else "disabled"
        for radio in self.radios.values():
            radio.state, radio.con = 30 if on else 20, ""

    def _radio(self, *_):
        return 0, f"{self.wifi}\n", ""

    def _device_show(self, _words, fields, *_):
        blocks = []
        for name, radio in self.radios.items():
            con = self.cons.get(radio.con)
            net = self.nets.get(con["ssid"]) if con else None
            on = radio.state == 100 and radio.con not in self.lost
            address = "192.168.4.1/24" if radio.con == "hot-1" else f"192.168.1.{20 + len(name)}/24" if on else ""
            facts = {"GENERAL.DEVICE": name, "GENERAL.TYPE": "wifi", "GENERAL.HWADDR": radio.mac, "GENERAL.STATE": f"{radio.state} ({STATES[radio.state]})",
                     "GENERAL.CON-UUID": radio.con, "WIFI-PROPERTIES.AP": "yes" if radio.ap else "no"}
            if address:
                facts["IP4.ADDRESS[1]"] = address
            facts["IP4.GATEWAY"] = "192.168.1.1" if on and net and net.router else ""
            blocks.append(facts)
        cable = {"GENERAL.DEVICE": "eth0", "GENERAL.TYPE": "ethernet", "GENERAL.HWADDR": "B8:27:EB:00:00:99", "GENERAL.STATE": f"{self.cable.state} ({STATES[self.cable.state]})",
                 "GENERAL.CON-UUID": "eth-1" if self.cable.state == 100 else "", "WIRED-PROPERTIES.CARRIER": "on" if self.cable.plugged else "off"}
        if self.cable.address:
            cable["IP4.ADDRESS[1]"] = self.cable.address
        cable["IP4.GATEWAY"] = self.cable.gateway
        blocks.append(cable)
        blocks.append({"GENERAL.DEVICE": "p2p-dev-wlan0", "GENERAL.TYPE": "wifi-p2p", "GENERAL.HWADDR": "", "GENERAL.STATE": "30 (disconnected)", "GENERAL.CON-UUID": ""})
        blocks.append({"GENERAL.DEVICE": "lo", "GENERAL.TYPE": "loopback", "GENERAL.HWADDR": "00:00:00:00:00:00", "GENERAL.STATE": "10 (unmanaged)", "GENERAL.CON-UUID": "", "IP4.ADDRESS[1]": "127.0.0.1/8", "IP4.GATEWAY": ""})
        return 0, "\n".join("".join(f"{name}:{value}\n" for name, value in facts.items() if name.partition("[")[0] in fields) for facts in blocks), ""

    def _device_wifi(self, words, fields, *_):
        assert words[:2] == ["list", "ifname"] and words[3] == "--rescan"
        radio = self.radios[words[2]]
        if radio.state < 30:
            return 1, "", f"Error: Device '{words[2]}' not found.\n"
        lines, own = [], self.cons.get(radio.con, {}).get("ssid")
        if words[4] == "yes" and self.deaf:
            self.deaf -= 1
        elif words[4] == "yes" or radio.con != "hot-1":
            for ssid, net in self.nets.items():
                facts = {"IN-USE": "*" if ssid == own else " ", "SSID-HEX": ssid.encode("utf-8", "surrogateescape").hex().upper(), "SIGNAL": str(net.signal), "SECURITY": net.security, "CHAN": str(net.channel),
                         "SSID": escape(ssid.encode("utf-8", "surrogateescape").decode("utf-8", "replace"))}
                lines.append(":".join(facts[field] for field in fields) + "\n")
        self.sleep(3)
        return 0, "".join(lines), ""

    def _connection_show(self, words, fields, *_):
        if not words:
            rows = [("eth-1", "802-3-ethernet")] + [(number, "802-11-wireless") for number in self.cons]
            return 0, "".join(f"{number}:{kind}\n" for number, kind in rows), ""
        blocks = []
        for word in words:
            number, con = next(((number, con) for number, con in self.cons.items() if word in (number, con["id"])), (None, None))
            if con is None:
                return 10, "", f"Error: {word} - no such connection profile.\n"
            facts = {"connection.uuid": number, "802-11-wireless.ssid": self._shown(con["ssid"]), "802-11-wireless.mode": "ap" if con["mode"] == "ap" else "infrastructure",
                     "802-11-wireless.hidden": "yes" if con["hidden"] else "no", "802-11-wireless-security.psk": con["psk"]}
            blocks.append("".join(f"{field}:{facts[field]}\n" for field in fields))
        return 0, "\n".join(blocks), ""

    @staticmethod
    def _shown(ssid):
        """A name that is no UTF-8 is guessed here. The bytes cannot be seen."""
        raw = ssid.encode("utf-8", "surrogateescape")
        try:
            return raw.decode()
        except UnicodeDecodeError:
            return raw.decode("latin-1")

    def _connection_add(self, words, *_):
        if not self.rights:
            return 1, "", "Error: Failed to add 'x' connection: Insufficient privileges\n"
        facts = dict(zip(words[::2], words[1::2], strict=True))
        assert facts["type"] == "wifi" and facts["connection.autoconnect"] == "no"
        number = str(uuid.uuid4())
        self.cons[number] = {"id": facts["con-name"], "ssid": facts["ssid"], "mode": "sta", "psk": "", "auto": False, "hidden": facts["802-11-wireless.hidden"] == "yes", "key": facts.get("wifi-sec.key-mgmt", "")}
        return 0, f"Connection '{facts['con-name']}' ({number}) successfully added.\n", ""

    def _connection_edit(self, words, _fields, text, _wait):
        password = text.splitlines()[0].removeprefix("set 802-11-wireless-security.psk ").strip()
        assert text.endswith("\nsave persistent\nquit\n")
        if len(password) < 8:
            return 0, "nmcli> set\nError: failed to set 'psk' property: 'x' is not a valid PSK.\nnmcli> quit\n", ""
        self.cons[words[0]]["psk"] = password
        return 0, f"nmcli> save persistent\nConnection 'x' ({words[0]}) successfully updated.\nnmcli> quit\n", ""

    def _connection_modify(self, words, *_):
        facts = dict(zip(words[1::2], words[2::2], strict=True))
        con = next(con for number, con in self.cons.items() if words[0] in (number, con["id"]))
        names = {"connection.autoconnect": "auto", "802-11-wireless.band": "band", "802-11-wireless.channel": "channel", "802-11-wireless.cloned-mac-address": "mac"}
        for name, value in facts.items():
            con[names[name]] = value == "yes" if name == "connection.autoconnect" else value
        return 0, "", ""

    def _connection_delete(self, words, *_):
        for radio in self.radios.values():
            if radio.con == words[0]:
                radio.state, radio.con = 30, ""
        del self.cons[words[0]]
        self.lost.pop(words[0], None)
        return 0, "", ""

    def _connection_down(self, words, *_):
        assert words == ["pi-hotspot"]
        if not self.hotspot:
            return 10, "", "Error: 'pi-hotspot' is not an active connection.\nError: no active connection provided.\n"
        radio = self.radios[self.hotspot]
        radio.state, radio.con = 30, ""
        self.guests = 0
        self.sleep(1)
        return 0, "", ""

    def _connection_up(self, words, _fields, _text, wait):
        number, con = next(((number, con) for number, con in self.cons.items() if words[0] in (number, con["id"])), (None, None))
        if con is None:
            return 10, "", f"Error: unknown connection '{words[0]}'.\n"
        assert words[1] == "ifname" and wait
        name, hint = words[2], HINT.format(number, words[2])
        radio, net = self.radios[name], self.nets.get(con["ssid"])
        for other in self.radios.values():
            if other.con == number:
                other.state, other.con = 30, ""
        if con["mode"] == "ap":
            twin = self.radios.get("wlan0") if name == "ap0" else None
            channel = self.nets[self.cons[twin.con]["ssid"]].channel if twin and twin.con else None
            if not self.hotspots or channel is not None and str(channel) != con["channel"]:
                return 4, "", FAILED + "The device could not be readied for configuration" + hint
            if twin and twin.con:
                self.lost[twin.con] = self.now      # what the chip of a Raspberry Pi 3 does
            self.sleep(1)
        else:
            radio.state, radio.con = 50, number
            if net is None:
                self.sleep(25)
                radio.state, radio.con = 30, ""
                return 4, "", FAILED + "The Wi-Fi network could not be found" + hint
            if net.password != con["psk"]:
                self.sleep(4)
                radio.state, radio.con = 30, ""
                return 4, "Passwords or encryption keys are required to access the wireless network 'x'.\n", WANTS + FAILED + "Secrets were required, but not provided" + hint
            if net.router is None:
                self.sleep(40)
                radio.state, radio.con = 30, ""
                return 4, "", FAILED + "IP configuration could not be reserved (no available address, timeout, etc.)" + hint
            self.now += 3
            self.lost.pop(number, None)
        radio.state, radio.con = 100, number
        return 0, "Connection successfully activated (D-Bus active path: /org/freedesktop/NetworkManager/ActiveConnection/6)\n", ""
