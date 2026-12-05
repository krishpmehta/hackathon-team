"""python3 -m unittest vision/test_logic.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from logic import EYES, HEAD, Logic, targets  # noqa: E402

FPS = 15


def person(box, dist=None, conf=0.9):
    return {"label": "person", "conf": conf, "box": list(box), "dist_m": dist}


def phone(box, conf=0.6, dist=None):
    return {"label": "phone", "conf": conf, "box": list(box), "dist_m": dist}


LEFT = (0.05, 0.1, 0.35, 0.95)
RIGHT = (0.60, 0.1, 0.95, 0.95)
IN_HAND = (0.20, 0.40, 0.28, 0.52)          # centre inside LEFT
ON_TABLE = (0.70, 0.85, 0.80, 0.92)         # centre far from LEFT


def run(logic, frames):
    """Feed (t, objects) pairs; return [(t, event)]."""
    out = []
    for t, objects in frames:
        out += [(t, e) for e in logic.update({"t": t, "objects": objects})]
    return out


def steady(seconds, objects, start=0.0, fps=FPS):
    return [(round(start + i / fps, 4), objects) for i in range(int(seconds * fps))]


def of_type(events, kind):
    return [e for _, e in events if e["type"] == kind]


class PersonTests(unittest.TestCase):
    def test_nobody_gives_no_events(self):
        self.assertEqual(run(Logic(moods=True), steady(5, [])), [])

    def test_person_position_matches_track_face(self):
        ev = run(Logic(), [(0.0, [person((0.31, 0.10, 0.62, 0.98))])])
        self.assertEqual(ev[0][1], {"type": "person", "present": True, "x": -0.07, "y": 0.08})

    def test_at_most_15_per_second(self):
        ev = run(Logic(), steady(2, [person(LEFT)], fps=60))
        self.assertEqual(len(of_type(ev, "person")), 30)

    def test_absent_after_one_second(self):
        ev = run(Logic(), steady(1, [person(LEFT)]) + steady(2, [], start=1.0))
        gone = [(t, e) for t, e in ev if e == {"type": "person", "present": False}]
        self.assertEqual(len(gone), 1)
        self.assertAlmostEqual(gone[0][0], 1.0 - 1 / FPS + 1.0, delta=1 / FPS + 1e-6)

    def test_short_dropout_keeps_present(self):
        frames = steady(1, [person(LEFT)]) + steady(0.5, [], start=1.0) + steady(1, [person(LEFT)], start=1.5)
        self.assertNotIn({"type": "person", "present": False}, [e for _, e in run(Logic(), frames)])

    def test_stays_on_followed_person(self):
        # Follow LEFT, then a nearer, larger person appears on the right: keep LEFT.
        frames = steady(1, [person(LEFT, dist=2.5)]) + \
            steady(2, [person(LEFT, dist=2.5), person(RIGHT, dist=0.8)], start=1.0)
        xs = {e["x"] for e in of_type(run(Logic(), frames), "person")}
        self.assertEqual(xs, {round(LEFT[0] + LEFT[2] - 1, 3)})

    def test_followed_person_moving_is_kept(self):
        frames = [(i / FPS, [person((0.05 + i * 0.01, 0.1, 0.35 + i * 0.01, 0.95), dist=3.0),
                             person(RIGHT, dist=1.0)]) for i in range(20)]
        frames[0] = (0.0, [person(LEFT, dist=3.0)])
        xs = [e["x"] for e in of_type(run(Logic(), frames), "person")]
        self.assertTrue(all(x < 0 for x in xs), xs)

    def test_new_person_is_nearest_then_largest(self):
        near = run(Logic(), [(0, [person(LEFT, dist=1.0), person(RIGHT, dist=2.0)])])
        self.assertLess(near[0][1]["x"], 0)
        large = run(Logic(), [(0, [person((0.0, 0.0, 0.1, 0.2)), person(RIGHT)])])
        self.assertGreater(large[0][1]["x"], 0)


class PhoneTests(unittest.TestCase):
    def test_phone_in_hand(self):
        ev = run(Logic(), steady(2, [person(LEFT), phone(IN_HAND)]))
        phones = [t for t, e in ev if e["type"] == "phone"]
        self.assertTrue(phones)
        self.assertAlmostEqual(phones[0], 2 / FPS, delta=1e-3)        # third frame
        self.assertGreaterEqual(len(phones), 8)             # repeated while seen

    def test_phone_on_table_needs_any(self):
        frames = steady(2, [person(LEFT), phone(ON_TABLE)])
        self.assertEqual(of_type(run(Logic(), frames), "phone"), [])
        self.assertTrue(of_type(run(Logic(phone_rule="any"), frames), "phone"))

    def test_phone_without_person_needs_any(self):
        frames = steady(2, [phone(ON_TABLE)])
        self.assertEqual(run(Logic(), frames), [])
        self.assertTrue(of_type(run(Logic(phone_rule="any"), frames), "phone"))

    def test_hand_box_is_widened(self):
        just_outside = (0.36, 0.40, 0.38, 0.50)             # centre 0.37: past 0.35, within +10 %
        self.assertTrue(of_type(run(Logic(), steady(1, [person(LEFT), phone(just_outside)])), "phone"))

    def test_weak_phone_ignored(self):
        self.assertEqual(of_type(run(Logic(), steady(2, [person(LEFT), phone(IN_HAND, conf=0.3)])), "phone"), [])

    def test_two_of_five_is_not_enough(self):
        pattern = [True, False, True, False, False] * 6
        frames = [(i / FPS, [person(LEFT)] + ([phone(IN_HAND)] if hit else [])) for i, hit in enumerate(pattern)]
        self.assertEqual(of_type(run(Logic(), frames), "phone"), [])

    def test_phone_cleared_after_one_second(self):
        frames = steady(1, [person(LEFT), phone(IN_HAND)]) + steady(3, [person(LEFT)], start=1.0)
        last = max(t for t, e in run(Logic(), frames) if e["type"] == "phone")
        self.assertLess(last, 1.0 + 1.0)


class MoodTests(unittest.TestCase):
    def moods(self, frames, **kw):
        return [(t, e["mood"]) for t, e in run(Logic(moods=True, **kw), frames) if e["type"] == "robot_mood"]

    def test_no_moods_unless_asked(self):
        self.assertEqual(of_type(run(Logic(), steady(1, [person(LEFT)])), "robot_mood"), [])

    def test_person_then_phone_then_nobody(self):
        frames = steady(1, [person(LEFT)]) + steady(1, [person(LEFT), phone(IN_HAND)], start=1.0) + \
            steady(2, [person(LEFT)], start=2.0) + steady(6, [], start=4.0)
        got = self.moods(frames)
        self.assertEqual([m for _, m in got], ["focused", "angry", "focused", "neutral"])
        self.assertGreaterEqual(got[-1][0], 4.0 + 3.0 - 1 / FPS - 1e-3)

    def test_mood_sent_only_on_change(self):
        self.assertEqual(self.moods(steady(3, [person(LEFT)])), [(0.0, "focused")])


class RoutingTests(unittest.TestCase):
    def test_routes(self):
        self.assertEqual(set(targets({"type": "person"})), {HEAD, EYES})
        self.assertEqual(targets({"type": "phone"}), (EYES,))
        self.assertEqual(targets({"type": "robot_mood"}), (HEAD,))


if __name__ == "__main__":
    unittest.main()
