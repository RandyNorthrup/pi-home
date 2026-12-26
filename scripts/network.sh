#!/usr/bin/env bash
# Let Pi Home look after the network: a cable, a Wi-Fi, a hotspot for phones, or all of them at once.
#
#   sudo scripts/network.sh              set it up, or set it up again
#   sudo scripts/network.sh --remove     back to how it was
#
# install.sh calls it. The hotspot of Motion Studio or Motion Games keeps its name
# and its password, but NetworkManager runs it from now on instead of hostapd.
# The cable is not touched, so nobody who is connected through it is cut off.
# Paired phones and tablets also get a small network over Bluetooth, for the page and for TouchOSC.
#
# HOME_USER chooses another user than the one who calls this.
# HOTSPOT_NAME and HOTSPOT_PASSWORD are for a hotspot that does not exist yet.
set -euo pipefail

[[ $EUID == 0 ]] || { echo "Please run this with sudo." >&2; exit 1; }
WHO="${HOME_USER:-${SUDO_USER:-$(id -un 1000)}}"
NAME=pi-hotspot
ADDRESS=192.168.4.1
NETWORK=192.168.4.0/24
BLUE=pi-bluetooth
BRIDGE=btnet
BLUE_ADDRESS=192.168.5.1
BLUE_NETWORK=192.168.5.0/24
BLUE_PROFILE="/etc/NetworkManager/system-connections/$BLUE.nmconnection"
PHONE=pi-phone
PHONE_PROFILE="/etc/NetworkManager/system-connections/$PHONE.nmconnection"
PROFILE="/etc/NetworkManager/system-connections/$NAME.nmconnection"
PORTAL=/etc/NetworkManager/dnsmasq-shared.d/pi-home.conf
RULE=/etc/polkit-1/rules.d/60-pi-home.rules
RIGHTS=/etc/sudoers.d/pi-home-network
TABLE=/etc/pi-home/network.nft
UNIT=/etc/systemd/system/pi-home-network.service
OLD_JSON=/etc/motion_studio/wifi.json
OLD_HOSTAPD=/etc/hostapd/hostapd.conf
OLD_CONF=/etc/NetworkManager/conf.d/99-motion-studio-ap.conf
OLD_SERVICES=(motion-studio-ap-net hostapd dnsmasq)
KEPT=/var/lib/pi-home/network
export LC_ALL=C.UTF-8

if [[ "${1:-}" == --remove ]]; then
  systemctl disable --now pi-home-network 2>/dev/null || true
  nmcli connection delete "$NAME" >/dev/null 2>&1 || true
  nmcli connection delete "$BLUE" >/dev/null 2>&1 || true
  nmcli connection delete "$PHONE" >/dev/null 2>&1 || true
  if [[ -e /sys/class/net/ap0 ]]; then iw dev ap0 del || true; fi
  rm -f "$PROFILE" "$BLUE_PROFILE" "$PHONE_PROFILE" "$PORTAL" "$RULE" "$RIGHTS" "$TABLE" "$UNIT"
  rmdir /etc/pi-home 2>/dev/null || true
  systemctl daemon-reload
  if [[ -f "$KEPT/unmanaged.conf" ]]; then
    install -m 644 "$KEPT/unmanaged.conf" "$OLD_CONF"
    systemctl reload NetworkManager
  fi
  if [[ -s "$KEPT/services" ]]; then
    while read -r service; do
      systemctl enable --now "$service" || echo "  $service does not start"
    done <"$KEPT/services"
    echo "  hostapd runs the hotspot again."
  fi
  rm -rf "$KEPT"
  exit
fi

if ! systemctl is-active --quiet NetworkManager; then
  echo "  This system does not use NetworkManager, so its network stays as it is."
  exit
fi

# 1. What is needed. Nothing is changed before all of it is there.
MISSING=()
for package in iw nftables dnsmasq-base polkitd wireless-regdb python3-nacl; do
  [[ "$(dpkg-query -W -f '${Status}' "$package" 2>/dev/null)" == *"ok installed" ]] || MISSING+=("$package")
