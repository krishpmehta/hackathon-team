# Earlier head controller

This implementation uses a separate socket protocol and servo mapping. For the assembled robot, use [servos/README.md](../servos/README.md), which defines wings on IDs 2/4 and the neck on ID 3. This controller must be reconciled with that mapping before hardware use. Its `drive` events document the current eye mood interface.

Lucy has three moods, shown through the neck and the eyes together. One daemon, `headd.py`, runs a single mood state machine ([moods.py](moods.py)) at 50 Hz. Every tick it produces a head target and an eye expression. The head target goes through speed and acceleration limits ([motion.py](motion.py)) to the two STS3215 servos. The eye expression goes to the [eye daemon](../eyes/README.md) as a `drive` event. Because both come from the same tick, the eyes stay in step with the head.

| Mood | Head | Eyes |
|---|---|---|
| **Angry** | Lowered into a glare (−6°). Short frustrated shakes (±7° at 2.6 Hz, 0.9 s bursts), with the head dipping during each burst. Pauses 0.6–1.4 s between bursts. Holds until the mood changes. | Narrowed, inner corners angled down toward the beak. No blinking. The gaze slightly counters the shake, so the glare stays on you. |
| **Excited** | Turns side to side (±14°), bobs quickly (±5° at 2.2 Hz) and adds a quick wiggle every 4–7 s. | Wide and happily curved. The gaze leads each turn. A happy blink every 1.8–3.5 s. |
| **Focused** | Follows the person: turns toward them horizontally and nods only for larger vertical offsets. Small offsets are ignored, so it doesn't jitter. If the person leaves the view, it holds the last spot for 2.5 s, then drifts back to neutral. | Upper lids lower and lower lids rise into an attentive squint. The gaze points at the person, ahead of the head. |
| Neutral | Rests at centre. | The eyes' own rules (idle, voice, pat, phone) take over again. |

Every mood fades its motion in over 0.5 s. The motion layer keeps position and velocity continuous, so switching moods at any moment never jerks. If `headd.py` stops, the eyes return to their own rules within 0.5 s.

## Try it without hardware

```sh
cd head
python3 headd.py --sim                 # terminal 1: simulated servos, angle bars
python3 moodctl.py angry               # terminal 2
python3 moodctl.py excited
python3 moodctl.py focused
python3 moodctl.py person --sweep 10   # fake a person moving, then leaving
python3 moodctl.py keys                # a / e / f / n + Enter
python3 moodctl.py demo                # each mood in turn
python3 -m unittest discover -s . -v   # 18 tests, standard library only
```

Run `../eyes/eyesd.py` as well (on the Pi) to see the eyes. Moods need neither the voice app nor the camera.

**Focused mode with a fake person.** With `camera.on_head: true`, a fake person position is read as an offset from wherever the head points. Unlike a real person, it doesn't move toward the image centre as the head turns, so a fixed off-centre fake person turns the head all the way to its limit. To test the hold and the return, use `--sweep`.

## Run on the Pi

```sh
scp head/*.py head/config.json bird@100.101.144.87:~/owl-head/
ssh bird@100.101.144.87
sudo apt-get install -y python3-serial && sudo usermod -aG dialout bird   # once
cd ~/owl-head
python3 servo.py read 1 2              # check both servos answer; note their positions
systemd-run --user --unit owl-head --working-directory=$HOME/owl-head /usr/bin/python3 -u headd.py
python3 moodctl.py keys
systemctl --user stop owl-head         # returns to neutral, then stops
```

Log: `sudo journalctl _SYSTEMD_USER_UNIT=owl-head.service -o cat -f`.

### Face tracking for focused mode

[track_face.py](track_face.py) is a stand-in tracker: OAK-D face detection that sends `person` events to the head and the eyes. Any producer of the same event can replace it, such as `vision/track.py`. It runs in the camera container:

```sh
cp ~/owl-head/track_face.py ~/oak/
bash ~/oak/run.sh pip install -q --target /work/pylib blobconverter      # once
cd ~/oak && bash run.sh python3 track_face.py --verbose
```

## Calibrate (config.json)

All of these must be checked on the assembled robot.

- `port`: the servo driver's serial device (`ls /dev/ttyACM* /dev/ttyUSB*`).
- `axes.*.id`: the servo IDs. `center`: the step count when the head looks straight ahead and level. Find it with `servo.py relax 1 2`, position the head by hand, then run `servo.py read 1 2`.
- `axes.*.invert`: flip an axis if positive angles turn it the wrong way. Pan + turns toward the camera image's right; tilt + looks up.
- `min_deg`/`max_deg`: mechanical range, with a margin. `max_speed_dps`/`max_accel_dps2`: hard caps for every move. They are also written to the servos' own speed and acceleration registers.
- `camera.on_head`: `true` if the camera turns with the head. `x_sign`/`y_sign`: flip these if focused mode turns away from you.
- Mood amplitudes and timings are constants at the top of `moods.py`.

## Events (owl-head.sock)

`$XDG_RUNTIME_DIR/owl-head.sock` (override with `OWL_HEAD_SOCK`), JSON datagrams, sent with `link.send`:

| Event | Meaning |
|---|---|
| `{"type": "robot_mood", "mood": "angry" \| "excited" \| "focused" \| "neutral"}` | Switch mood. It holds until the next switch. Unknown moods are ignored. |
| `{"type": "person", "present": true, "x": 0.3, "y": -0.1}` | Same as the eye event. `x`, `y` are −1…1 in the camera image. Send at 10–15 Hz while seen. |

The AI or voice app switches moods with `link.send({"type": "robot_mood", "mood": "excited"})`.
