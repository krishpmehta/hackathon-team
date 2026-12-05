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
PERSON_HOLD_S = 0.5       # a dropout shorter than this keeps sending the last position
AIM_FROM_TOP = 0.15       # aim this far down the person box (share of its height): the face
PHONE_SURE = 0.6          # one phone this confident -> seen at once
PHONE_CONF = 0.25         # weaker ones count when seen in PHONE_NEED of the last PHONE_WINDOW frames
PHONE_WINDOW = 3
PHONE_NEED = 2
PHONE_KEEP = 0.2          # once seen, any phone this confident keeps it seen
PHONE_GONE_S = 1.5        # cleared this long after the last phone (the eyes' own expiry)
PHONE_REPEAT_S = 0.2      # phone events while seen (the eyes drop it 1.5 s after the last)
HAND_WIDEN = 0.20         # person box grown by 20 % (10 % per side) for the "hand" rule
NEUTRAL_AFTER_S = 3.0     # nobody this long -> mood neutral
EXCITED_S = 4.0           # an excited moment lasts this long (a phone still wins)
ARMS_TALLER = 1.2         # arms up: the followed box is this much taller than usual ...
ARMS_FEET = 0.05          # ... while its bottom moves less than this (feet stay put)
ARMS_WIDER = 1.15         # ... and it is at most this much wider (walking closer widens it too)
ARMS_HOLD_S = 0.4         # ... for this long
DANCE_SWING = 0.05        # dancing: the box centre moves at least this share of the picture width ...
DANCE_TURNS = 2           # ... and turns back this often (left-right-left) ...
DANCE_WINDOW_S = 2.0      # ... within this long ...
DANCE_DEPTH_M = 0.3       # ... without walking nearer or further by more than this
CLOSE_M = 0.15            # this close -> excited; step back past REARM_M to trigger again
REARM_M = 0.3
FILL_W, FILL_H = 0.85, 0.9  # box this big with no distance = closer than the depth cameras can measure (~0.2 m)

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


