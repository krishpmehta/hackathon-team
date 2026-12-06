# Servos

`Servos.py` moves the owl's wings and neck for the mood that `main.py` publishes. See [docs/architecture.md](../docs/architecture.md).

## Hardware

Feetech STS3215 bus servos on a Waveshare Bus Servo Adapter (A), jumper on B, 7.4 V servo supply, 1 000 000 baud.

| ID | Joint | Range | Notes |
|---|---|---|---|
| 2 | Left wing | −10° (rest) to 24° | |
| 4 | Right wing | −10° to 24°, mirrored | `RIGHT_WING_DIR = -1` |
| 3 | Neck turn | ±45° | C044 (1:191, fast). Flip `NECK_DIR` if following goes the wrong way |

0° is servo position 2048. 1° is about 11.4 steps.

## Moods and motion

Every move is streamed to the servos at 100 Hz along a curve, so speed and acceleration change smoothly instead of following the servo's own constant-acceleration ramp:

| Curve | Shape | Used for |
|---|---|---|
| `smooth` | Quintic minimum jerk, 10t³ − 15t⁴ + 6t⁵ | Most moves: fast, with soft starts and stops |
| `snap_in` | Quartic, t⁴: speeds up all the way | The angry flap and slam |
| `snap_out` | Cubic, 1 − (1 − t)³: leaves fast, brakes in | Twitches, flicks |
| `overshoot` | Cubic "back": passes the target by about 5 %, then settles | Head returning to centre after happy |
| Wing ease | Cosine easing with zero speed at both ends | Quicker wing-only flaps in normal gestures |
| Quintic path | Fifth-degree polynomial from the current position, speed and acceleration | The neck: following a person, gesture head turns, easing back to centre |
| Shudder | Decaying sine | Trembling wings at the top of the angry flap |

`TEMPO` (0.5) halves every duration and pause: the owl moves twice as fast as the base timings in the code. `sad` keeps `SAD_TEMPO` (1.0), because slowness is what reads as sad. `WING_SPEED` (1.5) makes every wing move another 50 % faster; `sad` keeps 1.0. A move that would exceed `WING_VMAX` (450°/s) or `NECK_VMAX` (300°/s) is stretched in time. 450°/s is 1.5 × the ~300°/s the servos manage at 7.4 V, so full-range flaps ask for more than the servos may deliver: if a flap falls short of the top, lower `WING_VMAX` again. Wing gestures use the full range, 5° to 26°.

There are four states:

