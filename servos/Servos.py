"""Servos.py - moves the owl's wings and neck for the current mood.

Listens on MQTT (see docs/architecture.md):
  robot/mood    "happy" | "angry" | "sad" | "idle"   (retained, on change)
                happy = happy/excited, sad = nobody there, idle = the null state (anything else)
  robot/target  {"x": -1..1} or null   x = where the person is, 0 = image centre, + = right

Each mood plays a one-time entry gesture, then loops its steady motion.
A new mood interrupts whatever is playing.

Or follows the face (--face): the eye daemon announces what the eyes show,
and face_mood() turns that into one of the four moods, so wings and neck
always match the eyes.

Run:
  python Servos.py --test          type moods by hand, no MQTT needed (laptop)
  python Servos.py --demo          plays every mood once, then exits
  python Servos.py                 normal mode: MQTT broker on localhost
  python Servos.py --face --port /dev/ttyACM0   (on the Pi) follow the eyes
  python Servos.py --port /dev/ttyACM0   (on the Pi)
  python Servos.py --set-zero --port ...   save where the owl is now as its zero position

Zero position: before each test session, stop the service (the servos go limp),
put the owl by hand in its zero pose (wings at 0 deg, head straight ahead), run
--set-zero, start the service again. Every angle below counts from that pose.
The zero is kept in ~/.config/owl-servos/zero.json; without one, MID (2048) is zero.
"""
import argparse
import collections
import json
import math
import os
import pathlib
import random
import signal
import socket
import threading
import time

from scservo_sdk import PortHandler, PacketHandler, GroupSyncWrite, COMM_SUCCESS

# ---------------------------------------------------------------- settings --
PORT = "COM7"             # laptop. On the Pi: /dev/ttyACM0
BAUD = 1000000
MQTT_HOST = "localhost"

LEFT_WING, NECK, RIGHT_WING = 2, 3, 4
RIGHT_WING_DIR = -1       # right wing is mirrored
NECK_DIR = +1             # flip to -1 if the head turns the wrong way when following

WING_MIN = -10            # deg, rest: the bottom of the wing's travel (15 deg below the old 5, Krish 2026-12-06)
WING_MAX = 24             # deg, full flap: 26 hit the shell, so 2 deg below it (Krish, 2026-12-06)
NECK_LIMIT = 45           # deg each side of centre
FOLLOW_NECK_LIMIT = NECK_LIMIT
FOLLOW_MAX_SPEED = 120    # deg/s while someone is tracked: snaps onto a visitor and keeps up with a brisk walk
FOLLOW_RETURN_SPEED = 30  # deg/s back to centre once the person has gone
FOLLOW_RATE_TAU = 0.25    # seconds of smoothing for the person's measured angular velocity
FOLLOW_DEADBAND = 0.04    # central 4 % of the camera image (about 1.4 deg): no hunting around the centre
FOLLOW_LATENCY = 0.18     # s from camera frame to servo, the starting guess; the real delay is measured live (self.latency)
FOLLOW_LEAD = 0.15        # s the neck aims ahead along a moving person's path, to make up for that latency
FOLLOW_HOLD_S = 0.4       # no new reading this long: stop leading and hold where they were last seen
FOLLOW_LOST_S = 2.0       # nobody this long: back to centre
FOLLOW_ACC = 1200         # deg/s^2 a head turn may use: sets how long a turn of a given size takes
FOLLOW_MIN_T = 0.45       # s, the quickest a head turn is planned to land (shorter is twitchy)
FOLLOW_REPLAN_DEG = 1.5   # a new reading moves the plan only if it lands this far from the current one
FOLLOW_RATE_HEAD_SPEED = 40  # deg/s of head turn at which a reading's speed estimate counts 1/e as much
LATENCY_CANDIDATES = tuple(0.06 + 0.03 * i for i in range(10))  # s, camera delays tried (0.06-0.33)
LATENCY_MEMORY = 0.99     # per reading: how slowly the delay scores forget (about 2.5 s at 13 Hz)
FILTER_ALPHA = 0.35       # how much one reading moves the smoothed bearing
FILTER_BETA = 0.06        # how much one reading moves the smoothed angular speed
JUMP_DEG = 6.0            # a reading this far off the person's predicted path is a new place, not speed
HEAD_LEAD_EVERY_S = 0.05  # tell the eyes this often how far the head still has to turn
GESTURE_NECK_MIN_S = 0.6  # a gesture's head turn never takes less: the head sways, it does not flick
GESTURE_NECK_SCALE = 0.6  # gesture head turns at this share of their written size: reactions stay gentle
GESTURE_RECENTRE_S = 0.5  # a gesture turn cut short by a mood change glides back over this long
GESTURE_REPEAT_S = (2.0, 4.0)  # s of calm before a lasting happy or angry mood plays its full gesture again
MOOD_NECK = {"happy": (0.9, 0.42), "angry": (0.45, 0.5)}  # (share of the written head turn, shortest turn s):
                          # excited heads move bigger and quicker; angry keeps its head steady and
                          # puts its anger in the wings, so the camera on the head keeps seeing clearly
GESTURE_IN_VIEW_DEG = 8.0 # while someone is in view, a gesture turns the head at most this far off them
CAMERA_HALF_FOV = 34.5    # deg, OAK-D Lite colour camera (69 deg wide)

