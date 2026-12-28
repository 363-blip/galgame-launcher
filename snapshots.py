"""Local save snapshots. Only operate on dedicated save folders."""
from pathlib import Path
from datetime import datetime
import json
import os
import re
import shutil
import threading

ROOT = Path(__file__).resolve().parent / "backups"
LOCK = threading.RLock()


def stamp():
    return datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def rotate(folder, pattern, count):
    for old in sorted(folder.glob(pattern), reverse=True)[count:]:
        if old.is_file():
            old.unlink()


def save_library(source):
    folder = ROOT / "library"
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, folder / (stamp() + ".json"))
    rotate(folder, "*.json", 30)


def paths(game):
    raw = game.get("save_dir", "")
    work = game.get("workdir", "")
    key = game["id"]
    if not raw or not Path(raw).is_absolute() or not Path(raw).is_dir():
        raise ValueError("请先设置有效的存档目录")
    src = Path(raw).resolve()
    if (not re.fullmatch(r"[\w-]+", key) or len(src.parts) < 3
            or src == ROOT or src in ROOT.parents or ROOT in src.parents
            or (work and (src == Path(work).resolve() or src in Path(work).resolve().parents))
            or (game.get("launch_type") == "ppsspp" and src.name.lower() == "savedata")
            or "全cg" in src.name.lower()):
        raise ValueError("请设置该游戏专用的存档子目录")
    return src, ROOT / "saves" / key


def history(game):
    _, folder = paths(game)
    return sorted([p.parent.name for p in folder.glob("*/source.json")], reverse=True)


def entries(folder):
    total = 0
    files = []
    def fail(exc):
        raise exc
    for base, dirs, names in os.walk(folder, onerror=fail):
        for name in dirs + names:
            f = Path(base) / name
            if getattr(f.lstat(), "st_file_attributes", 0) & 1024:
                raise ValueError("存档包含链接，已停止")
        for name in names:
            f = Path(base) / name
            total += f.stat().st_size
            if total > 268435456 or len(files) >= 5000 or f.suffix.lower() in {".exe",".dll",".bat",".cmd",".ps1",".lnk"}:
                raise ValueError("目录过大或包含程序，请核实存档路径")
            files.append(f.relative_to(folder))
    return files


def snapshot(game, automatic=False):
    with LOCK:
        src, folder = paths(game)
        files = entries(src)
        if not files:
            raise ValueError("存档文件夹为空")
        dest = folder / (stamp() + ("-auto" if automatic else "-manual"))
        dest.mkdir(parents=True)
        for rel in files:
            target = dest / "data" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src / rel, target)
        (dest / "source.json").write_text(json.dumps(str(src)), encoding="utf8")
        if automatic:
            autos = [x for x in history(game) if re.fullmatch(r"\d{8}-\d{6}-\d{6}-auto", x)]
            for old in autos[5:]:
                if (folder / old).resolve().parent == folder:
                    shutil.rmtree(folder / old)
        return dest.name


def restore(game, version):
    with LOCK:
        src, folder = paths(game)
        if version not in history(game) or not re.fullmatch(r"\d{8}-\d{6}-\d{6}-(auto|manual)", version):
            raise ValueError("备份不存在")
        old = folder / version
        if json.loads((old / "source.json").read_text(encoding="utf8")) != str(src):
            raise ValueError("存档位置已变更，不能直接恢复")
        files = entries(old / "data")
        if entries(src):
            snapshot(game)
        for rel in files:
            target = src / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(old / "data" / rel, target)
