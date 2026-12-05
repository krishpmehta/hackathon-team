"""python3 -m unittest discover -s head -v   (no hardware, no third-party packages)"""
import math
import os
import random
import tempfile
import unittest

import headd
import link
from moods import HOLD_S, MoodEngine
from motion import Axis, Head
import servo

CFG = headd.load_config()
HZ = 50


def lucy(seed=1):
    eyes = []
    l = headd.Lucy(CFG, servo.SimBus(), 0.0, eyes=eyes.append)
    l.engine.rng = random.Random(seed)
    return l, eyes


def run(l, start, seconds, each=None):
    """Tick at 50 Hz; return (time, pan, tilt) samples."""
    samples = []
    for k in range(int(seconds * HZ)):
        now = start + k / HZ
        if each:
            each(now)
        l.tick(now)
        samples.append((now, l.head.pan, l.head.tilt))
    return samples


class MotionTests(unittest.TestCase):
    def check_limits(self, samples, axis_cfg, col):
        vmax, amax = axis_cfg["max_speed_dps"], axis_cfg["max_accel_dps2"]
        prev_v = None
        for (t0, *a), (t1, *b) in zip(samples, samples[1:]):
            dt = t1 - t0
            v = (b[col] - a[col]) / dt
            self.assertTrue(axis_cfg["min_deg"] - 1e-9 <= b[col] <= axis_cfg["max_deg"] + 1e-9)
            self.assertLessEqual(abs(v), vmax + 1e-6)
            if prev_v is not None:
                self.assertLessEqual(abs(v - prev_v) / dt, amax * 1.001 + 1e-6)
            prev_v = v

    def test_step_target_respects_limits_and_arrives(self):
        ax = Axis(CFG["axes"]["pan"])
        samples = []
        for k in range(HZ * 2):
            samples.append((k / HZ, ax.step(45, 1 / HZ)))
        self.check_limits(samples, CFG["axes"]["pan"], 0)
        self.assertAlmostEqual(ax.pos, 45, delta=0.5)

    def test_targets_beyond_the_range_are_clamped(self):
        ax = Axis(CFG["axes"]["tilt"])
        for _ in range(HZ * 3):
            ax.step(500, 1 / HZ)
        self.assertLessEqual(ax.pos, CFG["axes"]["tilt"]["max_deg"])

    def test_redirect_mid_move_is_continuous(self):
        ax = Axis(CFG["axes"]["pan"])
        for _ in range(10):
            ax.step(50, 1 / HZ)
        v_before = ax.vel
        ax.step(-50, 1 / HZ)                     # interrupted: reverse at once
        self.assertLessEqual(abs(ax.vel - v_before), CFG["axes"]["pan"]["max_accel_dps2"] / HZ + 1e-9)

    def test_steps_round_trip_and_invert(self):
        cfg = {"axes": {"pan": dict(CFG["axes"]["pan"], invert=True), "tilt": CFG["axes"]["tilt"]}}
        h = Head(cfg)
        self.assertAlmostEqual(h.from_steps("pan", h.to_steps("pan", 30)), 30)
        self.assertLess(h.to_steps("pan", 30), 2048)


