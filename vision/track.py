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


REACTIONS_PAGE = r"""<!doctype html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Lucy · live</title>
<style>
:root{--green:#009682;--blue:#4664AA;--red:#A22223;--orange:#DF9B1B;--grey:#8c8c8c;
  --ink:#1f1f1f;--soft:#5f6368;--panel:#f4f6f6;--line:#e3e7e7;--mood:var(--grey)}
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:#fff;color:var(--ink);
  font:16px/1.4 "Segoe UI",system-ui,-apple-system,Roboto,Helvetica,Arial,sans-serif}
body{display:flex;flex-direction:column}
header{display:flex;align-items:center;gap:14px;padding:14px 28px;border-bottom:4px solid var(--green)}
.brand{font-weight:700;font-size:24px;letter-spacing:.2px}
.brand b{color:var(--green)}
.sub{color:var(--soft);font-size:15px}
.live{margin-left:auto;display:flex;align-items:center;gap:8px;color:var(--soft);font-size:14px;font-weight:600}
.dot{width:10px;height:10px;border-radius:50%;background:var(--green);animation:pulse 1.6s infinite}
.live.off .dot{background:var(--grey);animation:none}
@keyframes pulse{0%{box-shadow:0 0 0 0 rgba(0,150,130,.5)}70%{box-shadow:0 0 0 10px rgba(0,150,130,0)}100%{box-shadow:0 0 0 0 rgba(0,150,130,0)}}
main{flex:1;display:grid;grid-template-columns:minmax(0,1fr) 380px;gap:24px;padding:24px 28px;min-height:0}
.cam{position:relative;align-self:start;aspect-ratio:640/352;border-radius:18px;overflow:hidden;background:var(--panel);
  box-shadow:0 8px 30px rgba(0,0,0,.08);border:1px solid var(--line)}
.cam img,.cam canvas{display:block;width:100%;height:100%;object-fit:cover;position:relative;z-index:1}
.cam .wait{position:absolute;inset:0;display:grid;place-items:center;color:var(--grey);font-size:18px}
.cam canvas{position:absolute;inset:0;z-index:2}
.side{display:flex;flex-direction:column;gap:18px;min-height:0}
.card{background:#fff;border:1px solid var(--line);border-radius:18px;padding:20px 22px;box-shadow:0 4px 18px rgba(0,0,0,.05)}
.mood{border-top:6px solid var(--mood);transition:border-color .4s}
.eyes{display:flex;justify-content:center;margin:2px 0 10px}
.label{font-size:13px;font-weight:600;color:var(--soft);text-transform:uppercase;letter-spacing:1.2px}
.moodname{font-size:40px;font-weight:700;color:var(--mood);transition:color .4s;line-height:1.1;margin-top:4px}
.caption{font-size:18px;color:var(--soft);margin-top:6px;min-height:50px}
.feed{flex:1;min-height:0;overflow:hidden}
.feed h3{margin:0 0 12px}
.item{display:flex;gap:12px;align-items:flex-start;padding:10px 0;border-top:1px solid var(--line);animation:in .5s ease}
.item:first-of-type{border-top:0}
.item:nth-of-type(n+3){opacity:.55}
.icon{flex:0 0 40px;height:40px;border-radius:12px;display:grid;place-items:center;font-size:21px;background:var(--panel)}
.cause{font-weight:600;font-size:16px}
.react{color:var(--soft);font-size:15px}
.when{margin-left:auto;color:var(--grey);font-size:13px;white-space:nowrap}
.empty{color:var(--grey)}
@keyframes in{from{opacity:0;transform:translateY(-6px)}to{opacity:1}}
</style>
<header>
  <div class=brand>Lucy <b>· KIT</b></div><div class=sub>the owl that reacts to you</div>
  <div class="live" id=live><span class=dot></span><span id=livetxt>live</span></div>
</header>
<main>
  <div class=cam><div class=wait>Camera starting…</div><img id=v alt=""><canvas id=c></canvas></div>
  <div class=side>
    <div class="card mood">
      <div class=eyes><svg id=eyes width=230 height=104 viewBox="0 0 230 104"></svg></div>
      <div class=label>Lucy is</div>
      <div class=moodname id=mood>Idle</div>
      <div class=caption id=cap></div>
    </div>
    <div class="card feed"><div class=label style="margin-bottom:6px">What Lucy noticed</div><div id=feed></div></div>
  </div>
</main>
<script>
const COL={watching:'#4664AA',angry:'#A22223',excited:'#DF9B1B',idle:'#8c8c8c'};
const v=document.getElementById('v'),c=document.getElementById('c'),g=c.getContext('2d'),$=id=>document.getElementById(id);
v.src=location.protocol+'//'+location.hostname+':VIEWPORT/stream.mjpg';v.onerror=()=>{v.style.visibility='hidden'};v.onload=()=>{v.style.visibility='visible'};
function rr(x,y,w,h,r){g.beginPath();g.moveTo(x+r,y);g.arcTo(x+w,y,x+w,y+h,r);g.arcTo(x+w,y+h,x,y+h,r);g.arcTo(x,y+h,x,y,r);g.arcTo(x,y,x+w,y,r);g.closePath()}
function tag(x,y,text,col){g.font='600 15px "Segoe UI",system-ui,sans-serif';const w=g.measureText(text).width+18;x=Math.max(4,Math.min(x,c.width-w-4));
  rr(x,Math.max(0,y-30),w,26,13);g.fillStyle=col;g.fill();g.fillStyle='#fff';g.fillText(text,x+9,Math.max(0,y-30)+18)}
function eye(cx,gx,gy,m){
  const iris=m=='angry'?['#A22223','#ff5a45']:['#b9a185','#ffeacb'],lid='#5b4c41',
    up=m=='angry'?22:m=='excited'?-8:m=='idle'?14:6,low=m=='angry'?22:m=='excited'?14:0,
    px=cx+gx*12,py=52+gy*8,inner=cx<115?1:-1,tilt=m=='angry'?18*inner:0;
  const top=`M${cx-52} -2 L${cx+52} -2 L${cx+52} ${up+8+tilt} Q${cx} ${up+(m=='angry'?6:20)} ${cx-52} ${up+8-tilt} Z`;
  const bot=low?`<path d="M${cx-52} 106 L${cx+52} 106 L${cx+52} ${104-low} Q${cx} ${104-low-(m=='excited'?26:4)} ${cx-52} ${104-low} Z" fill="${lid}"/>`:'';
  return `<defs><radialGradient id="g${cx}"><stop offset="0" stop-color="${iris[1]}"/><stop offset="1" stop-color="${iris[0]}"/></radialGradient>
   <clipPath id="k${cx}"><circle cx="${cx}" cy="52" r="46"/></clipPath></defs>
   <circle cx="${cx}" cy="52" r="50" fill="${lid}"/><g clip-path="url(#k${cx})"><circle cx="${cx}" cy="52" r="46" fill="#393129"/>
   <circle cx="${px}" cy="${py}" r="38" fill="url(#g${cx})"/><circle cx="${px}" cy="${py}" r="${m=='excited'?19:16}" fill="#140c06"/>
   <circle cx="${px-12}" cy="${py-13}" r="${m=='excited'?8:5}" fill="#fffaf0"/>${m=='excited'?`<circle cx="${px+12}" cy="${py-2}" r="3.5" fill="#fffaf0"/>`:''}
   <path d="${top}" fill="${lid}"/>${bot}</g>`}
function ago(s){return s<5?'now':s<60?Math.round(s)+' s ago':Math.round(s/60)+' min ago'}
async function tick(){
  try{
    const s=await (await fetch('/state')).json();
    $('live').classList.remove('off');$('livetxt').textContent='live';
    c.width=v.clientWidth;c.height=v.clientHeight;g.clearRect(0,0,c.width,c.height);
    for(const o of s.objects){
      const f=s.followed&&o.box.join()==s.followed.join(),ph=o.label=='phone';
      const x=o.box[0]*c.width,y=o.box[1]*c.height,w=(o.box[2]-o.box[0])*c.width,h=(o.box[3]-o.box[1])*c.height;
      if(!f&&!ph){g.globalAlpha=.35;g.lineWidth=2;g.strokeStyle='#ffffff';rr(x,y,w,h,14);g.stroke();g.globalAlpha=1;continue}
      g.lineWidth=f?4:3;g.strokeStyle=ph?'#A22223':'#009682';g.shadowColor=g.strokeStyle;g.shadowBlur=14;rr(x,y,w,h,16);g.stroke();g.shadowBlur=0;
      tag(x+4,y+4+30,ph?'phone':'Lucy is watching you',ph?'#A22223':'#009682');
    }
    if(s.aim&&s.present){const ax=(s.aim[0]+1)/2*c.width,ay=(s.aim[1]+1)/2*c.height;
      g.fillStyle='rgba(0,150,130,.25)';g.beginPath();g.arc(ax,ay,18,0,7);g.fill();g.fillStyle='#009682';g.beginPath();g.arc(ax,ay,7,0,7);g.fill()}
    const m=s.mood_key;document.documentElement.style.setProperty('--mood',COL[m]);
    $('mood').textContent=s.mood_label;$('cap').textContent=s.caption;
    const gx=s.present&&s.aim?s.aim[0]*.8:0,gy=s.present&&s.aim?s.aim[1]*.5:0;
    $('eyes').innerHTML=eye(60,gx,gy,m)+eye(170,gx,gy,m);
    const now=s.now,html=s.feed.map(f=>`<div class=item><div class=icon>${f.icon}</div><div><div class=cause>${f.cause}</div><div class=react>${f.reaction}</div></div><div class=when>${ago(now-f.t)}</div></div>`).join('');
    $('feed').innerHTML=html||'<div class=empty>Waiting for someone to say hello…</div>';
  }catch(e){$('live').classList.add('off');$('livetxt').textContent='reconnecting…'}
  setTimeout(tick,150);
}
tick();
</script></html>"""

