"""Smooth, limited head motion: every move passes through here before the servos.

Each axis follows its target with feed-forward of the target's own velocity plus
a braking-limited correction, so it tracks a shake or a bob closely, never
exceeds the configured angle, speed or acceleration, and can be redirected at
any tick without a jerk (position and velocity stay continuous).
"""
import math

KP = 20.0          # 1/s: how hard an axis closes the remaining gap


class Axis:
    def __init__(self, cfg, pos=0.0):
        self.lo, self.hi = float(cfg["min_deg"]), float(cfg["max_deg"])
        self.vmax = float(cfg["max_speed_dps"])
        self.amax = float(cfg["max_accel_dps2"])
        self.pos = min(self.hi, max(self.lo, pos))
        self.vel = 0.0
        self.last_target = None

    def step(self, target, dt):
        if dt <= 0:
            return self.pos
        target = min(self.hi, max(self.lo, target))
        ff = 0.0 if self.last_target is None else (target - self.last_target) / dt
        self.last_target = target
        err = target - self.pos
        fb = math.copysign(min(KP * abs(err), math.sqrt(2 * self.amax * abs(err))), err)
        want = max(-self.vmax, min(self.vmax, ff + fb))
        # Brake in time for the end stops: the fastest speed v that still stops within
        # the room left after this tick's travel, v*dt + v^2/(2a) <= room.
        room = max(0.0, (self.hi - self.pos) if want > 0 else (self.pos - self.lo))
        a_dt = self.amax * dt
        stop_v = -a_dt + math.sqrt(a_dt * a_dt + 2 * self.amax * room)
        want = math.copysign(min(abs(want), stop_v), want)
        dv = max(-self.amax * dt, min(self.amax * dt, want - self.vel))
        self.vel += dv
        self.pos += self.vel * dt
        if not self.lo <= self.pos <= self.hi:
            self.pos = min(self.hi, max(self.lo, self.pos))
            self.vel = 0.0
        return self.pos


class Head:
    """Pan and tilt in degrees; converts to servo steps for the bus."""
    AXES = ("pan", "tilt")

    def __init__(self, cfg, start=None):
        self.cfg = cfg
        start = start or {}
        self.axes = {n: Axis(cfg["axes"][n], start.get(n, 0.0)) for n in self.AXES}

    @property
    def pan(self):
        return self.axes["pan"].pos

    @property
    def tilt(self):
        return self.axes["tilt"].pos

    def step(self, pan, tilt, dt):
        self.axes["pan"].step(pan, dt)
        self.axes["tilt"].step(tilt, dt)

    def to_steps(self, name, deg):
        a = self.cfg["axes"][name]
        sign = -1 if a.get("invert") else 1
        return a.get("center", 2048) + sign * deg * 4096 / 360

    def from_steps(self, name, steps):
        a = self.cfg["axes"][name]
        sign = -1 if a.get("invert") else 1
        return sign * (steps - a.get("center", 2048)) * 360 / 4096

    def goals(self):
        """Rows for servo.sync_goal_packet(): position plus the configured speed/accel caps."""
        from servo import goal_params
        rows = []
        for n in self.AXES:
            a = self.cfg["axes"][n]
            rows.append(goal_params(a["id"], self.to_steps(n, self.axes[n].pos),
                                    a["max_speed_dps"], a["max_accel_dps2"]))
        return rows
