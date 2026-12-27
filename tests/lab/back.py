"""How long the sound of a running app is away when the headphones go off, and when they come: heard at the outputs themselves."""
import sys; sys.path.insert(0, "/rig")
from lab import *
import numpy as np
way = sys.argv[1]       # "plain", "hook" or "metadata"
def tell(*words): subprocess.run(["pw-metadata", "-n", "default", *words], stdout=subprocess.DEVNULL)
def default(node): tell("0", "default.configured.audio.sink", json.dumps({"name": node}))
HDMI, BT = "alsa_output.platform-3f902000.hdmi.hdmi-stereo", "bluez_output.AA_00_00_00_00_11.1"
text = Path("/rig/60-bt.conf").read_text()
if way == "hook":
    Path("/usr/local/share/wireplumber/scripts").mkdir(parents=True, exist_ok=True)
    Path("/usr/local/share/wireplumber/scripts/pi-home.lua").write_text(Path("/rig/back.lua").read_text())
    text += '\nwireplumber.components = [ { name = pi-home.lua, type = script/lua, provides = custom.pi-home } ]\n'
    text = text.replace("  main = {\n", "  main = {\n    custom.pi-home = required\n")
Path("/tmp/way.conf").write_text(text)
lab = Lab(conf="/tmp/way.conf")
default(HDMI); time.sleep(0.3)
# the app: a tone without an end, through ALSA as games do
import threading
def tone():
    with subprocess.Popen(["aplay", "-q", "-B", "60000", "-t", "raw", "-f", "S16_LE", "-r", "48000", "-c", "2", "-"], stdin=subprocess.PIPE, stderr=(RUN / "app.log").open("w")) as player:
        block = np.repeat((np.sin(np.arange(4800) * 2 * np.pi * 1000 / 48000) * 12000).astype("<i2"), 2).tobytes()
        try:
            while not over.is_set(): player.stdin.write(block); player.stdin.flush()
            player.stdin.close()
        except BrokenPipeError: print("THE APP HAS STOPPED", lab.log("app.log"))
        player.kill()
over = threading.Event()
threading.Thread(target=tone, daemon=True).start()
# what the TV gets
tv, heard = subprocess.Popen(["pw-cat", "--record", "-P", json.dumps({"stream.capture.sink": True, "target.object": HDMI, "node.dont-reconnect": True, "node.dont-move": True, "node.name": "ear"}), "--latency", "10ms", "--rate", "48000", "--channels", "1", "--format", "s16", "--raw", "-"], stdout=subprocess.PIPE), []
def listen():
    while data := tv.stdout.read1(9600): heard.append((time.monotonic(), max(np.abs(np.frombuffer(data[:len(data) // 2 * 2], "<i2").astype(int)), default=0)))
threading.Thread(target=listen, daemon=True).start()
time.sleep(1.5)
assert any(loud > 5000 for _, loud in heard), "the TV has never got anything"
for turn in range(3):
    began = time.monotonic(); lab.ask("on", "phones"); lab.wait(lambda: BT in lab.sinks()); default(BT)
    lab.wait(lambda: lab.ask("stats", "phones")["packets"] > 3)
    time.sleep(1.2)
    if turn == 0: print("\n".join(line for line in lab.links().splitlines() if "monitor" in line or "ear" in line or "aplay" in line))
    quiet = max((loud for at, loud in heard if at > time.monotonic() - 0.4), default=0)
    began = time.monotonic(); lab.ask("off", "phones")
    if way == "metadata":
        lab.wait(lambda: BT not in lab.sinks()); tell("--", "0", "target.node", "-1", "Spa:Id"); tell("-d", "0", "target.node")
    back = lab.wait(lambda: next((at for at, loud in heard if at > began and loud > 5000), None), 4)
    print(f"{way:9} the TV was quiet meanwhile: {quiet < 100}. Headphones off: the TV plays again after {1000 * (back - began):5.0f} ms")
    time.sleep(1.5)
errors = [line for line in lab.log("wp.log").splitlines() if "pi-home" in line or "lua" in line.lower() and "E " == line[:2]]
print("complaints:", errors[:5])
over.set(); tv.kill(); lab.close()
