"""The remote control of the TV, which reaches the Pi through the HDMI cable (CEC).

Linux turns its keys into those of a keyboard once a program has introduced the
Pi to the TV. "OK" and "Back" become Enter and Escape here, so that they work in
every app, just like the arrows.
"""

import glob
import logging
import os
import struct

log = logging.getLogger(__name__)

PORTS = "/dev/cec*"
ADDRESSES = struct.Struct("=4sHBBII15s4s4s4s48sx")     # struct cec_log_addrs of the kernel
GET, SET = 0x805C6103, 0xC05C6104                       # CEC_ADAP_G_LOG_ADDRS, CEC_ADAP_S_LOG_ADDRS
VERSION, NOBODY, PASS_KEYS = 5, 0xFFFFFFFF, 2           # 1.4, no vendor, and "turn the remote control into keys"
PLAYER, PLAYER_ADDRESS, PLAYERS = 4, 3, 0x10            # a playback device, in the three ways that CEC says it
NAME = b"Raspberry Pi"

BUS = 0x1E                                              # of the input device that belongs to a CEC port
WHICH, RENAME = 0x80084502, 0x40084504                  # EVIOCGID, EVIOCSKEYCODE
KEYS = {0x00: 28, 0x0D: 1, 0x09: 172}                   # select: Enter, exit: Escape, root menu: home page
BACK = 1                                                # Escape


def introduce():
    """Tell the TV that there is a player, so that it sends the keys here. TVs without CEC do not mind."""
    import fcntl
    ready = 0
    for path in sorted(glob.glob(PORTS)):
        try:
            port = os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as error:
            log.info("cannot use %s: %s", path, error)
            continue
        try:
            now = ADDRESSES.unpack(fcntl.ioctl(port, GET, bytes(ADDRESSES.size)))
            if not now[3]:  # nobody has done it since the start of the Pi
                fcntl.ioctl(port, SET, ADDRESSES.pack(b"", 0, VERSION, 1, NOBODY, PASS_KEYS, NAME, bytes([PLAYER]), bytes([PLAYER_ADDRESS]), bytes([PLAYERS]), b""))
            ready += 1
        except OSError as error:
            log.info("no remote control through %s: %s", path, error)
        finally:
            os.close(port)
    return ready


def is_remote(device):
    """Whether an open input device is the remote control of a TV. If it is, give its keys the names that apps know."""
    import fcntl
    try:
        if struct.unpack("HHHH", fcntl.ioctl(device, WHICH, bytes(8)))[0] != BUS:
            return False
        for code, key in KEYS.items():
            fcntl.ioctl(device, RENAME, struct.pack("II", code, key))
    except OSError as error:
        log.debug("not a remote control: %s", error)
        return False
    log.info("the remote control of the TV can be used")
    return True
