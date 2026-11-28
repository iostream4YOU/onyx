#!/bin/bash
# Builds build/Onyx.app: the SwiftUI notch app that runs ONYX's Python engine.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
APP="$ROOT/build/Onyx.app"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

swiftc -O -swift-version 5 -parse-as-library \
    -target arm64-apple-macos14.0 \
    -framework AppKit -framework SwiftUI -framework Combine \
    macos/Onyx/*.swift -o "$APP/Contents/MacOS/Onyx"

# The app finds the engine through this path (override with ONYX_ROOT).
ESCAPED_ROOT=$(printf '%s' "$ROOT" | sed -e 's/[&#\\]/\\&/g')
sed "s#__ONYX_ROOT__#${ESCAPED_ROOT}#" macos/Info.plist > "$APP/Contents/Info.plist"

if [ -f macos/AppIcon.icns ]; then cp macos/AppIcon.icns "$APP/Contents/Resources/"; fi

# Ad-hoc signature so macOS can remember the permissions you grant (mic, screen, ...).
codesign --force --sign - "$APP" >/dev/null
echo "Built $APP"
