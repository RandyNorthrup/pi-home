#!/usr/bin/env bash
# Set up what mixes the sound of all apps and brings it to the audio jack, a TV or USB.
#
#   sudo scripts/sound.sh              set it up, or set it up again
#   sudo scripts/sound.sh --remove     back to how it was
#
# install.sh calls it. PipeWire runs as the user who the home screen runs as. Linux
# starts it for somebody who logs in, and nobody does that here, so it has to be told
# to do so anyway ("linger").
set -euo pipefail

[[ $EUID == 0 ]] || { echo "Please run this with sudo." >&2; exit 1; }
FOLDER="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WHO="${HOME_USER:-${SUDO_USER:-$(id -un 1000)}}"
NUMBER="$(id -u "$WHO")"
RULES=/etc/wireplumber/wireplumber.conf.d/50-pi-home.conf
STATE=/etc/pi-home
theirs() { sudo -u "$WHO" XDG_RUNTIME_DIR="/run/user/$NUMBER" systemctl --user "$@"; }

if [[ "${1:-}" == --remove ]]; then
  rm -f "$RULES"
  rmdir -p "$(dirname "$RULES")" 2>/dev/null || true
  if [[ -f "$STATE/linger" ]]; then
    loginctl disable-linger "$(cat "$STATE/linger")" 2>/dev/null || true
    rm -f "$STATE/linger"
  fi
  exit
fi

missing=()
for package in pipewire pipewire-bin pipewire-alsa wireplumber rtkit; do
  [[ "$(dpkg-query -W -f '${Status}' "$package" 2>/dev/null)" == *"ok installed" ]] || missing+=("$package")
done
if ((${#missing[@]})); then
  echo "  ${missing[*]}"
  "$FOLDER/scripts/get-packages.sh" "${missing[@]}"
fi

# A new output starts with 80 percent. Cameras are not a matter for this program, and
# phones that play over Bluetooth belong to Motion Studio.
install -d -m 755 "$(dirname "$RULES")"
cat >"$RULES.new" <<'END'
# Made by Pi Home (scripts/sound.sh)
wireplumber.settings = {
  device.routes.default-sink-volume = 0.512
}
wireplumber.profiles = {
  main = {
    monitor.v4l2 = disabled
    monitor.libcamera = disabled
    monitor.bluez = disabled
    monitor.bluez-midi = disabled
    monitor.alsa-midi = disabled
  }
}
END
changed=""
cmp -s "$RULES.new" "$RULES" || changed=1
mv "$RULES.new" "$RULES"

if [[ "$(loginctl show-user "$WHO" --property=Linger --value 2>/dev/null)" != yes ]]; then
  install -d -m 755 "$STATE"
  echo "$WHO" >"$STATE/linger"
  loginctl enable-linger "$WHO"
fi
for _ in {1..50}; do
  [[ -S "/run/user/$NUMBER/bus" ]] && break
  sleep 0.2
done
theirs daemon-reload
theirs start pipewire.socket pipewire.service wireplumber.service
if [[ -n "$changed" ]]; then theirs restart wireplumber.service; fi
