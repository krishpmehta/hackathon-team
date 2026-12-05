# Servos

`Servos.py` moves the owl's wings and neck for the mood that `main.py` publishes. See [docs/architecture.md](../docs/architecture.md).

## Hardware

Feetech STS3215 bus servos on a Waveshare Bus Servo Adapter (A), jumper on B, 7.4 V servo supply, 1 000 000 baud.

| ID | Joint | Range | Notes |
|---|---|---|---|
| 2 | Left wing | 5° (rest) to 26° | |
| 4 | Right wing | 5° to 26°, mirrored | `RIGHT_WING_DIR = -1` |
| 3 | Neck turn | ±45° | C044 (1:191, fast). Flip `NECK_DIR` if following goes the wrong way |

0° is servo position 2048. 1° is about 11.4 steps.

## Moods

| Mood | Entry gesture | While it lasts |
|---|---|---|
| `angry` | Two small twitches, one big flap that speeds up (5° → 26°), a shudder at the top, then a slam down to 5° | Still |
| `happy` | Three flaps, full range | Still |
| `focused` | 6 small slow flaps (5° to 12°), then wings rest | Neck follows `robot/target` within ±20° |
| `idle` | Wings to rest | Slow look-around (±30°) |

A new mood interrupts the current gesture. On exit the wings go to 5°, the neck to centre, and torque turns off.

## Follow the face (`--face`)

With `--face`, the servos take their mood from the eyes instead of MQTT, so wings and neck always match the face. `eyes/eyesd.py` sends what it shows every 0.1 s and on every change: `{"type": "face", "mode": "tracking", "x": 0.3}` to `$XDG_RUNTIME_DIR/owl-servos.sock` (override with `OWL_SERVOS_SOCK`). `x` is the person's position, or `null` when nobody is tracked. The eyes' expressions do not change.

| Face shows (eyes mode) | Servo mood |
|---|---|
| `idle` | `idle` |
| `happy` (pat), `speaking happy`, `after happy`, `drive excited` | `happy` |
| `angry` (phone), `speaking annoyed`, `after annoyed`, `drive angry` | `angry` |
| `greet`, `tracking`, `listening`, `thinking`, `speaking`, `speaking`/`after` `curious`, `sad` or `neutral`, `drive focused` | `focused` |

An unknown mode maps to `idle`. If the eyes go quiet for 2 s, the servos return to `idle`. `face_mood()` in `Servos.py` holds the mapping.

On the Pi it runs as the user service [owl-servos.service](owl-servos.service), from `~/owl-servos` with a venv that has `feetech-servo-sdk`:

```sh
mkdir -p ~/owl-servos && cd ~/owl-servos
python3 -m venv --system-site-packages venv && venv/bin/pip install feetech-servo-sdk
cp owl-servos.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now owl-servos
```

Log: `sudo journalctl _SYSTEMD_USER_UNIT=owl-servos.service -o cat -f`. Stopping the service rests the servos and turns torque off. Tests: `python3 -m unittest discover -s servos -v` from the repository root.

Neck sign, measured on the robot 2026-12-05: −20° turns the neck left. Check that focused following turns toward the person; flip `NECK_DIR` if it turns away.

## Topics

- `robot/mood`: `idle`, `happy`, `focused` or `angry`
- `robot/target`: `{"x": 0.25}` (−1 left … +1 right, 0 = image centre) or `null`. Proposed format, to be agreed with `main.py` and the eyes.

## Run

Needs `pip install feetech-servo-sdk` (and `paho-mqtt` for normal mode). PyPI's feetech-servo-sdk 1.0.0 has no `sms_sts` class, so the code writes the STS registers directly.

```
python Servos.py --test                 # laptop: type moods by hand, no MQTT
python Servos.py --demo                 # plays every mood once
python Servos.py --port /dev/ttyACM0    # Pi: listens to MQTT on localhost
```

Test over MQTT: `mosquitto_pub -t robot/mood -m angry -r` and `mosquitto_pub -t robot/target -m '{"x":0.4}'`.
