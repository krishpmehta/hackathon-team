#!/usr/bin/env bash
set -euo pipefail
[[ $(uname -sm) == 'Linux aarch64' ]] || { echo "Use a 64-bit Raspberry Pi OS installation"; exit 1; }
free -h
df -h "$HOME"
sudo apt-get update
sudo apt-get install -y cmake build-essential libcurl4-openssl-dev curl ca-certificates git python3 alsa-utils espeak-ng
root="$HOME/.local/share/pi-voice"
mkdir -p "$root/models"
cd "$root"
build() {
  local name=$1 tag=$2 target=$3
  if [[ ! -d $name ]]; then git clone --depth 1 --branch "$tag" "https://github.com/ggml-org/$name.git" "$name"; fi
  git -C "$name" describe --tags --exact-match | grep -Fx "$tag"
  cmake -S "$name" -B "$name/build" -DCMAKE_BUILD_TYPE=Release -DGGML_NATIVE=OFF -DGGML_OPENMP=ON
  cmake --build "$name/build" --config Release --target "$target" -j2
}
build llama.cpp b6000 llama-server
build whisper.cpp v1.7.6 whisper-server
fetch() {
  if [[ ! -s models/$1 ]]; then
    curl -fL --retry 3 "$2" -o "models/$1.part"
    mv "models/$1.part" "models/$1"
  fi
}
fetch qwen.gguf https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf
fetch tiny.en.bin https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-tiny.en.bin
