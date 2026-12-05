# Voice demo issues

| Problem | Evidence | Fix and acceptance check |
|---|---|---|
| Phone cannot reach the page | The Mac URL uses loopback. The Pi voice service works locally, and the Pi's tailnet still has Serve disabled. | Publish an HTTPS hostname through a Cloudflare Tunnel to the Pi. Open it from an iPhone and grant microphone access. |
| Recorded question never reaches the Pi | The screenshot shows “Unable to decode audio data.” The current browser code decodes the MediaRecorder blob before making the request. | Capture PCM and send a standard WAV. Verify that recording submits and receives a transcript across Safari and Chromium. |
| The demo only accepts speech | The browser has a record button and no text input. | Add a typed question form that uses the same Pi model and voice. Verify it works with microphone permission denied. |
| Waiting and recovery are hard to follow | The page provides a basic status line and exposes raw browser errors. Recorded benchmarks reached first audio in about 4–17 seconds. | Give recording, processing, and playback distinct states with reduced-motion support. Keep the written answer visible and give clear retry guidance. Measure latency independently of animation. |
| The phone backend shares one conversation across visitors | The existing HTTP handler stores a single history for every paired request. | Isolate history by browser session and keep access paired. Verify that a second visitor cannot recall the first visitor's exchange. |
| Browser playback has limited verification | The recorded Pi benchmark established that ElevenLabs streamed PCM. The phone's microphone and speaker still need a device check. | Verify text and streamed audio in-browser and finish with an audible iPhone test. |
