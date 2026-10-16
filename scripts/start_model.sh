#!/bin/sh
# Prefer this development checkout's ignored portable runtime when available.
set -eu
pawgress_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
pawgress_ollama="$pawgress_root/.runtime/ollama/ollama"
if [ -x "$pawgress_ollama" ]; then
    export OLLAMA_MODELS="$pawgress_root/.runtime/models"
elif command -v ollama >/dev/null 2>&1; then
    pawgress_ollama=$(command -v ollama)
else
    echo 'Install Ollama from https://ollama.com/download, then run ollama pull qwen3:4b.' >&2
    exit 1
fi
export OLLAMA_HOST="${OLLAMA_HOST:-127.0.0.1:11434}"
export OLLAMA_NO_CLOUD=1
exec "$pawgress_ollama" serve
