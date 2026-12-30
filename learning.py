"""Game-specific window matching and offline vocabulary."""
from pathlib import Path
import re
import sqlite3
import original_jp
from datetime import datetime

HERE = Path(__file__).resolve().parent
import compatibility as compat
SENREN = compat.LEGACY["keys"]
PROFILES = {k: tuple(p["study"]) for k,p in compat.GAMES.items() if "study" in p}
SPEAKERS = {k:{n:tuple(t) for n,t in p["speakers"].items()}
            for k,p in compat.GAMES.items() if "speakers" in p}
_NAME_ALIASES = {k:p["aliases"] for k,p in compat.GAMES.items() if "aliases" in p}
_HEADER = re.compile(r"^([【〔\[［〖（])([^】〕\]］〗\r\n]{1,24})([】〕\]］〗])(?=$|[「『“])")
_ROLE = re.compile(r"^(母親|母亲|母)([・·･•．.、:：]?)(.+)$")


def speaker_header(game, value):
    """Return a corrected first-line header and its tokens, or None."""
    names = SPEAKERS.get(game)
    if not names:
        return None
    header = _HEADER.match(value)
    if not header:
        return None
    raw = header.group(2)
    name = "".join(raw.split())
    role = _ROLE.fullmatch(name)
    if role:
        name = role.group(3)
    name = _NAME_ALIASES.get(game, {}).get(name, name)
    if name not in names or (role and name != compat.GAMES[game].get("mother")):
        return None
    prefix = role.group(1) + (role.group(2) or "・") if role else ""
    tokens = [role.group(1), name] if role else [name]
    return f"【{prefix}{name}】", tokens, value[header.end():]


def targets(games, profiles=None):
    """Route by absolute executable path. A shared path cannot identify a game."""
    registry = PROFILES if profiles is None else profiles
    result = {}
    for game in games:
        gid = game["id"]
        if gid not in registry:
            continue
        folder = Path(game.get("workdir") or "")
        files = {folder / name for name in registry[gid][1].split("|") if name}
        if gid in original_jp.GAMES and folder == original_jp.source_dir(gid):
            jp = original_jp.target(gid)
            if jp.name.lower() in {p.name.lower() for p in files}:
                files.add(jp)
        if profiles is None or compat.is_psp(game):
            files.add(Path(game.get("launch_target") or ""))
        for file in files:
            if file.is_absolute() and file.suffix.lower() == ".exe":
                if result.setdefault(file,gid)!=gid:
                    result[file]=None
    return {path:gid for path,gid in result.items() if gid}


def remember(word, reading, meaning, sentence, game, db=HERE/"vocabulary.sqlite3"):
    value = word.strip()
    if not value or len(value)>64:
        raise ValueError("请先悬停或选中一个词。")
    con = sqlite3.connect(db)
    try:
        with con:
            con.execute("""CREATE TABLE IF NOT EXISTS words (
                term TEXT PRIMARY KEY, reading TEXT, meaning TEXT, example TEXT,
                game TEXT, added TEXT)""")
            con.execute("INSERT OR IGNORE INTO words VALUES (?,?,?,?,?,?)",
                        (value,reading,meaning,sentence[:400],game,datetime.now().isoformat(timespec="seconds")))
            return con.total_changes > 0
    finally:
        con.close()


def vocabulary(db=HERE/"vocabulary.sqlite3"):
    if not db.exists():
        return []
    con=sqlite3.connect(db)
    try:
        return con.execute("SELECT * FROM words ORDER BY rowid DESC").fetchall()
    finally:
        con.close()



# Clipboard is an untrusted external text source. These filters deliberately do
# not rewrite dialogue, collapse repeated syllables, or attempt translation.
_CLIP_NOISE = re.compile(
    r'(?i)^(?:https?://|file://|[a-z]:[\\/]|\\\\|'
    r'(?:save|load|auto|skip|backlog|menu|config|保存|读取|设置|菜单|自动|快进|'
    r'セーブ|ロード|スキップ|バックログ|オート)(?:\s+\d+)?$|'
    r'(?:textractor|lunatranslator|debug|error|warning|hook)(?:\s|:)|'
    r'(?:voice|scene|line)\s*=|[<{\[]/?(?:html|script|div)\b)')


def clipboard_text(raw, lang):
    if not isinstance(raw,str) or len(raw)>4096 or '\0' in raw or '\ufffd' in raw:
        return ''
    lines=[]
    for value in raw.splitlines():
        value=value.strip().lstrip('\ufeff')
        if not value or _CLIP_NOISE.match(value):
            continue
        if not re.search(r'[ぁ-んァ-ヶ一-龯々]',value):
            continue
        if lang=='zh' and not re.search('[一-龯]',value):
            continue
        if not lines or lines[-1]!=value:
            lines.append(value)
    text='\n'.join(lines)
    return text if len(text)<=1000 and len(lines)<=12 else ''


class ClipboardChannel:
    """Poll sequence metadata. Only read text for a stable eligible foreground."""
    def __init__(self, configs, sequence, foreground, identify, read, emit, clock):
        self.enabled={gid:c for gid,c in configs.items()
                      if c.get('source')=='clipboard' and c.get('mode')!='off'}
        self.sequence=sequence
        self.foreground=foreground
        self.identify=identify
        self.read=read
        self.emit=emit
        self.clock=clock
        self.reset()

    def reset(self):
        self.snapshot=self.pending=self.last=None

    def tick(self, busy=False):
        if not self.enabled:
            return
        hwnd=self.foreground()
        seq=self.sequence()
        previous=self.snapshot
        self.snapshot=(hwnd,seq)
        if not seq or not hwnd or previous is None or hwnd!=previous[0] or busy:
            self.pending=self.last=None
            return
        if seq!=previous[1]:
            self.pending=None
            source=self.identify(hwnd)
            cfg=self.enabled.get(source[0]) if source else None
            if cfg and self.foreground()==hwnd:
                self.pending=(source,cfg['clipboard_lang'],self.clock()+cfg['debounce_ms']/1000)
            return
        if not self.pending or self.clock()<self.pending[2]:
            return
        source,lang,_=self.pending
        self.pending=None
        if (self.identify(hwnd)!=source or self.foreground()!=hwnd or self.sequence()!=seq):
            return
        raw=self.read()
        if (self.foreground()!=hwnd or self.sequence()!=seq or self.identify(hwnd)!=source):
            return
        value=clipboard_text(raw,lang)
        if not value or self.last==(source,lang,value):
            return
        self.emit(source,lang,value)
        self.last=(source,lang,value)
