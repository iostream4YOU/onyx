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
    -framework AppKit -framework SwiftUI -framework Combine -framework ServiceManagement \
    macos/Onyx/*.swift -o "$APP/Contents/MacOS/Onyx"

# The app finds the engine through this path (override with ONYX_ROOT).
ESCAPED_ROOT=$(printf '%s' "$ROOT" | sed -e 's/[&#\\]/\\&/g')
sed "s#__ONYX_ROOT__#${ESCAPED_ROOT}#" macos/Info.plist > "$APP/Contents/Info.plist"

if [ -f macos/AppIcon.icns ]; then cp macos/AppIcon.icns "$APP/Contents/Resources/"; fi

# Sign with a stable local certificate if there is one, so the permissions you grant (mic, Screen
# Recording, Accessibility) survive rebuilds. Create it once with macos/make_signing_cert.sh.
# Without it, fall back to an ad-hoc signature (macOS then asks again after every rebuild).
IDENTITY="${ONYX_SIGN_IDENTITY:-ONYX Local Signing}"
if security find-identity -p codesigning 2>/dev/null | grep -q "\"$IDENTITY\""; then
    codesign --force --sign "$IDENTITY" "$APP" >/dev/null 2>&1 && echo "Signed with \"$IDENTITY\""
else
    codesign --force --sign - "$APP" >/dev/null
    echo "Ad-hoc signed (run macos/make_signing_cert.sh once to keep permissions across rebuilds)"
fi
echo "Built $APP"
