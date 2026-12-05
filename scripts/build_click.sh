#!/usr/bin/env bash
set -euo pipefail

PROJ="$(cd "$(dirname "$0")/.." && pwd)"
STAGE="${PROJ}/build/click_stage"
REL="${PROJ}/release"

rm -rf "$STAGE"
mkdir -p "$STAGE/assets" "$STAGE/qml" "$STAGE/src" "$REL"

python3 "${PROJ}/scripts/generate_icon.py"

cp "${PROJ}/manifest.json" "${STAGE}/manifest.json"
cp "${PROJ}/deckrepeat.apparmor" "${STAGE}/deckrepeat.apparmor"
cp "${PROJ}/deckrepeat.desktop" "${STAGE}/deckrepeat.desktop"
cp "${PROJ}/content-hub.json" "${STAGE}/content-hub.json"
cp "${PROJ}/assets/icon.png" "${STAGE}/assets/icon.png"
cp "${PROJ}/assets/icon.svg" "${STAGE}/assets/icon.svg"
cp "${PROJ}/qml/"*.qml "${STAGE}/qml/"
cp "${PROJ}/src/"*.py "${STAGE}/src/"
rm -rf "${STAGE}/src/__pycache__"

APP_ID="$(python3 -c "import json; print(json.load(open('${STAGE}/manifest.json'))['name'])")"
VERSION="$(python3 -c "import json; print(json.load(open('${STAGE}/manifest.json'))['version'])")"
ARCH="$(python3 -c "import json; print(json.load(open('${STAGE}/manifest.json'))['architecture'])")"
CLICK_NAME="${APP_ID}_${VERSION}_${ARCH}.click"

(cd "$REL" && /usr/bin/click build --no-validate "$STAGE")
ls -lh "${REL}/${CLICK_NAME}"
dpkg-deb -c "${REL}/${CLICK_NAME}"

if command -v devbox >/dev/null 2>&1; then
    if devbox sh -c "command -v click-review >/dev/null 2>&1" 2>/dev/null; then
        echo "Running click-review inside devbox..."
        devbox click-review "${REL}/${CLICK_NAME}"
    fi
fi