# Motion: every gesture is streamed as setpoints along a polynomial curve
# (quintic, quartic, cubic with overshoot) or a damped spring, so speed and
# acceleration change smoothly instead of the servo's own constant-acceleration ramp.
WATCH_UP_S, WATCH_DOWN_S = 0.3, 0.26  # idle wingbeat, before TEMPO and WING_SPEED: a stronger downstroke
WING_BOUNCE = 2.5         # a stroke ends already turning back: end acceleration = this x travel / T^2
NECK_BOUNCE = 0.0         # the same for a gesture's head turn (a full cosine stroke would be 4.93)
MOOD_BOUNCE = {"angry": 1.6, "happy": 1.3, "sad": 0.4}  # angry strokes turn over sharper, sad ones heavier
SETTLE_S = 0.2            # after a stroke that nothing follows, that turning-back eases out over this long
TICK = 0.01               # s between setpoints (100 Hz)
WING_SPEED = 1.5          # wings 50 % faster than the base timings (on top of TEMPO); sad keeps 1.0
WING_VMAX = 450           # deg/s, 1.5 x the 300 deg/s the servos manage at 7.4 V; a faster curve is stretched in time
NECK_VMAX = 300           # deg/s
STREAM_SPEED = 5120       # speed register while streaming (steps/s, = WING_VMAX): never the brake
STREAM_ACC = 0            # 0 = no ramp: the servo tracks the streamed curve directly
TEMPO = 0.5               # multiply every duration and pause (lower = snappier); 0.5 = twice as fast
SAD_TEMPO = 1.0           # sad keeps its slow pace: slowness is what reads as sad

SPEED_SLOW = 420          # steps/s, only for the slow move to rest at start and exit
ACC_NORMAL = 50           # acceleration register (x100 steps/s^2)

MID = 2048                # zero for a servo with no saved zero position
ZERO_FILE = pathlib.Path.home() / ".config" / "owl-servos" / "zero.json"
ZERO = {LEFT_WING: MID, NECK: MID, RIGHT_WING: MID}   # raw step per servo at 0 deg; load_zero() fills it
STEPS_PER_DEG = 4096 / 360
ADDR_TORQUE_ENABLE = 40
ADDR_ACC = 41             # acc(1) pos(2) time(2) speed(2)
ADDR_PRESENT_POSITION = 56
MOODS = ("happy", "angry", "sad", "idle")         # idle = null state: none of the other three
ALIASES = {"excited": "happy", "neutral": "idle", "null": "idle", "focused": "idle"}
# ---------------------------------------------------------------------------


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


class Bus:
    """Talks to the Waveshare board. All moves in one call start together."""

    def __init__(self, port, torque=True):
        self.port = PortHandler(port)
        if not self.port.openPort() or not self.port.setBaudRate(BAUD):
            raise SystemExit(f"Could not open {port}. Is the board plugged in and no other servo program running?")
        self.pkt = PacketHandler(0)
        self.sync = GroupSyncWrite(self.port, self.pkt, ADDR_ACC, 7)
        self.lock = threading.Lock()
        for sid in (LEFT_WING, NECK, RIGHT_WING):
            if self.pkt.ping(self.port, sid)[1] != COMM_SUCCESS:
                print(f"WARNING: servo ID {sid} not answering")
            if torque is not None:                         # None: leave torque as it is
                self.pkt.write1ByteTxRx(self.port, sid, ADDR_TORQUE_ENABLE, 1 if torque else 0)

    def write(self, positions, speed, acc):
        with self.lock:
            self.sync.clearParam()
            for sid, pos in positions.items():
                pos = int(clamp(pos, 0, 4095))
                self.sync.addParam(sid, [acc, pos & 0xFF, pos >> 8, 0, 0, speed & 0xFF, speed >> 8])
            self.sync.txPacket()

    def read_positions(self):
        """Present position of every servo, raw steps. None for a servo that does not answer."""
        out = {}
        with self.lock:
            for sid in (LEFT_WING, NECK, RIGHT_WING):
                pos, res, err = self.pkt.read2ByteTxRx(self.port, sid, ADDR_PRESENT_POSITION)
                out[sid] = pos if res == COMM_SUCCESS else None
        return out

    def close(self):
        with self.lock:
            for sid in (LEFT_WING, NECK, RIGHT_WING):
                self.pkt.write1ByteTxRx(self.port, sid, ADDR_TORQUE_ENABLE, 0)
            self.port.closePort()


def wing_pos(deg):
    deg = clamp(deg, WING_MIN, WING_MAX)
    return {LEFT_WING: ZERO[LEFT_WING] + deg * STEPS_PER_DEG,
            RIGHT_WING: ZERO[RIGHT_WING] + RIGHT_WING_DIR * deg * STEPS_PER_DEG}


def neck_pos(deg):
    return {NECK: ZERO[NECK] + NECK_DIR * clamp(deg, -NECK_LIMIT, NECK_LIMIT) * STEPS_PER_DEG}


# ----------------------------------------------------------- zero position --
def wing_at(fraction):
    """A wing angle as a fraction of the full travel, so gestures scale with the limits."""
    return WING_MIN + fraction * (WING_MAX - WING_MIN)


def zero_problems(zero):
    """Why this zero would not work: a servo would have to go past 0..4095 for its range."""
    problems = []
    for sid, lo, hi, sign in ((LEFT_WING, WING_MIN, WING_MAX, 1), (RIGHT_WING, WING_MIN, WING_MAX, RIGHT_WING_DIR),
                              (NECK, -NECK_LIMIT, NECK_LIMIT, NECK_DIR)):
        ends = [zero[sid] + sign * d * STEPS_PER_DEG for d in (lo, hi)]
        if min(ends) < 0 or max(ends) > 4095:
            problems.append(f"servo {sid}: zero at {zero[sid]} puts its range at {min(ends):.0f}..{max(ends):.0f}")
    return problems


