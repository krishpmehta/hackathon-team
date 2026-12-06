"""Loopback HTTP backend for the paired phone, fronted by HTTPS."""
from array import array
import base64
from collections import OrderedDict
import hmac
import io
import json
import math
import os
import random
import re
import secrets
import socket
import sys
import threading
import time
from urllib.request import urlopen
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import robot

STATIC = {
    "/": ("phone.html", "text/html; charset=utf-8"),
    "/capture.js": ("capture.js", "text/javascript; charset=utf-8"),
    "/capture-worklet.js": ("capture-worklet.js", "text/javascript; charset=utf-8"),
}
MAX_TEXT = 1000
MAX_SESSIONS = 128
MAX_WAV = 2_000_000
# A fixed code (VOICE_PAIRING_CODE in ~/.config/pi-voice/env) keeps invite links valid
# across restarts; without one, every start makes a new code.
TOKEN = os.environ.get("VOICE_PAIRING_CODE", "").strip() or secrets.token_urlsafe(24)
if not re.fullmatch(r"[A-Za-z0-9_-]{32}", TOKEN):          # the /join/ route expects this shape
    raise SystemExit("VOICE_PAIRING_CODE must be 32 letters, digits, '-' or '_' "
                     "(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')")
conversations = OrderedDict()
busy = threading.Lock()
EYE_STATES = {"listening", "thinking", "speaking", "idle"}


PHONE_JOKES = (
    "Hey! Is that more interesting than me?",
    "Eyes up! I put on my best feathers for this.",
    "Excuse me! Does that thing have wings?",
    "Oh, we're scrolling? I can do dramatic silence too.",
    "Tell your phone I'm the main attraction!",
    "A screen? Bold choice in front of an owl with two of them.",
    "Hey! If that's a photo, at least get my good side.",
    "Is your phone going to hoot for you? I didn't think so.",
    "I see the phone. The phone sees me. Only one of us is impressed.",
    "Breaking news! Local owl competes with pocket rectangle.",
)
REACTION_GAIN = 2.0
REACTION_PEAK = 29204  # -1 dBFS, leaving headroom for phone playback
REACTION_COOLDOWN = 12.0
reaction_lock = threading.Lock()
phone_visible = False
last_reaction = -math.inf
last_joke = None
joke_audio = {}


def phone_reaction(now):
    """Claim one reaction per phone sighting across paired browsers."""
    global phone_visible, last_reaction, last_joke
    try:
        with urlopen("http://127.0.0.1:8091/state", timeout=0.4) as response:
            state = json.load(response)
            detected = state.get("phone")
            if detected is None:
                detected = {"Yes": True, "No": False}.get(state.get("phone_text"))
    except (OSError, ValueError, AttributeError, TypeError):
        return None
    with reaction_lock:
        if detected is False:
            phone_visible = False
            return None
        if detected is not True or phone_visible or busy.locked():
            return None
        phone_visible = True
        if now - last_reaction < REACTION_COOLDOWN:
            return None
        last_reaction = now
        last_joke = random.choice([joke for joke in PHONE_JOKES if joke != last_joke])
        return last_joke


def reaction_wav(joke):
    if joke not in joke_audio:
        pcm = b"".join(robot.stream_phrase(joke))
        if not pcm or len(pcm) % 2:
            raise ValueError("Invalid reaction audio")
        samples = array("h", pcm)
        if sys.byteorder == "big":
            samples.byteswap()
        peak = max(map(abs, samples))
        if not peak:
            raise ValueError("Silent reaction audio")
        gain = min(REACTION_GAIN, REACTION_PEAK / peak)
        boosted = array("h", (round(sample * gain) for sample in samples))
        if sys.byteorder == "big":
            boosted.byteswap()
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            wav.writeframes(boosted.tobytes())
        joke_audio[joke] = buffer.getvalue()
    return joke_audio[joke]


def eye_socket():
    """Same path as eyes/client.py, kept here so the voice app has no import on it."""
    if os.environ.get("OWL_EYES_SOCK"):
        return os.environ["OWL_EYES_SOCK"]
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and os.path.isdir(runtime):
        return os.path.join(runtime, "owl-eyes.sock")
    return f"/tmp/owl-eyes-{os.getuid()}.sock"


def notify_eyes(state, **timing):
    """Tell the owl eye daemon the conversation state."""
    event = {"type": "voice", "state": state}
    for key, value in timing.items():
        if isinstance(value, (int, float)) and math.isfinite(value):
            event[key] = min(120.0, max(0.0, float(value)))
    send_eyes(event)


