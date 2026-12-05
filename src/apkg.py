"""Anki .apkg (schema-11 and zstd schema-18) and JSON backup import/export."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
import urllib.parse
import zipfile
from pathlib import Path

from . import protobuf, render, zstd
from .scheduler import LEARNING, NEW, RELEARNING, REVIEW

ANKI_SCHEMA_11 = """
CREATE TABLE col (
    id integer primary key, crt integer not null, mod integer not null,
    scm integer not null, ver integer not null, dty integer not null,
    usn integer not null, ls integer not null, conf text not null,
    models text not null, decks text not null, dconf text not null,
    tags text not null
);
CREATE TABLE notes (
    id integer primary key, guid text not null, mid integer not null,
    mod integer not null, usn integer not null, tags text not null,
    flds text not null, sfld integer not null, csum integer not null,
    flags integer not null, data text not null
);
CREATE TABLE cards (
    id integer primary key, nid integer not null, did integer not null,
    ord integer not null, mod integer not null, usn integer not null,
    type integer not null, queue integer not null, due integer not null,
    ivl integer not null, factor integer not null, reps integer not null,
    lapses integer not null, left integer not null, odue integer not null,
    odid integer not null, flags integer not null, data text not null
);
CREATE TABLE revlog (
    id integer primary key, cid integer not null, usn integer not null,
    ease integer not null, ivl integer not null, lastIvl integer not null,
    factor integer not null, time integer not null, type integer not null
);
CREATE TABLE graves (
    usn integer not null, oid integer not null, type integer not null
);
"""


def resolve_local_path(path_or_uri: str | Path) -> Path:
    """Convert a file:// URI or filesystem path to a Path."""
    if isinstance(path_or_uri, Path):
        return path_or_uri
    raw = str(path_or_uri or "").strip()
    if raw.startswith("file://"):
        parsed = urllib.parse.urlparse(raw)
        return Path(urllib.parse.unquote(parsed.path))
    return Path(raw)


def _field_checksum(text: str) -> int:
    plain = render.strip_html(text)
    digest = hashlib.sha1(plain.encode("utf-8", "replace")).hexdigest()
    return int(digest[:8], 16)


def _decode_media_map(raw: bytes) -> dict[str, str]:
    """Parse legacy JSON media map or modern zstd/protobuf media list."""
    if not raw:
        return {}
    if zstd.is_zstd(raw):
        try:
            raw = zstd.decompress(raw)
        except zstd.ZstdError:
            return {}
    stripped = raw.lstrip()
    if stripped.startswith(b"{"):
        try:
            obj = json.loads(raw.decode("utf-8", "replace"))
            if isinstance(obj, dict):
                return {str(k): str(v) for k, v in obj.items() if v}
        except (ValueError, TypeError):
            return {}
        return {}
    # Schema-18 protobuf MediaEntries: repeated field 1 -> MediaEntry(1: name)
    mapping: dict[str, str] = {}
    try:
        outer = protobuf.decode(raw)
        for idx, entry_bytes in enumerate(outer.get(1, [])):
            if not isinstance(entry_bytes, (bytes, bytearray)):
                continue
            entry = protobuf.decode(entry_bytes)
            name = protobuf.get_str(entry, 1)
            if name:
                mapping[str(idx)] = name
    except protobuf.ProtoError:
        return {}
    return mapping


def _rewrite_media_refs(fields: list[str], renames: dict[str, str]) -> list[str]:
    if not renames:
        return fields
    out = []
    for val in fields:
        updated = val
        for old_name, new_name in renames.items():
            if old_name == new_name:
                continue
            updated = updated.replace(f"[sound:{old_name}]", f"[sound:{new_name}]")
            updated = re.sub(
                r'(<img\b[^>]*?\bsrc\s*=\s*["\']?)' + re.escape(old_name) + r'(["\'\s>])',
                r"\g<1>" + new_name.replace("\\", "\\\\") + r"\g<2>",
                updated,
                flags=re.IGNORECASE,
            )
        out.append(updated)
    return out


