#!/bin/bash -p
# Keep the card tidy where only root may do that: downloaded packages, old logs, and
# packages that no app needs any more.
#
#   sudo scripts/storage.sh              set it up, or set it up again. Nothing is removed yet
#   sudo scripts/storage.sh --remove     back to how it was
#
# install.sh calls it. HOME_USER chooses another user than the one who calls this.
#
# It puts a copy of itself into /usr/local/lib/pi-home, where only root can change it, and
# allows the user of Pi Home exactly two commands. Neither of them takes any more words:
#
#   storage clean        remove packages that are downloaded and installed already, and old logs
#   storage packages     remove packages that Pi Home has brought for apps, and that no app needs any more
#
# Which packages Pi Home has brought is in a list that only root can change. get-packages.sh
# writes it. Everything else stays, whoever has installed it.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C DEBIAN_FRONTEND=noninteractive
unset APT_CONFIG
umask 022
SELF="$(realpath "${BASH_SOURCE[0]}")"
cd /

HELPER=/usr/local/lib/pi-home/storage
FACTS=/etc/pi-home/storage
RIGHTS=/etc/sudoers.d/pi-home-storage
LIST=/var/lib/pi-home/packages
LOGS=/var/log
JOURNAL=/etc/systemd/journald.conf.d/60-pi-home.conf
STAYS=20M               # of the journal. clean.py has the same number
DAYS=14                 # after which a log that has been put aside goes. clean.py has the same number
OWN="git ca-certificates python3-numpy python3-pil python3-pygame python3-qrcode python3-nacl iw nftables dnsmasq-base polkitd wireless-regdb
pipewire pipewire-bin pipewire-alsa wireplumber rtkit libspa-0.2-bluetooth samba wsdd2"      # those of Pi Home itself. packages.py has the same ones
BROKEN=3 MORE=4

# One name in each line, and nothing that is no name.
names() { tr -s ' \t' '\n' | grep -Ex '[a-z0-9][a-z0-9+.-]*[a-z0-9+]' | sort -u || true; }

# Those that are installed.
# shellcheck disable=SC2016  # dpkg-query fills in ${Package} itself, the shell must not
installed() { xargs -r dpkg-query -W -f '${Package} ${db:Status-Status}\n' 2>/dev/null | sed -n 's/ installed$//p' | sort -u || true; }

# The system looks for updates by itself, often just after the start. It then holds a lock for a while.
patiently() {
  local said until=$((SECONDS + 300))
  until said="$("$@" 2>&1)"; do
    if [[ "$said" != *lock* ]] || ((SECONDS > until)); then
      echo "$said" >&2
      return 1
    fi
    sleep 5
  done
}

# -- downloaded packages and old logs ----------------------------------------------------------
clean() {
  local bad=0
  # The two lists beside them are not leftovers. apt would have to make them again.
  patiently apt-get clean -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache= || bad=1
  journalctl --quiet --vacuum-size="$STAYS" || bad=1
  find "$LOGS" -xdev -maxdepth 2 -type f -regextype posix-extended -regex '.*\.(gz|xz|old|[0-9]+)' -mtime "+$((DAYS - 1))" -not -path "$LOGS/journal/*" -delete || bad=1
  return "$bad"
}

# -- packages that no app needs any more -----------------------------------------------------------
would_go() { apt-get -s "$@" | sed -n 's/^\(Remv\|Purg\|Inst\) \([^ ]*\).*/\2/p' | sort -u; }

remove_packages() {
  local who folder places needed unneeded before gone
  [[ -s "$LIST" && -s "$FACTS" ]] || return 0
  { read -r who; read -r folder; } <"$FACTS"
  # Somebody may have told the service that the apps are elsewhere.
  places="$(systemctl show --property=Environment --value pi-home 2>/dev/null | tr ' ' '\n' | sed -n 's/^PI_HOME_APPS=//p' || true)"
  if ! needed="$(cd "$folder" && sudo -u "$who" -H env ${places:+"PI_HOME_APPS=$places"} python3 -m pi_home.apps --all)"; then
    echo "It is not clear what the apps need, so nothing goes." >&2
    exit "$BROKEN"
  fi
  needed="$(names <<<"$needed $OWN")"
  unneeded="$(comm -23 <(names <"$LIST") - <<<"$needed" | installed)"
  if [[ -n "$unneeded" ]]; then
    patiently dpkg --configure -a       # after a power cut
    # shellcheck disable=SC2046,SC2086  # these are many names
    apt-mark manual $(installed <<<"$needed") $unneeded >/dev/null
    before="$(would_go autoremove)"     # what nobody needs anyway is not the business of Pi Home
    # shellcheck disable=SC2086
    apt-mark auto $unneeded >/dev/null
    gone="$(comm -13 <(echo "$before") <(would_go autoremove))"
    # shellcheck disable=SC2086
    if [[ -n "$gone" && "$(would_go remove -- $gone)" != "$gone" ]]; then
      apt-mark manual $unneeded >/dev/null
      echo "apt would change more than that, so nothing goes." >&2
      exit "$MORE"
    fi
    # shellcheck disable=SC2086
    if [[ -n "$gone" ]] && ! patiently apt-get remove -y -- $gone; then
      apt-mark manual $unneeded >/dev/null
      exit 1
    fi
  fi
  names <"$LIST" | comm -12 - <(echo "$needed") >"$LIST.new"
  mv "$LIST.new" "$LIST"
}

