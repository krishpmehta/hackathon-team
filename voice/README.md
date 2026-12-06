# Talk to the Raspberry Pi

Open the full demo invite on your phone. Type a question and tap **Send**, or tap **Tap to talk** and allow microphone access. Ask your question and pause briefly to send it, or tap **Send now**. The invite grants access automatically. If you open the bare site address, the page asks for the pairing code.

## Where each part runs

| Component | Where it runs | What it does |
|---|---|---|
| Phone browser | Your phone | Shows the conversation, records microphone audio as WAV, sends typed or spoken questions, and plays the reply. A Bluetooth speaker paired with the phone can play the reply. The phone chooses the active microphone. |
| Voice app | Raspberry Pi 5 | Serves the page and API, checks pairing, and keeps recent conversation turns in memory for each browser session. Refreshing starts a new conversation. |
| Speech recognition | Raspberry Pi 5 | Canary 180M Flash INT8 can transcribe English locally. Whisper tiny.en is the default on fresh installs and the fallback if Canary is unavailable. Typed questions skip transcription. |
| Reply generation | Raspberry Pi 5 | Qwen2.5 1.5B or Llama 3.2 3B Instruct (both Q4_K_M), through `llama.cpp`, generates replies locally using recent conversation turns. |
| Voice synthesis | Raspberry Pi 5 or ElevenLabs | Local mode speaks each generated phrase with Piper Lessac. The optional ElevenLabs provider uses the configured cloud voice. |
| Public HTTPS link | Cloudflare and the Mac | Cloudflare provides the HTTPS address. The temporary connector runs on the Mac and sends requests through its SSH tunnel to the Pi. |

The browser sends recordings and typed questions to the Pi through Cloudflare when guests use the public link. The models run on the Pi. Piper needs no network or credentials after installation. ElevenLabs requires internet and its own credentials. The temporary public link also needs the Mac, its SSH tunnel, and the Cloudflare connector to stay online. If speech synthesis fails after the Pi generates a reply, the browser can still show the reply text.

The Pi was tested with a recorded question followed by a typed follow-up. It transcribed the recording, recalled the name, and returned ElevenLabs audio. The public link was also tested with a typed question. Microphone and Bluetooth playback on a physical iPhone still need a device check. [Deployment and test notes](../docs/handoffs/feat-pi-voice.md)

## Use local speech

On an already prepared Pi, from the updated voice directory:

```sh
bash setup-local.sh qwen
python3 configure.py --tts piper --llm qwen
systemctl --user restart pi-voice.service
```

For the 3B comparison, run `bash setup-local.sh llama3b` and `python3 compare-local.py qwen llama3b`. This starts a temporary llama-server on a separate port for each model and sends five identical typed questions, including two follow-ups. It reports the answers and time until the first synthesized audio bytes. Camera and eyes can stay active. Listen on a paired phone to check microphone, playback and answer quality. To select the larger model for the demo, run `python3 configure.py --tts piper --llm llama3b` and restart the service. Switch back with `--llm qwen`.

The installer selects a Piper binary matching the Pi's userspace and downloads its English Lessac medium voice and model card. It uses ffmpeg to convert Piper output to the phone's 24 kHz mono format. The 3B model requires about 2 GB of extra disk space. Existing ElevenLabs configurations keep their provider until you select Piper. Fresh installations default to Piper.

## Use Canary on the Pi

Canary runs in the Pi's existing ARM64 `oak` Docker image. Set up that image first using the [camera setup](../vision/README.md). Copy `canary_server.py` and `pi-canary.service` to the Pi, then run these commands from the directory containing those files:

```sh
canary_dir="$HOME/.local/share/pi-voice/canary"
mkdir -p "$canary_dir/model" "$canary_dir/lib" "$HOME/.config/systemd/user"
install -m 644 canary_server.py "$canary_dir/"
install -m 644 pi-canary.service "$HOME/.config/systemd/user/"
model_repo=https://huggingface.co/csukuangfj/sherpa-onnx-nemo-canary-180m-flash-en-es-de-fr-int8/resolve/9077164e0d3dd1d5353743e89ceaa1d3a770838c
for file in encoder.int8.onnx decoder.int8.onnx tokens.txt; do
    curl -fL "$model_repo/$file" -o "$canary_dir/model/$file" || exit
done
docker run --rm --platform linux/arm64 --security-opt seccomp=unconfined \
  -v "$canary_dir":/canary oak python3 -m pip install --target /canary/lib sherpa-onnx==1.13.8
systemctl --user daemon-reload
systemctl --user enable --now pi-canary.service
```

