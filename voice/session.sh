#!/usr/bin/env bash
set -eu
cfg="$HOME/.config/pi-voice/env"
if [[ -f $cfg ]]; then set -a; source "$cfg"; set +a; fi
cd "$(dirname "$0")"
exec python3 robot.py