def _read_schema18_metadata(conn: sqlite3.Connection) -> tuple[dict[int, str], dict[int, dict]]:
    decks: dict[int, str] = {}
    for row in conn.execute("SELECT id, name FROM decks"):
        decks[int(row[0])] = str(row[1])

    notetypes: dict[int, dict] = {}
    for row in conn.execute("SELECT id, name, config FROM notetypes"):
        ntid = int(row[0])
        name = str(row[1])
        cfg_bytes = row[2] or b""
        kind = 0
        sort_idx = 0
        css = ""
        if isinstance(cfg_bytes, (bytes, bytearray)) and cfg_bytes:
            try:
                cfg = protobuf.decode(cfg_bytes)
                kind = 1 if protobuf.get_int(cfg, 1, 0) == 1 else 0
                sort_idx = protobuf.get_int(cfg, 2, 0)
                css = protobuf.get_str(cfg, 3, "")
            except protobuf.ProtoError:
                pass
        flds = [
            str(r[0])
            for r in conn.execute("SELECT name FROM fields WHERE ntid=? ORDER BY ord", (ntid,))
        ]
        tmpls = []
        for tname, tcfg_bytes in conn.execute(
            "SELECT name, config FROM templates WHERE ntid=? ORDER BY ord", (ntid,)
        ):
            qfmt, afmt = "{{Front}}", "{{FrontSide}}<hr>{{Back}}"
            if isinstance(tcfg_bytes, (bytes, bytearray)) and tcfg_bytes:
                try:
                    tcfg = protobuf.decode(tcfg_bytes)
                    qfmt = protobuf.get_str(tcfg, 1, qfmt)
                    afmt = protobuf.get_str(tcfg, 2, afmt)
                except protobuf.ProtoError:
                    pass
            tmpls.append({"name": str(tname), "qfmt": qfmt, "afmt": afmt})
        notetypes[ntid] = {
            "name": name,
            "kind": kind,
            "fields": flds or ["Front", "Back"],
            "templates": tmpls or [{"name": "Card 1", "qfmt": "{{Front}}", "afmt": "{{Back}}"}],
            "css": css,
            "sort_idx": sort_idx,
        }
    return decks, notetypes


def _read_schema11_metadata(conn: sqlite3.Connection) -> tuple[dict[int, str], dict[int, dict]]:
    row = conn.execute("SELECT decks, models FROM col LIMIT 1").fetchone()
    if not row:
        return {}, {}
    decks_raw = json.loads(row[0] or "{}")
    models_raw = json.loads(row[1] or "{}")

    decks: dict[int, str] = {}
    for k, v in decks_raw.items():
        try:
            decks[int(k)] = str(v.get("name") or "Default")
        except (ValueError, TypeError, AttributeError):
            continue

    notetypes: dict[int, dict] = {}
    for k, m in models_raw.items():
        try:
            ntid = int(k)
            flds = [str(f.get("name", f"Field {i + 1}")) for i, f in enumerate(m.get("flds") or [])]
            tmpls = [
                {
                    "name": str(t.get("name", f"Card {i + 1}")),
                    "qfmt": str(t.get("qfmt", "")),
                    "afmt": str(t.get("afmt", "")),
                }
                for i, t in enumerate(m.get("tmpls") or [])
            ]
            notetypes[ntid] = {
                "name": str(m.get("name") or f"Model {ntid}"),
                "kind": 1 if int(m.get("type") or 0) == 1 else 0,
                "fields": flds or ["Front", "Back"],
                "templates": tmpls or [{"name": "Card 1", "qfmt": "{{Front}}", "afmt": "{{Back}}"}],
                "css": str(m.get("css") or ""),
                "sort_idx": int(m.get("sortf") or 0),
            }
        except (ValueError, TypeError, AttributeError):
            continue
    return decks, notetypes


