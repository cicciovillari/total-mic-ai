#!/usr/bin/env bash
# Download the impostor voices used by "mic-ai enroll" to set the "only my voice" threshold.
# Clips come from Multilingual LibriSpeech (CC BY 4.0); see scripts/impostors.yaml.
# Usage: scripts/fetch-impostors.sh [--dest DIR]
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
py="${MICAI_PYTHON:-$HOME/.local/share/mic-ai/venv/bin/python}"
[ -x "$py" ] || py="$(command -v python3)"
exec "$py" "$here/fetch_impostors.py" "$@"