class MoodTests(unittest.TestCase):
    def test_every_mood_stays_within_limits(self):
        l, _ = lucy()
        samples = []
        for i, mood in enumerate(("angry", "excited", "focused", "neutral", "excited", "angry")):
            t0 = i * 6.0
            l.handle({"type": "robot_mood", "mood": mood}, t0)
            sweep = lambda now: l.handle({"type": "person", "x": 0.6 * math.sin(now), "y": 0.3}, now)
            samples += run(l, t0, 6.0, sweep if mood == "focused" else None)
        MotionTests.check_limits(self, samples, CFG["axes"]["pan"], 0)
        MotionTests.check_limits(self, samples, CFG["axes"]["tilt"], 1)

    def test_unknown_mood_is_ignored(self):
        l, _ = lucy()
        l.handle({"type": "robot_mood", "mood": "excited"}, 0)
        l.handle({"type": "robot_mood", "mood": "furious"}, 0.1)
        self.assertEqual(l.engine.mood, "excited")

    def test_angry_shakes_in_bursts_with_head_down_and_angry_eyes(self):
        l, eyes = lucy()
        l.handle({"type": "robot_mood", "mood": "angry"}, 0)
        s = run(l, 0, 10)
        pans = [p for _, p, _ in s[HZ:]]
        self.assertGreater(max(pans), 3)
        self.assertLess(min(pans), -3)
        reversals = sum(1 for a, b, c in zip(pans, pans[1:], pans[2:]) if (b - a) * (c - b) < 0)
        self.assertGreater(reversals, 20)                 # short, repeated shakes
        self.assertLess(sum(t for _, _, t in s[HZ:]) / len(s[HZ:]), -4)
        self.assertTrue(all(e["mood"] == "angry" for e in eyes))

    def test_excited_bobs_sways_and_blinks(self):
        l, eyes = lucy()
        l.handle({"type": "robot_mood", "mood": "excited"}, 0)
        s = run(l, 0, 20)
        pans, tilts = [p for _, p, _ in s], [t for _, _, t in s]
        self.assertGreater(max(pans) - min(pans), 20)
        self.assertGreater(max(tilts) - min(tilts), 6)
        blinks = sum(1 for e in eyes if e.get("blink"))
        self.assertTrue(5 <= blinks <= 12, blinks)

    def test_focused_turns_toward_the_person_and_both_ways(self):
        l, eyes = lucy()
        l.handle({"type": "robot_mood", "mood": "focused"}, 0)
        right = lambda now: l.handle({"type": "person", "x": 0.5, "y": 0.0}, now)
        run(l, 0, 0.3, right)
        self.assertGreater(eyes[-1]["gx"], 0.2)          # eyes lead the head
        run(l, 0.3, 1.7, right)
        self.assertGreater(l.head.pan, 10)
        left = lambda now: l.handle({"type": "person", "x": -0.5, "y": 0.0}, now)
        run(l, 2.0, 2.0, left)
        self.assertLess(l.head.pan, 0)

    def test_small_offsets_do_not_jitter(self):
        l, _ = lucy()
        l.handle({"type": "robot_mood", "mood": "focused"}, 0)
        noise = random.Random(3)
        jitter = lambda now: l.handle({"type": "person", "x": noise.uniform(-0.05, 0.05), "y": noise.uniform(-0.1, 0.1)}, now)
        run(l, 0, 3, jitter)
        self.assertAlmostEqual(l.head.pan, 0, delta=0.01)
        self.assertAlmostEqual(l.head.tilt, 0, delta=0.01)

    def test_lost_person_holds_then_returns(self):
        l, _ = lucy()
        l.handle({"type": "robot_mood", "mood": "focused"}, 0)
        run(l, 0, 2, lambda now: l.handle({"type": "person", "x": 0.6, "y": 0}, now))
        held = l.head.pan
        self.assertGreater(held, 15)
        run(l, 2, HOLD_S - 0.2)                          # gone: hold the last position
        self.assertAlmostEqual(l.head.pan, held, delta=1)
        run(l, 2 + HOLD_S - 0.2, 4)                      # then drift back to neutral
        self.assertLess(abs(l.head.pan), held - 15)

    def test_neutral_hands_the_eyes_back(self):
        l, eyes = lucy()
        l.handle({"type": "robot_mood", "mood": "excited"}, 0)
        run(l, 0, 1)
        l.handle({"type": "robot_mood", "mood": "neutral"}, 1)
        run(l, 1, 1)
        self.assertEqual(eyes[-1], {"type": "drive", "mood": "none"})
        self.assertEqual(sum(1 for e in eyes if e["mood"] == "none"), 1)

    def test_bad_person_values_are_bounded(self):
        e = MoodEngine(CFG["camera"])
        e.handle({"type": "person", "x": "nan", "y": 1e9}, 0)
        self.assertEqual((e.px, e.py), (0.0, 1.0))


class ServoTests(unittest.TestCase):
    def test_ping_packet_checksum(self):
        self.assertEqual(servo.packet(1, servo.INST_PING).hex(), "ffff010201fb")

    def test_sync_goal_packet(self):
        rows = [servo.goal_params(1, 2048, 240, 2000), servo.goal_params(2, 5000, 1e9, 1e9)]
        p = servo.sync_goal_packet(rows)
        self.assertEqual(p[:5].hex(), "fffffe" + "%02x" % (2 + 2 + 16) + "83")
        self.assertEqual(rows[0][2:4], [0x00, 0x08])     # 2048, little-endian
        self.assertEqual(rows[1][2] | rows[1][3] << 8, 4095)   # clamped to the turn
        self.assertEqual(rows[1][1], 254)                # acceleration register cap
        self.assertEqual((~sum(p[2:-1])) & 0xFF, p[-1])

    def test_sim_bus_follows_the_head(self):
        l, _ = lucy()
        l.handle({"type": "robot_mood", "mood": "angry"}, 0)
        run(l, 0, 1)
        pan_id = CFG["axes"]["pan"]["id"]
        self.assertAlmostEqual(l.head.from_steps("pan", l.bus.read_position(pan_id)), l.head.pan, delta=0.1)


class SocketTests(unittest.TestCase):
    def test_round_trip_and_single_daemon(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "head.sock")
            sock = link.open_socket(path)
            try:
                with self.assertRaises(SystemExit):
                    link.open_socket(path)
                self.assertTrue(link.send({"type": "robot_mood", "mood": "focused"}, path=path))
                sock.sendto(b"not json", path)
                l, _ = lucy()
                link.drain(sock, lambda e: l.handle(e, 0))
                self.assertEqual(l.engine.mood, "focused")
            finally:
                sock.close()

    def test_send_without_daemon(self):
        self.assertFalse(link.send({"type": "robot_mood"}, path="/nonexistent/head.sock"))


if __name__ == "__main__":
    unittest.main()
