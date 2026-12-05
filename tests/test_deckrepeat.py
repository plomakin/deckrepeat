"""Comprehensive unit tests for DeckRepeat."""

from __future__ import annotations

import json
import os
import sqlite3
import struct
import sys
import tempfile
import time
import unittest
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import apkg, protobuf, render, scheduler, zstd  # noqa: E402
from src.app_backend import DeckRepeatBackend  # noqa: E402
from src.storage import Storage  # noqa: E402

# Minimal valid 1x1 PNG bytes
TINY_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"
    b"\x00\x00\x00\x0bIDATx\x9cc`\x00\x02\x00\x00\x05\x00\x01\r\n-\xb4"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _make_schema11_apkg(dest: Path, crt: int) -> None:
    """Create a valid schema-11 .apkg with Basic, Cloze, media, and review state."""
    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "collection.anki2"
        conn = sqlite3.connect(str(dbp))
        conn.executescript(apkg.ANKI_SCHEMA_11)
        models = {
            "1001": {
                "id": 1001, "name": "Basic", "type": 0, "mod": crt, "usn": 0, "sortf": 0, "did": 2001,
                "flds": [{"name": "Front", "ord": 0}, {"name": "Back", "ord": 1}],
                "tmpls": [{"name": "Card 1", "ord": 0, "qfmt": "{{Front}}", "afmt": "{{FrontSide}}<hr>{{Back}}"}],
                "css": "",
            },
            "1002": {
                "id": 1002, "name": "Cloze", "type": 1, "mod": crt, "usn": 0, "sortf": 0, "did": 2001,
                "flds": [{"name": "Text", "ord": 0}, {"name": "Back Extra", "ord": 1}],
                "tmpls": [{"name": "Cloze", "ord": 0, "qfmt": "{{cloze:Text}}", "afmt": "{{cloze:Text}}<br>{{Back Extra}}"}],
                "css": "",
            },
        }
        decks = {
            "1": {"id": 1, "name": "Default"},
            "2001": {"id": 2001, "name": "Science::Physics"},
        }
        conn.execute(
            "INSERT INTO col VALUES (1,?,?,?,?,?,?,?,?,?,?,?,?)",
            (crt, crt, crt * 1000, 11, 0, 0, 0, "{}", json.dumps(models), json.dumps(decks), "{}", "{}"),
        )
        # Note 1: Basic with image + sound
        conn.execute(
            "INSERT INTO notes VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (5001, "guid-s11-1", 1001, crt, 0, " physics ",
             'Speed of light <img src="tiny.png">\x1fc = 3e8 m/s [sound:beep.wav]',
             "Speed of light", 12345, 0, ""),
        )
        conn.execute(
            "INSERT INTO cards VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (6001, 5001, 2001, 0, crt, 0, 2, 2, 10, 5, 2500, 3, 0, 0, 0, 0, 0, ""),
        )
        # Note 2: Cloze with 2 clozes
        conn.execute(
            "INSERT INTO notes VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (5002, "guid-s11-2", 1002, crt, 0, " physics ",
             "{{c1::Force}} equals mass times {{c2::acceleration::a}}\x1fF = m * a",
             "Force equals mass times acceleration", 54321, 0, ""),
        )
        conn.execute(
            "INSERT INTO cards VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (6002, 5002, 2001, 0, crt, 0, 0, 0, 1, 0, 2500, 0, 0, 0, 0, 0, 0, ""),
        )
        conn.execute(
            "INSERT INTO cards VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (6003, 5002, 2001, 1, crt, 0, 0, 0, 2, 0, 2500, 0, 0, 0, 0, 0, 0, ""),
        )
        conn.commit()
        conn.close()

        with zipfile.ZipFile(dest, "w") as zf:
            zf.write(dbp, "collection.anki2")
            zf.writestr("media", json.dumps({"0": "tiny.png", "1": "beep.wav"}))
            zf.writestr("0", TINY_PNG)
            zf.writestr("1", b"RIFF\x24\x00\x00\x00WAVEfmt ")


