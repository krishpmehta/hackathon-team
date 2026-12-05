# feat/owl-eyes handoff

Historical handoff. For current behavior and remaining work, use the [documentation map](../map.md) and [task list](../tasks.md).

**Done.** SPI0 and SPI1 are enabled on the Pi (rebooted 2026-12-05 04:12; backup at `/boot/firmware/config.txt.before-owl-eyes`). Both panels showed the calibration pattern correctly with rotation 0, RGB order and no offset. `eyes/eyesd.py` drives both panels at 20 FPS and uses 2–4 % of one core. The one-minute demo replay ran on the hardware. The voice app sends listening, thinking, speaking and idle events. On the Pi, a typed turn and the browser-style `/eyes` calls were verified arriving at the eye socket. Five typed turns showed no latency difference with the eyes on versus off. The eye daemon is left running as the transient user unit `owl-eyes`. The voice service `pi-voice-bench` was stopped again, as it was before this work. Restart it with `start-pi.sh` (this rotates the pairing code).

**Next.**
- Calibrate `center` and `radius` per eye once the CAD opening diameter is known (`eyes/README.md`).
- On the mounted robot, check from demo distance that happy, angry, thinking and neutral read clearly, and that the angry lids slope down toward the beak. If they slope the wrong way, swap `inner` in `config.json`.
- Run a real phone session: recording start should show listening, and speaking should begin when the audio is audible over Cloudflare. Close the browser mid-reply; the eyes should settle within 20 s.
- Write the OAK-D person and phone producer and the touch producer. Each sends events with `eyes/client.py`, and the person position should be the same signal the neck follows.

**Not verified.** Voice turns with Whisper (recorded audio) while the eyes run; only typed turns were benchmarked. Panel behaviour after many hours of running.

**Known gap.** If a second phone gets "Pi busy" (409), its page sends `idle` and briefly cancels the first conversation's eye state. With one phone at the demo this does not arise.
