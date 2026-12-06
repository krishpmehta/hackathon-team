import base64
import http.client
import io
import json
import threading
import unittest
import wave
from unittest.mock import patch

import phone
from test_voice import clip


class PhoneTests(unittest.TestCase):
    def test_phone_joke_fires_once_and_rearms_after_cooldown(self):
        with patch.object(phone, "phone_visible", False), patch.object(
            phone, "last_reaction", -float("inf")
        ), patch.object(phone, "last_joke", None), patch.object(
            phone.random, "choice", side_effect=lambda lines: lines[0]
        ), patch.object(
            phone, "urlopen", side_effect=lambda *a, **k: io.BytesIO(
                json.dumps(next(detections)).encode()
            )
        ):
            detections = iter([{"phone_text": "Yes"}, {"phone": True}, {"phone_text": "No"},
                               {"phone_text": "Yes"}, {"phone": False}, {"phone": True}])
            self.assertEqual(phone.phone_reaction(0), phone.PHONE_JOKES[0])
            self.assertIsNone(phone.phone_reaction(13))  # same sighting
            self.assertIsNone(phone.phone_reaction(14))
            self.assertEqual(phone.phone_reaction(15), phone.PHONE_JOKES[1])
            self.assertIsNone(phone.phone_reaction(16))
            self.assertIsNone(phone.phone_reaction(17))  # too soon

    def test_phone_reaction_audio_is_louder_and_peak_limited(self):
        import struct

        samples = struct.pack("<4h", 2000, -4000, 10000, -20000)
        with patch.object(phone, "joke_audio", {}), patch.object(
            phone.robot, "stream_phrase", return_value=[samples]
        ) as synthesize:
            wav_bytes = phone.reaction_wav(phone.PHONE_JOKES[0])
            self.assertEqual(phone.reaction_wav(phone.PHONE_JOKES[0]), wav_bytes)
            synthesize.assert_called_once()
        with wave.open(io.BytesIO(wav_bytes), "rb") as wav:
            self.assertEqual((wav.getnchannels(), wav.getsampwidth(), wav.getframerate()), (1, 2, 24000))
            louder = struct.unpack("<4h", wav.readframes(4))
        self.assertGreater(louder[0], 2000)
        self.assertGreater(abs(louder[-1]), 20000)
        self.assertLessEqual(max(map(abs, louder)), 29204)

    def setUp(self):
        phone.conversations.clear()
        server = phone.ThreadingHTTPServer(("127.0.0.1", 0), phone.Handler)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.port = server.server_port
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def post(self, wav, token=None, **headers):
        client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            client.request("POST", "/turn", wav, {"Authorization": "Bearer " + (token or phone.TOKEN), **headers})
            resp = client.getresponse()
            data = resp.read()
            if resp.status != 200:
                return resp.status, []
            if headers.get("Accept") == "text/event-stream":
                self.assertEqual(resp.getheader("Content-Type"), "text/event-stream")
                lines = [line.removeprefix(b"data: ") for line in data.splitlines() if line]
            else:
                lines = data.splitlines()
            return resp.status, [json.loads(line) for line in lines]
        finally:
            client.close()

    def test_shareable_invite_route(self):
        client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        self.addCleanup(client.close)
        client.request("GET", "/join/" + phone.TOKEN)
        response = client.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Referrer-Policy"), "no-referrer")
        self.assertIn(b"inviteFromPath", response.read())

    def test_pairing_and_silence(self):
        self.assertEqual(self.post(clip(0), "invalid")[0], 403)
        self.assertEqual(self.post(clip(0))[1][-1]["event"], "error")


    def test_typed_sessions_are_isolated(self):
        def generate(messages):
            yield f"I have {len(messages)} messages."

        def ask(session):
            headers = {"Content-Type": "application/json", "X-Voice-Session": session,
                       "Accept": "text/event-stream"}
            return self.post(b'{"text":"Hello"}', **headers)[1][-1]["reply"]

        with patch.object(phone.robot, "generate", generate), patch.object(
            phone.robot, "stream_phrase", return_value=[b"ab"]
        ), patch.object(phone.robot, "transcribe") as transcribe:
            self.assertEqual(ask("1" * 32), "I have 2 messages.")
            self.assertEqual(ask("1" * 32), "I have 4 messages.")
            self.assertEqual(ask("2" * 32), "I have 2 messages.")
            transcribe.assert_not_called()

    def eye_post(self, body, token=None):
        client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            client.request("POST", "/eyes", body, {"Authorization": "Bearer " + (token or phone.TOKEN),
                                                   "Content-Type": "application/json"})
            return client.getresponse().status
        finally:
            client.close()

    def test_eye_events(self):
        sent = []
        with patch.object(phone, "notify_eyes", lambda state, **t: sent.append((state, t))):
            self.assertEqual(self.eye_post(b'{"state":"listening"}', "invalid"), 403)
            self.assertTrue(phone.busy.acquire(blocking=False))       # a turn is running
            try:
                self.assertEqual(self.eye_post(b'{"state":"speaking","delay_s":0.4,"for_s":6}'), 204)
            finally:
                phone.busy.release()
            for bad in (b'{"state":"angry"}', b'{"state":["idle"]}', b'[1]', b'nope', b'x' * 300):
                self.assertIn(self.eye_post(bad), (400, 413))
        self.assertEqual(sent, [("speaking", {"delay_s": 0.4, "for_s": 6})])

    def test_notify_eyes_without_daemon(self):
        with patch.dict("os.environ", {"OWL_EYES_SOCK": "/nonexistent/owl.sock"}):
            phone.notify_eyes("speaking", for_s=float("inf"), delay_s=3)

    def test_turn_marks_thinking(self):
        sent = []
        with patch.object(phone, "notify_eyes", lambda state, **t: sent.append(state)), patch.object(
            phone.robot, "generate", return_value=["Hi."]
        ), patch.object(phone.robot, "stream_phrase", return_value=[b"ab"]):
            self.post(b'{"text":"Hello"}', **{"Content-Type": "application/json"})
            self.post(clip(0))
        self.assertEqual(sent, ["thinking", "thinking", "idle"])

    def test_mood_goes_to_eyes_not_page(self):
        sent = []
        with patch.object(phone, "send_eyes", sent.append), patch.object(
            phone.robot, "generate", return_value=["[happy]", " Yay."]
        ), patch.object(phone.robot, "stream_phrase", return_value=[b"ab"]):
            events = self.post(b'{"text":"Thanks!"}', **{"Content-Type": "application/json"})[1]
        self.assertIn({"type": "mood", "mood": "happy"}, sent)
        self.assertNotIn("mood", [e["event"] for e in events])
        self.assertEqual(events[-1]["reply"], "Yay.")

    def test_stream_and_retry(self):
        audio = bytes(range(20))
        with patch.object(phone.robot, "transcribe", return_value="What's my name?"), patch.object(
            phone.robot, "generate", return_value=["Maya."]
        ), patch.object(phone.robot, "stream_phrase", side_effect=[RuntimeError("offline"), [audio]]):
            self.assertEqual(self.post(clip(400))[1][-1]["audio_error"], "offline")
            status, events = self.post(clip(400))
        self.assertEqual(status, 200)
        self.assertEqual([e["event"] for e in events], ["received","transcript","reply_delta","pcm","playback","done"])
        self.assertEqual(base64.b64decode(events[3]["data"]), audio)
        self.assertEqual(events[-1]["reply"], "Maya.")