def _make_schema18_apkg(dest: Path, crt: int) -> None:
    """Create a synthetic zstd-compressed schema-18 collection.anki21b .apkg."""
    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "collection.anki21b.sqlite"
        conn = sqlite3.connect(str(dbp))
        conn.executescript("""
            CREATE TABLE col (id integer primary key, crt integer not null);
            CREATE TABLE decks (id integer primary key, name text not null);
            CREATE TABLE notetypes (id integer primary key, name text not null, config blob not null);
            CREATE TABLE fields (ntid integer not null, ord integer not null, name text not null);
            CREATE TABLE templates (ntid integer not null, ord integer not null, name text not null, config blob not null);
            CREATE TABLE notes (id integer primary key, guid text not null, mid integer not null,
                                mod integer not null, usn integer not null, tags text not null,
                                flds text not null, sfld text not null, csum integer not null,
                                flags integer not null, data text not null);
            CREATE TABLE cards (id integer primary key, nid integer not null, did integer not null,
                                ord integer not null, mod integer not null, usn integer not null,
                                type integer not null, queue integer not null, due integer not null,
                                ivl integer not null, factor integer not null, reps integer not null,
                                lapses integer not null, left integer not null, odue integer not null,
                                odid integer not null, flags integer not null, data text not null);
        """)
        conn.execute("INSERT INTO col VALUES (1, ?)", (crt,))
        conn.execute("INSERT INTO decks VALUES (3001, ?)", ("Languages\x1fJapanese",))

        nt_cfg = protobuf.field_varint(1, 0) + protobuf.field_varint(2, 0) + protobuf.field_bytes(3, ".card{}")
        conn.execute("INSERT INTO notetypes VALUES (4001, 'Vocab18', ?)", (nt_cfg,))
        conn.execute("INSERT INTO fields VALUES (4001, 0, 'Expression'), (4001, 1, 'Meaning')")
        tmpl_cfg = protobuf.field_bytes(1, "{{Expression}}") + protobuf.field_bytes(2, "{{FrontSide}}<hr>{{Meaning}}")
        conn.execute("INSERT INTO templates VALUES (4001, 0, 'Recognition', ?)", (tmpl_cfg,))

        conn.execute(
            "INSERT INTO notes VALUES (7001, 'guid-s18-1', 4001, ?, 0, ' jlpt ', ?, '猫', 1, 0, '')",
            (crt, '猫 <img src="cat18.png">\x1fcat'),
        )
        conn.execute(
            "INSERT INTO cards VALUES (8001, 7001, 3001, 0, ?, 0, 2, 2, 12, 8, 2500, 4, 0, 0, 0, 0, 0, ?)",
            (crt, json.dumps({"s": 8.5, "d": 4.2})),
        )
        conn.commit()
        conn.close()

        compressed_db = zstd.compress(dbp.read_bytes())
        entry0 = protobuf.field_bytes(1, "cat18.png") + protobuf.field_varint(2, len(TINY_PNG))
        media_proto = protobuf.field_bytes(1, entry0)
        compressed_media_map = zstd.compress(media_proto)
        compressed_blob = zstd.compress(TINY_PNG)

        with zipfile.ZipFile(dest, "w") as zf:
            zf.writestr("collection.anki2", b"placeholder")
            zf.writestr("collection.anki21b", compressed_db)
            zf.writestr("media", compressed_media_map)
            zf.writestr("0", compressed_blob)


class TestIcon(unittest.TestCase):
    def test_square_icon_opaque_corners(self):
        icon = ROOT / "assets" / "icon.png"
        self.assertTrue(icon.is_file(), "assets/icon.png must exist")
        data = icon.read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        # Read IHDR & IDAT via generate_icon helper
        from scripts.generate_icon import _read_png_rgba
        w, h, rgba = _read_png_rgba(icon)
        self.assertEqual((w, h), (512, 512))
        for cx, cy in ((0, 0), (511, 0), (0, 511), (511, 511)):
            alpha = rgba[(cy * w + cx) * 4 + 3]
            self.assertEqual(alpha, 255, f"Corner ({cx},{cy}) must be opaque")


