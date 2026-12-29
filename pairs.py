"""Offline, game-scoped, user-confirmed original lines. Never infer a translation."""
from contextlib import closing
import csv
import re
import sqlite3
from pathlib import Path
import unicodedata

DB = Path(__file__).resolve().parent / 'study-pairs.sqlite3'


def key(text):
    text = unicodedata.normalize('NFKC', text)
    return ''.join(text.split()).strip('「」『』“”"')


def validate(ja, zh):
    if not ja or not zh or max(len(ja), len(zh)) > 1000 or key(ja) == key(zh):
        raise ValueError('两栏需为不同的日文原句和中文，每栏最多 1000 字。')
    if not re.search('[ぁ-んァ-ヶ一-龯]', ja) or not re.search('[一-龯]', zh):
        raise ValueError('请检查日文原句和中文栏。')
    if not re.search('[ぁ-んァ-ヶ]', ja) and len(key(ja)) > 5:
        raise ValueError('日文没有假名，请先确认原文，避免把两个汉化版本配到一起。')


def save(game, rows, db=DB, *, stats=None):
    if not game:
        raise ValueError('请先选择游戏。')
    with closing(sqlite3.connect(db, timeout=1)) as con, con:
        con.execute('''CREATE TABLE IF NOT EXISTS pairs (
          game TEXT, j TEXT, c TEXT, ja TEXT, zh TEXT, PRIMARY KEY (game, j, c))''')
        con.execute('CREATE INDEX IF NOT EXISTS by_zh ON pairs(game, c)')
        con.execute('BEGIN IMMEDIATE')
        duplicates=ambiguous=0
        for i, (ja, zh) in enumerate(rows, 1):
            ja, zh = ja.strip(), zh.strip()
            try:
                validate(ja, zh)
            except ValueError as e:
                raise ValueError(f'第 {i} 条 · {e}') from e
            j,c=key(ja),key(zh)
            cursor=con.execute('INSERT INTO pairs VALUES(?,?,?,?,?) ON CONFLICT(game,j,c) DO NOTHING',
                               (game,j,c,ja,zh))
            if not cursor.rowcount:
                duplicates+=1
            elif stats is not None and (
                con.execute('SELECT 1 FROM pairs WHERE game=? AND j=? AND c<>? LIMIT 1',(game,j,c)).fetchone()
                or con.execute('SELECT 1 FROM pairs WHERE game=? AND c=? AND j<>? LIMIT 1',(game,c,j)).fetchone()):
                ambiguous+=1
        inserted=con.total_changes
    if stats is not None:
        stats.update(duplicates=duplicates,ambiguous=ambiguous)
    return inserted


def import_file(game, filename, db=DB):
    def rows():
        with open(filename, encoding='utf-8-sig', newline='') as f:
            reader = csv.reader(f, delimiter='\t', strict=True)
            for n, row in enumerate(reader, 1):
                if not row or n == 1 and row == ['ja','zh']:
                    continue
                if len(row) != 2:
                    raise ValueError(f'第 {n} 行需要日文、中文两列，使用 Tab 分隔。')
                yield row
    return save(game, rows(), db)


def lookup(game, lang, text, db=DB):
    """Exact matches only. Multiple translations and short utterances need review."""
    if not db.is_file():
        return None, 'empty'
    target = key(text)
    if not target:
        return None, 'missing'
    field = {'ja':'j', 'zh':'c'}[lang]
    with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro', uri=True, timeout=.3)) as con:
        rows = con.execute(f'SELECT ja,zh FROM pairs WHERE game=? AND {field}=? LIMIT 2',
                           (game, target)).fetchall()
    if not rows:
        return None, 'missing'
    if len(rows) > 1:
        return None, 'ambiguous'
    if len(re.findall('[ぁ-んァ-ヶ一-龯a-zA-Z0-9]',target)) < 4:
        return None, 'short'
    return rows[0], 'exact'


def candidates(game, lang, text, db=DB):
    if not db.exists() or not key(text):
        return []
    field = {'ja':'j', 'zh':'c'}[lang]
    with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro', uri=True, timeout=.3)) as con:
        return con.execute(f'SELECT ja,zh FROM pairs WHERE game=? AND {field}=? LIMIT 30',
                           (game,key(text))).fetchall()


def remove(game, ja, zh, db=DB):
    with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=rw', uri=True, timeout=.5)) as con, con:
        con.execute('DELETE FROM pairs WHERE game=? AND j=? AND c=?',
                    (game,key(ja),key(zh)))
        return con.total_changes
