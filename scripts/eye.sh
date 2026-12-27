#!/usr/bin/env bash
# Set up what shows the display to a phone or a computer, also when no display is there.
#
#   sudo scripts/eye.sh              set it up, or set it up again
#   sudo scripts/eye.sh --remove     back to how it was
#
# install.sh calls it. There are three parts:
#
# - A small service that may see the display. It is a copy that belongs to root, because
#   nobody else should be able to change a program with such a right. There are two of them:
#   one for people who play from elsewhere, and one with a small picture for the page of an app.
# - A rule for a controller that is not there, so that a phone can press buttons.
# - A line for the kernel, so that there is a picture without a display as well.
set -euo pipefail

[[ $EUID == 0 ]] || { echo "Please run this with sudo." >&2; exit 1; }
FOLDER="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WHO="${HOME_USER:-${SUDO_USER:-$(id -un 1000)}}"
PROGRAM=/usr/local/lib/pi-home/pi_home_eye
UNITS=/etc/systemd/system
RULE=/etc/udev/rules.d/70-pi-home.rules
LOAD=/etc/modules-load.d/pi-home.conf
NAMES=(pi-home-eye pi-home-eye-small)
BOOT=/boot/firmware
[[ -f "$BOOT/cmdline.txt" ]] || BOOT=/boot

if [[ "${1:-}" == --remove ]]; then
  systemctl disable --now "${NAMES[@]/%/.socket}" "${NAMES[@]/%/.service}" 2>/dev/null || true
  rm -rf "$PROGRAM"
  rm -f "$UNITS"/pi-home-eye{,-small}.{socket,service} "$RULE" "$LOAD"
  udevadm control --reload 2>/dev/null || true
  systemctl daemon-reload
  exit
fi

# The buttons on a phone work everywhere, also where the display cannot be shown to it.
echo 'KERNEL=="uinput", SUBSYSTEM=="misc", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"' >"$RULE"
echo uinput >"$LOAD"
modprobe uinput 2>/dev/null || true
udevadm control --reload
udevadm trigger --action=change /dev/uinput 2>/dev/null || true

if [[ ! -e /dev/video11 ]]; then
  echo "  This Raspberry Pi has no encoder for video, so its display can only be seen in front of it."
  exit
fi

systemctl stop "${NAMES[@]/%/.socket}" "${NAMES[@]/%/.service}" 2>/dev/null || true
rm -rf "$PROGRAM"
install -d -m 755 -o root -g root "$PROGRAM"
install -m 644 -o root -g root "$FOLDER"/pi_home_eye/*.py "$PROGRAM/"
for NAME in "${NAMES[@]}"; do
  [[ "$NAME" == *-small ]] && MORE=" --small" || MORE=""
  sed "s|@USER@|${WHO}|g; s|/run/pi-home-eye|/run/${NAME}|" "$FOLDER/scripts/pi-home-eye.socket" >"$UNITS/$NAME.socket"
  sed "s|pi-home-eye.socket|${NAME}.socket|; s|-m pi_home_eye$|&${MORE}|" "$FOLDER/scripts/pi-home-eye.service" >"$UNITS/$NAME.service"
done
systemctl daemon-reload
systemctl enable --quiet --now "${NAMES[@]/%/.socket}"

# "D" keeps the output on although nothing is plugged in. 720p is what this program and most apps draw.
if [[ -f "$BOOT/cmdline.txt" ]]; then
  LINE="$(tr -d '\n' <"$BOOT/cmdline.txt")"
  if [[ "$LINE" == *root=* && " $LINE" != *" video="* ]]; then
    [[ -f "$BOOT/cmdline.txt.before-pi-home" ]] || cp "$BOOT/cmdline.txt" "$BOOT/cmdline.txt.before-pi-home"
    echo "$LINE video=HDMI-A-1:1280x720M@60D" >"$BOOT/cmdline.txt.new"
    mv "$BOOT/cmdline.txt.new" "$BOOT/cmdline.txt"
    echo "  From the next start on there is a picture without a display as well."
  fi
fi
