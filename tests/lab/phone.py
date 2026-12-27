"""BlueALSA receives a phone while PipeWire sends to headphones. usage: t7.py [profiles of BlueALSA]"""
import sys; sys.path.insert(0, "/rig")
from lab import *
import numpy as np
profiles = sys.argv[1:] or ["a2dp-sink"]
BT = "bluez_output.AA_00_00_00_00_11.1"
first = "bluealsa-first" in profiles
profiles = [one for one in profiles if one != "bluealsa-first"]
def bluealsa(): return lab.start("bluealsa", "-S", *(word for one in profiles for word in ("-p", one)), log="bluealsa.log")
lab = Lab(early=lambda it: (globals().__setitem__("lab", it), bluealsa(), time.sleep(1)) if first else None)
if not first: bluealsa(); time.sleep(1.5)
names = {"110a": "sends", "110b": "receives"}
print(profiles, "first" if first else "second", "| endpoints:", [(one["who"], names[one["uuid"][4:8]]) for one in lab.ask("endpoints")])
player = subprocess.Popen(["pw-cat", "--playback", "--target", BT, "--rate", "48000", "--channels", "2", "--format", "s16", "--raw", "-"], stdin=subprocess.PIPE) if False else None
lab.ask("on", "phones"); time.sleep(1)
print("headphones: output in PipeWire", BT in lab.sinks())
lab.ask("on", "phone"); time.sleep(1)
lab.ask("play", "phone"); time.sleep(0.5)
print("BlueALSA has:", subprocess.run(["bluealsa-cli", "list-pcms"], capture_output=True, text=True).stdout.split())
print("PipeWire has:", [((one.get("info") or {}).get("props") or {}).get("node.name") for one in lab.dump().values() if str(((one.get("info") or {}).get("props") or {}).get("node.name", "")).startswith("bluez")])
# as Motion Studio does it
got = subprocess.run(["timeout", "3", "arecord", "-q", "-D", "bluealsa:DEV=AA:00:00:00:00:13,PROFILE=a2dp", "-t", "raw", "-f", "S16_LE", "-c", "2", "-r", "48000"], capture_output=True)
sound = np.frombuffer(got.stdout[:len(got.stdout) // 4 * 4], "<i2").reshape(-1, 2)[:, 0].astype(float)
if len(sound) > 24000:
    part = sound[-24000:]; peak = np.argmax(np.abs(np.fft.rfft(part * np.hanning(len(part))))) * 2
    print(f"music of the phone: {len(sound) / 48000:.2f} s, loudest {np.abs(part).max():.0f}, tone at {peak} Hz (sent: 700)")
else: print("no music of the phone:", len(sound), got.stderr[-300:], lab.log("bluealsa.log")[-500:])
stats = lab.ask("stats", "phones"); print("headphones after that:", BT in lab.sinks(), "notes:", lab.log("bluez.log")[-300:].replace("\n", " / "))
lab.close()
