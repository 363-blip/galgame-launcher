"""Resolve portable tool locations without changing PATH, registry or games."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
CONFIG = BASE / 'launcher-tools.json'
NAMES = {
    'magpie': ('Magpie', 'Magpie.exe'),
    'megulit': ('MeguLit', 'MeguLit.exe'),
    'locale_emulator': ('LocaleEmulator', 'LEProc.exe'),
    'ppsspp': ('PPSSPP', 'PPSSPPWindows64.exe', 'PPSSPPWindows.exe'),
}
INFO = {
    'magpie': ('Magpie', '将窗口化游戏全屏放大，提供多档超分效果。', 'Blinue/Magpie'),
    'megulit': ('MeguLit', '同步游戏库、启动阅读层并统计收藏的日语生词。', 'ilynthn/MeguLit'),
    'locale_emulator': ('Locale Emulator', '按日语区域设置启动本地游戏。', 'xupefei/Locale-Emulator'),
    'ppsspp': ('PPSSPP', '运行 PSP 镜像并调整游戏内部分辨率。', 'hrydgard/ppsspp'),
}
LOCK = threading.RLock()


def read():
    with LOCK:
        if not CONFIG.exists():
            return {}
        data = json.loads(CONFIG.read_text('utf-8-sig'))
        if not isinstance(data, dict) or data.get('version') != 1:
            raise ValueError('launcher-tools.json 版本无效')
        tools = data.get('tools')
        if not isinstance(tools, dict) or tools.keys() - NAMES.keys():
            raise ValueError('工具配置字段无效')
        for key, raw in tools.items():
            expand(key, raw)
        return tools


def expand(key, raw):
    if not isinstance(raw, str) or not raw.strip() or any(ord(c) < 32 for c in raw):
        raise ValueError(f'{key} 需要本地目录或程序路径')
    p = Path(os.path.expandvars(raw.strip())).expanduser()
    if p.drive.startswith('\\\\') or (p.anchor and not p.is_absolute()):
        raise ValueError('请使用本地完整路径或相对路径')
    p = (BASE / p).resolve()
    names = NAMES[key][1:]
    if p.suffix.lower() == '.exe':
        if p.name.lower() not in {n.lower() for n in names}:
            raise ValueError(f'{key} 需要 {" 或 ".join(names)}')
        return p
    return next((p / n for n in names if (p / n).is_file()), p / names[0])


def discover(key):
    folder, *names = NAMES[key]
    roots = [ROOT / 'Tools', BASE / 'Tools', BASE, ROOT]
    for env in ('LOCALAPPDATA', 'ProgramFiles', 'ProgramFiles(x86)'):
        if os.getenv(env):
            home = Path(os.environ[env])
            roots.extend((home / 'Programs', home))
    for parent in roots:
        for name in names:
            exe = parent / folder / name
            if exe.is_file():
                return exe
    for name in names:
        found = shutil.which(name)
        if found and Path(found).is_absolute():
            return Path(found)
    return roots[0] / folder / names[0]


def path(key, default=None):
    raw = read().get(key)
    if raw:
        return expand(key, raw)
    if default is not None and Path(default).is_file():
        return Path(default)
    return discover(key)


def describe():
    config = read()
    result = {}
    for key in NAMES:
        raw = config.get(key)
        detected = discover(key)
        exe = expand(key, raw) if raw else detected
        name, description, repo = INFO[key]
        available = exe.is_file()
        source = ("custom" if raw else "auto") if available else "missing"
        labels = {"auto": "已自动检测", "custom": "自定义路径可用",
                  "missing": "自定义路径失效" if raw else "未检测到"}
        result[key] = dict(configured=raw, path=str(exe), available=available, source=source,
                           detected_path=str(detected) if detected.is_file() else None,
                           display_name=name, description=description, status_label=labels[source],
                           download_url=f"https://github.com/{repo}/releases")
    return result


def update(body):
    if not isinstance(body, dict) or set(body) != {'tools'} or not isinstance(body['tools'], dict):
        raise ValueError('需要 tools 对象')
    changes = body['tools']
    if not changes or changes.keys() - NAMES.keys():
        raise ValueError('缺少工具名称或含未知工具')
    with LOCK:
        config = read()
        for key, raw in changes.items():
            if raw is None:
                config.pop(key, None)
                continue
            exe = expand(key, raw)
            if not exe.is_file():
                raise ValueError(f'未找到 {key} 程序 {exe.name}')
            try:
                config[key] = os.path.relpath(exe, BASE) if exe.is_relative_to(ROOT) else str(exe)
            except ValueError:
                config[key] = str(exe)
        with tempfile.TemporaryDirectory(dir=CONFIG.parent) as tmp:
            stage = Path(tmp) / CONFIG.name
            stage.write_text(json.dumps(dict(version=1, tools=config), ensure_ascii=False, indent=2), 'utf8')
            os.replace(stage, CONFIG)
        return describe()


def launch_directory(game, previous=None):
    """Resolve local EXE directories lexically, without probing or rewriting the library."""
    folder = game.get("workdir", "")
    if game.get("launch_type", "exe") not in ("exe", "folder_auto"):
        return folder
    target = Path(os.path.normpath(game.get("launch_target") or ""))
    if not target.is_absolute() or target.suffix.lower() != ".exe":
        return folder
    # A configured game root may intentionally contain a bin/ subdirectory.
    # On edit, an unchanged default directory follows the old EXE even into bin/.
    root = Path(os.path.normpath(folder or ""))
    if previous and root == Path(previous.get("workdir") or ""):
        old = Path(previous.get("launch_target") or "")
        if old != target and root == old.parent:
            return str(target.parent)
    return folder if target.parent.is_relative_to(root) else str(target.parent)


def read_library(file):
    file = Path(file)
    if not file.exists():
        return []
    games = json.loads(file.read_text("utf-8-sig"))
    if not isinstance(games, list) or not all(
            isinstance(g, dict) and isinstance(g.get("id"), str) and g["id"] for g in games):
        raise ValueError("games.json 需要含有效 id 的游戏数组")
    return games
