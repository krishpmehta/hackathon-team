"""The live loop on the Pi: camera frames -> logic -> head and eye daemons.

    python3 track.py --moods                      # camera, send to owl-head and owl-eyes
    python3 track.py --dry-run                    # camera, print events instead
    python3 track.py --from runs/x.jsonl --moods  # recording at its own pace, real sends

Frames come from vision/camera.py, which must provide frames(): an iterator of dicts
in the recording format (see logic.py). Events are sent with send() from head/link.py;
set OWL_HEAD_DIR if head/ is not next to vision/.
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from logic import Logic, targets  # noqa: E402


def recording(path):
    from replay import read_frames
    start = None
    for frame in read_frames(path):
        if start is None:
            start = time.monotonic() - frame["t"]
        time.sleep(max(0.0, start + frame["t"] - time.monotonic()))
        yield frame


def camera():
    try:
        from camera import frames
    except ImportError as exc:
        raise SystemExit(f"track: no camera: {exc}. vision/camera.py must provide frames().")
    return frames()


def sender(dry_run):
    if dry_run:
        return lambda event, name: print(f"{time.monotonic():10.2f}  {name:<9} {json.dumps(event)}", flush=True)
    sys.path.insert(0, os.environ.get("OWL_HEAD_DIR", os.path.join(HERE, "..", "head")))
    from link import send
    return send


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--phone-rule", choices=("hand", "any"), default="hand")
    ap.add_argument("--moods", action="store_true", help="also switch the head's mood")
    ap.add_argument("--dry-run", action="store_true", help="print events instead of sending them")
    ap.add_argument("--from", dest="source", metavar="JSONL", help="replay a recording instead of the camera")
    a = ap.parse_args()

    send = sender(a.dry_run)
    logic = Logic(phone_rule=a.phone_rule, moods=a.moods)
    frames = recording(a.source) if a.source else camera()
    print(f"track: phone rule {a.phone_rule}, moods {'on' if a.moods else 'off'}", file=sys.stderr, flush=True)
    try:
        for frame in frames:
            for event in logic.update(frame):
                for name in targets(event):
                    send(event, name)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
