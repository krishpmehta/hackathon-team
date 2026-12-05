"""Tests for the face -> servo mood link. No servos needed.

    python3 -m unittest discover -s servos -v      (from the repository root; needs Pillow for the eyes)
"""
import json
import os
import socket
import sys
import tempfile
import threading
import time
import types
import unittest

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

    def set_target(self, x):
        self.targets.append(None if x is None else float(x))


class FaceMood(unittest.TestCase):
    def test_every_mapping_is_a_servo_mood(self):
        for table in (Servos.FACE_MOODS, Servos.REPLY_MOODS, Servos.DRIVE_MOODS):
            for mood in table.values():
                self.assertIn(mood, Servos.MOODS)

    def test_emotions_match(self):
        cases = {
            "idle": "idle", "happy": "happy", "angry": "angry",
            "greet": "focused", "tracking": "focused",
            "listening": "focused", "thinking": "focused", "speaking": "focused",
            "speaking happy": "happy", "after happy": "happy",
            "speaking annoyed": "angry", "after annoyed": "angry",
            "speaking sad": "focused", "speaking curious": "focused", "after neutral": "focused",
            "drive angry": "angry", "drive excited": "happy", "drive focused": "focused",
            "something new": "idle", "": "idle", None: "idle",
        }
        for mode, mood in cases.items():
            self.assertEqual(Servos.face_mood(mode), mood, mode)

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

        self.assertEqual(show(), "idle")
        self.assertEqual(show({"type": "person", "present": True, "x": 0.4}), "focused")   # greet
        self.assertEqual(show(dt=1.5), "focused")                                         # tracking
        self.assertEqual(show({"type": "phone", "seen": True}), "angry")
        self.assertEqual(show({"type": "pat"}), "happy")
        self.assertEqual(show({"type": "drive", "mood": "excited"}), "happy")
        self.assertEqual(show({"type": "drive", "mood": "none"}), "happy")                 # pat still on
        self.assertEqual(show(dt=2.0), "idle")                                            # all expired

    def test_face_event_carries_person_x(self):
        b = Behavior(now=0.0)
        b.handle({"type": "person", "present": True, "x": -0.3}, 0.0)
        b.update(0.1)
        self.assertEqual(eyesd.face_event(b, 0.1)["x"], -0.3)
        self.assertIsNone(eyesd.face_event(b, 5.0)["x"])                                  # person gone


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
