"""Lucy's moods: one state machine that decides head angles and eyes together.

Pure logic with an injected clock, like eyes/behavior.py. headd.py calls step()
every tick; the head angles go through motion.py (limits, smoothing) and the eye
part goes to the eye daemon as a "drive" event. Because both come from the same
step(), the eyes stay in sync with the head.

Moods: neutral, angry, excited, focused. A mood holds until another is set.
Conventions: pan + turns toward the camera image's right (person x > 0), tilt +
looks up. Eye gaze gx/gy use the eye daemon's -1..1 (display left/up is -1).
"""
from dataclasses import dataclass
import math
import random

MOODS = ("neutral", "angry", "excited", "focused")
RAMP_S = 0.5                 # each mood fades its motion in, so switching never jerks

# Angry: head lowered into a glare, short frustrated shakes in bursts.
ANGRY_TILT = -6.0
ANGRY_SHAKE_DEG, ANGRY_SHAKE_HZ, ANGRY_BURST_S = 7.0, 2.6, 0.9
ANGRY_PAUSE_S = (0.6, 1.4)
ANGRY_DIP = 2.5              # the head dips further while shaking

# Excited: side-to-side turns, quick bobbing, now and then a wiggle, happy blinks.
EXCITED_TILT = 4.0
SWAY_DEG, SWAY_HZ = 14.0, 0.6
BOB_DEG, BOB_HZ = 5.0, 2.2
WIGGLE_DEG, WIGGLE_HZ, WIGGLE_S = 3.5, 3.5, 0.6
WIGGLE_EVERY = (4.0, 7.0)
HAPPY_BLINK_EVERY = (1.8, 3.5)

# Focused: follow the person. All tunable on the robot.
X_DEADBAND, Y_DEADBAND = 0.07, 0.15   # ignore small offsets: no jitter around centre
PAN_GAIN, TILT_GAIN = 0.7, 0.5        # share of the measured offset corrected per sighting
FOCUS_DPS = 90.0                      # calm turning speed while following
RETURN_DPS = 25.0                     # slower drift back to neutral after losing the person
FILTER_S = 0.12                       # smoothing time constant for person positions
LOST_S = 0.6                          # no sighting for this long: person is out of view
HOLD_S = 2.5                          # keep looking at the last spot this long before returning
EYE_GAIN = 0.8                        # eyes lead the head toward the person


@dataclass
class Output:
    pan: float
    tilt: float
    eyes: dict = None        # eye "drive" event, None in neutral (eyes run their own rules)
    blink: bool = False      # one happy blink, sent once