done
if ((${#MISSING[@]})); then
  apt-get update
  apt-get install -y --no-install-recommends "${MISSING[@]}"
fi

# 2. The hotspot as a connection of NetworkManager. It is not started here: Pi Home does that when it is needed.
if [[ ! -f "$PROFILE" ]]; then
  python3 -I - "$PROFILE" "$NAME" "$ADDRESS" "$OLD_JSON" "$OLD_HOSTAPD" <<'PYTHON'
import json, os, secrets, sys, uuid

target, own, address, card, hostapd = sys.argv[1:]
old = {}
try:
    with open(card, encoding="utf-8") as file:
        old = json.load(file)
except (OSError, ValueError):
    pass
try:  # what hostapd uses is what the phones know
    with open(hostapd, encoding="utf-8") as file:
        facts = dict(line.rstrip("\n").split("=", 1) for line in file if "=" in line)
    old = {"ssid": facts["ssid"], "password": facts["wpa_passphrase"]}
except (OSError, ValueError, KeyError):
    pass
name = old.get("ssid") or os.environ.get("HOTSPOT_NAME") or "Pi Home"
password = old.get("password") or os.environ.get("HOTSPOT_PASSWORD") or "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(10))
if not 8 <= len(password) <= 63 or len(name.encode()) > 32:
    sys.exit("The name of a hotspot has at most 32 characters, and its password has 8 to 63.")


def value(text):
    """As the files of NetworkManager want it."""
    text = text.replace("\\", "\\\\")
    return "\\s" + text[1:] if text.startswith(" ") else text


profile = f"""[connection]
id={own}
uuid={uuid.uuid4()}
type=wifi
autoconnect=false

[wifi]
mode=ap
ssid={value(name.replace(";", chr(92) + ";"))}
band=bg
channel=6
# Phones reach the Raspberry Pi, but not each other.
ap-isolation=1
powersave=2

[wifi-security]
key-mgmt=wpa-psk
proto=rsn;
pairwise=ccmp;
group=ccmp;
# Protected frames: some phones cannot join a small hotspot that offers them.
pmf=1
psk={value(password)}

[ipv4]
method=shared
address1={address}/24

[ipv6]
method=disabled
"""
with open(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
    file.write(profile)
PYTHON
fi
nmcli connection load "$PROFILE"
if [[ "$(nmcli -g 802-11-wireless.mode connection show "$NAME" 2>/dev/null)" != ap ]]; then
  rm -f "$PROFILE"
  echo "NetworkManager does not accept the hotspot. Nothing else has been changed." >&2
  exit 1
fi

# A paired device joins this one over Bluetooth. NetworkManager offers it whenever there is a Bluetooth radio.
if [[ ! -f "$BLUE_PROFILE" ]]; then
  cat >"$BLUE_PROFILE.new" <<EOF
[connection]
id=$BLUE
uuid=$(cat /proc/sys/kernel/random/uuid)
type=bluetooth
interface-name=$BRIDGE
autoconnect=true
autoconnect-retries=1

[bluetooth]
type=nap

[bridge]
stp=false

[ipv4]
method=shared
address1=$BLUE_ADDRESS/24

[ipv6]
method=disabled
EOF
  chmod 600 "$BLUE_PROFILE.new"
  mv "$BLUE_PROFILE.new" "$BLUE_PROFILE"
fi
nmcli connection load "$BLUE_PROFILE" || echo "  Bluetooth stays without a network."
# Once is enough: with more, NetworkManager tries it several times a second whenever Bluetooth starts again. Pi Home does that with patience.
nmcli connection modify "$BLUE" connection.autoconnect-retries 1 || true

# A phone or a tablet with USB tethering is a network at a cable. Whatever else leads into the internet is better than its mobile data.
cat >"$PHONE_PROFILE.new" <<EOF
[connection]
id=$PHONE
uuid=2b1c7a52-6f0e-4d0f-9d6f-5a7c0e8f3b41
type=ethernet
autoconnect-priority=10
multi-connect=3

[match]
driver=rndis_host;cdc_ether;cdc_ncm;ipheth;

[ipv4]
method=auto
route-metric=900

[ipv6]
method=auto
route-metric=900
EOF
chmod 600 "$PHONE_PROFILE.new"
mv "$PHONE_PROFILE.new" "$PHONE_PROFILE"
nmcli connection load "$PHONE_PROFILE" || echo "  A phone at a USB cable gets the usual settings."

# 3. Phones that join get the page of the Raspberry Pi: whatever they look for, this is the answer.
mkdir -p "$(dirname "$PORTAL")" "$(dirname "$TABLE")" "$(dirname "$RULE")"
cat >"$PORTAL" <<EOF
# Made by Pi Home. NetworkManager uses it for its hotspot.
no-resolv
address=/#/$ADDRESS
dhcp-option=tag:!$BRIDGE,3,$ADDRESS
dhcp-option=tag:!$BRIDGE,6,$ADDRESS
# RFC 8910: phones open this page at once.
dhcp-option=tag:!$BRIDGE,114,http://$ADDRESS/
# Over Bluetooth there is no way into the internet. So a phone keeps the one that it has.
dhcp-option=tag:$BRIDGE,3
dhcp-option=tag:$BRIDGE,6
EOF

cat >"$TABLE" <<EOF
# Made by Pi Home. The page is at port 8080, and an address without a port means port 80.
table ip pi_home
delete table ip pi_home
table ip pi_home {
  chain arrive {
    type nat hook prerouting priority dstnat; policy accept;
    ip saddr $NETWORK tcp dport { 80, 443 } redirect to :8080
    fib daddr type local tcp dport 80 redirect to :8080
  }
  # Whoever is in the hotspot or comes over Bluetooth reaches the Raspberry Pi, but not the network behind it.
  chain pass {
    type filter hook forward priority filter; policy accept;
    ip saddr { $NETWORK, $BLUE_NETWORK } drop
    ip daddr { $NETWORK, $BLUE_NETWORK } drop
  }
}
EOF
nft -c -f "$TABLE"
cat >"$UNIT" <<EOF
[Unit]
Description=Leads phones to the page of Pi Home
After=nftables.service
Before=network.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f $TABLE
ExecStop=/usr/sbin/nft delete table ip pi_home

[Install]
WantedBy=multi-user.target
EOF

# 4. The user of Pi Home may change connections, and add a second interface to the radio of a Wi-Fi.
cat >"$RULE" <<EOF
// Made by Pi Home: its user may join a Wi-Fi and run the hotspot.
polkit.addRule(function (action, subject) {
  var own = "org.freedesktop.NetworkManager.";
  var allowed = ["enable-disable-wifi", "network-control", "settings.modify.system", "wifi.scan", "wifi.share.protected"];
  if (subject.user == "$WHO" && action.id.indexOf(own) == 0 && allowed.indexOf(action.id.substring(own.length)) >= 0) {
    return polkit.Result.YES;
  }
});
EOF
chmod 644 "$RULE"
DRAFT="$(mktemp)"
for radio in wlan0 wlan1 wlan2; do
  echo "$WHO ALL=(root) NOPASSWD: /usr/sbin/iw dev $radio interface add ap0 type __ap"
done >"$DRAFT"
echo "$WHO ALL=(root) NOPASSWD: /usr/sbin/iw dev ap0 del" >>"$DRAFT"
visudo -cqf "$DRAFT"
install -m 440 -o root -g root "$DRAFT" "$RIGHTS"
rm -f "$DRAFT"

# 5. Everything new is there. Only now the old hotspot ends, and its radio goes to NetworkManager.
if [[ -f "$OLD_CONF" ]] || systemctl is-enabled --quiet hostapd 2>/dev/null; then
  mkdir -p "$KEPT"
  if [[ -f "$OLD_CONF" ]]; then cp "$OLD_CONF" "$KEPT/unmanaged.conf"; fi
  if [[ ! -s "$KEPT/services" ]]; then  # the list of a run that was interrupted is the right one
    for service in "${OLD_SERVICES[@]}"; do
      if systemctl is-enabled --quiet "$service" 2>/dev/null; then echo "$service"; fi
    done >"$KEPT/services"
  fi
  RADIO="$(sed -n 's/^unmanaged-devices=interface-name://p' "$OLD_CONF" 2>/dev/null || true)"
  RADIO="${RADIO:-wlan0}"
  for service in "${OLD_SERVICES[@]}"; do
    systemctl disable --now "$service" 2>/dev/null || true
  done
  if command -v iptables >/dev/null; then
    for port in 80 443; do
      while iptables -t nat -D PREROUTING -i "$RADIO" -p tcp --dport "$port" -j REDIRECT --to-port 8080 2>/dev/null; do :; done
    done
  fi
  ip address flush dev "$RADIO" 2>/dev/null || true
  rm -f "$OLD_CONF"
fi
systemctl daemon-reload
systemctl enable pi-home-network
systemctl restart pi-home-network
systemctl reload NetworkManager
nmcli radio wifi on

COUNTRY="$(iw reg get | sed -n 's/^country \(..\):.*/\1/p' | head -1)"
if [[ -z "$COUNTRY" || "$COUNTRY" == 00 ]]; then
  echo "  The country of the Wi-Fi is not set, so some channels stay closed. For the USA: sudo raspi-config nonint do_wifi_country US"
fi
echo "  NetworkManager looks after the network now."
