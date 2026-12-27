"""A stand-in for BlueZ on a D-Bus of its own, with headphones and a phone, for trials with the real PipeWire and WirePlumber.

It takes commands on stdin, one a line, and answers with one line each:
  on NAME | off NAME          the device connects or goes away
  volume NAME 0..127          somebody presses the buttons of the headphones
  delay NAME ms               the headphones tell how late they are
  endpoints                   who has registered what
  stats NAME                  what has arrived of the sound
  play NAME | pause NAME      a phone starts to send a tone, or stops
"""
import ctypes, json, os, socket, sys, threading, time
import dbus, dbus.service, dbus.mainloop.glib
from gi.repository import GLib

OM, PROPS = "org.freedesktop.DBus.ObjectManager", "org.freedesktop.DBus.Properties"
RADIO = "/org/bluez/hci0"
SOURCE, SINK = "0000110a-0000-1000-8000-00805f9b34fb", "0000110b-0000-1000-8000-00805f9b34fb"
AVRCP, HFP = "0000110e-0000-1000-8000-00805f9b34fb", "0000111e-0000-1000-8000-00805f9b34fb"
MTU = 895

sbc = ctypes.CDLL("libsbc.so.1")

class Sbc(ctypes.Structure):
    _fields_ = [("flags", ctypes.c_ulong), ("frequency", ctypes.c_uint8), ("blocks", ctypes.c_uint8), ("subbands", ctypes.c_uint8), ("mode", ctypes.c_uint8), ("allocation", ctypes.c_uint8),
                ("bitpool", ctypes.c_uint8), ("endian", ctypes.c_uint8), ("priv", ctypes.c_void_p), ("priv_alloc", ctypes.c_void_p), ("pad", ctypes.c_uint8 * 64)]
sbc.sbc_decode.restype = sbc.sbc_encode.restype = ctypes.c_ssize_t
sbc.sbc_get_codesize.restype = ctypes.c_size_t
sbc.sbc_encode.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]

def variant(value):
    if isinstance(value, bool): return dbus.Boolean(value, variant_level=1)
    return value

class Thing(dbus.service.Object):
    def __init__(self, world, path, its):
        super().__init__(world.bus, path)
        self.world, self.path, self.its = world, path, its
        world.things[path] = self
    @dbus.service.method(PROPS, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface): return dbus.Dictionary(self.its.get(interface, {}), signature="sv")
    @dbus.service.method(PROPS, in_signature="ss", out_signature="v")
    def Get(self, interface, name): return self.its[interface][name]
    @dbus.service.method(PROPS, in_signature="ssv")
    def Set(self, interface, name, value):
        self.world.note("set", name, str(value))
        self.put(interface, name, value)
    @dbus.service.signal(PROPS, signature="sa{sv}as")
    def PropertiesChanged(self, interface, changed, gone): pass
    def put(self, interface, name, value):
        self.its[interface][name] = value
        self.PropertiesChanged(interface, dbus.Dictionary({name: value}, signature="sv"), dbus.Array([], signature="s"))

class Root(dbus.service.Object):
    def __init__(self, world):
        super().__init__(world.bus, "/")
        self.world = world
    @dbus.service.method(OM, out_signature="a{oa{sa{sv}}}")
    def GetManagedObjects(self):
        return dbus.Dictionary({path: dbus.Dictionary({name: dbus.Dictionary(facts, signature="sv") for name, facts in thing.its.items()}, signature="sa{sv}") for path, thing in self.world.things.items()}, signature="oa{sa{sv}}")
    @dbus.service.signal(OM, signature="oa{sa{sv}}")
    def InterfacesAdded(self, path, its): pass
    @dbus.service.signal(OM, signature="oas")
    def InterfacesRemoved(self, path, names): pass

class Manager(Thing):
    @dbus.service.method("org.bluez.ProfileManager1", in_signature="osa{sv}", sender_keyword="sender")
    def RegisterProfile(self, path, uuid, options, sender=None): self.world.note("profile", uuid[4:8], sender)
    @dbus.service.method("org.bluez.ProfileManager1", in_signature="o")
    def UnregisterProfile(self, path): pass

