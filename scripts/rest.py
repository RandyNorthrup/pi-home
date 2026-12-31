#!/usr/bin/python3 -I
"""Tell Linux that the sticks of a new controller are at rest: rest.py /dev/input/event4 ...

A controller says nothing until somebody touches it. Until then Linux has a 0 for each stick,
and where a stick goes from 0 to 65535, as with an Xbox controller at Bluetooth, that is all the
way to the left and up. Every app then believed that somebody held it there, and with two
controllers the one on the table was stronger than the one in the hand.

A rule for new devices starts this (see pads.sh), before any app hears of the controller. It
belongs to root there, so it needs nothing of Pi Home.
"""

import fcntl
import os
import struct
import sys

X, Y, Z, RX, RY, RZ, GAS, BRAKE = 0, 1, 2, 3, 4, 5, 9, 10
FACTS = struct.Struct("6i")             # value, lowest, highest, noise, dead zone, resolution
READ, WRITE, HAS = 0x80184540, 0x401845C0, 0x80604521      # EVIOCGABS, EVIOCSABS and EVIOCGBIT for 96 bytes of keys
BUTTONS = 0x120, 0x130                  # the first button of a joystick, and of a controller


def sticks(axes):
    """Which of these axes are sticks for certain. The others may be triggers, and those do rest at 0."""
    found = {X, Y} & set(axes)
    if len(found) < 2:
        return set()
    pairs = [pair for pair in ({Z, RZ}, {RX, RY}) if pair <= set(axes)]
    if {GAS, BRAKE} & set(axes) or len(pairs) == 1:
        found = found.union(*pairs)
    return found


def rested(axes):
    """``axes``: {number: its facts}. Returns {number: the value in the middle} of a controller that has said nothing yet."""
    unsigned = {axis for axis in sticks(axes) if axes[axis][1] == 0 and axes[axis][2] > 1}
    if not {X, Y} <= unsigned or any(axes[axis][0] for axis in unsigned):
        return {}
    return {axis: (axes[axis][2] + 1) // 2 for axis in unsigned}


def look(line):
    """The axes of a controller, or {} of everything else."""
    keys = fcntl.ioctl(line, HAS, bytes(96))
    if not any(keys[key // 8] >> key % 8 & 1 for key in BUTTONS):
        return {}
    axes = {}
    for axis in range(BRAKE + 1):
        facts = FACTS.unpack(fcntl.ioctl(line, READ + axis, bytes(FACTS.size)))
        if facts[1] != facts[2]:
            axes[axis] = facts
    return axes


def main(places):
    for place in places:
        try:
            line = os.open(place, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError:
            continue        # it has gone already
        try:
            axes = look(line)
            for axis, middle in rested(axes).items():
                fcntl.ioctl(line, WRITE + axis, FACTS.pack(middle, *axes[axis][1:]))
        except OSError:
            continue
        finally:
            os.close(line)


if __name__ == "__main__":
    main(sys.argv[1:])
