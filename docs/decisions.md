# Decisions

Newest first. One line each: time · decision · why.

- [2026-12-05] · Camera detection uses YOLOv8n (COCO, 640×352) on the OAK-D's chip with stereo depth, keeping only person and phone · COCO has both classes, the wide input suits small phones, and the Pi's CPU stays free for voice; 12.7 results/s on USB 2.
- [2026-12-05] · Camera work is split into camera (`camera.py`, frames) and logic (`logic.py`, events), joined by a JSONL frame format in vision/README.md · two developers work in parallel without touching the same files; the logic is tested on recordings without a camera.
- [2026-12-05] · A phone counts only when held by a person (`--phone-rule hand`), unless test recordings show it misses too often, then any phone in view · a phone lying on a table should not make the owl angry.
- [2026-12-05] · Moods live in one head daemon (`head/headd.py`) that alone owns the servo bus and drives the eyes with `drive` events · one state machine and one writer means no conflicting moves, and the eyes stay in step with the head; the eyes fall back to their own rules within 0.5 s if it stops.
- [2026-12-05] · Focused mode consumes the documented `person` event, with `head/track_face.py` as a stand-in producer · the vision tracker task is still open; any producer of that event drops in.
- [2026-12-05] · Camera code runs in a 64-bit Docker container (`vision/run.sh`) with seccomp unconfined, not on the Pi's own Python · the Pi's userland is 32-bit and depthai ships no armhf wheels; the container leaves the voice and eyes setup untouched, while a fresh 64-bit OS would mean redoing both. (Tamanna)
- [2026-12-05] · Reply mood comes from a grammar-forced `[mood]` tag in Qwen's reply, overridden by keyword cues in the question; the model alone cannot make the owl annoyed · without the grammar, Qwen 1.5B skipped or mangled tags, and it tagged sad news as "annoyed".
- [2026-12-05] · Eyes run as their own Pi process (`eyes/eyesd.py`) fed by JSON datagrams on a Unix socket · producers never block, and the eyes keep animating while Whisper and Qwen are busy.
- [2026-12-05] · Eye emotions come from fixed rules (pat → phone → conversation → greeting/tracking → idle), not an emotion model · cheap: 2–4 % of one Pi core; no measurable effect on voice latency.
- [2026-12-05] · The phone page reports recording start and audible playback to `POST /eyes` · only the browser knows when Cloudflare-buffered audio is actually heard.
- [14:20] · [Use SQLite] · [no time for Postgres setup]
- Use the phone microphone and speaker for the first live conversation. Keep Whisper and Qwen on the Pi and use ElevenLabs for the robot voice. A paired Bluetooth box can use the same phone interface.
