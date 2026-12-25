#!/usr/bin/env bash
# Make the Raspberry Pi start straight into the home screen, without a login.
#
#   sudo scripts/install.sh                      install, or install again
#   sudo scripts/install.sh ADDRESS...           the same, and add the apps from these git addresses
#   sudo scripts/install.sh --update             get the newest version of everything
#   sudo scripts/install.sh --remove             back to the text console with its login
#
# HOME_USER chooses another user than the one who calls this. KEEP_NETWORK=1 leaves
# the Wi-Fi and the hotspot to others (see network.sh).
set -euo pipefail

[[ $EUID == 0 ]] || { echo "Please run this with sudo." >&2; exit 1; }
FOLDER="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WHO="${HOME_USER:-${SUDO_USER:-$(id -un 1000)}}"
THEIRS="$(getent passwd "$WHO" | cut -d: -f6)"
UNIT=/etc/systemd/system/pi-home.service
RIGHTS=/etc/sudoers.d/pi-home
BOOT=/boot/firmware
[[ -f "$BOOT/cmdline.txt" ]] || BOOT=/boot
as_user() { sudo -u "$WHO" -H "$@"; }

if [[ "${1:-}" == --remove ]]; then
  systemctl disable --now pi-home 2>/dev/null || true
  rm -f "$UNIT" "$RIGHTS"
  if [[ -f /etc/pi-home/network.nft ]]; then "$FOLDER/scripts/network.sh" --remove; fi
  for file in cmdline.txt config.txt; do
    if [[ -f "$BOOT/$file.before-pi-home" ]]; then mv "$BOOT/$file.before-pi-home" "$BOOT/$file"; fi
  done
  if grep -qs "Pi Home" /etc/cloud/cloud-init.disabled; then rm -f /etc/cloud/cloud-init.disabled; fi
  systemctl daemon-reload
  systemctl enable --now getty@tty1
  echo "Pi Home is gone. Its folder and your apps are still here."
  exit
fi

echo "[1/7] Apps..."
as_user mkdir -p "$THEIRS/apps"
if [[ "${1:-}" == --update ]]; then
  shift
  for place in "$FOLDER" "$THEIRS"/apps/*; do
    if [[ -d "$place/.git" ]]; then
      echo "  $(basename "$place")"
      as_user git -C "$place" pull --ff-only --quiet || echo "  could not be updated, so it stays as it is"
    fi
  done
fi
for address in "$@"; do
  name="$(basename "$address" .git)"
  if [[ -e "$THEIRS/apps/$name" ]]; then
    echo "  $name is here already"
  else
    command -v git >/dev/null || { apt-get update && apt-get install -y git; }
    as_user git clone --quiet --depth 1 -- "$address" "$THEIRS/apps/$name"
    echo "  $name"
  fi
done

echo "[2/7] Packages..."
MISSING=()
for package in python3-numpy python3-pil python3-pygame python3-qrcode $(cd "$FOLDER" && as_user python3 -m pi_home.apps); do
  [[ "$(dpkg-query -W -f '${Status}' "$package" 2>/dev/null)" == *"ok installed" ]] || MISSING+=("$package")
done
if ((${#MISSING[@]})); then
  apt-get update
  apt-get install -y --no-install-recommends "${MISSING[@]}"
fi

echo "[3/7] Letting ${WHO} turn the Pi off..."
DRAFT="$(mktemp)"
echo "${WHO} ALL=(root) NOPASSWD: /usr/bin/systemctl poweroff, /usr/bin/systemctl reboot" >"$DRAFT"
visudo -cqf "$DRAFT"
install -m 440 -o root -g root "$DRAFT" "$RIGHTS"
rm -f "$DRAFT"

echo "[4/7] The network..."
if [[ -n "${KEEP_NETWORK:-}" ]]; then
  echo "  stays as it is"
elif ! HOME_USER="$WHO" "$FOLDER/scripts/network.sh"; then
  echo "  The network stays as it was. Everything else works. To try it again: sudo $FOLDER/scripts/network.sh"
fi

echo "[5/7] The service..."
sed "s|@USER@|${WHO}|g; s|@FOLDER@|${FOLDER}|g" "$FOLDER/scripts/pi-home.service" >"$UNIT"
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
    mv "$BOOT/cmdline.txt.new" "$BOOT/cmdline.txt"
  fi
fi
if [[ -f "$BOOT/config.txt" ]] && ! grep -q '^disable_splash=' "$BOOT/config.txt"; then
  [[ -f "$BOOT/config.txt.before-pi-home" ]] || cp "$BOOT/config.txt" "$BOOT/config.txt.before-pi-home"
  printf '\n[all]\ndisable_splash=1\n' >>"$BOOT/config.txt"
fi

echo "[7/7] Starting..."
systemctl restart pi-home
echo "Done. After a restart the Pi comes straight to the home screen."
