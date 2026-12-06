"""Draw one owl eye for a pose. Pure Pillow, no hardware."""
from dataclasses import dataclass, fields
import math

from PIL import Image, ImageDraw

import st7735

# Design defaults: tune freely.
BACKGROUND = (0, 0, 0)          # outside the opening
SCLERA = (57, 49, 41)            # inside the opening, behind the iris
IRIS_OUTER = (185, 161, 133)
IRIS_INNER = (255, 234, 203)
WATCHING_SCLERA = (233, 212, 192)
WATCHING_IRIS_OUTER = (255, 241, 220)
WATCHING_IRIS_INNER = (255, 254, 249)
WATCHING_LID = (220, 186, 161)
RED_OUTER = (203, 19, 15)         # angry iris
RED_INNER = (255, 71, 55)
PUPIL = (8, 4, 2)
LID = (91, 76, 65)
UPPER_LID = (118, 102, 88)
LID_EDGE = (20, 12, 6)
HIGHLIGHT = (255, 250, 235)

IRIS = 0.86       # iris radius / opening radius
GAZE = 0.16       # iris travel per gaze unit / opening radius
MAX_HORIZONTAL_GAZE = 2.0
PUPIL_R = 0.44    # pupil radius / iris radius at pupil=1


@dataclass
class Pose:
    gx: float = 0.0       # negative points left, positive right; wide glances may exceed 1
    gy: float = 0.0       # gaze, -1 (up) .. 1 (down)
    upper: float = 0.18   # upper lid, 0 open .. 1 closed (may go slightly negative to widen)
    lower: float = 0.0    # lower lid, 0 down .. 1 raised (happy crescent)
    tilt: float = 0.0     # 0 .. 1, inner corner of the upper lid drops toward the beak
    pupil: float = 1.0    # pupil scale
    squint: float = 0.0   # 0 .. 1, lower lid rises in a flat, tense line (angry squint, not a smile)
    sparkle: float = 0.0  # 0 .. 1, bigger highlight plus a second small one (excited)
    red: float = 0.0      # 0 .. 1, iris fades from cream to red (angry)

    def eased(self, target, alpha):
        return Pose(*(a + (b - a) * alpha for a, b in zip(self.astuple(), target.astuple())))

    def astuple(self):
        return tuple(getattr(self, f.name) for f in fields(self))


