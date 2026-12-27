#!/bin/bash
# usage: lab.sh COMMAND...   runs it in the Debian folder, with a D-Bus, a PipeWire and a WirePlumber of its own. /rig is this folder.
R=$HOME/bthp-lab/root
W=/mnt/c/Users/$WINUSER/AppData/Local/Temp/claude/s/490322250091/scratchpad
exec unshare --map-auto --map-root-user -m -p -n -f --kill-child bash -c '
  R=$1; W=$2; shift 2
  mount --bind $R $R; mount -t proc proc $R/proc; mount --rbind /dev $R/dev; mkdir -p $R/rig $R/home-app $R/studio; mount --bind $W/bthp/rig $R/rig; mount --bind $W/wt/home-headphones $R/home-app; mount --bind $W/wt/studio-headphones $R/studio
  mount -t tmpfs tmpfs $R/run; mount -t tmpfs tmpfs $R/tmp; mount -t tmpfs tmpfs $R/root; ip link set lo up 2>/dev/null
  exec chroot $R env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 "$@"' x "$R" "$W" "$@"
