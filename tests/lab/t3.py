import sys; sys.path.insert(0, "/rig")
from lab import *
def default(node): subprocess.run(["pw-metadata", "-n", "default", "0", "default.configured.audio.sink", json.dumps({"name": node})], stdout=subprocess.DEVNULL)
HDMI, BT = "alsa_output.platform-3f902000.hdmi.hdmi-stereo", "bluez_output.AA_00_00_00_00_11.1"
def where():
    """The output that the app is connected to."""
    text, at = lab.links(), ""
    for line in text.splitlines():
        if line[:1] not in " \t": at = line.split(":")[0]
        elif "|<-" in line and "alsa_playback" in line: return at
    return ""
lab = Lab()
bluealsa = lab.start("bluealsa", "-S", "-p", "a2dp-sink", log="bluealsa.log"); time.sleep(1.5)
print("bluealsa -p a2dp-sink beside it:", bluealsa.poll(), lab.log("bluealsa.log")[-600:])
print("ENDPOINTS", [(one["who"], one["uuid"][4:8], one["codec"]) for one in lab.ask("endpoints")])
default(HDMI)
app = lab.start("python3", "/rig/alsaclick.py", "14", "/tmp/clicks.json", log="app.log")
time.sleep(1.5); print("start:", where())
for turn in range(2):
    lab.ask("on", "phones"); lab.wait(lambda: BT in lab.sinks()); default(BT); began = time.monotonic()
    lab.wait(lambda: where() == BT); print("on: at the headphones after", round(time.monotonic() - began, 2))
    time.sleep(1)
    lab.ask("off", "phones"); began = time.monotonic()
    lab.wait(lambda: where() == HDMI); print("off: at the TV after", round(time.monotonic() - began, 2))
    time.sleep(0.5)
lab.ask("on", "phones"); lab.wait(lambda: BT in lab.sinks()); began = time.monotonic()
try: lab.wait(lambda: where() == BT, 3); print("on again, nobody asks for it: at the headphones after", round(time.monotonic() - began, 2))
except SystemExit: print("on again: stays at", where())
print("app alive", app.poll() is None)
for name in "phone",: lab.ask("on", name)
time.sleep(1); print("a phone is there too; notes:", lab.log("bluez.log")[-500:])
lab.close()
