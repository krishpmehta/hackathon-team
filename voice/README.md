# Talk to the Raspberry Pi

On the phone page, enter the pairing code. Type a question and tap **Send**, or tap **Start recording**, speak, and tap **Finish question**. The Pi transcribes English with Whisper tiny.en, generates a reply with Qwen2.5 1.5B Q4_K_M, and sends the reply text to ElevenLabs. The phone plays the returning audio. Pair a Bluetooth speaker with the phone to try it as the output. The phone OS selects the microphone. Verify the input with a short recording if the box has its own mic.

## Install on the Pi

From this checkout on the Mac, copy the voice directory. These commands assume key or interactive SSH access and a Pi 5 running Raspberry Pi OS with a 64-bit kernel with internet access, sudo, and several GB of free disk space.

```sh
ssh bird@100.101.144.87 'mkdir -p ~/pi-voice'
scp voice/*.py voice/*.sh voice/*.js voice/phone.html bird@100.101.144.87:~/pi-voice/
```

Then run on the Pi:

```sh
cd ~/pi-voice
bash setup-pi.sh
python3 configure.py
bash start-pi.sh
```

On a 32-bit armhf installation with a 64-bit kernel, setup uses the AArch64 cross-compiler and its runtime libraries. On a 64-bit installation it uses the native compiler. Setup builds pinned releases of llama.cpp and whisper.cpp and downloads their models. Enter the key and an accessible voice ID at the Pi terminal. Start prints a temporary phone pairing code after both models are ready. Keep it running for the session. Ctrl-C stops the servers and clears phone conversation history. Each SSH chat has separate history.

## Open on the phone

For a link you can send to people, use the [Cloudflare HTTPS setup](CLOUDFLARE.md).

The browser needs microphone permission and HTTPS. If the phone and Pi use the same Tailscale network, open a second Pi terminal and run:

```sh
tailscale serve --https=8443 http://127.0.0.1:8765
```

Open the HTTPS address it prints on the phone, enter the pairing code, and allow microphone access. This assumes Tailscale Serve and HTTPS are enabled for that tailnet. Keep the foreground proxy running for the demo. The Pi service only listens on loopback. For a Mac browser test, use an SSH tunnel and open `http://localhost:8765` on the Mac:

```sh
ssh -N -L 8765:127.0.0.1:8765 bird@100.101.144.87
```

## Acceptance run

1. Say “My name is Maya.” Wait for playback to finish. Ask “What’s my name?” and listen for “Maya.”
2. Ask five short questions with the models warm. The page shows upload plus acknowledgement, transcription, time to the first generated phrase, and time from finishing recording to scheduled playback. Record the displayed five-turn median and slowest time. Device and Bluetooth playback buffers can add audible delay.
3. Try a silent turn and another question. For an ElevenLabs failure, verify the reply text stays visible, the voice error appears, and recording is available again.

## Optional Pi speakers and Mac launcher

On the Pi, use `aplay -l` to identify a USB audio output. Try a local voice clip:

```sh
espeak-ng -w /tmp/pi-voice-check.wav "Raspberry Pi speaker check"
aplay /tmp/pi-voice-check.wav
```

Set `VOICE_DEVICE` in the Pi configuration file if the ALSA default is wrong (e.g. `plughw:CARD=Device,DEV=0`). Use the same device with `aplay -D` for the speaker check. With the Pi service running, the Mac launcher can send typed questions, WAV fixtures, or a live Mac microphone recording. Mac mic capture requires ffmpeg with AVFoundation and terminal microphone permission. Use `ffmpeg -f avfoundation -list_devices true -i ""` to identify its audio index.

```sh
python3 voice/mac.py bird@100.101.144.87 --text
python3 voice/mac.py bird@100.101.144.87 --wav name.wav recall.wav
python3 voice/mac.py bird@100.101.144.87 --device 0
```

WAV fixtures must be uncompressed 16 kHz, mono, signed 16-bit. Transcript, reply, and timing print on the Mac. The speaker route starts counting playback at the first audio write accepted by ALSA. Both routes use one ElevenLabs streaming request per generated phrase and keep the last six completed exchanges in memory.

Run the local tests from the checkout with `python3 -m unittest discover -s voice -v`.
