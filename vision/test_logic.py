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

    def test_aims_at_the_face(self):
        # x: box centre, like head/track_face.py; y: 15 % down from the top of the box.
        ev = run(Logic(), [(0.0, [person((0.31, 0.10, 0.62, 0.98))])])
        self.assertEqual(ev[0][1], {"type": "person", "present": True, "x": -0.07, "y": -0.536})

    def test_short_dropout_holds_last_position(self):
        frames = steady(1, [person(LEFT)]) + steady(0.3, [], start=1.0) + steady(0.5, [person(LEFT)], start=1.3)
        ev = run(Logic(), frames)
        during = [e for t, e in ev if 1.0 <= t < 1.3 and e["type"] == "person"]
        self.assertGreaterEqual(len(during), 3)
        self.assertTrue(all(e["present"] and e["x"] == round(LEFT[0] + LEFT[2] - 1, 3) for e in during))

    def test_longer_dropout_stops_sending_but_stays_present(self):
        frames = steady(1, [person(LEFT)]) + steady(0.8, [], start=1.0) + steady(0.5, [person(LEFT)], start=1.8)
        ev = run(Logic(), frames)
        self.assertEqual([e for t, e in ev if 1.55 <= t < 1.8], [])
        self.assertNotIn({"type": "person", "present": False}, [e for _, e in ev])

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
    def first_phone(self, frames, **kw):
        return next((t for t, e in run(Logic(**kw), frames) if e["type"] == "phone"), None)

    def test_sure_phone_reacts_on_first_frame(self):
        ev = run(Logic(), steady(2, [person(LEFT), phone(IN_HAND, conf=0.7)]))
        phones = [t for t, e in ev if e["type"] == "phone"]
        self.assertEqual(phones[0], 0.0)
        self.assertGreaterEqual(len(phones), 8)             # repeated while seen

    def test_weak_phone_needs_two_of_three(self):
        self.assertAlmostEqual(self.first_phone(steady(1, [person(LEFT), phone(IN_HAND, conf=0.3)])),
                               1 / FPS, delta=1e-3)          # second frame
        pattern = [0.3, 0, 0, 0.3, 0, 0] * 5                 # never two in three
        frames = [(i / FPS, [person(LEFT)] + ([phone(IN_HAND, conf=c)] if c else [])) for i, c in enumerate(pattern)]
        self.assertIsNone(self.first_phone(frames))

    def test_too_weak_phone_ignored(self):
        self.assertIsNone(self.first_phone(steady(2, [person(LEFT), phone(IN_HAND, conf=0.22)])))

    def test_latency_is_measured(self):
        logic = Logic()
        run(logic, steady(1, [person(LEFT), phone(IN_HAND, conf=0.3)]))
        self.assertAlmostEqual(logic.phone_latency, 1 / FPS, delta=1e-3)

    def test_flicker_keeps_phone_seen(self):
        # Seen, then only weak or missing detections with gaps under 1.5 s: never cleared.
        frames = steady(0.5, [person(LEFT), phone(IN_HAND, conf=0.7)])
        for k in range(4):
            frames += steady(1.0, [person(LEFT)], start=0.5 + k * 1.2)
            frames += steady(0.2, [person(LEFT), phone(IN_HAND, conf=0.21)], start=1.5 + k * 1.2)
        ts = [t for t, e in run(Logic(), frames) if e["type"] == "phone"]
        gaps = [b - a for a, b in zip(ts, ts[1:])]
        self.assertLess(max(gaps), 0.3)                    # never dropped

    def test_phone_cleared_after_gone_time(self):
        frames = steady(1, [person(LEFT), phone(IN_HAND)]) + steady(3, [person(LEFT)], start=1.0)
        last = max(t for t, e in run(Logic(), frames) if e["type"] == "phone")
        self.assertGreater(last, 1.0 + 1.0)
        self.assertLess(last, 1.0 + 1.5)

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


STAND = (0.35, 0.30, 0.60, 0.95)            # standing, head well below the top of the picture
ARMS_UP = (0.35, 0.10, 0.60, 0.95)          # same person, arms up: taller, same bottom and width
CLOSER = (0.25, 0.10, 0.75, 1.0)            # walked closer: taller but also much wider
FULL = (0.02, 0.0, 0.99, 1.0)               # fills the picture


