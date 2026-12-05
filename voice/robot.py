"""One Pi-side conversation per SSH session. stdin/stdout carry JSON lines."""
import array
import base64
import io
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import wave

SYSTEM = (
    "You are Lucy, a cute, curious little owl robot. Speak in the first person with warmth and dry humor. "
    "Answer directly with a short first sentence, ideally under ten words. Add a second only if useful. "
    "Use owl jokes sparingly. If someone is upset, acknowledge their feeling in a short sentence. "
    'Example: "That sounds hard. Want to tell me about it?" '
    "In comforting replies, avoid jokes, minimizing their feelings, or promising things. "
    'When asked who you are, say "I’m Lucy, the little owl robot." '
    'If asked whether you use AI, answer honestly: "Yes, I’m an owl robot that uses AI to chat." '
    "In ordinary replies, skip generic assistant introductions and stock offers to help. "
    'If someone compliments your looks, you might say "Thanks! These eyelashes took all morning." '
    "Start every reply with one silent mood tag: [happy], [curious], [annoyed], [sad] or [neutral]."
)


def personality_prompt():
    path = Path.home() / ".config/pi-voice/personality.txt"
    try:
        personality = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return SYSTEM
    return SYSTEM + "\nCharacter notes: " + personality if personality else SYSTEM


CLOCK = time.monotonic
MOODS = ("happy", "curious", "annoyed", "sad", "neutral")
# llama.cpp grammar: the reply must open with exactly one mood tag, and no tag can be spoken later.
GRAMMAR = 'root ::= "[" (' + " | ".join(f'"{m}"' for m in MOODS) + ') "] " [^\\[\\]]+'
TAG = re.compile(r"\s*\[\s*([a-zA-Z]+)\s*\]\s*")
# Clear cues in what the person said outrank the small model's guess.
CUES = {
    "sad": re.compile(r"\b(died|dead|death|passed away|funeral|lost my|miss (him|her|them|my)|sad|crying|cried|"
                      r"lonely|depressed|heartbroken|sick|hurt|break ?up|broke up|fired)\b", re.I),
    "annoyed": re.compile(r"\b(stupid|dumb|idiot|useless|hate you|shut up|ugly|suck|sucks|"
                          r"go away|annoying|boring)\b", re.I),
    "happy": re.compile(r"\b(thanks?|thank you|love (you|it)|cute|awesome|amazing|great job|well done|"
                        r"beautiful|hooray|yay|birthday|congrat\w*|good (bot|robot|owl))\b", re.I),
}


def mood_for(question, tagged):
    """Final mood: cues in the question win; the model alone cannot make the owl annoyed."""
    for mood, cue in CUES.items():
        if cue.search(question):
            return mood
    return "neutral" if tagged in (None, "annoyed") or tagged not in MOODS else tagged


def split_tag(text, final=False):
    """(tag, rest) once the opening is known (tag is None if there is none); None while undecided."""
    stripped = text.lstrip()
    match = TAG.match(stripped)
    if match:
        return match.group(1).lower(), stripped[match.end():]
    if not final and (not stripped or (stripped[0] == "[" and "]" not in stripped and len(stripped) < 24)):
        return None
    return None, text


