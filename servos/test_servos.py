"""Tests for the face -> servo mood link. No servos needed.

    python3 -m unittest discover -s servos -v      (from the repository root; needs Pillow for the eyes)
"""
import json
import math
import os
import socket
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "eyes"))

# Servos.py imports the Feetech SDK at the top; the tests never touch the bus.
sys.modules.setdefault("scservo_sdk", types.SimpleNamespace(
    PortHandler=None, PacketHandler=None, GroupSyncWrite=None, COMM_SUCCESS=0))

import Servos                       # noqa: E402
from behavior import Behavior       # noqa: E402
import eyesd                        # noqa: E402


class FakePlayer:
    def __init__(self):
        self.moods, self.targets = [], []

    def set_mood(self, mood):
        self.moods.append(mood)

    def set_target(self, x, seq=None):
        self.targets.append(None if x is None else float(x))


class FaceMood(unittest.TestCase):
    def test_every_mapping_is_a_servo_mood(self):
        for table in (Servos.FACE_MOODS, Servos.REPLY_MOODS, Servos.DRIVE_MOODS):
            for mood in table.values():
                self.assertIn(mood, Servos.MOODS)

    def test_emotions_match(self):
        cases = {
            "idle": "idle",                                           # nobody there
            "happy": "happy", "speaking happy": "happy", "after happy": "happy", "drive excited": "idle",
            "angry": "idle", "speaking annoyed": "angry", "after annoyed": "angry", "drive angry": "angry",
            # the null state: everything else
            "greet": "idle", "tracking": "idle", "listening": "idle", "thinking": "idle", "speaking": "idle",
            "speaking sad": "idle", "speaking curious": "idle", "after neutral": "idle", "drive focused": "idle",
            "something new": "idle", "": "idle", None: "idle",
        }
        for mode, mood in cases.items():
            self.assertEqual(Servos.face_mood(mode), mood, mode)

    def test_four_states_and_aliases(self):
        self.assertEqual(set(Servos.MOODS), {"happy", "angry", "sad", "idle"})
        p = Servos.MoodPlayer(RecordingBus())
        p.set_mood("excited")
        self.assertEqual(p.mood, "happy")
        p.set_mood("focused")
        self.assertEqual(p.mood, "idle")

    def test_eye_situations_map(self):
        """Drive the real eye logic through each situation and map what it shows."""
        b = Behavior(now=0.0)
        t = [0.0]

        def show(event=None, dt=0.05):
            if event:
                b.handle(event, t[0])
            t[0] += dt
            b.update(t[0])
            return Servos.face_mood(b.mode)

        self.assertEqual(show(), "idle")                                                    # nobody
        self.assertEqual(show({"type": "person", "present": True, "x": 0.4}), "idle")      # greet
        self.assertEqual(show(dt=1.5), "idle")                                            # tracking
        self.assertEqual(show({"type": "phone", "seen": True}), "idle")
        self.assertEqual(show({"type": "pat"}), "happy")
        self.assertEqual(show({"type": "drive", "mood": "excited"}), "idle")
        self.assertEqual(show({"type": "drive", "mood": "none"}), "happy")                 # pat still on
        self.assertEqual(show(dt=2.5), "idle")                                             # all expired

    def test_face_event_carries_person_x(self):
        b = Behavior(now=0.0)
        b.handle({"type": "person", "present": True, "x": -0.3}, 0.0)
        b.update(0.1)
        self.assertEqual(eyesd.face_event(b, 0.1)["x"], -0.3)
        self.assertIsNone(eyesd.face_event(b, 5.0)["x"])                                  # person gone


