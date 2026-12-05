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
    parser.add_argument("--tts", choices=("piper", "elevenlabs"))
    parser.add_argument("--llm", choices=("qwen", "llama3b"))
    args = parser.parse_args()
    folder = Path.home() / ".config/pi-voice"
    path = folder / "env"
    lines = path.read_text().splitlines() if path.exists() else []
    updates = {}
    if args.llm:
        updates["VOICE_LLM"] = args.llm
    if args.tts:
        updates["VOICE_TTS"] = args.tts
    if args.tts == "piper" and args.voice_id:
        parser.error("--voice-id only applies to ElevenLabs")
    if args.voice_id or args.tts == "elevenlabs" or not updates:
        voice = args.voice_id
        if voice is None:
            key = getpass("ElevenLabs API key: ").strip()
            voice = input("ElevenLabs voice ID: ").strip()
            if not key:
                raise SystemExit("An API key is required.")
            updates["ELEVENLABS_API_KEY"] = key
        if not re.fullmatch(r"[A-Za-z0-9_-]+", voice.strip()):
            raise SystemExit("Enter a valid ElevenLabs voice ID.")
        updates.update(VOICE_TTS="elevenlabs", ELEVENLABS_VOICE_ID=voice.strip())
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
