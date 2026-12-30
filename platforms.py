"""Platform adapters. Keep launch data separate from the UI and shared services."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
from xml.etree import ElementTree

import launcher_tools
import original_jp


def psp_paths(game):
    target = game.get("launch_target") or ""
    args = game.get("launch_args") or []
    image = Path(target).suffix.lower() in (".iso", ".cso")
    iso = target if image else (args[0] if args else "")
    # Preserve legacy per-entry executable paths until explicitly overridden.
    legacy = Path(target) if target and not image and Path(target).is_file() else None
    return launcher_tools.path("ppsspp", legacy), Path(iso)


def psp_command(game):
    exe, iso = psp_paths(game)
    if not exe.is_file():
        raise ValueError(f"找不到 PPSSPP：{exe}")
    if not iso.is_file() or iso.suffix.lower() not in (".iso", ".cso"):
        raise ValueError("找不到对应的 PSP ISO/CSO 镜像")
    factor = game.get("psp_resolution", 4)
    if not factor:
        return [str(exe), str(iso)]
    folder = launcher_tools.BASE / "ppsspp-config"
    folder.mkdir(exist_ok=True)
    if not re.fullmatch(r"[\w-]+", game["id"]):
        raise ValueError("无效的游戏 ID")
    profile = folder / (game["id"] + ".ini")
    source = exe.parent / "memstick/PSP/SYSTEM/ppsspp.ini"
    ini = next((p.read_text("utf-8-sig") for p in (profile,source) if p.is_file()), "")
    # PPSSPP accepts --config=FILE. Never edit its settings, memstick or save paths.
    section = re.search(r"(?ims)^\[Graphics\][ \t]*\n(.*?)(?=^\[|\Z)", ini)
    if not section:
        ini += f"\n[Graphics]\nInternalResolution = {factor}\n"
    else:
        content = section[1]
        setting = re.compile(r"(?im)^InternalResolution[ \t]*=[ \t]*(\d+)[^\n]*")
        current = setting.search(content)
        if current and "psp_resolution" not in game:
            factor = max(factor, int(current[1]))
        line = f"InternalResolution = {factor}"
        content = setting.sub(line,content) if current else line + "\n" + content
        ini = ini[:section.start(1)] + content + ini[section.end(1):]
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp) / "profile.ini"
        stage.write_text(ini,encoding="utf-8-sig")
        os.replace(stage,profile)
    return [str(exe), "--config=" + str(profile), str(iso)]


def locale_command(exe, args):
    """Use a pre-existing per-app profile or the tool's global Japanese locale."""
    if exe.suffix.lower() != ".exe" or not isinstance(args,list) or not all(isinstance(a,str) for a in args):
        raise ValueError("Locale Emulator 需要 exe 和字符串参数数组")
    le = original_jp.le_exe()
    if not le.is_file():
        raise ValueError(f"找不到 Locale Emulator（LEProc.exe）：{le}")
    profile = exe.with_suffix(exe.suffix + ".le.config")
    if profile.is_file():
        options = ["-run"]
    else:
        if profile.exists() or exe.is_relative_to(original_jp.RUNTIMES.resolve()):
            raise ValueError("LE 配置异常或独立副本缺少专用配置")
        try:
            profiles = ElementTree.parse(le.with_name("LEConfig.xml")).iter("Profile")
            guid = next(p.get("Guid") for p in profiles if
                        p.findtext("Location","").strip().lower()=="ja-jp" and
                        not p.findtext("Parameter","").strip() and
                        all(p.findtext(k,"").strip().lower()!="true"
                            for k in ("RunAsAdmin","RunWithSuspend")) and
                        re.fullmatch(r"[0-9a-fA-F-]{36}",p.get("Guid","")))
        except (OSError, ElementTree.ParseError, StopIteration) as exc:
            raise ValueError("请在 LE 配置中添加普通权限、无额外参数的日区配置") from exc
        options = ["-runas",guid]
    return [str(le), *options, str(exe), *(subprocess.list2cmdline([a]) for a in args)]


def steam_libraries():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            root = Path(winreg.QueryValueEx(key, "SteamPath")[0])
    except OSError:
        return []
    roots = [root]
    try:
        data = (root / "steamapps/libraryfolders.vdf").read_text("utf-8-sig", errors="replace")
        roots.extend(Path(v.replace("\\\\", "\\")) for v in re.findall(r'"path"\s+"([^"]+)"', data))
    except OSError:
        pass
    return list(dict.fromkeys(lib / "steamapps" for lib in roots if lib.is_absolute()))


def steam_items(appid=None):
    if appid is not None and not re.fullmatch(r"[1-9][0-9]{0,9}", str(appid)):
        raise ValueError("Steam 需要数字 AppID")
    for lib in steam_libraries():
        for manifest in lib.glob(f"appmanifest_{appid or '*'}.acf"):
            try:
                data = manifest.read_text("utf-8-sig", errors="replace")
                fields = dict(re.findall(r'"(appid|name|installdir)"\s+"([^"]+)"', data))
                key = fields["appid"]
                folder = fields["installdir"]
                if (not re.fullmatch(r"[1-9][0-9]{0,9}", key)
                        or manifest.stem != "appmanifest_" + key
                        or Path(folder).name != folder or folder in (".", "..") or ":" in folder):
                    continue
                path = lib / "common" / folder
                if path.is_dir():
                    yield dict(title=fields.get("name", folder), workdir=str(path), platform="Steam",
                               launch_type="steam", launch_target=key, source="steam")
            except (KeyError, OSError, ValueError):
                continue


def steam_folder(appid):
    return next((g["workdir"] for g in steam_items(appid)), "")


def steam_target(game):
    appid = str(game.get("launch_target",""))
    if not re.fullmatch(r"[1-9][0-9]{0,9}",appid):
        raise ValueError("Steam 需要数字 AppID")
    folder = game.get("workdir") or steam_folder(appid)
    if folder and (not Path(folder).is_absolute() or not Path(folder).is_dir() or not Path(folder).name):
        folder = ""
    exe = game.get("steam_exe")
    if exe:
        path = (Path(folder)/exe).resolve()
        if not folder or not path.is_relative_to(Path(folder).resolve()) or path.suffix.lower()!=".exe" or not path.is_file():
            raise ValueError("steam_exe 必须是安装目录中的游戏程序")
        return folder, path
    return folder, None
