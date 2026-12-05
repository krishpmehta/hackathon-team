"""OAK-D camera: finds people and phones, measures how far away they are, shows it live.

YOLOv8n (COCO) runs on the camera's own chip, so the Pi's CPU stays free. Each
detection gets a distance from the stereo depth cameras.

As a program it serves a live view with boxes at http://<pi>:8080 (from the Mac:
http://100.101.144.87:8080), prints what it sees, and can record frames to a file:

    cd ~/oak && bash run.sh python3 camera.py
    bash run.sh python3 camera.py --record runs/phone_in_hand.jsonl
    bash run.sh python3 camera.py --no-depth          # if the stereo cameras give trouble
    bash run.sh python3 camera.py --model tiny        # older YOLOv4-tiny, for comparison

As a library (used by track.py) it yields one frame per model result:

    from camera import frames
    for frame in frames(view_port=8080):    # view_port=None: no live view
        ...

A frame is the contract between the camera and the logic (see README.md):
    {"t": 12.34, "objects": [{"label": "person", "conf": 0.87,
      "box": [xmin, ymin, xmax, ymax], "dist_m": 1.42}, ...]}
t is a monotonic clock in seconds, box is normalised 0-1 in the image, dist_m is
metres or null. Only "person" and "phone" appear. Confidence is deliberately low
(0.3); the logic applies the real per-class thresholds.

One-time setup on the Pi (the container is wiped after each run, so it installs to ~/oak):
    bash ~/oak/run.sh pip install -q --target /work/pylib blobconverter
The first run downloads the model to ~/oak/models.
"""
import argparse
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, "/work/pylib")

LABELS = {0: "person", 67: "phone"}            # COCO class ids we keep
MODEL_DIR = "/work/models" if os.path.isdir("/work") else os.path.join(os.path.dirname(__file__), "models")
VIDEO_W, VIDEO_H = 640, 352                     # live view size; same crop the model sees

MODELS = {
    # name: (zoo name, zoo type, input w, input h, anchors, anchor masks)
    "yolov8": ("yolov8n_coco_640x352", "depthai", 640, 352, [], {}),
    "tiny": ("yolo-v4-tiny-tf", "intel", 416, 416,
             [10, 14, 23, 27, 37, 58, 81, 82, 135, 169, 344, 319],
             {"side26": [1, 2, 3], "side13": [3, 4, 5]}),
}

# Live view: boxes at or above SURE are drawn solid; weaker ones dimmed and dashed.
SURE = 0.5
PAGE = """<!doctype html><meta name=viewport content="width=device-width">
<title>Owl camera</title>
<style>body{margin:0;background:#111;color:#eee;font:14px system-ui}#w{position:relative;display:inline-block}
img,canvas{display:block;width:min(100vw,960px)}canvas{position:absolute;top:0;left:0}
#s{padding:8px 10px}#k{padding:0 10px 10px;color:#999}</style>
<div id=w><img id=v src=/stream.mjpg><canvas id=c></canvas></div><div id=s>waiting...</div>
<div id=k>green = person, red = phone. Solid = confidence &ge; SURE%, dashed = weaker.</div>
<script>
const v=document.getElementById('v'),c=document.getElementById('c'),s=document.getElementById('s'),g=c.getContext('2d');
async function tick(){
  try{
    const d=await (await fetch('/dets')).json();
    c.width=v.clientWidth;c.height=v.clientHeight;g.clearRect(0,0,c.width,c.height);
    g.lineWidth=3;g.font='16px system-ui';
    for(const o of d.objects){
      const sure=o.conf>=SURE/100;
      g.globalAlpha=sure?1:0.55;g.setLineDash(sure?[]:[8,6]);
      g.strokeStyle=g.fillStyle=o.label=='phone'?'#ff4d4d':'#4dff4d';
      const x=o.box[0]*c.width,y=o.box[1]*c.height,w=(o.box[2]-o.box[0])*c.width,h=(o.box[3]-o.box[1])*c.height;
      g.strokeRect(x,y,w,h);
      g.fillText(o.label+' '+Math.round(o.conf*100)+'%'+(o.dist_m!=null?'  '+o.dist_m.toFixed(2)+' m':''),x+4,y+18);
    }
    g.globalAlpha=1;
    s.textContent=d.rate.toFixed(1)+' results/s  |  '+(d.objects.length?d.objects.map(o=>o.label+' '+Math.round(o.conf*100)+'%').join(', '):'nothing')+(d.recording?'  |  recording':'');
  }catch(e){s.textContent='no connection to the camera'}
  setTimeout(tick,100);
}
tick();
</script>""".replace("SURE", str(int(SURE * 100)))