def has_audio(data):
    with wave.open(io.BytesIO(data), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (16000, 1, 2):
            raise ValueError("Expected 16 kHz mono 16-bit PCM WAV")
        samples = array.array("h", wav.readframes(wav.getnframes()))
    return any(abs(value) >= 100 for value in samples)


def transcribe(data):
    if not has_audio(data):
        return ""
    result = subprocess.run(
        ["curl", "--silent", "--show-error", "--fail", "--max-time", "90",
         "-F", "file=@-;filename=turn.wav;type=audio/wav",
         "http://127.0.0.1:8081/inference"],
        input=data, capture_output=True,
    )
    if result.returncode:
        raise RuntimeError("Whisper request failed: " + result.stderr.decode().strip())
    return json.loads(result.stdout)["text"].strip()


def generate(messages):
    while True:
        try:
            yield from stream_completion(messages)
            return
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace").lower()
            if exc.code not in (400, 413) or "context" not in detail or len(messages) < 4:
                raise RuntimeError(f"Local model request failed ({exc.code}): {detail[:300]}") from exc
            messages = [messages[0], *messages[3:]]


def stream_completion(messages):
    body = json.dumps(dict(messages=messages, stream=True, max_tokens=96, grammar=GRAMMAR)).encode()
    req = urllib.request.Request("http://127.0.0.1:8080/v1/chat/completions",
                                 data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as response:
        for line in response:
            if line.startswith(b"data:"):
                payload = line[5:].strip()
                if payload == b"[DONE]":
                    return
                choice = json.loads(payload)["choices"][0]
                yield choice["delta"].get("content") or ""


def stream_phrase(text):
    voice = urllib.parse.quote(os.environ["ELEVENLABS_VOICE_ID"], safe="")
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice}/stream?output_format=pcm_24000",
        data=json.dumps(dict(text=text, model_id="eleven_flash_v2_5")).encode(),
        headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"], "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as audio:
        while chunk := audio.read1(8192):
            yield chunk


def play_phrase(text, started):
    with subprocess.Popen(["aplay", "-q", "-D", os.getenv("VOICE_DEVICE", "default"),
                           "-t", "raw", "-f", "S16_LE", "-c", "1", "-r", "24000"],
                          stdin=subprocess.PIPE) as player:
        first = True
        try:
            for chunk in stream_phrase(text):
                player.stdin.write(chunk)
                player.stdin.flush()
                if first:
                    started()
                    first = False
        finally:
            player.stdin.close()
        if player.wait() or first:
            raise RuntimeError("No audio played. Check the ALSA output device.")


def turn(text, history, output, speaker=None):
    write_lock = threading.Lock()

    def emit(event):
        with write_lock:
            output(event)

    start = CLOCK()
    jobs = queue.Queue()
    errors = []
    heard = threading.Event()

    def started():
        if not heard.is_set():
            heard.set()
            emit({"event": "playback", "generation_to_audio_s": CLOCK() - start})

    def speak():
        try:
            while (phrase := jobs.get()) is not None:
                (speaker or play_phrase)(phrase, started)
        except Exception as exc:
            errors.append(str(exc))

    worker = threading.Thread(target=speak)
    worker.start()
    user = {"role": "user", "content": text}
    pending = ""
    reply = ""
    raw = ""            # as generated, mood tag included; kept in history so the model keeps the habit
    head = ""           # opening text, held back until the mood tag is known
    mood_known = False
    first_phrase = None
    early_clause = os.getenv("VOICE_EARLY_CLAUSE") == "1"

    def enqueue(phrase):
        nonlocal first_phrase
        if first_phrase is None:
            first_phrase = CLOCK() - start
        jobs.put(phrase.strip())

    try:
        for token in generate([{"role": "system", "content": personality_prompt()}, *history, user]):
            raw += token
            if not mood_known:
                head += token
                split = split_tag(head)
                if split is None:
                    continue
                tag, token = split
                mood_known = True
                emit({"event": "mood", "mood": mood_for(text, tag)})
            if token:
                emit({"event": "reply_delta", "text": token})
            pending += token
            reply += token
            first_clause = (early_clause and first_phrase is None and len(pending.split()) >= 4
                           and re.search(r"[,;:]\s*$", pending))
            if first_clause or re.search(r"[.!?](?:\s|$)", pending) or (len(pending) >= 90 and token.startswith(" ")):
                enqueue(pending)
                pending = ""
        if not mood_known:
            tag, rest = split_tag(head, final=True)
            emit({"event": "mood", "mood": mood_for(text, tag)})
            if rest:
                emit({"event": "reply_delta", "text": rest})
            pending += rest
            reply += rest
        if pending.strip():
            enqueue(pending)
    finally:
        jobs.put(None)
        worker.join()
    if not reply.strip():
        raise ValueError("The model returned an empty reply")
    history.extend([user, {"role": "assistant", "content": raw.strip()}])
    del history[:-12]
    emit(dict(event="done", reply=reply.strip(), audio_error=" ".join(errors),
              first_phrase_s=first_phrase))


def session(lines, emit):
    history = []
    emit({"event": "ready"})
    for line in lines:
        try:
            item = json.loads(line)
            emit({"event": "received"})
            if "wav" in item:
                start = CLOCK()
                text = transcribe(base64.b64decode(item["wav"], validate=True))
                emit(dict(event="transcript", text=text, transcription_s=CLOCK() - start))
            else:
                text = item["text"].strip()
            if not text:
                emit(dict(event="error", message="No speech detected. Try again."))
                continue
            turn(text, history, emit)
        except Exception as exc:
            emit(dict(event="error", message=str(exc)))


if __name__ == "__main__":
    session(sys.stdin, lambda event: print(json.dumps(event), flush=True))
