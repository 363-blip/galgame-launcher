"""Build isolated Japanese runtimes offline. Never swap files in an installation."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile

ROOT = Path(r"E:\Galgame")
RUNTIMES = ROOT / "Tools/OriginalJP"
SUMMER = "summer_pockets_rb_jp"
PLUS = "amakano_2_plus"
PLUS_NOTICE = "日文版需正版 SoftDenchi 运行库及有效授权，当前入口已停用"
# This local engine references an unauthorized loader. The isolated copy did not
# reach a game window. Never copy the loader or redirect to the patched install.
UNSUPPORTED_SUMMER_SHA256 = "859b4feee5e01fc156a3279153c70e12618458ff056c072e5c4b296fdcb329e5"
SUMMER_NOTICE = "当前日文引擎依赖非原版组件，请提供独立正版日文程序和配套资源"
PLUS_FOLDER = Path("amakano_2_plus_jp/アマカノ2+ ボイス特典付き限定版/アマカノ2+")
LE = ROOT / "Tools/LocaleEmulator/LEProc.exe"
# Folder, original executable, known translation overlays (including older patches).
GAMES = {
    "amakano_1_plus": ("02_甜蜜女友1+", "amakanoPlus.exe", {0, 8, 9}),
    "amakano_ss": ("03_甜蜜女友 SS", "amakano2s.exe", {4, 8, 9}),
    "amakano_ss_plus": ("04_甜蜜女友 SS+", "amakano2SPlus.exe", {7, 8, 9}),
    "amakano_2": ("甜蜜女友2", "cs2.exe", set()),
    "amakano_2_plus": ("甜蜜女友2+", "cs2.exe", set()),
}
PROFILE = b"""<LEConfig><Profiles>
<Profile Name="Japanese" Guid="03d4ec23-e58f-4280-9245-aadbc94385ed" MainMenu="false">
<Parameter/><Location>ja-JP</Location><Timezone>Tokyo Standard Time</Timezone>
<RunAsAdmin>false</RunAsAdmin><RedirectRegistry>true</RedirectRegistry>
<IsAdvancedRedirection>false</IsAdvancedRedirection><RunWithSuspend>false</RunWithSuspend>
</Profile></Profiles></LEConfig>"""
LOCAL_SAVE = b"<save>.\\save</save>"
REQUIRED = ("scene.int", "config/startup.xml", "config.int", "fes.int")


def source_dir(gid):
    return ROOT / "甜蜜女友 (Amakano)" / GAMES[gid][0]


def target(gid):
    if gid == PLUS:
        return RUNTIMES / PLUS_FOLDER / "cs2.exe"
    if gid == SUMMER:
        return RUNTIMES / SUMMER / "SiglusEngine.exe"
    return RUNTIMES / gid / GAMES[gid][1]


def local_startup(data):
    # Only change the active save path in the independent copy, preserving encoding.
    # Three old Chinese distributions kept GBK display labels under a Shift_JIS
    # declaration. Restrict the correction to known complete title/brand fields.
    if b'encoding="Shift_JIS"' in data[:100]:
        for old, new in (("甜蜜女友Second Season", "アマカノ ～Second Season～"),
                         ("甜蜜女友Second Season＋", "アマカノ ～Second Season～＋"),
                         ("甜蜜女友+", "アマカノ＋"), ("海豹社软件", "あざらしそふと")):
            tag = "brand" if old == "海豹社软件" else "title"
            data = data.replace(f"<{tag}>{old}</{tag}>".encode("gbk"),
                                f"<{tag}>{new}</{tag}>".encode("cp932"))
    active = re.sub(rb"<!--.*?-->", b"", data, flags=re.S)
    paths = re.findall(rb"<save>.*?</save>", active, re.S)
    if paths == [LOCAL_SAVE]:
        return data
    external = b"<save>%USERPROFILE%\\%brand%\\%title%</save>"
    if paths != [external] or data.count(external) != 1:
        raise ValueError("无法确认独立存档路径")
    return data.replace(external, LOCAL_SAVE)


def assets(gid):
    src = source_dir(gid)
    _, exe, overlays = GAMES[gid]
    yield src / exe
    for path in src.glob("*.int"):
        match = re.fullmatch(r"update(\d+)\.int", path.name, re.I)
        if match and int(match[1]) in overlays:
            continue
        # Inspect only the public KIF marker. Never extract or decrypt the script.
        with path.open("rb") as stream:
            header = stream.read(20)
        if header[:4] != b"KIF\0" or header[8:] != b"__key__.dat\0":
            raise ValueError(f"未识别的资源，停止准备：{path.name}")
        yield path
    for name in ("boot.dfn", "boot.hg3", "image.lst", "icon.ico", "banner.bmp",
                 "cs2conf.dll", "cs2confx.dll", "emotedriver.dll", "OpenJTalk.dll",
                 "key.dat", "config/startup.xml", "config/soundconf.xml",
                 "config/OpenJTalkTable.xml"):
        if (src / name).is_file():
            yield src / name
    for pattern in ("cursor/*.cur", "ptclpi/*.ppi", "dic/*.dic", "dic/*.bin",
                    "htvoice/**/*.htsvoice"):
        yield from src.glob(pattern)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare(gid):
    if gid == PLUS:
        raise ValueError("2+ 仅使用单独解压的原版资源")
    src, dest = source_dir(gid), target(gid).parent
    if dest.exists():
        raise FileExistsError(f"拒绝覆盖已有目录：{dest}")
    files = list(assets(gid))
    if not all((src / name).is_file() for name in (*REQUIRED, target(gid).name)):
        raise FileNotFoundError("缺少原版程序或资源")
    RUNTIMES.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(RUNTIMES).free < sum(p.stat().st_size for p in files) + 2**30:
        raise OSError("空间不足")
    with tempfile.TemporaryDirectory(dir=RUNTIMES) as tmp:
        stage = Path(tmp) / gid
        (stage / "save").mkdir(parents=True)
        manifest = {}
        for path in files:
            rel = path.relative_to(src)
            out = stage / rel
            out.parent.mkdir(exist_ok=True, parents=True)
            if rel == Path("config/startup.xml"):
                out.write_bytes(local_startup(path.read_bytes()))
            else:
                shutil.copy2(path, out)
            if out.stat().st_size != path.stat().st_size and out.name != "startup.xml":
                raise OSError(f"复制不完整：{rel}")
            manifest[rel.as_posix()] = out.stat().st_size
        exe = stage / target(gid).name
        if digest(exe) != digest(src / exe.name):
            raise OSError("启动文件校验失败")
        exe.with_suffix(".exe.le.config").write_bytes(PROFILE)
        (stage / "runtime.json").write_text(json.dumps({
            "sizes": manifest, "exe_sha256": digest(exe),
        }), encoding="utf-8")
        stage.rename(dest)
    return len(files), sum(manifest.values())


def le_ready():
    return all(LE.with_name(name).is_file() for name in
               ("LEProc.exe", "LocaleEmulator.dll", "LoaderDll.dll"))


def check(game, *, full=False):
    """Fail closed on missing resources or a mixed/redirected installation."""
    gid = game["id"]
    if gid == PLUS:
        # Gate both launch paths before touching the separately owned installation.
        raise ValueError(PLUS_NOTICE)
    if gid == "amakano_1":
        raise ValueError("1 PE 的 scene.int 已被中文脚本替换")
    if gid not in GAMES and gid != SUMMER:
        raise ValueError("未配置日文入口")
    src = target(gid).parent if gid == SUMMER else source_dir(gid)
    exe = target(gid)
    root = exe.parent
    if game.get("launch_type") != "exe" or Path(game.get("workdir") or "") != src:
        raise ValueError("游戏目录与日文配置不符")
    if gid == SUMMER and (Path(game.get("launch_target") or "") != exe
                          or Path(game.get("save_dir") or "") != save_dir(gid, exe)):
        raise ValueError("夏日口袋原版路径不符")
    if gid != SUMMER and not (src / exe.name).is_file():
        raise ValueError(f"缺少独立原版程序 {exe.name}")
    if not le_ready():
        raise ValueError("缺少 Locale Emulator 或配套 DLL")
    if not exe.is_file() or not (root / "runtime.json").is_file():
        raise ValueError("尚未准备独立日文副本")
    if gid == SUMMER and exe.stat().st_size == 26207256 and digest(exe) == UNSUPPORTED_SUMMER_SHA256:
        raise ValueError(SUMMER_NOTICE)
    required = ("Gameexe.dat",) if gid == SUMMER else REQUIRED
    if (not all((root / name).is_file() for name in required)
            or not exe.with_suffix(".exe.le.config").is_file()):
        raise ValueError("缺少日文资源或专用日区配置")
    save = save_dir(gid, exe)
    if (exe.resolve() != exe or save.resolve() != save
            or not save.is_dir() or (root / "config").resolve() != root / "config"):
        raise ValueError("日文副本或存档目录异常")
    if full:
        manifest = json.loads((root / "runtime.json").read_text("utf-8"))
        sizes = manifest["sizes"]
        startup = LOCAL_SAVE if gid == SUMMER else (root / "config/startup.xml").read_bytes()
        if (not all(name in sizes for name in (*required, exe.name))
                or any(Path(f).anchor or ".." in Path(f).parts
                       or (root / f).stat().st_size != n for f, n in sizes.items())
                or digest(exe) != manifest["exe_sha256"]
                or startup != local_startup(startup)
                or exe.with_suffix(".exe.le.config").read_bytes() != PROFILE
                or any((p.suffix.lower() == ".exe" and p != exe)
                       or p.name.lower() == "winmm.dll"
                       or (p.suffix.lower() == ".dll" and p.name not in sizes) or
                       (p.suffix.lower() == ".int" and p.name not in sizes)
                       for p in root.iterdir())):
            raise ValueError("日文副本不完整或混入补丁")
    return exe


def save_dir(gid, exe):
    return exe.parent / ("savedata" if gid == SUMMER else "save")


def status(game):
    try:
        exe = check(game)
        return dict(ready=True, exe=exe.name, reason="",
                    notice="", save_dir=str(save_dir(game["id"], exe)),
                    study_preset=dict(mode="pairs", jp_key="J", zh_key="C",
                                      source="clipboard", clipboard_lang="ja"))
    except (ValueError, OSError) as exc:
        return dict(ready=False, reason=str(exc))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("games", nargs="+", choices=GAMES)
    for game_id in parser.parse_args().games:
        print(game_id, prepare(game_id), flush=True)
