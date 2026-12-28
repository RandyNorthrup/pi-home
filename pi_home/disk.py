"""A small file that is whole or not there, also if somebody pulls the plug."""

import os


def write(file, data, *, private=False):
    """``data``: text or bytes. ``private``: nobody but the user of Pi Home can read it."""
    fresh = file.with_suffix(".new")
    fresh.unlink(missing_ok=True)
    with open(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600 if private else 0o666), "wb") as out:
        out.write(data.encode() if isinstance(data, str) else data)
        out.flush()
        os.fsync(out.fileno())      # without this, a name can be on the card before what is in the file
    fresh.replace(file)
