"""Game-specific window matching and offline vocabulary."""
from pathlib import Path
import re
import sqlite3
import original_jp
from datetime import datetime

HERE = Path(__file__).resolve().parent
SENREN = "steam_1144400"
NATIVE = "原生中日文 · 同句切换键待验证。请用游戏的语言设置切换。"
PATCH = "原版与汉化入口分开。读中文后可匹配本地对照，未确认原版能显示日文。"
# A profile names real game processes only. Never fall back to the desktop.
PROFILES = {
    SENREN: ("千恋＊万花", "SenrenBanka.exe", "同一句按 J 看日文、C 看中文。按键前先切回游戏。"),
    "steam_1277930": ("RIDDLE JOKER", "RiddleJoker.exe", NATIVE),
    "steam_1829980": ("星光咖啡馆与死神之蝶", "CafeStella.exe", NATIVE),
    "steam_2458530": ("魔女的夜宴 FHD", "SabbatOfTheWitch.exe", NATIVE),
    "amakano_1": ("甜蜜女友 1 PE", "amakanoPE.exe", "当前脚本为中文，仅支持本地对照。"),
    "amakano_1_plus": ("甜蜜女友 1+", "amakanoPlus.exe", PATCH),
    "amakano_ss": ("甜蜜女友 SS", "amakano2s.exe", PATCH),
    "amakano_ss_plus": ("甜蜜女友 SS+", "amakano2SPlus.exe", PATCH),
    "amakano_2": ("甜蜜女友 2", "cs2.exe", "当前缺独立日文程序，支持中文查词和本地对照。"),
    "amakano_2_plus": ("甜蜜女友 2+", "cs2.exe|cs2_Crack.exe", "支持两种程序的画面识别和本地对照，日文显示待验证。"),
    "steam_1230140": ("ATRI -My Dear Moments-", "ATRI-MyDearMoments-.exe", "用游戏语言设置切换，支持本地对照。快捷键待实测。"),
    "steam_1388880": ("心跳文学部 Plus!", "Doki Doki Literature Club Plus.exe", "读取当前语言对白，支持本地对照。游戏内切换待实测。"),
    "summer_pockets_rb": ("Summer Pockets RB", "SiglusEngine.exe", "当前为 Scene.chs 汉化版。支持画面查词与本地对照。未确认配套日文。"),
    "amagami_psp": ("圣诞之吻 PSP", "PPSSPPWindows.exe", "只读 ULJS00339 运行画面。当前镜像是否保留日文尚未确认。"),
}


# Names are scoped to one game. A blank reading means it hasn't been verified.
SPEAKERS = {
    SENREN: {
        "将臣": ("まさおみ", "有地将臣，主人公"),
        "都子": ("", "人名，将臣的母亲"),
        "芳乃": ("よしの", "人名，朝武芳乃"),
        "茉子": ("まこ", "人名，常陸茉子"),
        "小春": ("こはる", "人名，鞍馬小春"),
        "芦花": ("ろか", "人名，馬庭芦花"),
        "ムラサメ": ("むらさめ", "人名，丛雨"),
        "レナ": ("れな", "人名，蕾娜"),
    }
}
# Explicit confusions only. Never fuzzy-match arbitrary words or dialogue.
_NAME_ALIASES = {
    SENREN: {
        "都5": "都子", "都５": "都子", "都孑": "都子",
        "茉5": "茉子", "茉５": "茉子", "茉孑": "茉子",
        "苿子": "茉子", "芳ノ": "芳乃", "汚乃": "芳乃",
    }
}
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
    if name not in names or (role and name != "都子"):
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
        if profiles is None or gid=="amagami_psp":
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
