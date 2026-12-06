"""Owl eye daemon: one animation clock drives both displays.

    python3 eyesd.py                                     # drive the two TFTs
    python3 eyesd.py --sim out.gif --replay sequences/demo.jsonl --sheet out.png
                                                         # no hardware: render to files

Events arrive as JSON datagrams on a Unix socket (see client.py). The loop
targets 20 FPS, runs at low CPU priority and skips frames that did not change.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import signal
import socket
import sys
import time

from PIL import Image, ImageDraw

from behavior import Behavior
from client import send, socket_path
from render import EyeRenderer, Pose
import st7735

EYES = ("left", "right")
ANNOUNCE_S = 0.1          # tell the servos what the face shows this often (and on every change)


def servos_socket_path():
    """Where servos/Servos.py --face listens. Same rules as the eye socket."""
    if os.environ.get("OWL_SERVOS_SOCK"):
        return os.environ["OWL_SERVOS_SOCK"]
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and os.path.isdir(runtime):
        return os.path.join(runtime, "owl-servos.sock")
    return f"/tmp/owl-servos-{os.getuid()}.sock"


def face_event(brain, now):
    """What the eyes show, for the servos: the situation name, the person's x, if any,
    and which camera reading that x came from (seq), so a repeat is not mistaken for news."""
    x = brain.person[0] if now < brain.person_until else None
    return {"type": "face", "mode": brain.mode, "x": x, "seq": brain.person_seq}


def open_socket(path):
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        probe.connect(path)
        raise SystemExit(f"eyes: another eye daemon is already listening on {path}")
    except (FileNotFoundError, ConnectionRefusedError):
        pass                                          # none, or a stale socket from a crash
    finally:
        probe.close()
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    sock.bind(path)
    os.chmod(path, 0o600)
    sock.setblocking(False)
    return sock


def drain(sock, brain, now, limit=256):
    for _ in range(limit):
        try:
            data = sock.recv(4096)
        except BlockingIOError:
            return
        try:
            event = json.loads(data)
            if isinstance(event, dict):
                brain.handle(event, now)
        except Exception as exc:                     # a bad producer must not stop the eyes
            print("eyes: ignored event:", exc, file=sys.stderr)


def run_hardware(config, fps, stats, simple=False):
    renderers = {n: EyeRenderer(config["eyes"][n], config.get("supersample", 2)) for n in EYES}
    path = socket_path()
    preview = Path(path).with_suffix(".jpg")
    next_preview = 0.0
    images = {}
    sock = open_socket(path)                          # first, so a second daemon stops here
    displays = {n: st7735.Display(config["eyes"][n]) for n in EYES}
    brain = Behavior(time.monotonic(), simple=simple)
    pool = ThreadPoolExecutor(2)
    last = {n: None for n in EYES}
    last_key = None
    shown_mode = None
    servos_path = servos_socket_path()
    announced, next_announce = None, 0.0
    running = True

    def stop(*_):
        nonlocal running
        running = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        os.nice(10)
    except OSError:
        pass
    print(f"eyes: listening on {path} at {fps} FPS", flush=True)

    period = 1 / fps
    frames = pushes = 0
    busy = 0.0
    report = time.monotonic() + 10
    next_frame = time.monotonic()
    while running:
        now = time.monotonic()
        drain(sock, brain, now)
        pose = brain.update(now)
        if stats and brain.mode != shown_mode:
            shown_mode = brain.mode
            print("eyes: now", shown_mode, flush=True)
        # A new camera reading goes to the servos at once, so the neck reacts without waiting.
        if (brain.mode, brain.person_seq) != announced or now >= next_announce:
            send(face_event(brain, now), servos_path)  # never blocks; a no-op without the servos
            announced, next_announce = (brain.mode, brain.person_seq), now + ANNOUNCE_S
        watching = brain.mode in ("idle", "tracking")
        key = (watching, *(round(v, 3) for v in pose.astuple()))
        jobs = []
        if key != last_key:                          # a settled face costs nothing
            last_key = key
            images = {n: renderers[n].render(pose, watching=watching) for n in EYES}
            frame = {n: st7735.rgb565(images[n]) for n in EYES}
            jobs = [pool.submit(displays[n].show, frame[n]) for n in EYES if frame[n] != last[n]]
            for job in jobs:
                job.result()
            last.update(frame)
        if images and now >= next_preview:
            next_preview = now + .2
            try:
                pending_preview = preview.with_suffix(".tmp")
                compose(images["left"], images["right"]).save(pending_preview, format="JPEG", quality=78)
                pending_preview.replace(preview)
            except OSError:
                # The physical panels can keep running if a preview cannot be written.
                pass
        frames += 1
        pushes += len(jobs)
        busy += time.monotonic() - now
        if stats and now >= report:
            print(f"eyes: {frames / 10:.1f} FPS, {pushes / 10:.1f} pushes/s, "
                  f"{1000 * busy / max(1, frames):.1f} ms/frame, mode {brain.mode}", flush=True)
            frames = pushes = 0
            busy = 0.0
            report = now + 10
        next_frame += period
        delay = next_frame - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        else:
            next_frame = time.monotonic()

    # Leave the eyes gently closed rather than frozen mid-expression.
    for n in EYES:
        displays[n].show_image(renderers[n].render(Pose(upper=1.0)))
    sock.close()
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def simulate(config, fps, seconds, timeline, seed=1):
    """Yield (t, mode, left image, right image) on a virtual clock."""
    import random
    renderers = {n: EyeRenderer(config["eyes"][n], config.get("supersample", 2)) for n in EYES}
    brain = Behavior(0.0, random.Random(seed))
    i = 0
    for k in range(int(seconds * fps)):
        now = k / fps
        while i < len(timeline) and timeline[i][0] <= now:
            brain.handle(timeline[i][1], now)
            i += 1
        pose = brain.update(now)
        watching = brain.mode in ("idle", "tracking")
        yield now, brain.mode, *(renderers[n].render(pose, watching=watching) for n in EYES)


def compose(left, right, label=None):
    """Side by side as a viewer facing the owl sees them: its right eye on the left."""
    img = Image.new("RGB", (left.width + right.width + 24, max(left.height, right.height) + (14 if label else 0)), (30, 30, 30))
    img.paste(right, (0, 0))
    img.paste(left, (right.width + 24, 0))
    if label:
        ImageDraw.Draw(img).text((4, img.height - 13), label, fill="white")
    return img


def run_sim(config, fps, a):
    from replay import load
    timeline = load(a.replay) if a.replay else []
    seconds = a.seconds or (timeline[-1][0] + 3 if timeline else 10)
    frames, sheet, next_snap = [], [], 0.0
    for now, mode, left, right in simulate(config, fps, seconds, timeline):
        frame = compose(left, right, f"{now:5.1f}s {mode}")
        if a.sim:
            frames.append(frame.reduce(2) if a.small else frame)
        if a.sheet and now >= next_snap:
            sheet.append(frame)
            next_snap += a.every
    if a.sim:
        frames[0].save(a.sim, save_all=True, append_images=frames[1:], duration=round(1000 / fps), loop=0)
        print("wrote", a.sim, len(frames), "frames")
    if a.sheet:
        cols = 6
        w, h = sheet[0].size
        grid = Image.new("RGB", (cols * w, -(-len(sheet) // cols) * h), "black")
        for j, img in enumerate(sheet):
            grid.paste(img, ((j % cols) * w, (j // cols) * h))
        grid.save(a.sheet)
        print("wrote", a.sheet, len(sheet), "snapshots")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=st7735.CONFIG)
    ap.add_argument("--fps", type=float)
    ap.add_argument("--stats", action="store_true", help="log expression changes and frame timing every 10 s")
    ap.add_argument("--sim", metavar="GIF", help="render an animated GIF instead of driving displays")
    ap.add_argument("--small", action="store_true", help="halve the GIF size")
    ap.add_argument("--sheet", metavar="PNG", help="render a contact sheet of snapshots")
    ap.add_argument("--every", type=float, default=1.0, help="seconds between contact-sheet snapshots")
    ap.add_argument("--replay", metavar="JSONL", help="event sequence for --sim/--sheet")
    ap.add_argument("--seconds", type=float)
    a = ap.parse_args()
    config = st7735.load_config(a.config)
    fps = a.fps or config.get("fps", 20)
    if a.sim or a.sheet:
        run_sim(config, fps, a)
    else:
        run_hardware(config, fps, a.stats, simple=config.get("simple", False))


if __name__ == "__main__":
    main()
