"""Loopback HTTP backend for the paired phone, fronted by HTTPS."""
import base64
import hmac
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import robot

PAGE = Path(__file__).with_name("phone.html")
MAX_WAV = 2_000_000
TOKEN = secrets.token_urlsafe(24)
history = []
busy = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(PAGE.read_bytes())

    def do_POST(self):
        if self.path != "/turn":
            self.send_error(404)
            return
        if not hmac.compare_digest(self.headers.get("Authorization", "").encode(),
                                   ("Bearer " + TOKEN).encode()):
            self.send_error(403, "Pairing code rejected")
            return
        length = self.headers.get("Content-Length", "")
        if not length.isascii() or not length.isdigit() or not 0 < int(length) <= MAX_WAV:
            self.send_error(413, "Record up to 60 seconds")
            return
        if not busy.acquire(blocking=False):
            self.send_error(409, "Conversation busy")
            return
        try:
            self.connection.settimeout(100)
            data = self.rfile.read(int(length))
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

            def emit(event):
                self.wfile.write(json.dumps(event).encode() + b"\n")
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
                text = robot.transcribe(data)
                emit(dict(event="transcript", text=text, transcription_s=time.monotonic()-start))
                if text:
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