class TestScheduler(unittest.TestCase):
    def test_fsrs_progression_and_previews(self):
        sched = scheduler.Scheduler({"scheduler": "fsrs", "fuzz": False, "utc_offset": 0})
        now = 1_750_000_000.0
        card = {"id": 1, "state": scheduler.NEW, "due": 0, "ivl": 0, "ease": 2500,
                "reps": 0, "lapses": 0, "step": 0, "stability": 0.0, "difficulty": 0.0, "last_review": 0}
        prev = sched.preview(card, now)
        self.assertEqual(set(prev.keys()), {1, 2, 3, 4})
        self.assertEqual(prev[scheduler.AGAIN]["label"], "1m")
        self.assertEqual(prev[scheduler.GOOD]["label"], "10m")

        # Good -> step 1 (10m)
        c1 = sched.review(card, scheduler.GOOD, now)
        self.assertEqual(c1["state"], scheduler.LEARNING)
        self.assertGreater(c1["stability"], 0.0)
        # Good again -> graduates to REVIEW
        c2 = sched.review(c1, scheduler.GOOD, now + 600)
        self.assertEqual(c2["state"], scheduler.REVIEW)
        self.assertGreaterEqual(c2["ivl"], 1)

        # Review later -> stability grows, Again triggers RELEARNING
        later = now + c2["ivl"] * 86400 + 3600
        c3 = sched.review(c2, scheduler.GOOD, later)
        self.assertGreater(c3["ivl"], c2["ivl"])
        c_lapse = sched.review(c3, scheduler.AGAIN, later + c3["ivl"] * 86400)
        self.assertEqual(c_lapse["state"], scheduler.RELEARNING)
        self.assertEqual(c_lapse["lapses"], 1)

    def test_sm2_progression_and_lapse(self):
        sched = scheduler.Scheduler({"scheduler": "sm2", "fuzz": False, "utc_offset": 0})
        now = 1_750_000_000.0
        card = {"id": 2, "state": scheduler.NEW, "due": 0, "ivl": 0, "ease": 2500,
                "reps": 0, "lapses": 0, "step": 0, "stability": 0.0, "difficulty": 0.0, "last_review": 0}
        c1 = sched.review(card, scheduler.EASY, now)
        self.assertEqual(c1["state"], scheduler.REVIEW)
        self.assertEqual(c1["ivl"], 4)

        c2 = sched.review(c1, scheduler.GOOD, now + 4 * 86400)
        self.assertEqual(c2["ivl"], 10)  # round(4 * 2.5)

        c3 = sched.review(c2, scheduler.AGAIN, now + 14 * 86400)
        self.assertEqual(c3["state"], scheduler.RELEARNING)
        self.assertEqual(c3["ease"], 2300)
        self.assertEqual(c3["lapses"], 1)


class TestRender(unittest.TestCase):
    def test_mustache_cloze_and_sanitize(self):
        q, a = render.render_card(
            "{{#Front}}{{Front}}{{/Front}}{{^Front}}Fallback{{/Front}}",
            "{{FrontSide}}<hr>{{hint:Extra}}",
            {"Front": "Capital of <b>Italy</b>", "Extra": "Starts with R"},
        )
        self.assertIn("Capital of <b>Italy</b>", q)
        self.assertIn('href="hint:0"', a)
        _, a_revealed = render.render_card(
            "{{Front}}", "{{FrontSide}}<hr>{{hint:Extra}}",
            {"Front": "Q", "Extra": "Starts with R"}, revealed_hints=[0],
        )
        self.assertIn("Starts with R", a_revealed)

        cq, ca = render.render_card(
            "{{cloze:Text}}", "{{cloze:Text}}<br>{{Back Extra}}",
            {"Text": "The capital of {{c1::Italy}} is {{c2::Rome::city}}.", "Back Extra": "Info"},
            card_ord=1, is_cloze=True,
        )
        self.assertIn("Italy", cq)
        self.assertIn("[city]", cq)
        self.assertIn("Rome", ca)

        with tempfile.TemporaryDirectory() as td:
            mdir = Path(td)
            (mdir / "pic.png").write_bytes(TINY_PNG)
            html_out, sounds = render.sanitize_html(
                '<script>alert(1)</script><a href="javascript:evil()">x</a>'
                '<img src="pic.png" onload="bad()"> [sound:clip.mp3]',
                media_dir=mdir, max_width=200,
            )
            self.assertNotIn("<script", html_out.lower())
            self.assertNotIn("javascript:", html_out.lower())
            self.assertNotIn("onload", html_out.lower())
            self.assertIn('width="1" height="1"', html_out)
            self.assertEqual(len(sounds), 1)
            self.assertTrue(sounds[0].endswith("/pic.png") is False and sounds[0].endswith("/clip.mp3"))


