# Talk to the Raspberry Pi

Open the full demo invite on your phone. Type a question and tap **Send**, or tap **Start recording**, allow microphone access, then tap **Finish question**. The invite grants access automatically. If you open the bare site address, the page asks for the pairing code.

## Where each part runs

| Component | Where it runs | What it does |
|---|---|---|
| Phone browser | Your phone | Shows the conversation, records microphone audio as WAV, sends typed or spoken questions, and plays the reply. A Bluetooth speaker paired with the phone can play the reply. The phone chooses the active microphone. |
| Voice app | Raspberry Pi 5 | Serves the page and API, checks pairing, and keeps recent conversation turns in memory for each browser session. Refreshing starts a new conversation. |
| Speech recognition | Raspberry Pi 5 | Whisper tiny.en, through `whisper.cpp`, transcribes English audio locally. Typed questions skip transcription. |
| Reply generation | Raspberry Pi 5 | Qwen2.5 1.5B Q4_K_M, through `llama.cpp`, generates replies locally using recent conversation turns. |
| Voice synthesis | ElevenLabs | The Pi sends generated reply text to ElevenLabs. ElevenLabs returns speech audio, which the Pi relays to the browser. |
| Public HTTPS link | Cloudflare and the Mac | Cloudflare provides the HTTPS address. The temporary connector runs on the Mac and sends requests through its SSH tunnel to the Pi. |

The browser sends recordings and typed questions to the Pi through Cloudflare when guests use the public link. The models run on the Pi. Spoken replies require the Pi's internet connection and working ElevenLabs credentials. The temporary public link also needs the Mac, its SSH tunnel, and the Cloudflare connector to stay online. If speech synthesis fails after the Pi generates a reply, the browser can still show the reply text.

The Pi was tested with a recorded question followed by a typed follow-up. It transcribed the recording, recalled the name, and returned ElevenLabs audio. The public link was also tested with a typed question. Microphone and Bluetooth playback on a physical iPhone still need a device check. [Deployment and test notes](../docs/handoffs/feat-pi-voice.md)

## Give Lucy your own voice and personality

Choose a voice in your ElevenLabs account and copy its voice ID. On the prepared Pi, run the following from the deployed voice directory, substituting your chosen ID.

```sh
cd ~/pi-voice
python3 configure.py --voice-id YOUR_VOICE_ID
systemctl --user restart pi-voice.service
```

The voice-only command preserves the existing API key, pairing code, and other settings. For first-time setup, run `python3 configure.py` to enter both the key and voice ID. The speech model is ElevenLabs Flash v2.5.

To shape Lucy’s wording, put a short plain-text description in `~/.config/pi-voice/personality.txt` on the Pi. For example, “Lucy has a dry sense of humor. Use it sparingly. When someone sounds upset, answer gently.” The next turn reads the file. With no character notes Lucy uses her default friendly, curious owl personality.

The phone page streams Lucy’s reply into one bubble as the words arrive. Eye mood tags are private. The timing line shows when the first words appeared, when audio was scheduled for playback, and when the complete server reply arrived. Bluetooth and speaker latency can delay what the listener hears. To audition earlier phrasing, set `VOICE_EARLY_CLAUSE=1` in the Pi voice environment file and restart the service. This allows the first speech request at a comma, colon, or semicolon after four words. The default keeps sentence boundaries and the existing long-phrase fallback.

When Lucy spots a phone, she can play a short joke through an open, paired conversation page. Tap **Start recording** or **Send** once so the browser grants playback permission. A joke plays once per sighting with a 12-second cooldown. The page waits for a pause in conversation and uses the tracker's reactions service on Pi port 8091.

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
