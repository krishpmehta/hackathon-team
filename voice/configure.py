"""Configure the Pi's ElevenLabs voice without printing the key."""
import argparse
from getpass import getpass
import os
from pathlib import Path
import re
import shlex
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voice-id", help="change the voice while keeping the configured key")
    args = parser.parse_args()
    folder = Path.home() / ".config/pi-voice"
    path = folder / "env"
    lines = path.read_text().splitlines() if path.exists() else []
    updates = {}
    if args.voice_id is None:
        key = getpass("ElevenLabs API key: ").strip()
        voice = input("ElevenLabs voice ID: ").strip()
        if not key:
            raise SystemExit("An API key is required.")
        updates["ELEVENLABS_API_KEY"] = key
    else:
        voice = args.voice_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", voice):
        raise SystemExit("Enter a valid ElevenLabs voice ID.")
    updates["ELEVENLABS_VOICE_ID"] = voice
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as config:
        for line in lines:
            assignment = re.match(r"^\s*(?:export\s+)?(\w+)=", line)
            if not assignment or assignment[1] not in updates:
                print(line, file=config)
        for name, value in updates.items():
            print(f"{name}={shlex.quote(value)}", file=config)
    os.replace(config.name, path)
    print("Saved. Restart the voice service to load this voice.")


if __name__ == "__main__":
    main()
