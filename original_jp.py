"""Build isolated Japanese runtimes offline. Never swap files in an installation."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile

from launcher_tools import ROOT
import launcher_tools
import compatibility as compat

RUNTIMES = ROOT / "Tools/OriginalJP"
SUMMER = compat.LEGACY["standalone"]
PLUS = compat.LEGACY["license"]
PLUS_NOTICE = compat.GAMES[PLUS]["blocked"]
UNSUPPORTED_SUMMER_SHA256 = compat.GAMES[SUMMER]["rejected"]
SUMMER_NOTICE = compat.GAMES[SUMMER]["reason"]
LE = None
GAMES = {key: item["copy"] for key, item in compat.GAMES.items() if "copy" in item}


def le_exe():
    return LE or launcher_tools.path("locale_emulator")


PROFILE = b"""<LEConfig><Profiles>
<Profile Name="Japanese" Guid="03d4ec23-e58f-4280-9245-aadbc94385ed" MainMenu="false">
<Parameter/><Location>ja-JP</Location><Timezone>Tokyo Standard Time</Timezone>
<RunAsAdmin>false</RunAsAdmin><RedirectRegistry>true</RedirectRegistry>
<IsAdvancedRedirection>false</IsAdvancedRedirection><RunWithSuspend>false</RunWithSuspend>
</Profile></Profiles></LEConfig>"""
LOCAL_SAVE = b"<save>.\\save</save>"
REQUIRED = ("scene.int", "config/startup.xml", "config.int", "fes.int")


def source_dir(gid):
    return ROOT / GAMES[gid][0]


def target(gid):
    isolated = compat.GAMES.get(gid, {}).get("isolated")
    if isolated:
        return RUNTIMES / isolated
    return RUNTIMES / gid / GAMES[gid][1]


def local_startup(data):
    # Only change the active save path in the independent copy, preserving encoding.
    # Three old Chinese distributions kept GBK display labels under a Shift_JIS
    # declaration. Restrict the correction to known complete title/brand fields.
    if b'encoding="Shift_JIS"' in data[:100]:
        for tag, old, new in compat.DATA["labels"]:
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
        raise ValueError("该版本仅支持独立安装")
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
    return all(le_exe().with_name(name).is_file() for name in
               ("LEProc.exe", "LocaleEmulator.dll", "LoaderDll.dll"))


def check(game, *, full=False):
    """Fail closed on missing resources or a mixed/redirected installation."""
    gid = game["id"]
    if reason := compat.profile(game).get("blocked"):
        raise ValueError(reason)
    if gid not in GAMES and gid != SUMMER:
        raise ValueError("未配置日文入口")
    src = target(gid).parent if gid == SUMMER else source_dir(gid)
    exe = target(gid)
    root = exe.parent
    if game.get("launch_type") != "exe" or Path(game.get("workdir") or "") != src:
        raise ValueError("游戏目录与日文配置不符")
    if gid == SUMMER and (Path(game.get("launch_target") or "") != exe
                          or Path(game.get("save_dir") or "") != save_dir(gid, exe)):
        raise ValueError("独立日文版路径不符")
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
