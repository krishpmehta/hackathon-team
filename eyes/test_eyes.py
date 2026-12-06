import math
import os
import random
import socket
import tempfile
import unittest

from PIL import Image, ImageChops, ImageStat

from behavior import Behavior, PAT_S, TRACK_GAIN, SIMPLE_TRACK_GAIN
import client
import eyesd
from render import EyeRenderer, Pose
import st7735


def brain():
    return Behavior(0.0, random.Random(0))


def person(b, now, x=0.0):
    b.handle({"type": "person", "present": True, "x": x}, now)


class BehaviorTests(unittest.TestCase):
    def test_idle_without_events(self):
        self.assertEqual(brain().situation(5)[0], "idle")

    def test_simple_glances_only_when_idle(self):
        b = Behavior(rng=random.Random(0), simple=True)
        b.next_glance = 5
        target = Pose(gx=0.4)
        self.assertEqual(b._with_glance(5, "tracking", target), target)
        b.next_glance = 5
        glance = b._with_glance(5, "idle", target)
        self.assertGreater(abs(glance.gx - target.gx), 0)
        self.assertLessEqual(abs(glance.gx - target.gx), 0.25)
        ended = b.glance[0]
        self.assertEqual(b._with_glance(ended, "idle", target), target)
        self.assertGreaterEqual(b.next_glance, ended + 4)

    def test_simple_tracking_eases_horizontal_gaze(self):
        b = Behavior(rng=random.Random(0), simple=True)
        person(b, 0, x=1)
        first = b.update(0.05).gx
        self.assertLess(abs(first), 0.15)                      # starts gently, no jump
        gaze = [b.update(0.05 * k).gx for k in range(2, 36)]  # within the 2 s a reading lasts
        self.assertTrue(all(g >= -0.75 - 1e-6 for g in gaze))   # never swings past the person
        self.assertAlmostEqual(gaze[-1], -0.75, places=2)       # and arrives

    def test_pupils_lead_the_head_then_release(self):
        for lead in (-20, 20):
            b = Behavior(now=0, simple=True)
            b.handle({"type": "head", "lead": lead}, 0)
            self.assertLess(b.update(0.2).gx * lead, 0)
            self.assertAlmostEqual(b.update(0.5).gx, 0, delta=0.12)

    def test_wave_triggers_sparkles_in_both_eye_profiles(self):
        for simple in (True, False):
            b = Behavior(now=0, simple=simple)
            b.handle({"type": "wave", "for_s": 4}, 0.1)
            self.assertEqual(b.situation(0.2)[0], "drive excited")
            b.handle({"type": "phone", "seen": True}, 0.3)
            self.assertEqual(b.situation(0.4)[0], "angry")
            self.assertEqual(b.situation(4.2)[0], "idle")

    def test_tracking_pupils_follow_through_reactions(self):
        for x in (-0.8, 0.8):
            b = Behavior(simple=True)
            person(b, 0, x=x)
            for t, event in [(0.1, {"type": "close"}), (0.2, {"type": "phone", "seen": True})]:
                b.handle(event, t)
                self.assertLess(b.update(t).gx * x, 0)
                self.assertAlmostEqual(b.situation(t)[1].gx, -0.75 * x)

    def test_simple_mode_prioritizes_phone_then_close_then_watching(self):
        b = Behavior(simple=True)
        person(b, 0)
        b.handle({"type": "voice", "state": "listening"}, 0)
        self.assertEqual(b.situation(0.1)[0], "tracking")
        b.handle({"type": "close", "for_s": 4}, 0.2)
        self.assertGreater(b.situation(0.3)[1].sparkle, 0)
        b.handle({"type": "phone", "seen": True}, 0.4)
        self.assertEqual(b.situation(0.5)[0], "angry")
        self.assertGreater(b.situation(2)[1].sparkle, 0)
        self.assertEqual(b.situation(4.3)[0], "idle")

    def test_greets_once_then_tracks(self):
        b = brain()
        person(b, 1.0)
        self.assertEqual(b.situation(1.1)[0], "greet")
        for t in (1.5, 2.0, 2.5):
            person(b, t, x=0.8)
        self.assertEqual(b.situation(2.6)[0], "tracking")
        self.assertLess(b.situation(2.6)[1].gx, 0)        # mirrored on the robot's panels
        person(b, 3.0)                      # still present: no second greeting
        self.assertEqual(b.situation(3.1)[0], "tracking")

    def test_person_goes_stale(self):
        b = brain()
        person(b, 1.0)
        self.assertEqual(b.situation(3.5)[0], "idle")

    def test_priority_and_resume(self):
        b = brain()
        for t in range(0, 20):
            person(b, t * 0.5)               # tracked for the whole test
        b.handle({"type": "phone", "seen": True, "for_s": 5}, 3.0)
        self.assertEqual(b.situation(3.1)[0], "angry")
        b.handle({"type": "pat"}, 4.0)
        self.assertEqual(b.situation(4.1)[0], "happy")
        self.assertEqual(b.situation(4.0 + PAT_S + 0.1)[0], "angry")   # phone still up
        self.assertEqual(b.situation(8.5)[0], "tracking")              # phone gone

    def test_voice_states_and_ttl(self):
        b = brain()
        b.handle({"type": "voice", "state": "listening"}, 0)
        b.handle({"type": "phone"}, 0)
        self.assertEqual(b.situation(0.1)[0], "angry")
        self.assertEqual(b.situation(2.0)[0], "listening")
        b.handle({"type": "voice", "state": "thinking"}, 2)
        b.handle({"type": "voice", "state": "speaking", "delay_s": 1, "for_s": 2}, 3)
        self.assertEqual(b.situation(3.5)[0], "thinking")             # audio not audible yet
        self.assertEqual(b.situation(4.1)[0], "speaking")
        self.assertEqual(b.situation(6.5)[0], "idle")                 # browser vanished: TTL ends it

    def test_voice_idle_clears(self):
        b = brain()
        b.handle({"type": "voice", "state": "listening"}, 0)
        b.handle({"type": "voice", "state": "idle"}, 1)
        self.assertEqual(b.situation(1.1)[0], "idle")

    def test_reply_mood_shapes_speaking(self):
        b = brain()
        b.handle({"type": "voice", "state": "thinking"}, 0)
        b.handle({"type": "mood", "mood": "sad"}, 0.5)
        self.assertEqual(b.situation(0.6)[0], "thinking")             # not audible yet
        b.handle({"type": "voice", "state": "speaking", "for_s": 3}, 1)
        self.assertEqual(b.situation(1.1)[0], "speaking sad")
        self.assertLess(b.situation(1.1)[1].tilt, 0)                  # outer corners droop
        b.handle({"type": "voice", "state": "idle"}, 2)
        self.assertEqual(b.situation(3.0)[0], "after sad")            # lingers briefly
        self.assertEqual(b.situation(5.0)[0], "idle")
        b.handle({"type": "mood", "mood": "happy"}, 6)
        b.handle({"type": "voice", "state": "listening"}, 6.5)        # next turn clears it
        b.handle({"type": "voice", "state": "speaking"}, 7)
        self.assertEqual(b.situation(7.1)[0], "speaking")
        b.handle({"type": "mood", "mood": "furious"}, 7)              # unknown moods are ignored
        self.assertEqual(b.situation(7.2)[0], "speaking")

    def test_eyes_stay_on_the_person_while_tracking(self):
        b = brain()
        for frame in range(20 * 60):
            now = frame / 20
            if frame < 20 * 45 and frame % 20 == 0:
                b.handle({"type": "person", "present": True, "x": 0.4}, now)
            if frame == 20 * 45:
                b.handle({"type": "person", "present": False}, now)
            b.update(now)
            self.assertIsNone(b.glance)                                   # no looking away
            if 20 * 5 <= frame < 20 * 45:
                self.assertAlmostEqual(b.pose.gx, -SIMPLE_TRACK_GAIN * 0.4, places=2)
        self.assertAlmostEqual(b.pose.gx, 0.0)

    def test_every_expression_looks_at_the_person(self):
        person = {"type": "person", "present": True, "x": -0.5, "y": 0.2}
        b = brain()
        for event, mode in (({"type": "pat"}, "happy"), ({"type": "phone", "seen": True}, "angry"),
                            ({"type": "voice", "state": "listening"}, "listening")):
            b = brain()
            b.handle(person, 0)
            b.handle(event, 0)
            got, pose = b.situation(0.1)
            self.assertEqual(got, mode)
            self.assertAlmostEqual(pose.gx, -SIMPLE_TRACK_GAIN * -0.5)
            self.assertAlmostEqual(pose.gy, TRACK_GAIN * 0.2)
        s = Behavior(now=0.0, rng=random.Random(1), simple=True)
        for event, mode in (({"type": "phone", "seen": True}, "angry"), ({"type": "close"}, "drive excited")):
            s = Behavior(now=0.0, rng=random.Random(1), simple=True)
            s.handle(person, 0)
            s.handle(event, 0)
            got, pose = s.situation(0.1)
            self.assertEqual(got, mode)
            self.assertAlmostEqual(pose.gx, 0.375)
        s.handle({"type": "person", "present": False}, 0.2)
        self.assertEqual(s.situation(0.3)[1].gx, 0.0)                     # nobody: gaze centred

    def test_random_glances_reach_farther_and_favor_viewers_right(self):
        """With nobody tracked, the eyes still glance about while thinking."""
        b = brain()
        looks = [[], []]
        previous = None
        for frame in range(20 * 240):
            now = frame / 20
            if frame % (20 * 100) == 0:
                b.handle({"type": "voice", "state": "thinking"}, now)
            b.update(now)
            if b.glance and b.glance != previous:
                gx = b.glance[1]
                looks[gx > 0].append(abs(gx))
            previous = b.glance
        left, right = looks
        self.assertTrue(left and right)
        self.assertGreater(len(right), 2 * len(left))
        self.assertGreater(min(right), max(left))
        self.assertGreater(min(left), 1.0)

    def test_phone_suppresses_glances_even_when_drive_overrides_phone_pose(self):
        b = brain()
        b.handle({"type": "voice", "state": "listening"}, 0)
        b.update(0)
        b.update(b.next_glance)
        self.assertIsNotNone(b.glance)
        now = b.last
        b.handle({"type": "phone", "seen": True}, now)
        b.handle({"type": "drive", "mood": "focused", "gx": 0.4}, now)
        b.update(now + 0.05)
        self.assertEqual(b.mode, "drive focused")
        self.assertIsNone(b.glance)
        b.update(now + 2.0)
        self.assertEqual(b.mode, "listening")
        self.assertIsNone(b.glance)

    def test_drive_overrides_and_expires(self):
        """The head daemon's moods win over everything else and lapse if it stops sending."""
        b = brain()
        b.handle({"type": "pat"}, 0)
        b.handle({"type": "drive", "mood": "focused", "gx": 0.4, "gy": -2}, 0)
        mode, target = b.situation(0.1)
        self.assertEqual(mode, "drive focused")
        self.assertEqual((target.gx, target.gy), (0.4, -1.0))
        self.assertEqual(b.situation(0.6)[0], "happy")              # stale drive: back to the pat
        b.handle({"type": "drive", "mood": "angry"}, 2)
        b.handle({"type": "drive", "mood": "none"}, 2.1)            # handed back at once
        self.assertEqual(b.situation(2.2)[0], "idle")

    def test_drive_moods_look_distinct(self):
        b = brain()
        poses = {}
        for i, mood in enumerate(("angry", "excited", "focused")):
            b.handle({"type": "drive", "mood": mood}, i)
            poses[mood] = b.situation(i + 0.1)[1]
        self.assertGreater(poses["angry"].tilt, 0.5)                # inward-angled
        self.assertGreater(poses["excited"].lower, 0.3)             # happy curve
        self.assertLess(poses["excited"].upper, 0)                  # wide
        self.assertGreater(poses["focused"].upper, poses["excited"].upper)
        self.assertLess(poses["focused"].upper, poses["angry"].upper)

    def test_drive_blink_and_no_auto_blink_when_angry(self):
        b = brain()
        t = 0.0
        while t < 20:                                               # angry glare: never blinks
            b.handle({"type": "drive", "mood": "angry"}, t)
            pose = b.update(t)
            self.assertLess(pose.upper, 0.6)
            t += 0.05
        b.handle({"type": "drive", "mood": "excited", "blink": True}, t)
        b.update(t)
        self.assertGreater(b.update(t + 0.15).upper, 0.6)          # the happy blink closes the eyes

    def test_bad_values_are_bounded(self):
        b = brain()
        b.handle({"type": "voice", "state": "speaking", "for_s": "inf"}, 0)
        b.handle({"type": "person", "x": "nan", "for_s": 1e9}, 0)
        self.assertEqual(b.situation(301)[0], "idle")
        b.handle({"type": "voice", "state": "nonsense"}, 0)
        b.handle({"type": "unknown"}, 0)

    def test_slow_blink_after_pat(self):
        b = brain()
        b.handle({"type": "pat"}, 0)
        t = 0.0
        while t < PAT_S + 0.4:
            pose = b.update(t)
            t += 0.05
        self.assertGreater(pose.upper, 0.5)

    def test_update_runs_long(self):
        b = brain()
        for k in range(20 * 120):
            pose = b.update(k / 20)
            self.assertTrue(-0.2 <= pose.upper <= 1.0)


