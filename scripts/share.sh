#!/bin/bash -p
# Share the folder "Files" in the network, so that every computer and phone can copy into it.
#
#   sudo scripts/share.sh              set it up, or set it up again. It stays switched off
#   sudo scripts/share.sh --remove     back to how it was. The files stay
#
# install.sh calls it. HOME_USER chooses another user than the one who calls this.
#
# It puts a copy of itself into /usr/local/lib/pi-home, where only root can change it, and
# allows the user of Pi Home exactly two commands. They are the switch in the settings:
#
#   share on       reads the password from its input. The first time, it installs Samba
#   share off
#
# Samba gets a service and settings of its own. Those of the package, which would share the
# home folders and printers as well, are never used, and a Samba that somebody has set up
# here before stays as it is. The service calls "share config" when it starts and whenever
# the network changes.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 022

HELPER=/usr/local/lib/pi-home/share
FREE=/usr/local/lib/pi-home/free-space
PACKAGES=/usr/local/lib/pi-home/get-packages
FACTS=/etc/pi-home/share
RIGHTS=/etc/sudoers.d/pi-home-share
UNITS=/etc/systemd/system
CHANGES=/etc/NetworkManager/dispatcher.d
STATE=/var/lib/pi-home/share
RUN=/run/pi-home-share
SMBD=/usr/sbin/smbd
WSDD=/usr/sbin/wsdd2
UNIT=pi-home-share
FINDER=pi-home-share-finder     # so that Windows finds it by its name, and shows it under "Network"
NAME=files                      # for the login. share.py has the same one
SPARE=1000000                   # kilobytes that computers do not get to see as free, as in files.py
NO_PACKAGES=3 TAKEN=4           # share.py knows what these mean

is_there() { [[ "$(dpkg-query -W -f '${Status}' "$1" 2>/dev/null)" == *"ok installed" ]]; }

# -- what Samba reads -------------------------------------------------------------------------
# The networks that the Raspberry Pi is in right now, with the hotspot and the one over Bluetooth.
networks() {
  ip -o address show scope global | awk '$4 !~ /\/(32|128)$/ { print $4 }' | sort -u | tr '\n' ' '
}

write_config() {
  local who folder
  { read -r who; read -r folder; } <"$FACTS"
  install -d -m 755 "$RUN" "$RUN/lock" "$RUN/cache" "$RUN/ncalrpc"
  install -d -m 700 "$STATE" "$STATE/private" "$STATE/state"
  cat >"$RUN/smb.conf.new" <<END
# Made by Pi Home when this service starts. Its scripts/share.sh tells what this is for.
[global]
server role = standalone server
server string = Pi Home
workgroup = WORKGROUP
smb ports = 445
disable netbios = yes
server min protocol = SMB2
hosts allow = 127.0.0.1 ::1 fe80::/10 $(networks)
hosts deny = ALL
map to guest = Never
restrict anonymous = 2
usershare max shares = 0
load printers = no
printing = bsd
printcap name = /dev/null
disable spoolss = yes
mdns name = mdns
passdb backend = tdbsam:$STATE/passdb.tdb
private dir = $STATE/private
state directory = $STATE/state
cache directory = $RUN/cache
lock directory = $RUN/lock
pid directory = $RUN
ncalrpc dir = $RUN/ncalrpc
logging = systemd
log level = 0
# A Raspberry Pi has little memory. Without this, a quick computer may have 512 MB on their way.
smb2 max credits = 512
server multi channel support = no
max smbd processes = 20
deadtime = 30
# What Macs want to remember about a file goes into the file, and not into others beside it.
vfs objects = fruit streams_xattr
fruit:metadata = stream
fruit:veto_appledouble = no
fruit:nfs_aces = no
fruit:wipe_intentionally_left_blank_rfork = yes
fruit:delete_empty_adfiles = yes

[Files]
comment = Films, music, pictures and games
path = $folder
valid users = $NAME
force user = $who
read only = no
guest ok = no
create mask = 0644
directory mask = 0755
follow symlinks = no
wide links = no
hide dot files = yes
hide special files = yes
# What the page of Pi Home has not received completely yet.
veto files = /.pi-home-*/
delete veto files = yes
dfree command = $FREE
dfree cache time = 60
END
  mv "$RUN/smb.conf.new" "$RUN/smb.conf"
}

