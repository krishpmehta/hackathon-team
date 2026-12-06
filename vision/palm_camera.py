"""Run a small palm model off the camera loop, using only the latest JPEG."""

import sys
import threading
import time
from pathlib import Path

MODEL = Path(__file__).with_name("models") / "palm_detection_mediapipe_2023feb.onnx"
SIZE = 192


class PalmDetector:
    def __init__(self, path=MODEL):
        sys.path.append(str(Path(__file__).with_name("wave-lib")))
        import cv2
        import numpy as np

        self.cv, self.np = cv2, np
        cv2.setNumThreads(1)
        self.net = cv2.dnn.readNet(str(path))
        # MediaPipe palm anchors, in the model's grid order.
        self.anchors = np.array([
            ((x + 0.5) / grid, (y + 0.5) / grid)
            for grid, repeats in ((24, 2), (12, 6))
            for y in range(grid) for x in range(grid) for _ in range(repeats)
        ])

    def detect(self, jpeg, box):
        cv, np = self.cv, self.np
        image = cv.imdecode(np.frombuffer(jpeg, np.uint8), cv.IMREAD_COLOR)
        if image is None:
            return []
        height, width = image.shape[:2]
        x1, y1, x2, y2 = box
        span, body = x2 - x1, y2 - y1
        left = max(0, round((x1 - 0.85 * span) * width))
        right = min(width, round((x2 + 0.85 * span) * width))
        top = max(0, round((y1 - 0.24 * body) * height))
        bottom = min(height, round((y1 + 0.61 * body) * height))
        if right <= left or bottom <= top:
            return []
        crop = image[top:bottom, left:right]
        scale = SIZE / max(crop.shape[:2])
        w, h = round(crop.shape[1] * scale), round(crop.shape[0] * scale)
        pad_x, pad_y = (SIZE - w) // 2, (SIZE - h) // 2
        padded = np.zeros((SIZE, SIZE, 3), dtype=np.float32)
        padded[pad_y:pad_y + h, pad_x:pad_x + w] = cv.resize(crop, (w, h))[:, :, ::-1] / 255.0
        self.net.setInput(padded[None, ...])
        boxes, scores = self.net.forward(self.net.getUnconnectedOutLayersNames())
        # A logit of 0.62 is about 65% confidence.
        scores = scores[0, :, 0]
        candidates = np.flatnonzero(scores > 0.62)
        if not candidates.size:
            return []
        coords = boxes[0, candidates, :4]
        centers = coords[:, :2] + SIZE * self.anchors[candidates]
        bounds = np.column_stack((centers - coords[:, 2:] / 2, coords[:, 2:]))
        keep = cv.dnn.NMSBoxes(bounds.tolist(), scores[candidates].tolist(), 0.62, 0.3)
        return [((left + (centers[i, 0] - pad_x) / scale) / width,
                 (top + (centers[i, 1] - pad_y) / scale) / height) for i in keep]


class PalmWorker:
    def __init__(self, view):
        self.detector = PalmDetector()
        self.view = view
        self.person = None
        self.result = None
        self.used = -1
        threading.Thread(target=self.run, name="palm-detector", daemon=True).start()

    def run(self):
        seen = -1
        while True:
            time.sleep(0.10)
            box = self.person
            if box is None:
                continue
            with self.view.cond:
                jpeg, seq = self.view.jpeg, self.view.seq
            if jpeg is None or seq == seen:
                continue
            seen = seq
            timestamp = time.monotonic()
            self.result = (seq, timestamp, self.detector.detect(jpeg, box))

    def annotate(self, frame, person):
        self.person = person
        result = self.result
        if person is not None and result and result[0] != self.used:
            self.used, timestamp, palms = result
            if time.monotonic() - timestamp <= 0.4:
                frame["palms"] = palms
