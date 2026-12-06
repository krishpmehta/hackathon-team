import io
import unittest
import wave
from unittest.mock import patch

import robot


def clip(amplitude):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", ""))
        w.writeframes(amplitude.to_bytes(2, "little", signed=True) * 1600)
    return out.getvalue()


class ConversationTests(unittest.TestCase):
    def test_fresh_install_uses_piper_and_preserves_legacy_voice(self):
        with patch.dict(robot.os.environ, {}, clear=True):
            self.assertEqual(robot.tts_provider(), "piper")
            robot.os.environ.update(ELEVENLABS_API_KEY="test", ELEVENLABS_VOICE_ID="voice")
            self.assertEqual(robot.tts_provider(), "elevenlabs")
            robot.os.environ["VOICE_TTS"] = "piper"
            with patch.object(robot, "local_phrase", return_value=b"pcm"):
                self.assertEqual(b"".join(robot.stream_phrase("Hello")), b"pcm")

    def test_model_context_retry(self):
        import urllib.error
        error = urllib.error.HTTPError("http://localhost", 400, "Bad request", {}, io.BytesIO(b"context size exceeded"))
        messages = [{"content": name} for name in ["system", "old user", "old reply", "current"]]
        with patch.object(robot, "stream_completion", side_effect=[error, ["ok"]]) as ask:
            self.assertEqual(list(robot.generate(messages)), ["ok"])
        self.assertEqual(ask.call_args.args[0], [messages[0], messages[-1]])

    def test_character_prompt_and_open_reply_stream(self):
        import json
        self.assertIn("You are Lucy", robot.SYSTEM)
        messages = [{"role": "system", "content": robot.SYSTEM},
                    {"role": "user", "content": "What's a good pancake topping?"}]
        chunks = ["[curious] ", "Lemon and sugar.", " Blueberries work too."]
        lines = [b'data: {"choices":[]}' + b"\n"]
        for chunk in chunks:
            payload = json.dumps({"choices": [{"delta": {"content": chunk}}]})
            lines.append(f"data: {payload}\n".encode())
        lines.append(b"data: [DONE]\n")

        with patch.object(robot.urllib.request, "urlopen", return_value=io.BytesIO(b"".join(lines))) as request:
            self.assertEqual(list(robot.stream_completion(messages)), chunks)
        body = json.loads(request.call_args.args[0].data)
        self.assertEqual(body["messages"], messages)
        self.assertTrue(body["stream"])
        self.assertNotIn("grammar", body)

    def test_canary_transcribes_and_falls_back_to_whisper(self):
        import subprocess
        import urllib.error

        data = clip(400)
        with patch.dict(robot.os.environ, VOICE_ASR="canary"), patch.object(
            robot.urllib.request, "urlopen", side_effect=[
                io.BytesIO(b'{"text":"Hello from Canary."}'), urllib.error.URLError("offline")
            ],
        ) as request, patch.object(robot.subprocess, "run", return_value=subprocess.CompletedProcess(
            [], 0, stdout=b'{"text":"Hello from Whisper."}'
        )) as whisper:
            self.assertEqual(robot.transcribe(data), "Hello from Canary.")
            self.assertEqual(request.call_args.args[0].data, data)
            whisper.assert_not_called()
            self.assertEqual(robot.transcribe(data), "Hello from Whisper.")
            whisper.assert_called_once()

    def test_silence(self):
        self.assertFalse(robot.has_audio(clip(0)))
        self.assertTrue(robot.has_audio(clip(400)))
        # A WAV recorded to a pipe can declare 0xffffffff until its length is known.
        streamed = bytearray(clip(400))
        streamed[40:44] = b"\xff" * 4
        self.assertTrue(robot.has_audio(streamed))

    def test_turn_survives_tts_failure(self):
        history, events, prompts = [], [], []

        def generate(messages):
            prompts.append(list(messages))
            yield "Hello Maya."

        with patch.object(robot, "generate", generate), patch.object(
            robot, "play_phrase", side_effect=RuntimeError("speaker unavailable")
        ):
            for question in ("My name is Maya", "Who am I?"):
                robot.turn(question, history, events.append)
        self.assertEqual(prompts[1][1]["content"], "My name is Maya")
        self.assertEqual(prompts[1][2]["content"], "Hello Maya.")
        self.assertEqual(events[-1]["reply"], "Hello Maya.")
        self.assertIn("speaker unavailable", events[-1]["audio_error"])


