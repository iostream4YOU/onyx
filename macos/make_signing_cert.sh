#!/bin/bash
# Creates a self-signed code-signing certificate ("ONYX Local Signing") in your login keychain.
# Builds signed with it keep the permissions you grant ONYX across rebuilds. It never leaves this
# Mac; delete it any time in Keychain Access.
set -euo pipefail
NAME="ONYX Local Signing"
if security find-identity -p codesigning | grep -q "\"$NAME\""; then echo "Already exists."; exit 0; fi
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
openssl req -x509 -newkey rsa:2048 -keyout "$TMP/key.pem" -out "$TMP/cert.pem" -days 3650 -nodes -subj "/CN=$NAME" \
    -addext "keyUsage=critical,digitalSignature" -addext "extendedKeyUsage=critical,codeSigning" \
    -addext "basicConstraints=critical,CA:false" 2>/dev/null
openssl pkcs12 -export -legacy -inkey "$TMP/key.pem" -in "$TMP/cert.pem" -out "$TMP/onyx.p12" -passout pass:onyx-local -name "$NAME" 2>/dev/null
security import "$TMP/onyx.p12" -k ~/Library/Keychains/login.keychain-db -P onyx-local -T /usr/bin/codesign
echo "Created \"$NAME\". Rebuild with macos/build.sh."
