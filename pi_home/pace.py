"""For long work beside the picture.

Python runs one thread at a time, and one that never waits only lets others in
after 5 milliseconds. A frame has about 16 of them in all. So whatever takes
longer than a moment, and may take longer still, pauses again and again.
"""

import os
import threading
import time

WORK, REST = 0.001, 0.004       # seconds


def step_back(rank=10):
    """The display and the games come first, for the processor and for the card. On Linux every thread has a rank of its own."""
    if hasattr(os, "setpriority"):
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), rank)
        except OSError:
            pass


def easy():
    """A function to call in the loop of a long calculation. It sleeps for a moment whenever there has been some work."""
    began = time.perf_counter()

    def rest():
        nonlocal began
        if time.perf_counter() - began > WORK:
            time.sleep(REST)
            began = time.perf_counter()
    return rest
