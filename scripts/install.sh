#!/usr/bin/env bash
# Make the Raspberry Pi start straight into the home screen, without a login.
#
#   sudo scripts/install.sh                      install, or install again
#   sudo scripts/install.sh APP...               the same, and add these apps: names in the Pi Store, or git addresses
#   sudo scripts/install.sh --update             get the newest version of everything
#   sudo scripts/install.sh --remove             back to the text console with its login
#
# HOME_USER chooses another user than the one who calls this. KEEP_NETWORK=1 leaves
# the Wi-Fi and the hotspot to others (see network.sh), also when this runs again
# later. KEEP_NETWORK=0 ends that.
# NO_RESTART=1 is for Pi Home itself, which starts again when nobody uses it.
set -euo pipefail

[[ $EUID == 0 ]] || { echo "Please run this with sudo." >&2; exit 1; }
FOLDER="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WHO="${HOME_USER:-${SUDO_USER:-$(id -un 1000)}}"
THEIRS="$(getent passwd "$WHO" | cut -d: -f6)"
UNIT=/etc/systemd/system/pi-home.service
RIGHTS=/etc/sudoers.d/pi-home
STATE=/etc/pi-home
RESCUE=/etc/sysctl.d/90-pi-home.conf
HELPER=/usr/local/lib/pi-home/get-packages
BOOT=/boot/firmware
[[ -f "$BOOT/cmdline.txt" ]] || BOOT=/boot
as_user() { sudo -u "$WHO" -H "$@"; }

if [[ "${1:-}" == --remove ]]; then
  systemctl disable --now pi-home 2>/dev/null || true
  rm -f "$UNIT" "$RIGHTS" "$HELPER" "$STATE/level" "$STATE/keep-network" "$RESCUE"
  if [[ -f "$STATE/network.nft" ]]; then "$FOLDER/scripts/network.sh" --remove; fi
  "$FOLDER/scripts/bluetooth.sh" --remove
  "$FOLDER/scripts/share.sh" --remove
  "$FOLDER/scripts/eye.sh" --remove
  "$FOLDER/scripts/pads.sh" --remove
  "$FOLDER/scripts/sound.sh" --remove
  "$FOLDER/scripts/storage.sh" --remove
  rmdir "$(dirname "$HELPER")" 2>/dev/null || true
  for file in cmdline.txt config.txt; do
    if [[ -f "$BOOT/$file.before-pi-home" ]]; then mv "$BOOT/$file.before-pi-home" "$BOOT/$file"; fi
  done
  if grep -qs "Pi Home" /etc/cloud/cloud-init.disabled; then rm -f /etc/cloud/cloud-init.disabled; fi
  systemctl daemon-reload
  systemctl enable --now getty@tty1
  echo "Pi Home is gone. Its folder and your apps are still here."
  exit
fi

store() { (cd "$FOLDER" && as_user python3 -m pi_home.store "$@"); }
get() { "$FOLDER/scripts/get-packages.sh" "$@"; }
command -v git >/dev/null || get git ca-certificates

if [[ "${1:-}" == --update ]]; then
  echo "Looking for newer versions..."
  store --update || echo "  Not everything could be updated."
  # What follows is the work of the new version of this file.
  exec "$FOLDER/scripts/install.sh"
fi

echo "[1/7] Apps..."
as_user mkdir -p "$THEIRS/apps"
for app in "$@"; do
  name="$(basename "$app" .git)"
  if [[ -e "$THEIRS/apps/$name" ]]; then
    echo "  $name is here already"
  elif [[ "$app" == *:* ]]; then
    as_user git clone --quiet --depth 1 -- "$app" "$THEIRS/apps/$name"
    echo "  $name"
  else
    store --get "$app" || echo "  To try it again: open the Pi Store on the display"
  fi
done

