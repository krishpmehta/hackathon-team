# OAK-D Lite camera on the Pi

The robot's camera is a Luxonis **OAK-D-LITE-AF**: one autofocus colour camera (`CAM_A`) and two mono cameras for depth (`CAM_B`, `CAM_C`). Its Myriad X chip supports on-camera inference. The person and phone detector is still planned. Camera code uses the `depthai` library and runs in a 64-bit Docker container on the Pi.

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

## Next

A detection script that finds a person and a phone, sends `person` (with normalised `x`, `y`) and `phone` events to the eyes, and sends the controller the inputs it needs to coordinate the head and both hands. See the event list in [eyes/README.md](../eyes/README.md#events).

## Vision outputs for the motor controller

The OAK sends data to the Pi over USB using DepthAI/XLink. The current software sends zero vision packets per second to the Nano ESP32. Capture-to-output latency in milliseconds is unmeasured for every output.

| Available on the Pi | Format and coordinates | Update rate |
|---|---|---|
| Colour preview | 640 × 400 BGR, unsigned 8-bit channels (0–255). Origin top left, +x right, +y down. Last pixel (639, 399). | Viewer requests 30 Hz. The separate 640 × 360 colour-only test measured 29.6 Hz. |
| Depth map | 640 × 400 unsigned 16-bit values in mm, aligned to the colour camera with the same pixel axes. Depth increases forward. Zero means unknown. The encoding allows up to 65535 mm. Practical range depends on the scene. | Stereo inputs request 30 Hz. Delivered rate unmeasured. |
| Centre depth | Integer mm from fixed pixel (320, 200), displayed in metres. It samples whatever occupies that pixel. | Once per received depth frame. |
| Snapshot | 1920 × 1080 JPEG, encoded on-camera. Same image axes. | One file per invocation after a 2.5 s settling period. |

The OAK computes stereo depth. The Pi renders the viewer and samples centre depth. Run `bash run.sh python3 live_view.py` from `~/oak` on the Pi with a display attached. The viewer reads colour and depth queues independently. A detector using depth needs to match its source image with the corresponding depth frame.

The colour sensor has 4208 × 3120 pixels and nominal 69° horizontal × 54° vertical field of view. Each mono sensor has 640 × 480 pixels and nominal 73° horizontal × 58° vertical field of view. The cropped viewer output has no measured field of view. Use calibrated intrinsics for that output when converting pixels to angles. [Luxonis sensor specifications](https://docs.luxonis.com/hardware/platform/sensors/ccms/)

### Proposed per-frame telemetry

These fields require a Pi transmitter and MCU receiver. The target fields also require a detector, with tracking or pose estimation where indicated. Detector throughput, maximum target count and end-to-end latency still need bench measurements.

| Value | Meaning and proposed representation |
|---|---|
| Presence, class, confidence | A healthy frame carries a `targets` array. Empty means no detections. Each detection has a class string such as `person` or `phone` and a confidence float from 0 to 1. |
| Position and box | Centre `x` and `y` are floats from −1 to +1, zero at image centre, positive right/down. Width `w` and height `h` are fractions of the full image dimensions from 0 to 1. |
| Target depth | `z_mm` is forward depth in integer mm, 1–65535 or JSON null. Take the median of valid pixels in an interior region of the matched detection. |
| Orientation | An optional line estimator could return a float in [0°, 180°), clockwise from image right. A target's 3D orientation requires a separate pose estimator. |
| Motion | An optional tracker could derive signed float velocities in pixels/s, +right and +down, with no fixed bound. Direction is clockwise from right in [0°, 360°), or null when stationary. |
| Multiple targets | One array entry per target. A tracker assigns a nonnegative integer `track_id` across matched frames. Reacquisition can get a new ID. |
| Timestamp and counter | Forward DepthAI frame metadata as nonnegative integers. `capture_us` is microseconds on the Pi's monotonic clock and `frame` is the source sequence number. Gaps can indicate skipped frames. |
| Loss and errors | A tracker can report a lost ID. An empty array on a healthy frame signals no current detections. A separate status can signal a camera fault while the Pi link is alive. The MCU needs a local receive timeout for a silent link. |

USB is configured only for OAK → Pi. The camera supports USB 2/3 up to 10 Gbit/s. The Pi → MCU UART settings below are proposed. I²C, SPI, CAN and Ethernet have no configured vision protocol or bus speed. [OAK-D Lite specifications](https://docs.luxonis.com/hardware/products/oak-d-lite)

### Camera and sensor inputs for head and hand motion

The planned demo uses continuous position updates for head tracking and discrete events for gestures. The table gives the intended movements. The servo assignments and sensor wiring still need confirmation. [Demo behaviour](../docs/eye-displays.md#demo-in-under-a-minute)

| Input or event | Head | Hands and arms |
|---|---|---|
| A person first appears | Turn toward the selected person. | Wave once. Confirm which hand on the assembled robot. |
| The same person moves | Follow their image centre in pan and tilt. | Finish the wave. Further position packets update tracking without restarting the greeting. |
| The person raises a phone | Shake the head. | Cross both arms together. The vision team must define how a raised phone is recognised. |
| A head pat is sensed | Nod. | The demo calls for a wiggle. Confirm which joints produce it. |

### Copyable prompt for the motor-controller system

```text
You’re responsible for the motor-controller side of our owl robot. We have an Arduino Nano ESP32, a Waveshare serial bus servo driver, and Feetech STS3215 servos. Your task is to turn camera observations and physical sensor inputs into coordinated motion of the head, left hand and right hand. Inspect your firmware and wiring notes. Specify what the Pi sends, what the MCU senses locally, and how the controller moves each joint.

The Luxonis OAK-D-LITE-AF connects to a Raspberry Pi 5 over USB. The Pi currently receives colour and depth. The person detector, tracker, and Pi-to-controller transmitter still need to be implemented. The colour-only test measured 29.6 fps. Tracking rate and end-to-end latency are unknown.

Our proposed Pi → controller link is 3.3 V UART, common ground, 115200 baud, 8N1. Each message is one UTF-8 JSON object followed by LF (0x0A). This is an example for discussion:

{"frame":1842,"capture_us":61400321,"status":"ok","targets":[{"track_id":7,"class":"person","confidence":0.93,"x":0.25,"y":-0.10,"w":0.28,"h":0.62,"z_mm":1240}]}

x and y are normalised image coordinates. Centre is (0,0), right/down is positive, and each axis spans −1 to +1. Width and height are fractions of the image dimensions. z_mm is forward depth in millimetres and may be null. capture_us is monotonic time on the Pi. A healthy frame with no detections has an empty targets array.

Please return one controller-side integration contract covering:

1. Which telemetry link and pins are available, accounting for the servo driver and debugging. Give board pin labels, signal directions, voltage, and serial settings.
2. The smallest packet the firmware needs. Mark each field required, optional, or unused. Give one valid tracking packet and one valid no-target packet, with framing and maximum packet length.
3. The update rate and maximum silence interval the controller can accept. Explain how it handles dropped frames, malformed packets, Pi restarts, and a silent link. The Pi and MCU have independent clocks.
4. Give an input-to-motion table with separate columns for the head, left hand and right hand (left/right from the robot’s perspective). Cover greeting a newly seen person with a wave, following a moving person with head pan/tilt, shaking the head and crossing both arms when a phone is raised, and nodding and wiggling on a head pat. Identify which joints can perform each gesture and whether the planned lean-back is mechanically supported.
5. For each sensor used, identify its mounting location, signal, units, update rate and role. Trace how a pat reaches the motion controller. A BNO055 IMU is in the inventory. Verify its mounting and data path before assigning it a feedback role.
6. Explain person selection and what happens to each joint on target loss, sensor failure or link timeout. Define which gesture takes priority when inputs overlap, how repeated frames avoid restarting a wave, and when head tracking resumes after a shake or nod.
7. Map image x/y to head pan/tilt and each hand pose to its servo commands. List joint names, servo IDs, neutral positions, direction signs, travel and speed limits, and any available position feedback. Flag values that need bench calibration.
8. Give a short bench test. With motors disabled, replay a person entering and moving, repeated sightings, a raised phone, a pat during tracking, and loss of input. Show the expected commands for the head and each hand. Then describe how to verify each calibrated joint separately before testing combined motion.

Label each hardware or firmware detail as verified, proposed, or still to be measured. Where the proposed packet or UART settings conflict with the controller, give the exact replacement the Pi developer should implement.
```
