"""Compare the two installed voice models on the Pi, using an isolated llama-server."""
import argparse
import json
import os
from pathlib import Path
import socket
import statistics
import subprocess
import time
import urllib.error
import urllib.request

import robot

QUESTIONS = (
    "I'm Maya. Who are you?",
    "What can your robot body do?",
    "How do owls find food at night?",
    "Explain that to a six-year-old.",
    "What is my name?",
)


def compare(model, port):
    root = Path.home() / ".local/share/pi-voice"
    history = []
    times = []
    with subprocess.Popen([root / "bin/llama-server", "-m", root / f"models/{model}.gguf",
                           "--host", "127.0.0.1", "--port", str(port), "-c", "2048", "-t", "4"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
        try:
            for _ in range(120):
                if server.poll() is not None:
                    raise RuntimeError(f"{model} server exited before ready")
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1):
                        break
                except (urllib.error.URLError, TimeoutError):
                    time.sleep(1)
            else:
                raise RuntimeError(f"{model} startup timed out")
            for question in QUESTIONS:
                start = time.monotonic()
                first = None
                def speaker(phrase, started):
                    nonlocal first
                    for chunk in robot.stream_phrase(phrase):
                        if chunk and first is None:
                            first = time.monotonic() - start
                            started()
                events = []
                robot.turn(question, history, events.append, speaker)
                done = events[-1]
                if first is None or done["audio_error"]:
                    raise RuntimeError(done["audio_error"] or "No audio")
                times.append(first)
                print(json.dumps(dict(model=model, question=question, reply=done["reply"],
                                      first_pcm_s=round(first, 2))), flush=True)
            print(f"{model}: first PCM median {statistics.median(times):.2f}s, worst {max(times):.2f}s", flush=True)
        finally:
            server.terminate()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="+", choices=("qwen", "llama3b"))
    args = parser.parse_args()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    os.environ.update(VOICE_LLM_PORT=str(port), VOICE_TTS="piper")
    for model in args.models:
        compare(model, port)
