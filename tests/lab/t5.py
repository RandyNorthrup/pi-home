import sys; sys.path.insert(0, "/rig")
from lab import *
def tell(*words): subprocess.run(["pw-metadata", "-n", "default", *words], stdout=subprocess.DEVNULL)
def default(node): tell("0", "default.configured.audio.sink", json.dumps({"name": node}))
HDMI, BT = "alsa_output.platform-3f902000.hdmi.hdmi-stereo", "bluez_output.AA_00_00_00_00_11.1"
def where():
    at = ""
    for line in lab.links().splitlines():
        if line[:1] not in " \t": at = line.split(":")[0]
        elif "|<-" in line and "alsa_playback" in line: return at
    return ""
lab = Lab()
default(HDMI)
app = lab.start("python3", "/rig/alsaclick.py", "20", "/tmp/clicks.json", log="app.log")
time.sleep(1)
for how in "nothing", "set", "both", "both":
    lab.ask("on", "phones"); lab.wait(lambda: BT in lab.sinks()); default(BT); lab.wait(lambda: where() == BT); time.sleep(1)
    began = time.monotonic(); lab.ask("off", "phones")
    lab.wait(lambda: BT not in lab.sinks())
    gone = time.monotonic() - began
    if how != "nothing": tell("0", "target.node", "-1", "Spa:Id")
    if how == "both": tell("-d", "0", "target.node")
    lab.wait(lambda: where() == HDMI); print(f"{how:8} gone after {gone:.2f}, at the TV after {time.monotonic() - began:.2f}"); time.sleep(0.5)
print(subprocess.run(["pw-metadata", "-n", "default"], capture_output=True, text=True).stdout)
print(lab.log("wp.log")[-800:])
lab.close()