def _convert_anki_card_state(src_card: dict, crt: int, now: int) -> dict:
    """Convert an Anki card row into DeckRepeat scheduling columns."""
    ctype = int(src_card.get("type") or 0)
    queue = int(src_card.get("queue") or 0)
    due = int(src_card.get("due") or 0)
    ivl = int(src_card.get("ivl") or 0)
    factor = int(src_card.get("factor") or 0)
    reps = max(0, int(src_card.get("reps") or 0))
    lapses = max(0, int(src_card.get("lapses") or 0))
    suspended = 1 if queue == -1 else 0

    stability = 0.0
    difficulty = 0.0
    raw_data = src_card.get("data") or ""
    if raw_data:
        try:
            djson = json.loads(raw_data)
            if isinstance(djson, dict):
                if "s" in djson:
                    stability = float(djson["s"] or 0.0)
                if "d" in djson:
                    difficulty = float(djson["d"] or 0.0)
        except (ValueError, TypeError):
            pass

    if ctype == 2 and ivl > 0:
        # Anki review card due is days since col.crt
        due_ts = crt + due * 86400 if 0 <= due < 100000 else now
        last_rev = max(0, due_ts - ivl * 86400)
        return {
            "state": REVIEW,
            "due": int(due_ts),
            "ivl": int(ivl),
            "ease": factor or 2500,
            "reps": reps,
            "lapses": lapses,
            "step": 0,
            "stability": stability,
            "difficulty": difficulty,
            "last_review": int(last_rev),
            "suspended": suspended,
        }
    if ctype in (1, 3) and due > 1_000_000_000:
        return {
            "state": LEARNING if ctype == 1 else RELEARNING,
            "due": int(due),
            "ivl": max(0, ivl),
            "ease": factor or 2500,
            "reps": reps,
            "lapses": lapses,
            "step": 0,
            "stability": stability,
            "difficulty": difficulty,
            "last_review": 0,
            "suspended": suspended,
        }
    return {
        "state": NEW,
        "due": 0,
        "ivl": 0,
        "ease": factor or 2500,
        "reps": 0,
        "lapses": lapses,
        "step": 0,
        "stability": 0.0,
        "difficulty": 0.0,
        "last_review": 0,
        "suspended": suspended,
    }


def import_apkg(storage, apkg_path: str | Path, tmp_dir: Path | None = None) -> dict:
    """Import an Anki .apkg (schema-11 or zstd schema-18) into storage."""
    path = resolve_local_path(apkg_path)
    if not path.is_file():
        raise FileNotFoundError(f"APKG file not found: {path}")

    media_imported = 0
    media_renames: dict[str, str] = {}
    notes_imported = 0
    notes_skipped = 0
    cards_imported = 0
    touched_decks: set[str] = set()

    with zipfile.ZipFile(path, "r") as zf:
        names = set(zf.namelist())
        db_entry = None
        for cand in ("collection.anki21b", "collection.anki21", "collection.anki2"):
            if cand in names:
                db_entry = cand
                break
        if not db_entry:
            raise ValueError("Archive does not contain a valid Anki collection database")

        raw_db = zf.read(db_entry)
        if db_entry == "collection.anki21b" or zstd.is_zstd(raw_db):
            raw_db = zstd.decompress(raw_db)

        if "media" in names:
            media_map = _decode_media_map(zf.read("media"))
            for zip_key, orig_name in media_map.items():
                if zip_key not in names:
                    continue
                try:
                    blob = zf.read(zip_key)
                    if zstd.is_zstd(blob):
                        blob = zstd.decompress(blob)
                    saved_name = storage.add_media(orig_name, blob)
                    if saved_name:
                        media_imported += 1
                        if saved_name != orig_name:
                            media_renames[orig_name] = saved_name
                except (OSError, KeyError, zstd.ZstdError):
                    continue

        if tmp_dir:
            Path(tmp_dir).mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(tmp_dir) if tmp_dir else None) as td:
            db_file = Path(td) / "import.sqlite"
            db_file.write_bytes(raw_db)
            src_conn = sqlite3.connect(str(db_file))
            src_conn.row_factory = sqlite3.Row
            try:
                tables = {
                    r[0]
                    for r in src_conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
                }
                col_row = src_conn.execute("SELECT crt FROM col LIMIT 1").fetchone() if "col" in tables else None
                crt = int(col_row[0]) if col_row and col_row[0] else int(time.time())

                if "notetypes" in tables and "fields" in tables and "templates" in tables and "decks" in tables:
                    src_decks, src_nts = _read_schema18_metadata(src_conn)
                else:
                    src_decks, src_nts = _read_schema11_metadata(src_conn)

                deck_map: dict[int, int] = {}
                for src_did, dname in src_decks.items():
                    norm = storage.normalize_deck_name(dname)
                    deck_map[src_did] = storage.ensure_deck(norm)
                    touched_decks.add(norm)

                nt_map: dict[int, int] = {}
                for src_ntid, nt in src_nts.items():
                    existing_id = storage.find_matching_notetype(
                        nt["name"], nt["kind"], nt["fields"], nt["templates"]
                    )
                    if existing_id is not None:
                        nt_map[src_ntid] = existing_id
                    else:
                        nt_map[src_ntid] = storage.add_notetype(
                            nt["name"], nt["kind"], nt["fields"], nt["templates"],
                            nt.get("css", ""), nt.get("sort_idx", 0),
                        )

                cards_by_nid: dict[int, list[dict]] = {}
                for crow in src_conn.execute("SELECT * FROM cards ORDER BY nid, ord"):
                    cd = dict(crow)
                    cards_by_nid.setdefault(int(cd["nid"]), []).append(cd)

                now = int(time.time())
                default_did = None
                for nrow in src_conn.execute("SELECT * FROM notes"):
                    try:
                        nid = int(nrow["id"])
                        guid = str(nrow["guid"] or "")
                        mid = int(nrow["mid"])
                        if mid not in nt_map:
                            notes_skipped += 1
                            continue
                        with storage.lock:
                            if guid and storage.conn.execute(
                                "SELECT 1 FROM notes WHERE guid=?", (guid,)
                            ).fetchone():
                                notes_skipped += 1
                                continue
                        raw_fields = str(nrow["flds"] or "").split("\x1f")
                        fields = _rewrite_media_refs(raw_fields, media_renames)
                        src_cards = cards_by_nid.get(nid, [])
                        first_did = int(src_cards[0]["did"]) if src_cards else 1
                        local_did = deck_map.get(first_did)
                        if local_did is None:
                            if default_did is None:
                                default_did = storage.ensure_deck("Imported")
                                touched_decks.add("Imported")
                            local_did = default_did

                        res = storage.add_note(
                            nt_map[mid],
                            local_did,
                            fields,
                            tags=str(nrow["tags"] or ""),
                            guid=guid or None,
                            mod=int(nrow["mod"] or now),
                        )
                        notes_imported += 1
                        local_nid = res["note_id"]

                        # Apply per-card deck and scheduling state if matched by ordinal
                        src_by_ord = {int(c["ord"]): c for c in src_cards}
                        with storage.lock:
                            local_cards = storage.conn.execute(
                                "SELECT id, ord FROM cards WHERE note_id=?", (local_nid,)
                            ).fetchall()
                            for lc in local_cards:
                                cards_imported += 1
                                sc = src_by_ord.get(int(lc["ord"]))
                                if not sc:
                                    continue
                                card_did = deck_map.get(int(sc["did"]), local_did)
                                sched_vals = _convert_anki_card_state(sc, crt, now)
                                sched_vals["id"] = lc["id"]
                                storage.conn.execute(
                                    "UPDATE cards SET deck_id=? WHERE id=?", (card_did, lc["id"])
                                )
                                storage.save_card(sched_vals)
                            storage.conn.commit()
                    except (ValueError, sqlite3.Error, KeyError, TypeError):
                        notes_skipped += 1
                        continue
            finally:
                src_conn.close()

    return {
        "ok": True,
        "notes_imported": notes_imported,
        "notes_skipped": notes_skipped,
        "cards_imported": cards_imported,
        "media_imported": media_imported,
        "decks": sorted(touched_decks),
    }


