"""SQLite storage for DeckRepeat: decks, note types, notes, cards, review log."""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sqlite3
import string
import threading
import time
from pathlib import Path

from . import render
from .scheduler import (DEFAULT_CONFIG, LEARNING, NEW, RELEARNING, REVIEW, Scheduler,
                        format_interval)

SCHEMA = """
CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS decks(
    id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL,
    new_per_day INTEGER NOT NULL DEFAULT 20, rev_per_day INTEGER NOT NULL DEFAULT 200,
    description TEXT NOT NULL DEFAULT '', created INTEGER, mod INTEGER);
CREATE TABLE IF NOT EXISTS notetypes(
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind INTEGER NOT NULL DEFAULT 0,
    fields TEXT NOT NULL, templates TEXT NOT NULL, css TEXT NOT NULL DEFAULT '',
    sort_idx INTEGER NOT NULL DEFAULT 0, mod INTEGER);
CREATE TABLE IF NOT EXISTS notes(
    id INTEGER PRIMARY KEY, guid TEXT UNIQUE NOT NULL, notetype_id INTEGER NOT NULL,
    fields TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '', sort_field TEXT NOT NULL DEFAULT '',
    mod INTEGER);
CREATE TABLE IF NOT EXISTS cards(
    id INTEGER PRIMARY KEY, note_id INTEGER NOT NULL, deck_id INTEGER NOT NULL,
    ord INTEGER NOT NULL DEFAULT 0, state INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL DEFAULT 0,
    ivl INTEGER NOT NULL DEFAULT 0, ease INTEGER NOT NULL DEFAULT 0, reps INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0, step INTEGER NOT NULL DEFAULT 0,
    stability REAL NOT NULL DEFAULT 0, difficulty REAL NOT NULL DEFAULT 0,
    last_review INTEGER NOT NULL DEFAULT 0, suspended INTEGER NOT NULL DEFAULT 0,
    position INTEGER NOT NULL DEFAULT 0, mod INTEGER, UNIQUE(note_id, ord));
CREATE TABLE IF NOT EXISTS revlog(
    id INTEGER PRIMARY KEY, card_id INTEGER NOT NULL, rating INTEGER NOT NULL,
    state INTEGER NOT NULL, ivl INTEGER NOT NULL DEFAULT 0, last_ivl INTEGER NOT NULL DEFAULT 0,
    ease INTEGER NOT NULL DEFAULT 0, time_ms INTEGER NOT NULL DEFAULT 0,
    stability REAL NOT NULL DEFAULT 0, difficulty REAL NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_cards_deck ON cards(deck_id);
CREATE INDEX IF NOT EXISTS ix_cards_note ON cards(note_id);
CREATE INDEX IF NOT EXISTS ix_cards_sched ON cards(state, due);
CREATE INDEX IF NOT EXISTS ix_revlog_card ON revlog(card_id);
"""

CARD_COLS = ("id", "note_id", "deck_id", "ord", "state", "due", "ivl", "ease", "reps", "lapses",
             "step", "stability", "difficulty", "last_review", "suspended", "position")

BASIC_CSS = ".card { font-family: arial; font-size: 20px; text-align: center; }"

STOCK_NOTETYPES = {
    "Basic": {
        "kind": 0, "fields": ["Front", "Back"],
        "templates": [{"name": "Card 1", "qfmt": "{{Front}}",
                       "afmt": "{{FrontSide}}\n\n<hr id=answer>\n\n{{Back}}"}],
    },
    "Basic (and reversed card)": {
        "kind": 0, "fields": ["Front", "Back"],
        "templates": [
            {"name": "Card 1", "qfmt": "{{Front}}", "afmt": "{{FrontSide}}\n\n<hr id=answer>\n\n{{Back}}"},
            {"name": "Card 2", "qfmt": "{{Back}}", "afmt": "{{FrontSide}}\n\n<hr id=answer>\n\n{{Front}}"},
        ],
    },
    "Cloze": {
        "kind": 1, "fields": ["Text", "Back Extra"],
        "templates": [{"name": "Cloze", "qfmt": "{{cloze:Text}}",
                       "afmt": "{{cloze:Text}}<br>\n{{Back Extra}}"}],
    },
}

