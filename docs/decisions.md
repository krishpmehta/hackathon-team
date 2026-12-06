# Decisions

Newest first. One line each: time · decision · why.

- [2026-12-06] · Use Canary 180M Flash INT8 on Lucy for faster transcription. Nine warm measurements across three synthetic clips gave medians of 1.86 s for Canary and 6.40 s for Whisper. Canary misheard the name Maya on the long clip. Keep Whisper as the fallback for failed Canary requests.
- [2026-12-06] · A deliberate hand wave replaces proximity as the excitement trigger. A confirmed phone takes priority.
- [2026-12-06] · Sync the live eye and servo controllers to main. Wings use −10° to 24° for shell clearance. The neck compensates for camera delay and sends its remaining planned turn to the eyes so pupils can lead it.
- [2026-12-06] · Use Lucy’s character guide as the local model prompt. Stream original answers on everyday topics while grounding claims about the robot and booth.
- [2026-12-06] · While tracking, the pupils point toward the visitor. Side glances resume when idle. The neck corrects outside the central 12% of the camera image, with a ±45° target range and a 10–32°/s adaptive cap based on the change in visitor bearing, including head rotation. Close-up sparkles and phone glare use the same neck controller so neither interrupts following.

- [2026-12-06] · Trigger the sparkly eyes at a measured 80 cm or closer. Rearm at 95 cm and require a valid depth reading.

- [2026-12-06] · Demo eyes watch and glance, glare when a phone is detected, and sparkle for four seconds inside 45 cm. A step back to 60 cm rearms the close reaction.

- [2026-12-06] · Lucy selects authored booth replies by visitor intent, including a short redirect for unrelated topics. Both the transcript and voice receive the selected line.

- [2026-12-06] · Start TTS at the opening clause or six complete words and schedule incoming PCM for recorded questions on the phone. Keep the saved reply for playback recovery.

- [2026-12-06] · Stage the all-local voice profile alongside the live QR service. Use Qwen as the low-latency baseline and offer Llama 3B for stronger follow-ups. See [Pi comparison](handoffs/local-voice.md).

- [2026-12-05] · Send voice turns after 1.2 seconds of quiet following sustained sound. Visitors can tap Send now when background noise keeps the microphone active.

- [2026-12-05] · Servo gestures run twice as fast (`TEMPO` 0.5) and sweep the full wing range, 5° to 26°; `sad` keeps its slow pace · Krish wants the owl more expressive; full-range sweeps are capped at the servos' top speed (300°/s), so big moves cannot go faster than the hardware.

- [2026-12-05] · Servos have four states: `happy` (happy/excited), `angry`, `sad` (nobody there) and `idle`, the null state whenever none of the others applies; `focused` is folded into `idle` · Krish's call: four basic states are easier to read on the robot than a separate focused mode.

- [2026-12-05] · Servos follow the face: `eyes/eyesd.py` announces its current mode and the person's x on `owl-servos.sock`, and `Servos.py --face` maps it to Ishan's four moods (`face_mood()`); expressions unchanged · Krish asked that wing and neck emotions always match the eyes; the eyes already decide the emotion, so one source of truth, and `--face` replaces MQTT input until `main.py` exists.
- [2026-12-05] · Show reply text as Qwen generates it and keep early clause synthesis optional · readers can see an answer while ElevenLabs prepares speech.

- [2026-12-05] · Share a two-lid squint between focused drive events and person tracking · keep an attentive expression while the owl follows someone.

- [2026-12-05] · Keep one local main branch and one working copy, with GitHub feature branches preserved · user-requested repository cleanup.
- [2026-12-05] · Document current socket components alongside the proposed MQTT integration and missing camera adapter · make checkout setup and remaining work explicit.

- [2026-12-05] · For anything about servos, Ishan's [servos/README.md](../servos/README.md) is correct: IDs 2/4 wings and 3 neck, moods `idle`/`happy`/`focused`/`angry` over MQTT `robot/mood` and `robot/target`. It replaces the entry below that gives `head/headd.py` the servo bus; `head/` must be brought in line (its IDs 1/2 and socket moods clash) · Krish's call: one servo spec, so two programs never fight over the bus or ID 2.

- [2026-12-05 20:05 CET] · Add five curved lashes to each eye and trigger camera excitement from proximity only · match the chosen eye reference and remove the arm-raise and dance reactions.