class ExcitedTests(unittest.TestCase):
    def moods(self, frames):
        return [(t, e["mood"]) for t, e in run(Logic(moods=True), frames) if e["type"] == "robot_mood"]

    def test_arms_up_stays_focused(self):
        frames = steady(2, [person(STAND, dist=2.0)])
        frames += steady(2, [person(ARMS_UP, dist=2.0)], start=2.0)
        self.assertEqual(self.moods(frames), [(0.0, "focused")])

    def test_brief_arm_flick_is_ignored(self):
        frames = steady(2, [person(STAND, dist=2.0)]) + steady(0.2, [person(ARMS_UP, dist=2.0)], start=2.0) +             steady(2, [person(STAND, dist=2.0)], start=2.2)
        self.assertNotIn("excited", [m for _, m in self.moods(frames)])

    def test_walking_closer_is_not_arms_up(self):
        frames = steady(2, [person(STAND)]) + steady(2, [person(CLOSER)], start=2.0)
        self.assertNotIn("excited", [m for _, m in self.moods(frames)])

    def test_walking_close_does_not_trigger_excitement(self):
        frames = steady(1, [person(STAND, dist=2.0)]) + steady(3, [person(STAND, dist=0.12)], start=1.0)
        self.assertNotIn("excited", [m for _, m in self.moods(frames)])

    def test_wave_triggers_once_and_rearms_after_sparkles(self):
        logic = Logic()
        wave = [(0.56, 0.39), (0.65, 0.39), (0.56, 0.39)]

        def play(start, positions):
            return [event for index, palm in enumerate(positions)
                    for event in logic.update({"t": start + index * 0.15,
                                               "objects": [person(STAND)], "palms": [palm]})
                    if event["type"] == "wave"]

        self.assertEqual(play(0, wave), [{"type": "wave", "for_s": 4.0}])
        self.assertEqual(play(1, wave), [])
        self.assertEqual(play(5, wave), [{"type": "wave", "for_s": 4.0}])

    def test_still_or_lowered_palms_and_single_sweep_do_not_trigger(self):
        for positions in ([(0.56, 0.39)] * 5, [(0.56, 0.39), (0.65, 0.39)],
                          [(0.56, 0.85), (0.65, 0.85), (0.56, 0.85)]):
            logic = Logic()
            for index, palm in enumerate(positions):
                events = logic.update({"t": index * 0.15, "objects": [person(STAND)], "palms": [palm]})
                self.assertNotIn("wave", [event["type"] for event in events])

    def test_missing_depth_does_not_trigger_sparkle(self):
        frames = steady(1, [person(STAND, dist=1.0)]) + steady(2, [person(FULL, dist=None)], start=1.0)
        self.assertNotIn("excited", [m for _, m in self.moods(frames)])

    def sway(self, period, amplitude, seconds, start=0.0, dist=2.0, drift=0.0):
        """Person box swaying side to side (a triangle wave), optionally drifting sideways."""
        frames = []
        for i in range(int(seconds * FPS)):
            t = start + i / FPS
            phase = (t / period) % 1
            off = amplitude * (4 * phase - 1 if phase < 0.5 else 3 - 4 * phase) / 2 + drift * t
            frames.append((round(t, 4), [person((0.35 + off, 0.3, 0.6 + off, 0.95), dist=dist)]))
        return frames

    def test_dancing_stays_focused(self):
        frames = steady(1, [person(STAND, dist=2.0)]) + self.sway(0.8, 0.15, 3, start=1.0)
        self.assertEqual(self.moods(frames), [(0.0, "focused")])

    def test_walking_across_is_not_dancing(self):
        frames = [(i / FPS, [person((0.05 + i * 0.01, 0.3, 0.3 + i * 0.01, 0.95), dist=2.0)]) for i in range(60)]
        frames += [((60 + i) / FPS, [person((0.65 - i * 0.004, 0.3, 0.9 - i * 0.004, 0.95), dist=2.0)])
                   for i in range(30)]                                        # one turn only
        self.assertNotIn("excited", [m for _, m in self.moods(frames)])

    def test_slow_swaying_and_jitter_are_not_dancing(self):
        self.assertNotIn("excited", [m for _, m in self.moods(self.sway(5.0, 0.15, 10))])
        self.assertNotIn("excited", [m for _, m in self.moods(self.sway(0.4, 0.03, 4))])

    def test_dancing_while_walking_closer_is_not_dancing(self):
        frames = [(t, [dict(o, dist_m=3.5 - t) for o in objs]) for t, objs in self.sway(0.8, 0.15, 2.5)]
        self.assertNotIn("excited", [m for _, m in self.moods(frames)])

    def test_phone_beats_excited(self):
        logic = Logic(moods=True)
        for i, x in enumerate((0.56, 0.65, 0.56)):
            objects = [person(STAND)]
            if i == 2:
                objects.append(phone((0.45, 0.4, 0.5, 0.5), conf=0.8))
            events = logic.update({"t": i * 0.15, "objects": objects, "palms": [(x, 0.39)]})
            self.assertNotIn("wave", [event["type"] for event in events])
        self.assertEqual(logic.mood, "angry")


class RoutingTests(unittest.TestCase):
    def test_routes(self):
        self.assertEqual(set(targets({"type": "person"})), {HEAD, EYES})
        self.assertEqual(targets({"type": "phone"}), (EYES,))
        self.assertEqual(targets({"type": "robot_mood"}), (HEAD,))


if __name__ == "__main__":
    unittest.main()
