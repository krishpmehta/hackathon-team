# Owl eyes

One daemon drives Lucy’s two animated [eye displays](../docs/eye-displays.md) at 20 FPS. Five curved lashes on each upper lid move with the lid.

| Reaction | What Lucy does |
|---|---|
| Watching | Follows the tracked visitor with a 250 ms gaze smoothing time constant, and blinks. The pupils keep pointing toward the visitor during sparkle and glare reactions. When idle, Lucy glances left or right after pauses of 4–7 seconds. |
| Phone glare | When the camera detects someone holding a phone, her irises turn red and she squints. This takes priority. |
| Close-up sparkle | At 80 cm or closer, her eyes widen and sparkle for four seconds. Step back to 95 cm to trigger it again. |

The trigger requires a valid depth reading. The Pi uses `"simple": true` in the eye config.

## Run on the Pi

```sh
ssh bird@100.101.144.87 'mkdir -p ~/owl-eyes'
scp eyes/*.py eyes/config.json bird@100.101.144.87:~/owl-eyes/
ssh bird@100.101.144.87
cd ~/owl-eyes
systemd-run --user --unit owl-eyes --working-directory=$HOME/owl-eyes /usr/bin/python3 -u eyesd.py --stats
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

## Live preview

Lucy’s View shows the rendered eye frames below the reaction heading. The preview updates about five times a second and uses the same left and right eye images as the physical displays.

## Events

The camera tracker sends events over the local eye socket. `client.send(event)` returns `False` if the eye daemon is unavailable.

| Event | Meaning |
|---|---|
| `{"type": "person", "present": true, "x": 0.3, "y": 0.0}` | Follow the person. Coordinates range from −1 to 1. Tracking expires after two seconds without an update. |
| `{"type": "phone", "seen": true}` | Show the red glare. It expires 1.5 seconds after the last update. |
| `{"type": "close", "for_s": 4}` | Widen the eyes and sparkle for four seconds. |

To test the sparkle, run `python3 client.py '{"type":"close","for_s":4}'` in the eye directory on the Pi. The service logs expression changes with `--stats`.

## Tests

`python3 -m unittest discover -s eyes -v` from the repository root (needs Pillow).

## Measured on the Pi 5

- 20.0 FPS on both panels.
- 4.3 % of one core while the demo replay runs and 2.4 % idle; frames that do not change are not re-rendered or re-sent.
- Typed voice turns with the eyes on versus off: median time to the first generated phrase was 1.84 s with the eyes on, against 1.75 s and 2.05 s in the eyes-off runs before and after, so no measurable cost.
