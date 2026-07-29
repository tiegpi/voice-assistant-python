#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

text="${1:-请介绍一下你自己}"

echo "Asking Qwen with text: $text"
.venv/bin/python voice_assistant.py ask "$text" --no-speak --no-play