class Radio(Thing):
    @dbus.service.method("org.bluez.Media1", in_signature="oa{sv}", sender_keyword="sender", async_callbacks=("done", "failed"))
    def RegisterApplication(self, path, options, sender=None, done=None, failed=None):
        def got(things):
            for where, its in things.items():
                if "org.bluez.MediaEndpoint1" in its:
                    facts = its["org.bluez.MediaEndpoint1"]
                    self.world.endpoints.append({"who": str(sender), "path": str(where), "uuid": str(facts["UUID"]), "codec": int(facts["Codec"]), "caps": bytes(bytearray(facts["Capabilities"])), "delay": bool(facts.get("DelayReporting", False))})
            done()
        self.world.bus.get_object(sender, path, introspect=False).GetManagedObjects(dbus_interface=OM, reply_handler=got, error_handler=lambda error: failed(error))
    @dbus.service.method("org.bluez.Media1", in_signature="o")
    def UnregisterApplication(self, path): pass
    @dbus.service.method("org.bluez.Media1", in_signature="oa{sv}")
    def RegisterPlayer(self, path, options): self.world.note("player", str(path))

class Device(Thing):
    def __init__(self, world, address, name, uuids, icon, volume, late):
        self.address, self.name, self.volume, self.late = address, name, volume, late
        super().__init__(world, f"{RADIO}/dev_{address.replace(':', '_')}", {"org.bluez.Device1": {
            "Address": address, "Name": name, "Alias": name, "Icon": icon, "Class": dbus.UInt32(0x240404 if "audio" in icon else 0x5a020c), "Paired": variant(True), "Bonded": variant(True), "Trusted": variant(True), "Blocked": variant(False),
            "Connected": variant(False), "Adapter": dbus.ObjectPath(RADIO), "UUIDs": dbus.Array(uuids, signature="s"), "ServicesResolved": variant(False)}})
        self.transport, self.count = None, 0
        world.root.InterfacesAdded(self.path, dbus.Dictionary({name: dbus.Dictionary(facts, signature="sv") for name, facts in self.its.items()}, signature="sa{sv}"))
    @dbus.service.method("org.bluez.Device1", in_signature="s")
    def ConnectProfile(self, uuid): self.world.note("connect profile", str(uuid)[4:8], self.name)
    @dbus.service.method("org.bluez.Device1")
    def Connect(self): self.connect()
    @dbus.service.method("org.bluez.Device1")
    def Disconnect(self): self.disconnect()
    def connect(self):
        self.put("org.bluez.Device1", "Connected", variant(True))
        role = SOURCE if SINK in list(self.its["org.bluez.Device1"]["UUIDs"]) else SINK
        wanted = next((one for one in self.world.endpoints if one["uuid"] == role and one["codec"] == 0), None)
        if wanted is None:
            self.world.note("no endpoint for", self.name)
            return False
        proxy, caps = self.world.bus.get_object(wanted["who"], wanted["path"], introspect=False), dbus.Array([dbus.Byte(byte) for byte in (0xff, 0xff, 2, 53)], signature="y")
        def chosen(config):
            self.count += 1
            self.config = bytes(bytearray(config))
            path = f"{self.path}/fd{self.count}"
            facts = {"Device": dbus.ObjectPath(self.path), "UUID": role, "Codec": dbus.Byte(0), "Configuration": dbus.Array(config, signature="y"), "State": "idle", "Delay": dbus.UInt16(self.late * 10)}
            if self.volume is not None:
                facts["Volume"] = dbus.UInt16(self.volume)
            self.transport = Transport(self.world, path, {"org.bluez.MediaTransport1": facts}, self)
            proxy.SetConfiguration(dbus.ObjectPath(path), dbus.Dictionary(facts, signature="sv"), dbus_interface="org.bluez.MediaEndpoint1", reply_handler=lambda: None, error_handler=lambda error: self.world.note("SetConfiguration", str(error)))
            self.endpoint = proxy
            self.world.root.InterfacesAdded(path, dbus.Dictionary({"org.bluez.MediaTransport1": dbus.Dictionary(facts, signature="sv")}, signature="sa{sv}"))
        proxy.SelectConfiguration(caps, dbus_interface="org.bluez.MediaEndpoint1", reply_handler=chosen, error_handler=lambda error: self.world.note("SelectConfiguration", str(error)))
        return False
    def disconnect(self):
        if self.transport:
            old, self.transport = self.transport, None
            old.end()
            self.endpoint.ClearConfiguration(dbus.ObjectPath(old.path), dbus_interface="org.bluez.MediaEndpoint1", reply_handler=lambda: None, error_handler=lambda error: None)
            self.world.root.InterfacesRemoved(old.path, dbus.Array(["org.bluez.MediaTransport1"], signature="s"))
            self.world.things.pop(old.path, None)
            old.remove_from_connection()
        self.put("org.bluez.Device1", "Connected", variant(False))
        return False

