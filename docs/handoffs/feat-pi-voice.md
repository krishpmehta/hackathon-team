# Raspberry Pi voice bench

Historical handoff. For current behavior and remaining work, use the [documentation map](../map.md) and [task list](../tasks.md).

Deployed to `bird@100.101.144.87:~/pi-voice`. The Pi 5 has an AArch64 kernel with an armhf userland. Qwen and Whisper run as AArch64 binaries using the cross-toolchain runtime. Both model checksums matched the publishers' digests. Both servers and the phone backend run in the transient user service `pi-voice-bench`.

Five synthetic WAV turns passed through the real loopback phone endpoint. Whisper transcribed “My name is Maya” and “What is my name?” correctly. Qwen answered “Your name is Maya” on all three follow-ups. From transcription start to the first generated phrase the five readings were 4.94, 4.64, 4.90, 5.22 and 5.39 seconds. Five automated tests passed on the Pi.

After private configuration, the selected ElevenLabs voice returned audio on all ten recorded turns. The first batch took 16.96, 4.01, 4.61, 5.11 and 5.32 seconds to first PCM on Pi loopback. A subsequent five-turn run in the same conversation measured 4.67, 5.23, 14.95, 16.33 and 15.86 seconds (median 14.95). The long turns spent 11–12 seconds reaching the first generated phrase. Actual phone microphone capture, network buffering and audible playback remain unverified. The Mac loopback tunnel was verified, and Tailscale Serve was awaiting tailnet activation at handoff. The [voice guide](../../voice/README.md) includes local browser access and the live acceptance run.

On this Pi, retrieve the current pairing code with `sudo journalctl _SYSTEMD_USER_UNIT=pi-voice-bench.service -o cat --no-pager | sed -n 's/^Phone pairing code: //p' | tail -1`. The service is transient and can be stopped with `systemctl --user stop pi-voice-bench`.

The updated app captures microphone PCM in an AudioWorklet, supports typed requests and keeps separate browser conversations. It requests server-sent events so a named Cloudflare Tunnel can stream the audio. The roll-out restarted the Pi service and rotated the pairing code. Six Python tests passed on the Pi. A real WAV turn followed by a typed prompt recalled “Maya” and both returned ElevenLabs audio over the event stream. The named tunnel still needs authenticated Cloudflare access and an active domain. See the [issue list](../voice-issues.md) and [Cloudflare setup](../../voice/CLOUDFLARE.md).

## Public QR deployment, 5 December 2026

Lucy now runs the persistent user unit `pi-voice.service` on the Pi. User lingering is enabled for bird. Inspect it with `systemctl --user status pi-voice`. The app uses the existing fixed pairing code in the private Pi environment. After switching services, a synthetic spoken turn and typed follow-up both returned audio and recalled the name. The updated browser retains a busy recording or typed turn for Retry or Discard.

Public release is pending. An admin of Lucy's owning tailnet must approve Funnel. After approval, run `sudo tailscale funnel --bg --https=8443 http://127.0.0.1:8765` on Lucy. Build the QR from the reported public URL plus the existing private join path. Verify it from cellular with Tailscale off before printing. Two-phone contention, a five-turn phone latency run, and a Pi reboot in an agreed window remain to be checked.
