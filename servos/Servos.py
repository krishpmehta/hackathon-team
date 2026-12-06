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

WING_MIN = 5              # deg, rest
WING_MAX = 26             # deg, full flap
NECK_LIMIT = 45           # deg each side of centre
FOLLOW_NECK_LIMIT = NECK_LIMIT
FOLLOW_MAX_SPEED = 120    # deg/s while someone is tracked: snaps onto a visitor and keeps up with a brisk walk
FOLLOW_RETURN_SPEED = 30  # deg/s back to centre once the person has gone
FOLLOW_RATE_TAU = 0.15    # seconds of smoothing for the person's measured angular velocity
FOLLOW_DEADBAND = 0.04    # central 4 % of the camera image (about 1.4 deg): no hunting around the centre
FOLLOW_LATENCY = 0.18     # s from camera frame to servo (detection, eyes relay): x is read against the neck angle then
FOLLOW_LEAD = 0.15        # s the neck aims ahead along a moving person's path, to make up for that latency
FOLLOW_HOLD_S = 0.4       # no new reading this long: stop leading and hold where they were last seen
FOLLOW_LOST_S = 2.0       # nobody this long: back to centre
CAMERA_HALF_FOV = 34.5    # deg, OAK-D Lite colour camera (69 deg wide)

# Motion: every gesture is streamed as setpoints along a polynomial curve
# (quintic, quartic, cubic with overshoot) or a damped spring, so speed and
# acceleration change smoothly instead of the servo's own constant-acceleration ramp.
WATCH_WING_STROKE_S = 0.65  # allow the full 5–26° stroke to settle before reversing
TICK = 0.01               # s between setpoints (100 Hz)
WING_SPEED = 1.5          # wings 50 % faster than the base timings (on top of TEMPO); sad keeps 1.0
WING_VMAX = 450           # deg/s, 1.5 x the 300 deg/s the servos manage at 7.4 V; a faster curve is stretched in time
NECK_VMAX = 300           # deg/s
STREAM_SPEED = 5120       # speed register while streaming (steps/s, = WING_VMAX): never the brake
STREAM_ACC = 0            # 0 = no ramp: the servo tracks the streamed curve directly
TEMPO = 0.5               # multiply every duration and pause (lower = snappier); 0.5 = twice as fast
SAD_TEMPO = 1.0           # sad keeps its slow pace: slowness is what reads as sad
FOLLOW_W = 12.0           # rad/s, critically damped tracking spring (about 0.3 s to close most of a gap); higher hunts if the camera delay is off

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
        self.neck_deg = 0.0
        self.neck_vel = 0.0        # deg/s, for the following spring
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
        """Sleep, but stop at once if the mood changes."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if version != self.version:
                raise Interrupted
            time.sleep(0.01)

    def pause(self, seconds, version):
        self.wait(seconds * self.tempo, version)

    def pose(self, wing, neck):
        """Send one setpoint for wings and neck. Ishan's limits always apply."""
        self.wing_deg = clamp(wing, WING_MIN, WING_MAX)
        self.neck_deg = clamp(neck, -NECK_LIMIT, NECK_LIMIT)
        self.bus.write({**wing_pos(self.wing_deg), **neck_pos(self.neck_deg)}, STREAM_SPEED, STREAM_ACC)

    def tick(self, version):
        if version != self.version:
            raise Interrupted
        time.sleep(TICK)

    def wing_curve(self, curve, d_wing, d_neck):
        if curve is smooth and d_wing and not d_neck and self.mood != "sad":
            return wing_ease
        return curve

    def stretch(self, seconds, curve, d_wing=0.0, d_neck=0.0):
        """Duration of a move: as asked (times the tempo), but never faster than the servos allow."""
        rate = PEAK.get(curve) or peak_rate(curve)
        if d_wing:
            seconds /= self.wing_speed
        return max(seconds * self.tempo, rate * abs(d_wing) / WING_VMAX, rate * abs(d_neck) / NECK_VMAX, TICK)

    def move(self, v, seconds, curve=smooth, wing=None, neck=None):
        """Wings and/or neck from where they are to a target along one curve."""
        w0, n0 = self.wing_deg, self.neck_deg
        w1 = w0 if wing is None else wing
        n1 = n0 if neck is None else neck
        curve = self.wing_curve(curve, w1 - w0, n1 - n0)
        dur = self.stretch(seconds, curve, w1 - w0, n1 - n0)
        start = time.monotonic()
        while True:
            t = min(1.0, (time.monotonic() - start) / dur)
            s = curve(t)
            self.pose(w0 + (w1 - w0) * s, n0 + (n1 - n0) * s)
            if t >= 1.0:
                self.neck_vel = 0.0
                return
            self.tick(v)

    def shudder(self, v, seconds, amp, hz):
        """Wings tremble around where they are, dying away (decaying sine)."""
        centre = self.wing_deg
        dur = seconds * self.tempo
        start = time.monotonic()
        while (t := time.monotonic() - start) < dur:
            self.pose(centre + amp * math.exp(-3 * t / dur) * math.sin(2 * math.pi * hz * t), self.neck_deg)
            self.tick(v)
        self.pose(centre, self.neck_deg)

    def follow(self, goal, dt, speed_limit):
        """Move toward the tracking goal without crossing it."""
        error = goal - self.neck_deg
        if self.neck_vel * error < 0:
            self.neck_vel = 0.0
        acceleration = FOLLOW_W ** 2 * error - 2 * FOLLOW_W * self.neck_vel
        self.neck_vel = clamp(self.neck_vel + acceleration * dt, -speed_limit, speed_limit)
        step = self.neck_vel * dt
        if error == 0 or (step * error > 0 and abs(step) >= abs(error)):
            self.neck_vel = 0.0
            return goal
        return self.neck_deg + step

    def rest(self):
        self.bus.write({**wing_pos(WING_MIN), **neck_pos(0)}, SPEED_SLOW * 2, ACC_NORMAL)
        self.wing_deg, self.neck_deg, self.neck_vel = WING_MIN, 0.0, 0.0

    # -- moods --
    # Durations below are at TEMPO 1; TEMPO (0.5) halves them. Wing gestures sweep the
    # full range, WING_MIN (5 deg) to WING_MAX (26 deg).
    def angry(self, v):
        # 1. bristle: two sharp twitches, the head jerking hard left and right with them
        for side in (-12, 12):
            self.move(v, 0.08, snap_out, wing=16, neck=side)
            self.move(v, 0.10, smooth, wing=WING_MIN)
        self.move(v, 0.08, smooth, neck=0)
        self.pause(0.12, v)
        # 2. the big flap: quartic, so it speeds up all the way to the top
        self.move(v, 0.3, snap_in, wing=WING_MAX)
        # 3. shudder just under the top
        self.move(v, 0.05, smooth, wing=WING_MAX - 3)
        self.shudder(v, 0.45, amp=3, hz=7)
        # 4. slam down, again speeding up all the way, and bounce off the rest stop
        self.move(v, 0.26, snap_in, wing=WING_MIN)
        self.move(v, 0.08, snap_out, wing=13)
        self.move(v, 0.12, smooth, wing=WING_MIN)
        # 5. seething: a hard huff every few seconds, sometimes a full angry flap
        while True:
            self.pause(random.uniform(1.2, 2.5), v)
            if random.random() < 0.3:
                self.move(v, 0.25, snap_in, wing=WING_MAX, neck=random.choice((-10, 10)))
                self.move(v, 0.22, snap_in, wing=WING_MIN, neck=0)
            else:
                self.move(v, 0.07, snap_out, wing=15, neck=random.choice((-9, 9)))
                self.move(v, 0.14, smooth, wing=WING_MIN, neck=0)

    def happy(self, v):
        # four full flaps that get quicker, each with a little pop back from the top;
        # the head wiggles widely from side to side along with them
        side = random.choice((-1, 1))
        for up, down in ((0.16, 0.15), (0.14, 0.13), (0.12, 0.12), (0.11, 0.11)):
            self.move(v, up, smooth, wing=WING_MAX, neck=16 * side)
            self.move(v, 0.06, smooth, wing=WING_MAX - 4)
            self.move(v, down, smooth, wing=WING_MIN)
            side = -side
        # bouncy landing, head back to centre with an overshoot
        self.move(v, 0.12, overshoot, neck=0)
        self.move(v, 0.10, snap_out, wing=17)
        self.move(v, 0.12, smooth, wing=WING_MIN)
        self.move(v, 0.08, snap_out, wing=11)
        self.move(v, 0.10, smooth, wing=WING_MIN)
        # content: a sway now and then, sometimes with a happy double flap
        while True:
            self.pause(random.uniform(1.2, 2.2), v)
            side = random.choice((-1, 1))
            if random.random() < 0.4:
                for _ in range(2):
                    self.move(v, 0.13, smooth, wing=WING_MAX, neck=10 * side)
                    self.move(v, 0.13, smooth, wing=WING_MIN, neck=-10 * side)
                self.move(v, 0.2, overshoot, neck=0)
            else:
                self.move(v, 0.5, smooth, neck=12 * side)
                self.move(v, 0.5, smooth, neck=0)

    def idle(self, v):
        # Send one endpoint at full servo speed per wing stroke while streaming the neck separately.
        flap = (WING_MAX, WING_MIN)
        pending = list(flap)
        stroke_end = -math.inf
        wing_start = wing_target = self.wing_deg
        # Neck: aim at the person's bearing in the room. The camera turns with the head, so a
        # reading x is taken against the neck angle when the frame was shot (FOLLOW_LATENCY ago),
        # not the angle now; then the neck leads a moving person by FOLLOW_LEAD.
        aim = clamp(self.neck_deg, -FOLLOW_NECK_LIMIT, FOLLOW_NECK_LIMIT)
        history = collections.deque()    # (time, neck angle) over the last half second
        last_bearing = None
        angular_rate = 0.0
        seen_seq, last_seen, last_present = -1, -math.inf, -math.inf
        next_flap = time.monotonic() + random.uniform(1.0, 2.5) * self.tempo
        self.neck_vel = 0.0
        last = time.monotonic()
        while True:
            now = time.monotonic()
            dt, last = min(0.05, now - last), now
            history.append((now, self.neck_deg))
            while len(history) > 2 and history[1][0] <= now - 0.5:
                history.popleft()
            x = self.target_x
            if x is not None:
                last_present = now
            if self.target_seq != seen_seq:
                seen_seq = self.target_seq
                if x is not None:
                    if now - last_seen > 1.5 and not pending and now >= stroke_end:
                        pending.extend(flap)
                    shot = now - FOLLOW_LATENCY
                    neck_then = next((n for t, n in reversed(history) if t <= shot), history[0][1])
                    bearing = neck_then + x * CAMERA_HALF_FOV
                    elapsed = now - last_seen
                    if last_bearing is None or elapsed > FOLLOW_HOLD_S:
                        angular_rate = 0.0
                    elif elapsed > 0:
                        rate = clamp((bearing - last_bearing) / elapsed, -FOLLOW_MAX_SPEED, FOLLOW_MAX_SPEED)
                        angular_rate += (1 - math.exp(-elapsed / FOLLOW_RATE_TAU)) * (rate - angular_rate)
                    last_bearing = bearing
                    last_seen = now
                    offset = math.copysign(max(0.0, abs(x) - FOLLOW_DEADBAND), x)
                    aim = neck_then + offset * CAMERA_HALF_FOV
            if now - last_present >= FOLLOW_LOST_S:
                goal, speed_limit = 0.0, FOLLOW_RETURN_SPEED          # gone: settle back to centre
                last_bearing, angular_rate = None, 0.0
            elif now - last_seen > FOLLOW_HOLD_S:
                goal, speed_limit = aim, FOLLOW_MAX_SPEED             # brief dropout: hold where they were
                last_bearing, angular_rate = None, 0.0
            else:
                goal, speed_limit = aim + angular_rate * FOLLOW_LEAD, FOLLOW_MAX_SPEED
            goal = clamp(goal, -FOLLOW_NECK_LIMIT, FOLLOW_NECK_LIMIT)
            if now >= next_flap:
                if not pending and now >= stroke_end:
                    pending.extend(flap)
                next_flap = now + random.uniform(4.0, 8.0) * self.tempo

            progress = clamp(1 - (stroke_end - now) / WATCH_WING_STROKE_S, 0.0, 1.0)
            self.wing_deg = wing_start + (wing_target - wing_start) * progress
            if pending and now >= stroke_end:
                wing_start, wing_target = self.wing_deg, pending.pop(0)
                self.bus.write(wing_pos(wing_target), STREAM_SPEED, STREAM_ACC)
                stroke_end = now + WATCH_WING_STROKE_S

            self.neck_deg = clamp(self.follow(goal, dt, speed_limit), -NECK_LIMIT, NECK_LIMIT)
            self.bus.write(neck_pos(self.neck_deg), STREAM_SPEED, STREAM_ACC)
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
                there = random.uniform(20, 40) * (-1 if self.neck_deg > 0 else 1)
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
