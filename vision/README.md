# OAK-D Lite camera on the Pi

The robot's camera is a Luxonis **OAK-D-LITE-AF**: one autofocus colour camera (`CAM_A`) and two mono cameras for depth (`CAM_B`, `CAM_C`). Its Myriad X chip supports on-camera inference. Person and phone event rules are implemented in `logic.py` and consumed by `track.py`. The deployed camera adapter (`camera.py`) has not yet been added to this checkout. Camera code uses the `depthai` library and runs in a 64-bit Docker container on the Pi.

## Why a container

The Pi has a 64-bit kernel but a 32-bit (armhf) userland. `depthai` publishes no armhf wheels, so `pip install depthai` finds nothing on the Pi itself. A 64-bit (arm64) container runs natively on the 64-bit kernel and installs `depthai` from its normal wheels. The voice app and the eyes keep running on the host, unchanged.

The Pi's 32-bit Docker blocks 64-bit system calls under its default seccomp filter (containers die with exit code 159), so every arm64 container runs with `--security-opt seccomp=unconfined`. For the same reason `docker build` fails, and `make-image.sh` builds the image with `docker run` plus `docker commit`. The camera container is also `--privileged` with the USB bus mounted. Run only trusted code in it.

## Connect the camera

- Use a **USB data cable**. Several of the team's USB-C cables only charge: the camera then never appears in `lsusb`, not even as a failed device.
- Plug into the Pi directly. In the case, push the plug fully into the port.
- `lsusb` on the Pi should show `03e7:2485 Intel Movidius MyriadX`. On Windows it shows as **Movidius MyriadX** in Device Manager.
- In a blue USB 3 port with a USB 3 cable the camera reports `SUPER`. With the current cable it reports `HIGH` (USB 2 High Speed, nominal 480 Mbit/s).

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

## Tracking and reactions

`logic.py` selects a person, aims near their face, and confirms phones using confidence thresholds and short detection history. A phone must appear within an expanded person box under the default `hand` rule. The alternative `any` rule accepts phones anywhere.

The tracker sends a four-second sparkle event when the selected visitor moves a raised open hand sideways and back. Palm detection runs on the Pi in a background thread using the existing camera preview, with no second camera pipeline. A detected phone takes priority.

Replay the included recordings from the repository root without a camera.

```sh
python3 vision/replay.py vision/runs/phone_in_hand.jsonl --moods
```

