# Lucy the Owl

Lucy is a Raspberry Pi 5 owl robot with animated amber eyes, an OAK-D Lite camera, spoken conversation, and servo-driven wings and neck. The eyes follow people, squint at phones, and respond to conversation with listening, thinking, and speaking expressions. Five curved eyelashes on each eye give Lucy her current look.

## Hackathon submission

| | |
|---|---|
| **Team name** | Lucy |
| **Track** | Personal Companion |
| **Team members** | Tamanna Choudhry, Krish Mehta, Ishan Diwani, Mayas Jain |
| **Demo video** | [Watch on YouTube](https://youtu.be/B_fTiL7LZuc) (unlisted, 1:23) |

The demo shows the human POV, human tracking, and Lucy's reactions (Watching, Angry when a phone is seen, Excited when someone is within 0.60 m).

## What works

- Both ST7735R eye displays share a 20 FPS animation clock.
- Person and phone events drive gaze and expressions. Camera excitement is triggered by coming very close, with a four-second hold. Arm raising and dancing have been removed as triggers.
- A phone browser accepts typed questions and microphone recordings. Whisper and Qwen run on the Pi, and ElevenLabs generates spoken replies.
- The servo controller implements wing gestures and neck tracking through MQTT.

The repository includes components at different stages of integration. The deployed camera adapter, `vision/camera.py`, is still missing from this checkout. The proposed MQTT coordinator `main.py` and eye adapter `display.py` also need implementation. See the [architecture and integration status](docs/architecture.md).

## Preview the eyes on your computer

Run these commands from the repository root with Python 3 and venv support installed.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install Pillow
cd eyes
python3 eyesd.py --replay sequences/demo.jsonl --sim demo.gif --sheet demo.png
```

Open `eyes/demo.gif` to see the animated sequence, or `eyes/demo.png` for snapshots. Hardware preview files are generated locally.

## Run on the robot

Each component has its own setup and entry point.

| Component | Guide | Entry point |
|---|---|---|
| Eye displays | [Eyes](eyes/README.md) | `eyes/eyesd.py` |
| Camera and tracking | [Vision](vision/README.md) | `vision/track.py`, requires the camera adapter |
| Phone conversation | [Voice](voice/README.md) | `voice/start-pi.sh` |
| Wings and neck | [Servos](servos/README.md) | `servos/Servos.py` |
| Earlier head controller | [Head](head/README.md) | Reference implementation with separate calibration |

Use the servo IDs and configuration in the servo guide for the assembled robot. The earlier head controller uses a different servo mapping.

## Tests

With Pillow installed, run each Python suite separately from the repository root. Eye, head, and voice tests use local sockets.

```sh
python3 -m unittest discover -s eyes -v
python3 -m unittest discover -s head -v
python3 -m unittest discover -s vision -p test_logic.py -v
python3 -m unittest discover -s voice -v
node --test voice/test_capture.cjs voice/test_retry.cjs
```

The camera hardware checks require an attached OAK device and the environment described in the vision guide.

## Project notes

Start with the [documentation map](docs/map.md). The [hardware inventory](docs/hardware.md), [task list](docs/tasks.md), and [decision log](docs/decisions.md) record setup, remaining work, and integration choices. Contributor instructions are in [AGENTS.md](AGENTS.md).
