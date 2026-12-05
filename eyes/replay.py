"""Replay a recorded event sequence to the running eye daemon.

    python3 replay.py sequences/demo.jsonl [--speed 1] [--loop]

Each line is an event plus "t", seconds from the start. Lines may instead carry
"every" and "until" to repeat an event, e.g. a tracker reporting at 10 Hz.
"""
import argparse
import json
import time

from client import send


def load(path):
    """Expand a sequence file into a time-sorted list of (t, event)."""
    timeline = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            item = json.loads(line)
            t = float(item.pop("t"))
            every, until = item.pop("every", None), item.pop("until", None)
            sweep = item.pop("sweep", None)          # [from_x, to_x] for a moving person
            if every:
                n = int((float(until) - t) / float(every)) + 1
                for i in range(n):
                    event = dict(item)
                    if sweep:
                        event["x"] = sweep[0] + (sweep[1] - sweep[0]) * i / max(1, n - 1)
                    timeline.append((t + i * float(every), event))
            else:
                timeline.append((t, item))
    return sorted(timeline, key=lambda pair: pair[0])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sequence")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--loop", action="store_true")
    a = ap.parse_args()
    timeline = load(a.sequence)
    while True:
        start = time.monotonic()
        for t, event in timeline:
            delay = start + t / a.speed - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            if not send(event):
                print("eye daemon not running; event dropped:", event)
            else:
                print(f"{t:6.2f}", json.dumps(event))
        if not a.loop:
            break


if __name__ == "__main__":
    main()
