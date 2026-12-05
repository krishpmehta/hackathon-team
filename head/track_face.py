"""Stand-in face tracker for focused mode: OAK-D face detection -> person events.

Runs in the 64-bit camera container (vision/run.sh). It sends the same "person"
event to the head and eye daemons; any other producer of that event (such as the
planned person/phone tracker in vision/) can replace it without changes elsewhere.

One-time setup on the Pi (the container is wiped after each run, so install to ~/oak):
    cp ~/owl-head/track_face.py ~/oak/
    bash ~/oak/run.sh pip install -q --target /work/pylib blobconverter
Run:
    cd ~/oak && bash run.sh python3 track_face.py
The first run downloads the face model to ~/oak/models.
"""
import argparse
import json
import os
import socket
import sys
import time

sys.path.insert(0, "/work/pylib")

MODEL = "face-detection-retail-0004"


def socket_path(name):
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and os.path.isdir(runtime):
        return os.path.join(runtime, name + ".sock")
    return f"/tmp/{name}-{os.getuid()}.sock"


def send(event, name):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            sock.sendto(json.dumps(event).encode(), socket_path(name))
        return True
    except OSError:
        return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--blob", help="model blob; default downloads face-detection-retail-0004")
    ap.add_argument("--confidence", type=float, default=0.6)
    ap.add_argument("--fps", type=float, default=15)
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()

    import depthai as dai
    blob = a.blob
    if not blob:
        import blobconverter
        blob = blobconverter.from_zoo(name=MODEL, shaves=6, output_dir="/work/models")

    pipeline = dai.Pipeline()
    cam = pipeline.create(dai.node.ColorCamera)
    cam.setPreviewSize(300, 300)
    cam.setPreviewKeepAspectRatio(False)              # use the full field of view
    cam.setInterleaved(False)
    cam.setColorOrder(dai.ColorCameraProperties.ColorOrder.BGR)
    cam.setFps(a.fps)
    nn = pipeline.create(dai.node.MobileNetDetectionNetwork)
    nn.setBlobPath(blob)
    nn.setConfidenceThreshold(a.confidence)
    nn.input.setBlocking(False)
    cam.preview.link(nn.input)
    out = pipeline.create(dai.node.XLinkOut)
    out.setStreamName("faces")
    nn.out.link(out.input)

    with dai.Device(pipeline) as device:
        q = device.getOutputQueue("faces", maxSize=4, blocking=False)
        print("tracking faces; sending person events to owl-head and owl-eyes", flush=True)
        while True:
            dets = q.get().detections
            if not dets:
                continue                               # the daemons time out on their own
            d = max(dets, key=lambda d: (d.xmax - d.xmin) * (d.ymax - d.ymin))   # nearest face
            x = (d.xmin + d.xmax) - 1                  # 0..1 centre -> -1..1
            y = (d.ymin + d.ymax) - 1
            event = {"type": "person", "present": True, "x": round(x, 3), "y": round(y, 3)}
            send(event, "owl-head")
            send(event, "owl-eyes")
            if a.verbose:
                print(f"{time.monotonic():.2f} x {x:+.2f} y {y:+.2f} conf {d.confidence:.2f}", flush=True)


if __name__ == "__main__":
    main()