class MoodEngine:
    def __init__(self, camera, now=0.0, rng=None):
        self.cam = camera
        self.rng = rng or random.Random()
        self.mood, self.since, self.last = "neutral", now, now
        # Person, filtered; seen is the time of the last sighting.
        self.px = self.py = 0.0
        self.seen = -math.inf
        # Focused: where the person is (head angles), and the slewed target sent on.
        self.focus = [0.0, 0.0]
        self.aim = [0.0, 0.0]
        self.gaze = [0.0, 0.0]
        self._reset_timers(now)

    def _reset_timers(self, now):
        self.burst = (-1.0, -1.0)
        self.next_burst = now + 0.3
        self.next_blink = now + self.rng.uniform(*HAPPY_BLINK_EVERY)
        self.wiggle_at = -1.0
        self.next_wiggle = now + self.rng.uniform(*WIGGLE_EVERY)

    # Events -------------------------------------------------------------------
    def set_mood(self, mood, now, head=(0.0, 0.0)):
        if mood not in MOODS:
            return False
        if mood != self.mood:
            self.mood, self.since = mood, now
            self._reset_timers(now)
            if mood == "focused":
                self.aim = list(head)                     # start following from where the head is
                if now - self.seen >= HOLD_S:
                    self.focus = list(head)
        return True

    def handle(self, event, now, head=(0.0, 0.0)):
        kind = event.get("type")
        if kind == "robot_mood":
            self.set_mood(event.get("mood"), now, head)
        elif kind == "person":
            if not event.get("present", True):
                self.seen = min(self.seen, now - LOST_S)  # out of view now; the hold still applies
                return
            self._sighting(_clamp(event.get("x", 0.0)), _clamp(event.get("y", 0.0)), now, head)

    def _sighting(self, x, y, now, head):
        gap = now - self.seen
        if gap >= LOST_S:
            self.px, self.py = x, y
        else:
            a = 1 - math.exp(-gap / FILTER_S)
            self.px += (x - self.px) * a
            self.py += (y - self.py) * a
        self.seen = now
        sx, sy = self.cam.get("x_sign", 1), self.cam.get("y_sign", 1)
        off_pan = sx * self.px * self.cam["hfov_deg"] / 2
        off_tilt = -sy * self.py * self.cam["vfov_deg"] / 2
        if self.cam.get("on_head", True):
            # The camera turns with the head: the offset is relative to the current heading.
            if abs(self.px) > X_DEADBAND:
                self.focus[0] = head[0] + PAN_GAIN * off_pan
            if abs(self.py) > Y_DEADBAND:
                self.focus[1] = head[1] + TILT_GAIN * off_tilt
        else:
            # Fixed camera: the offset is an absolute direction.
            if abs(off_pan - self.focus[0]) > X_DEADBAND * self.cam["hfov_deg"] / 2:
                self.focus[0] = off_pan
            off_tilt *= TILT_GAIN                         # nod only part of the way
            if abs(off_tilt - self.focus[1]) > TILT_GAIN * Y_DEADBAND * self.cam["vfov_deg"] / 2:
                self.focus[1] = off_tilt
        self.gaze = [EYE_GAIN * self.px, EYE_GAIN * self.py]

    # Output ---------------------------------------------------------------------
    def step(self, now, head=(0.0, 0.0)):
        dt = max(0.0, min(0.25, now - self.last))
        self.last = now
        t = now - self.since
        ramp = min(1.0, t / RAMP_S)
        return getattr(self, "_" + self.mood)(now, t, ramp, dt, head)

    def _neutral(self, now, t, ramp, dt, head):
        return Output(0.0, 0.0)

    def _angry(self, now, t, ramp, dt, head):
        start, end = self.burst
        if now >= end and now >= self.next_burst:
            start, end = self.burst = (now, now + ANGRY_BURST_S)
            self.next_burst = end + self.rng.uniform(*ANGRY_PAUSE_S)
        pan, tilt = 0.0, ANGRY_TILT
        if start <= now < end:
            env = math.sin(math.pi * (now - start) / ANGRY_BURST_S) * ramp
            pan = ANGRY_SHAKE_DEG * env * math.sin(2 * math.pi * ANGRY_SHAKE_HZ * (now - start))
            tilt -= ANGRY_DIP * env
        # The eyes counter the shake a little, so the glare stays locked on you.
        eyes = {"type": "drive", "mood": "angry", "gx": round(-pan / 30, 3), "gy": -0.1}
        return Output(pan, tilt, eyes)

    def _excited(self, now, t, ramp, dt, head):
        phase = 2 * math.pi * SWAY_HZ * t
        pan = SWAY_DEG * math.sin(phase) * ramp
        tilt = EXCITED_TILT * ramp + BOB_DEG * math.sin(2 * math.pi * BOB_HZ * t) * ramp
        if now >= self.next_wiggle:
            self.wiggle_at = now
            self.next_wiggle = now + WIGGLE_S + self.rng.uniform(*WIGGLE_EVERY)
        w = now - self.wiggle_at
        if 0 <= w < WIGGLE_S:
            pan += WIGGLE_DEG * math.sin(math.pi * w / WIGGLE_S) * math.sin(2 * math.pi * WIGGLE_HZ * w)
        blink = now >= self.next_blink
        if blink:
            self.next_blink = now + self.rng.uniform(*HAPPY_BLINK_EVERY)
        # The eyes lead the turn slightly, so they look where the head is going.
        eyes = {"type": "drive", "mood": "excited", "gx": round(0.45 * math.sin(phase + 0.6) * ramp, 3), "gy": -0.2}
        if blink:
            eyes["blink"] = True
        return Output(pan, tilt, eyes, blink)

    def _focused(self, now, t, ramp, dt, head):
        away = now - self.seen
        if away >= HOLD_S:                                # gone: drift calmly back to neutral
            goal, speed = (0.0, 0.0), RETURN_DPS
            self.focus = [0.0, 0.0]
            self.gaze = [g * math.exp(-dt / 0.4) for g in self.gaze]
        else:                                             # seen, or briefly lost: hold the last spot
            goal, speed = self.focus, FOCUS_DPS
        for i in (0, 1):
            step = speed * dt
            self.aim[i] += max(-step, min(step, goal[i] - self.aim[i]))
        eyes = {"type": "drive", "mood": "focused", "gx": round(self.gaze[0], 3), "gy": round(self.gaze[1], 3)}
        return Output(self.aim[0], self.aim[1], eyes)


def _clamp(value, lo=-1.0, hi=1.0):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(lo, min(hi, value)) if math.isfinite(value) else 0.0
