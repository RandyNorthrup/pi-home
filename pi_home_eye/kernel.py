"""What all requests to the kernel have in common."""

try:
    from fcntl import ioctl
except ImportError:     # a workstation with Windows can only run the tests
    ioctl = None

__all__ = ["Trouble", "ioctl", "number"]


class Trouble(RuntimeError):
    """The display, the graphics chip or the encoder does not do what it should."""


def number(way, group, which, size):
    """The number of a request, as the C macros _IO, _IOW and _IOWR make it."""
    return way << 30 | size << 16 | ord(group) << 8 | which