echo "[2/7] Packages..."
get_missing() {
  local package missing=()
  for package in "$@"; do
    [[ "$(dpkg-query -W -f '${Status}' "$package" 2>/dev/null)" == *"ok installed" ]] || missing+=("$package")
  done
  if ((${#missing[@]})); then
    echo "  ${missing[*]}"
    get "${missing[@]}"
  fi
}
get_missing python3-numpy python3-pil python3-pygame python3-qrcode python3-nacl
WANTED="$(cd "$FOLDER" && as_user python3 -m pi_home.apps)" || WANTED=""
# shellcheck disable=SC2086  # these are many names
get_missing $WANTED || echo "  Not everything that the apps need could be installed. Please try it again later."

echo "[3/7] Letting ${WHO} turn the Pi off and get packages for apps..."
install -d -m 755 -o root -g root "$(dirname "$HELPER")"
install -m 755 -o root -g root "$FOLDER/scripts/get-packages.sh" "$HELPER"
DRAFT="$(mktemp)"
echo "${WHO} ALL=(root) NOPASSWD: /usr/bin/systemctl poweroff, /usr/bin/systemctl reboot, ${HELPER}" >"$DRAFT"
visudo -cqf "$DRAFT"
install -m 440 -o root -g root "$DRAFT" "$RIGHTS"
rm -f "$DRAFT"

echo "[4/7] The network, Bluetooth, files, sound, a tidy card, and seeing the display from elsewhere..."
install -d -m 755 "$STATE"
if [[ "${KEEP_NETWORK:-}" == 0 ]]; then
  rm -f "$STATE/keep-network"
elif [[ -n "${KEEP_NETWORK:-}" ]]; then
  touch "$STATE/keep-network"
fi
if [[ -e "$STATE/keep-network" ]]; then
  echo "  stays as it is"
elif ! HOME_USER="$WHO" "$FOLDER/scripts/network.sh"; then
  echo "  The network stays as it was. Everything else works. To try it again: sudo $FOLDER/scripts/network.sh"
fi
"$FOLDER/scripts/bluetooth.sh" || echo "  Bluetooth stays as it was. To try it again: sudo $FOLDER/scripts/bluetooth.sh"
HOME_USER="$WHO" "$FOLDER/scripts/share.sh" || echo "  Files cannot be shared in the network. To try it again: sudo $FOLDER/scripts/share.sh"
HOME_USER="$WHO" "$FOLDER/scripts/eye.sh" || echo "  The display can only be seen in front of it. To try it again: sudo $FOLDER/scripts/eye.sh"
"$FOLDER/scripts/pads.sh" || echo "  A controller that nobody has touched may press a direction. To try it again: sudo $FOLDER/scripts/pads.sh"
HOME_USER="$WHO" "$FOLDER/scripts/sound.sh" || echo "  The sound stays as it was. To try it again: sudo $FOLDER/scripts/sound.sh"
HOME_USER="$WHO" "$FOLDER/scripts/storage.sh" || echo "  Packages and logs stay on the card. To try it again: sudo $FOLDER/scripts/storage.sh"

echo "[5/7] The service..."
sed "s|@USER@|${WHO}|g; s|@UID@|$(id -u "$WHO")|g; s|@FOLDER@|${FOLDER}|g" "$FOLDER/scripts/pi-home.service" >"$UNIT"
systemctl daemon-reload
# From now on the home screen starts these. The login on the display goes, the one over SSH stays as it is.
for other in getty@tty1 motion-studio motion-games camera-wall; do
  systemctl disable "$other" 2>/dev/null || true
done
systemctl enable pi-home

echo "[6/7] A quiet and quick start without text on the display..."
# The first start of the Pi has been set up long ago. There is no need to look for changes each time.
if [[ -d /etc/cloud && ! -e /etc/cloud/cloud-init.disabled && "$(cloud-init status 2>/dev/null)" == *done* ]]; then
  echo "Pi Home has turned this off" >/etc/cloud/cloud-init.disabled
fi
if [[ -f "$BOOT/cmdline.txt" ]]; then
  [[ -f "$BOOT/cmdline.txt.before-pi-home" ]] || cp "$BOOT/cmdline.txt" "$BOOT/cmdline.txt.before-pi-home"
  LINE="$(tr -d '\n' <"$BOOT/cmdline.txt")"
  LINE="${LINE//console=tty1/console=tty3}"
  for word in quiet loglevel=3 logo.nologo vt.global_cursor_default=0; do
    [[ " $LINE " == *" $word "* ]] || LINE+=" $word"
  done
  if [[ "$LINE" == *root=* ]]; then  # never write a line that the Pi could not start with
    echo "$LINE" >"$BOOT/cmdline.txt.new"
    sync "$BOOT/cmdline.txt.new"        # else it could be empty after a power cut
    mv "$BOOT/cmdline.txt.new" "$BOOT/cmdline.txt"
  fi
fi
if [[ -f "$BOOT/config.txt" ]] && ! grep -q '^disable_splash=' "$BOOT/config.txt"; then
  [[ -f "$BOOT/config.txt.before-pi-home" ]] || cp "$BOOT/config.txt" "$BOOT/config.txt.before-pi-home"
  printf '\n[all]\ndisable_splash=1\n' >>"$BOOT/config.txt"
fi

# After a fault in the kernel itself the display stays black, and a restart hangs as well. Nobody should have to pull
# the plug then: the Pi starts again by itself after ten seconds.
printf 'kernel.panic_on_oops = 1\nkernel.panic = 10\n' >"$RESCUE"
sysctl -q -p "$RESCUE" || echo "  After a fault in the kernel somebody has to pull the plug."

echo "[7/7] Starting..."
# Pi Home compares this with its own number after an update of itself (see system.py).
python3 -I -c 'import re, sys; print(re.search(r"^LEVEL = (\d+)", open(sys.argv[1]).read(), re.M)[1])' "$FOLDER/pi_home/system.py" >"$STATE/level"
sync    # from here on somebody may pull the plug
[[ -n "${NO_RESTART:-}" ]] || systemctl restart pi-home
echo "Done. After a restart the Pi comes straight to the home screen."
if NAME="$(nmcli -g 802-11-wireless.ssid connection show pi-hotspot 2>/dev/null)" && [[ -n "$NAME" ]]; then      # somebody without a display would never see it
  echo
  echo "Without a display, use a phone or a tablet: while there is no other network, it finds"
  echo "  the Wi-Fi    $NAME"
  echo "  password     $(nmcli -s -g 802-11-wireless-security.psk connection show pi-hotspot)"
  echo "  and then     http://192.168.4.1"
fi
