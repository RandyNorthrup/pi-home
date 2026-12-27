#!/bin/bash
# usage: lab.sh COMMAND...   runs it in the Debian folder, with a D-Bus, a PipeWire and a WirePlumber of its own. /rig is this folder.
# Nothing that is written stays, so several of them can run at the same time.
R=$HOME/bthp-lab/root
W=/mnt/c/Users/$WINUSER/AppData/Local/Temp/claude/s/490322250091/scratchpad
exec unshare --map-auto --map-root-user -m -p -n -f --kill-child bash -c '
  R=$1; W=$2; shift 2
  T=${R%/root}/layer; mkdir -p $T; mount -t tmpfs tmpfs $T; mkdir $T/{upper,work,all}
  mount -t overlay overlay -o lowerdir=$R,upperdir=$T/upper,workdir=$T/work,userxattr $T/all; R=$T/all
  mount -t proc proc $R/proc; mount --rbind /dev $R/dev; mkdir -p $R/rig $R/home-app $R/studio; mount --bind $W/bthp/rig $R/rig; mount --bind $W/wt/home-headphones $R/home-app; mount --bind $W/wt/studio-headphones $R/studio
  mount -t tmpfs tmpfs $R/run; mount -t tmpfs tmpfs $R/tmp; mount -t tmpfs tmpfs $R/root; ip link set lo up 2>/dev/null
  exec chroot $R env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 "$@"' x "$R" "$W" "$@"