SAMPLE_DECK = "Sample: World Capitals"
SAMPLE_NOTES = [
    ("Basic (and reversed card)", ["France", "Paris"], "geography europe"),
    ("Basic (and reversed card)", ["Japan", "Tokyo"], "geography asia"),
    ("Basic (and reversed card)", ["Kenya", "Nairobi"], "geography africa"),
    ("Basic (and reversed card)", ["Canada", "Ottawa"], "geography americas"),
    ("Basic", ["What is the capital of <b>Australia</b>?", "Canberra"], "geography oceania"),
    ("Basic", ["What is the capital of <b>Brazil</b>?", "Bras&iacute;lia"], "geography americas"),
    ("Cloze", ["The capital of {{c1::Italy}} is {{c2::Rome::city}}.",
               "Rome has been a capital city for over two millennia."], "geography cloze"),
]

GUID_CHARS = string.ascii_letters + string.digits + "!#$%&()*+,-./:;<=>?@[]^_`{|}~"


def new_guid() -> str:
    rnd = random.SystemRandom()
    return "".join(rnd.choice(GUID_CHARS) for _ in range(10))


def sort_field_text(value: str) -> str:
    return render.strip_html(value)[:200]


class Storage:
    def __init__(self, db_path, media_dir):
        self.db_path = str(db_path)
        self.media_dir = Path(media_dir)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=OFF")
        self.conn.executescript(SCHEMA)
        self.conn.commit()
        self._last_id = 0

    def close(self):
        with self.lock:
            self.conn.close()

    # ---------------------------------------------------------------- config
    def get_config(self) -> dict:
        cfg = dict(DEFAULT_CONFIG)
        with self.lock:
            for row in self.conn.execute("SELECT key, value FROM config"):
                try:
                    cfg[row["key"]] = json.loads(row["value"])
                except (ValueError, TypeError):
                    pass
        return cfg

    def set_config(self, key: str, value) -> None:
        with self.lock:
            self.conn.execute("INSERT OR REPLACE INTO config(key, value) VALUES (?, ?)",
                              (key, json.dumps(value)))
            self.conn.commit()

    def scheduler(self, overrides: dict | None = None) -> Scheduler:
        cfg = self.get_config()
        if overrides:
            cfg.update(overrides)
        return Scheduler(cfg)

    # ------------------------------------------------------------------- ids
    def new_id(self) -> int:
        with self.lock:
            cand = int(time.time() * 1000)
            if cand <= self._last_id:
                cand = self._last_id + 1
            self._last_id = cand
            return cand

    def _unique_id(self, table: str) -> int:
        while True:
            cand = self.new_id()
            if not self.conn.execute("SELECT 1 FROM %s WHERE id=?" % table, (cand,)).fetchone():
                return cand

    # ----------------------------------------------------------------- decks
    def ensure_deck(self, name: str) -> int:
        name = self.normalize_deck_name(name)
        with self.lock:
            row = self.conn.execute("SELECT id FROM decks WHERE name=?", (name,)).fetchone()
            if row:
                return row["id"]
            parts = name.split("::")
            if len(parts) > 1:
                self.ensure_deck("::".join(parts[:-1]))
            did = self._unique_id("decks")
            now = int(time.time())
            self.conn.execute("INSERT INTO decks(id, name, created, mod) VALUES (?, ?, ?, ?)",
                              (did, name, now, now))
            self.conn.commit()
            return did

    @staticmethod
    def normalize_deck_name(name: str) -> str:
        name = (name or "").replace("\x1f", "::")
        parts = [p.strip() for p in name.split("::")]
        parts = [p for p in parts if p]
        return "::".join(parts) or "Default"

    def deck_by_id(self, did: int):
        row = self.conn.execute("SELECT * FROM decks WHERE id=?", (did,)).fetchone()
        return dict(row) if row else None

    def deck_and_children_ids(self, did: int) -> list[int]:
        deck = self.deck_by_id(did)
        if not deck:
            return []
        rows = self.conn.execute("SELECT id FROM decks WHERE name=? OR name LIKE ?",
                                 (deck["name"], deck["name"].replace("%", "\\%") + "::%"))
        return [r["id"] for r in rows]

    def rename_deck(self, did: int, new_name: str) -> bool:
        new_name = self.normalize_deck_name(new_name)
        with self.lock:
            deck = self.deck_by_id(did)
            if not deck:
                return False
            if new_name == deck["name"]:
                return True
            if new_name.startswith(deck["name"] + "::"):
                raise ValueError("Cannot move a deck inside itself")
            if self.conn.execute("SELECT 1 FROM decks WHERE name=?", (new_name,)).fetchone():
                raise ValueError("A deck with that name already exists")
            old = deck["name"]
            rows = self.conn.execute("SELECT id, name FROM decks WHERE name=? OR name LIKE ?",
                                     (old, old + "::%")).fetchall()
            for r in rows:
                nn = new_name + r["name"][len(old):]
                self.conn.execute("UPDATE decks SET name=?, mod=? WHERE id=?", (nn, int(time.time()), r["id"]))
            self.conn.commit()
            parts = new_name.split("::")
            if len(parts) > 1:
                self.ensure_deck("::".join(parts[:-1]))
            return True

    def delete_deck(self, did: int) -> int:
        with self.lock:
            ids = self.deck_and_children_ids(did)
            if not ids:
                return 0
            q = ",".join("?" * len(ids))
            note_ids = [r[0] for r in self.conn.execute(
                "SELECT DISTINCT note_id FROM cards WHERE deck_id IN (%s)" % q, ids)]
            card_ids = [r[0] for r in self.conn.execute("SELECT id FROM cards WHERE deck_id IN (%s)" % q, ids)]
            self.conn.execute("DELETE FROM cards WHERE deck_id IN (%s)" % q, ids)
            for cid in card_ids:
                self.conn.execute("DELETE FROM revlog WHERE card_id=?", (cid,))
            for nid in note_ids:
                if not self.conn.execute("SELECT 1 FROM cards WHERE note_id=?", (nid,)).fetchone():
                    self.conn.execute("DELETE FROM notes WHERE id=?", (nid,))
            self.conn.execute("DELETE FROM decks WHERE id IN (%s)" % q, ids)
            self.conn.commit()
            return len(card_ids)

    def set_deck_limits(self, did: int, new_per_day: int, rev_per_day: int) -> None:
        with self.lock:
            self.conn.execute("UPDATE decks SET new_per_day=?, rev_per_day=?, mod=? WHERE id=?",
                              (max(0, int(new_per_day)), max(0, int(rev_per_day)), int(time.time()), did))
            self.conn.commit()

    def list_decks(self, now: float | None = None) -> list[dict]:
        now = time.time() if now is None else now
        with self.lock:
            decks = [dict(r) for r in self.conn.execute("SELECT * FROM decks ORDER BY name COLLATE NOCASE")]
            out = []
            for d in decks:
                counts = self.deck_counts(d["id"], now)
                total = self.conn.execute(
                    "SELECT COUNT(*) FROM cards c JOIN decks k ON k.id=c.deck_id WHERE k.name=? OR k.name LIKE ?",
                    (d["name"], d["name"] + "::%")).fetchone()[0]
                parts = d["name"].split("::")
                out.append({
                    "id": d["id"], "name": d["name"], "short_name": parts[-1], "depth": len(parts) - 1,
                    "new_per_day": d["new_per_day"], "rev_per_day": d["rev_per_day"],
                    "new": counts["new"], "learn": counts["learn"], "review": counts["review"],
                    "total": total,
                })
            return out

    # ------------------------------------------------------------- notetypes
    def ensure_stock_notetypes(self) -> dict:
        out = {}
        with self.lock:
            for name, spec in STOCK_NOTETYPES.items():
                row = self.conn.execute("SELECT id FROM notetypes WHERE name=?", (name,)).fetchone()
                if row:
                    out[name] = row["id"]
                else:
                    out[name] = self.add_notetype(name, spec["kind"], spec["fields"], spec["templates"], BASIC_CSS)
        return out

    def add_notetype(self, name, kind, fields, templates, css="", sort_idx=0) -> int:
        with self.lock:
            ntid = self._unique_id("notetypes")
            self.conn.execute(
                "INSERT INTO notetypes(id, name, kind, fields, templates, css, sort_idx, mod) VALUES (?,?,?,?,?,?,?,?)",
                (ntid, name, int(kind), json.dumps(list(fields)), json.dumps(list(templates)), css or "",
                 int(sort_idx), int(time.time())))
            self.conn.commit()
            return ntid

    def find_matching_notetype(self, name, kind, fields, templates):
        rows = self.conn.execute("SELECT * FROM notetypes WHERE name=? AND kind=?", (name, int(kind)))
        for r in rows:
            if json.loads(r["fields"]) == list(fields):
                tmpls = json.loads(r["templates"])
                if [(t["qfmt"], t["afmt"]) for t in tmpls] == [(t["qfmt"], t["afmt"]) for t in templates]:
                    return r["id"]
        return None

    def get_notetype(self, ntid: int):
        r = self.conn.execute("SELECT * FROM notetypes WHERE id=?", (ntid,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["fields"] = json.loads(d["fields"])
        d["templates"] = json.loads(d["templates"])
        return d

    def list_notetypes(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute("SELECT id FROM notetypes ORDER BY name COLLATE NOCASE").fetchall()
            out = []
            for r in rows:
                nt = self.get_notetype(r["id"])
                n = self.conn.execute("SELECT COUNT(*) FROM notes WHERE notetype_id=?", (r["id"],)).fetchone()[0]
                out.append({"id": nt["id"], "name": nt["name"], "kind": nt["kind"], "fields": nt["fields"],
                            "template_count": len(nt["templates"]), "note_count": n})
            return out

    # ----------------------------------------------------------------- notes
    def _fields_dict(self, nt, values):
        names = nt["fields"]
        vals = list(values) + [""] * max(0, len(names) - len(values))
        return {n: vals[i] for i, n in enumerate(names)}

    def card_ordinals(self, nt, values) -> list[int]:
        fd = self._fields_dict(nt, values)
        if nt["kind"] == 1:
            qfmt = nt["templates"][0]["qfmt"] if nt["templates"] else "{{cloze:Text}}"
            ords = render.cloze_ordinals_for_note(qfmt, fd)
            nums = set()
            for v in fd.values():
                nums |= render.cloze_numbers(v)
            return ords if nums else []
        return [i for i, t in enumerate(nt["templates"]) if render.template_generates_card(t["qfmt"], fd, i)]

    def _next_position(self) -> int:
        r = self.conn.execute("SELECT MAX(position) FROM cards").fetchone()[0]
        return int(r or 0) + 1

    def add_note(self, notetype_id: int, deck_id: int, values: list, tags: str = "", guid: str | None = None,
                 note_id: int | None = None, mod: int | None = None) -> dict:
        with self.lock:
            nt = self.get_notetype(notetype_id)
            if not nt:
                raise ValueError("Unknown note type")
            values = [str(v if v is not None else "") for v in values]
            values = values + [""] * max(0, len(nt["fields"]) - len(values))
            values = values[:len(nt["fields"])]
            ords = self.card_ordinals(nt, values)
            if not ords:
                raise ValueError("This note would produce no cards (front is empty or no cloze found)")
            nid = note_id if note_id and not self.conn.execute(
                "SELECT 1 FROM notes WHERE id=?", (note_id,)).fetchone() else self._unique_id("notes")
            guid = guid or new_guid()
            sidx = min(int(nt.get("sort_idx") or 0), len(values) - 1)
            self.conn.execute(
                "INSERT INTO notes(id, guid, notetype_id, fields, tags, sort_field, mod) VALUES (?,?,?,?,?,?,?)",
                (nid, guid, notetype_id, json.dumps(values), normalize_tags(tags),
                 sort_field_text(values[sidx] if values else ""), mod or int(time.time())))
            pos = self._next_position()
            card_ids = []
            for o in ords:
                cid = self._unique_id("cards")
                self.conn.execute(
                    "INSERT INTO cards(id, note_id, deck_id, ord, position, mod) VALUES (?,?,?,?,?,?)",
                    (cid, nid, deck_id, o, pos, int(time.time())))
                card_ids.append(cid)
            self.conn.commit()
            return {"note_id": nid, "card_ids": card_ids}

    def get_note(self, nid: int):
        with self.lock:
            r = self.conn.execute("SELECT * FROM notes WHERE id=?", (nid,)).fetchone()
            if not r:
                return None
            note = dict(r)
            note["fields"] = json.loads(note["fields"])
            nt = self.get_notetype(note["notetype_id"])
            note["notetype"] = nt
            cards = []
            for c in self.conn.execute(
                    "SELECT c.*, d.name AS deck_name FROM cards c LEFT JOIN decks d ON d.id=c.deck_id "
                    "WHERE note_id=? ORDER BY ord", (nid,)):
                cd = dict(c)
                if nt and nt["kind"] == 1:
                    cd["template_name"] = "Cloze %d" % (cd["ord"] + 1)
                elif nt and cd["ord"] < len(nt["templates"]):
                    cd["template_name"] = nt["templates"][cd["ord"]]["name"]
                else:
                    cd["template_name"] = "Card %d" % (cd["ord"] + 1)
                cards.append(cd)
            note["cards"] = cards
            return note

    def update_note(self, nid: int, values: list, tags: str | None = None) -> dict:
        with self.lock:
            note = self.get_note(nid)
            if not note:
                raise ValueError("Note not found")
            nt = note["notetype"]
            values = [str(v if v is not None else "") for v in values]
            values = (values + [""] * len(nt["fields"]))[:len(nt["fields"])]
            sidx = min(int(nt.get("sort_idx") or 0), len(values) - 1)
            self.conn.execute("UPDATE notes SET fields=?, tags=?, sort_field=?, mod=? WHERE id=?",
                              (json.dumps(values), normalize_tags(tags if tags is not None else note["tags"]),
                               sort_field_text(values[sidx]), int(time.time()), nid))
            existing = {c["ord"] for c in note["cards"]}
            deck_id = note["cards"][0]["deck_id"] if note["cards"] else self.ensure_deck("Default")
            added = 0
            pos = self._next_position()
            for o in self.card_ordinals(nt, values):
                if o not in existing:
                    self.conn.execute(
                        "INSERT INTO cards(id, note_id, deck_id, ord, position, mod) VALUES (?,?,?,?,?,?)",
                        (self._unique_id("cards"), nid, deck_id, o, pos, int(time.time())))
                    added += 1
            self.conn.commit()
            return {"note_id": nid, "added_cards": added}

    def delete_note(self, nid: int) -> None:
        with self.lock:
            for (cid,) in self.conn.execute("SELECT id FROM cards WHERE note_id=?", (nid,)).fetchall():
                self.conn.execute("DELETE FROM revlog WHERE card_id=?", (cid,))
            self.conn.execute("DELETE FROM cards WHERE note_id=?", (nid,))
            self.conn.execute("DELETE FROM notes WHERE id=?", (nid,))
            self.conn.commit()

    def set_note_deck(self, nid: int, did: int) -> None:
        with self.lock:
            self.conn.execute("UPDATE cards SET deck_id=? WHERE note_id=?", (did, nid))
            self.conn.commit()

    def set_note_suspended(self, nid: int, suspended: bool) -> None:
        with self.lock:
            self.conn.execute("UPDATE cards SET suspended=? WHERE note_id=?", (1 if suspended else 0, nid))
            self.conn.commit()

    def set_card_suspended(self, cid: int, suspended: bool) -> None:
        with self.lock:
            self.conn.execute("UPDATE cards SET suspended=? WHERE id=?", (1 if suspended else 0, cid))
            self.conn.commit()

    def search_notes(self, query: str = "", deck_id: int | None = None, limit: int = 300) -> list[dict]:
        where, args = [], []
        for term in _split_query(query):
            neg = term.startswith("-") and len(term) > 1
            if neg:
                term = term[1:]
            low = term.lower()
            if low.startswith("tag:"):
                clause = "(' ' || n.tags || ' ') LIKE ?"
                args.append("% " + term[4:].replace("*", "%") + " %")
            elif low.startswith("deck:"):
                clause = "EXISTS(SELECT 1 FROM cards c2 JOIN decks d2 ON d2.id=c2.deck_id WHERE c2.note_id=n.id AND (d2.name LIKE ? OR d2.name LIKE ?))"
                nm = term[5:].replace("*", "%")
                args += [nm, nm + "::%"]
            elif low in ("is:suspended", "is:new", "is:review", "is:learn", "is:due"):
                cond = {"is:suspended": "c3.suspended=1", "is:new": "c3.state=0",
                        "is:review": "c3.state=2", "is:learn": "c3.state IN (1,3)",
                        "is:due": "c3.state IN (1,2,3) AND c3.due<=%d AND c3.suspended=0" % int(time.time())}[low]
                clause = "EXISTS(SELECT 1 FROM cards c3 WHERE c3.note_id=n.id AND %s)" % cond
            else:
                clause = "(n.fields LIKE ? OR n.sort_field LIKE ? OR n.tags LIKE ?)"
                like = "%" + term.replace("*", "%") + "%"
                args += [like, like, like]
            where.append(("NOT " if neg else "") + clause)
        if deck_id:
            ids = self.deck_and_children_ids(int(deck_id))
            if ids:
                where.append("EXISTS(SELECT 1 FROM cards c4 WHERE c4.note_id=n.id AND c4.deck_id IN (%s))"
                             % ",".join(str(int(i)) for i in ids))
        sql = ("SELECT n.id, n.sort_field, n.tags, n.fields, t.name AS nt_name, "
               "(SELECT COUNT(*) FROM cards c WHERE c.note_id=n.id) AS ncards, "
               "(SELECT COUNT(*) FROM cards c WHERE c.note_id=n.id AND c.suspended=1) AS nsusp, "
               "(SELECT d.name FROM cards c JOIN decks d ON d.id=c.deck_id WHERE c.note_id=n.id LIMIT 1) AS deck_name "
               "FROM notes n LEFT JOIN notetypes t ON t.id=n.notetype_id")
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY n.mod DESC, n.id DESC LIMIT %d" % int(limit)
        out = []
        with self.lock:
            for r in self.conn.execute(sql, args):
                fields = json.loads(r["fields"])
                second = render.strip_html(fields[1])[:120] if len(fields) > 1 else ""
                out.append({"note_id": r["id"], "sort_field": r["sort_field"] or "(empty)",
                            "second_field": second, "tags": r["tags"], "notetype": r["nt_name"] or "?",
                            "cards": r["ncards"], "suspended": r["nsusp"] > 0 and r["nsusp"] == r["ncards"],
                            "deck": r["deck_name"] or ""})
        return out

    # ----------------------------------------------------------------- cards
    def get_card(self, cid: int):
        r = self.conn.execute("SELECT * FROM cards WHERE id=?", (cid,)).fetchone()
        return dict(r) if r else None

    def save_card(self, card: dict) -> None:
        with self.lock:
            self.conn.execute(
                "UPDATE cards SET state=?, due=?, ivl=?, ease=?, reps=?, lapses=?, step=?, stability=?, "
                "difficulty=?, last_review=?, suspended=?, mod=? WHERE id=?",
                (int(card["state"]), int(card["due"]), int(card["ivl"]), int(card.get("ease") or 0),
                 int(card["reps"]), int(card.get("lapses") or 0), int(card.get("step") or 0),
                 float(card.get("stability") or 0), float(card.get("difficulty") or 0),
                 int(card.get("last_review") or 0), int(card.get("suspended") or 0), int(time.time()),
                 card["id"]))

    def render_card(self, cid: int, max_width: int = 0, revealed_hints=None) -> dict:
        card = self.get_card(cid)
        if not card:
            return {}
        note = self.get_note(card["note_id"])
        nt = note["notetype"]
        fd = self._fields_dict(nt, note["fields"])
        is_cloze = nt["kind"] == 1
        tmpl = nt["templates"][0] if is_cloze else (
            nt["templates"][card["ord"]] if card["ord"] < len(nt["templates"]) else nt["templates"][0])
        deck = self.deck_by_id(card["deck_id"]) or {"name": ""}
        extra = {"Tags": note["tags"], "Type": nt["name"], "Deck": deck["name"],
                 "Subdeck": deck["name"].split("::")[-1], "Card": tmpl["name"], "CardFlag": ""}
        q, a = render.render_card(tmpl["qfmt"], tmpl["afmt"], fd, card["ord"], is_cloze, extra, revealed_hints)
        qh, qs = render.sanitize_html(q, self.media_dir, max_width)
        ah, as_ = render.sanitize_html(a, self.media_dir, max_width)
        # Anki convention: answer side often begins with FrontSide; collapse '<hr id=answer>' to a plain <hr>
        return {"card_id": cid, "note_id": note["id"], "question": qh, "answer": ah,
                "question_sounds": qs, "answer_sounds": as_, "deck": deck["name"],
                "notetype": nt["name"], "tags": note["tags"], "state": card["state"]}

    # --------------------------------------------------------------- queue
    def _today_bounds(self, sched: Scheduler, now: float):
        today = sched.clock.day(now)
        return today, sched.clock.day_start(today), sched.clock.day_start(today + 1)

    def _done_today(self, ids, start_ts):
        q = ",".join("?" * len(ids))
        rows = self.conn.execute(
            "SELECT r.state AS st, COUNT(*) AS n FROM revlog r JOIN cards c ON c.id=r.card_id "
            "WHERE r.id>=? AND c.deck_id IN (%s) GROUP BY r.state" % q, [start_ts * 1000] + ids).fetchall()
        res = {"new": 0, "review": 0}
        for r in rows:
            if r["st"] == NEW:
                res["new"] += r["n"]
            elif r["st"] == REVIEW:
                res["review"] += r["n"]
        return res

    def deck_counts(self, did: int, now: float | None = None, sched: Scheduler | None = None) -> dict:
        now = time.time() if now is None else now
        sched = sched or self.scheduler()
        ids = self.deck_and_children_ids(did)
        deck = self.deck_by_id(did)
        if not ids or not deck:
            return {"new": 0, "learn": 0, "review": 0}
        _today, start, end = self._today_bounds(sched, now)
        q = ",".join("?" * len(ids))
        done = self._done_today(ids, start)
        new_avail = self.conn.execute(
            "SELECT COUNT(*) FROM cards WHERE state=0 AND suspended=0 AND deck_id IN (%s)" % q, ids).fetchone()[0]
        rev_avail = self.conn.execute(
            "SELECT COUNT(*) FROM cards WHERE state=2 AND suspended=0 AND due<? AND deck_id IN (%s)" % q,
            [end] + ids).fetchone()[0]
        learn = self.conn.execute(
            "SELECT COUNT(*) FROM cards WHERE state IN (1,3) AND suspended=0 AND due<? AND deck_id IN (%s)" % q,
            [end] + ids).fetchone()[0]
        new_left = max(0, int(deck["new_per_day"]) - done["new"])
        rev_left = max(0, int(deck["rev_per_day"]) - done["review"])
        return {"new": min(new_avail, new_left), "learn": learn, "review": min(rev_avail, rev_left)}

    def next_card(self, did: int, now: float | None = None, learn_ahead: int = 1200) -> dict:
        now = time.time() if now is None else now
        with self.lock:
            sched = self.scheduler()
            ids = self.deck_and_children_ids(did)
            if not ids:
                return {"done": True, "counts": {"new": 0, "learn": 0, "review": 0}}
            q = ",".join("?" * len(ids))
            counts = self.deck_counts(did, now, sched)
            _today, start, end = self._today_bounds(sched, now)
            row = self.conn.execute(
                "SELECT id FROM cards WHERE state IN (1,3) AND suspended=0 AND due<=? AND deck_id IN (%s) "
                "ORDER BY due, id LIMIT 1" % q, [int(now)] + ids).fetchone()
            if not row and counts["review"] > 0:
                row = self.conn.execute(
                    "SELECT id FROM cards WHERE state=2 AND suspended=0 AND due<? AND deck_id IN (%s) "
                    "ORDER BY due, id LIMIT 1" % q, [end] + ids).fetchone()
            if not row and counts["new"] > 0:
                row = self.conn.execute(
                    "SELECT id FROM cards WHERE state=0 AND suspended=0 AND deck_id IN (%s) "
                    "ORDER BY position, ord, id LIMIT 1" % q, ids).fetchone()
            if not row:
                row = self.conn.execute(
                    "SELECT id FROM cards WHERE state IN (1,3) AND suspended=0 AND due<=? AND deck_id IN (%s) "
                    "ORDER BY due, id LIMIT 1" % q, [int(now + learn_ahead)] + ids).fetchone()
            if not row:
                nxt = self.conn.execute(
                    "SELECT MIN(due) FROM cards WHERE state IN (1,3) AND suspended=0 AND due<? AND deck_id IN (%s)"
                    % q, [end] + ids).fetchone()[0]
                res = {"done": True, "counts": counts}
                if nxt:
                    res["next_learning_in"] = format_interval(nxt - now)
                return res
            card = self.get_card(row["id"])
            previews = sched.preview(card, now)
            return {"done": False, "card_id": card["id"], "state": card["state"], "counts": counts,
                    "previews": {str(k): v["label"] for k, v in previews.items()}}

    def answer_card(self, cid: int, rating: int, time_ms: int = 0, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        with self.lock:
            card = self.get_card(cid)
            if not card:
                raise ValueError("Card not found")
            sched = self.scheduler()
            before = dict(card)
            after = sched.review(card, int(rating), now)
            self.save_card(after)
            rid = int(now * 1000)
            while self.conn.execute("SELECT 1 FROM revlog WHERE id=?", (rid,)).fetchone():
                rid += 1
            ivl_val = after["ivl"] if after["state"] == REVIEW else -int(max(0, after["due"] - now))
            self.conn.execute(
                "INSERT INTO revlog(id, card_id, rating, state, ivl, last_ivl, ease, time_ms, stability, difficulty) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (rid, cid, int(rating), int(before["state"]), int(ivl_val), int(before["ivl"]),
                 int(after.get("ease") or 0), int(min(max(0, time_ms), 60000)),
                 float(after.get("stability") or 0), float(after.get("difficulty") or 0)))
            self.conn.commit()
            return {"before": before, "after": after, "revlog_id": rid}

    def undo_answer(self, before: dict, revlog_id: int) -> None:
        with self.lock:
            self.save_card(before)
            self.conn.execute("DELETE FROM revlog WHERE id=?", (revlog_id,))
            self.conn.commit()

    # ---------------------------------------------------------------- media
    def add_media(self, name: str, data: bytes) -> str:
        """Store media file; returns the final filename (renamed on conflict)."""
        safe = render._safe_media_name(name)
        if not safe:
            return ""
        safe = re.sub(r"[\x00-\x1f]", "", safe)
        path = self.media_dir / safe
        if path.exists():
            try:
                if path.read_bytes() == data:
                    return safe
            except OSError:
                pass
            stem, dot, ext = safe.rpartition(".")
            if not dot:
                stem, ext = safe, ""
            digest = hashlib.sha1(data).hexdigest()[:8]
            safe = "%s-%s%s" % (stem, digest, ("." + ext) if ext else "")
            path = self.media_dir / safe
            if path.exists():
                return safe
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        return safe

    # ------------------------------------------------------------- seeding
    def seed_if_empty(self) -> bool:
        with self.lock:
            nts = self.ensure_stock_notetypes()
            if self.get_config().get("seeded"):
                return False
            has_notes = self.conn.execute("SELECT 1 FROM notes LIMIT 1").fetchone()
            if not has_notes:
                did = self.ensure_deck(SAMPLE_DECK)
                for ntname, vals, tags in SAMPLE_NOTES:
                    self.add_note(nts[ntname], did, vals, tags)
            self.set_config("seeded", True)
            return not has_notes


def normalize_tags(tags) -> str:
    if isinstance(tags, (list, tuple)):
        tags = " ".join(tags)
    parts = [t for t in re.split(r"[\s,]+", tags or "") if t]
    seen, out = set(), []
    for t in parts:
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return " ".join(out)


def _split_query(q: str) -> list[str]:
    out = []
    for m in re.finditer(r'"([^"]*)"|(\S+)', q or ""):
        term = m.group(1) if m.group(1) is not None else m.group(2)
        term = term.strip()
        if term:
            out.append(term)
    return out
