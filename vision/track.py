"""The live loop on the Pi: camera frames -> logic -> head and eye daemons.

    python3 track.py --moods                      # camera, send to owl-head and owl-eyes
    python3 track.py --dry-run                    # camera, print events instead
    python3 track.py --moods --verbose --view 8080   # also print sends and serve the live view
    python3 track.py --from runs/x.jsonl --moods  # recording at its own pace, real sends
    python3 track.py --moods --view 8090 --reactions 8091   # page with the owl's live reactions

Frames come from vision/camera.py, which must provide frames(): an iterator of dicts
in the recording format (see logic.py). Events are sent with send() from head/link.py;
set OWL_HEAD_DIR if head/ is not next to vision/.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from logic import Logic, targets  # noqa: E402


def recording(path):
    from replay import read_frames
    start = None
    for frame in read_frames(path):
        if start is None:
            start = time.monotonic() - frame["t"]
        time.sleep(max(0.0, start + frame["t"] - time.monotonic()))
        yield frame


def camera(view_port=None, view=None):
    try:
        from camera import frames
    except ImportError as exc:
        raise SystemExit(f"track: no camera: {exc}. vision/camera.py must provide frames().")
    return frames(view_port=view_port, view=view)


def show(event, name, ok=None):
    mark = "" if ok is None else ("  sent" if ok else "  NOT SENT (daemon not running?)")
    print(f"{time.monotonic():10.2f}  {name:<9} {json.dumps(event)}{mark}", flush=True)


def sender(dry_run, verbose):
    if dry_run:
        return show
    sys.path.insert(0, os.environ.get("OWL_HEAD_DIR", os.path.join(HERE, "..", "head")))
    from link import send
    if not verbose:
        return send
    return lambda event, name: show(event, name, send(event, name))


REACTIONS_PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lucy&rsquo;s View</title>
<style>
  :root { --bg: #26272b; --line: #3b3c41; --text: #ffffff; --muted: #9b9ca1; --accent: #e8913a; }
  * { box-sizing: border-box; }
  body { margin: 0; min-height: 100vh; background: var(--bg); color: var(--text);
         font: 14px/1.5 "Segoe UI", system-ui, Roboto, sans-serif; display: flex; flex-direction: column; }
  nav { display: flex; align-items: center; gap: 36px; padding: 18px 40px; border-bottom: 1px solid var(--line);
        font-size: 11px; letter-spacing: .14em; text-transform: uppercase; color: var(--muted); }
  nav .logo { font: 700 21px/1 "Century Gothic", Futura, "Avenir Next", "Segoe UI", sans-serif; letter-spacing: .01em; color: var(--text); text-transform: none; }
  nav .logo span { font-weight: 400; color: var(--muted); }
  main { flex: 1; display: grid; grid-template-columns: minmax(280px, 1fr) minmax(0, 1.9fr); gap: 56px;
         align-items: center; padding: 40px 40px 48px 72px; }
  @media (max-width: 1000px) { main { grid-template-columns: 1fr; padding: 32px 24px; } }
  h1 { margin: 0; font: 700 64px/1.05 "Century Gothic", Futura, "Avenir Next", "Segoe UI", sans-serif; letter-spacing: -.01em; }
  #mood { transition: color .3s; }
  .angry { color: #e5534b; } .watching { color: #ffffff; } .excited { color: #e8913a; }
  #detail { color: var(--muted); font-size: 15px; margin-top: 14px; }
  .label { margin: 48px 0 12px; color: var(--accent);
           font-size: 11px; font-weight: 600; letter-spacing: .16em; text-transform: uppercase; }
  #log { list-style: none; margin: 0; padding: 0; }
  #log li { padding: 7px 0; color: var(--text); font-size: 14px; }
  #log li:nth-child(n+3) { color: var(--muted); }
  #eye-preview { display:block; width:min(100%, 280px); aspect-ratio:280/160; margin:.5rem 0 0; border-radius:12px; background:#1e1e1e; }
  #eye-preview[hidden] { display:none; }
  .card { position: relative; }
  .card img, .card canvas { display: block; width: 100%; }
  .card canvas { position: absolute; top: 0; left: 0; }
</style>
</head>
<body>
<nav><span class="logo">Lucy&rsquo;s <span>View</span></span></nav>
<main>
  <section>
    <h1 id="mood" class="watching">Watching</h1>
    <img id="eye-preview" alt="Live view of Lucy’s animated eyes" width="280" height="160" hidden>
  </section>
  <div class="card"><img id="v" alt=""><canvas id="c"></canvas></div>
</main>
<script>
const v = document.getElementById('v'), c = document.getElementById('c'), g = c.getContext('2d');
const $ = id => document.getElementById(id);
v.src = location.protocol + '//' + location.hostname + ':VIEWPORT/stream.mjpg';
const seen = {};
function put(id, text) { if (seen[id] !== text) { seen[id] = text; $(id).textContent = text; } }
function draw(s) {                                   // the original overlay: yellow = followed, green = others, red = phone
  c.width = v.clientWidth; c.height = v.clientHeight; g.clearRect(0, 0, c.width, c.height);
  g.lineWidth = 3; g.font = '16px system-ui';
  for (const o of s.objects) {
    const f = s.followed && o.box.join() == s.followed.join();
    g.strokeStyle = g.fillStyle = o.label == 'phone' ? '#ff4d4d' : (f ? '#ffd600' : '#4dff4d'); g.lineWidth = f ? 5 : 3;
    const x = o.box[0] * c.width, y = o.box[1] * c.height;
    g.strokeRect(x, y, (o.box[2] - o.box[0]) * c.width, (o.box[3] - o.box[1]) * c.height);
    g.fillText((f ? 'following  ' : '') + o.label + ' ' + Math.round(o.conf * 100) + '%' + (o.dist_m != null ? '  ' + o.dist_m.toFixed(2) + ' m' : ''), x + 4, y + 18);
  }
  if (s.aim && s.present) { g.fillStyle = '#ffd600'; g.beginPath(); g.arc((s.aim[0] + 1) / 2 * c.width, (s.aim[1] + 1) / 2 * c.height, 9, 0, 7); g.fill(); }
}
const eyePreview = $('eye-preview');
let previewUrl;
async function updateEyes() {
  try {
    const response = await fetch('/eyes.jpg', {cache: 'no-store'});
    if (response.ok) {
      const url = URL.createObjectURL(await response.blob());
      eyePreview.src = url;
      eyePreview.hidden = false;
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      previewUrl = url;
      return;
    }
  } catch (error) {
    // Hide the preview while the eye renderer is unavailable.
  }
  eyePreview.hidden = true;
}
async function tick() {
  try {
    const s = await (await fetch('/state', {cache: 'no-store'})).json();
    draw(s);
    put('mood', s.mood_label);
    if ($('mood').className !== s.mood_key) $('mood').className = s.mood_key;
  } catch (e) {}
  if (!document.hidden) await updateEyes();
  setTimeout(tick, 200);
}
tick();
</script>
</body>
</html>"""

