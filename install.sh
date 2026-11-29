#!/bin/bash
# ONYX installer: sets up the engine, downloads the on-device models, and builds the notch app.
#
#   git clone https://github.com/iostream4YOU/onyx.git && cd onyx && ./install.sh
#
# Options:
#   --no-models      don't download the models now (they download on first use instead)
#   --applications   also put Onyx.app in /Applications
#   --sign           create a local code-signing certificate so macOS remembers ONYX's permissions
#                    across rebuilds (adds one certificate to your login keychain; asks first)
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
MODELS=1; APPS=0; SIGN=0
for arg in "$@"; do
    case "$arg" in
        --no-models) MODELS=0 ;;
        --applications) APPS=1 ;;
        --sign) SIGN=1 ;;
        -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
        *) echo "Unknown option: $arg"; exit 1 ;;
    esac
done

bold() { printf "\033[1m%s\033[0m\n" "$*"; }
fail() { printf "\033[31m✗ %s\033[0m\n" "$*"; exit 1; }
ok() { printf "\033[32m✓\033[0m %s\n" "$*"; }

bold "ONYX installer"

# 1. The Mac
[ "$(uname -s)" = "Darwin" ] || fail "ONYX runs on macOS."
[ "$(uname -m)" = "arm64" ] || fail "ONYX needs an Apple silicon Mac (M1 or newer): the models run on MLX."
MACOS_MAJOR=$(sw_vers -productVersion | cut -d. -f1)
[ "$MACOS_MAJOR" -ge 14 ] || fail "ONYX needs macOS 14 Sonoma or newer (you have $(sw_vers -productVersion))."
MEM_GB=$(( $(sysctl -n hw.memsize) / 1073741824 ))
ok "Apple silicon, macOS $(sw_vers -productVersion), ${MEM_GB} GB memory"
[ "$MEM_GB" -ge 8 ] || echo "  Note: 8 GB or more is recommended."

# 2. Swift (to build the notch app)
if ! xcode-select -p >/dev/null 2>&1 || ! command -v swiftc >/dev/null 2>&1; then
    fail "Xcode Command Line Tools are needed to build the app. Run: xcode-select --install   then run ./install.sh again."
fi
ok "Swift $(swiftc --version 2>/dev/null | head -1 | sed -E 's/.*version ([0-9.]+).*/\1/')"

# 3. Python 3.11+
PY=""
for c in python3.13 python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
        PY="$(command -v "$c")"; break
    fi
done
[ -n "$PY" ] || fail "Python 3.11 or newer is needed. Install it with Homebrew: brew install python@3.12"
ok "Python $("$PY" -c 'import platform; print(platform.python_version())')"

# 4. The engine
bold "Installing the engine…"
[ -d .venv ] || "$PY" -m venv .venv
# PYTHONWARNINGS quiets setuptools' build-time deprecation notices (real errors still show).
PYTHONWARNINGS=ignore .venv/bin/python -m pip install --quiet --disable-pip-version-check --upgrade pip
PYTHONWARNINGS=ignore .venv/bin/python -m pip install --quiet --disable-pip-version-check -e ".[dev]"
ok "Engine installed in .venv"

# 5. Models (all run on this Mac; nothing you say leaves it)
if [ "$MODELS" = 1 ]; then
    bold "Downloading the on-device models (about 3.3 GB, once)…"
    .venv/bin/python - <<'PY'
import os
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "0")
from huggingface_hub import snapshot_download
from onyx.config import get_config
print("  · language model:", get_config().model, "(2.3 GB)")
snapshot_download(get_config().model)
print("  · speech recognition: NVIDIA Parakeet TDT 0.6B v3 (0.6 GB)")
from onyx.voice.asr import Transcriber
Transcriber()
print("  · voice: Kokoro-82M (0.3 GB)")
from onyx.voice.neural_tts import KokoroVoice
KokoroVoice()
PY
    ok "Models ready"
else
    echo "  Skipped: the models download the first time they're needed."
fi

# 6. Optional: a stable local signing identity, so permissions survive rebuilds
if [ "$SIGN" = 1 ]; then
    bash macos/make_signing_cert.sh
fi

# 7. The notch app
bold "Building the notch app…"
bash macos/build.sh | sed 's/^/  /'
APP="$ROOT/build/Onyx.app"
if [ "$APPS" = 1 ]; then
    rm -rf "/Applications/Onyx.app"
    cp -R "$APP" /Applications/
    APP="/Applications/Onyx.app"
    ok "Copied to /Applications"
fi

bold "Done. Start ONYX:"
echo "  open \"$APP\""
echo
echo "Two little eyes appear under your notch, and a matching icon in the menu bar (with Quit)."
echo "Hold right ⌘ and talk · hold right ⌥ to dictate · click the notch to type."
echo "macOS will ask for these the first time each is needed (all for ONYX itself):"
echo "  Microphone · Accessibility + Input Monitoring (talk keys, dictation) · Screen Recording (\"what's on my screen?\")"
echo "Keep this folder where it is: the app runs its engine from here."
