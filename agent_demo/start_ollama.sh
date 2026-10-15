#!/bin/sh
# Start the optional project-local runtime, or use a normal Ollama installation.
set -eu
cd "$(dirname "$0")"
if [ -x .runtime/ollama/ollama ]; then
    export OLLAMA_MODELS="$PWD/.runtime/models"
    export OLLAMA_HOST="${OLLAMA_HOST:-127.0.0.1:11434}"
    exec .runtime/ollama/ollama serve
fi
if command -v ollama >/dev/null 2>&1; then
    exec ollama serve
fi
printf '%s\n' 'Install Ollama from https://ollama.com/download first.' >&2
exit 1
