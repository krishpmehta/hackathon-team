"""Loopback speech recognition service for Canary 180M Flash on ARM64."""

import io
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import wave

import numpy as np
import sherpa_onnx

MAX_WAV = 2_000_000


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/health":
            self.send_error(404)
            return
        self.reply({"status": "ok"})

    def do_POST(self):
        if self.path != "/inference":
            self.send_error(404)
            return
        length = self.headers.get("Content-Length", "")
        if not length.isascii() or not length.isdecimal() or len(length) > 7 or not 1 <= int(length) <= MAX_WAV:
            self.send_error(413)
            return
        self.connection.settimeout(10)
        try:
            with wave.open(io.BytesIO(self.rfile.read(int(length))), "rb") as wav:
                if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (16000, 1, 2):
                    raise ValueError("Expected 16 kHz mono 16-bit PCM WAV")
                samples = np.frombuffer(wav.readframes(MAX_WAV // 2), dtype="<i2")
        except (wave.Error, EOFError, ValueError):
            self.send_error(400)
            return
        if not samples.size:
            self.reply({"text": ""})
            return
        stream = self.server.recognizer.create_stream()
        stream.accept_waveform(16000, samples.astype(np.float32) / 32768)
        self.server.recognizer.decode_stream(stream)
        self.reply({"text": stream.result.text.strip()})

    def reply(self, payload):
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    model = Path(__file__).with_name("model")
    recognizer = sherpa_onnx.OfflineRecognizer.from_nemo_canary(
        encoder=str(model / "encoder.int8.onnx"), decoder=str(model / "decoder.int8.onnx"),
        tokens=str(model / "tokens.txt"), src_lang="en", tgt_lang="en", num_threads=4,
    )
    with HTTPServer(("127.0.0.1", 8082), Handler) as server:
        server.recognizer = recognizer
        server.serve_forever()