def aim_point(box):
    """Where to look, -1..1 like head/track_face.py: box centre across, near the top (the face) down."""
    xmin, ymin, xmax, ymax = box
    return round(xmin + xmax - 1, 3), round(2 * (ymin + AIM_FROM_TOP * (ymax - ymin)) - 1, 3)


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
        self.aim = None               # last (x, y) sent for the followed person
        self.phone_confs = []         # best phone confidence in each of the last PHONE_WINDOW frames
        self.phone_confirmed_t = None # last frame that confirmed or kept the phone
        self.phone_first_t = None     # first sighting of the phone not yet confirmed
        self.phone_latency = None     # seconds from first sighting to the last confirmation
        self.phone_seen = False
        self.phone_sent_t = None
        self.mood = None              # last mood sent; None = never sent
        self.usual = None             # (height, bottom, width) of the followed box, slowly averaged
        self.arms_since = None        # when the box first looked like arms up
        self.close_armed = True       # coming close counts again after stepping back
        self.excited_until = -1.0
        self.excited_why = None       # "arms up", "came close" or "dancing", for the reactions page
        self.dance_dir, self.dance_ext = 0, None   # current direction (-1, 0, 1) and its furthest point
        self.turns = []               # (t, dist_m) of recent direction changes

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
            self.aim = aim_point(person["box"])
            if self._person_due(t) or not self.present:
                events.append(self._person_event())
                self.present = True
                self.person_sent_t = t
        elif self.present and t - self.person_seen_t < PERSON_HOLD_S:
            if self._person_due(t):                        # brief dropout: hold the last position
                events.append(self._person_event())
                self.person_sent_t = t
        elif self.present and t - self.person_seen_t >= PERSON_GONE_S:
            events.append({"type": "person", "present": False})
            self.present = False
            self.followed = None
        elif not self.present:
            self.followed = None
        if not people:
            self.usual, self.arms_since = None, None
            self.dance_dir, self.dance_ext, self.turns = 0, None, []
        else:
            self._excitement(t, person)

        # Phone: confirm fast (one sure frame, or PHONE_NEED weak ones), then hold steadily.
        best = self._phone_conf(objects, people)
        self.phone_confs = (self.phone_confs + [best])[-PHONE_WINDOW:]
        if not self.phone_seen:
            if best >= PHONE_KEEP and self.phone_first_t is None:
                self.phone_first_t = t
            elif max(self.phone_confs) < PHONE_KEEP:
                self.phone_first_t = None
            if best >= PHONE_SURE or sum(c >= PHONE_CONF for c in self.phone_confs) >= PHONE_NEED:
                self.phone_seen = True
                self.phone_confirmed_t = t
                self.phone_latency = t - (self.phone_first_t if self.phone_first_t is not None else t)
                self.phone_first_t = None
        elif best >= PHONE_KEEP:
            self.phone_confirmed_t = t
        elif t - self.phone_confirmed_t >= PHONE_GONE_S:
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

    def _excitement(self, t, person):
        """Arms up (box suddenly taller, bottom steady) or coming close -> excited for EXCITED_S."""
        xmin, ymin, xmax, ymax = person["box"]
        height, width = ymax - ymin, xmax - xmin
        if self.usual is None:
            self.usual = (height, ymax, width)
            return
        usual_h, usual_bottom, usual_w = self.usual
        if (height >= ARMS_TALLER * usual_h and abs(ymax - usual_bottom) <= ARMS_FEET
                and width <= ARMS_WIDER * usual_w):
            self.arms_since = self.arms_since if self.arms_since is not None else t
            if t - self.arms_since >= ARMS_HOLD_S:
                self._excite(t, "arms up")
        else:
            self.arms_since = None
            self.usual = (0.9 * usual_h + 0.1 * height, 0.9 * usual_bottom + 0.1 * ymax, 0.9 * usual_w + 0.1 * width)
        self._dancing(t, person)
        dist = person.get("dist_m")
        fills = width >= FILL_W and height >= FILL_H
        if (dist is not None and dist <= CLOSE_M) or (dist is None and fills):
            if self.close_armed:
                self.close_armed = False
                self._excite(t, "came close")
        elif (dist is not None and dist >= REARM_M) or not fills:
            self.close_armed = True

    def _dancing(self, t, person):
        """Side to side: the box centre turns back DANCE_TURNS times within DANCE_WINDOW_S."""
        cx = (person["box"][0] + person["box"][2]) / 2
        if self.dance_ext is None:
            self.dance_ext = cx
            return
        if self.dance_dir == 0:
            if abs(cx - self.dance_ext) >= DANCE_SWING:
                self.dance_dir, self.dance_ext = (1 if cx > self.dance_ext else -1), cx
        elif (cx - self.dance_ext) * self.dance_dir > 0:
            self.dance_ext = cx                                      # still going the same way
        elif abs(cx - self.dance_ext) >= DANCE_SWING:                # turned back far enough
            self.dance_dir, self.dance_ext = -self.dance_dir, cx
            self.turns.append((t, person.get("dist_m")))
        self.turns = [(tt, d) for tt, d in self.turns if t - tt <= DANCE_WINDOW_S]
        dists = [d for _, d in self.turns if d is not None]
        if len(self.turns) >= DANCE_TURNS and (not dists or max(dists) - min(dists) <= DANCE_DEPTH_M):
            self._excite(t, "dancing")

    def _excite(self, t, why):
        self.excited_until = t + EXCITED_S
        self.excited_why = why

    def _person_due(self, t):
        return self.person_sent_t is None or t - self.person_sent_t >= 1 / PERSON_MAX_HZ - 1e-3

    def _person_event(self):
        return {"type": "person", "present": True, "x": self.aim[0], "y": self.aim[1]}

    def _phone_conf(self, objects, people):
        """Highest confidence of a phone that counts under the phone rule, 0 if none."""
        best = 0.0
        for o in objects:
            if o.get("label") != "phone":
                continue
            if self.phone_rule == "hand" and not any(inside(centre(o["box"]), widened(p["box"])) for p in people):
                continue
            best = max(best, o.get("conf", 0.0))
        return best

    def _mood(self, t):
        if self.phone_seen:
            return "angry"
        if t < self.excited_until:
            return "excited"
        if self.present:
            return "focused"
        last = max((s for s in (self.person_seen_t, self.phone_confirmed_t) if s is not None), default=None)
        if self.mood is not None and (last is None or t - last >= NEUTRAL_AFTER_S):
            return "neutral"       # never sent before -> the head is already neutral
        return None
