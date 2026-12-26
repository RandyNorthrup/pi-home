#!/usr/bin/env bash
# Set up Bluetooth so that controllers with Bluetooth LE work, such as those of an Xbox.
#
#   sudo scripts/bluetooth.sh              set it up, or set it up again
#   sudo scripts/bluetooth.sh --remove     back to how it was
#
# install.sh calls it. Without this, two things go wrong with an Xbox controller:
#
# - It waits for the identity key of the Raspberry Pi, and BlueZ only hands that out if
#   its own address may be private. The Raspberry Pi then says that the controller is
#   connected, but its light goes on blinking, and none of its buttons do anything.
# - It asks for a connection that is used twice a second. BlueZ 5.82 agrees to that, and
#   then reads what the controller can do so slowly that the connection ends first.
#   The part of BlueZ that reads this wish is called "gap", and does nothing else that
#   Pi Home needs.
set -euo pipefail

[[ $EUID == 0 ]] || { echo "Please run this with sudo." >&2; exit 1; }
CONF=/etc/bluetooth/main.conf
KEPT=/var/lib/pi-home/bluetooth
EXTRA=/etc/systemd/system/bluetooth.service.d/pi-home.conf
BLUE=pi-bluetooth
export LC_ALL=C.UTF-8

# NetworkManager must not use the radio meanwhile. It would try that several times a second, and then never gets there.
start_again() {
  systemctl daemon-reload
  systemctl is-active --quiet bluetooth || return 0
  nmcli connection modify --temporary "$BLUE" connection.autoconnect no 2>/dev/null || true
  nmcli connection down "$BLUE" >/dev/null 2>&1 || true
  systemctl restart bluetooth
  sleep 3
  if nmcli connection modify --temporary "$BLUE" connection.autoconnect yes 2>/dev/null; then
    nmcli -w 10 connection up "$BLUE" >/dev/null 2>&1 || true
  fi
}

if [[ "${1:-}" == --remove ]]; then
  rm -f "$EXTRA"
  rmdir "$(dirname "$EXTRA")" 2>/dev/null || true
  if [[ -f "$KEPT/main.conf" ]]; then cp "$KEPT/main.conf" "$CONF"; fi
  rm -rf "$KEPT"
  start_again
  exit
fi

PROGRAM="$(systemctl cat bluetooth 2>/dev/null | sed -n 's/^ExecStart=\([^ ]*bluetoothd\).*/\1/p' | head -1)"
if [[ ! -f "$CONF" || -z "$PROGRAM" ]]; then
  echo "  There is no Bluetooth here."
  exit
fi

DRAFT="$(mktemp -d)"
trap 'rm -rf "$DRAFT"' EXIT
python3 -I - "$CONF" >"$DRAFT/main.conf" <<'PYTHON'
import re
import sys

# The times are in steps of 1.25 ms, and the last one in steps of 10 ms.
WANTED = {"General": {"Privacy": "device"},
          "LE": {"MinConnectionInterval": "9", "MaxConnectionInterval": "12", "ConnectionLatency": "0", "ConnectionSupervisionTimeout": "300"}}
with open(sys.argv[1], encoding="utf-8") as file:
    lines = file.read().splitlines()
for section, values in WANTED.items():
    if f"[{section}]" not in lines:
        lines += ["", f"[{section}]"]
    for name, value in values.items():
        start = lines.index(f"[{section}]") + 1
        end = next((number for number in range(start, len(lines)) if lines[number].startswith("[")), len(lines))
        # Its own line if there is one, or the example that BlueZ has as a comment.
        found = [number for number in range(start, end) if re.match(rf"#?\s*{name}\s*=", lines[number])]
        there = next((number for number in found if not lines[number].startswith("#")), found[0] if found else None)
        if there is None:
            lines.insert(start, f"{name} = {value}")
        else:
            lines[there] = f"{name} = {value}"
print("\n".join(lines))
PYTHON
cat >"$DRAFT/extra.conf" <<EOF
# Made by Pi Home. Its scripts/bluetooth.sh tells what this is for.
[Service]
ExecStart=
ExecStart=$PROGRAM --noplugin=gap
EOF

if cmp -s "$DRAFT/main.conf" "$CONF" && cmp -s "$DRAFT/extra.conf" "$EXTRA"; then
  echo "  Bluetooth is set up already."
  exit
fi
mkdir -p "$KEPT" "$(dirname "$EXTRA")"
[[ -f "$KEPT/main.conf" ]] || cp "$CONF" "$KEPT/main.conf"
install -m 644 "$DRAFT/main.conf" "$CONF"
install -m 644 "$DRAFT/extra.conf" "$EXTRA"
start_again
echo "  Bluetooth is ready for controllers. One that has been paired before has to be paired once more."
