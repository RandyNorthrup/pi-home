#!/bin/bash -p
# Installs packages of Raspberry Pi OS for the installer and the Pi Store. install.sh
# puts a copy into /usr/local/lib/pi-home, where only root can change it, and allows
# the user of Pi Home to run that. So it takes nothing but exact names, and it never
# removes a package.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C
unset APT_CONFIG
cd /

(($# > 0 && $# <= 100)) || exit 2
for name in "$@"; do
  # apt-get takes a minus at the end as "remove it".
  [[ "$name" =~ ^[a-z0-9][a-z0-9+.-]*[a-z0-9+]$ ]] || { echo "This is not a package: $name" >&2; exit 2; }
done
[[ -z "${PI_HOME_CHECK_ONLY:-}" ]] || exit 0

# The system looks for updates by itself, often just after the start. It then holds a lock for a while.
patiently() {
  local said until=$((SECONDS + 600))
  until said="$("$@" 2>&1)"; do
    if [[ "$said" != *lock* ]] || ((SECONDS > until)); then
      echo "$said" >&2
      return 1
    fi
    sleep 5
  done
}

patiently dpkg --configure -a   # after a power cut
patiently apt-get update
for name in "$@"; do
  # apt-get takes a name that it does not know as a pattern, which can mean hundreds of packages.
  apt-cache pkgnames "$name" | grep -Fx -- "$name" >/dev/null || { echo "There is no package $name" >&2; exit 3; }
done
patiently apt-get install -y --no-install-recommends --no-remove -- "$@"
