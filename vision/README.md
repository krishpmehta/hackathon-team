# OAK-D Lite camera on the Pi

The robot's camera is a Luxonis **OAK-D-LITE-AF**: one autofocus colour camera (`CAM_A`) and two mono cameras for depth (`CAM_B`, `CAM_C`). It runs detection models on its own Myriad X chip, so person and phone detection does not load the Pi's CPU. Camera code uses the `depthai` library and runs in a 64-bit Docker container on the Pi.

## Why a container

The Pi has a 64-bit kernel but a 32-bit (armhf) userland. `depthai` publishes no armhf wheels, so `pip install depthai` finds nothing on the Pi itself. A 64-bit (arm64) container runs natively on the 64-bit kernel and installs `depthai` from its normal wheels. The voice app and the eyes keep running on the host, unchanged.

The Pi's 32-bit Docker blocks 64-bit system calls under its default seccomp filter (containers die with exit code 159), so every arm64 container runs with `--security-opt seccomp=unconfined`. For the same reason `docker build` fails, and `make-image.sh` builds the image with `docker run` plus `docker commit`. The camera container is also `--privileged` with the USB bus mounted. Run only trusted code in it.

## Connect the camera

- Use a **USB data cable**. Several of the team's USB-C cables only charge: the camera then never appears in `lsusb`, not even as a failed device.
- Plug into the Pi directly. In the case, push the plug fully into the port.
- `lsusb` on the Pi should show `03e7:2485 Intel Movidius MyriadX`. On Windows it shows as **Movidius MyriadX** in Device Manager.
- In a blue USB 3 port with a USB 3 cable the camera reports `SUPER`. With the current cable it reports `HIGH` (USB 2), which is enough for detection at 30 fps.

## Set up on the Pi (done on lucy, 2026-12-05)

From this checkout:

```sh
ssh bird@100.101.144.87 'mkdir -p ~/oak'
scp vision/*.sh vision/*.py vision/80-movidius.rules bird@100.101.144.87:oak/
```

Then on the Pi:

```sh
sudo apt-get install -y docker.io && sudo usermod -aG docker bird
sudo install -m 644 ~/oak/80-movidius.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger
bash ~/oak/make-image.sh        # builds the arm64 image "oak": Python 3.12, depthai 2.34
```

## Run code with the camera

Put scripts in `~/oak` on the Pi; the container sees that folder as `/work`.

```sh
cd ~/oak
bash run.sh python3 test_camera.py   # camera check
bash run.sh bash                     # shell inside the container
```

| Script | What it does |
|---|---|
| `test_camera.py` | Lists the camera, its USB speed and sensors, and counts colour frames for 5 s |
| `snapshot.py [out.jpg]` | Saves one 1920×1080 colour photo, JPEG-encoded on the camera |
| `live_view.py` | Window with the live colour picture and a colour-coded depth map, plus the distance at the centre. Needs a screen and `opencv-python`; press q to quit |

On a Windows or Mac laptop the same scripts run without Docker: `pip install "depthai<3" numpy opencv-python`, then `python vision/live_view.py`.

`run.sh` passes the USB bus through, shares `/run/user/<uid>` so code can reach the eye daemon's socket ([eye events](../eyes/README.md#events)), and uses the host network.

## Measured on lucy

```
depthai 2.34.0.0
connected: OAK-D-LITE USB speed: HIGH
cameras: ['CAM_A', 'CAM_B', 'CAM_C']
received 148 colour frames in 5 s (29.6 fps)
```

## Next

A detection script that finds a person and a phone, sends `person` (with normalised `x`, `y`) and `phone` events to the eyes, and gives the neck the same person position. See the event list in [eyes/README.md](../eyes/README.md#events).
