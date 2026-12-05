"""Head daemon: runs Lucy's mood state machine, moves the neck, drives the eyes.

    python3 headd.py                       # real servos (config.json: port, ids, limits)
    python3 headd.py --sim                 # no servos: prints the head angles as bars
    python3 headd.py --sim --mood excited  # start in a mood

It is the only program that talks to the servo bus, so moods can never send
conflicting moves. Events arrive as JSON datagrams on $XDG_RUNTIME_DIR/owl-head.sock
(see link.py and moodctl.py):

    {"type": "robot_mood", "mood": "angry" | "excited" | "focused" | "neutral"}
    {"type": "person", "present": true, "x": 0.3, "y": -0.1}   # same as the eye event

The loop never waits: events are drained without blocking, servo moves are
broadcast without replies, and every tick may change the mood.
"""
import argparse
import json
import os
import signal
import sys
import time

from link import EYES, HEAD, drain, open_socket, send, socket_path
from moods import MOODS, MoodEngine
from motion import Head
import servo

HERE = os.path.dirname(os.path.abspath(__file__))


def load_config(path=None):
    with open(path or os.path.join(HERE, "config.json")) as f:
        return json.load(f)


class Lucy:
    """One tick of mood -> limited head motion -> servo goals + eye event. Hardware-free."""

    def __init__(self, cfg, bus, now, eyes=None, start=None):
        self.cfg, self.bus = cfg, bus
        self.head = Head(cfg, start)
        self.engine = MoodEngine(cfg["camera"], now)
        self.eyes = eyes or (lambda event: send(event, EYES))
        self.eye_period = 1 / cfg.get("eye_hz", 20)
        self.next_eye = now
        self.driving = False
        self.last = now

    def handle(self, event, now):
        before = self.engine.mood
        self.engine.handle(event, now, (self.head.pan, self.head.tilt))
        if self.engine.mood != before:
            print(f"head: mood {before} -> {self.engine.mood}", flush=True)

    def tick(self, now):
        dt = max(0.0, min(0.1, now - self.last))
        self.last = now
        out = self.engine.step(now, (self.head.pan, self.head.tilt))
        self.head.step(out.pan, out.tilt, dt)
        self.bus.send_goals(self.head.goals())
        if out.eyes is None:
            if self.driving:                                   # hand the eyes back to their own rules
                self.eyes({"type": "drive", "mood": "none"})
                self.driving = False
        elif out.blink or now >= self.next_eye:
            self.eyes(out.eyes)
            self.driving = True
            self.next_eye = now + self.eye_period
        return out


def start_positions(cfg, bus, head_cls=Head):
    """Read where the servos are so the first move starts from there, not with a jump."""
    probe = head_cls(cfg)
    start = {}
    for name in Head.AXES:
        steps = bus.read_position(cfg["axes"][name]["id"])
        if steps is None:
            print(f"head: {name} servo did not answer; assuming it is centred", flush=True)
        else:
            start[name] = probe.from_steps(name, steps)
    return start


def bar(value, lo, hi, width=31):
    i = round((value - lo) / (hi - lo) * (width - 1))
    cells = ["-"] * width
    cells[width // 2] = "|"
    cells[max(0, min(width - 1, i))] = "#"
    return "".join(cells)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config")
    ap.add_argument("--port", help="serial port of the servo driver (overrides config.json)")
    ap.add_argument("--sim", action="store_true", help="no servos; print head angles")
    ap.add_argument("--mood", choices=MOODS, default="neutral", help="mood to start in")
    ap.add_argument("--quiet", action="store_true", help="in --sim, do not print angle bars")
    a = ap.parse_args()
    cfg = load_config(a.config)

    path = socket_path(HEAD)
    sock = open_socket(path)                           # first, so a second daemon stops here
    if a.sim:
        bus = servo.SimBus()
    else:
        bus = servo.StsBus(a.port or cfg["port"], cfg.get("baud", 1_000_000))
        for name in Head.AXES:
            if not bus.torque(cfg["axes"][name]["id"], True):
                print(f"head: {name} servo did not answer the torque command", flush=True)
    start = {} if a.sim else start_positions(cfg, bus)

    now = time.monotonic()
    lucy = Lucy(cfg, bus, now, start=start)
    lucy.engine.set_mood(a.mood, now, (lucy.head.pan, lucy.head.tilt))

    running = True

    def stop(*_):
        nonlocal running
        running = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print(f"head: listening on {path} at {cfg.get('hz', 50)} Hz, mood {lucy.engine.mood}"
          + (" (simulated servos)" if a.sim else ""), flush=True)

    period = 1 / cfg.get("hz", 50)
    next_tick = time.monotonic()
    next_print = 0.0
    bus_error_at = -1.0
    pan_cfg, tilt_cfg = cfg["axes"]["pan"], cfg["axes"]["tilt"]
    try:
        while running:
            now = time.monotonic()
            drain(sock, lambda e: lucy.handle(e, now))
            try:
                lucy.tick(now)
            except OSError as exc:                         # unplugged driver: keep the eyes going
                if now - bus_error_at > 5:
                    print("head: servo bus error:", exc, flush=True)
                    bus_error_at = now
            if a.sim and not a.quiet and now >= next_print:
                next_print = now + 0.1
                sys.stdout.write(f"\r{lucy.engine.mood:8s} pan {lucy.head.pan:+6.1f} "
                                 f"[{bar(lucy.head.pan, pan_cfg['min_deg'], pan_cfg['max_deg'])}] "
                                 f"tilt {lucy.head.tilt:+6.1f} "
                                 f"[{bar(lucy.head.tilt, tilt_cfg['min_deg'], tilt_cfg['max_deg'], 15)}]  ")
                sys.stdout.flush()
            next_tick += period
            delay = next_tick - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                next_tick = time.monotonic()

        # Settle to neutral calmly before exiting, through the same limits.
        lucy.engine.set_mood("neutral", time.monotonic())
        end = time.monotonic() + 1.5
        while time.monotonic() < end:
            try:
                lucy.tick(time.monotonic())
            except OSError:
                break
            time.sleep(period)
    finally:
        print("\nhead: stopped", flush=True)
        bus.close()
        sock.close()
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


if __name__ == "__main__":
    main()