class TestApkgAndBackend(unittest.TestCase):
    def test_schema11_and_schema18_roundtrip_and_study(self):
        self.assertTrue(zstd.available(), "libzstd.so.1 must be available")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            backend = DeckRepeatBackend(
                db_path=root / "dr.db",
                media_dir=root / "media",
                exports_dir=root / "exports",
                tmp_dir=root / "tmp",
                seed=True,
            )
            try:
                # Sample deck seeded
                decks = backend.list_decks()
                self.assertTrue(any(d["name"] == "Sample: World Capitals" for d in decks))

                # Import legacy schema-11 .apkg
                crt = int(time.time()) - 20 * 86400
                s11_path = root / "legacy11.apkg"
                _make_schema11_apkg(s11_path, crt)
                res11 = backend.import_file(str(s11_path))
                self.assertTrue(res11["ok"])
                self.assertEqual(res11["notes_imported"], 2)
                self.assertEqual(res11["cards_imported"], 3)
                self.assertEqual(res11["media_imported"], 2)
                self.assertTrue((root / "media" / "tiny.png").is_file())
                self.assertTrue((root / "media" / "beep.wav").is_file())

                # Import synthetic zstd schema-18 .apkg
                s18_path = root / "modern18.apkg"
                _make_schema18_apkg(s18_path, crt)
                res18 = backend.import_file(str(s18_path))
                self.assertTrue(res18["ok"])
                self.assertEqual(res18["notes_imported"], 1)
                self.assertEqual(res18["cards_imported"], 1)
                self.assertEqual(res18["media_imported"], 1)
                self.assertTrue((root / "media" / "cat18.png").is_file())

                # Duplicate import skips existing guids cleanly
                res_dup = backend.import_file(str(s18_path))
                self.assertEqual(res_dup["notes_imported"], 0)
                self.assertEqual(res_dup["notes_skipped"], 1)

                # Study a card from Science::Physics and verify stats/heatmap
                phys = [d for d in backend.list_decks() if d["name"] == "Science::Physics"][0]
                nxt = backend.next_card(phys["id"])
                self.assertFalse(nxt["done"])
                ans = backend.answer_card(nxt["card_id"], scheduler.GOOD, 1500)
                self.assertTrue(ans["ok"])

                stats = backend.get_stats(365)
                self.assertEqual(len(stats["heatmap"]), 365)
                self.assertEqual(stats["reviews_today"], 1)
                self.assertEqual(stats["streak"], 1)
                self.assertEqual(len(stats["forecast"]), 14)

                # Export .apkg and re-import into a fresh database
                exp = backend.export_apkg(phys["id"])
                self.assertTrue(exp["ok"])
                self.assertTrue(Path(exp["path"]).is_file())

                backend2 = DeckRepeatBackend(
                    db_path=root / "dr2.db",
                    media_dir=root / "media2",
                    exports_dir=root / "exports2",
                    tmp_dir=root / "tmp2",
                    seed=False,
                )
                try:
                    reimp = backend2.import_file(exp["path"])
                    self.assertTrue(reimp["ok"])
                    self.assertEqual(reimp["notes_imported"], 2)
                    self.assertEqual(reimp["cards_imported"], 3)
                    self.assertEqual(reimp["media_imported"], 2)
                finally:
                    backend2.close()

                # JSON backup export & restore
                jexp = backend.export_json()
                self.assertTrue(jexp["ok"])
                backend3 = DeckRepeatBackend(
                    db_path=root / "dr3.db",
                    media_dir=root / "media3",
                    exports_dir=root / "exports3",
                    tmp_dir=root / "tmp3",
                    seed=False,
                )
                try:
                    jimp = backend3.import_file(jexp["path"])
                    self.assertTrue(jimp["ok"])
                    self.assertGreaterEqual(jimp["notes_imported"], 10)
                    self.assertEqual(backend3.get_stats(365)["total_reviews"], 1)
                finally:
                    backend3.close()
            finally:
                backend.close()

    def test_malformed_fragment_skipped_gracefully(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bad_apkg = root / "partial.apkg"
            dbp = root / "collection.anki2"
            conn = sqlite3.connect(str(dbp))
            conn.executescript(apkg.ANKI_SCHEMA_11)
            models = {"1": {"id": 1, "name": "Basic", "type": 0,
                            "flds": [{"name": "Front"}, {"name": "Back"}],
                            "tmpls": [{"name": "C1", "qfmt": "{{Front}}", "afmt": "{{Back}}"}]}}
            decks = {"1": {"id": 1, "name": "Default"}}
            conn.execute("INSERT INTO col VALUES (1,1000,1000,1000,11,0,0,0,'{}',?,?,'{}','{}')",
                         (json.dumps(models), json.dumps(decks)))
            # Unknown model id 999 -> skipped; empty front -> skipped; valid note -> imported
            conn.execute("INSERT INTO notes VALUES (1,'g1',999,1,0,'','a\x1fb','a',1,0,'')")
            conn.execute("INSERT INTO notes VALUES (2,'g2',1,1,0,'','\x1fb','',1,0,'')")
            conn.execute("INSERT INTO notes VALUES (3,'g3',1,1,0,'','Valid Q\x1fValid A','Valid Q',1,0,'')")
            conn.execute("INSERT INTO cards VALUES (10,3,1,0,1,0,0,0,1,0,2500,0,0,0,0,0,0,'')")
            conn.commit()
            conn.close()
            with zipfile.ZipFile(bad_apkg, "w") as zf:
                zf.write(dbp, "collection.anki2")
                zf.writestr("media", b"\x28\xb5\x2f\xfdcorrupt")  # invalid zstd media map ignored

            st = Storage(root / "s.db", root / "m")
            try:
                res = apkg.import_apkg(st, bad_apkg)
                self.assertEqual(res["notes_imported"], 1)
                self.assertEqual(res["notes_skipped"], 2)
            finally:
                st.close()

    def test_backend_crud_search_suspend_settings(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            b = DeckRepeatBackend(root / "b.db", root / "m", root / "e", root / "t", seed=False)
            try:
                d = b.create_deck("Study::Python")
                nts = {nt["name"]: nt["id"] for nt in b.list_notetypes()}
                added = b.add_note(nts["Basic (and reversed card)"], d["id"], ["GIL", "Global Interpreter Lock"], "python")
                self.assertEqual(len(added["card_ids"]), 2)
                hits = b.search_notes("GIL")
                self.assertEqual(len(hits), 1)

                b.set_note_suspended(added["note_id"], True)
                self.assertEqual(len(b.search_notes("is:suspended")), 1)
                b.set_note_suspended(added["note_id"], False)
                b.update_note(added["note_id"], ["GIL", "Mutex in CPython"], "python cpython")
                self.assertIn("Mutex", b.get_note(added["note_id"])["fields"][1])

                cfg = b.save_settings({"scheduler": "sm2", "default_new_per_day": 35, "default_rev_per_day": 150})
                self.assertEqual(cfg["scheduler"], "sm2")
                self.assertEqual(cfg["default_new_per_day"], 35)
                b.rename_deck(d["id"], "Study::CPython")
                self.assertTrue(any(x["name"] == "Study::CPython" for x in b.list_decks()))
                b.delete_deck(d["id"])
                self.assertEqual(len(b.search_notes("GIL")), 0)
            finally:
                b.close()


if __name__ == "__main__":
    unittest.main()
