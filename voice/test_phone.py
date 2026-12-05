import base64
import http.client
import json
import threading
import unittest
from unittest.mock import patch

import phone
from test_voice import clip


class PhoneTests(unittest.TestCase):
    def setUp(self):
        phone.history.clear()
        server = phone.ThreadingHTTPServer(("127.0.0.1", 0), phone.Handler)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.port = server.server_port
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def post(self, wav, token=None):
        client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            client.request("POST", "/turn", wav, {"Authorization": "Bearer " + (token or phone.TOKEN)})
            resp = client.getresponse()
            data = resp.read()
            return resp.status, [json.loads(line) for line in data.splitlines()] if resp.status == 200 else []
        finally:
            client.close()

    def test_pairing_and_silence(self):
        self.assertEqual(self.post(clip(0), "invalid")[0], 403)
        self.assertEqual(self.post(clip(0))[1][-1]["event"], "error")
        self.assertEqual(phone.history, [])

    def test_stream_and_retry(self):
        audio = bytes(range(20))
        with patch.object(phone.robot, "transcribe", return_value="What's my name?"), patch.object(
            phone.robot, "generate", return_value=["Maya."]
        ), patch.object(phone.robot, "stream_phrase", side_effect=[RuntimeError("offline"), [audio]]):
            self.assertEqual(self.post(clip(400))[1][-1]["audio_error"], "offline")
            status, events = self.post(clip(400))
        self.assertEqual(status, 200)
        self.assertEqual([e["event"] for e in events], ["received","transcript","pcm","playback","done"])
        self.assertEqual(base64.b64decode(events[2]["data"]), audio)
        self.assertEqual(events[-1]["reply"], "Maya.")