def load_zero(path=ZERO_FILE):
    """Use the saved zero position, if there is one. Returns True when one was loaded."""
    try:
        saved = json.loads(pathlib.Path(path).read_text())
        zero = {sid: int(saved[str(sid)]) for sid in ZERO}
    except FileNotFoundError:
        print(f"No zero position at {path}; using the servo midpoint ({MID}).")
        return False
    except (ValueError, KeyError, TypeError) as e:
        raise SystemExit(f"Zero file {path} is broken ({e}). Run --set-zero again.")
    problems = zero_problems(zero)
    if problems:
        raise SystemExit("Saved zero position is unusable:\n  " + "\n  ".join(problems) + "\nRun --set-zero again.")
    ZERO.update(zero)
    print(f"Zero position from {path}: " + ", ".join(f"ID {sid} = {pos}" for sid, pos in sorted(ZERO.items())))
    return True


def set_zero(port, path=ZERO_FILE):
    """Read where the servos are now (torque untouched, so a held pose stays put) and save it as zero."""
    bus = Bus(port, torque=None)
    try:
        now = bus.read_positions()
    finally:
        bus.port.closePort()
    missing = [sid for sid, pos in now.items() if pos is None]
    if missing:
        raise SystemExit(f"Servo {missing} did not answer. Is the supply on? Nothing saved.")
    problems = zero_problems(now)
    if problems:
        raise SystemExit("Not saved, this pose leaves no room to move:\n  " + "\n  ".join(problems))
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({str(sid): pos for sid, pos in now.items()}, indent=2) + "\n")
    for sid, pos in sorted(now.items()):
        print(f"ID {sid}: zero = {pos} ({(pos - MID) / STEPS_PER_DEG:+.1f} deg from the midpoint)")
    print(f"Saved to {path}.")


# --------------------------------------------------------------- curves --
# Each maps t in 0..1 to progress s (s(0) = 0, s(1) = 1). None has constant acceleration.
def smooth(t):
    """Quintic minimum-jerk: zero speed and acceleration at both ends."""
    return t * t * t * (10 + t * (-15 + 6 * t))


def wing_ease(t):
    """Cosine ease with a lower peak speed than quintic smoothstep."""
    return (1 - math.cos(math.pi * t)) / 2


def snap_in(t):
    """Quartic ease-in: speeds up all the way and arrives at full speed (slams)."""
    return t ** 4


def snap_out(t):
    """Cubic ease-out: leaves fast, brakes into the target (quick looks)."""
    return 1 - (1 - t) ** 3


def overshoot(t, k=1.2):
    """Cubic 'back' ease-out: passes the target by about 10 % and settles onto it."""
    u = t - 1
    return 1 + (k + 1) * u ** 3 + k * u ** 2


def peak_rate(curve, samples=100):
    """Largest |ds/dt| of a curve, found numerically."""
    return max(abs(curve((i + 1) / samples) - curve(i / samples)) * samples for i in range(samples))


PEAK = {c: peak_rate(c) for c in (smooth, snap_in, snap_out, overshoot)}
PEAK[wing_ease] = math.pi / 2


class Interrupted(Exception):
    pass


class Quintic:
    """A fifth-degree polynomial path from (p0, v0, a0) to (p1, v1, a1) in T seconds.

    Every new path starts from where the old one is - position, speed and acceleration - so
    paths that replace each other mid-way join without a kink or a jolt (continuous up to
    acceleration). A stroke can end already accelerating back the way it came (a1), like a
    wingbeat turning over, and the next stroke takes that acceleration up. After T the path
    carries on at the end speed v1. Planning is a handful of multiplications; evaluating, six."""

    def __init__(self, start, p0, v0, a0, p1, v1, T, a1=0.0):
        T = max(T, 1e-3)
        h = p1 - p0
        self.start, self.T, self.p1, self.v1, self.a1 = start, T, p1, v1, a1
        self.c = (p0, v0, a0 / 2,
                  (20 * h - (8 * v1 + 12 * v0) * T - (3 * a0 - a1) * T * T) / (2 * T ** 3),
                  (-30 * h + (14 * v1 + 16 * v0) * T + (3 * a0 - 2 * a1) * T * T) / (2 * T ** 4),
                  (12 * h - 6 * (v1 + v0) * T + (a1 - a0) * T * T) / (2 * T ** 5))

    @classmethod
    def still(cls, start, p):
        return cls(start, p, 0.0, 0.0, p, 0.0, 1e-3)

    def done(self, now):
        return now - self.start >= self.T

    def at(self, now):
        """(position, speed, acceleration) at time now."""
        t = now - self.start
        if t >= self.T:
            return self.p1 + self.v1 * (t - self.T), self.v1, (self.a1 if t - self.T < 1e-9 else 0.0)
        t = max(t, 0.0)
        c0, c1, c2, c3, c4, c5 = self.c
        p = c0 + t * (c1 + t * (c2 + t * (c3 + t * (c4 + t * c5))))
        v = c1 + t * (2 * c2 + t * (3 * c3 + t * (4 * c4 + t * 5 * c5)))
        a = 2 * c2 + t * (6 * c3 + t * (12 * c4 + t * 20 * c5))
        return p, v, a

    def end(self, now):
        """Where the path is headed: its landing point, carried on to now if already past it."""
        return self.p1 + self.v1 * max(0.0, now - self.start - self.T)

    def settled(self):
        """If the stroke ended still turning back, the short path that eases that out: it
        starts exactly where, how fast and how hard this one ended, so nothing jumps."""
        if not self.a1:
            return self
        end = self.start + self.T
        return Quintic(end, self.p1, self.v1, self.a1, self.p1 + self.v1 * SETTLE_S, self.v1, SETTLE_S)


