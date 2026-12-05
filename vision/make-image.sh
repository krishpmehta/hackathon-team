#!/bin/bash
# Builds the 64-bit "oak" image on lucy. docker build can't be used: lucy's 32-bit
# Docker blocks 64-bit system calls unless the container runs with seccomp=unconfined.
set -e
sudo docker rm -f oak-build >/dev/null 2>&1 || true
sudo docker run --name oak-build --platform linux/arm64 --security-opt seccomp=unconfined \
  python:3.12-slim-bookworm sh -c '
    apt-get update -qq && apt-get install -y -qq --no-install-recommends libusb-1.0-0 >/dev/null &&
    rm -rf /var/lib/apt/lists/* &&
    pip install --no-cache-dir -q "depthai<3" numpy &&
    python3 -c "import depthai as dai; print(\"installed depthai\", dai.__version__)"'
sudo docker commit --change 'WORKDIR /work' --change 'CMD ["python3"]' oak-build oak >/dev/null
sudo docker rm oak-build >/dev/null
sudo docker images oak
