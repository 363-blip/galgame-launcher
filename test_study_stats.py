from contextlib import closing
from datetime import date, datetime, time, timedelta
from pathlib import Path
import sqlite3
import tempfile
import unittest

import catalog
import study_stats


class ProgressTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.tool = folder / "MeguLit.exe"
        self.tool.touch()
        self.db = folder / "data/megulit.sqlite"
        self.db.parent.mkdir()
        self.today = date(2026, 12, 30)
        self.games = [dict(id="local", title="Local", megulit_game_id="one")]

    def progress(self):
        return study_stats.progress(self.tool, self.games, self.today)

    def connect(self):
        db = sqlite3.connect(self.db)
        db.executescript("""
            CREATE TABLE vocabulary(id INTEGER PRIMARY KEY, created_at INTEGER);
            CREATE TABLE examples(word_id INTEGER, game_id TEXT);
            CREATE TABLE games(id TEXT, title TEXT);
            INSERT INTO games VALUES ('one','A'),('two','B');
            INSERT INTO examples VALUES (1,'one'),(1,'one'),(2,'one'),(1,'two'),(99,'two');
        """)
        return db

    def stamp(self, days):
        return int(datetime.combine(self.today - timedelta(days=days), time.min).timestamp())

    def test_distinct_examples_local_days_and_unassigned_words(self):
        with closing(self.connect()) as db, db:
            db.executemany("INSERT INTO vocabulary VALUES(?,?)", [
                (1,self.stamp(0)), (2,self.stamp(0)-1), (3,self.stamp(6)),
                (4,self.stamp(7)), (5,self.stamp(0)*1000), (6,None)])
        before = self.db.read_bytes()
        report = self.progress()
        self.assertTrue(report["available"])
        self.assertEqual(report["total_words"],6)
        self.assertEqual(report["today_words"],2)
        days = report["last_7_days"]
        self.assertEqual([d["count"] for d in days],[1,0,0,0,0,1,2])
        self.assertEqual(days[-1]["date"],"2026-12-30")
        self.assertEqual(report["by_game"], [
            dict(game_id="local",megulit_game_id="one",title="Local",word_count=2),
            dict(game_id=None,megulit_game_id="two",title="B",word_count=1)])
        self.assertEqual(self.db.read_bytes(),before)
        self.assertEqual(list(self.db.parent.iterdir()),[self.db])

    def test_missing_empty_corrupt(self):
        self.assertFalse(self.progress()["available"])
        self.assertFalse(self.db.exists())
        with closing(self.connect()):
            self.assertEqual(self.progress()["reason"],"empty")
        self.db.write_bytes(b"damaged")
        self.assertEqual(self.progress()["reason"],"unreadable")
        self.assertEqual(self.db.read_bytes(), b"damaged")
        self.tool.unlink()
        self.assertEqual(self.progress()["reason"],"missing")

    def test_live_wal_reads_committed_rows_without_touching_shm(self):
        with closing(self.connect()) as db:
            self.assertEqual(db.execute("pragma journal_mode=wal").fetchone()[0],"wal")
            db.execute("insert into vocabulary values (1,?)", (self.stamp(0),))
            db.commit()
            db.execute("insert into vocabulary values (2,?)", (self.stamp(0),))
            def snapshot():
                # Windows locks a byte range of the shared memory file while a writer is active.
                return {p.name: (p.stat().st_size, p.stat().st_mtime_ns,
                                 None if p.name.endswith("-shm") else p.read_bytes())
                        for p in self.db.parent.iterdir()}
            before = snapshot()
            self.assertEqual(self.progress()["total_words"],1)
            with catalog.readonly_store(self.db) as ro, self.assertRaises(sqlite3.OperationalError):
                ro.execute("DELETE FROM vocabulary")
            self.assertEqual(before,snapshot())

    def test_vocabulary_only_and_no_journals(self):
        with closing(self.connect()) as db, db:
            db.executescript("DROP TABLE examples; DROP TABLE games;")
            db.execute("INSERT INTO vocabulary VALUES(1,?)",(self.stamp(0),))
        self.assertEqual(self.progress()["total_words"],1)
        self.assertEqual(self.progress()["by_game"],[])
        self.assertEqual(list(self.db.parent.iterdir()),[self.db])
