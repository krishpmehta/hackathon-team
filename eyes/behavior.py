"""Decide where the eyes look and how the lids sit. Pure logic with an injected clock.

Priority: drive -> pat -> phone -> voice -> greeting/tracking -> idle. A "drive"
event comes from the head daemon's mood state machine (head/moods.py), which sets
the expression and gaze in step with the head; it expires within 0.5 s unless renewed. While the owl speaks,
the reply's mood (from the voice app) shapes the speaking pose. Every situation
expires on its own, so when a higher one ends the next still-active one shows,
and a vanished producer lets the eyes settle back to idle.
"""
import math
import random

from render import Pose

# Target poses: design defaults, tune freely.
POSES = {
    "idle":      Pose(upper=0.18),
    "greet":     Pose(upper=-0.06, pupil=0.75),
    "attentive": Pose(upper=0.25, pupil=0.96, squint=0.38),  # tracking: both lids narrow
    "angry":     Pose(upper=0.34, tilt=0.62, pupil=0.85, squint=0.65, red=1.0),   # phone: squint from above and below
    "happy":     Pose(upper=0.05, lower=0.85),
    "listening": Pose(upper=0.0, pupil=1.1),
    "thinking":  Pose(upper=0.38, gx=0.7, gy=-0.1),
    "speaking":  Pose(upper=0.1),
}
# Speaking poses per reply mood: milder than the pat smile and the phone glare.
MOOD_POSES = {
    "happy":   Pose(upper=0.06, lower=0.5),
    "curious": Pose(upper=-0.04, gy=-0.15, pupil=1.2),
    "annoyed": Pose(upper=0.3, tilt=0.38, pupil=0.9),
    "sad":     Pose(upper=0.32, tilt=-0.45, gy=0.35),
    "neutral": POSES["speaking"],
}
# Lucy's moods, driven by the head daemon. Gaze comes with each event.
DRIVE_POSES = {
    "angry":   Pose(upper=0.4, tilt=0.75, pupil=0.8, squint=0.65, red=1.0),   # squinting, inner corners down
    "excited": Pose(upper=-0.1, lower=0.55, pupil=1.2, sparkle=1.0),   # wide, happily curved, sparkling
    "focused": POSES["attentive"],                        # same two-lid tracking squint
}
DRIVE_STALE_S = 0.5
EXCITED_PULSE = (0.15, 1.6)   # excited pupils grow and shrink by this share, this many times a second
HAPPY_BLINK_S = 0.3
NO_AUTO_BLINK = ("happy", "angry", "greet", "drive angry", "drive excited")
MOOD_TTL = 30.0
MOOD_LINGER_S = 2.5       # the mood stays briefly after the reply ends
# How quickly each mode's pose is reached (1/s); higher is snappier.
SPEED = {"happy": 14, "angry": 12, "greet": 16, "idle": 4,
         "drive angry": 12, "drive excited": 14, "drive focused": 12}
DEFAULT_SPEED = 9

PAT_S = 1.5
PHONE_STALE_S = 1.5
PERSON_STALE_S = 2.0
GREET_S = 1.0
REGREET_S = 20.0
TRACK_GAIN = 1.4          # gaze units per unit of person offset: the eyes point at the person, and as
                          # the neck turns toward them the offset (camera on the head) shrinks back to 0
VOICE_TTL = {"listening": 62.0, "thinking": 120.0, "speaking": 20.0}
BLINK_S = 0.18
SLOW_BLINK_S = 0.6
GLANCE_PAUSE = (1.8, 4.2)
GLANCE_HOLD = (0.45, 0.95)
RIGHT_GLANCE_CHANCE = 0.78
RIGHT_GLANCE_REACH = (1.65, 1.95)
LEFT_GLANCE_REACH = (1.3, 1.6)

HEAD_LEAD_GAIN = 0.75      # gaze per camera half-width (34.5 deg) the head still has to turn; the same
                          # direction and scale as following a person (SIMPLE_TRACK_GAIN)
HEAD_LEAD_MIN = 1.5       # deg: smaller leads leave the gaze to the face's own rules
HEAD_LEAD_STALE_S = 0.3   # no word from the servos this long: ignore the lead
HEAD_HALF_FOV = 34.5      # deg, the camera's half width, as in servos/Servos.py
GAZE_W = 11.0             # rad/s: the gaze moves on a critically damped spring, so glances, following
                          # and expression changes glide in and settle without a jump or a wobble
SIMPLE_TRACK_GAIN = 0.75
SIMPLE_GLANCE_PAUSE = (4.0, 7.0)
SIMPLE_GLANCE_REACH = (0.12, 0.24)