class EyeRenderer:
    def __init__(self, cfg, supersample=2):
        self.cfg = cfg
        self.ss = s = max(1, int(supersample))
        self.size = st7735.size(cfg)
        self.big = (self.size[0] * s, self.size[1] * s)
        cx, cy = cfg["center"]
        self.cx, self.cy, self.r = cx * s, cy * s, cfg["radius"] * s
        self.inner = 1 if cfg.get("inner") == "right" else -1
        self.mask = Image.new("L", self.big, 0)
        ImageDraw.Draw(self.mask).ellipse(self._box(self.cx, self.cy, self.r), fill=255)
        self.outside = Image.new("RGB", self.big, BACKGROUND)
        self.iris = self._iris_sprite(round(self.r * IRIS))
        self.iris_watching = self._iris_sprite(round(self.r * IRIS), WATCHING_IRIS_OUTER, WATCHING_IRIS_INNER)
        self.iris_red = self._iris_sprite(round(self.r * IRIS), RED_OUTER, RED_INNER)
        self.blends = {}                  # red amount in 5 % steps -> blended iris, made once each

    def _iris_for(self, red):
        step = round(max(0.0, min(1.0, red)) * 20)
        if step == 0:
            return self.iris
        if step not in self.blends:
            self.blends[step] = Image.blend(self.iris, self.iris_red, step / 20)
        return self.blends[step]

    @staticmethod
    def _box(x, y, r):
        return (x - r, y - r, x + r, y + r)

    @staticmethod
    def _iris_sprite(r, outer=IRIS_OUTER, inner=IRIS_INNER):
        """Radial gradient (cream by default) with a dark limbal ring, drawn once."""
        img = Image.new("RGBA", (2 * r + 1, 2 * r + 1), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        steps = 24
        for i in range(steps):
            t = i / (steps - 1)
            rr = round(r * (1 - t * 0.85))
            colour = tuple(round(o + (n - o) * t ** 0.7) for o, n in zip(outer, inner))
            d.ellipse((r - rr, r - rr, r + rr, r + rr), fill=colour + (255,))
        d.ellipse((0, 0, 2 * r, 2 * r), outline=(85, 68, 54, 255), width=max(2, r // 14))
        return img

    def _upper_edge(self, pose, x):
        u = (x - self.cx) / self.r
        y = self.cy - 1.12 * self.r + pose.upper * 2.24 * self.r
        y += 0.18 * self.r * min(1, max(0, pose.upper)) * (1 - u * u)     # lid sags in the middle
        y += pose.tilt * 0.62 * self.r * u * self.inner                    # inner corner down
        y -= pose.tilt * 0.12 * self.r                                    # keep the outer corner up
        return y

    def _lower_edge(self, pose, x):
        u = (x - self.cx) / self.r
        y = self.cy + 1.12 * self.r - pose.lower * 1.25 * self.r
        y -= pose.lower * 0.55 * self.r * (1 - u * u)                     # arch upward: happy crescent
        y -= pose.squint * 1.0 * self.r                                   # squint: flat rise
        y -= pose.squint * 0.12 * self.r * u * self.inner                 # inner corner a little higher
        return y

    def _draw_lashes(self, draw, pose, upper_lid):
        """Five individually curled lashes, drawn against a rounded upper lid."""
        r = self.r
        outward = -self.inner

        def lash_line(u):
            x = self.cx + outward * r * u
            rim = math.sqrt(max(0, 1 - u * u))
            # Reserve space above the open eye; squinting reveals the tilted lid.
            arc = -0.62 + 0.60 * u * u - 0.60 * abs(pose.tilt)
            y = max(self.cy + r * arc, self._upper_edge(pose, x))
            return min(y, self._lower_edge(pose, x), self.cy + r * rim)

        edge = [(self.cx + outward * r * i / 40, lash_line(i / 40))
                for i in range(-40, 41)]
        draw.polygon([(edge[0][0], 0), *edge, (edge[-1][0], 0)], fill=upper_lid)
        draw.line(edge, fill=LID_EDGE, width=max(1, round(1.7 * self.ss)))

        for u, bend, rise in ((0.09, 0.07, 0.34), (0.25, 0.12, 0.35),
                              (0.43, 0.15, 0.32), (0.60, 0.16, 0.27),
                              (0.75, 0.14, 0.21)):
            x, y = self.cx + outward * r * u, lash_line(u)
            outer, inner = [], []
            for step in range(17):
                t = step / 16
                # Bow outward through the middle and turn back gently at the tip.
                px = x + outward * r * bend * (2.9 * t - 2.0 * t * t)
                py = y - r * rise * t
                half = r * 0.020 * (1 - t) ** 0.65
                outer.append((px + half, py))
                inner.append((px - half, py))
            draw.polygon(outer + inner[::-1], fill=(31, 17, 10))

    def render(self, pose, *, watching=False):
        img = Image.new("RGB", self.big, WATCHING_SCLERA if watching else SCLERA)
        lid = WATCHING_LID if watching else LID
        d = ImageDraw.Draw(img)
        r = self.r
        gx = max(-MAX_HORIZONTAL_GAZE, min(MAX_HORIZONTAL_GAZE, pose.gx))
        ix = round(self.cx + gx * GAZE * r)
        iy = round(self.cy + max(-1, min(1, pose.gy)) * GAZE * r)
        ir = self.iris.width // 2
        iris = self.iris_watching if watching else self._iris_for(pose.red)
        img.paste(iris, (ix - ir, iy - ir), iris)
        pr = ir * PUPIL_R * max(0.3, pose.pupil)
        d.ellipse(self._box(ix, iy, pr), fill=PUPIL)
        hr = ir * 0.13 * (1 + 0.8 * max(0.0, pose.sparkle))
        d.ellipse(self._box(ix - ir * 0.32, iy - ir * 0.34, hr), fill=HIGHLIGHT)
        if pose.sparkle > 0.02:
            d.ellipse(self._box(ix + ir * 0.36, iy - ir * 0.06, ir * 0.08 * pose.sparkle), fill=HIGHLIGHT)

        xs = [self.cx - 1.1 * r + 2.2 * r * i / 24 for i in range(25)]
        width = max(2, self.ss * 2)
        top = [(x, min(self._upper_edge(pose, x), self._lower_edge(pose, x))) for x in xs]
        bottom = [(x, self._lower_edge(pose, x)) for x in xs]
        d.polygon([(xs[0], -1)] + top + [(xs[-1], -1)], fill=lid)
        d.polygon([(xs[0], self.big[1] + 1)] + bottom + [(xs[-1], self.big[1] + 1)], fill=lid)
        d.line(top, fill=LID_EDGE, width=width)
        if pose.lower > 0.02 or pose.squint > 0.02:
            d.line(bottom, fill=LID_EDGE, width=width)

        self._draw_lashes(d, pose, WATCHING_LID if watching else UPPER_LID)
        img = Image.composite(img, self.outside, self.mask)
        if self.ss > 1:
            img = img.reduce(self.ss)
        return img
