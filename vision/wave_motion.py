"""Recognize a raised palm moving sideways and back relative to the visitor."""

WINDOW_S = 1.4
OBSERVATION_GAP_S = 0.45
SWEEP = 0.18  # fraction of the person's box width per leg


class WaveMotion:
    def __init__(self):
        self.reset()

    def reset(self):
        self.side = None
        self.last = None
        self.origin = self.extreme = None
        self.direction = 0
        self.started = None

    def update(self, now, palms, box):
        x1, y1, x2, y2 = box
        width, height = x2 - x1, y2 - y1
        if width <= 0 or height <= 0:
            self.reset()
            return False
        candidates = []
        for x, y in palms:
            offset = (x - (x1 + x2) / 2) / width
            if 0.10 <= abs(offset) <= 1.35 and y1 - 0.22 * height <= y <= y1 + 0.56 * height:
                candidates.append(offset)
        if self.last is not None and (now - self.last > OBSERVATION_GAP_S or now - self.started > WINDOW_S):
            self.reset()
        if self.side is not None:
            candidates = [x for x in candidates if x * self.side > 0]
        if not candidates:
            return False
        position = min(candidates, key=lambda x: abs(x - self.extreme)) if self.extreme is not None else candidates[0]
        self.last = now
        if self.origin is None:
            self.side = 1 if position > 0 else -1
            self.origin = self.extreme = position
            self.started = now
        elif not self.direction:
            delta = position - self.origin
            self.extreme = position
            if abs(delta) >= SWEEP:
                self.direction = 1 if delta > 0 else -1
        elif self.direction * (position - self.extreme) > 0:
            self.extreme = position
        elif self.direction * (self.extreme - position) >= SWEEP:
            self.reset()
            return True
        return False
