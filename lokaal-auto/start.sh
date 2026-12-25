#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:${HOME}/.local/bin:${HOME}/.lmstudio/bin:${HOME}/.grok/bin:${HOME}/Library/Application Support/fnm/aliases/default/bin:${HOME}/.local/share/fnm/aliases/default/bin:${PATH}"
if [[ ! -d .venv ]]; then
  python3 -m venv .venv
fi
.venv/bin/pip install -q -r requirements.txt
echo "VIT AI system: http://127.0.0.1:8788"
exec .venv/bin/python -m app