# Live view --------------------------------------------------------------------
class View:
    """Holds the latest JPEG and frame for the web server; the camera loop fills it."""
    def __init__(self, port):
        self.cond = threading.Condition()
        self.jpeg, self.seq = None, 0
        self.status = {"objects": [], "rate": 0.0, "recording": False}
        server = ThreadingHTTPServer(("0.0.0.0", port), _handler(self))
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()

    def put_jpeg(self, jpeg):
        with self.cond:
            self.jpeg, self.seq = jpeg, self.seq + 1
            self.cond.notify_all()


def _handler(view):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path == "/":
                self._reply("text/html", PAGE.encode())
            elif self.path == "/dets":
                self._reply("application/json", json.dumps(view.status).encode())
            elif self.path == "/stream.mjpg":
                self._stream()
            else:
                self.send_error(404)

        def _reply(self, ctype, body):
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

        def _stream(self):
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            seen = -1
            try:
                while True:
                    with view.cond:
                        view.cond.wait_for(lambda: view.seq != seen, timeout=2)
                        jpeg, seen = view.jpeg, view.seq
                    if jpeg is not None:
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                         + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass

    return Handler


# Camera -------------------------------------------------------------------------
def to_frame(t, detections, depth):
    """Depthai detections -> contract frame (people and phones only, largest first)."""
    objects = []
    for d in detections:
        label = LABELS.get(d.label)
        if label is None:
            continue
        dist = None
        if depth and d.spatialCoordinates.z > 0:
            dist = round(d.spatialCoordinates.z / 1000, 2)
        box = [round(max(0.0, min(1.0, v)), 3) for v in (d.xmin, d.ymin, d.xmax, d.ymax)]
        objects.append({"label": label, "conf": round(d.confidence, 2), "box": box, "dist_m": dist})
    objects.sort(key=lambda o: -(o["box"][2] - o["box"][0]) * (o["box"][3] - o["box"][1]))
    return {"t": round(t, 3), "objects": objects}


def _pipeline(dai, model, blob, fps, confidence, depth):
    _, _, w, h, anchors, masks = model
    p = dai.Pipeline()

    cam = p.create(dai.node.ColorCamera)
    cam.setBoardSocket(dai.CameraBoardSocket.CAM_A)
    cam.setResolution(dai.ColorCameraProperties.SensorResolution.THE_1080_P)
    cam.setIspScale(1, 3)                       # 640 x 360, full field of view
    cam.setVideoSize(VIDEO_W, VIDEO_H)          # centre crop, matching the model's input
    cam.setPreviewSize(w, h)
    cam.setInterleaved(False)
    cam.setColorOrder(dai.ColorCameraProperties.ColorOrder.BGR)
    cam.setFps(fps)

    if depth:
        nn = p.create(dai.node.YoloSpatialDetectionNetwork)
        left, right = p.create(dai.node.MonoCamera), p.create(dai.node.MonoCamera)
        for mono, socket in ((left, dai.CameraBoardSocket.CAM_B), (right, dai.CameraBoardSocket.CAM_C)):
            mono.setBoardSocket(socket)
            mono.setResolution(dai.MonoCameraProperties.SensorResolution.THE_480_P)
            mono.setFps(fps)
        stereo = p.create(dai.node.StereoDepth)
        stereo.setDefaultProfilePreset(dai.node.StereoDepth.PresetMode.DEFAULT)
        stereo.setLeftRightCheck(True)
        stereo.setDepthAlign(dai.CameraBoardSocket.CAM_A)
        left.out.link(stereo.left)
        right.out.link(stereo.right)
        stereo.depth.link(nn.inputDepth)
        nn.setBoundingBoxScaleFactor(0.4)       # measure depth in the middle of the box
        nn.setDepthLowerThreshold(200)          # mm
        nn.setDepthUpperThreshold(8000)
    else:
        nn = p.create(dai.node.YoloDetectionNetwork)

    nn.setBlobPath(blob)
    nn.setConfidenceThreshold(confidence)
    nn.setNumClasses(80)
    nn.setCoordinateSize(4)
    nn.setAnchors(anchors)
    nn.setAnchorMasks(masks)
    nn.setIouThreshold(0.5)
    nn.input.setBlocking(False)
    nn.input.setQueueSize(1)
    cam.preview.link(nn.input)

    out = p.create(dai.node.XLinkOut)
    out.setStreamName("dets")
    nn.out.link(out.input)

    enc = p.create(dai.node.VideoEncoder)
    enc.setDefaultProfilePreset(fps, dai.VideoEncoderProperties.Profile.MJPEG)
    enc.setQuality(70)
    cam.video.link(enc.input)
    jpg = p.create(dai.node.XLinkOut)
    jpg.setStreamName("jpeg")
    enc.bitstream.link(jpg.input)
    return p


