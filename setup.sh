#!/bin/sh
# Run once while online (macOS / Linux).
set -e
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
ollama pull qwen3.5:4b
ollama pull nomic-embed-text
echo "Done. Start with: sh run.sh"
