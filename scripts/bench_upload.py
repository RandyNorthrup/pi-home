"""How quickly the page for files takes a large file, and how much of the processor that needs.

    python3 scripts/bench_upload.py                         512 MB, in the folder for things that are not kept
    python3 scripts/bench_upload.py --size 2000 --folder ~/Files

It starts a server of its own in another process and sends it a file over this
computer itself, so no network slows it down. What counts is the processor time for each
megabyte: the network of a Raspberry Pi 3 brings 25 MB in a second at most. Everything
is deleted at the end.
"""

import argparse
import base64
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

MB = 10 ** 6
LINES = (("a cable", 200), ("good Wi-Fi", 80), ("weak Wi-Fi", 30), ("Bluetooth", 1.5))     # Mbit/s that a Raspberry Pi 3 B+ gets in practice, about


def serve(folder):
    """The other process. It tells its port, and then its processor time and memory whenever somebody asks."""
    from pi_home.files import Files
    from pi_home.seal import Door
    from pi_home.upload import Desk
    files, door = Files(folder), Door()
    files.prepare([])
    desk = Desk(files, door=door, port=0, host="127.0.0.1")
    while not desk.port:
        time.sleep(0.01)
    print(json.dumps({"port": desk.port, "code": door.invite(600)}), flush=True)
    for _ in sys.stdin:
        print(json.dumps({"seconds": time.process_time(), "memory": _memory()}), flush=True)
    desk.close()


def _memory():
    """The most that this process has had, in MB. Only Linux tells it."""
    try:
        text = Path("/proc/self/status").read_text(encoding="ascii")
    except OSError:
        return None
    return int(text.partition("VmHWM:")[2].split()[0]) / 1000


class Phone:
    """Sends like files.js."""

    def __init__(self, port, code):
        from nacl.public import Box, PrivateKey, PublicKey
        self.port, self.turn, self.count, own = port, 0, 0, PrivateKey.generate()
        self.box = Box(own, PublicKey(base64.b64decode(self._ask("GET", "/api/hello")["key"])))
        self.session = self._ask("POST", "/api/enter", json.dumps({"key": base64.b64encode(bytes(own.public_key)).decode(), "sealed": self._seal({"code": code})}))["session"]

    def _seal(self, value):
        return base64.b64encode(bytes(self.box.encrypt(json.dumps(value).encode()))).decode()

    def _ask(self, method, path, data=None, **headers):
        line = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        try:
            line.request(method, path, data, {"X-Pi-Home": "1", **headers})
            answer = line.getresponse()
            content = json.loads(answer.read())
        finally:
            line.close()
        if answer.status != 200:
            raise SystemExit(f"The server says {answer.status}: {content}")
        return content

    def begin(self, name, size):
        self.count += 1
        words = {"count": self.count, "do": "begin", "with": {"folder": "Movies", "name": name, "size": size, "modified": 1}}
        sealed = self._ask("POST", "/api/do", json.dumps({"session": self.session, "sealed": self._seal(words)}))["sealed"]
        answer = json.loads(self.box.decrypt(base64.b64decode(sealed)))["value"]
        if "error" in answer:
            raise SystemExit(answer["error"])
        return answer["value"]["id"]

    def piece(self, number, at, data, check):
        self.turn += 1
        note = f"{self.session} {self._seal({'id': number, 'at': at, 'turn': self.turn, 'sum': check})}"
        return self._ask("POST", "/api/piece", data, **{"X-Pi-Home-Piece": note})


def measure(server, phone, name, size, length):
    """(MB in a second, milliseconds of the processor for each MB, the most memory)"""
    data = os.urandom(length)
    check, before, began, at = zlib.crc32(data), _facts(server), time.perf_counter(), 0
    number = phone.begin(name, size)
    while at < size:
        part = data if size - at >= length else data[:size - at]
        phone.piece(number, at, part, check if part is data else zlib.crc32(part))
        at += len(part)
    took, after = time.perf_counter() - began, _facts(server)
    return size / MB / took, 1000 * (after["seconds"] - before["seconds"]) / (size / MB), after["memory"]


def _facts(server):
    server.stdin.write("\n")
    server.stdin.flush()
    return json.loads(server.stdout.readline())


def main():
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--size", type=int, default=512, help="of the file in MB (default: %(default)s)")
    parser.add_argument("--folder", type=Path, help="where to write it, such as a folder on the SD card")
    parser.add_argument("--serve", type=Path, help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.serve:
        serve(options.serve)
        return
    with tempfile.TemporaryDirectory(prefix=".pi-home-bench-", dir=options.folder, ignore_cleanup_errors=True) as folder:
        server = subprocess.Popen([sys.executable, __file__, "--serve", folder], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env={**os.environ, "PYGAME_HIDE_SUPPORT_PROMPT": "1"})
        try:
            facts = json.loads(server.stdout.readline())
            phone, cost = Phone(facts["port"], facts["code"]), 0
            print(f"A file of {options.size} MB, over this computer itself\n\n{'pieces':>8}  {'speed':>10}  {'processor':>14}  {'memory':>8}")
            for number, length in enumerate((256 * 1024, 1024 * 1024, 8 * 1024 * 1024)):
                speed, cost, memory = measure(server, phone, f"Film {number}.mkv", options.size * MB, length)
                print(f"{length // 1024:>5} KB  {speed:>5.0f} MB/s  {cost:>8.2f} ms/MB  {f'{memory:.0f} MB' if memory else '-':>8}")
            print("\nHow much of one core that is, as long as the network and not this computer is the slower one:")
            for name, speed in LINES:
                share = speed / 8 * cost / 10
                print(f"{name:>12}: {speed:>5} Mbit/s, {speed / 8:>5.1f} MB/s, 1 GB in {1000 / (speed / 8) / 60:>4.1f} minutes, {f'{share:.1f}%':>6} of a core")
        finally:
            server.stdin.close()
            server.wait(20)


if __name__ == "__main__":
    main()