def frames(model="yolov8", depth=True, fps=15, confidence=0.3, view_port=None, view=None):
    """Yield one contract frame per model result. Optionally serve the live view.

    Pass view_port to start a live view, or an existing View as view.
    """
    import blobconverter
    import depthai as dai

    spec = MODELS[model]
    blob = blobconverter.from_zoo(name=spec[0], zoo_type=spec[1], shaves=6, output_dir=MODEL_DIR)
    if view is None and view_port:
        view = View(view_port)

    with dai.Device(_pipeline(dai, spec, blob, fps, confidence, depth)) as device:
        print(f"camera: {device.getDeviceName()}, USB {device.getUsbSpeed().name}, "
              f"model {spec[0]}, depth {'on' if depth else 'off'}", flush=True)
        qdet = device.getOutputQueue("dets", maxSize=4, blocking=False)
        qjpg = device.getOutputQueue("jpeg", maxSize=2, blocking=False) if view else None
        count, window = 0, time.monotonic()
        while True:
            busy = False
            if qjpg is not None:
                pkt = qjpg.tryGet()
                if pkt is not None:
                    view.put_jpeg(bytes(pkt.getData()))
                    busy = True
            msg = qdet.tryGet()
            if msg is not None:
                now = time.monotonic()
                frame = to_frame(now, msg.detections, depth)
                if view:
                    count += 1
                    if now - window >= 1:
                        view.status["rate"] = count / (now - window)
                        count, window = 0, now
                    view.status = dict(view.status, objects=frame["objects"])
                yield frame
                busy = True
            if not busy:
                time.sleep(0.003)


# Program ------------------------------------------------------------------------
def describe(frame):
    parts = [f"{o['label']} {o['conf']:.0%}" + (f" {o['dist_m']:.2f}m" if o["dist_m"] else "")
             for o in frame["objects"]]
    return "  ".join(parts) or "nothing"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", choices=sorted(MODELS), default="yolov8")
    ap.add_argument("--confidence", type=float, default=0.3, help="lowest confidence reported (default 0.3)")
    ap.add_argument("--fps", type=float, default=15)
    ap.add_argument("--port", type=int, default=8080, help="live view port; 0 turns the view off")
    ap.add_argument("--no-depth", action="store_true", help="skip the stereo cameras")
    ap.add_argument("--record", metavar="FILE", help="append every frame to FILE as JSON lines")
    a = ap.parse_args()

    view = View(a.port) if a.port else None
    if view:
        print(f"live view on port {a.port}: http://100.101.144.87:{a.port} from the Mac   (Ctrl-C to stop)",
              flush=True)
    out = None
    if a.record:
        os.makedirs(os.path.dirname(a.record) or ".", exist_ok=True)
        out = open(a.record, "a")
        if view:
            view.status["recording"] = True
        print("recording to", a.record, flush=True)

    last_print, last_line, n = 0.0, None, 0
    try:
        for frame in frames(a.model, not a.no_depth, a.fps, a.confidence, view=view):
            if out:
                out.write(json.dumps(frame) + "\n")
                n += 1
            line = describe(frame)
            now = frame["t"]
            if now - last_print >= 0.5 and (line != last_line or now - last_print >= 3):
                rate = view.status["rate"] if view else 0
                print(f"{time.strftime('%H:%M:%S')}  {rate:4.1f}/s  {line}", flush=True)
                last_print, last_line = now, line
    except KeyboardInterrupt:
        pass
    finally:
        if out:
            out.close()
            print(f"saved {n} frames to {a.record}", flush=True)


if __name__ == "__main__":
    main()
