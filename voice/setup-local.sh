#!/usr/bin/env bash
# Install local speech assets independently of the running voice service.
set -euo pipefail
case "${1:-qwen}" in qwen|llama3b) ;; *) echo "Use qwen or llama3b" >&2; exit 2;; esac
[[ $(uname -sm) == 'Linux aarch64' ]] || { echo "Run on the Pi 5" >&2; exit 1; }
root="$HOME/.local/share/pi-voice"
mkdir -p "$root/models"
stage=$(mktemp -d "$root/.local-setup.XXXXXX")
trap 'rm -rf "$stage"' EXIT
fetch() {
  local name=$1 url=$2
  if [[ ! -s "$root/models/$name" ]]; then
    curl -fsSL --retry 2 "$url" -o "$stage/$name"
    mv "$stage/$name" "$root/models/$name"
  fi
}
if [[ ! -x "$root/piper/piper" ]]; then
  arch=aarch64
  if [[ $(getconf LONG_BIT) == 32 ]]; then arch=armv7l; fi
  curl -fsSL --retry 2 "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_linux_$arch.tar.gz" -o "$stage/piper.tgz"
  tar -xzf "$stage/piper.tgz" -C "$stage"
  "$stage/piper/piper" --help >/dev/null 2>&1
  mv -T "$stage/piper" "$root/piper"
fi
voice=en_US-lessac-medium.onnx
base=https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium
fetch "$voice" "$base/$voice"
fetch "$voice.json" "$base/$voice.json"
fetch lessac-MODEL_CARD "$base/MODEL_CARD"
if [[ ${1:-qwen} == llama3b ]]; then
  fetch llama3b.gguf https://huggingface.co/bartowski/Llama-3.2-3B-Instruct-GGUF/resolve/main/Llama-3.2-3B-Instruct-Q4_K_M.gguf
fi
command -v ffmpeg >/dev/null || { echo "Install ffmpeg for local speech playback" >&2; exit 1; }
