# Architecture

This document describes the target MQTT integration. `main.py` and `display.py` are pending implementation. Current camera rules live in `vision/logic.py`; `vision/track.py` sends socket events to the eye and earlier head daemons. The deployed `vision/camera.py` adapter still needs to be committed. The servo controller already consumes MQTT.

The robot services run on the Raspberry Pi 5. The camera detects, `main.py` decides, and the outputs act. Each layer talks to the next only through named MQTT topics on one broker on the Pi.

```
                         PERCEPTION
  Camera service  (64-bit Docker container, vision/)
        │  cam/tracks   every frame, 10–30 Hz
        │  cam/status   heartbeat, 1 Hz
        ▼                 DECISION
  main.py  (state machine: idle · happy · focused · angry)
        │  robot/mood     on change, retained
        │  robot/target   10–30 Hz while tracking
        ├──────────────────────────────┐
        ▼                 OUTPUT       ▼
  Servos.py                         display.py
  entry gesture, idle loop, aim     eyes per mood, gaze
```

## Stack

- Python on the Pi 5. Camera code uses depthai 2.34 in a 64-bit container ([vision/README.md](../vision/README.md)).
- Mosquitto MQTT broker on the Pi. All programs connect to `localhost`.
- Hardware: [hardware.md](hardware.md).

## Parts

| Part | What it does | Folder | Owner |
|---|---|---|---|
| Camera service | Only program that opens the camera. Runs YOLO and the tracker on the camera, labels 0 (person) and 67 (phone). Keeps person and phone detections above the confidence threshold and publishes them with a heartbeat. | `vision/` | Tamanna |
| `main.py` | State machine. Turns tracks, pats and voice into one mood and one target. Falls back to a safe state when the heartbeat stops. | | |
| `Servos.py` | Plays an entry gesture when the mood changes, then the mood's idle loop. Aims the head at `robot/target`. | `servos/` | Ishan |
| `display.py` | Shows the eyes for the current mood and points the gaze at `robot/target`. | `eyes/` | |

## Topics

Agree on these first. They are the only interface between the parts.

| Topic | Publisher | Subscribers | Rate | Content |
|---|---|---|---|---|
| `cam/tracks` | Camera service | `main.py` | Every frame, 10–30 Hz | Per-frame packet: person and phone targets with id, class, confidence, position, depth ([format](../vision/README.md#proposed-per-frame-packet-camera-service--mainpy)) |
| `cam/status` | Camera service | `main.py` | 1 Hz | Heartbeat, fps, chip temperature |
| `robot/mood` | `main.py` | `Servos.py`, `display.py` | On change, retained | `idle`, `happy`, `focused` or `angry` |
| `robot/target` | `main.py` | `Servos.py`, `display.py` | 10–30 Hz while tracking | Position of the object the robot watches, or `null` |

`robot/mood` is a retained message, so a restarted `Servos.py` or `display.py` gets the current mood at once.

## Rules

- **Idle is the default.** With nobody in view, the robot is `idle`.
- **Hold times.** Each mood holds for a minimum time (about 2 s) so detection noise does not make it flicker. The transition table is still to be written.
- **Entry gesture, then loop.** A mood change triggers a one-shot gesture. While the mood lasts, the servos run its steady motion.
- **Failure path.** No `cam/status` heartbeat means `main.py` switches to a safe state and the servos go to a rest pose.

## Not yet matched by the code

| Item | Current code | Needed |
|---|---|---|
| Eyes | `eyes/eyesd.py` takes JSON datagrams on a Unix socket and runs its own rules (drive → pat → phone → conversation → person → idle) | `display.py` subscribes to `robot/mood` and `robot/target` and stops deciding on its own |
| Moods | The eyes use `happy`, `curious`, `annoyed`, `sad`, `neutral` from the voice app | One mood set, owned by `main.py` |
| Voice and pat | Send events straight to the eyes | Feed `main.py` instead |
| `main.py` | Does not exist | To be written |
| Transition table | Not written | Input → mood, with hold times |
| "Phone raised" | Tracker accepts phones inside an expanded person box, with confidence and persistence thresholds | Define a pose-based raised-phone rule if the demo requires that distinction |

## Data model

The per-frame packet on `cam/tracks` is defined in [vision/README.md](../vision/README.md#proposed-per-frame-packet-camera-service--mainpy).
