"""Offline SPRB 2.0 + annotated v1 installer. Never launch a game or run patch scripts."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import zipfile

ROOT = Path(r"E:\Galgame")
SOURCE = ROOT / "Summer Pockets REFLECTION BLUE"
PACKAGE = ROOT / "夏日纯臻汉化组V2.0最终版汉化补丁"
V2 = PACKAGE / PACKAGE.name
ZIP = ROOT / "Summer Pockets Reflection Blue 中日双语补丁/SPRB_中日双语补丁_v1_注音版.zip"
DEST = ROOT / "Tools/SPRB_Bilingual_v2"
BACKUP = ROOT / "_补丁与压缩包备份"
MANIFEST = BACKUP / "SPRB_backup_before_bilingual_v1.sha256.json"
ID = "summer_pockets_rb_bilingual_v2"
ENGINE = "SiglusEngineGBK.exe"
ENGINE_SHA = "ad5aef5edddf81f72ac854a5e076accc74e05a865370b290201b2465f5aecc46"
BASE = {
    "Scene.gbk": "ecd0c207034bce42fe52b50a9be4c4105816e0d4617e8e0040985c5556ca2316",
    "Gameexe.gbk": "ae6e379a62b863f0f0651c3988f10f971788e979fe05d2a4dd5df304530a2619",
}
ANNOTATED = {
    "Scene.gbk": "cd47bb6466392c45f640dcab35db2a66ebb57bc29702481f362106e2c5913c4c",
    "Gameexe.gbk": "aeb9058227c407a513ec6570ffa9be870e4b96c48cff8e77438b95941fc84743",
}
ASSETS = {
    "bgm": {".owp"}, "g00": {".g00"}, "gan": {".gan"}, "koe": {".ovk"},
    "mov": {".omv", ".wmv"}, "wav": {".ogg", ".wav"},
    "dat": {".dbs", ".cgm", ".tcr", ".ttf"},
}


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def shared_asset(rel):
    # Exclude all 1.04-specific filenames from the two bundled sprbcn archives.
    return (len(rel.parts) == 2 and rel.suffix.lower() in ASSETS.get(rel.parts[0], ())
            and not re.search(r"^cn_|_cn", rel.name, re.I))


def verify_runtime(folder):
    save = folder / "savedata"
    if not save.is_dir() or save.resolve() != save.absolute():
        raise ValueError("双语版独立存档目录异常")
    for name, expected in {ENGINE: ENGINE_SHA, **ANNOTATED}.items():
        path = folder / name
        if not path.is_file() or path.stat().st_nlink != 1 or sha(path) != expected:
            raise ValueError(f"双语注音版文件缺失或版本不符：{name}")
    for name, expected in BASE.items():
        backup = folder / (name + ".orig.bak")
        if not backup.is_file() or backup.stat().st_nlink != 1 or sha(backup) != expected:
            raise ValueError(f"2.0 回滚文件异常：{name}")


def assemble(stage, resources, package, archive):
    """Populate a new, empty staging directory. Never write through a hard link."""
    linked = size = 0
    for rel, expected in resources.items():
        source, out = SOURCE / rel, stage / rel
        if source.resolve() != source.absolute() or sha(source) != expected:
            raise ValueError(f"原版资源与备份清单不符：{rel}")
        out.parent.mkdir(parents=True, exist_ok=True)
        if shared_asset(rel):
            os.link(source, out)
            if not out.samefile(source):
                raise OSError(f"硬链接核验失败：{rel}")
            linked += 1
            size += out.stat().st_size
        else:
            shutil.copy2(source, out)
            if sha(out) != expected:
                raise ValueError(f"复制校验失败：{rel}")

    for path in package:
        rel = path.relative_to(V2)
        out = stage / rel
        if rel.as_posix() in BASE:
            out = stage / (rel.name + ".orig.bak")
        if out.exists() or path.resolve() != path.absolute():
            raise ValueError(f"补丁路径冲突：{rel}")
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, out)
        if sha(path) != sha(out):
            raise ValueError(f"补丁复制校验失败：{rel}")

    for name in ANNOTATED:
        with archive.open(name) as src, (stage / name).open("xb") as dst:
            shutil.copyfileobj(src, dst)
    (stage / "savedata").mkdir()
    verify_runtime(stage)
    return linked, size


def build():
    if DEST.exists() or DEST.parent.resolve() != DEST.parent:
        raise FileExistsError("目标已存在或重定向，拒绝覆盖")
    if sha(MANIFEST) != "6a7779c2d6c8e8f94c1b656632535af75091ae2cc83504c67f70be8ee30e927f":
        raise ValueError("1.04 备份清单不匹配")
    resources = {Path(n): h for n, h in json.loads(MANIFEST.read_text("utf8")).items()
                 if shared_asset(Path(n)) or n in {"Gameexe.dat", "SummerPocketsRB.ico"}}
    for name, expected in {ENGINE: ENGINE_SHA, **BASE}.items():
        if sha(V2 / name) != expected:
            raise ValueError(f"2.0 版本不匹配：{name}")
    package = [p for p in V2.rglob("*") if p.is_file()]
    if len(package) != 362 or not all((V2 / n).is_file() for n in
            ("dat/KaiGenSP.ttf", "dat/QingYuanSP.ttf", "SiglusEngine.exe")):
        raise ValueError("2.0 补丁不完整")
    if sha(ZIP) != "ce06f4da561efe7f0b166d2d439d084998b7655186b2bad762eb1dbef015ac84":
        raise ValueError("注音版 ZIP 不匹配")
    with zipfile.ZipFile(ZIP, metadata_encoding="gb18030") as archive:
        if archive.testzip() is not None:
            raise ValueError("注音版 ZIP 校验失败")
        with tempfile.TemporaryDirectory(dir=DEST.parent) as tmp:
            stage = Path(tmp) / DEST.name
            stage.mkdir()
            result = assemble(stage, resources, package, archive)
            stage.rename(DEST)
            return result