MOODS = {   # key: (label, caption)
    "angry": ("Angry", "Put that phone away! Red eyes, squinting, wings flapping."),
    "excited": ("Excited", "Someone came really close! Wide sparkling eyes, happy flaps."),
    "watching": ("Watching you", "Following your face with her eyes and head."),
    "idle": ("Idle", "Nobody around. Blinking and looking about."),
}
FEED = {    # what happened: (icon, cause, reaction)
    "person": ("\U0001F44B", "Someone appeared", "Eyes widen to greet, then follow them"),
    "gone": ("\U0001F6B6", "Person left", "Eyes relax and look around"),
    "phone": ("\U0001F4F1", "Phone spotted", "Eyes turn red and squint, angry wings"),
    "phone_gone": ("\U0001F44D", "Phone put away", "Back to watching"),
    "excited": ("\u2728", "Someone came really close", "Excited: sparkling eyes, happy flaps"),
}


class Reactions:
    """Serves a presentation page: live camera, Lucy's mood and what she reacted to."""
    def __init__(self, port, view_port):
        self.state = {"objects": [], "feed": [], "mood_key": "idle", "mood_label": "Idle",
                      "caption": MOODS["idle"][1], "now": time.time()}
        self.feed, self.last = [], {"present": False, "phone": False, "excited": False}
        page = REACTIONS_PAGE.replace("VIEWPORT", str(view_port)).encode()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                if self.path == "/":
                    body, ctype = page, "text/html; charset=utf-8"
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

    def _add(self, kind):
        icon, cause, reaction = FEED[kind]
        self.feed = ([{"icon": icon, "cause": cause, "reaction": reaction, "t": time.time()}] + self.feed)[:5]

    def update(self, frame, logic, events):
        excited = float(frame["t"]) < logic.excited_until
        now = {"present": logic.present, "phone": logic.phone_seen, "excited": excited}
        if now["present"] and not self.last["present"]:
            self._add("person")
        if now["phone"] and not self.last["phone"]:
            self._add("phone")
        elif self.last["phone"] and not now["phone"]:
            self._add("phone_gone")
        if now["excited"] and not self.last["excited"]:
            self._add("excited")
        if self.last["present"] and not now["present"]:
            self._add("gone")
        self.last = now
        key = "angry" if now["phone"] else "excited" if excited else "watching" if now["present"] else "idle"
        self.state = {
            "objects": frame.get("objects", []), "followed": logic.followed, "aim": logic.aim,
            "present": logic.present, "mood_key": key, "mood_label": MOODS[key][0], "caption": MOODS[key][1],
            "feed": self.feed, "now": time.time(),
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
