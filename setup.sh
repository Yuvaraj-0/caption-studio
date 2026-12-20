#!/usr/bin/env bash
# Install Caption Studio on Apple Silicon. Safe to rerun after an interrupted download.
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-all}" in
  all|tamil|english|--no-models) mode="${1:-all}" ;;
  *) echo 'Usage: bash setup.sh [all|tamil|english|--no-models]' >&2; exit 2 ;;
esac
if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
  echo "Use an Apple Silicon Mac in a native arm64 Terminal." >&2
  exit 1
fi
if ! command -v brew >/dev/null; then
  echo "Install Homebrew from https://brew.sh and complete its Terminal setup first." >&2
  exit 1
fi
if [[ ! -x .venv/bin/python ]]; then
  if command -v python3.10 >/dev/null; then
    python3.10 -m venv .venv
  else
    command -v python3.11 >/dev/null || brew install python@3.11
    python3.11 -m venv .venv
  fi
fi
if ! command -v node >/dev/null || ! command -v npm >/dev/null; then
  brew install node
fi
if ! node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 20 ? 0 : 1)'; then
  echo "Select Node.js 20 or newer, then run setup again." >&2
  exit 1
fi
for package in ffmpeg-full libsndfile; do
  if ! brew list --versions "$package" >/dev/null 2>&1; then
    brew install "$package"
  fi
done
export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"
echo "Installing Python dependencies in .venv"
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -c 'from backend.config import verify_ffmpeg_ass; verify_ffmpeg_ass()'
echo "Building the editor and installing the Chromium renderer"
(
  cd frontend
  npm ci --no-audit --no-fund
  ./node_modules/.bin/playwright-core install chromium --only-shell
  NEXT_TELEMETRY_DISABLED=1 npm run build
)
if [[ "$mode" == all || "$mode" == tamil ]]; then
  echo "Installing Kili for Tamil and Tanglish"
  .venv/bin/python -m scripts.install_kili
fi
if [[ "$mode" == all || "$mode" == english ]]; then
  echo "Installing Parakeet for English"
  .venv/bin/python -m scripts.install_english
fi
if [[ "$mode" == all ]]; then
  echo "Installing M2M100 for translation suggestions"
  .venv/bin/python -m scripts.install_translation
fi
echo "Setup complete. Run bash start.sh to open Caption Studio."
