# Decisions

Newest first. One line each: time · decision · why.

- [2026-12-05] · Reply mood comes from a grammar-forced `[mood]` tag in Qwen's reply, overridden by keyword cues in the question; the model alone cannot make the owl annoyed · without the grammar, Qwen 1.5B skipped or mangled tags, and it tagged sad news as "annoyed".
- [2026-12-05] · Eyes run as their own Pi process (`eyes/eyesd.py`) fed by JSON datagrams on a Unix socket · producers never block, and the eyes keep animating while Whisper and Qwen are busy.
- [2026-12-05] · Eye emotions come from fixed rules (pat → phone → conversation → greeting/tracking → idle), not an emotion model · cheap: 2–4 % of one Pi core; no measurable effect on voice latency.
- [2026-12-05] · The phone page reports recording start and audible playback to `POST /eyes` · only the browser knows when Cloudflare-buffered audio is actually heard.
- [14:20] · [Use SQLite] · [no time for Postgres setup]
- Use the phone microphone and speaker for the first live conversation. Keep Whisper and Qwen on the Pi and use ElevenLabs for the robot voice. A paired Bluetooth box can use the same phone interface.
