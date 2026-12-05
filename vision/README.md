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

`run.sh` passes the USB bus through, shares `/run/user/<uid>` so code can reach the eye daemon's socket ([eye events](../eyes/README.md#events)), and uses the host network.

## Measured on lucy

```
depthai 2.34.0.0
connected: OAK-D-LITE USB speed: HIGH
cameras: ['CAM_A', 'CAM_B', 'CAM_C']
received 148 colour frames in 5 s (29.6 fps)
```

## Detecting people and phones

[camera.py](camera.py) runs YOLOv8n (COCO) on the camera's own chip and keeps two classes: `person` and `phone` (COCO "cell phone"). Each detection gets a distance from the stereo cameras. Measured on lucy: 12.7 results per second with depth on, USB 2.

```sh
scp vision/camera.py bird@100.101.144.87:oak/
ssh bird@100.101.144.87
bash ~/oak/run.sh pip install -q --target /work/pylib blobconverter   # once
cd ~/oak && bash run.sh python3 camera.py                              # live view + printout
bash run.sh python3 camera.py --record runs/phone_in_hand.jsonl        # also save frames
```

Open **http://100.101.144.87:8080** on the Mac (Tailscale) for the live view: green boxes are people, red are phones, each with confidence and distance. Solid boxes are at least 50 % confident; dashed ones are weaker, shown so thresholds can be judged by eye. Options: `--no-depth`, `--model tiny` (YOLOv4-tiny, for comparison), `--confidence`, `--fps`, `--port 0` (no view). Only one program can use the camera at a time, so stop `head/track_face.py` first.

### Frame format (camera → logic)

`camera.frames()` yields one frame per model result, and `--record` writes the same frames as JSON lines. This is the contract between the camera (`camera.py`) and the logic (`logic.py`, `track.py`):

```json
{"t": 12.34, "objects": [
  {"label": "person", "conf": 0.87, "box": [0.31, 0.10, 0.62, 0.98], "dist_m": 1.42},
  {"label": "phone",  "conf": 0.55, "box": [0.45, 0.30, 0.52, 0.41], "dist_m": 0.90}]}
```

- `t`: seconds on a monotonic clock. `box`: `[xmin, ymin, xmax, ymax]`, normalised 0–1 in the image. `dist_m`: metres, or `null` without depth or a valid reading.
- Only `person` and `phone` appear, largest box first. Confidence starts at 0.3; the logic applies the real per-class thresholds.
- Frames with nothing in view are still sent, with `"objects": []`.

```python
from camera import frames
for frame in frames(view_port=8080):     # view_port=None for no live view
    ...
```

### Test cases

Record each one with `--record runs/<case>.jsonl` and commit the files in `vision/runs/` for the logic.

| # | Scenario | Pass if | Result |
|---|---|---|---|
| 1 | Nobody in view | no detections for 30 s | |
| 2 | One person at 1, 2, 3 m (tape measure) | person; distance within about 20 % | |
| 3 | Person sideways or turned away | still a person | |
| 4 | Phone held near the face | phone in most frames | |
| 5 | Phone held low, at chest height | phone detected | |
| 6 | Phone on a table, nobody holding it | phone detected (the logic decides if it counts) | |
| 7 | Two people | both boxes | |
| 8 | Dim or backlit room | note the drop | |

## Next

`logic.py` and `track.py` (branch `feat/vision-logic`) turn frames into `person`, `phone` and `robot_mood` events for the eyes and head. See the event lists in [eyes/README.md](../eyes/README.md#events) and [head/README.md](../head/README.md).