# -- the set-up ----------------------------------------------------------------------------------------
# What get-packages.sh has brought before it wrote a list. What somebody else has asked for as well stays theirs.
write_list() {
  install -d -m 755 "$(dirname "$LIST")"
  touch "$LIST"
  { zcat -f "$LOGS"/apt/history.log* 2>/dev/null || true; } | awk '
    /^Start-Date:/ { ours = 0 }
    /^Commandline: apt-get install -y --no-install-recommends --no-remove -- / { ours = 1 }
    /^Install: / {
      count = split(substr($0, 10), parts, /\),? ?/)
      for (number = 1; number <= count; number++)
        if (parts[number] != "" && parts[number] !~ /, automatic$/) {
          split(parts[number], name, /[: ]/)
          if (ours) mine[name[1]] = 1; else theirs[name[1]] = 1
        }
    }
    END { for (one in mine) if (!(one in theirs)) print one }' | cat - "$LIST" | names >"$LIST.new"
  mv "$LIST.new" "$LIST"
}

# Without a limit, the journal may take 4 GB.
limit_journal() {
  local before=""
  if [[ -e "$JOURNAL" ]]; then before="$(<"$JOURNAL")"; fi
  rm -f "$JOURNAL"
  if ! systemd-analyze cat-config systemd/journald.conf 2>/dev/null | grep -E '^(System|Runtime)MaxUse=' >/dev/null; then    # else somebody has thought about it
    install -d -m 755 "$(dirname "$JOURNAL")"
    printf '# Made by Pi Home, so that logs do not fill the card.\n[Journal]\nSystemMaxUse=50M\nRuntimeMaxUse=20M\n' >"$JOURNAL"
  fi
  if [[ "$before" != "$(cat "$JOURNAL" 2>/dev/null || true)" ]]; then systemctl restart systemd-journald; fi
}

set_up() {
  local who folder draft
  who="${HOME_USER:-${SUDO_USER:-$(id -un 1000)}}"
  getent passwd "$who" >/dev/null || { echo "There is no user $who." >&2; exit 1; }
  folder="$(dirname "$(dirname "$SELF")")"
  install -d -m 755 "$(dirname "$FACTS")" "$(dirname "$HELPER")"
  [[ -e "$FACTS" ]] || write_list       # only the first time
  printf '%s\n%s\n' "$who" "$folder" >"$FACTS"
  install -m 755 -o root -g root "$SELF" "$HELPER"
  draft="$(mktemp)"
  echo "$who ALL=(root) NOPASSWD: $HELPER clean, $HELPER packages" >"$draft"
  visudo -cqf "$draft"
  install -m 440 -o root -g root "$draft" "$RIGHTS"
  rm -f "$draft"
  limit_journal
  echo "  The card stays tidy: packages and logs that nobody needs any more go by themselves."
}

remove() {
  rm -f "$RIGHTS" "$FACTS" "$HELPER" "$LIST"
  if [[ -e "$JOURNAL" ]]; then
    rm -f "$JOURNAL"
    systemctl restart systemd-journald
  fi
  rmdir "$(dirname "$HELPER")" "$(dirname "$FACTS")" "$(dirname "$LIST")" "$(dirname "$JOURNAL")" 2>/dev/null || true
  echo "  Packages and logs stay on the card from now on."
}

[[ $EUID == 0 ]] || { echo "Please run this with sudo." >&2; exit 1; }
(($# < 2)) || { echo "This takes one word at most." >&2; exit 2; }
case "${1:-}" in
  "" | --remove) ;;
  *)    # the display and the games come first
    renice -n 10 $$ >/dev/null 2>&1 || true
    ionice -c 3 -p $$ 2>/dev/null || true
    ;;
esac
case "${1:-}" in
  "") set_up ;;
  --remove) remove ;;
  clean) clean ;;
  packages) remove_packages ;;
  *) echo "This knows only clean, packages and --remove." >&2; exit 2 ;;
esac