class RenderTests(unittest.TestCase):
    def setUp(self):
        cfg = st7735.load_config()["eyes"]
        self.left = EyeRenderer(cfg["left"])
        self.right = EyeRenderer(cfg["right"])

    def test_size(self):
        self.assertEqual(self.left.render(Pose()).size, (128, 160))

    def test_watching_palette_brightens_the_eye_and_keeps_dark_pupil(self):
        pose = Pose()
        original = self.left.render(pose)
        bright = self.left.render(pose, watching=True)
        self.assertGreater(ImageStat.Stat(bright.convert("L")).mean[0],
                           ImageStat.Stat(original.convert("L")).mean[0] + 20)
        self.assertEqual(bright.getpixel((64, 80)), original.getpixel((64, 80)))

    def test_angry_lids_mirror(self):
        pose = Pose(upper=0.34, tilt=0.62)
        left, right = self.left.render(pose), self.right.render(pose)
        diff = ImageChops.difference(left.transpose(Image.Transpose.FLIP_LEFT_RIGHT), right).convert("L")
        # The highlight sits on the same side in both eyes; everything else mirrors.
        self.assertLess(sum(diff.histogram()[40:]), 0.03 * 128 * 160)

    def test_inner_corner_drops(self):
        """The lid reaches further down on the inner (beak) side."""
        img = self.right.render(Pose(upper=0.34, tilt=0.62))      # inner side = display right
        cx, cy = self.right.cfg["center"]

        def lid_depth(x):
            y = 0
            while y < img.height - 1 and img.getpixel((x, y))[0] < 130:   # lid, sclera or background
                y += 1
            return y
        self.assertGreater(lid_depth(cx + 30), lid_depth(cx - 30) + 15)

    def test_outer_lashes_follow_the_blink(self):
        for eye in (self.left, self.right):
            heights = []
            for upper in (0.18, 0.6):
                img = eye.render(Pose(upper=upper))
                lashes = [(x, y) for y in range(img.height) for x in range(img.width)
                          if img.getpixel((x, y)) == (31, 17, 10)]
                self.assertGreater(len(lashes), 15)
                cx = eye.cfg["center"][0]
                self.assertTrue(all((x - cx) * eye.inner < 0 for x, _ in lashes))
                heights.append(sum(y for _, y in lashes) / len(lashes))
            self.assertGreater(heights[1] - heights[0], 15)

    def test_closed_shows_no_iris(self):
        img = self.left.render(Pose(upper=1.0))
        self.assertLess(img.getchannel("R").getextrema()[1], 120)


class TransportTests(unittest.TestCase):
    def test_rgb565(self):
        img = Image.new("RGB", (3, 1))
        img.putdata([(255, 0, 0), (0, 255, 0), (0, 0, 255)])
        self.assertEqual(st7735.rgb565(img).hex(), "f80007e0001f")

    def test_send_without_daemon(self):
        self.assertFalse(client.send({"type": "pat"}, path="/nonexistent/owl.sock"))

    def test_socket_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "eyes.sock")
            sock = eyesd.open_socket(path)
            try:
                self.assertTrue(client.send({"type": "pat"}, path=path))
                client.send({"type": "phone", "for_s": 5}, path=path)
                sock.sendto(b"not json", path)
                b = brain()
                eyesd.drain(sock, b, 1.0)
                self.assertEqual(b.situation(1.1)[0], "happy")
                self.assertEqual(b.situation(2.6)[0], "angry")
            finally:
                sock.close()

    def test_second_daemon_refused_and_stale_socket_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "eyes.sock")
            first = eyesd.open_socket(path)
            with self.assertRaises(SystemExit):
                eyesd.open_socket(path)
            first.close()                       # crashed daemon: file left behind
            eyesd.open_socket(path).close()


if __name__ == "__main__":
    unittest.main()
