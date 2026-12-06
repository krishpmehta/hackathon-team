#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
root="$HOME/.local/share/pi-voice"
cfg="$HOME/.config/pi-voice/env"
if [[ -f $cfg ]]; then set -a; source "$cfg"; set +a; fi
model=${VOICE_LLM:-qwen}
case "$model" in qwen|llama3b) ;; *) echo "Unknown VOICE_LLM: $model" >&2; exit 1;; esac
[[ -s "$root/models/$model.gguf" ]] || { echo "Missing $model.gguf. Run the model setup first." >&2; exit 1; }
llm_port=${VOICE_LLM_PORT:-8080}
pids=()
cleanup() { for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done; }
trap cleanup EXIT
trap 'exit 130' INT TERM
"$root/bin/llama-server" -m "$root/models/$model.gguf" --host 127.0.0.1 --port "$llm_port" -c 2048 -t 4 >"$root/llama.log" 2>&1 &
pids+=("$!")
"$root/bin/whisper-server" -m "$root/models/tiny.en.bin" --host 127.0.0.1 --port 8081 -t 4 >"$root/whisper.log" 2>&1 &
pids+=("$!")
for ((i=0;i<180;i++)); do
  for pid in "${pids[@]}"; do kill -0 "$pid" || { echo "Model server stopped. Check logs in $root"; exit 1; }; done
  if curl -fsS --max-time 1 "http://127.0.0.1:$llm_port/health" >/dev/null 2>&1 && curl -fsS --max-time 1 http://127.0.0.1:8081/ >/dev/null 2>&1; then
    python3 phone.py &
    pids+=("$!")
    wait "$!"
    exit
  fi
  sleep 1
done
echo "Model startup timed out. Check logs in $root" >&2
exit 1
