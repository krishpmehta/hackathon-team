# Raspberry Pi voice bench

Deployed to `bird@100.101.144.87:~/pi-voice`. The Pi 5 has an AArch64 kernel with an armhf userland. Qwen and Whisper run as AArch64 binaries using the cross-toolchain runtime. Both model checksums matched the publishers' digests. Both servers and the phone backend run in the transient user service `pi-voice-bench`.

Five synthetic WAV turns passed through the real loopback phone endpoint. Whisper transcribed “My name is Maya” and “What is my name?” correctly. Qwen answered “Your name is Maya” on all three follow-ups. From transcription start to the first generated phrase the five readings were 4.94, 4.64, 4.90, 5.22 and 5.39 seconds. Five automated tests passed on the Pi.

After private configuration, the selected ElevenLabs voice returned audio on all ten recorded turns. The first batch took 16.96, 4.01, 4.61, 5.11 and 5.32 seconds to first PCM on Pi loopback. A subsequent five-turn run in the same conversation measured 4.67, 5.23, 14.95, 16.33 and 15.86 seconds (median 14.95). The long turns spent 11–12 seconds reaching the first generated phrase. Actual phone microphone capture, network buffering and audible playback remain unverified. The Mac loopback tunnel was verified, and Tailscale Serve was awaiting tailnet activation at handoff. The [voice guide](../../voice/README.md) includes local browser access and the live acceptance run.

On this Pi, retrieve the current pairing code with `sudo journalctl _SYSTEMD_USER_UNIT=pi-voice-bench.service -o cat --no-pager | sed -n 's/^Phone pairing code: //p' | tail -1`. The service is transient and can be stopped with `systemctl --user stop pi-voice-bench`.
