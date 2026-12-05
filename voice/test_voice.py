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
    def test_model_context_retry(self):
        import urllib.error
        error = urllib.error.HTTPError("http://localhost", 400, "Bad request", {}, io.BytesIO(b"context size exceeded"))
        messages = [{"content": name} for name in ["system", "old user", "old reply", "current"]]
        with patch.object(robot, "stream_completion", side_effect=[error, ["ok"]]) as ask:
            self.assertEqual(list(robot.generate(messages)), ["ok"])
        self.assertEqual(ask.call_args.args[0], [messages[0], messages[-1]])

    def test_silence(self):
        self.assertFalse(robot.has_audio(clip(0)))
        self.assertTrue(robot.has_audio(clip(400)))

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
