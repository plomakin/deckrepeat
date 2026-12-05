# DeckRepeat (`deckrepeat.plm`)

Native, 100% offline spaced-repetition flashcard app for **Ubuntu Touch 24.04** (Lomiri / QtQuick 2.12 + PyOtherSide Python 3.12 stdlib backend).

## Features

- **FSRS-5 & SM-2 Schedulers:** Modern FSRS-5 algorithm (default) with configurable desired retention, or classic Anki SM-2, with live next-interval previews on Again / Hard / Good / Easy.
- **Full Anki `.apkg` Compatibility:**
  - Import **both** legacy schema-11 (`collection.anki2` / `collection.anki21`) and modern zstd-compressed schema-18 (`collection.anki21b` with protobuf metadata & zstd media blobs) via ContentHub.
  - Export individual decks or your full collection to schema-11 `.apkg` packages or self-contained JSON backups.
- **Note Types & Rich Cards:** Basic, Basic (and reversed card), and Cloze (`{{c1::answer::hint}}`) templates, Mustache conditionals, clickable `[hint]` links, embedded offline images, and `[sound:...]` audio playback via `QtMultimedia`.
- **Browse & Organize:** Nested `Deck::Subdeck` hierarchy, search (`tag:`, `deck:`, `is:due`, `is:new`, `is:suspended`), suspend/unsuspend, and undo last review.
- **Statistics:** 365-day review heatmap, current & longest streaks, retention percentage, card state breakdown, and 14-day due forecast.
- **Native Lomiri UI:** Light, Dark, and True AMOLED (`#000000`) themes plus edge-to-edge Fullscreen mode (`F11` / `Esc` / header & Settings toggles).

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Build `.click` Package

```bash
./scripts/build_click.sh
```

Builds `release/deckrepeat.plm_1.0.0_all.click` and runs `click-review` inside `devbox`.

## Install on Ubuntu Touch

```bash
gdbus call --system --dest com.lomiri.click --object-path /com/lomiri/click \
  --method com.lomiri.click.Install "/home/phablet/projects/deckrepeat/release/deckrepeat.plm_1.0.0_all.click"
```

## License

MIT License — see [LICENSE](LICENSE).
