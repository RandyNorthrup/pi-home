#!/usr/bin/env bash
# Let a controller that nobody has touched yet be at rest, for every app. See rest.py.
#
#   sudo scripts/pads.sh              set it up, or set it up again
#   sudo scripts/pads.sh --remove     back to how it was
#
# install.sh calls it. rest.py becomes a copy that belongs to root, because nobody else should
# be able to change what the system starts by itself.
set -euo pipefail

[[ $EUID == 0 ]] || { echo "Please run this with sudo." >&2; exit 1; }
FOLDER="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROGRAM=/usr/local/lib/pi-home/rest.py
RULE=/etc/udev/rules.d/71-pi-home-pads.rules        # behind 60-input-id.rules, which finds out what is a controller

if [[ "${1:-}" == --remove ]]; then
  rm -f "$PROGRAM" "$RULE"
  udevadm control --reload 2>/dev/null || true
  exit
fi

install -d -m 755 -o root -g root "$(dirname "$PROGRAM")"
install -m 755 -o root -g root "$FOLDER/rest.py" "$PROGRAM"
echo "ACTION==\"add\", SUBSYSTEM==\"input\", KERNEL==\"event*\", ENV{ID_INPUT_JOYSTICK}==\"1\", RUN+=\"$PROGRAM \$env{DEVNAME}\"" >"$RULE"
udevadm control --reload
"$PROGRAM" /dev/input/event*
