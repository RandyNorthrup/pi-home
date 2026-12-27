"""Plays a click every half second through ALSA's default, like any app, and writes down when each one was handed over and how late ALSA says it will be.
usage: alsaclick.py SECONDS FILE [buffer ms] [device]"""
import ctypes as C, json, sys, time
import numpy as np
A = C.CDLL("libasound.so.2")
A.snd_pcm_writei.restype = C.c_long
A.snd_pcm_writei.argtypes = [C.c_void_p, C.c_void_p, C.c_ulong]
seconds, file, buffer = float(sys.argv[1]), sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 60
pcm = C.c_void_p()
assert A.snd_pcm_open(C.byref(pcm), (sys.argv[4] if len(sys.argv) > 4 else "default").encode(), 0, 0) == 0
assert A.snd_pcm_set_params(pcm, 2, 3, 2, 48000, 1, buffer * 1000) == 0
STEP, found, count = 480, [], 0
click = np.zeros((STEP, 2), "<i2"); click[:240] = (np.sin(np.arange(240) * 2 * np.pi * 2000 / 48000) * 20000).astype("<i2")[:, None]
quiet, late = np.zeros((STEP, 2), "<i2"), C.c_long()
end = time.monotonic() + seconds
while time.monotonic() < end:
    loud = count % 50 == 25
    if loud:
        A.snd_pcm_delay(pcm, C.byref(late)); now = time.monotonic(); found.append((now, late.value / 48000))
    data = (click if loud else quiet).tobytes()
    if A.snd_pcm_writei(pcm, data, STEP) < 0: A.snd_pcm_recover(pcm, -32, 1); found.append(("gap", time.monotonic()))
    count += 1
json.dump(found, open(file, "w"))