def export_apkg(storage, out_path: str | Path, deck_id: int | None = None) -> dict:
    """Export all decks or a specific deck tree to a schema-11 .apkg file."""
    out_file = resolve_local_path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    now = int(time.time())
    crt = now - (now % 86400)

    with storage.lock:
        if deck_id is not None:
            deck_ids = storage.deck_and_children_ids(int(deck_id))
        else:
            deck_ids = [r[0] for r in storage.conn.execute("SELECT id FROM decks").fetchall()]
        if not deck_ids:
            raise ValueError("No decks selected to export")

        q_decks = ",".join("?" * len(deck_ids))
        deck_rows = [
            dict(r)
            for r in storage.conn.execute(f"SELECT * FROM decks WHERE id IN ({q_decks})", deck_ids)
        ]
        card_rows = [
            dict(r)
            for r in storage.conn.execute(
                f"SELECT * FROM cards WHERE deck_id IN ({q_decks}) ORDER BY id", deck_ids
            )
        ]
        note_ids = sorted({int(c["note_id"]) for c in card_rows})
        note_rows = []
        if note_ids:
            q_notes = ",".join("?" * len(note_ids))
            note_rows = [
                dict(r)
                for r in storage.conn.execute(f"SELECT * FROM notes WHERE id IN ({q_notes})", note_ids)
            ]
        nt_ids = sorted({int(n["notetype_id"]) for n in note_rows})
        nt_rows = [storage.get_notetype(nid) for nid in nt_ids]
        nt_rows = [nt for nt in nt_rows if nt is not None]

        card_ids = [int(c["id"]) for c in card_rows]
        rev_rows = []
        if card_ids:
            q_cards = ",".join("?" * len(card_ids))
            rev_rows = [
                dict(r)
                for r in storage.conn.execute(
                    f"SELECT * FROM revlog WHERE card_id IN ({q_cards}) ORDER BY id", card_ids
                )
            ]

    decks_json = {
        "1": {
            "id": 1, "name": "Default", "mod": now, "usn": 0, "lrnToday": [0, 0],
            "revToday": [0, 0], "newToday": [0, 0], "timeToday": [0, 0],
            "collapsed": False, "desc": "", "dyn": 0, "conf": 1,
        }
    }
    for d in deck_rows:
        decks_json[str(d["id"])] = {
            "id": int(d["id"]),
            "name": d["name"],
            "mod": int(d.get("mod") or now),
            "usn": 0,
            "lrnToday": [0, 0],
            "revToday": [0, 0],
            "newToday": [0, 0],
            "timeToday": [0, 0],
            "collapsed": False,
            "desc": d.get("description") or "",
            "dyn": 0,
            "conf": 1,
        }

    models_json = {}
    for nt in nt_rows:
        flds = [
            {
                "name": fname, "ord": i, "sticky": False, "rtl": False,
                "font": "Arial", "size": 20, "media": [],
            }
            for i, fname in enumerate(nt["fields"])
        ]
        tmpls = [
            {
                "name": t.get("name", f"Card {i + 1}"), "ord": i,
                "qfmt": t.get("qfmt", ""), "afmt": t.get("afmt", ""),
                "bqfmt": "", "bafmt": "", "did": None,
            }
            for i, t in enumerate(nt["templates"])
        ]
        models_json[str(nt["id"])] = {
            "id": int(nt["id"]),
            "name": nt["name"],
            "type": int(nt["kind"]),
            "mod": int(nt.get("mod") or now),
            "usn": 0,
            "sortf": int(nt.get("sort_idx") or 0),
            "did": int(deck_rows[0]["id"]) if deck_rows else 1,
            "tmpls": tmpls,
            "flds": flds,
            "css": nt.get("css") or "",
            "latexPre": "",
            "latexPost": "",
            "tags": [],
            "vers": [],
        }

    conf_json = {
        "nextPos": len(card_rows) + 1,
        "estTimes": True,
        "activeDecks": [int(deck_rows[0]["id"])] if deck_rows else [1],
        "sortType": "noteFld",
        "timeLim": 0,
        "sortBackwards": False,
        "addToCur": True,
        "curDeck": int(deck_rows[0]["id"]) if deck_rows else 1,
        "newBury": True,
        "newSpread": 0,
        "dueCounts": True,
        "curModel": str(nt_rows[0]["id"]) if nt_rows else "1",
        "collapseTime": 1200,
    }
    dconf_json = {
        "1": {
            "id": 1, "name": "Default", "mod": 0, "usn": 0, "maxTaken": 60,
            "autoplay": True, "timer": 0, "replayq": True,
            "new": {"bury": True, "delays": [1, 10], "initialFactor": 2500, "ints": [1, 4, 7], "order": 1, "perDay": 20},
            "lapse": {"delays": [10], "leechAction": 0, "leechFails": 8, "minInt": 1, "mult": 0},
            "rev": {"bury": True, "ease4": 1.3, "fuzz": 0.05, "ivlFct": 1, "maxIvl": 36500, "minSpace": 1, "perDay": 200},
        }
    }

    referenced: set[str] = set()
    with tempfile.TemporaryDirectory() as td:
        col_path = Path(td) / "collection.anki2"
        dst = sqlite3.connect(str(col_path))
        try:
            dst.executescript(ANKI_SCHEMA_11)
            dst.execute(
                "INSERT INTO col VALUES (1,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    crt, now, now * 1000, 11, 0, 0, 0,
                    json.dumps(conf_json), json.dumps(models_json),
                    json.dumps(decks_json), json.dumps(dconf_json), "{}",
                ),
            )
            for n in note_rows:
                fields = json.loads(n["fields"])
                for fval in fields:
                    referenced |= render.referenced_media(fval)
                sfld = fields[0] if fields else ""
                tags_str = f" {n['tags'].strip()} " if (n.get("tags") or "").strip() else ""
                dst.execute(
                    "INSERT INTO notes VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        int(n["id"]), n["guid"], int(n["notetype_id"]),
                        int(n.get("mod") or now), 0, tags_str,
                        "\x1f".join(fields), render.strip_html(sfld),
                        _field_checksum(sfld), 0, "",
                    ),
                )
            for c in card_rows:
                state = int(c["state"])
                if state == REVIEW:
                    due_val = max(0, round((int(c["due"]) - crt) / 86400))
                elif state in (LEARNING, RELEARNING):
                    due_val = int(c["due"])
                else:
                    due_val = int(c.get("position") or 0)
                queue_val = -1 if int(c.get("suspended") or 0) else state
                extra_data = ""
                if float(c.get("stability") or 0) > 0 or float(c.get("difficulty") or 0) > 0:
                    extra_data = json.dumps({
                        "s": round(float(c["stability"]), 4),
                        "d": round(float(c["difficulty"]), 4),
                    })
                dst.execute(
                    "INSERT INTO cards VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        int(c["id"]), int(c["note_id"]), int(c["deck_id"]), int(c["ord"]),
                        int(c.get("mod") or now), 0, state, queue_val, due_val,
                        int(c.get("ivl") or 0), int(c.get("ease") or 2500),
                        int(c.get("reps") or 0), int(c.get("lapses") or 0),
                        0, 0, 0, 0, extra_data,
                    ),
                )
            for r in rev_rows:
                dst.execute(
                    "INSERT INTO revlog VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        int(r["id"]), int(r["card_id"]), 0, int(r["rating"]),
                        int(r["ivl"]), int(r["last_ivl"]), int(r["ease"]),
                        int(r["time_ms"]), int(r["state"]),
                    ),
                )
            dst.commit()
        finally:
            dst.close()

        media_map: dict[str, str] = {}
        media_files: list[tuple[str, Path]] = []
        idx = 0
        for fname in sorted(referenced):
            fpath = storage.media_dir / fname
            if fpath.is_file():
                key = str(idx)
                media_map[key] = fname
                media_files.append((key, fpath))
                idx += 1

        tmp_zip = out_file.with_suffix(out_file.suffix + ".part")
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(col_path, "collection.anki2")
            zf.writestr("media", json.dumps(media_map))
            for key, fpath in media_files:
                zf.write(fpath, key)
        os.replace(tmp_zip, out_file)

    return {
        "ok": True,
        "path": str(out_file),
        "notes": len(note_rows),
        "cards": len(card_rows),
        "media": len(media_files),
    }


