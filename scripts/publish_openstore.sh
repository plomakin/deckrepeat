#!/usr/bin/env bash
# Registers (if new), uploads revision, and publishes DeckRepeat to OpenStore (open-store.io)
# Usage:
#   OPENSTORE_API_KEY="<your-key>" ./scripts/publish_openstore.sh [changelog]
#   (Or store key once with 0600 permissions in ~/.config/openstore/api_key)
set -euo pipefail

PROJ="$(cd "$(dirname "$0")/.." && pwd)"
APP_ID="$(python3 -c "import json; print(json.load(open('${PROJ}/manifest.json'))['name'])")"
APP_TITLE="$(python3 -c "import json; print(json.load(open('${PROJ}/manifest.json'))['title'])")"
VERSION="$(python3 -c "import json; print(json.load(open('${PROJ}/manifest.json'))['version'])")"
ARCH="$(python3 -c "import json; print(json.load(open('${PROJ}/manifest.json'))['architecture'])")"
CLICK_FILE="${PROJ}/release/${APP_ID}_${VERSION}_${ARCH}.click"
KEY_FILE="${XDG_CONFIG_HOME:-${HOME}/.config}/openstore/api_key"
CHANGELOG="${1:-v1.0.0: Initial release with FSRS-5 & SM-2 schedulers, Basic/Reversed/Cloze note types, Anki .apkg (schema 11 & zstd schema 18) import/export, JSON backup, 365-day review heatmap, ContentHub sharing, audio/image media playback, Light/Dark/AMOLED themes, and edge-to-edge fullscreen mode.}"

API_KEY="${OPENSTORE_API_KEY:-}"
if [ -z "$API_KEY" ] && [ -r "$KEY_FILE" ]; then
    API_KEY="$(tr -d ' \t\r\n' < "$KEY_FILE")"
fi

if [ -z "$API_KEY" ]; then
    echo "ERROR: Set OPENSTORE_API_KEY or save it in ${KEY_FILE} (chmod 0600)." >&2
    exit 1
fi

if [ ! -f "$CLICK_FILE" ]; then
    echo "ERROR: Click file not found at $CLICK_FILE" >&2
    exit 1
fi

CURL_CMD=(curl -4 -sS)
if command -v devbox >/dev/null 2>&1; then
    CURL_CMD=(devbox curl -4 -sS)
fi

mkdir -p "${PROJ}/build"
OS_TMP="${PROJ}/build/.os_resp.json"
trap 'rm -f "$OS_TMP"' EXIT

check_code="$("${CURL_CMD[@]}" -o "$OS_TMP" -w "%{http_code}" "https://open-store.io/api/v4/manage/${APP_ID}?apikey=${API_KEY}")"
if [ "$check_code" = "404" ]; then
    echo "Registering new app ${APP_ID} (${APP_TITLE}) on OpenStore..."
    CREATE_JSON="$(python3 -c "import json; print(json.dumps({'id': '${APP_ID}', 'name': '${APP_TITLE}', 'license': 'MIT/X/Expat License'}))")"
    create_code="$("${CURL_CMD[@]}" -o "$OS_TMP" -w "%{http_code}" -X POST \
        "https://open-store.io/api/v4/manage?apikey=${API_KEY}" \
        -H "Content-Type: application/json" \
        -d "${CREATE_JSON}")"
    if [ "$create_code" -lt 200 ] || [ "$create_code" -ge 300 ]; then
        cat "$OS_TMP" >&2 || true
        echo >&2
        exit 1
    fi
elif [ "$check_code" -lt 200 ] || [ "$check_code" -ge 300 ]; then
    cat "$OS_TMP" >&2 || true
    echo >&2
    exit 1
fi

echo "Uploading $(basename "$CLICK_FILE") to OpenStore (${APP_ID} v${VERSION})..."
rev_code="$("${CURL_CMD[@]}" -o "$OS_TMP" -w "%{http_code}" -X POST \
    "https://open-store.io/api/v4/manage/${APP_ID}/revision?apikey=${API_KEY}" \
    -F "file=@${CLICK_FILE}" \
    -F "channel=noble" \
    -F "changelog=${CHANGELOG}")"
if [ "$rev_code" -lt 200 ] || [ "$rev_code" -ge 300 ]; then
    cat "$OS_TMP" >&2 || true
    echo >&2
    exit 1
fi

META_JSON="$(python3 -c '
import json
payload = {
    "name": "DeckRepeat",
    "tagline": "Offline spaced-repetition flashcards with FSRS-5, SM-2, Cloze & Anki .apkg import/export.",
    "description": "DeckRepeat is a fast, 100% offline, AppArmor-confined spaced-repetition flashcard app for Ubuntu Touch 24.04.\n\nFeatures:\n- FSRS-5 (default) and classic Anki SM-2 spaced-repetition schedulers\n- Import Anki .apkg decks (both legacy schema-11 and modern zstd-compressed schema-18 .anki21b) via ContentHub\n- Export decks or your full collection to Anki-compatible .apkg or self-contained JSON backups\n- Basic, Basic (and reversed card), and Cloze ({{c1::answer::hint}}) note types\n- Rich card rendering with embedded images, clickable hints, and [sound:...] audio playback\n- 365-day review heatmap, current & longest streak, retention %, and 14-day due forecast\n- Fast note browser with search, tag/deck/state filters, and suspend/unsuspend\n- Light, Dark, and True AMOLED (#000000) themes with edge-to-edge Fullscreen mode",
    "category": "Education & Reference",
    "license": "MIT/X/Expat License",
    "source": "https://github.com/plomakin/deckrepeat",
    "support_url": "https://github.com/plomakin/deckrepeat/issues",
    "keywords": ["flashcards", "spaced-repetition", "anki", "fsrs", "sm2", "apkg", "cloze", "study"],
    "published": True,
}
print(json.dumps(payload))
')"

echo "Updating metadata & publishing ${APP_ID}..."
put_code="$("${CURL_CMD[@]}" -o "$OS_TMP" -w "%{http_code}" -X PUT \
    "https://open-store.io/api/v4/manage/${APP_ID}?apikey=${API_KEY}" \
    -H "Content-Type: application/json" \
    -d "${META_JSON}")"
if [ "$put_code" -lt 200 ] || [ "$put_code" -ge 300 ]; then
    cat "$OS_TMP" >&2 || true
    echo >&2
    exit 1
fi

echo "Published! Check https://open-store.io/app/${APP_ID}"
