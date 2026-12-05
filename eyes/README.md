# Owl eyes

Two animated eyes on the [ST7735R TFTs](../docs/eye-displays.md). They react on their own to idle time, people, phones, pats and conversation. Five long, curved lashes on each upper lid mirror across the beak and move with the lid. One daemon process drives both panels from one animation clock at 20 FPS. Other programs send it small events over a local socket and never wait for it.

| Situation | Eyes | Priority |
|---|---|---|
| Mood drive event (from the earlier [head daemon](../head/README.md)) | Angry, excited or focused, with the gaze in step with the head | 0 (overrides all) |
| Pat | Lower lids rise into happy crescents for 1.5 s, then a slow blink | 1 |
| Phone raised | Vivid red irises, with the inner upper-lid corners angled down toward the beak and a steady glare | 2 |
| Conversation | Listening: wide and centred. Thinking: squint and glance aside. Speaking: look back, showing the reply's mood (happy, curious, annoyed, sad or neutral) and holding it 2.5 s after the reply ends | 3 |
| Person present | Widen once in greeting, then squint from both upper and lower lids while following the person | 4 |
| Nobody | Blinks every 2.5–6.5 s with the gaze at center | 5 |

When a higher-priority situation ends, the eyes return to the next one that is still active. Every situation expires on its own: a phone after 1.5 s without a sighting, a person after 2 s, a voice state after its timeout. A crashed tracker or a closed browser therefore lets the eyes settle back to idle.

The camera tracker requests excitement for four seconds when a person comes within 0.15 m, or fills the frame while depth is unavailable. Raising arms and dancing have been removed as excitement triggers. A phone reaction takes priority over excitement. The earlier head daemon converts tracker moods to eye `drive` events. The MQTT eye adapter is pending integration.

Focused drive events use the same two-lid squint as ordinary person tracking. The gaze continues following the target while both lids narrow.

During active interactions, Lucy adds a brief random left or right glance after 1.8–4.2 s, then returns to her current gaze. About 78% of these glances go to the right as a person faces Lucy, and those glances reach farther. Idle and phone detection suppress these glances.

## Run on the Pi

```sh
ssh bird@100.101.144.87 'mkdir -p ~/owl-eyes/sequences'
scp eyes/*.py eyes/config.json bird@100.101.144.87:~/owl-eyes/
scp eyes/sequences/*.jsonl bird@100.101.144.87:~/owl-eyes/sequences/
ssh bird@100.101.144.87
cd ~/owl-eyes
systemd-run --user --unit owl-eyes --working-directory=$HOME/owl-eyes /usr/bin/python3 -u eyesd.py --stats
python3 replay.py sequences/demo.jsonl      # one-minute demo without sensors
systemctl --user stop owl-eyes              # closes the eyes and stops
```

`--stats` logs frame rate and timing every 10 s. View the log with `sudo journalctl _SYSTEMD_USER_UNIT=owl-eyes.service -o cat -f`. Only one daemon can run at a time. The eyes run independently of the voice app; either can run without the other.

SPI must be enabled once. `/boot/firmware/config.txt` already contains `dtparam=spi=on` and `dtoverlay=spi1-1cs` (backup: `config.txt.before-owl-eyes`). Check that `/dev/spidev0.0` and `/dev/spidev1.0` exist.

## Calibrate to the CAD openings

`config.json` holds per-eye values: `center` and `radius` of the visible opening in pixels, `rotation` (0/90/180/270), `offset`, `bgr` and `inner`, the display side that faces the beak. `calibrate.py` shows a crosshair, rings, colour bars and the configured opening as a red circle:

```sh
systemctl --user stop owl-eyes                       # free the displays first
python3 calibrate.py --eye left --cx 64 --cy 78 --r 55        # try values
python3 calibrate.py --eye left --cx 64 --cy 78 --r 55 --save # keep them
```

If the angry lids slope the wrong way once mounted, swap `inner` for both eyes.

## Preview without hardware

From the repository root on any machine with Pillow installed:

```sh
cd eyes
python3 eyesd.py --replay sequences/demo.jsonl --sim demo.gif --small --sheet demo.png
```

This produces an animated GIF and a contact sheet with one snapshot per second, showing the owl's right eye on the left as a viewer sees it. Colours, lid shapes and poses are design defaults: `render.py` holds the colours, `behavior.py` the poses and timings.

## Events

Producers call `client.send(event)`. It sends one JSON datagram to `$XDG_RUNTIME_DIR/owl-eyes.sock` (override with `OWL_EYES_SOCK`), returns `False` if no daemon is running, and never blocks or raises.

| Event | Meaning |
|---|---|
| `{"type": "person", "present": true, "x": 0.3, "y": 0.0}` | Tracked person; `x`, `y` in −1…1 (display left/up is −1). Send at least every 2 s; use the same normalised position the neck uses. `"present": false` clears immediately. |
| `{"type": "phone", "seen": true}` | Phone raised. Repeat while seen; it expires 1.5 s after the last one. |
| `{"type": "pat"}` | Touch on the head. |
| `{"type": "voice", "state": "listening" \| "thinking" \| "speaking" \| "idle", "delay_s": 0, "for_s": 20}` | Conversation state. `delay_s` starts it later, for example when queued audio becomes audible. `for_s` overrides the timeout (listening 62 s, thinking 120 s, speaking 20 s). |
| `{"type": "drive", "mood": "angry" \| "excited" \| "focused" \| "none", "gx": 0.2, "gy": 0.0, "blink": true}` | From `head/headd.py` only, at 20 Hz while a mood is active. Sets the expression and gaze in step with the head; `blink` gives one happy blink. Expires 0.5 s after the last one; `"none"` hands back at once. |
| `{"type": "mood", "mood": "happy" \| "curious" \| "annoyed" \| "sad" \| "neutral"}` | Mood of the reply being spoken. The voice app sends it; a new listening or thinking state clears it. |

Any event may carry `for_s` to change its expiry, up to 300 s. From the command line: `python3 client.py '{"type":"pat"}'`.

The voice app already sends conversation events. The phone page reports recording start, audible playback (including Cloudflare buffering) and the end of playback through `POST /eyes`. The Pi switches to thinking as soon as a turn arrives, so typed questions go straight to thinking. The reply's mood comes from Qwen: a llama.cpp grammar makes every reply start with a tag such as `[sad]`, which is stripped before speech. Clear words in the question take priority (for example "died" → sad, "thank you" → happy, insults → annoyed), and the model alone cannot make the owl annoyed. `sudo journalctl _SYSTEMD_USER_UNIT=owl-eyes.service -o cat -f` shows every expression change. `vision/track.py` sends person and phone events from a camera adapter or recorded frames. The deployed camera adapter still needs to be added to this checkout. Physical touch input remains pending. `sequences/demo.jsonl` and `replay.py` provide a sensor-free demonstration.

## Tests

`python3 -m unittest discover -s eyes -v` from the repository root (needs Pillow).

## Measured on the Pi 5

- 20.0 FPS on both panels.
- 4.3 % of one core while the demo replay runs and 2.4 % idle; frames that do not change are not re-rendered or re-sent.
- Typed voice turns with the eyes on versus off: median time to the first generated phrase was 1.84 s with the eyes on, against 1.75 s and 2.05 s in the eyes-off runs before and after, so no measurable cost.
