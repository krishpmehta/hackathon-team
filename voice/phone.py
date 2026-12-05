"""Loopback HTTP backend for the paired phone, fronted by HTTPS."""
import base64
from collections import OrderedDict
import hmac
import json
import re
import secrets
import threading
import time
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
TOKEN = secrets.token_urlsafe(24)
conversations = OrderedDict()
busy = threading.Lock()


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

    def do_POST(self):
        if self.path != "/turn":
            self.send_error(404)
            return
        if not hmac.compare_digest(self.headers.get("Authorization", "").encode(),
                                   ("Bearer " + TOKEN).encode()):
            self.send_error(403, "Pairing code rejected")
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
                    emit(dict(event="error", message="No speech detected. Try again."))
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception as exc:
                emit(dict(event="error", message=str(exc)))
        finally:
            busy.release()


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    print("Phone pairing code:", TOKEN, flush=True)
    server.serve_forever()
