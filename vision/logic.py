"""Camera detections -> robot events. Pure Python: no camera library, no sockets.

One frame is one line of a recording (see vision/README.md):
    {"t": 12.34, "objects": [{"label": "person", "conf": 0.87,
                              "box": [xmin, ymin, xmax, ymax], "dist_m": 1.42}]}
box values are 0..1; dist_m is metres or null; t is seconds and only has to increase.

    logic = Logic(phone_rule="hand", moods=True)
    for event in logic.update(frame):
        for name in targets(event):
            link.send(event, name)
"""

HEAD, EYES = "owl-head", "owl-eyes"          # same names as head/link.py

PERSON_MAX_HZ = 15        # person events per second, at most
PERSON_GONE_S = 1.0       # nobody this long -> "present": false
PHONE_CONF = 0.35         # weaker phone detections are ignored
PHONE_WINDOW = 5          # a phone counts when seen in PHONE_NEED of the last PHONE_WINDOW frames
PHONE_NEED = 3
PHONE_GONE_S = 1.0        # phone cleared this long after the last frame that confirmed it
PHONE_REPEAT_S = 0.2      # phone events while seen (the eyes drop it 1.5 s after the last)
HAND_WIDEN = 0.20         # person box grown by 20 % (10 % per side) for the "hand" rule
NEUTRAL_AFTER_S = 3.0     # nobody this long -> mood neutral

ROUTES = {"person": (HEAD, EYES), "phone": (EYES,), "robot_mood": (HEAD,)}


def targets(event):
    """Daemon names an event goes to."""
    return ROUTES.get(event.get("type"), ())


def area(box):
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def overlap(a, b):
    """Intersection over union of two boxes, 0..1."""
    inter = area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))
    union = area(a) + area(b) - inter
    return inter / union if union > 0 else 0.0


def widened(box, by=HAND_WIDEN):
    dx = (box[2] - box[0]) * by / 2
    dy = (box[3] - box[1]) * by / 2
    return (box[0] - dx, box[1] - dy, box[2] + dx, box[3] + dy)


def centre(box):
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def inside(point, box):
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def pick_person(people, last_box):
    """Keep the person followed last time (most overlap), else the nearest, else the largest."""
    if last_box is not None:
        best = max(people, key=lambda p: overlap(p["box"], last_box))
        if overlap(best["box"], last_box) > 0:
            return best
    with_dist = [p for p in people if p.get("dist_m") is not None]
    if with_dist:
        return min(with_dist, key=lambda p: p["dist_m"])
    return max(people, key=lambda p: area(p["box"]))


class Logic:
    def __init__(self, phone_rule="hand", moods=False):
        if phone_rule not in ("hand", "any"):
            raise ValueError("phone_rule must be 'hand' or 'any'")
        self.phone_rule = phone_rule
        self.moods = moods
        self.followed = None          # box of the person being followed
        self.present = False          # last person event said present
        self.person_seen_t = None     # last frame with any person
        self.person_sent_t = None
        self.phone_hits = []          # last PHONE_WINDOW frames: phone there or not
        self.phone_confirmed_t = None
        self.phone_seen = False
        self.phone_sent_t = None
        self.mood = None              # last mood sent; None = never sent

    def update(self, frame):
        """Take one frame, return the events to send now (possibly none)."""
        t = float(frame["t"])
        objects = frame.get("objects") or []
        people = [o for o in objects if o.get("label") == "person"]
        events = []

        # Person: follow one, at most PERSON_MAX_HZ events, "present": false after a gap.
        if people:
            person = pick_person(people, self.followed)
            self.followed = person["box"]
            self.person_seen_t = t
            due = self.person_sent_t is None or t - self.person_sent_t >= 1 / PERSON_MAX_HZ - 1e-3
            if due or not self.present:
                xmin, ymin, xmax, ymax = person["box"]
                events.append({"type": "person", "present": True,
                               "x": round(xmin + xmax - 1, 3), "y": round(ymin + ymax - 1, 3)})
                self.present = True
                self.person_sent_t = t
        elif self.present and t - self.person_seen_t >= PERSON_GONE_S:
            events.append({"type": "person", "present": False})
            self.present = False
            self.followed = None
        elif not self.present:
            self.followed = None

        # Phone: PHONE_NEED of the last PHONE_WINDOW frames, cleared PHONE_GONE_S later.
        self.phone_hits = (self.phone_hits + [self._phone_in(objects, people)])[-PHONE_WINDOW:]
        if sum(self.phone_hits) >= PHONE_NEED:
            self.phone_confirmed_t = t
            self.phone_seen = True
        elif self.phone_seen and t - self.phone_confirmed_t >= PHONE_GONE_S:
            self.phone_seen = False
        if self.phone_seen and (self.phone_sent_t is None or t - self.phone_sent_t >= PHONE_REPEAT_S - 1e-3):
            events.append({"type": "phone", "seen": True})
            self.phone_sent_t = t
        if not self.phone_seen:
            self.phone_sent_t = None

        # Mood: only on change.
        if self.moods:
            mood = self._mood(t)
            if mood is not None and mood != self.mood:
                events.append({"type": "robot_mood", "mood": mood})
                self.mood = mood
        return events

    def _phone_in(self, objects, people):
        for o in objects:
            if o.get("label") != "phone" or o.get("conf", 0) < PHONE_CONF:
                continue
            if self.phone_rule == "any":
                return True
            c = centre(o["box"])
            if any(inside(c, widened(p["box"])) for p in people):
                return True
        return False

    def _mood(self, t):
        if self.phone_seen:
            return "angry"
        if self.present:
            return "focused"
        last = max((s for s in (self.person_seen_t, self.phone_confirmed_t) if s is not None), default=None)
        if self.mood is not None and (last is None or t - last >= NEUTRAL_AFTER_S):
            return "neutral"       # never sent before -> the head is already neutral
        return None
