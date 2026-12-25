#!/bin/bash -p
# Installs packages of Raspberry Pi OS for the Pi Store. install.sh puts this into
# /usr/local/lib/pi-home, where only root can change it, and allows the user of Pi
# Home to run it. So it takes nothing but names, and it never removes a package.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive
unset APT_CONFIG
cd /

(($# > 0 && $# <= 40)) || exit 2
for name in "$@"; do
  # apt-get takes a minus at the end as "remove it".
  [[ "$name" =~ ^[a-z0-9][a-z0-9+.-]*[a-z0-9+]$ ]] || { echo "This is not a package: $name" >&2; exit 2; }
done
[[ -z "${PI_HOME_CHECK_ONLY:-}" ]] || exit 0

WAIT=(-o DPkg::Lock::Timeout=300)
dpkg --configure -a     # after a power cut
apt-get "${WAIT[@]}" update
apt-get "${WAIT[@]}" install -y --no-install-recommends --no-remove -- "$@"