# -- the switch -----------------------------------------------------------------------------------
# A package starts its services as soon as it is installed. These must not: they would share more than one folder.
get_samba() {
  local package services=()
  for package in samba wsdd2; do
    is_there "$package" && continue
    case "$package" in
      samba) services+=(smbd nmbd) ;;
      *) services+=("$package") ;;
    esac
  done
  ((${#services[@]})) || return 0
  systemctl mask --runtime --quiet "${services[@]}"     # until the next start of the system at most
  # Without wsdd2, only Windows needs the address instead of the name.
  if ! "$PACKAGES" samba wsdd2 && ! "$PACKAGES" samba; then
    systemctl unmask --runtime --quiet "${services[@]}"
    exit "$NO_PACKAGES"
  fi
  systemctl unmask --runtime --quiet "${services[@]}"
  systemctl disable --quiet "${services[@]}" 2>/dev/null || true
}

switch_on() {
  local password=""
  IFS= read -r password || true
  [[ "$password" =~ ^[a-z]{4}(\ [a-z]{4}){3}$ ]] || { echo "This is not a password of Pi Home." >&2; exit 2; }
  get_samba
  if ! systemctl is-active --quiet "$UNIT" && [[ -n "$(ss -H -l -t -n 'sport = :445')" ]]; then
    echo "Something else uses the port of Samba." >&2
    exit "$TAKEN"
  fi
  if ! getent passwd "$NAME" >/dev/null; then
    install -d -m 700 "$STATE"
    useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin --comment "Network share of Pi Home" "$NAME"
    touch "$STATE/made-user"
  elif [[ ! -e "$STATE/made-user" ]]; then
    echo "There is a user called $NAME already, and it is not from Pi Home." >&2
    exit 1
  fi
  write_config
  printf '%s\n%s\n' "$password" "$password" | smbpasswd -c "$RUN/smb.conf" -s -a "$NAME" >/dev/null
  systemctl enable --quiet "$UNIT" "$FINDER"
  systemctl restart "$UNIT"     # also when it is on already: whoever knows only the old password has to leave
}

switch_off() {
  systemctl disable --quiet --now "$FINDER" "$UNIT"
}

# -- the set-up ----------------------------------------------------------------------------------------
write_free() {
  cat >"$FREE" <<END
#!/bin/sh
# Made by Pi Home. Samba asks this for all kilobytes of the disk, and for those that are free.
# It gets $SPARE less than there are, because the Raspberry Pi needs them. Computers refuse a file that is larger.
PATH=/usr/bin:/bin
df -kP -- "\${1:-.}" | awk 'NR == 2 { free = \$4 - $SPARE; print \$2, (free > 0 ? free : 0), 1024 }'
END
  chmod 755 "$FREE"
}

write_units() {
  cat >"$UNITS/$UNIT.service" <<END
# Made by Pi Home. Its scripts/share.sh tells what this is for.
[Unit]
Description=The folder Files of this Raspberry Pi in the network
After=network.target avahi-daemon.service

[Service]
Type=notify
RuntimeDirectory=$UNIT
ExecStartPre=$HELPER config
ExecStart=$SMBD --foreground --no-process-group --configfile=$RUN/smb.conf
ExecReload=$HELPER config
ExecReload=/bin/kill -HUP \$MAINPID
LimitNOFILE=16384
# The display and the games come first.
Nice=5
IOSchedulingPriority=7
PrivateTmp=yes
ProtectKernelModules=yes
ProtectKernelTunables=yes
ProtectControlGroups=yes

[Install]
WantedBy=multi-user.target
END
  cat >"$UNITS/$FINDER.service" <<END
# Made by Pi Home. Windows finds the Raspberry Pi through this. Macs and Linux need only avahi, which is there anyway.
[Unit]
Description=Tells Windows about the folder Files of this Raspberry Pi
BindsTo=$UNIT.service
After=$UNIT.service
ConditionPathExists=$WSDD

[Service]
ExecStart=$WSDD -N %l -G WORKGROUP
Restart=on-failure
RestartSec=10
Nice=5
# The same as in the service of the package.
DynamicUser=true
AmbientCapabilities=CAP_NET_RAW CAP_NET_ADMIN
PrivateTmp=true
PrivateDevices=true
ProtectSystem=full
ProtectHome=true

[Install]
WantedBy=$UNIT.service
END
  if [[ -d "$CHANGES" ]]; then
    cat >"$CHANGES/60-$UNIT" <<END
#!/bin/sh
# Made by Pi Home: the share is only for the networks that the Raspberry Pi is in, and these have changed.
case "\$2" in
  up | down | dhcp4-change | dhcp6-change)
    if systemctl is-active --quiet $UNIT; then systemctl --no-block reload $UNIT; fi
    ;;
esac
exit 0
END
    chmod 755 "$CHANGES/60-$UNIT"
  fi
}

set_up() {
  local who theirs draft
  who="${HOME_USER:-${SUDO_USER:-$(id -un 1000)}}"
  theirs="$(getent passwd "$who" | cut -d: -f6)"
  [[ -n "$theirs" ]] || { echo "There is no user $who." >&2; exit 1; }
  install -d -m 755 "$(dirname "$FACTS")" "$(dirname "$HELPER")"
  printf '%s\n%s\n' "$who" "$theirs/Files" >"$FACTS"
  install -m 755 -o root -g root "$(realpath "${BASH_SOURCE[0]}")" "$HELPER"
  write_free
  write_units
  draft="$(mktemp)"
  echo "$who ALL=(root) NOPASSWD: $HELPER on, $HELPER off" >"$draft"
  visudo -cqf "$draft"
  install -m 440 -o root -g root "$draft" "$RIGHTS"
  rm -f "$draft"
  systemctl daemon-reload
  if systemctl is-active --quiet "$UNIT"; then systemctl restart "$UNIT"; fi
  echo "  Files can be shared in the network. The switch is in the settings."
}

remove() {
  switch_off 2>/dev/null || true
  rm -f "$UNITS/$UNIT.service" "$UNITS/$FINDER.service" "$CHANGES/60-$UNIT" "$RIGHTS" "$FACTS" "$HELPER" "$FREE"
  if [[ -e "$STATE/made-user" ]]; then userdel "$NAME" 2>/dev/null || true; fi
  rm -rf "$STATE"
  rmdir "$(dirname "$HELPER")" "$(dirname "$FACTS")" 2>/dev/null || true
  systemctl daemon-reload
  echo "  Files are not shared any more. They are all still here."
}

[[ $EUID == 0 ]] || { echo "Please run this with sudo." >&2; exit 1; }
case "${1:-}" in
  "") set_up ;;
  --remove) remove ;;
  on) switch_on ;;
  off) switch_off ;;
  config) write_config ;;
  *) echo "This knows only on, off and --remove." >&2; exit 2 ;;
esac
