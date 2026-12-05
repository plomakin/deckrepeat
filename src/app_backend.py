"""PyOtherSide QML <-> Python controller for DeckRepeat."""

from __future__ import annotations

import datetime
import json
import re
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

try:
    import pyotherside  # type: ignore
except ImportError:
    pyotherside = None

from . import apkg
from .paths import get_db_path, get_exports_dir, get_media_dir, get_tmp_dir
from .scheduler import REVIEW
from .storage import Storage


def _emit(event: str, payload: Any = None) -> None:
    if pyotherside is not None:
        pyotherside.send(event, payload)


class DeckRepeatBackend:
    """Thread-safe service exposed cleanly as module functions to QML."""

    def __init__(
        self,
        db_path: str | Path | None = None,
        media_dir: str | Path | None = None,
        exports_dir: str | Path | None = None,
        tmp_dir: str | Path | None = None,
        seed: bool = True,
    ) -> None:
        self.db_path = Path(db_path) if db_path else get_db_path()
        self.media_dir = Path(media_dir) if media_dir else get_media_dir()
        self.exports_dir = Path(exports_dir) if exports_dir else get_exports_dir()
        self.tmp_dir = Path(tmp_dir) if tmp_dir else get_tmp_dir()
        self.exports_dir.mkdir(parents=True, exist_ok=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.storage = Storage(self.db_path, self.media_dir)
        self._op_lock = threading.RLock()
        if seed:
            self.storage.seed_if_empty()

    def close(self) -> None:
        self.storage.close()

    # ------------------------------------------------------------------ decks
    def list_decks(self) -> list[dict[str, Any]]:
        return self.storage.list_decks()

    def create_deck(self, name: str) -> dict[str, Any]:
        clean = (name or "").strip()
        if not clean:
            raise ValueError("Deck name cannot be empty")
        did = self.storage.ensure_deck(clean)
        cfg = self.storage.get_config()
        new_lim = int(cfg.get("default_new_per_day", 20))
        rev_lim = int(cfg.get("default_rev_per_day", 200))
        self.storage.set_deck_limits(did, new_lim, rev_lim)
        _emit("collection_changed", {"reason": "create_deck", "deck_id": did})
        return self.storage.deck_by_id(did) or {"id": did, "name": clean}

    def rename_deck(self, deck_id: int, new_name: str) -> bool:
        ok = self.storage.rename_deck(int(deck_id), new_name)
        if ok:
            _emit("collection_changed", {"reason": "rename_deck", "deck_id": int(deck_id)})
        return ok

    def delete_deck(self, deck_id: int) -> int:
        deleted_cards = self.storage.delete_deck(int(deck_id))
        _emit("collection_changed", {"reason": "delete_deck", "deck_id": int(deck_id)})
        return deleted_cards

    def set_deck_limits(self, deck_id: int, new_per_day: int, rev_per_day: int) -> None:
        self.storage.set_deck_limits(int(deck_id), int(new_per_day), int(rev_per_day))
        _emit("collection_changed", {"reason": "deck_limits", "deck_id": int(deck_id)})

    # ------------------------------------------------------------------ study
    def next_card(
        self,
        deck_id: int,
        max_width: int = 480,
        revealed_hints: list[int] | None = None,
    ) -> dict[str, Any]:
        nxt = self.storage.next_card(int(deck_id))
        if nxt.get("done"):
            return nxt
        rendered = self.storage.render_card(
            nxt["card_id"],
            max_width=int(max_width),
            revealed_hints=revealed_hints or [],
        )
        merged = dict(nxt)
        merged.update(rendered)
        return merged

    def render_card(
        self,
        card_id: int,
        max_width: int = 480,
        revealed_hints: list[int] | None = None,
    ) -> dict[str, Any]:
        return self.storage.render_card(
            int(card_id),
            max_width=int(max_width),
            revealed_hints=revealed_hints or [],
        )

    def answer_card(self, card_id: int, rating: int, time_ms: int = 0) -> dict[str, Any]:
        res = self.storage.answer_card(int(card_id), int(rating), int(time_ms))
        _emit("collection_changed", {"reason": "answer_card", "card_id": int(card_id)})
        return {"ok": True, **res}

    def undo_answer(self, before_card: dict[str, Any], revlog_id: int) -> bool:
        self.storage.undo_answer(before_card, int(revlog_id))
        _emit("collection_changed", {"reason": "undo_answer"})
        return True

    # ------------------------------------------------------------------ notes
    def list_notetypes(self) -> list[dict[str, Any]]:
        self.storage.ensure_stock_notetypes()
        return self.storage.list_notetypes()

    def get_note(self, note_id: int) -> dict[str, Any] | None:
        return self.storage.get_note(int(note_id))

    def add_note(
        self,
        notetype_id: int,
        deck_id: int,
        values: list[str],
        tags: str = "",
    ) -> dict[str, Any]:
        res = self.storage.add_note(int(notetype_id), int(deck_id), values, tags=tags)
        _emit("collection_changed", {"reason": "add_note", "note_id": res["note_id"]})
        return {"ok": True, **res}

    def update_note(
        self,
        note_id: int,
        values: list[str],
        tags: str | None = None,
        deck_id: int | None = None,
    ) -> dict[str, Any]:
        res = self.storage.update_note(int(note_id), values, tags=tags)
        if deck_id is not None and int(deck_id) > 0:
            self.storage.set_note_deck(int(note_id), int(deck_id))
        _emit("collection_changed", {"reason": "update_note", "note_id": int(note_id)})
        return {"ok": True, **res}

    def delete_note(self, note_id: int) -> bool:
        self.storage.delete_note(int(note_id))
        _emit("collection_changed", {"reason": "delete_note", "note_id": int(note_id)})
        return True

    def search_notes(
        self, query: str = "", deck_id: int = 0, limit: int = 300
    ) -> list[dict[str, Any]]:
        did = int(deck_id) if deck_id else None
        return self.storage.search_notes(query=query or "", deck_id=did, limit=int(limit))

    def set_note_suspended(self, note_id: int, suspended: bool) -> bool:
        self.storage.set_note_suspended(int(note_id), bool(suspended))
        _emit("collection_changed", {"reason": "suspend", "note_id": int(note_id)})
        return True

    def set_card_suspended(self, card_id: int, suspended: bool) -> bool:
        self.storage.set_card_suspended(int(card_id), bool(suspended))
        _emit("collection_changed", {"reason": "suspend_card", "card_id": int(card_id)})
        return True

    # ------------------------------------------------------------------ stats
    def get_stats(self, days: int = 365, now: float | None = None) -> dict[str, Any]:
        now_ts = float(time.time() if now is None else now)
        sched = self.storage.scheduler()
        clock = sched.clock
        today = clock.day(now_ts)
        num_days = max(7, min(366, int(days)))
        start_day = today - num_days + 1
        start_ts_ms = clock.day_start(start_day) * 1000

        with self.storage.lock:
            rev_rows = self.storage.conn.execute(
                "SELECT id, rating, state FROM revlog WHERE id >= ? ORDER BY id",
                (start_ts_ms,),
            ).fetchall()
            total_reviews = self.storage.conn.execute("SELECT COUNT(*) FROM revlog").fetchone()[0]
            all_rev_stats = self.storage.conn.execute(
                "SELECT COUNT(*) AS n, SUM(CASE WHEN rating > 1 THEN 1 ELSE 0 END) AS passed "
                "FROM revlog WHERE state=?",
                (REVIEW,),
            ).fetchone()
            if not all_rev_stats or not all_rev_stats["n"]:
                all_rev_stats = self.storage.conn.execute(
                    "SELECT COUNT(*) AS n, SUM(CASE WHEN rating > 1 THEN 1 ELSE 0 END) AS passed FROM revlog"
                ).fetchone()

            state_counts = {"new": 0, "learning": 0, "review": 0, "relearning": 0, "suspended": 0, "total": 0}
            for row in self.storage.conn.execute(
                "SELECT state, suspended, COUNT(*) AS n FROM cards GROUP BY state, suspended"
            ):
                n = int(row["n"])
                state_counts["total"] += n
                if row["suspended"]:
                    state_counts["suspended"] += n
                else:
                    st = int(row["state"])
                    if st == 0:
                        state_counts["new"] += n
                    elif st == 1:
                        state_counts["learning"] += n
                    elif st == 2:
                        state_counts["review"] += n
                    elif st == 3:
                        state_counts["relearning"] += n

            review_due_rows = self.storage.conn.execute(
                "SELECT due FROM cards WHERE state=? AND suspended=0", (REVIEW,)
            ).fetchall()

        day_counts: dict[int, int] = {}
        for r in rev_rows:
            d = clock.day(float(r["id"]) / 1000.0)
            day_counts[d] = day_counts.get(d, 0) + 1

        max_count = max(day_counts.values()) if day_counts else 0
        heatmap: list[dict[str, Any]] = []
        for offset in range(num_days):
            d = start_day + offset
            cnt = day_counts.get(d, 0)
            if cnt == 0:
                lvl = 0
            elif max_count <= 4:
                lvl = min(4, cnt)
            else:
                ratio = cnt / float(max_count)
                lvl = 1 if ratio <= 0.25 else (2 if ratio <= 0.5 else (3 if ratio <= 0.75 else 4))
            day_dt = datetime.date.fromtimestamp(clock.day_start(d) + 43200)
            heatmap.append({
                "day": d,
                "date": day_dt.isoformat(),
                "weekday": day_dt.weekday(),  # 0=Mon..6=Sun
                "count": cnt,
                "level": lvl,
            })

        # Current streak (counting back from today; if today has 0, check yesterday)
        streak = 0
        cursor = today if day_counts.get(today, 0) > 0 else today - 1
        while day_counts.get(cursor, 0) > 0:
            streak += 1
            cursor -= 1

        longest_streak = 0
        running = 0
        for d in sorted(day_counts):
            if day_counts[d] > 0:
                if day_counts.get(d - 1, 0) > 0:
                    running += 1
                else:
                    running = 1
                if running > longest_streak:
                    longest_streak = running

        ret_total = int(all_rev_stats["n"] or 0) if all_rev_stats else 0
        ret_passed = int(all_rev_stats["passed"] or 0) if all_rev_stats else 0
        retention_pct = round(100.0 * ret_passed / ret_total, 1) if ret_total > 0 else 0.0

        # 14-day upcoming review forecast
        forecast_counts = [0] * 14
        for row in review_due_rows:
            due_day = clock.day(float(row["due"]))
            diff = due_day - today
            if diff <= 0:
                forecast_counts[0] += 1
            elif diff < 14:
                forecast_counts[diff] += 1

        forecast = []
        for i in range(14):
            dt = datetime.date.fromtimestamp(clock.day_start(today + i) + 43200)
            label = "Today" if i == 0 else (f"+{i}d" if i <= 3 else dt.strftime("%m/%d"))
            forecast.append({"day_offset": i, "label": label, "count": forecast_counts[i]})

        return {
            "total_reviews": int(total_reviews),
            "reviews_today": day_counts.get(today, 0),
            "streak": streak,
            "longest_streak": longest_streak,
            "retention_pct": retention_pct,
            "states": state_counts,
            "heatmap": heatmap,
            "max_daily": max_count,
            "forecast": forecast,
        }

    # --------------------------------------------------------------- settings
    def get_settings(self) -> dict[str, Any]:
        cfg = self.storage.get_config()
        decks = self.storage.list_decks()
        default_new = int(cfg.get("default_new_per_day", decks[0]["new_per_day"] if decks else 20))
        default_rev = int(cfg.get("default_rev_per_day", decks[0]["rev_per_day"] if decks else 200))
        return {
            "scheduler": "sm2" if cfg.get("scheduler") == "sm2" else "fsrs",
            "desired_retention": float(cfg.get("desired_retention", 0.9)),
            "maximum_interval": int(cfg.get("maximum_interval", 36500)),
            "default_new_per_day": default_new,
            "default_rev_per_day": default_rev,
            "learn_steps": cfg.get("learn_steps", [1.0, 10.0]),
            "relearn_steps": cfg.get("relearn_steps", [10.0]),
        }

    def save_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        if "scheduler" in payload:
            kind = "sm2" if str(payload["scheduler"]).lower() == "sm2" else "fsrs"
            self.storage.set_config("scheduler", kind)
        if "desired_retention" in payload:
            ret = max(0.70, min(0.99, float(payload["desired_retention"])))
            self.storage.set_config("desired_retention", round(ret, 2))
        if "maximum_interval" in payload:
            self.storage.set_config("maximum_interval", max(30, int(payload["maximum_interval"])))
        if "default_new_per_day" in payload:
            new_lim = max(0, int(payload["default_new_per_day"]))
            self.storage.set_config("default_new_per_day", new_lim)
            if payload.get("apply_limits_to_all", True):
                with self.storage.lock:
                    self.storage.conn.execute("UPDATE decks SET new_per_day=?", (new_lim,))
                    self.storage.conn.commit()
        if "default_rev_per_day" in payload:
            rev_lim = max(0, int(payload["default_rev_per_day"]))
            self.storage.set_config("default_rev_per_day", rev_lim)
            if payload.get("apply_limits_to_all", True):
                with self.storage.lock:
                    self.storage.conn.execute("UPDATE decks SET rev_per_day=?", (rev_lim,))
                    self.storage.conn.commit()
        _emit("collection_changed", {"reason": "settings"})
        return self.get_settings()

    # --------------------------------------------------------- import/export
    def import_file(self, path_or_uri: str) -> dict[str, Any]:
        with self._op_lock:
            path = apkg.resolve_local_path(path_or_uri)
            if not path.is_file():
                return {"ok": False, "error": f"File not found: {path.name or path}"}
            try:
                if path.suffix.lower() == ".json":
                    res = apkg.import_json(self.storage, path)
                elif zipfile.is_zipfile(path) or path.suffix.lower() in (".apkg", ".colpkg"):
                    res = apkg.import_apkg(self.storage, path, tmp_dir=self.tmp_dir)
                else:
                    # Sniff JSON vs APKG
                    head = path.read_bytes()[:32].lstrip()
                    if head.startswith(b"{"):
                        res = apkg.import_json(self.storage, path)
                    else:
                        res = apkg.import_apkg(self.storage, path, tmp_dir=self.tmp_dir)
                _emit("collection_changed", {"reason": "import"})
                return res
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

    def import_file_async(self, path_or_uri: str) -> None:
        def _worker():
            _emit("import_progress", {"message": "Importing deck package..."})
            res = self.import_file(path_or_uri)
            if res.get("ok"):
                msg = (
                    f"Imported {res.get('notes_imported', 0)} note(s), "
                    f"{res.get('cards_imported', 0)} card(s)"
                )
                if res.get("media_imported"):
                    msg += f", {res['media_imported']} media"
                res = dict(res, message=msg)
            else:
                res = dict(res, message=res.get("error") or "Import failed")
            _emit("import_finished", res)

        t = threading.Thread(target=_worker, daemon=True)
        t.start()

    def export_apkg(self, deck_id: int | None = None) -> dict[str, Any]:
        with self._op_lock:
            slug = "deckrepeat-collection"
            if deck_id:
                d = self.storage.deck_by_id(int(deck_id))
                if d:
                    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", d["name"]).strip("-") or "deck"
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            out_path = self.exports_dir / f"{slug}-{stamp}.apkg"
            res = apkg.export_apkg(
                self.storage,
                out_path,
                deck_id=int(deck_id) if deck_id else None,
            )
            res["uri"] = "file://" + str(out_path)
            return res

    def export_json(self) -> dict[str, Any]:
        with self._op_lock:
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            out_path = self.exports_dir / f"deckrepeat-backup-{stamp}.json"
            res = apkg.export_json(self.storage, out_path)
            res["uri"] = "file://" + str(out_path)
            return res


# ---------------------------------------------------- module-level PyOtherSide API

_backend_lock = threading.Lock()
_backend: DeckRepeatBackend | None = None


def get_backend() -> DeckRepeatBackend:
    global _backend
    with _backend_lock:
        if _backend is None:
            _backend = DeckRepeatBackend()
        return _backend


def reset_backend() -> None:
    global _backend
    with _backend_lock:
        if _backend is not None:
            _backend.close()
            _backend = None


def init_app() -> dict[str, Any]:
    b = get_backend()
    return {"ok": True, "decks": b.list_decks(), "settings": b.get_settings()}


def list_decks() -> list[dict[str, Any]]:
    return get_backend().list_decks()


def create_deck(name: str) -> dict[str, Any]:
    return get_backend().create_deck(name)


def rename_deck(deck_id: int, new_name: str) -> bool:
    return get_backend().rename_deck(deck_id, new_name)


def delete_deck(deck_id: int) -> int:
    return get_backend().delete_deck(deck_id)


def set_deck_limits(deck_id: int, new_per_day: int, rev_per_day: int) -> None:
    get_backend().set_deck_limits(deck_id, new_per_day, rev_per_day)


def next_card(deck_id: int, max_width: int = 480, revealed_hints: list[int] | None = None) -> dict[str, Any]:
    return get_backend().next_card(deck_id, max_width=max_width, revealed_hints=revealed_hints)


def render_card(card_id: int, max_width: int = 480, revealed_hints: list[int] | None = None) -> dict[str, Any]:
    return get_backend().render_card(card_id, max_width=max_width, revealed_hints=revealed_hints)


def answer_card(card_id: int, rating: int, time_ms: int = 0) -> dict[str, Any]:
    return get_backend().answer_card(card_id, rating, time_ms=time_ms)


def undo_answer(before_card: dict[str, Any], revlog_id: int) -> bool:
    return get_backend().undo_answer(before_card, revlog_id)


def list_notetypes() -> list[dict[str, Any]]:
    return get_backend().list_notetypes()


def get_note(note_id: int) -> dict[str, Any] | None:
    return get_backend().get_note(note_id)


def add_note(notetype_id: int, deck_id: int, values: list[str], tags: str = "") -> dict[str, Any]:
    return get_backend().add_note(notetype_id, deck_id, values, tags=tags)


def update_note(note_id: int, values: list[str], tags: str | None = None, deck_id: int | None = None) -> dict[str, Any]:
    return get_backend().update_note(note_id, values, tags=tags, deck_id=deck_id)


def delete_note(note_id: int) -> bool:
    return get_backend().delete_note(note_id)


def search_notes(query: str = "", deck_id: int = 0, limit: int = 300) -> list[dict[str, Any]]:
    return get_backend().search_notes(query=query, deck_id=deck_id, limit=limit)


def set_note_suspended(note_id: int, suspended: bool) -> bool:
    return get_backend().set_note_suspended(note_id, suspended)


def set_card_suspended(card_id: int, suspended: bool) -> bool:
    return get_backend().set_card_suspended(card_id, suspended)


def get_stats(days: int = 365) -> dict[str, Any]:
    return get_backend().get_stats(days=days)


def get_settings() -> dict[str, Any]:
    return get_backend().get_settings()


def save_settings(payload: dict[str, Any]) -> dict[str, Any]:
    return get_backend().save_settings(payload)


def import_file(path_or_uri: str) -> dict[str, Any]:
    return get_backend().import_file(path_or_uri)


def import_file_async(path_or_uri: str) -> None:
    get_backend().import_file_async(path_or_uri)


def export_apkg(deck_id: int | None = None) -> dict[str, Any]:
    return get_backend().export_apkg(deck_id=deck_id)


def export_json() -> dict[str, Any]:
    return get_backend().export_json()