def turn_time(distance, acc=FOLLOW_ACC):
    """How long a smooth turn of this size takes: a minimum-jerk move peaks at 5.77 d/T^2
    acceleration and 1.875 d/T speed, so T keeps both within what the neck can do."""
    d = abs(distance)
    return max(FOLLOW_MIN_T, math.sqrt(5.77 * d / acc), PEAK[smooth] * d / NECK_VMAX)


def eyes_socket_path():
    """Where eyes/eyesd.py listens (the same rules as eyes/client.py)."""
    if os.environ.get("OWL_EYES_SOCK"):
        return os.environ["OWL_EYES_SOCK"]
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and os.path.isdir(runtime):
        return os.path.join(runtime, "owl-eyes.sock")
    return f"/tmp/owl-eyes-{os.getuid()}.sock"


class EyeLink:
    """Datagrams to the eye daemon. Never blocks, never raises, and does nothing without it."""

    def __init__(self):
        self.sock = None
        if hasattr(socket, "AF_UNIX"):
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            self.sock.setblocking(False)
        self.path = eyes_socket_path() if self.sock else None

    def send(self, event):
        if self.sock:
            try:
                self.sock.sendto(json.dumps(event).encode(), self.path)
            except OSError:
                pass


class MoodPlayer(threading.Thread):
    """Plays the entry gesture, then loops the steady motion of the current mood.

    Every move is streamed at 100 Hz along a curve from the 'curves' section,
    so the wings and neck speed up and slow down smoothly, snap, overshoot and settle.
    """

    def __init__(self, bus):
        super().__init__(daemon=True)
        self.bus = bus
        self.mood = "idle"
        self.version = 0           # bumps on every mood change
        self.target_x = None       # -1..1 or None
        self.target_seq = 0        # bumps on every new target reading
        self.camera_seq = None     # the eyes' number for the last camera reading, if they send one
        self.neck_deg = 0.0        # where the neck is: follow angle + gesture angle
        self.follow_deg = 0.0      # where following the person puts the head
        self.gesture_deg = 0.0     # the current mood gesture's head turn, on top of that
        self.neck_vel = 0.0        # deg/s of the follow path
        self.follow_path = Quintic.still(time.monotonic(), 0.0)
        self.gesture_path = Quintic.still(time.monotonic(), 0.0)
        self.follow_mode = "still"  # what the follow path is doing: track, stop or home
        self.wing_path = Quintic.still(time.monotonic(), WING_MIN)
        self.eyes = None             # EyeLink when running with the eyes (--face): they lead the head
        self.next_lead = 0.0
        self.last_step = time.monotonic()
        self.reappeared = False    # someone came into view after a gap (idle greets them with a flap)
        # follow state, kept across moods so the head never loses the person
        self.history = collections.deque()   # (time, neck angle) over the last half second
        self.aim = 0.0
        self.last_bearing = None
        self.angular_rate = 0.0
        self.seen_seq, self.last_seen, self.last_present = -1, -math.inf, -math.inf
        # The camera's real delay, measured: for each candidate delay, how much the person's
        # bearing in the room jumps between readings. The true delay keeps it steadiest while
        # the head turns, so the lowest score wins.
        self.latency = FOLLOW_LATENCY
        self.latency_score = [0.0] * len(LATENCY_CANDIDATES)
        self.latency_last = None
        self.wing_deg = WING_MIN
        self.tempo = TEMPO
        self.wing_speed = WING_SPEED
        self.changed = threading.Event()
        self.running = True

    # -- inputs (called from MQTT, the face or the keyboard) --
    def set_mood(self, mood):
        mood = mood.strip().lower()
        mood = ALIASES.get(mood, mood)
        if mood not in MOODS:
            print(f"ignored unknown mood: {mood!r}")
            return
        if mood != self.mood:
            self.mood = mood
            self.version += 1
            self.changed.set()
            print(f"mood -> {mood}")

    def set_target(self, x, seq=None):
        """A person reading. seq (from the eyes) numbers the camera readings: a repeat of the
        last one carries no news and is skipped, so a stale x is never read as fresh."""
        if x is not None and seq is not None and seq == self.camera_seq:
            return
        self.camera_seq = seq
        self.target_x = None if x is None else clamp(float(x), -1.0, 1.0)
        self.target_seq += 1

    def stop(self):
        self.running = False
        self.version += 1
        self.changed.set()

    # -- motion --
    def wait(self, seconds, version):
        """Hold the pose (still following the person), but stop at once if the mood changes."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.step()
            self.tick(version)

    def pause(self, seconds, version):
        self.wait(seconds * self.tempo, version)

    def stroke(self, part, target, seconds, bounce):
        """Start a stroke of the wings or the gesture's head turn: a quintic from wherever that
        part is now, speed and acceleration included, so an interrupted stroke flows into the
        next. It ends turning back the way it came (bounce), as a wingbeat turns over."""
        now = time.monotonic()
        path = getattr(self, part).settled() if getattr(self, part).done(now) else getattr(self, part)
        p, v, a = path.at(now)
        vmax = WING_VMAX if part == "wing_path" else NECK_VMAX
        bounce *= MOOD_BOUNCE.get(self.mood, 1.0)
        T = max(seconds, TICK)
        for _ in range(4):           # inherited speed can push a short stroke too fast: stretch it
            plan = Quintic(now, p, v, a, target, 0.0, T, -bounce * (target - p) / (T * T))
            peak = max(abs(plan.at(now + T * k / 8)[1]) for k in range(1, 8))
            if peak <= vmax:
                break
            T *= peak / vmax * 1.05
        setattr(self, part, plan)
        return T

    def turn_gesture(self, angle, seconds):
        scale, shortest = MOOD_NECK.get(self.mood, (GESTURE_NECK_SCALE, GESTURE_NECK_MIN_S))
        reach = GESTURE_IN_VIEW_DEG if time.monotonic() - self.last_present < FOLLOW_LOST_S else NECK_LIMIT
        return self.stroke("gesture_path", clamp(angle * scale, -reach, reach),
                           max(seconds, shortest), NECK_BOUNCE)

    def flap_to(self, angle, seconds):
        return self.stroke("wing_path", clamp(angle, WING_MIN, WING_MAX), seconds, WING_BOUNCE)

    def step(self):
        """Advance following and send wings and neck. The neck is the sum of two smooth paths
        (following the person, and the mood's gesture); the wings follow their own path."""
        now = time.monotonic()
        self.last_step = now
        self.track(now)
        for part in ("gesture_path", "wing_path"):
            path = getattr(self, part)
            if path.a1 and path.done(now):
                setattr(self, part, path.settled())
        follow, self.neck_vel, _ = self.follow_path.at(now)
        self.follow_deg = clamp(follow, -FOLLOW_NECK_LIMIT, FOLLOW_NECK_LIMIT)
        self.gesture_deg = self.gesture_path.at(now)[0]
        self.neck_deg = clamp(self.follow_deg + self.gesture_deg, -NECK_LIMIT, NECK_LIMIT)
        self.wing_deg = clamp(self.wing_path.at(now)[0], WING_MIN, WING_MAX)
        self.bus.write({**wing_pos(self.wing_deg), **neck_pos(self.neck_deg)}, STREAM_SPEED, STREAM_ACC)
        if self.eyes and now >= self.next_lead:
            # Like a real head, the eyes look where the head is turning before it gets there:
            # tell them how far it still has to go (degrees, + = toward a positive camera x).
            heading = clamp(self.follow_path.end(now) + self.gesture_path.end(now), -NECK_LIMIT, NECK_LIMIT)
            self.eyes.send({"type": "head", "lead": round(heading - self.neck_deg, 2)})
            self.next_lead = now + HEAD_LEAD_EVERY_S

    def tick(self, version):
        if version != self.version:
            raise Interrupted
        time.sleep(TICK)

    def stretch(self, seconds, curve=None, d_wing=0.0, d_neck=0.0):
        """Duration of a stroke: as asked (times the tempo), but never faster than the servos allow."""
        if d_wing:
            seconds /= self.wing_speed
        return max(seconds * self.tempo, PEAK[smooth] * abs(d_wing) / WING_VMAX,
                   PEAK[smooth] * abs(d_neck) / NECK_VMAX, TICK)

    def until(self, v, end):
        """Keep streaming (and following) until the given time."""
        while time.monotonic() < end:
            self.step()
            self.tick(v)
        self.step()

    def move(self, v, seconds, curve=None, wing=None, neck=None):
        """Wings and/or the gesture's head turn, each a quintic stroke, to their targets."""
        now = time.monotonic()
        d_wing = 0.0 if wing is None else wing - self.wing_path.end(now)
        d_neck = 0.0 if neck is None else neck - self.gesture_path.end(now)
        dur = self.stretch(seconds, None, d_wing, d_neck)
        if wing is not None:
            dur = max(dur, self.flap_to(wing, dur))   # a stroke stretched for speed is let finish
        if neck is not None:
            self.turn_gesture(neck, dur)
        self.until(v, now + dur)

    def shudder(self, v, seconds, amp, hz, neck_amp=0.0):
        """Wings (and, if asked, the head) tremble around where they are, dying away: quick
        strokes that each turn over into the next, so the tremble is one smooth oscillation."""
        now = time.monotonic()
        centre, head = self.wing_path.end(now), self.gesture_path.end(now)
        half = 1 / (2 * hz)
        dur = seconds * self.tempo
        side = 1
        while (t := time.monotonic() - now) < dur:
            fade = math.exp(-3 * t / dur)
            self.flap_to(centre + side * amp * fade, half)
            if neck_amp:
                self.turn_gesture(head + side * neck_amp * fade, half)
            self.until(v, time.monotonic() + half)
            side = -side
        self.flap_to(centre, half)
        if neck_amp:
            self.turn_gesture(head, half)
        self.until(v, time.monotonic() + half)

    def plan_follow(self, now, target, speed, mode, seconds=None):
        """Re-plan the follow path from its present state to land on target moving at speed."""
        p, v, a = self.follow_path.at(now)
        T = seconds or turn_time(target - p)
        land = target + speed * T
        if abs(land) > FOLLOW_NECK_LIMIT:                         # the person is past the limit: stop there
            land, speed = math.copysign(FOLLOW_NECK_LIMIT, land), 0.0
        self.follow_path = Quintic(now, p, v, a, land, speed, T)
        self.follow_mode = mode

    def track(self, now):
        """Follow whoever the camera has in focus, in every mood.

        Each reading gives the person's bearing in the room: the camera turns with the head, so
        x is read against the neck angle when the frame was shot (the measured delay ago). The head
        then gets a new quintic path from where it is (position, speed, acceleration) to where
        the person will be when it lands, arriving at the person's own angular speed, so turns
        are fast for big gaps, gentle for small ones and never jolt when a new reading arrives."""
        history = self.history
        history.append((now, self.neck_deg))
        while len(history) > 2 and history[1][0] <= now - 0.5:
            history.popleft()
        x = self.target_x
        if x is not None:
            self.last_present = now
        if self.target_seq != self.seen_seq:
            self.seen_seq = self.target_seq
            if x is not None:
                if now - self.last_seen > 1.5:
                    self.reappeared = True
                def neck_at(when):
                    return next((n for t, n in reversed(history) if t <= when), history[0][1])

                guesses = [neck_at(now - lag) + x * CAMERA_HALF_FOV for lag in LATENCY_CANDIDATES]
                if self.latency_last is not None and now - self.last_seen <= FOLLOW_HOLD_S:
                    self.latency_score = [LATENCY_MEMORY * sc + (g - g0) ** 2 for sc, g, g0
                                          in zip(self.latency_score, guesses, self.latency_last)]
                    if max(self.latency_score) - min(self.latency_score) > 10.0:  # the head has turned enough to tell
                        k = self.latency_score.index(min(self.latency_score))
                        best = LATENCY_CANDIDATES[k]
                        mine = self.latency_score[LATENCY_CANDIDATES.index(self.latency)]
                        if best != self.latency and self.latency_score[k] < 0.6 * mine:   # clearly better only
                            print(f"camera delay now {best:.2f} s", flush=True)
                            self.latency = best
                self.latency_last = guesses
                shot = now - self.latency
                neck_then = neck_at(shot)
                bearing = neck_then + x * CAMERA_HALF_FOV
                elapsed = now - self.last_seen
                # The person's bearing and angular speed, smoothed by an alpha-beta filter: each
                # reading nudges a prediction instead of replacing it, so camera noise never
                # reaches the head. A big miss is a new place: start again from there.
                if self.last_bearing is None or elapsed > FOLLOW_HOLD_S:
                    self.last_bearing, self.angular_rate = bearing, 0.0
                else:
                    predicted = self.last_bearing + self.angular_rate * elapsed
                    miss = bearing - predicted
                    if abs(miss) > JUMP_DEG:
                        self.last_bearing, self.angular_rate = bearing, 0.0
                    else:
                        # A reading shot while the head turned fast says little about the person's
                        # speed (any error in the delay shows up as false motion), so it counts less.
                        before = next((n for t, n in reversed(history) if t <= shot - 0.05), neck_then)
                        trust = math.exp(-abs(neck_then - before) / 0.05 / FOLLOW_RATE_HEAD_SPEED)
                        self.last_bearing = predicted + FILTER_ALPHA * miss
                        self.angular_rate = clamp(self.angular_rate + trust * FILTER_BETA * miss / max(elapsed, TICK),
                                                  -FOLLOW_MAX_SPEED, FOLLOW_MAX_SPEED)
                self.last_seen = now
                # Where the person is now (the reading is self.latency old) and a little ahead.
                # Inside the deadband the head keeps its plan, so it rests instead of hunting.
                target = self.last_bearing + self.angular_rate * (self.latency + FOLLOW_LEAD)
                follow_now = self.follow_path.end(now)
                off_centre = abs(x) > FOLLOW_DEADBAND or abs(self.angular_rate) > 3.0
                if not off_centre:
                    if self.follow_mode != "track":                   # centred already: settle where it is
                        self.plan_follow(now, follow_now, 0.0, "track")
                elif self.follow_mode != "track" or abs(target - follow_now) > FOLLOW_REPLAN_DEG:
                    self.plan_follow(now, target, self.angular_rate, "track")
        if now - self.last_present >= FOLLOW_LOST_S:
            if self.follow_mode != "home":                            # gone: glide back to centre
                p = self.follow_path.at(now)[0]
                self.plan_follow(now, 0.0, 0.0, "home",
                                 max(turn_time(p), PEAK[smooth] * abs(p) / FOLLOW_RETURN_SPEED))
            self.last_bearing, self.angular_rate = None, 0.0
        elif now - self.last_seen > FOLLOW_HOLD_S and self.follow_mode == "track":
            p, v, _ = self.follow_path.at(now)                        # brief dropout: ease to a stop
            self.plan_follow(now, p + v * 0.1, 0.0, "stop", 0.25)
            self.last_bearing, self.angular_rate = None, 0.0

    def rest(self):
        self.bus.write({**wing_pos(WING_MIN), **neck_pos(0)}, SPEED_SLOW * 2, ACC_NORMAL)
        self.wing_deg, self.neck_deg, self.neck_vel = WING_MIN, 0.0, 0.0
        self.follow_deg = self.gesture_deg = 0.0
        now = time.monotonic()
        self.follow_path, self.gesture_path = Quintic.still(now, 0.0), Quintic.still(now, 0.0)
        self.wing_path = Quintic.still(now, WING_MIN)
        self.follow_mode = "still"
        self.last_step = now

    def calm(self, seconds):
        """When a lasting mood should play its full gesture again."""
        return time.monotonic() + random.uniform(*seconds)

    # -- moods --
    # Durations below are at TEMPO 1; TEMPO (0.5) halves them. Wing gestures sweep the
    # full range, WING_MIN (-5 deg) to WING_MAX (24 deg).
    def angry(self, v):
        while True:                      # a lasting anger plays its whole outburst again
            self.angry_outburst(v)
            again = self.calm(GESTURE_REPEAT_S)
            while time.monotonic() < again:
                self.seethe(v)

    def angry_outburst(self, v):
        # An angry bird puffing up. Each stroke turns over into the next (sharper when angry),
        # and the head still follows the person underneath all of it.
        # 1. bristle: three sharp half-raises, the head jerking hard left and right with them
        for side in (-16, 16, -12):
            self.move(v, 0.07, wing=wing_at(0.6), neck=side)
            self.move(v, 0.09, wing=wing_at(0.1))
        self.move(v, 0.10, wing=WING_MIN, neck=0)
        # 2. puff up: the wings rise and hold high, heaving hard
        self.move(v, 0.18, wing=wing_at(0.9))
        self.shudder(v, 0.7, amp=4, hz=4)
        # 3. two big beats: a wind-up dip, the full stroke up, then a slam down that rebounds,
        #    the head thrusting toward the person's side and back with each
        for side in (1, -1):
            self.move(v, 0.10, wing=wing_at(0.6), neck=8 * side)
            self.move(v, 0.17, wing=WING_MAX, neck=-12 * side)
            self.move(v, 0.17, wing=WING_MIN)
        self.move(v, 0.09, wing=wing_at(0.35), neck=0)
        self.move(v, 0.13, wing=WING_MIN)

    def seethe(self, v):
        # 4. seething: a hard huff every second or two, often a full angry beat
        self.pause(random.uniform(1.0, 2.0), v)
        side = random.choice((-1, 1))
        if random.random() < 0.4:
            self.move(v, 0.10, wing=wing_at(0.6), neck=8 * side)
            self.move(v, 0.17, wing=WING_MAX, neck=-12 * side)
            self.move(v, 0.17, wing=WING_MIN, neck=0)
        else:
            self.move(v, 0.06, wing=wing_at(0.55), neck=12 * side)
            self.move(v, 0.12, wing=WING_MIN, neck=0)

    def happy(self, v):
        while True:                      # a lasting happiness plays its whole display again
            self.happy_display(v)
            again = self.calm(GESTURE_REPEAT_S)
            while time.monotonic() < again:
                self.content(v)

    def happy_display(self, v):
        # Excited: six full flaps that get quicker, each turning over at the top, the head
        # swaying wide from side to side; then a flutter high up and a bouncy landing.
        side = random.choice((-1, 1))
        beats = ((0.15, 0.14), (0.13, 0.12), (0.12, 0.11), (0.11, 0.10), (0.10, 0.10), (0.10, 0.10))
        for i, (up, down) in enumerate(beats):
            # the head sways once per two flaps, so it glides instead of flicking with each beat
            self.move(v, up, smooth, wing=WING_MAX, neck=20 * side if i % 2 == 0 else None)
            self.move(v, down, smooth, wing=WING_MIN)
            if i % 2:
                side = -side
        # flutter: quick small beats near the top, like a bird hovering with joy
        self.move(v, 0.12, wing=wing_at(0.8), neck=0)
        for _ in range(4):
            self.move(v, 0.06, wing=WING_MAX)
            self.move(v, 0.06, wing=wing_at(0.65))
        # bouncy landing
        self.move(v, 0.14, wing=WING_MIN)
        self.move(v, 0.10, wing=wing_at(0.57))
        self.move(v, 0.12, wing=WING_MIN)
        self.move(v, 0.08, wing=wing_at(0.29))
        self.move(v, 0.10, wing=WING_MIN)

    def content(self, v):
        # content: a sway now and then, often with a happy double flap
        self.pause(random.uniform(0.9, 1.6), v)
        side = random.choice((-1, 1))
        if random.random() < 0.6:
            for _ in range(2):
                self.move(v, 0.12, wing=WING_MAX, neck=12 * side)
                self.move(v, 0.12, wing=WING_MIN, neck=-12 * side)
            self.move(v, 0.2, neck=0)
        else:
            self.move(v, 0.45, neck=14 * side)
            self.move(v, 0.45, neck=0)

    def idle(self, v):
        # A wingbeat now and then (up, then a stronger downstroke that turns over into a little
        # bounce at the bottom); the neck follows the person (step), with any gesture turn left
        # over from the last mood gliding back to nothing.
        flap = (WING_MAX, WING_MIN)
        pending = list(flap)
        stroke_end = -math.inf
        next_flap = time.monotonic() + random.uniform(1.0, 2.5) * self.tempo
        self.reappeared = False
        if self.gesture_path.end(time.monotonic()) != 0.0:
            self.turn_gesture(0.0, GESTURE_RECENTRE_S)               # a cut-short gesture glides home
        while True:
            now = time.monotonic()
            if self.reappeared:
                self.reappeared = False
                if not pending and now >= stroke_end:
                    pending.extend(flap)                              # greet someone new with a flap
            if now >= next_flap:
                if not pending and now >= stroke_end:
                    pending.extend(flap)
                next_flap = now + random.uniform(4.0, 8.0) * self.tempo
            if pending and now >= stroke_end:
                target = pending.pop(0)
                travel = target - self.wing_path.end(now)
                seconds = WATCH_UP_S if travel > 0 else WATCH_DOWN_S
                stroke_end = now + self.flap_to(target, self.stretch(seconds, None, travel))
            self.step()
            self.tick(v)

    def sad(self, v):
        # Nobody there: everything slows down (sad keeps SAD_TEMPO). A long, heavy sigh
        # through the full wing range, then the head turns slowly from side to side as if
        # looking for someone, with the odd sigh in between.
        self.move(v, 1.8, smooth, wing=WING_MAX)
        self.move(v, 2.4, smooth, wing=WING_MIN, neck=random.choice((-15, 15)))
        while True:
            self.pause(random.uniform(1.5, 3.0), v)
            if random.random() < 0.6:
                there = random.uniform(20, 40) * (-1 if self.gesture_deg > 0 else 1)
                self.move(v, random.uniform(2.4, 3.2), smooth, neck=there)
            else:
                self.move(v, 1.8, smooth, wing=WING_MAX)
                self.move(v, 2.4, smooth, wing=WING_MIN)

    def run(self):
        self.rest()
        time.sleep(1.0)
        while self.running:
            v = self.version
            self.changed.clear()
            self.tempo = SAD_TEMPO if self.mood == "sad" else TEMPO
            self.wing_speed = 1.0 if self.mood == "sad" else WING_SPEED
            try:
                getattr(self, self.mood)(v)
            except Interrupted:
                pass


# ------------------------------------------------------------------ inputs --
def run_mqtt(player):
    import paho.mqtt.client as mqtt

    def on_connect(client, userdata, flags, rc, *args):
        print("MQTT connected")
        client.subscribe([("robot/mood", 0), ("robot/target", 0)])

    def on_message(client, userdata, msg):
        text = msg.payload.decode("utf-8", "replace").strip()
        try:
            if msg.topic == "robot/mood":
                player.set_mood(text.strip('"'))
            elif msg.topic == "robot/target":
                data = json.loads(text) if text else None
                player.set_target(None if data is None else data.get("x"))
        except (ValueError, AttributeError, TypeError):
            print(f"bad message on {msg.topic}: {text!r}")

    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:          # paho-mqtt 1.x
        client = mqtt.Client()
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(MQTT_HOST, 1883)
    client.loop_forever()


def run_keyboard(player):
    print("Type a mood (happy, angry, sad, idle), 'x 0.4' to set the target, 'x none', or 'q'.")
    while True:
        line = input("> ").strip().lower()
        if line in ("q", "quit", "exit"):
            return
        if line.startswith("x "):
            arg = line[2:].strip()
            try:
                player.set_target(None if arg == "none" else float(arg))
            except ValueError:
                print("x needs a number from -1 to 1, or 'none'")
        elif line:
            player.set_mood(line)


# Face situation (eyes/behavior.py mode) -> servo mood. The eyes decide; the servos follow.
# Four states: happy/excited, angry, sad (nobody there) and idle, the null state for everything else.
FACE_MOODS = {
    "idle": "idle",            # keep the neck centered when nobody is there
    "happy": "happy",          # pat: happy crescents
    "angry": "idle",           # keep following through the phone glare
}
REPLY_MOODS = {"happy": "happy", "annoyed": "angry"}
DRIVE_MOODS = {"angry": "angry", "excited": "idle"}
FACE_STALE_S = 2.0         # no word from the eyes this long -> idle (null state)


def face_mood(mode):
    """Map what the eyes show to one of MOODS."""
    mode = str(mode or "").strip().lower()
    kind, _, detail = mode.partition(" ")
    if kind == "drive":
        return DRIVE_MOODS.get(detail, "idle")
    if kind in ("speaking", "after") and detail:
        return REPLY_MOODS.get(detail, "idle")
    return FACE_MOODS.get(mode, "idle")


def face_socket_path():
    if os.environ.get("OWL_SERVOS_SOCK"):
        return os.environ["OWL_SERVOS_SOCK"]
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and os.path.isdir(runtime):
        return os.path.join(runtime, "owl-servos.sock")
    return f"/tmp/owl-servos-{os.getuid()}.sock"


def handle_face(player, data):
    """One datagram from the eyes: {"type": "face", "mode": "tracking", "x": 0.3 | null, "seq": 17}."""
    try:
        event = json.loads(data)
        if not isinstance(event, dict) or event.get("type") != "face":
            return False
        player.set_mood(face_mood(event.get("mode")))
        player.set_target(event.get("x"), event.get("seq"))
        return True
    except (ValueError, TypeError):
        print(f"bad face event: {data[:80]!r}")
        return False


def run_face(player, path=None):
    path = path or face_socket_path()
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    sock.bind(path)
    os.chmod(path, 0o600)
    sock.settimeout(0.5)
    print(f"following the face on {path}")
    last = time.monotonic()
    try:
        while True:
            try:
                if handle_face(player, sock.recv(4096)):
                    last = time.monotonic()
            except socket.timeout:
                pass
            if time.monotonic() - last > FACE_STALE_S:
                player.set_mood("idle")          # the eyes went quiet: settle down
                player.set_target(None)
    finally:
        sock.close()
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


def run_demo(player):
    for mood, seconds in (("happy", 5), ("angry", 4), ("idle", 4), ("sad", 7)):
        player.set_mood(mood)
        if mood == "idle":
            for x in (0.5, 0.5, 0.0, -0.5):
                player.set_target(x)
                time.sleep(seconds / 4)
            player.set_target(None)
        else:
            time.sleep(seconds)


def main():
    global MQTT_HOST
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default=PORT)
    ap.add_argument("--host", default=MQTT_HOST)
    ap.add_argument("--test", action="store_true", help="type moods by hand, no MQTT")
    ap.add_argument("--demo", action="store_true", help="play every mood once")
    ap.add_argument("--face", action="store_true", help="follow the eye daemon instead of MQTT")
    ap.add_argument("--set-zero", action="store_true", help="save where the owl is now as its zero position, then exit")
    ap.add_argument("--zero-file", default=str(ZERO_FILE))
    args = ap.parse_args()
    MQTT_HOST = args.host

    if args.set_zero:
        set_zero(args.port, args.zero_file)
        return
    load_zero(args.zero_file)

    def on_term(*_):
        raise KeyboardInterrupt          # systemd stop: still rest the servos and turn torque off
    signal.signal(signal.SIGTERM, on_term)

    bus = Bus(args.port)
    player = MoodPlayer(bus)
    player.start()
    try:
        if args.test:
            run_keyboard(player)
        elif args.demo:
            run_demo(player)
        elif args.face:
            player.eyes = EyeLink()          # the eyes lead the head's turns
            run_face(player)
        else:
            run_mqtt(player)
    except KeyboardInterrupt:
        pass
    finally:
        player.stop()
        player.join(timeout=2)
        bus.write({**wing_pos(WING_MIN), **neck_pos(0)}, SPEED_SLOW * 2, ACC_NORMAL)
        time.sleep(1.0)
        bus.close()
        print("Servos at rest and off.")


if __name__ == "__main__":
    main()
