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
MORE=/etc/pipewire/pipewire.conf.d/50-pi-home.conf
LIMITS=/etc/systemd/system/user@$NUMBER.service.d/50-pi-home.conf
STATE=/etc/pi-home
theirs() { sudo -u "$WHO" XDG_RUNTIME_DIR="/run/user/$NUMBER" systemctl --user "$@"; }

if [[ "${1:-}" == --remove ]]; then
  rm -f "$RULES" "$MORE" "$LIMITS"
  rmdir -p "$(dirname "$RULES")" "$(dirname "$MORE")" "$(dirname "$LIMITS")" 2>/dev/null || true
  systemctl daemon-reload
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
# phones that play over Bluetooth belong to Motion Studio. The chips of the jack and of
# HDMI only tell every 10 or 20 milliseconds how far they are. Without some room for that
# they run dry about once a second as soon as both of them play.
changed=""
# Writes a file, and notes whether that made a difference.
write() {
  install -d -m 755 "$(dirname "$1")"
  cat >"$1.new"
  cmp -s "$1.new" "$1" || changed=1
  mv "$1.new" "$1"
}
write "$RULES" <<'END'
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
monitor.alsa.rules = [
  { matches = [ { node.name = "~alsa_output.*(hdmi|mailbox).*" } ]
    actions = { update-props = { api.alsa.headroom = 1024 } } }
]
END
# One more output, which plays through the TV and the jack at the same time. It costs nothing while nobody uses it.
write "$MORE" <<'END'
# Made by Pi Home (scripts/sound.sh)
context.modules = [
  { name = libpipewire-module-combine-stream
    args = {
      combine.mode = sink
      node.name = "pi_home_both"
      node.description = "TV and audio jack together"
      combine.latency-compensate = true
      combine.props = { audio.position = [ FL FR ] }
      stream.props = { stream.dont-remix = true }
      stream.rules = [
        { matches = [ { media.class = "Audio/Sink" node.name = "~alsa_output.*(hdmi|mailbox).*" } ]
          actions = { create-stream = { } } }
      ]
    }
  }
]
END

# The sound has to come first, or it has gaps whenever a game or a light show needs all of the
# processor. PipeWire asks rtkit for that, but rtkit says no, because nobody is logged in here.
write "$LIMITS" <<'END'
# Made by Pi Home (scripts/sound.sh)
[Service]
LimitRTPRIO=88
LimitNICE=31
END
systemctl daemon-reload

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
# The same for the session that is there already.
MANAGER="$(systemctl show --property=MainPID --value "user@$NUMBER.service")"
[[ "$MANAGER" == 0 ]] || prlimit --pid "$MANAGER" --rtprio=88:88 --nice=31:31
theirs start pipewire.socket pipewire.service wireplumber.service
if [[ -n "$changed" ]]; then theirs restart pipewire.service wireplumber.service; fi
