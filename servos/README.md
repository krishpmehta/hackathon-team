# Servos

`Servos.py` moves the owl's wings and neck for the mood that `main.py` publishes. See [docs/architecture.md](../docs/architecture.md).

## Hardware

Feetech STS3215 bus servos on a Waveshare Bus Servo Adapter (A), jumper on B, 7.4 V servo supply, 1 000 000 baud.

| ID | Joint | Range | Notes |
|---|---|---|---|
| 2 | Left wing | 5Â° (rest) to 26Â° | |
| 4 | Right wing | 5Â° to 26Â°, mirrored | `RIGHT_WING_DIR = -1` |
| 3 | Neck turn | Â±45Â° | C044 (1:191, fast). Flip `NECK_DIR` if following goes the wrong way |

0Â° is servo position 2048. 1Â° is about 11.4 steps.

## Moods

| Mood | Entry gesture | While it lasts |
|---|---|---|
| `angry` | One big, fast flap (5Â° â†’ 26Â° â†’ 5Â°) | Still |
| `happy` | Three flaps, full range | Small neck wiggle (Â±6Â°) |
| `focused` | none | Small slow flaps (5Â° to 12Â°), neck follows `robot/target` within Â±20Â° |
| `idle` | Wings to rest | Slow look-around (Â±30Â°) |

A new mood interrupts the current gesture. On exit the wings go to 5Â°, the neck to centre, and torque turns off.

## Topics

- `robot/mood`: `idle`, `happy`, `focused` or `angry`
- `robot/target`: `{"x": 0.25}` (âˆ’1 left â€¦ +1 right, 0 = image centre) or `null`. Proposed format, to be agreed with `main.py` and the eyes.

## Run

Needs `pip install feetech-servo-sdk` (and `paho-mqtt` for normal mode). PyPI's feetech-servo-sdk 1.0.0 has no `sms_sts` class, so the code writes the STS registers directly.

```
python Servos.py --test                 # laptop: type moods by hand, no MQTT
python Servos.py --demo                 # plays every mood once
python Servos.py --port /dev/ttyACM0    # Pi: listens to MQTT on localhost
```

Test over MQTT: `mosquitto_pub -t robot/mood -m angry -r` and `mosquitto_pub -t robot/target -m '{"x":0.4}'`.