def send_eyes(event):
    """Best effort: never blocks or raises, and does nothing if the eyes are not running."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            sock.sendto(json.dumps(event).encode(), eye_socket())
    except OSError:
        pass


class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        if self.path.startswith("/join/"):
            self.log_message("GET /join/ [invite] %s %s", code, size)
            return
        super().log_request(code, size)

    def do_GET(self):
        path = "/" if re.fullmatch(r"/join/[A-Za-z0-9_-]{32}", self.path) else self.path
        asset = STATIC.get(path)
        if asset is None:
            self.send_error(404)
            return
        filename, content_type = asset
        try:
            content = Path(__file__).with_name(filename).read_bytes()
        except FileNotFoundError:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(content)

    def eye_event(self):
        """Browser-side moments only the phone knows: recording start, audible playback, end."""
        length = self.headers.get("Content-Length", "")
        if not length.isascii() or not length.isdigit() or not 0 < int(length) <= 256:
            self.send_error(413)
            return
        self.connection.settimeout(5)
        try:
            item = json.loads(self.rfile.read(int(length)))
            state = item["state"]
        except (ValueError, KeyError, TypeError):
            self.send_error(400)
            return
        if not isinstance(state, str) or state not in EYE_STATES:
            self.send_error(400)
            return
        notify_eyes(state, **{k: item[k] for k in ("delay_s", "for_s") if k in item})
        self.send_response(204)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def reaction(self):
        joke = phone_reaction(time.monotonic())
        if joke is None:
            self.send_response(204)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        try:
            audio = reaction_wav(joke)
        except (OSError, ValueError):
            self.send_error(502, "Reaction audio unavailable")
            return
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(audio)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(audio)

    def do_POST(self):
        if self.path not in ("/turn", "/eyes", "/reaction"):
            self.send_error(404)
            return
        if not hmac.compare_digest(self.headers.get("Authorization", "").encode(),
                                   ("Bearer " + TOKEN).encode()):
            self.send_error(403, "Pairing code rejected")
            return
        if self.path == "/eyes":
            self.eye_event()
            return
        if self.path == "/reaction":
            self.reaction()
            return
        session_id = self.headers.get("X-Voice-Session")
        if session_id is not None and not re.fullmatch(r"[a-f0-9]{32}", session_id):
            self.send_error(400, "Invalid conversation ID")
            return
        typed = self.headers.get_content_type() == "application/json"
        limit = 8192 if typed else MAX_WAV
        length = self.headers.get("Content-Length", "")
        if not length.isascii() or not length.isdigit() or len(length) > 7 or not 0 < int(length) <= limit:
            self.send_error(413, "Question is too long")
            return
        if not busy.acquire(blocking=False):
            self.send_error(409, "Conversation busy")
            return
        try:
            self.connection.settimeout(15)
            data = self.rfile.read(int(length))
            self.connection.settimeout(100)
            if len(data) != int(length):
                self.send_error(400, "Incomplete question")
                return
            if typed:
                try:
                    text = json.loads(data)["text"].strip()
                except (ValueError, KeyError, TypeError, AttributeError):
                    self.send_error(400, "Enter a text question")
                    return
                if not 0 < len(text) <= MAX_TEXT:
                    self.send_error(400, "Enter up to 1000 characters")
                    return
            sse = self.headers.get("Accept") == "text/event-stream"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream" if sse else "application/x-ndjson")
            self.send_header("Cache-Control", "no-store, no-transform")
            self.send_header("Vary", "Accept")
            self.end_headers()

            def emit(event):
                if event.get("event") == "mood":       # for the eyes only; the page has no use for it
                    send_eyes({"type": "mood", "mood": event["mood"]})
                    return
                payload = json.dumps(event).encode()
                self.wfile.write(b"data: " + payload + b"\n\n" if sse else payload + b"\n")
                self.wfile.flush()

            def speaker(phrase, started):
                sent = False
                for chunk in robot.stream_phrase(phrase):
                    emit(dict(event="pcm", data=base64.b64encode(chunk).decode()))
                    started()
                    sent = True
                if not sent:
                    raise RuntimeError("Voice service returned empty audio")

            notify_eyes("thinking")
            try:
                emit(dict(event="received"))
                start = time.monotonic()
                if not typed:
                    text = robot.transcribe(data)
                emit(dict(event="transcript", text=text,
                          transcription_s=0 if typed else time.monotonic() - start))
                if text:
                    history = []
                    if session_id:
                        history = conversations.setdefault(session_id, history)
                        conversations.move_to_end(session_id)
                        if len(conversations) > MAX_SESSIONS:
                            conversations.popitem(last=False)
                    robot.turn(text, history, emit, speaker)
                else:
                    notify_eyes("idle")
                    emit(dict(event="error", message="No speech detected. Try again."))
            except (BrokenPipeError, ConnectionResetError):
                notify_eyes("idle")
                return
            except Exception as exc:
                notify_eyes("idle")
                emit(dict(event="error", message=str(exc)))
        finally:
            busy.release()


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", int(os.getenv("VOICE_HTTP_PORT", "8765"))), Handler)
    print("Phone pairing code:", TOKEN, flush=True)
    server.serve_forever()
