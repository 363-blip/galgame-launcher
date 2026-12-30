"""Aggregate MeguLit vocabulary metadata. Never load definitions or sentence text."""
from datetime import date, timedelta
import json
import sqlite3

import catalog


def empty(today, reason="empty"):
    return dict(available=False, reason=reason, total_words=0, today_words=0,
                last_7_days=[dict(date=(today - timedelta(days=i)).isoformat(), count=0)
                             for i in range(6, -1, -1)], by_game=[])


def game_counts(db, games):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "examples" not in tables:
        return []
    example_fields = {r[1] for r in db.execute("PRAGMA table_info(examples)")}
    if not {"game_id", "word_id"} <= example_fields:
        return []
    columns = {r[1] for r in db.execute("PRAGMA table_info(games)")}
    metadata = {}
    if {"id", "title"} <= columns:
        extra = [c if c in columns else "NULL" for c in ("executable", "original", "hidden_at", "removed_at")]
        for mid, title, exe, raw, hidden, removed in db.execute(
                "SELECT id,title," + ",".join(extra) + " FROM games"):
            if hidden is not None or removed is not None:
                metadata[str(mid)] = None
                continue
            try:
                profile = json.loads(raw or "{}").get("library") or {}
                item = catalog.entry(title, exe, profile, str(mid))
            except (TypeError, AttributeError, ValueError):
                item = None
            metadata[str(mid)] = (title, item)

    result = []
    for mid, count in db.execute("""
        SELECT e.game_id, COUNT(DISTINCT v.id) FROM examples e
        JOIN vocabulary v ON v.id=e.word_id
        WHERE e.game_id IS NOT NULL AND e.game_id != ''
        GROUP BY e.game_id ORDER BY 2 DESC, 1
    """):
        mid = str(mid)
        info = metadata.get(mid, ("", None))
        if info is None:
            continue
        title, candidate = info
        hits = [g for g in games if g.get("megulit_game_id") == mid]
        if not hits and candidate:
            hits = catalog.matches([g for g in games if not g.get("megulit_game_id")], candidate)
        game = hits[0] if len(hits) == 1 else {}
        result.append(dict(megulit_game_id=mid, game_id=game.get("id"),
                           title=game.get("title") or title or mid, word_count=count))
    return result


def progress(tool, games, today=None):
    today = today or date.today()
    try:
        if not tool.is_file():
            return empty(today, "missing")
        database = tool.parent / "data/megulit.sqlite"
        if not database.is_file():
            return empty(today, "missing")
        with catalog.readonly_store(database) as db:
            total = db.execute("SELECT COUNT(*) FROM vocabulary").fetchone()[0]
            if not total:
                return empty(today)
            report = empty(today)
            # The reader stores Unix seconds. Some imported word lists use milliseconds.
            counts = dict(db.execute("""
                SELECT date(CASE WHEN created_at >= 100000000000 THEN created_at/1000
                                 ELSE created_at END, 'unixepoch', 'localtime') AS day,
                       COUNT(*) FROM vocabulary GROUP BY day
            """))
            for row in report["last_7_days"]:
                row["count"] = counts.get(row["date"], 0)
            report.update(available=True, reason=None, total_words=total,
                          today_words=report["last_7_days"][-1]["count"],
                          by_game=game_counts(db, games))
            return report
    except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError):
        return empty(today, "unreadable")
