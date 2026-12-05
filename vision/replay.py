"""Print the events a recording produces, without a camera or a Pi.

    python3 replay.py runs/phone_in_hand.jsonl
    python3 replay.py runs/phone_on_table.jsonl --phone-rule any --moods
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from logic import Logic, targets  # noqa: E402


def read_frames(path):
    with (sys.stdin if path == "-" else open(path, encoding="utf-8")) as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                print(f"{path}:{n}: skipped bad line: {exc}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("recording", help=".jsonl file, or - for stdin")
    ap.add_argument("--phone-rule", choices=("hand", "any"), default="hand")
    ap.add_argument("--moods", action="store_true", help="also produce robot_mood events")
    a = ap.parse_args()

    logic = Logic(phone_rule=a.phone_rule, moods=a.moods)
    count = 0
    delays = []
    for frame in read_frames(a.recording):
        was_seen = logic.phone_seen
        for event in logic.update(frame):
            print(f"{frame['t']:8.2f}  {','.join(targets(event)):<17} {json.dumps(event)}")
            count += 1
        if logic.phone_seen and not was_seen:
            delays.append(logic.phone_latency)
    print(f"{count} events", file=sys.stderr)
    if delays:
        print("phone confirmed " + ", ".join(f"{d * 1000:.0f} ms" for d in delays) + " after first sighting",
              file=sys.stderr)


if __name__ == "__main__":
    main()
