#!/bin/bash
# Runs a command in the 64-bit camera container with the OAK camera and ~/oak mounted.
# Examples:  bash ~/oak/run.sh python3 test_camera.py      bash ~/oak/run.sh bash
# The eye daemon's socket directory is shared so camera code can send eye events.
tty=(-i); [ -t 0 ] && tty=(-it)
exec sudo docker run --rm "${tty[@]}" --platform linux/arm64 --security-opt seccomp=unconfined \
  --privileged -v /dev/bus/usb:/dev/bus/usb --device-cgroup-rule='c 189:* rmw' \
  -v "$HOME/oak":/work -v /run/user/$(id -u):/run/user/$(id -u) -e XDG_RUNTIME_DIR=/run/user/$(id -u) \
  --network host oak "$@"