For live tracking, `track.py` uses the deployed camera adapter’s `View` and `frames(view=...)` interfaces. Install the palm detector from [OpenCV Zoo](https://huggingface.co/opencv/palm_detection_mediapipe) on the Pi before starting the tracker. This adapter exists on the deployed Pi and still needs to be added to the repository. On that prepared Pi, from `~/oak`, install the model and run the tracker:

```sh
mkdir -p models wave-lib
curl -fL https://huggingface.co/opencv/palm_detection_mediapipe/resolve/main/palm_detection_mediapipe_2023feb.onnx -o models/palm_detection_mediapipe_2023feb.onnx
bash run.sh pip install --target /work/wave-lib --no-deps opencv-python-headless==4.12.0.88
bash run.sh python3 track.py --moods --view 8090 --reactions 8091
```

Port 8090 serves the camera image. Port 8091 serves reaction status. To view the camera on a Mac, forward a free local port in a separate terminal.

```sh
ssh -N -L 8768:127.0.0.1:8090 bird@100.101.144.87
```

Then open `http://localhost:8768/`. Keep the camera process and tunnel running.

The current tracker sends Unix socket events. The MQTT packet and coordinator described below are the proposed integration contract.

## Vision outputs for main.py

Everything runs on the Raspberry Pi 5: the camera service, `main.py`, the eyes and the servo control. No microcontroller is in the loop. The OAK sends data to the Pi over USB using DepthAI/XLink. The current software sends no vision packets to `main.py` yet. Capture-to-output latency in milliseconds is unmeasured for every output.

| Available on the Pi | Format and coordinates | Update rate |
|---|---|---|
| Colour preview | 640 × 400 BGR, unsigned 8-bit channels (0–255). Origin top left, +x right, +y down. Last pixel (639, 399). | Viewer requests 30 Hz. The separate 640 × 360 colour-only test measured 29.6 Hz. |
| Depth map | 640 × 400 unsigned 16-bit values in mm, aligned to the colour camera with the same pixel axes. Depth increases forward. Zero means unknown. The encoding allows up to 65535 mm. Practical range depends on the scene. | Stereo inputs request 30 Hz. Delivered rate unmeasured. |
| Centre depth | Integer mm from fixed pixel (320, 200), displayed in metres. It samples whatever occupies that pixel. | Once per received depth frame. |
| Snapshot | 1920 × 1080 JPEG, encoded on-camera. Same image axes. | One file per invocation after a 2.5 s settling period. |

The OAK computes stereo depth. The Pi renders the viewer and samples centre depth. Run `bash run.sh python3 live_view.py` from `~/oak` on the Pi with a display attached. The viewer reads colour and depth queues independently. A detector using depth needs to match its source image with the corresponding depth frame.

The colour sensor has 4208 × 3120 pixels and nominal 69° horizontal × 54° vertical field of view. Each mono sensor has 640 × 480 pixels and nominal 73° horizontal × 58° vertical field of view. The cropped viewer output has no measured field of view. Use calibrated intrinsics for that output when converting pixels to angles. [Luxonis sensor specifications](https://docs.luxonis.com/hardware/platform/sensors/ccms/)

### Proposed per-frame packet: camera service → main.py

The camera service (in the 64-bit container) sends one packet per processed frame to `main.py` (on the Pi host). The target fields require a detector, with tracking or pose estimation where indicated. Detector throughput, maximum target count and end-to-end latency still need bench measurements.

Each packet is one UTF-8 JSON object:

```json
{"frame":1842,"capture_us":61400321,"status":"ok","targets":[{"track_id":7,"class":"person","confidence":0.93,"x":0.25,"y":-0.10,"w":0.28,"h":0.62,"z_mm":1240}]}
```

| Value | Meaning and proposed representation |
|---|---|
| Presence, class, confidence | A healthy frame carries a `targets` array. Empty means no detections. Each detection has a class string such as `person` or `phone` and a confidence float from 0 to 1. |
| Position and box | Centre `x` and `y` are floats from −1 to +1, zero at image centre, positive right/down. Width `w` and height `h` are fractions of the full image dimensions from 0 to 1. |
| Target depth | `z_mm` is forward depth in integer mm, 1–65535 or JSON null. Take the median of valid pixels in an interior region of the matched detection. |
| Orientation | An optional line estimator could return a float in [0°, 180°), clockwise from image right. A target's 3D orientation requires a separate pose estimator. |
| Motion | An optional tracker could derive signed float velocities in pixels/s, +right and +down, with no fixed bound. Direction is clockwise from right in [0°, 360°), or null when stationary. |
| Multiple targets | One array entry per target. A tracker assigns a nonnegative integer `track_id` across matched frames. Reacquisition can get a new ID. |
| Timestamp and counter | Forward DepthAI frame metadata as nonnegative integers. `capture_us` is microseconds on the Pi's monotonic clock and `frame` is the source sequence number. Gaps can indicate skipped frames. |
| Loss and errors | A tracker can report a lost ID. An empty array on a healthy frame signals no current detections. `status` other than `ok` signals a camera fault. `main.py` needs a receive timeout: no packet for that long means the camera service is down. |

Both programs run on the same Pi. The proposed camera service will publish each packet to the MQTT topic `cam/tracks` on the broker on the Pi, and a heartbeat to `cam/status` at 1 Hz ([architecture](../docs/architecture.md)). `run.sh` uses the host network, so the container reaches the broker on `localhost`. Camera and `main.py` share one clock, so `capture_us` gives the real age of each packet.

### Camera and sensor inputs for head and hand motion

The planned demo uses continuous position updates for head tracking and discrete events for gestures. The table gives the intended movements. The servo assignments and sensor wiring still need confirmation. [Demo behaviour](../docs/eye-displays.md#demo-in-under-a-minute)

| Input or event | Head | Hands and arms |
|---|---|---|
| A person first appears | Turn toward the selected person. | Wave once. Confirm which hand on the assembled robot. |
| The same person moves | Follow their image centre in pan and tilt. | Finish the wave. Further position packets update tracking without restarting the greeting. |
| The person raises a phone | Shake the head. | Cross both arms together. The vision team must define how a raised phone is recognised. |
| A head pat is sensed | Nod. | The demo calls for a wiggle. Confirm which joints produce it. |

### Copyable prompt for the motion side of main.py

```text
You're responsible for the motion side of our owl robot. Everything runs on one Raspberry Pi 5: the camera service, main.py (the state logic), the eye displays and the servo control. No microcontroller is in the loop. The Pi drives Feetech STS3215 bus servos through a Waveshare serial bus servo driver board. Your task is to turn camera observations and physical sensor inputs into coordinated motion of the head, left hand and right hand.

The Luxonis OAK-D-LITE-AF connects to the Pi over USB. Camera code runs in a 64-bit Docker container on the Pi; main.py runs on the Pi host. The tracker rules exist in vision/logic.py. The deployed camera adapter must be committed, and the camera-service-to-main.py MQTT publisher and coordinator remain pending. The colour-only test measured 29.6 fps. Tracking rate and end-to-end latency are unknown.

The camera service sends main.py one UTF-8 JSON object per frame. It publishes to the MQTT topic cam/tracks on a broker on the Pi, plus a 1 Hz heartbeat on cam/status. main.py publishes robot/mood (on change, retained) and robot/target (10-30 Hz) for the servos and the eyes. Example:

{"frame":1842,"capture_us":61400321,"status":"ok","targets":[{"track_id":7,"class":"person","confidence":0.93,"x":0.25,"y":-0.10,"w":0.28,"h":0.62,"z_mm":1240}]}

x and y are normalised image coordinates. Centre is (0,0), right/down is positive, and each axis spans −1 to +1. Width and height are fractions of the image dimensions. z_mm is forward depth in millimetres and may be null. capture_us is monotonic time on the Pi, the same clock main.py reads. A healthy frame with no detections has an empty targets array.

Please return one integration contract for main.py covering:

1. How the Pi connects to the Waveshare servo driver: port, device name, baud rate, servo bus voltage and power supply. Keep servo power separate from the Pi's supply.
2. The smallest packet main.py needs. Mark each field required, optional or unused. Give one valid tracking packet and one valid no-target packet.
3. The update rate and maximum silence interval main.py can accept. Explain how it handles dropped frames, malformed packets, a restarted camera service and a silent camera.
4. An input-to-motion table with separate columns for the head, left hand and right hand (left/right from the robot's perspective). Cover greeting a newly seen person with a wave, following a moving person with head pan/tilt, shaking the head and crossing both arms when a phone is raised, and nodding and wiggling on a head pat. Identify which joints can perform each gesture and whether the planned lean-back is mechanically supported.
5. For each sensor used, its mounting location, signal, units, update rate and role. Trace how a pat reaches main.py. A BNO055 IMU is in the inventory. Verify its mounting and data path before assigning it a feedback role.
6. Person selection, and what happens to each joint on target loss, sensor failure or camera timeout. Which gesture takes priority when inputs overlap, how repeated frames avoid restarting a wave, and when head tracking resumes after a shake or nod.
7. The mapping from image x/y to head pan/tilt, and from each hand pose to servo commands. List joint names, servo IDs, neutral positions, direction signs, travel and speed limits, and any position feedback. Flag values that need bench calibration.
8. A short bench test. With motors disabled, replay a person entering and moving, repeated sightings, a raised phone, a pat during tracking, and loss of input. Show the expected commands for the head and each hand. Then describe how to verify each calibrated joint separately before testing combined motion.

Label each hardware or software detail as verified, proposed or still to be measured.
```