class Behavior:
    def __init__(self, now=0.0, rng=None, *, simple=False):
        self.simple = simple
        self.close_until = -1.0
        self.rng = rng or random.Random()
        self.pose = Pose(**vars(POSES["idle"]))
        self.gaze_vel = (0.0, 0.0)    # gaze speed, for the spring that moves the eyes
        self.head_lead, self.head_until = 0.0, -1.0   # degrees the head still has to turn (servos)
        self.mode = "idle"
        self.last = now
        self.pat_until = -1.0
        self.drive, self.drive_until = None, -1.0   # (mood, gx, gy) from the head daemon
        self.phone_until = -1.0
        self.voice = None            # (state, start, until)
        self.voice_next = None       # a delayed voice state, e.g. speaking when playback starts
        self.mood = None             # (name, until) for the current reply
        self.person_until = -1.0
        self.person = (0.0, 0.0)
        self.person_seq = 0          # counts camera readings, so the servos can tell a new one from a repeat
        self.greet_until = -1.0
        self.last_greet = -math.inf
        self.blink_start, self.blink_len = -1.0, BLINK_S
        self.next_blink = now + self.rng.uniform(2.5, 6.5)
        self.glance = None           # (until, gx)
        self.next_glance = None

    # Events ---------------------------------------------------------------
    def handle(self, event, now):
        kind = event.get("type")
        if kind == "head":                                # the servos: how far the head still turns
            try:
                self.head_lead, self.head_until = float(event.get("lead", 0.0)), now + HEAD_LEAD_STALE_S
            except (TypeError, ValueError):
                pass
            return
        if self.simple and kind not in ("person", "phone", "close", "wave"):
            return
        if kind in ("close", "wave"):
            self.close_until = now + _secs(event, "for_s", 4.0)
        elif kind == "drive":
            mood = event.get("mood")
            if mood not in DRIVE_POSES:
                self.drive_until = -1.0                   # "none": back to the eyes' own rules
                return
            self.drive = (mood, _clamp(event.get("gx", 0.0)), _clamp(event.get("gy", 0.0)))
            self.drive_until = now + _secs(event, "for_s", DRIVE_STALE_S)
            if event.get("blink"):
                self._blink(now, HAPPY_BLINK_S)
        elif kind == "pat":
            self.pat_until = now + _secs(event, "for_s", PAT_S)
        elif kind == "phone":
            seen = event.get("seen", True)
            self.phone_until = now + _secs(event, "for_s", PHONE_STALE_S) if seen else -1.0
        elif kind == "person":
            if not event.get("present", True):
                self.person_until = -1.0
                return
            if now >= self.person_until and now - self.last_greet >= REGREET_S:
                self.greet_until = now + GREET_S
                self.last_greet = now
            self.person_until = now + _secs(event, "for_s", PERSON_STALE_S)
            self.person = (_clamp(event.get("x", 0.0)), _clamp(event.get("y", 0.0)))
            self.person_seq += 1
        elif kind == "mood":
            if event.get("mood") in MOOD_POSES:
                self.mood = (event["mood"], now + _secs(event, "for_s", MOOD_TTL))
        elif kind == "voice":
            state = event.get("state")
            if state in ("listening", "thinking"):
                self.mood = None                       # a new turn has no mood yet
            if state == "idle":
                self.voice = self.voice_next = None
                if self.mood:
                    self.mood = (self.mood[0], min(self.mood[1], now + MOOD_LINGER_S))
            elif state in VOICE_TTL:
                start = now + _secs(event, "delay_s", 0.0)
                until = start + _secs(event, "for_s", VOICE_TTL[state])
                if start > now:
                    self.voice_next = (state, start, until)
                else:
                    self.voice, self.voice_next = (state, now, until), None

    # Selection ------------------------------------------------------------
    def situation(self, now):
        """Name of the highest-priority active situation and its target pose."""
        if self.simple:
            if now < self.phone_until:
                mode, pose = "angry", POSES["angry"]
            elif now < self.close_until:
                mode, pose = "drive excited", DRIVE_POSES["excited"]
            elif now < self.person_until:
                mode, pose = "tracking", POSES["attentive"]
            else:
                return "idle", POSES["idle"]
            if now < self.person_until:
                gx, gy = self.person
                # A visitor on Lucy's right appears on the left of her front-facing displays.
                pose = _with(pose, gx=-SIMPLE_TRACK_GAIN * gx, gy=TRACK_GAIN * gy)
            return mode, pose
        if self.voice_next and now >= self.voice_next[1]:
            self.voice, self.voice_next = self.voice_next, None
        if self.voice and now >= self.voice[2]:
            self.voice = None
        if self.mood and now >= self.mood[1]:
            self.mood = None
        if now < self.drive_until:
            mood, gx, gy = self.drive
            return "drive " + mood, _with(DRIVE_POSES[mood], gx=gx, gy=gy)
        # Every pose below keeps its expression but looks at the person, if one is seen.
        if now < self.pat_until:
            return "happy", self._at_person(now, POSES["happy"])
        if now < self.phone_until:
            return "angry", self._at_person(now, POSES["angry"])    # direct stare at the person
        if now < self.close_until:
            return "drive excited", self._at_person(now, DRIVE_POSES["excited"])
        if self.voice:
            if self.voice[0] == "speaking" and self.mood:
                return "speaking " + self.mood[0], self._at_person(now, MOOD_POSES[self.mood[0]])
            return self.voice[0], self._at_person(now, POSES[self.voice[0]])
        if self.mood:
            return "after " + self.mood[0], self._at_person(now, MOOD_POSES[self.mood[0]])
        if now < self.person_until:
            greeting = now < self.greet_until
            return ("greet" if greeting else "tracking",
                    self._at_person(now, POSES["greet" if greeting else "attentive"]))
        return "idle", POSES["idle"]

    def _at_person(self, now, pose):
        """The same pose, gazing at the person while one is seen (else unchanged)."""
        if now >= self.person_until:
            return pose
        gx, gy = self.person
        return _with(pose, gx=-SIMPLE_TRACK_GAIN * gx, gy=TRACK_GAIN * gy)   # mirrored, as on the robot

    def _with_glance(self, now, mode, target):
        """Overlay a short sideways look on the current active expression."""
        if self.simple:
            glance_allowed = mode == "idle"
        else:
            glance_allowed = (mode not in ("idle", "angry", "drive angry")
                              and now >= self.phone_until and now >= self.person_until)
        if not glance_allowed:
            self.glance = self.next_glance = None
            return target
        if self.glance and now >= self.glance[0]:
            self.glance = self.next_glance = None
        if self.next_glance is None:
            self.next_glance = now + self.rng.uniform(*(SIMPLE_GLANCE_PAUSE if self.simple else GLANCE_PAUSE))
        if self.glance is None and now >= self.next_glance:
            until = now + self.rng.uniform(*GLANCE_HOLD)
            if self.simple:
                offset = self.rng.uniform(*SIMPLE_GLANCE_REACH) * self.rng.choice((-1, 1))
            elif self.rng.random() < RIGHT_GLANCE_CHANCE:
                offset = self.rng.uniform(*RIGHT_GLANCE_REACH)
            else:
                offset = -self.rng.uniform(*LEFT_GLANCE_REACH)
            self.glance = (until, offset)
        if not self.glance:
            return target
        offset = self.glance[1]
        return _with(target, gx=target.gx + offset if self.simple else offset)

    # Animation ------------------------------------------------------------
    def update(self, now):
        dt = max(0.0, min(0.25, now - self.last))
        self.last = now
        mode, target = self.situation(now)
        if mode != self.mode:
            if self.mode == "happy":
                self._blink(now, SLOW_BLINK_S)               # reopen from the pat with a slow blink
            self.mode = mode
        target = self._with_glance(now, mode, target)
        if now < self.head_until and abs(self.head_lead) > HEAD_LEAD_MIN:
            # The eyes go first: they look where the head is turning, and come back to centre
            # as it arrives, like a real head.
            target = _with(target, gx=_clamp(-HEAD_LEAD_GAIN * self.head_lead / HEAD_HALF_FOV))
        alpha = 1 - math.exp(-dt * SPEED.get(mode, DEFAULT_SPEED))
        pose = self.pose.eased(target, alpha)
        # Gaze: a critically damped spring (position and speed), so the eyes never jump with a
        # camera reading or a glance. Sub-stepped so it stays exact at any frame rate.
        gx, gy = self.pose.gx, self.pose.gy
        vx, vy = self.gaze_vel
        steps = max(1, math.ceil(dt / 0.02))
        h = dt / steps
        for _ in range(steps):
            vx += h * (GAZE_W * GAZE_W * (target.gx - gx) - 2 * GAZE_W * vx)
            vy += h * (GAZE_W * GAZE_W * (target.gy - gy) - 2 * GAZE_W * vy)
            gx, gy = gx + h * vx, gy + h * vy
        self.gaze_vel = (vx, vy)
        self.pose = _with(pose, gx=gx, gy=gy)

        if now >= self.next_blink:
            if mode not in NO_AUTO_BLINK:                  # hold the stare and the smile
                self._blink(now, BLINK_S)
                if self.rng.random() < 0.1:
                    self.next_blink = now + BLINK_S + 0.12
                    return self._blinked(now)
            self.next_blink = now + self.rng.uniform(2.5, 6.5)
        return self._blinked(now)

    def _blink(self, now, length):
        self.blink_start, self.blink_len = now, length

    def _blinked(self, now):
        pose = self.pose
        if self.mode == "drive excited":                    # pulsing pupils
            share, hz = EXCITED_PULSE
            pose = _with(pose, pupil=pose.pupil * (1 + share * math.sin(2 * math.pi * hz * now)))
        t = (now - self.blink_start) / self.blink_len
        if not 0 <= t < 1:
            return pose
        closed = 1 - abs(2 * t - 1)                         # close then reopen
        return _with(pose, upper=pose.upper + (1.0 - pose.upper) * closed)


def _secs(event, key, default, longest=300.0):
    """A duration from an event, bounded so a bad value cannot pin a state."""
    try:
        value = float(event.get(key, default))
    except (TypeError, ValueError):
        return default
    return min(longest, max(0.0, value)) if math.isfinite(value) else default


def _clamp(value, lo=-1.0, hi=1.0):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(lo, min(hi, value)) if math.isfinite(value) else 0.0


def _with(pose, **changes):
    values = dict(vars(pose))
    values.update(changes)
    return Pose(**values)