class RecordingBus:
    """Stands in for the servo board and keeps every setpoint in degrees."""

    def __init__(self):
        self.log = []                                  # (time, wing deg, neck deg)
        self.packets = []
        self.positions = dict(Servos.ZERO)

    def write(self, positions, speed, acc):
        self.packets.append((dict(positions), speed, acc))
        self.positions.update(positions)
        positions = self.positions
        wing = (positions[Servos.LEFT_WING] - Servos.ZERO[Servos.LEFT_WING]) / Servos.STEPS_PER_DEG
        right = Servos.RIGHT_WING_DIR * (positions[Servos.RIGHT_WING] - Servos.ZERO[Servos.RIGHT_WING]) / Servos.STEPS_PER_DEG
        neck = Servos.NECK_DIR * (positions[Servos.NECK] - Servos.ZERO[Servos.NECK]) / Servos.STEPS_PER_DEG
        assert abs(wing - right) < 0.2, "wings out of step"
        self.log.append((time.monotonic(), wing, neck))


class Motion(unittest.TestCase):
    def test_quintic_meets_both_ends_and_hands_over_smoothly(self):
        q = Servos.Quintic(0.0, 1.0, 20.0, -300.0, 30.0, 0.0, 0.4, a1=-500.0)
        for got, want in zip(q.at(0.0), (1.0, 20.0, -300.0)):
            self.assertAlmostEqual(got, want, places=6)
        for got, want in zip(q.at(0.4), (30.0, 0.0, -500.0)):
            self.assertAlmostEqual(got, want, places=4)
        settle = q.settled()                       # takes over exactly where the stroke ended
        for got, want in zip(settle.at(0.4), (30.0, 0.0, -500.0)):
            self.assertAlmostEqual(got, want, places=4)
        self.assertEqual(settle.at(1.0)[:2], (30.0, 0.0))

    def test_replanned_stroke_keeps_position_velocity_and_acceleration(self):
        with patch.object(Servos.time, "monotonic", return_value=0.0) as clock:
            player = Servos.MoodPlayer(RecordingBus())
            player.flap_to(Servos.WING_MAX, 0.5)
            clock.return_value = 0.2
            before = player.wing_path.at(0.2)
            player.flap_to(Servos.WING_MIN, 0.5)
            self.assertEqual(player.wing_path.at(0.2), before)

    def test_strokes_never_outrun_the_servo(self):
        player = Servos.MoodPlayer(RecordingBus())
        player.flap_to(Servos.WING_MAX, 0.05)                      # far too short: gets stretched
        now = time.monotonic()
        peak = max(abs(player.wing_path.at(now + k * 0.005)[1]) for k in range(60))
        self.assertLessEqual(peak, Servos.WING_VMAX * 1.06)

    def test_curves(self):
        for curve in (Servos.smooth, Servos.snap_in, Servos.snap_out, Servos.overshoot):
            self.assertAlmostEqual(curve(0.0), 0.0, places=6)
            self.assertAlmostEqual(curve(1.0), 1.0, places=6)
        self.assertGreater(max(Servos.overshoot(i / 100) for i in range(101)), 1.03)   # passes the target
        self.assertAlmostEqual(Servos.PEAK[Servos.smooth], 1.875, places=2)            # quintic peak speed

    def play(self, mood, seconds, target=None):
        bus = RecordingBus()
        p = Servos.MoodPlayer(bus)
        p.mood = mood
        p.start()
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if target is not None:
                p.set_target(target)
            time.sleep(0.1)
        p.stop()
        p.join(1)
        return bus.log[1:]                              # skip the slow move to rest

    def check(self, log, neck_limit=Servos.NECK_LIMIT, *, streamed_wings=True):
        self.assertGreater(len(log), 20)
        speeds = []
        for (t0, w0, n0), (t1, w1, n1) in zip(log, log[1:]):
            dt = max(t1 - t0, Servos.TICK)              # setpoints arrive at least a tick apart
            speeds.append((abs(w1 - w0) / dt, abs(n1 - n0) / dt))
        for _, w, n in log:
            self.assertGreaterEqual(w, Servos.WING_MIN - 1e-6)
            self.assertLessEqual(w, Servos.WING_MAX + 1e-6)
            self.assertLessEqual(abs(n), neck_limit + 1e-6)
        if streamed_wings:
            self.assertLessEqual(max(s[0] for s in speeds), Servos.WING_VMAX * 1.1)
        self.assertLessEqual(max(s[1] for s in speeds), Servos.NECK_VMAX * 1.25)   # wing writes between neck steps shorten the measured gap
        return speeds

    def test_angry(self):
        log = self.play("angry", 3.0)                   # the full beat lands after the puff
        self.check(log)
        self.assertGreater(max(w for _, w, _ in log), 23)                 # the big flap happened

    def test_happy(self):
        log = self.play("happy", 2.0)
        self.check(log)
        tops = sum(1 for a, b, c in zip(log, log[1:], log[2:]) if b[1] >= Servos.WING_MAX - 0.5 and b[1] >= a[1] and b[1] >= c[1])
        self.assertGreaterEqual(tops, 3)                                  # three flaps

    def test_watching_beats_the_wings_through_the_full_range_smoothly(self):
        log = self.play("idle", 1.6)
        wings = [w for _, w, _ in log]
        self.assertGreater(max(wings), Servos.WING_MAX - 1)
        self.assertLess(min(wings[len(wings) // 2:]), Servos.WING_MIN + 1)
        self.check(log)

    def test_idle_follows(self):
        log = self.play("idle", 2.0, target=0.5)
        speeds = self.check(log, Servos.FOLLOW_NECK_LIMIT, streamed_wings=False)
        self.assertLessEqual(max(n for _, n in speeds), Servos.NECK_VMAX * 1.25)  # snaps run at the neck's top speed
        self.assertGreater(log[-1][2], 5)                                 # neck turned toward +x

    def test_idle_holds_near_center(self):
        for target in (None, 0.03, -0.03):                               # inside the deadband
            log = self.play("idle", 1.4, target=target)
            self.assertLess(max(abs(n) for _, _, n in log), 0.1)

    def test_tracking_crosses_smoothly_after_brief_dropout(self):
        bus = RecordingBus()
        player = Servos.MoodPlayer(bus)
        player.set_target(1.0)
        player.start()
        self.addCleanup(player.join, 1)
        self.addCleanup(player.stop)

        def keep_target(target, seconds):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                player.set_target(target)
                time.sleep(0.05)
            return bus.log[-1][2]

        start = keep_target(1.0, 1.9)
        after_gap = keep_target(None, 0.35)
        after_crossing = keep_target(-1.0, 4.0)
        self.assertGreater(start, 5)
        self.assertAlmostEqual(after_gap, start, delta=1.5)                  # eases to a stop, no jump
        self.assertLess(after_crossing, -5)
        speeds = self.check(bus.log[1:], Servos.FOLLOW_NECK_LIMIT, streamed_wings=False)
        self.assertLessEqual(max(n for _, n in speeds), Servos.NECK_VMAX * 1.25)  # snaps run at the neck's top speed

    def test_demo_follow_through_reactions_and_loss(self):
        bus = RecordingBus()
        player = Servos.MoodPlayer(bus)
        tick = 0

        def advance(version):
            nonlocal tick
            tick += 1
            if tick == 2300:
                raise Servos.Interrupted
            if tick % 10 == 0:
                mode = "drive excited" if tick < 300 else "angry" if tick < 600 else "tracking"
                x = 1 if tick < 600 else -1 if tick < 1600 else None
                Servos.handle_face(player, json.dumps({"type": "face", "mode": mode, "x": x}))
                self.assertEqual(player.version, version)

        with patch.object(Servos.time, "monotonic", lambda: tick * Servos.TICK):
            with patch.object(player, "tick", advance), self.assertRaises(Servos.Interrupted):
                player.idle(player.version)

        angles = [p[Servos.NECK] for p, _, _ in bus.packets if Servos.NECK in p]
        angles = [(p - Servos.ZERO[Servos.NECK]) / (Servos.NECK_DIR * Servos.STEPS_PER_DEG) for p in angles]
        self.assertAlmostEqual(angles[599], 45, places=1)
        self.assertAlmostEqual(angles[1599], -45, places=1)
        self.assertAlmostEqual(angles[1789], angles[1599], places=2)
        self.assertAlmostEqual(angles[-1], 0, places=1)
        self.assertLessEqual(max(abs(b - a) for a, b in zip(angles, angles[1:])), Servos.NECK_VMAX * Servos.TICK + 1e-8)

    def test_tracks_a_faster_visitors_angular_speed(self):
        lag = round(Servos.FOLLOW_LATENCY / Servos.TICK)     # the camera reports what it saw this long ago

        def track(rate):
            player = Servos.MoodPlayer(RecordingBus())
            tick = 0
            necks = []

            def advance(version):
                nonlocal tick
                tick += 1
                necks.append(player.neck_deg)
                if tick == 300:                                  # before 19 deg/s reaches the neck limit
                    raise Servos.Interrupted
                if tick % 8 == 0 and tick > lag:                 # about 13 readings a second
                    shot = tick - lag
                    bearing = -math.copysign(20, rate) + rate * shot * Servos.TICK   # start on the far side: room to settle
                    player.set_target((bearing - necks[shot - 1]) / Servos.CAMERA_HALF_FOV, tick)

            with patch.object(Servos.time, "monotonic", lambda: tick * Servos.TICK):
                with patch.object(player, "tick", advance), self.assertRaises(Servos.Interrupted):
                    player.idle(player.version)
            return (necks[-1] - necks[-51]) / (50 * Servos.TICK)    # average over the last half second

        for sign in (-1, 1):
            self.assertAlmostEqual(track(sign * 5), sign * 5, delta=2)
            self.assertAlmostEqual(track(sign * 19), sign * 19, delta=3)

    def test_sad(self):
        log = self.play("sad", 4.0)
        speeds = self.check(log)
        self.assertLess(max(s[1] for s in speeds), 80)                    # the neck moves slowly
        self.assertLess(max(s[0] for s in speeds), 40)                    # and so do the wings
        self.assertGreater(max(w for _, w, _ in log), 20)                 # a deep sigh

    def test_full_wing_range(self):
        for mood, seconds in (("angry", 3.0), ("happy", 1.8)):
            wings = [w for _, w, _ in self.play(mood, seconds)]
            self.assertAlmostEqual(max(wings), Servos.WING_MAX, delta=0.3, msg=mood)
            self.assertAlmostEqual(min(wings), Servos.WING_MIN, delta=0.3, msg=mood)

    def test_twice_as_fast(self):
        self.assertEqual(Servos.TEMPO, 0.5)
        p = Servos.MoodPlayer(RecordingBus())
        self.assertAlmostEqual(p.stretch(0.2, Servos.smooth, d_neck=1.0), 0.1)  # small moves: half the time
        self.assertGreaterEqual(p.stretch(0.01, Servos.smooth, d_wing=21.0),    # big ones: the servos' top speed
                                Servos.PEAK[Servos.smooth] * 21 / Servos.WING_VMAX - 1e-9)

    def test_wings_half_as_fast_again(self):
        self.assertEqual(Servos.WING_SPEED, 1.5)
        p = Servos.MoodPlayer(RecordingBus())
        self.assertAlmostEqual(p.stretch(0.3, Servos.smooth, d_wing=1.0), 0.1)  # 0.3 s x TEMPO / 1.5
        self.assertAlmostEqual(p.stretch(0.3, Servos.smooth, d_neck=1.0), 0.15) # neck alone unchanged
        big = p.stretch(0.01, Servos.smooth, d_wing=21.0)                     # full flap: speed cap
        self.assertAlmostEqual(big, Servos.PEAK[Servos.smooth] * 21 / 450, places=4)
        self.assertLess(big, Servos.PEAK[Servos.smooth] * 21 / 300 / 1.49)    # 1.5 x the old 300 deg/s cap

    def test_speed_is_not_a_trapezoid(self):
        """Acceleration varies within a move: no long stretch of constant speed change."""
        log = self.play("happy", 1.8)
        v = [(b[1] - a[1]) / max(b[0] - a[0], 1e-3) for a, b in zip(log, log[1:])]
        acc = [(b - a) for a, b in zip(v, v[1:])]
        changes = sum(1 for a, b in zip(acc, acc[1:]) if abs(b - a) > 1.0)
        self.assertGreater(changes, len(acc) // 3)


class Zero(unittest.TestCase):
    def setUp(self):
        self.saved = dict(Servos.ZERO)
        self.path = os.path.join(tempfile.mkdtemp(), "zero.json")

    def tearDown(self):
        Servos.ZERO.clear()
        Servos.ZERO.update(self.saved)

    def test_angles_count_from_the_saved_zero(self):
        with open(self.path, "w") as f:
            json.dump({"2": 1900, "3": 2200, "4": 2300}, f)
        self.assertTrue(Servos.load_zero(self.path))
        self.assertEqual(Servos.neck_pos(0)[Servos.NECK], 2200)
        w = Servos.wing_pos(10)
        self.assertAlmostEqual(w[Servos.LEFT_WING], 1900 + 10 * Servos.STEPS_PER_DEG)
        self.assertAlmostEqual(w[Servos.RIGHT_WING], 2300 - 10 * Servos.STEPS_PER_DEG)

    def test_no_file_keeps_the_midpoint(self):
        self.assertFalse(Servos.load_zero(self.path))
        self.assertEqual(Servos.ZERO, {2: Servos.MID, 3: Servos.MID, 4: Servos.MID})

    def test_zero_with_no_room_is_refused(self):
        self.assertTrue(Servos.zero_problems({2: 4090, 3: 2048, 4: 2048}))    # wing would pass 4095
        self.assertTrue(Servos.zero_problems({2: 2048, 3: 100, 4: 2048}))     # neck would pass 0
        self.assertFalse(Servos.zero_problems({2: 2048, 3: 2048, 4: 2048}))
        with open(self.path, "w") as f:
            json.dump({"2": 4090, "3": 2048, "4": 2048}, f)
        with self.assertRaises(SystemExit):
            Servos.load_zero(self.path)


class FaceSocket(unittest.TestCase):
    def test_handle_face(self):
        p = FakePlayer()
        self.assertTrue(Servos.handle_face(p, b'{"type": "face", "mode": "after annoyed", "x": 0.5}'))
        self.assertEqual((p.moods, p.targets), (["angry"], [0.5]))
        self.assertFalse(Servos.handle_face(p, b'{"type": "pat"}'))
        self.assertFalse(Servos.handle_face(p, b"not json"))
        self.assertFalse(Servos.handle_face(p, b'{"type": "face", "mode": "idle", "x": "left"}'))

    @unittest.skipUnless(hasattr(socket, "AF_UNIX"), "needs Unix sockets")
    def test_eyes_to_servos_over_the_socket(self):
        path = os.path.join(tempfile.mkdtemp(), "servos.sock")
        p = FakePlayer()
        threading.Thread(target=Servos.run_face, args=(p, path), daemon=True).start()
        for _ in range(50):
            if os.path.exists(path):
                break
            time.sleep(0.02)
        b = Behavior(now=0.0)
        b.handle({"type": "pat"}, 0.0)
        b.update(0.05)
        self.assertTrue(eyesd.send(eyesd.face_event(b, 0.05), path))
        for _ in range(50):
            if p.moods:
                break
            time.sleep(0.02)
        self.assertEqual(p.moods[0], "happy")


if __name__ == "__main__":
    unittest.main()
