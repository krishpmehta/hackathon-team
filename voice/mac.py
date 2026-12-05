"""Press Return to record on macOS and play replies through the Pi."""
import argparse
import base64
import json
from pathlib import Path
import statistics
import subprocess
import tempfile
import time


def record(path, device):
    with subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f",
                           "avfoundation", "-i", ":" + device, "-ac", "1",
                           "-ar", "16000", "-c:a", "pcm_s16le", "-y", str(path)],
                          stdin=subprocess.PIPE) as proc:
        try:
            input("Recording. Press Return to finish. ")
            stopped = time.monotonic()
        finally:
            if proc.poll() is None:
                proc.communicate(b"q\n")
        if proc.returncode:
            raise RuntimeError("Recording failed. Check microphone permissions and --device.")
    return stopped


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", help="SSH user@hostname")
    parser.add_argument("--device", default="0", help="AVFoundation audio device index")
    parser.add_argument("--text", action="store_true", help="Type questions")
    parser.add_argument("--wav", nargs="+", type=Path, help="Replay existing WAV files in order")
    args = parser.parse_args()
    times = []
    cmd = ["ssh", "-T", "--", args.destination, "bash ~/pi-voice/session.sh"]
    with tempfile.TemporaryDirectory() as tmp, subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as ssh:
        try:
            ready = ssh.stdout.readline()
            if not ready or json.loads(ready)["event"] != "ready":
                raise RuntimeError("Could not start the Pi conversation")
            files = iter(args.wav or [])
            while True:
                if args.wav:
                    path = next(files, None)
                    if path is None:
                        break
                    stopped = time.monotonic()
                elif args.text:
                    question = input("You (blank to end): ").strip()
                    if not question:
                        break
                    stopped = time.monotonic()
                else:
                    if input("Return to record or q to quit: ").lower() == "q":
                        break
                    path = Path(tmp) / "turn.wav"
                    stopped = record(path, args.device)
                if args.wav or not args.text:
                    item = {"wav": base64.b64encode(path.read_bytes()).decode()}
                else:
                    item = {"text": question}
                sent = time.monotonic()
                ssh.stdin.write(json.dumps(item) + "\n")
                ssh.stdin.flush()
                for line in ssh.stdout:
                    event = json.loads(line)
                    elapsed = time.monotonic() - stopped
                    kind = event["event"]
                    if kind == "received":
                        print(f"Transfer + acknowledgement: {time.monotonic()-sent:.2f} s")
                    elif kind == "playback":
                        print(f"Stop to playback notification: {elapsed:.2f} s")
                        times.append(elapsed)
                    else:
                        print(event)
                    if kind in ("done", "error"):
                        break
                else:
                    raise RuntimeError("Pi disconnected during the turn")
        finally:
            ssh.stdin.close()
            if times:
                print(f"{len(times)} turns: median {statistics.median(times):.2f} s, slowest {max(times):.2f} s")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        pass