class Transport(Thing):
    def __init__(self, world, path, its, device):
        super().__init__(world, path, its)
        self.device, self.line, self.packets, self.started, self.clicks, self.bitpools, self.acquired = device, None, [], 0.0, [], set(), 0
    @dbus.service.method("org.bluez.MediaTransport1", out_signature="hqq")
    def Acquire(self): return self._give()
    @dbus.service.method("org.bluez.MediaTransport1", out_signature="hqq")
    def TryAcquire(self): return self._give()
    def _give(self):
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.line, self.acquired = ours, self.acquired + 1
        self.its["org.bluez.MediaTransport1"]["State"] = "active"
        GLib.idle_add(lambda: self.put("org.bluez.MediaTransport1", "State", "active") and False)
        if SINK in list(self.device.its["org.bluez.Device1"]["UUIDs"]): threading.Thread(target=self._listen, args=(ours,), daemon=True).start()
        descriptor = dbus.types.UnixFd(theirs)
        theirs.close()
        return descriptor, dbus.UInt16(MTU), dbus.UInt16(MTU)
    @dbus.service.method("org.bluez.MediaTransport1")
    def Release(self):
        self.end()
        self.put("org.bluez.MediaTransport1", "State", "idle")
    def play(self, on):
        """A phone sends. BlueZ says "pending", and whoever has the endpoint takes the line."""
        self.sends = on
        self.put("org.bluez.MediaTransport1", "State", "pending" if on else "idle")
        if on: threading.Thread(target=self._send, daemon=True).start()
    def _send(self):
        import numpy as np
        codec, out, size = Sbc(), ctypes.create_string_buffer(2048), ctypes.c_ssize_t()
        sbc.sbc_init_a2dp(ctypes.byref(codec), 0, self.device.config, len(self.device.config))
        codec.bitpool, block, count, number = 35, sbc.sbc_get_codesize(ctypes.byref(codec)), 0, 0
        until = time.monotonic() + 3
        while self.line is None and time.monotonic() < until: time.sleep(0.005)
        begun, line = time.monotonic(), self.line
        while self.sends and line is not None and self.line is line:
            frames = b""
            for _ in range(5):
                wave = np.repeat((np.sin(np.arange(count, count + block // 4) * 2 * np.pi * 700 / 48000) * 9000).astype("<i2"), 2).tobytes()
                sbc.sbc_encode(ctypes.byref(codec), wave, block, out, 2048, ctypes.byref(size))
                frames, count = frames + out.raw[:size.value], count + block // 4
            head = bytes([0x80, 0x60]) + (number & 0xffff).to_bytes(2, "big") + (count & 0xffffffff).to_bytes(4, "big") + bytes(4) + bytes([5])
            number += 1
            try: line.send(head + frames)
            except OSError: return
            time.sleep(max(0, begun + count / 48000 - time.monotonic()))
    def end(self):
        if self.line is not None:
            self.line.close()
            self.line = None
    def _listen(self, line):
        codec = Sbc()
        sbc.sbc_init_a2dp(ctypes.byref(codec), 0, self.device.config, len(self.device.config))
        out, written, quiet = ctypes.create_string_buffer(8192), ctypes.c_size_t(), True
        while True:
            try: data = line.recv(4096)
            except OSError: return
            if not data: return
            now = time.monotonic()
            self.packets.append((now, len(data)))
            at = 13
            while at < len(data):
                used = sbc.sbc_decode(ctypes.byref(codec), data[at:], len(data) - at, out, 8192, ctypes.byref(written))
                if used <= 0: break
                self.bitpools.add(data[at + 2])
                at += used
                loud = max(abs(int.from_bytes(out.raw[i:i + 2], "little", signed=True)) for i in range(0, written.value, 8))
                if loud > 3000 and quiet and (not self.clicks or now - self.clicks[-1] > 0.2):
                    self.clicks.append(now)
                quiet = loud < 1000

class World:
    def __init__(self):
        self.bus, self.things, self.endpoints, self.notes = dbus.SystemBus(), {}, [], []
        self.name = dbus.service.BusName("org.bluez", self.bus)
        self.root = Root(self)
        Manager(self, "/org/bluez", {"org.bluez.ProfileManager1": {}, "org.bluez.AgentManager1": {}})
        Radio(self, RADIO, {"org.bluez.Adapter1": {"Address": "AA:00:00:00:00:00", "Name": "Pi", "Alias": "Pi", "Class": dbus.UInt32(0x2c0414), "Powered": variant(True), "Discoverable": variant(False), "Pairable": variant(False), "Discovering": variant(False),
              "UUIDs": dbus.Array([SOURCE, SINK, AVRCP], signature="s"), "Modalias": "usb:v1D6Bp0246d0552"}, "org.bluez.Media1": {"SupportedUUIDs": dbus.Array([SOURCE, SINK], signature="s")}})
        self.devices = {"phones": Device(self, "AA:00:00:00:00:11", "My Headphones", [SINK, AVRCP, HFP], "audio-headphones", 100, 180), "box": Device(self, "AA:00:00:00:00:12", "Old Box", [SINK], "audio-card", None, 0),
                        "phone": Device(self, "AA:00:00:00:00:13", "Phone", [SOURCE, AVRCP], "phone", 90, 0)}
        self.bus.add_signal_receiver(self.left, "NameOwnerChanged", "org.freedesktop.DBus")
    def left(self, name, _old, new):
        if not new: self.endpoints = [one for one in self.endpoints if one["who"] != name]
    def note(self, *words):
        print("NOTE", *words, file=sys.stderr, flush=True)

def obey(world, line):
    words = line.split()
    if not words: return ""
    if words[0] == "endpoints":
        return json.dumps([{**one, "caps": one["caps"].hex()} for one in world.endpoints])
    device = world.devices[words[1]]
    if words[0] == "on": device.connect()
    elif words[0] == "off": device.disconnect()
    elif words[0] in ("play", "pause"): device.transport.play(words[0] == "play")
    elif words[0] == "volume": device.transport.put("org.bluez.MediaTransport1", "Volume", dbus.UInt16(int(words[2])))
    elif words[0] == "delay": device.transport.put("org.bluez.MediaTransport1", "Delay", dbus.UInt16(int(words[2]) * 10))
    elif words[0] == "stats":
        way = device.transport
        if way is None: return json.dumps(None)
        packets = way.packets[:]
        gaps = [b[0] - a[0] for a, b in zip(packets, packets[1:])]
        return json.dumps({"packets": len(packets), "bytes": sum(size for _, size in packets), "seconds": packets[-1][0] - packets[0][0] if packets else 0, "longest gap ms": round(max(gaps, default=0) * 1000, 1), "sizes": sorted({size for _, size in packets})[-3:],
                           "bitpool": sorted(way.bitpools), "clicks": way.clicks, "acquired": way.acquired, "volume": int(way.its["org.bluez.MediaTransport1"].get("Volume", -1)), "config": device.config.hex()})
    return "ok"

dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
dbus.mainloop.glib.threads_init()
world = World()

def heard(source, _condition):
    line = source.readline()
    if not line:
        loop.quit()
        return False
    try: print(obey(world, line), flush=True)
    except Exception as error: print("wrong", repr(error), flush=True)
    return True

GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, heard)
loop = GLib.MainLoop()
print("ready", flush=True)
loop.run()
