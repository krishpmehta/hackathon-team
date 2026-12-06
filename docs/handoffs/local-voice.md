# Local voice comparison

The Pi 5 has 8 GB of memory and a 32-bit armhf userspace on a 64-bit kernel. Piper Lessac medium, its configuration and model card, and Llama 3.2 3B Instruct Q4_K_M are installed in the voice cache. The test application lives in `~/pi-voice-local-check`. The current QR service kept running with its existing configuration.

Five typed turns used the same prompts in the same order, with fresh conversation history and a separate model-server process per model. The eye and tracking services were active. The clock starts when the question enters the conversation pipeline and stops on the first 24 kHz Piper audio chunk. Phone capture, transcription and audible playback are outside this timing. The first turn includes first-prompt processing. The optional 3B download overlapped part of the Qwen run. Treat this as a demo comparison with one sample per question.

| Question | Qwen 1.5B | Llama 3.2 3B |
|---|---:|---:|
| I'm Maya. Who are you? | 27.70 s | 44.10 s |
| What can your robot body do? | 5.81 s | 11.84 s |
| How do owls find food at night? | 6.80 s | 16.85 s |
| Explain that to a six-year-old. | 4.87 s | 13.81 s |
| What is my name? | 5.74 s | 6.11 s |
| Median | 5.81 s | 13.81 s |

Llama explained nighttime hunting using hearing and sight, simplified its answer on request, and correctly recalled Maya. Qwen sidestepped the hunting question initially and gave its own name on the recall turn. Llama also claimed it could take pictures when asked about its body. The demonstrated camera capability is tracking.

A separate synthetic spoken question traversed the phone HTTP route, Whisper, Qwen and Piper. Whisper misheard the owl question on the espeak fixture. The server returned the first audio at 19.07 s and 4.45 s of synthesized reply. A second fixture asked “Hello Lucy. What can your wings do?” Whisper transcribed it correctly in 3.18 s. The first reply audio arrived at 7.98 s and lasted 3.07 s. Qwen incorrectly claimed the robot could fly. Headless Chrome separately scheduled streamed voice audio before receiving the final event and exposed replay afterward. Physical phone capture, speaker audibility and noise in the demo room remain to be checked.

Use the [voice guide](../../voice/README.md) to start the staged preview or repeat the comparison.
