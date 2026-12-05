#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
root="$HOME/.local/share/pi-voice"
cfg="$HOME/.config/pi-voice/env"
if [[ -f $cfg ]]; then set -a; source "$cfg"; set +a; fi
pids=()
cleanup() { for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done; }
trap cleanup EXIT
trap 'exit 130' INT TERM
"$root/llama.cpp/build/bin/llama-server" -m "$root/models/qwen.gguf" --host 127.0.0.1 --port 8080 -c 2048 -t 4 >"$root/llama.log" 2>&1 &
pids+=("$!")
"$root/whisper.cpp/build/bin/whisper-server" -m "$root/models/tiny.en.bin" --host 127.0.0.1 --port 8081 -t 4 >"$root/whisper.log" 2>&1 &
pids+=("$!")
for ((i=0;i<180;i++)); do
  for pid in "${pids[@]}"; do kill -0 "$pid" || { echo "Model server stopped. Check logs in $root"; exit 1; }; done
  if curl -fsS --max-time 1 http://127.0.0.1:8080/health >/dev/null 2>&1 && curl -fsS --max-time 1 http://127.0.0.1:8081/ >/dev/null 2>&1; then
    python3 phone.py &
    pids+=("$!")
    wait "$!"
    exit
  fi
  sleep 1
done
echo "Model startup timed out. Check logs in $root" >&2
exit 1