MOODS = {"angry": "Angry", "excited": "Excited", "watching": "Watching"}   # the only three moods shown


class Reactions:
    """Serves the live page: Lucy's mood, the last few reactions and the camera."""
    def __init__(self, port, view_port):
        self.state = {"objects": [], "log": [], "mood_key": "watching", "mood_label": "Watching",
                      "person": "No", "phone_text": "No"}
        self.log, self.last = [], {"present": False, "phone": False, "excited": False}
        page = REACTIONS_PAGE.replace("VIEWPORT", str(view_port)).encode()
        owner = self
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        default_socket = Path(runtime) / "owl-eyes.sock" if runtime else Path(f"/tmp/owl-eyes-{os.getuid()}.sock")
        preview = Path(os.environ.get("OWL_EYES_SOCK", default_socket)).with_suffix(".jpg")

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                if self.path == "/":
                    body, ctype = page, "text/html; charset=utf-8"
                elif self.path == "/state":
                    body, ctype = json.dumps(owner.state).encode(), "application/json"
                elif self.path == "/eyes.jpg":
                    try:
                        with preview.open("rb") as frame:
                            if time.time() - os.fstat(frame.fileno()).st_mtime > 2:
                                return self.send_error(503, "Eye preview is offline")
                            body, ctype = frame.read(), "image/jpeg"
                    except OSError:
                        return self.send_error(503, "Eye preview is offline")
                else:
                    return self.send_error(404)
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()

    def _add(self, text):
        self.log = ([[time.strftime("%H:%M"), text]] + self.log)[:5]

    def update(self, frame, logic, events):
        excited = float(frame["t"]) < logic.excited_until
        now = {"present": logic.present, "phone": logic.phone_seen, "excited": excited}
        if now["phone"] and not self.last["phone"]:
            self._add("Phone seen, angry")
        if now["excited"] and not self.last["excited"]:
            self._add("Saw a hand wave, excited")
        if now["present"] and not self.last["present"]:
            self._add("Person seen")
        if self.last["present"] and not now["present"]:
            self._add("Person left")
        self.last = now
        key = "angry" if now["phone"] else "excited" if excited else "watching"
        followed = next((o for o in frame.get("objects", []) if o["box"] == logic.followed), None)
        dist = followed.get("dist_m") if followed else None
        self.state = {
            "objects": frame.get("objects", []), "followed": logic.followed, "aim": logic.aim, "present": logic.present,
            "mood_key": key, "mood_label": MOODS[key],
            "person": ("Yes" + (f", {dist:.1f} m" if dist is not None else "")) if logic.present else "No",
            "phone_text": "Yes" if logic.phone_seen else "No", "log": self.log,
            "latency_ms": None if logic.phone_latency is None else round(1000 * logic.phone_latency),  # debugging
        }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--phone-rule", choices=("hand", "any"), default="hand")
    ap.add_argument("--moods", action="store_true", help="also switch the head's mood")
    ap.add_argument("--dry-run", action="store_true", help="print events instead of sending them")
    ap.add_argument("--verbose", action="store_true", help="print every event as it is sent")
    ap.add_argument("--view", type=int, metavar="PORT", help="also serve the camera's live view on PORT")
    ap.add_argument("--reactions", type=int, metavar="PORT", help="serve a page with the owl's live reactions on PORT")
    ap.add_argument("--from", dest="source", metavar="JSONL", help="replay a recording instead of the camera")
    a = ap.parse_args()

    send = sender(a.dry_run, a.verbose)
    logic = Logic(phone_rule=a.phone_rule, moods=a.moods)
    palms = None
    if a.source:
        frames = recording(a.source)
    else:
        from camera import View
        from palm_camera import PalmWorker
        view = View(a.view or 8090)
        palms = PalmWorker(view)
        frames = camera(view=view)
    reactions = Reactions(a.reactions, a.view or 8080) if a.reactions else None
    print(f"track: phone rule {a.phone_rule}, moods {'on' if a.moods else 'off'}", file=sys.stderr, flush=True)
    ages = []
    try:
        for frame in frames:
            if a.verbose and not a.source:
                ages.append(time.monotonic() - frame["t"])        # same clock in the container
                if len(ages) == 30:
                    print(f"frames arrive {1000 * sum(ages) / len(ages):.0f} ms old on average "
                          f"(max {1000 * max(ages):.0f} ms)", flush=True)
                    ages = []
            if palms:
                palms.annotate(frame, logic.followed if logic.present else None)
            was_seen = logic.phone_seen
            events = logic.update(frame)
            for event in events:
                for name in targets(event):
                    send(event, name)
            if reactions:
                reactions.update(frame, logic, events)
            if a.verbose and logic.phone_seen and not was_seen:
                print(f"phone confirmed {1000 * logic.phone_latency:.0f} ms after first sighting", flush=True)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
