"""The live loop on the Pi: camera frames -> logic -> head and eye daemons.

    python3 track.py --moods                      # camera, send to owl-head and owl-eyes
    python3 track.py --dry-run                    # camera, print events instead
    python3 track.py --moods --verbose --view 8080   # also print sends and serve the live view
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


def camera(view_port=None):
    try:
        from camera import frames
    except ImportError as exc:
        raise SystemExit(f"track: no camera: {exc}. vision/camera.py must provide frames().")
    return frames(view_port=view_port)


def show(event, name, ok=None):
    mark = "" if ok is None else ("  sent" if ok else "  NOT SENT (daemon not running?)")
    print(f"{time.monotonic():10.2f}  {name:<9} {json.dumps(event)}{mark}", flush=True)


def sender(dry_run, verbose):
    if dry_run:
        return show
    sys.path.insert(0, os.environ.get("OWL_HEAD_DIR", os.path.join(HERE, "..", "head")))
    from link import send
    if not verbose:
        return send
    return lambda event, name: show(event, name, send(event, name))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--phone-rule", choices=("hand", "any"), default="hand")
    ap.add_argument("--moods", action="store_true", help="also switch the head's mood")
    ap.add_argument("--dry-run", action="store_true", help="print events instead of sending them")
    ap.add_argument("--verbose", action="store_true", help="print every event as it is sent")
    ap.add_argument("--view", type=int, metavar="PORT", help="also serve the camera's live view on PORT")
    ap.add_argument("--from", dest="source", metavar="JSONL", help="replay a recording instead of the camera")
    a = ap.parse_args()

    send = sender(a.dry_run, a.verbose)
    logic = Logic(phone_rule=a.phone_rule, moods=a.moods)
    frames = recording(a.source) if a.source else camera(a.view)
    print(f"track: phone rule {a.phone_rule}, moods {'on' if a.moods else 'off'}", file=sys.stderr, flush=True)
    ages = []
    try:
        for frame in frames:
            if a.verbose and not a.source:
                ages.append(time.monotonic() - frame["t"])        # same clock in the container
                if len(ages) == 30:
                    print(f"frames arrive {1000 * sum(ages) / len(ages):.0f} ms old on average "
                          f"(max {1000 * max(ages):.0f} ms)", flush=True)
                    ages = []
            was_seen = logic.phone_seen
            for event in logic.update(frame):
                for name in targets(event):
                    send(event, name)
            if a.verbose and logic.phone_seen and not was_seen:
                print(f"phone confirmed {1000 * logic.phone_latency:.0f} ms after first sighting", flush=True)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