| State | When | Entry gesture | While it lasts |
|---|---|---|---|
| `happy` | Happy or excited | Six quickening full flaps that turn over at the top, the head swaying wide from side to side; a flutter of quick beats near the top; a bouncy landing | Every 0.9–1.6 s a wide head sway or (more often) a double flap; after 2–4 s the whole display plays again |
| `angry` | Angry | Three sharp bristles, a hard heave with the wings high, then two full beats that slam down and rebound; the head stays steady (small, slow turns) so the camera keeps seeing the person | Every 1–2 s a huff or (40 % of the time) a full beat; after 2–4 s the whole outburst plays again |
| `sad` | Nobody there | A long, heavy sigh through the full range (−10° → 24° → −10° over about 4 s) | At its own slow pace: the head turns from side to side (20–40°, about 3 s per turn), as if looking for someone, with the odd full sigh |
| `idle` | Watching | One full-speed flap from −10° to 24° and back to the calibrated lower endpoint | The head follows on smooth fifth-degree (quintic) paths: each camera reading re-plans the turn from the head's current position, speed and acceleration to where the person will be, arriving at the person's own angular speed, so turns join without jolts. Turn time grows with the square root of the gap (1500°/s² budget, at least 0.3 s, at most the neck's 300°/s). Readings inside the central 4 % of the image keep the plan. The camera delay is measured live: of ten candidates (0.06–0.33 s), the one that keeps the person's bearing in the room steadiest while the head turns is used (logged as `camera delay now …`; about 0.21 s on the robot). With no new reading for 0.4 s the head eases to a stop; after two seconds without a target it glides to centre at 30°/s. The two wings repeat the same flap when a visitor reappears or after a short pause. |

`robot/mood` and `set_mood()` also accept `excited` (→ `happy`) and `focused`, `neutral` or `null` (→ `idle`).

A new mood interrupts the current gesture at once, from wherever the wings and neck are. Wings and gesture head turns move in quintic strokes too: each starts from the current position, speed and acceleration and ends already accelerating back the way it came (`WING_BOUNCE`, `NECK_BOUNCE`; sharper when angry, heavier when sad), so strokes turn over into each other like a wingbeat; a stroke nothing follows eases out with a small rebound. A stroke too short for the servo is stretched until its peak speed fits. While someone is in view, no gesture turns the head more than 8° off them (`GESTURE_IN_VIEW_DEG`). The neck follows whoever the camera has in focus in every mood: a gesture's head turns are their own quintic path, added on top of the follow path, and an interrupted turn flows into the next one. On exit the wings go to −10°, the neck to centre, and torque turns off.

## Reactions

What the owl does in each situation the eyes can show. The eyes decide the situation (see [eyes/README.md](../eyes/README.md)); the servos follow.

| State | Eyes | Movement |
|---|---|---|
| Nobody (eyes `idle`) | Calm blinks and small glances | `idle`: the neck eases to centre |
| Pat (`happy`, 1.5 s) | Lower lids rise into happy crescents, then a slow blink | `happy`: quickening flaps, head wiggle, bouncy landing |
| Speaking or just spoke, happy reply | Happily curved lower lids | `happy` |
| Close visitor or `drive excited` | Wide, happily curved, sparkling, pulsing pupils | `idle`: neck continues tracking |
| Phone raised (`angry`) | Inner upper-lid corners drop toward the beak, direct stare, no blinking | `idle`: neck continues tracking |
| Speaking or just spoke, annoyed reply | Narrowed, inner corners angled down | `angry` |
| Mood `drive angry` (head daemon) | Narrowed, inner corners down toward the beak, no blinking | `angry` |
| Someone arrives (`greet`, 1 s) | Widen once in greeting | `idle`: hello flap; the neck turns to them |
| Following a person (`tracking`) | Squint from both lids, gaze following the person | `idle`: neck follows on the spring |
| Listening | Wide and centred | `idle` |
| Thinking | Squint and glance aside | `idle` |
| Speaking, neutral reply | Look back at the person | `idle` |
| Speaking or just spoke, curious reply | Wide, looking slightly up, large pupils | `idle` |
| Speaking or just spoke, sad reply | Heavy lids, outer corners down, looking down | `idle` (`sad` means nobody is there) |
| Mood `drive focused` (head daemon) | The tracking squint, gaze on the person | `idle` |

"Just spoke" lasts 2.5 s after the reply ends. If the eyes go quiet for 2 s, the servos fall back to `idle`.

## Follow the face (`--face`)

With `--face`, the servos take their mood from the eyes instead of MQTT, with continuous tracking during proximity and phone reactions. `eyes/eyesd.py` sends what it shows every 0.1 s and on every change: `{"type": "face", "mode": "tracking", "x": 0.3}` to `$XDG_RUNTIME_DIR/owl-servos.sock` (override with `OWL_SERVOS_SOCK`). `x` is the person's position, or `null` when nobody is tracked. The eyes' expressions do not change.

The [Reactions](#reactions) table shows the mapping. An unknown mode maps to `idle`. `face_mood()` in `Servos.py` holds the mapping.

On the Pi it runs as the user service [owl-servos.service](owl-servos.service), from `~/owl-servos` with a venv that has `feetech-servo-sdk`. It opens the board by its serial number under `/dev/serial/by-id/`, because the board can come back as `/dev/ttyACM1` after a reset:

```sh
mkdir -p ~/owl-servos && cd ~/owl-servos
python3 -m venv --system-site-packages venv && venv/bin/pip install feetech-servo-sdk
cp owl-servos.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now owl-servos
```

Log: `sudo journalctl _SYSTEMD_USER_UNIT=owl-servos.service -o cat -f`. Stopping the service rests the servos and turns torque off. Tests: `python3 -m unittest discover -s servos -v` from the repository root.

Neck sign, measured on the robot 2026-12-05: −20° turns the neck left. Check that `idle` following turns toward the person; flip `NECK_DIR` if it turns away.

## Topics

- `robot/mood`: `happy`, `angry`, `sad` or `idle`
- `robot/target`: `{"x": 0.25}` (−1 left … +1 right, 0 = image centre) or `null`. Proposed format, to be agreed with `main.py` and the eyes.

## Run

Needs `pip install feetech-servo-sdk` (and `paho-mqtt` for normal mode). PyPI's feetech-servo-sdk 1.0.0 has no `sms_sts` class, so the code writes the STS registers directly.

```
python Servos.py --test                 # laptop: type moods by hand, no MQTT
python Servos.py --demo                 # plays every mood once
python Servos.py --port /dev/ttyACM0    # Pi: listens to MQTT on localhost
```

Test over MQTT: `mosquitto_pub -t robot/mood -m angry -r` and `mosquitto_pub -t robot/target -m '{"x":0.4}'`.

## Zero position

Set by hand before every test session. Every angle in the code counts from this pose.

1. `systemctl --user stop owl-servos` (servos rest, then go limp)
2. Put the owl in its zero pose by hand: wings at 0° (10° above their rest), head straight ahead.
3. `cd ~/owl-servos && venv/bin/python Servos.py --set-zero --port /dev/serial/by-id/usb-1a86_USB_Single_Serial_5C94081845-if00`
4. `systemctl --user start owl-servos`

The zero is saved to `~/.config/owl-servos/zero.json` and stays until the next `--set-zero`. With no file, the servo midpoint (2048) is zero. `--set-zero` refuses a pose that leaves a servo no room for its range (wings 5–26°, neck ±45°) and saves nothing if a servo does not answer.
