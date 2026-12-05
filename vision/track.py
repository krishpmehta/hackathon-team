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


def camera(view_port=None):
    try:
        from camera import frames
    except ImportError as exc:
        raise SystemExit(f"track: no camera: {exc}. vision/camera.py must provide frames().")
    return frames(view_port=view_port)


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


REACTIONS_PAGE = """<!doctype html><meta name=viewport content="width=device-width">
<title>Owl reactions</title>
<style>
body{margin:0;background:#111;color:#eee;font:15px system-ui;display:flex;flex-wrap:wrap;gap:16px;padding:12px}
#w{position:relative;flex:0 1 800px}#w img,#w canvas{display:block;width:100%}#w canvas{position:absolute;top:0;left:0}
#p{flex:1 1 280px}.big{font-size:26px;font-weight:600;margin:4px 0 14px}.row{color:#999;margin-top:10px}
.mood{display:inline-block;padding:6px 14px;border-radius:8px;font-size:26px;font-weight:600}
.angry{background:#c62828}.focused{background:#1565c0}.neutral{background:#424242}.excited{background:#ef6c00}
#log{font:13px ui-monospace,monospace;color:#bbb;white-space:pre;margin-top:6px}
</style>
<div id=w><img id=v><canvas id=c></canvas></div>
<div id=p>
<div class=row>Owl's eyes</div><div class=big id=eyes>-</div>
<div class=row>Head mood</div><div id=mood class="mood neutral">-</div>
<div class=row>Camera sees</div><div class=big id=sees>-</div>
<div class=row>Phone reaction time</div><div class=big id=lat>-</div>
<div class=row>Latest reactions</div><div id=log></div>
<div class=row>yellow = person the owl follows (dot = where it looks), green = other people, red = phone</div>
</div>
<script>
const v=document.getElementById('v'),c=document.getElementById('c'),g=c.getContext('2d'),$=id=>document.getElementById(id);
v.src=location.protocol+'//'+location.hostname+':VIEWPORT/stream.mjpg';
async function tick(){
  try{
    const s=await (await fetch('/state')).json();
    c.width=v.clientWidth;c.height=v.clientHeight;g.clearRect(0,0,c.width,c.height);g.lineWidth=3;g.font='16px system-ui';
    for(const o of s.objects){
      const f=s.followed&&o.box.join()==s.followed.join();
      g.strokeStyle=g.fillStyle=o.label=='phone'?'#ff4d4d':(f?'#ffd600':'#4dff4d');g.lineWidth=f?5:3;
      const x=o.box[0]*c.width,y=o.box[1]*c.height;g.strokeRect(x,y,(o.box[2]-o.box[0])*c.width,(o.box[3]-o.box[1])*c.height);
      g.fillText((f?'following  ':'')+o.label+' '+Math.round(o.conf*100)+'%'+(o.dist_m!=null?' '+o.dist_m.toFixed(2)+' m':''),x+4,y+18);
    }
    if(s.aim&&s.present){g.fillStyle='#ffd600';g.beginPath();g.arc((s.aim[0]+1)/2*c.width,(s.aim[1]+1)/2*c.height,9,0,7);g.fill();}
    $('eyes').textContent=s.eyes;$('sees').textContent=s.sees;
    $('mood').textContent=s.mood||'neutral';$('mood').className='mood '+(s.mood||'neutral');
    $('lat').textContent=s.latency_ms==null?'-':s.latency_ms+' ms after the phone first appeared';
    $('log').textContent=s.log.join('\\n');
  }catch(e){$('eyes').textContent='no connection to track.py'}
  setTimeout(tick,100);
}
tick();
</script>"""


class Reactions:
    """Serves a page showing what the camera sees and how the owl reacts."""
    def __init__(self, port, view_port):
        self.state = {"objects": [], "log": [], "eyes": "-", "sees": "-", "mood": None}
        self.log = []
        page = REACTIONS_PAGE.replace("VIEWPORT", str(view_port)).encode()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                if self.path == "/":
                    body, ctype = page, "text/html"
                elif self.path == "/state":
                    body, ctype = json.dumps(owner.state).encode(), "application/json"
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

    def update(self, frame, logic, events):
        now = time.strftime("%H:%M:%S")
        for e in events:
            if e["type"] == "robot_mood" and e["mood"] == "excited":
                self.log.append(f"{now}  EXCITED ({logic.excited_why}) -> sparkling eyes, head bobs")
            elif e["type"] == "robot_mood":
                self.log.append(f"{now}  head mood -> {e['mood']}")
            elif e["type"] == "person" and not e["present"]:
                self.log.append(f"{now}  person gone -> eyes idle")
        if logic.phone_seen and not self.state.get("phone"):
            self.log.append(f"{now}  PHONE -> eyes turn red and squint ({1000 * logic.phone_latency:.0f} ms)")
        if logic.present and not self.state.get("present"):
            self.log.append(f"{now}  person -> eyes greet, then follow")
        self.log = self.log[-12:]
        labels = [o["label"] for o in frame.get("objects", [])]
        people, phones = labels.count("person"), labels.count("phone")
        self.state = {
            "objects": frame.get("objects", []), "followed": logic.followed, "aim": logic.aim,
            "present": logic.present, "phone": logic.phone_seen, "mood": logic.mood,
            "eyes": "RED and squinting at the phone" if logic.phone_seen else
                    f"excited: wide, sparkling ({logic.excited_why})" if logic.mood == "excited" else
                    "watching you" if logic.present else "idle (blinking, looking around)",
            "sees": f"{people} {'person' if people == 1 else 'people'}, {phones} phone{'' if phones == 1 else 's'}",
            "latency_ms": None if logic.phone_latency is None else round(1000 * logic.phone_latency),
            "log": list(reversed(self.log)),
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
    frames = recording(a.source) if a.source else camera(a.view)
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