def export_json(storage, out_path: str | Path) -> dict:
    """Export the full DeckRepeat collection to a self-contained JSON backup."""
    out_file = resolve_local_path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    with storage.lock:
        config = storage.get_config()
        decks = [dict(r) for r in storage.conn.execute("SELECT * FROM decks ORDER BY id")]
        notetypes = [storage.get_notetype(r[0]) for r in storage.conn.execute("SELECT id FROM notetypes ORDER BY id")]
        notes = [dict(r) for r in storage.conn.execute("SELECT * FROM notes ORDER BY id")]
        cards = [dict(r) for r in storage.conn.execute("SELECT * FROM cards ORDER BY id")]
        revlog = [dict(r) for r in storage.conn.execute("SELECT * FROM revlog ORDER BY id")]

    referenced: set[str] = set()
    for n in notes:
        for val in json.loads(n["fields"]):
            referenced |= render.referenced_media(val)
    media_b64: dict[str, str] = {}
    for fname in sorted(referenced):
        fpath = storage.media_dir / fname
        if fpath.is_file():
            media_b64[fname] = base64.b64encode(fpath.read_bytes()).decode("ascii")

    payload = {
        "format": "deckrepeat-backup-v1",
        "exported_at": int(time.time()),
        "config": config,
        "decks": decks,
        "notetypes": [nt for nt in notetypes if nt],
        "notes": notes,
        "cards": cards,
        "revlog": revlog,
        "media": media_b64,
    }
    tmp = out_file.with_suffix(out_file.suffix + ".part")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, out_file)
    return {
        "ok": True,
        "path": str(out_file),
        "notes": len(notes),
        "cards": len(cards),
        "media": len(media_b64),
    }


