#!/bin/bash
# Debian 13 in a folder of its own, for the trials with PipeWire. Nothing of the WSL system changes.
set -euo pipefail
D=$HOME/bthp-lab; mkdir -p $D/root; cd $D
if [ ! -e root/etc/debian_version ]; then
  T=$(curl -s "https://auth.docker.io/token?service=registry.docker.io&scope=repository:library/debian:pull" | python3 -c 'import json,sys;print(json.load(sys.stdin)["token"])')
  A="Accept: application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json, application/vnd.docker.distribution.manifest.list.v2+json"
  R=https://registry-1.docker.io/v2/library/debian
  M=$(curl -s -H "Authorization: Bearer $T" -H "$A" $R/manifests/trixie-slim | python3 -c 'import json,sys;print(next(m["digest"] for m in json.load(sys.stdin)["manifests"] if m["platform"]["architecture"]=="amd64"))')
  L=$(curl -s -H "Authorization: Bearer $T" -H "$A" $R/manifests/$M | python3 -c 'import json,sys;print(json.load(sys.stdin)["layers"][0]["digest"])')
  curl -sL -H "Authorization: Bearer $T" $R/blobs/$L -o layer.tgz
  echo "${L#sha256:}  layer.tgz" | sha256sum -c
  unshare --map-auto --map-root-user tar -xzf layer.tgz -C root
fi
cp /etc/resolv.conf root/etc/resolv.conf 2>/dev/null || true
unshare --map-auto --map-root-user -m -p -f --kill-child bash -c '
  mount --bind root root; mount -t proc proc root/proc; mount --rbind /dev root/dev
  chroot root env DEBIAN_FRONTEND=noninteractive PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C bash -c "
    printf \"#!/bin/sh\nexit 101\n\" >/usr/sbin/policy-rc.d; chmod +x /usr/sbin/policy-rc.d
    apt-get update -qq && apt-get install -y -qq --no-install-recommends pipewire pipewire-bin pipewire-alsa wireplumber libspa-0.2-bluetooth bluez-alsa-utils bluez alsa-utils dbus python3-dbus python3-gi python3-numpy systemd procps libsbc1 sudo 2>&1 | tail -3
    dpkg -l | grep -E \"pipewire|wireplumber|spa-0|bluez\" | cut -c1-70"'