- [2026-12-05] · Architecture: camera service → `main.py` state machine → `Servos.py` and `display.py`, all on the Pi, joined by MQTT topics (`cam/tracks`, `cam/status`, `robot/mood`, `robot/target`) · one program owns the robot's state, so the eyes and the arms cannot disagree; see architecture.md.
- [2026-12-05] · Moods live in one head daemon (`head/headd.py`) that alone owns the servo bus and drives the eyes with `drive` events · one state machine and one writer means no conflicting moves, and the eyes stay in step with the head; the eyes fall back to their own rules within 0.5 s if it stops.
- [2026-12-05] · Focused mode consumes the documented `person` event, with `head/track_face.py` as a stand-in producer · the vision tracker task is still open; any producer of that event drops in.
- [2026-12-05] · Camera code runs in a 64-bit Docker container (`vision/run.sh`) with seccomp unconfined, not on the Pi's own Python · the Pi's userland is 32-bit and depthai ships no armhf wheels; the container leaves the voice and eyes setup untouched, while a fresh 64-bit OS would mean redoing both. (Tamanna)
- [2026-12-05] · Reply mood comes from a grammar-forced `[mood]` tag in Qwen's reply, overridden by keyword cues in the question; the model alone cannot make the owl annoyed · without the grammar, Qwen 1.5B skipped or mangled tags, and it tagged sad news as "annoyed".
- [2026-12-05] · Eyes run as their own Pi process (`eyes/eyesd.py`) fed by JSON datagrams on a Unix socket · producers never block, and the eyes keep animating while Whisper and Qwen are busy.
- [2026-12-05] · Eye emotions come from fixed rules (pat → phone → conversation → greeting/tracking → idle), not an emotion model · cheap: 2–4 % of one Pi core; no measurable effect on voice latency.
- [2026-12-05] · The phone page reports recording start and audible playback to `POST /eyes` · only the browser knows when Cloudflare-buffered audio is actually heard.
- [2026-12-06] · Servo zero position is set by hand before each test session (`Servos.py --set-zero`, saved per Pi in `~/.config/owl-servos/zero.json`) · the horns can sit differently after transport; a pose captured on the day keeps wings and neck true. (Krish)
- [2026-12-06] · Wings move 50 % faster (`WING_SPEED` 1.5, `WING_VMAX` 450°/s); sad keeps its pace · more expressive; full flaps may now ask for more than the servos give at 7.4 V, so check that flaps still reach the top. (Krish)
- [2026-12-06] · Eyes look at the person in every expression (`TRACK_GAIN` 1.4; lids and colour unchanged) and stop random glances while someone is tracked · Krish asked that the eyes track the person along with the head; the eyes lead and settle back to centre as the neck catches up. (Krish)
- [2026-12-06] · Neck follow aims at the person's bearing, corrected for camera delay (`FOLLOW_LATENCY` 0.18 s) and led by their angular speed (`FOLLOW_LEAD` 0.15 s), on a stiffer spring (`FOLLOW_W` 12) with a 120°/s cap; the eyes forward each new camera reading at once, tagged with a `seq` so repeats are ignored · the old follow stopped about 4° short of the person and lagged a walker by about 12° RMS in simulation; the new one settles within 2° in about 0.6 s and lags about 5°. A stiffer spring (ω 22) was faster but hunted when the real delay was off by 0.1 s, and that delay is not measured yet. (Krish)
- [2026-12-06] · The neck snaps onto a person more than 6° off at 300°/s, holds still until the camera has seen the result, then glides; it follows in every mood, with gesture head turns on top; happy and angry replay their full gesture every 3–6 s · Krish wanted Lucy to watch like an animal and keep following whatever the mood. Holding after a snap keeps an unknown camera delay from making the head hunt. (Krish)
- [2026-12-06] · Wing range −5° to 24° (was 5° to 26°): 26° hit the shell, and there was about 10° spare below · gestures now use the full travel; mid-gesture wing heights are fractions of it (`wing_at`). (Krish)
- [2026-12-06] · The neck moves on quintic paths re-planned from its current position, speed and acceleration (follow and gesture paths added together), replacing the snap-and-hold and the spring; the camera delay is measured live from ten candidates; the follow aims at the person's room bearing without subtracting the gesture's turn · Krish found the snaps jerky and the head torn between gesture and person. Subtracting the gesture made the two fight. In simulation: peak acceleration about 1800 instead of 10 000°/s², RMS jerk 7–12 k instead of about 200 k°/s³, and no hunting for delays of 0.05–0.35 s; servo CPU use stays about 1 %. (Krish)
- [2026-12-06] · Wings and gesture head turns move in quintic strokes that end already turning back (wingbeat-like), replacing the fixed curves and the idle full-speed endpoint writes; wing range −10° to 24°; angry rewritten as bristle, puff with a trembling head, and a full beat that slams and rebounds; tracking softened (1500°/s², turns of at least 0.3 s, re-plan only past 1°) and the measured delay switches only to a clearly better candidate · Krish asked for smooth bird-like motion in every gesture and 5° more travel below. (Krish)
- [2026-12-06] · Calmer motion: the person's bearing is smoothed by an alpha-beta filter, head turns take at least 0.45 s, gesture head turns are 60 % size and at least 0.6 s with no rebound, the angry puff heaves instead of trembling; the eye gaze moves on a critically damped spring; the servos send the eyes how far the head still has to turn (`head` event), and the eyes look there first, like a real head; full eye mode now mirrors the gaze like simple mode (1222c80) · Krish wanted lively but smooth, natural movement without jitter, and eyes that lead the head. Eye colours unchanged. (Krish)
- [2026-12-06] · Happy and angry are more expressive: more and quicker beats, a flutter in happy, three bristles and two slamming beats in angry, bigger and quicker head turns for these moods (`MOOD_NECK`), sharper turnover (`MOOD_BOUNCE`), and their full gestures repeat every 2–4 s · Krish asked for more excitement and more anger; every move stays on the smooth quintic paths. (Krish)
- [2026-12-06] · Angry keeps its head steady (45 % size, turns of at least 0.5 s) and puts its anger in the wings; while someone is in view no gesture turns the head more than 8° off them · Krish: it must not get so angry it cannot see; the camera sits on the head. (Krish)
- Use the phone microphone and speaker for the first live conversation. Keep Whisper and Qwen on the Pi and use ElevenLabs for the robot voice. A paired Bluetooth box can use the same phone interface.