class MoodTests(unittest.TestCase):
    def test_split_tag(self):
        self.assertIsNone(robot.split_tag("["))
        self.assertIsNone(robot.split_tag(" [hap"))
        self.assertEqual(robot.split_tag("[happy] Hi"), ("happy", "Hi"))
        self.assertEqual(robot.split_tag("Hello there"), (None, "Hello there"))
        self.assertEqual(robot.split_tag("[hap", final=True), (None, "[hap"))

    def test_mood_for(self):
        self.assertEqual(robot.mood_for("My dog died yesterday.", "annoyed"), "sad")
        self.assertEqual(robot.mood_for("You are a stupid robot", "neutral"), "annoyed")
        self.assertEqual(robot.mood_for("Thank you so much!", "neutral"), "happy")
        self.assertEqual(robot.mood_for("What time is it?", "annoyed"), "neutral")   # model alone cannot glare
        self.assertEqual(robot.mood_for("Why is the sky blue?", "curious"), "curious")
        self.assertEqual(robot.mood_for("Hi", "furious"), "neutral")
        self.assertEqual(robot.mood_for("Hi", None), "neutral")

    def test_tag_is_never_spoken(self):
        spoken, events, history = [], [], []

        def generate(messages):
            yield from ["[", "cur", "ious", "]", " Ooh", ", light", " bends!", " Fun."]

        with patch.object(robot, "generate", generate):
            robot.turn("Why is the sky blue?", history, events.append,
                       lambda phrase, started: spoken.append(phrase))
        self.assertEqual(events[0], {"event": "mood", "mood": "curious"})
        visible = "".join(e["text"] for e in events if e["event"] == "reply_delta")
        self.assertEqual(visible.strip(), events[-1]["reply"])
        self.assertEqual(spoken, ["Ooh, light bends!", "Fun."])
        self.assertEqual(events[-1]["reply"], "Ooh, light bends! Fun.")
        self.assertEqual(history[-1]["content"], "[curious] Ooh, light bends! Fun.")

    def test_first_clause_splitting_is_optional(self):
        chunks = ["[happy] When the sun sets,", " owls wake up."]
        for flag, expected in (("0", ["When the sun sets, owls wake up."]),
                               ("1", ["When the sun sets,", "owls wake up."])):
            spoken = []
            with patch.dict(robot.os.environ, VOICE_EARLY_CLAUSE=flag), patch.object(
                robot, "generate", return_value=iter(chunks)
            ):
                robot.turn("When do owls wake up?", [], lambda event: None,
                           lambda phrase, started: spoken.append(phrase))
            self.assertEqual(spoken, expected)

    def test_first_speech_starts_while_model_is_generating(self):
        import threading
        first = threading.Event()
        spoken = []

        def generate(messages):
            yield "[curious] Owls use their eyes and ears to"
            self.assertTrue(first.wait(1), "first words held until generation finished")
            yield " find prey."

        def speak(phrase, started):
            spoken.append(phrase)
            first.set()

        with patch.dict(robot.os.environ, VOICE_EARLY_CLAUSE="1"), patch.object(robot, "generate", generate):
            robot.turn("How do owls hunt?", [], lambda event: None, speak)
        self.assertEqual(spoken, ["Owls use their eyes and ears", "to find prey."])

    def test_untagged_reply_still_works(self):
        events = []
        with patch.object(robot, "generate", lambda m: iter(["Hi", " there."])):
            robot.turn("Hello", [], events.append, lambda phrase, started: None)
        self.assertEqual(events[0], {"event": "mood", "mood": "neutral"})
        self.assertEqual(events[-1]["reply"], "Hi there.")
