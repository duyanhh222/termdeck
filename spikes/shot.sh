#!/bin/bash
# Screenshot TermDeck on a headless Broadway display (no window on your desktop).
# usage: spikes/shot.sh OUT.png [termdeck options...]
out=$1; shift
pgrep -f "gtk4-broadwayd :7" >/dev/null || { gtk4-broadwayd :7 >/tmp/broadway.log 2>&1 & sleep 1; }
cd "$(dirname "$0")/.." || exit 1
XDG_CONFIG_HOME=${XDG_CONFIG_HOME:-/tmp/td/config} XDG_STATE_HOME=${XDG_STATE_HOME:-/tmp/td/state} \
GDK_BACKEND=broadway BROADWAY_DISPLAY=:7 timeout 60 python3 -m termdeck --screenshot "$out" "$@" 2>&1 \
  | grep -v -E '^$|ghp_'