Set `VOICE_ASR=canary` in `~/.config/pi-voice/env` and restart `pi-voice.service` after deploying the updated `robot.py`. Canary listens on loopback port 8082. Whisper remains available on port 8081 and handles a turn if the Canary request fails.

## Give Lucy your own voice and personality

Choose a voice in your ElevenLabs account and copy its voice ID. On the prepared Pi, run the following from the deployed voice directory, substituting your chosen ID.

```sh
cd ~/pi-voice
python3 configure.py --voice-id YOUR_VOICE_ID
systemctl --user restart pi-voice.service
```

The voice-only command preserves the existing API key, pairing code, and other settings. For first-time setup, run `python3 configure.py` to enter both the key and voice ID. The speech model is ElevenLabs Flash v2.5.

[Lucy’s character guide](personality.txt) is the local model’s system prompt. It defines her personality, the facts she knows about her body, and how she talks to visitors. Lucy can discuss everyday topics and follow up on the conversation. Edit the guide and restart the voice service to load a revised personality. The phone-camera greeting is defined separately in phone.py.

The phone page streams Lucy’s reply into one bubble as the words arrive. Eye mood tags are private. The timing line shows when the first words appeared, when audio was scheduled for playback, and when the complete server reply arrived. Bluetooth and speaker latency can delay what the listener hears. Speech starts at an opening clause or after six complete words in a longer opening. Later sentences are queued in order while the model continues writing. The phone schedules incoming audio immediately and keeps the full reply for replay. Set `VOICE_EARLY_CLAUSE=0` to restore sentence-based opening phrases.

When Lucy spots a phone, she can call out one of ten randomly selected lines through an open, paired conversation page. Tap **Tap to talk** or **Send** once so the browser grants playback permission. The reaction is louder than ordinary speech where the audio has room for a boost. It plays once per sighting with a 12-second cooldown and avoids repeating the previous line. The page waits for a pause in conversation and uses the tracker's reactions service on Pi port 8091.

## Install on the Pi

From this checkout on the Mac, copy the voice directory. These commands assume key or interactive SSH access and a Pi 5 running Raspberry Pi OS with a 64-bit kernel with internet access, sudo, and several GB of free disk space.

```sh
ssh bird@100.101.144.87 'mkdir -p ~/pi-voice'
scp voice/*.py voice/*.sh voice/*.js voice/personality.txt voice/phone.html bird@100.101.144.87:~/pi-voice/
```

Then run on the Pi:

```sh
cd ~/pi-voice
bash setup-pi.sh
python3 configure.py --tts piper --llm qwen
bash start-pi.sh
```

On a 32-bit armhf installation with a 64-bit kernel, setup uses the AArch64 cross-compiler and its runtime libraries. On a 64-bit installation it uses the native compiler. Setup builds pinned releases of llama.cpp and whisper.cpp and downloads their models. The local profile uses no API key. Start prints a temporary phone pairing code after both models are ready. Keep it running for the session. Ctrl-C stops the servers and clears phone conversation history. Each SSH chat has separate history.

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

1. Ask “How do owls find mice in the dark?” and then “Explain that more simply.” Listen for the simpler hunting explanation. Ask for a pancake topping and then say you are out of lemons. Listen for a direct suggestion and a follow-up that uses that detail.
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

WAV fixtures must be uncompressed 16 kHz, mono, signed 16-bit. Transcript, reply, and timing print on the Mac. The speaker route starts counting playback at the first audio write accepted by ALSA. Both routes synthesize each generated phrase with the selected provider and keep the last six completed exchanges in memory.

Run the local tests from the checkout with `python3 -m unittest discover -s voice -v`.

### Preview without switching the live QR service

The Pi test copy lives in `~/pi-voice-local-check`. To try Piper with the running Qwen and Whisper servers, launch a separate phone backend from that directory. It prints its own pairing code and uses a separate conversation history.

```sh
VOICE_HTTP_PORT=8766 VOICE_TTS=piper python3 phone.py
```

On the Mac, run `ssh -N -L 8766:127.0.0.1:8766 bird@100.101.144.87`, open `http://localhost:8766`, and enter the preview code. Stop the preview with Ctrl-C. It shares inference capacity and robot eye events with the live service, so schedule interactive tests between demos.