def import_json(storage, json_path: str | Path) -> dict:
    """Restore or merge a DeckRepeat JSON backup into storage."""
    path = resolve_local_path(json_path)
    if not path.is_file():
        raise FileNotFoundError(f"Backup file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != "deckrepeat-backup-v1":
        raise ValueError("Unsupported JSON backup format")

    media_imported = 0
    renames: dict[str, str] = {}
    for fname, b64 in (data.get("media") or {}).items():
        try:
            blob = base64.b64decode(b64)
            saved = storage.add_media(fname, blob)
            if saved:
                media_imported += 1
                if saved != fname:
                    renames[fname] = saved
        except (ValueError, OSError):
            continue

    deck_map: dict[int, int] = {}
    for d in data.get("decks") or []:
        new_did = storage.ensure_deck(d["name"])
        storage.set_deck_limits(new_did, d.get("new_per_day", 20), d.get("rev_per_day", 200))
        deck_map[int(d["id"])] = new_did

    nt_map: dict[int, int] = {}
    for nt in data.get("notetypes") or []:
        existing = storage.find_matching_notetype(
            nt["name"], nt["kind"], nt["fields"], nt["templates"]
        )
        if existing is not None:
            nt_map[int(nt["id"])] = existing
        else:
            nt_map[int(nt["id"])] = storage.add_notetype(
                nt["name"], nt["kind"], nt["fields"], nt["templates"],
                nt.get("css", ""), nt.get("sort_idx", 0),
            )

    cards_by_nid: dict[int, list[dict]] = {}
    for c in data.get("cards") or []:
        cards_by_nid.setdefault(int(c["note_id"]), []).append(c)

    rev_by_cid: dict[int, list[dict]] = {}
    for r in data.get("revlog") or []:
        rev_by_cid.setdefault(int(r["card_id"]), []).append(r)

    notes_imported = 0
    notes_skipped = 0
    cards_imported = 0
    for n in data.get("notes") or []:
        guid = n.get("guid") or ""
        with storage.lock:
            if guid and storage.conn.execute("SELECT 1 FROM notes WHERE guid=?", (guid,)).fetchone():
                notes_skipped += 1
                continue
        fields = _rewrite_media_refs(json.loads(n["fields"]), renames)
        src_cards = cards_by_nid.get(int(n["id"]), [])
        first_did = deck_map.get(int(src_cards[0]["deck_id"])) if src_cards else storage.ensure_deck("Default")
        res = storage.add_note(
            nt_map[int(n["notetype_id"])],
            first_did,
            fields,
            tags=n.get("tags", ""),
            guid=guid or None,
            mod=n.get("mod"),
        )
        notes_imported += 1
        src_by_ord = {int(c["ord"]): c for c in src_cards}
        with storage.lock:
            local_cards = storage.conn.execute(
                "SELECT id, ord FROM cards WHERE note_id=?", (res["note_id"],)
            ).fetchall()
            for lc in local_cards:
                cards_imported += 1
                sc = src_by_ord.get(int(lc["ord"]))
                if not sc:
                    continue
                target_did = deck_map.get(int(sc["deck_id"]), first_did)
                storage.conn.execute("UPDATE cards SET deck_id=? WHERE id=?", (target_did, lc["id"]))
                saved_card = dict(sc)
                saved_card["id"] = lc["id"]
                storage.save_card(saved_card)
                for rev in rev_by_cid.get(int(sc["id"]), []):
                    rid = int(rev["id"])
                    while storage.conn.execute("SELECT 1 FROM revlog WHERE id=?", (rid,)).fetchone():
                        rid += 1
                    storage.conn.execute(
                        "INSERT INTO revlog(id, card_id, rating, state, ivl, last_ivl, ease, time_ms, stability, difficulty) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (
                            rid, lc["id"], int(rev["rating"]), int(rev["state"]),
                            int(rev.get("ivl", 0)), int(rev.get("last_ivl", 0)),
                            int(rev.get("ease", 0)), int(rev.get("time_ms", 0)),
                            float(rev.get("stability", 0.0)), float(rev.get("difficulty", 0.0)),
                        ),
                    )
            storage.conn.commit()

    return {
        "ok": True,
        "notes_imported": notes_imported,
        "notes_skipped": notes_skipped,
        "cards_imported": cards_imported,
        "media_imported": media_imported,
    }
