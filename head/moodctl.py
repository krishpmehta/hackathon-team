"""Switch Lucy's mood by hand and fake a person for testing, without the AI or camera.

    python3 moodctl.py angry | excited | focused | neutral
    python3 moodctl.py keys                 # a/e/f/n + Enter to switch, q to quit
    python3 moodctl.py person --sweep 10    # fake a person moving left-right for 10 s, then vanish
    python3 moodctl.py person 0.5 -0.2 --for 3   # fake a person at a fixed spot
    python3 moodctl.py demo                 # each mood in turn; focused uses a fake person

Needs headd.py running (real servos, or --sim). The head daemon forwards the eye
part to the eye daemon, so run eyesd.py too to see the eyes.
"""
import argparse
import math
import time

from link import EYES, HEAD, send
from moods import MOODS

KEYS = {"a": "angry", "e": "excited", "f": "focused", "n": "neutral"}


def set_mood(mood):
    if send({"type": "robot_mood", "mood": mood}, HEAD):
        print("mood:", mood)
        return True
    print("head daemon not running (start: python3 headd.py, or --sim)")
    return False


def person(x, y):
    event = {"type": "person", "present": True, "x": round(x, 3), "y": round(y, 3)}
    send(event, HEAD)
    send(event, EYES)                       # the eyes use person events outside the moods too


def fake_person(seconds, fixed=None, hz=15, period=6.0):
    """A person sweeping across the view (or standing still), then leaving it."""
    start = time.monotonic()
    while (t := time.monotonic() - start) < seconds:
        x, y = fixed if fixed else (0.6 * math.sin(2 * math.pi * t / period), 0.25 * math.sin(2 * math.pi * t / (period * 1.7)))
        person(x, y)
        time.sleep(1 / hz)
    print("person left the view; the head should hold, then return to neutral")


def keys():
    print("a = angry, e = excited, f = focused, n = neutral, q = quit")
    while True:
        try:
            choice = input("> ").strip().lower()
        except EOFError:
            return
        if choice == "q":
            return
        if choice in KEYS:
            set_mood(KEYS[choice])
        elif choice in MOODS:
            set_mood(choice)


def demo(each):
    for mood in ("angry", "excited", "focused"):
        if not set_mood(mood):
            return
        if mood == "focused":
            fake_person(each)
            time.sleep(4)                           # watch the hold and the return
        else:
            time.sleep(each)
    set_mood("neutral")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=MOODS + ("keys", "person", "demo"))
    ap.add_argument("xy", type=float, nargs="*", help="for person: x y in -1..1")
    ap.add_argument("--sweep", type=float, metavar="S", help="for person: sweep for S seconds")
    ap.add_argument("--for", dest="seconds", type=float, default=3.0, help="for person at x y: seconds")
    ap.add_argument("--each", type=float, default=8.0, help="for demo: seconds per mood")
    a = ap.parse_args()
    if a.command in MOODS:
        set_mood(a.command)
    elif a.command == "keys":
        keys()
    elif a.command == "demo":
        demo(a.each)
    elif a.sweep:
        fake_person(a.sweep)
    elif len(a.xy) == 2:
        fake_person(a.seconds, fixed=tuple(a.xy))
    else:
        ap.error("person needs --sweep S or x y")


if __name__ == "__main__":
    main()
