"""Configure ElevenLabs on the Pi without putting credentials in shell history."""
from getpass import getpass
import os
from pathlib import Path
import shlex
import tempfile


def main():
    key = getpass("ElevenLabs API key: ").strip()
    voice = input("ElevenLabs voice ID: ").strip()
    if not key or not voice:
        raise SystemExit("Both values are required. Configuration unchanged.")
    folder = Path.home() / ".config/pi-voice"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as config:
        for name, value in (("ELEVENLABS_API_KEY", key), ("ELEVENLABS_VOICE_ID", voice)):
            print(f"{name}={shlex.quote(value)}", file=config)
    os.replace(config.name, folder / "env")
    print("Saved. Restart start-pi.sh to load this voice.")


if __name__ == "__main__":
    main()
