import snapshots
import scaling
import megulit
import original_jp
import sprb_bilingual
import launcher_tools
import compatibility
import platforms
import catalog
import study_stats
import dedupe
# Study is optional. A damaged helper must never prevent a game launch.
try:
    from learning import PROFILES
except Exception:
    PROFILES = {}
import ctypes
import ctypes.wintypes
import io
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from datetime import datetime
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Keep network and image libraries out of the normal launch path.
def optional_requests():
    try:
        import requests
        return requests
    except ImportError:
        return None


def optional_image():
    try:
        from PIL import Image
        return Image
    except ImportError:
        return None


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
GAMES_FILE = os.path.join(BASE_DIR, "games.json")
COVERS_DIR = os.path.join(BASE_DIR, "covers")
HEROES_DIR = os.path.join(BASE_DIR, "heroes")
GALGAME_ROOT = str(launcher_tools.ROOT)
DEFAULT_PORT = 19845

os.makedirs(COVERS_DIR, exist_ok=True)
os.makedirs(HEROES_DIR, exist_ok=True)

DATA_LOCK = threading.RLock()
ACTIVE = set()
COOLDOWN = {}
MEGULIT = None


def reader_exe():
    return MEGULIT or launcher_tools.path("megulit")


SCALING_MODES = ("inherit", "quality", "lite", "simple", "off")


def validate_scaling(body):
    if body.get("scaling_mode", "inherit") not in SCALING_MODES:
        raise ValueError("scaling_mode 必须是 inherit、quality、lite、simple 或 off")


def launch_scaling(body, game):
    # Older clients always send the toolbar value in scaling.
    if game.get("launch_type") == "ppsspp":
        return "off"
    for mode in (body.get("scaling_mode"), game.get("scaling_mode")):
        if mode in SCALING_MODES and mode != "inherit":
            return mode
    return body.get("scaling", "quality" if body.get("with_megulit") else "off") or "off"


def validate_launch_options(body):
    validate_scaling(body)
    if "launch_type" in body and body["launch_type"] not in ("steam","exe","folder_auto","ppsspp"):
        raise ValueError("启动类型无效")
    args = body.get("launch_args", [])
    if not isinstance(args, list) or not all(isinstance(a,str) for a in args):
        raise ValueError("launch_args 需要字符串数组")
    factor = body.get("psp_resolution", 4)
    if type(factor) is not int or not 0 <= factor <= 10:
        raise ValueError("psp_resolution 需要 0 到 10 的整数")
    for key in ("steam_exe","workdir","launch_target","save_dir","psp_id"):
        if key in body and not isinstance(body[key],str):
            raise ValueError(key + " 需要字符串")
    mid = body.get("megulit_game_id")
    if mid is not None and (not isinstance(mid, str) or not re.fullmatch(r"[\w.:-]{1,160}", mid)):
        raise ValueError("megulit_game_id 需要有效 ID 或 null")
    if body.get("psp_id") and not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", body["psp_id"]):
        raise ValueError("psp_id 格式无效")
    if type(body.get("use_locale_emulator", False)) is not bool:
        raise ValueError("use_locale_emulator 仅接受布尔值")
    if body.get("native_bilingual") is not None and type(body["native_bilingual"]) is not bool:
        raise ValueError("native_bilingual 仅接受布尔值或 null")


def uses_locale_emulator(game):
    return (game.get("use_locale_emulator") is True
            and game.get("launch_type") not in ("steam", "ppsspp"))


def native_bilingual(game):
    override = game.get("native_bilingual")
    if isinstance(override, bool):
        return override
    return compatibility.profile(game).get("native")


def open_megulit():
    if not reader_exe().is_file():
        return False, "未找到 MeguLit.exe"
    try:
        with megulit.LOCK:
            started = megulit.desktop.open(reader_exe(), library_only=True)
        return True, "已提交 MeguLit 启动请求" if started else "MeguLit 已运行"
    except (OSError, RuntimeError) as exc:
        return False, f"MeguLit 启动失败：{exc}"


def wait_for_le_game(exe, existing_pids=()):
    # LEProc can exit before the game creates its first window.
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        for pid in {p for _, p in scaling.windows()}:
            if pid in existing_pids or scaling.path_for(pid) != exe:
                continue
            handle = scaling.k.OpenProcess(0x100000, False, pid)
            if handle:
                try:
                    if scaling.path_for(pid) != exe:
                        continue
                    # A new LE process can start with a hidden mode selector.
                    hwnd = scaling.reveal_game(pid, exe)
                    if not hwnd:
                        continue
                    _force_foreground_hwnd(hwnd)
                    if scaling.authorization_dialog(pid):
                        return False
                    return scaling.k.WaitForSingleObject(handle, 0xffffffff) == 0
                finally:
                    scaling.k.CloseHandle(handle)
        time.sleep(.3)
    return False


def track_session(proc, gid, auto, le_target=None, *, japanese_copy=False, existing_pids=(),
                  game_handle=None):
    start = time.monotonic()
    try:
        if game_handle:
            try:
                if scaling.k.WaitForSingleObject(game_handle, 0xffffffff) != 0:
                    return
            finally:
                scaling.k.CloseHandle(game_handle)
        elif le_target:
            if not wait_for_le_game(le_target, existing_pids):
                return
        else:
            proc.wait()
        seconds = int(time.monotonic() - start)
        with DATA_LOCK:
            games = load_games()
            game = next((g for g in games if g["id"] == gid), None)
            if game:
                game["seconds"] = game.get("seconds", 0) + seconds
                save_games(games)
        if auto and game:
            try:
                source = game
                if japanese_copy:
                    source = dict(game, id=gid + "_ja", workdir=str(le_target.parent),
                                  save_dir=str(original_jp.save_dir(gid, le_target)))
                snapshots.snapshot(source, True)
                result = "已自动备份"
            except Exception as exc:
                result = "未自动备份：" + str(exc)
            with DATA_LOCK:
                games = load_games()
                for item in games:
                    if item["id"] == gid:
                        item["backup_status"] = result
                        save_games(games)
                        break
    finally:
        with DATA_LOCK:
            ACTIVE.discard(gid)

LAST_HEARTBEAT = time.time()
AUTO_EXIT_ON_IDLE = False
SERVER_REF = None

# ---------------- Win32 Foreground Window Helpers ----------------
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

SW_SHOW = 5
SW_MINIMIZE = 6
SW_RESTORE = 9
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_SHOWWINDOW = 0x0040
ASFW_ANY = -1
STARTF_USESHOWWINDOW = 0x00000001
SW_SHOWNORMAL = 1


def _enum_visible_windows():
    """Return list of (hwnd, pid, title) for all visible top-level windows."""
    results = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

    def cb(hwnd, lparam):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                pid = ctypes.wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                results.append((hwnd, pid.value, buf.value))
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return results


def _force_foreground_hwnd(hwnd):
    """Reliably bring a window to the very top of the screen bypassing Windows foreground lock."""
    try:
        user32.AllowSetForegroundWindow(ASFW_ANY)
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        else:
            user32.ShowWindow(hwnd, SW_SHOW)

        fg_hwnd = user32.GetForegroundWindow()
        cur_tid = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        target_tid = user32.GetWindowThreadProcessId(hwnd, None)

        if fg_tid and fg_tid != cur_tid:
            user32.AttachThreadInput(fg_tid, cur_tid, True)
        if target_tid and target_tid != cur_tid:
            user32.AttachThreadInput(target_tid, cur_tid, True)

        # Brief topmost flash guarantees Z-order jumps above Edge / fullscreen windows
        user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
        user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetActiveWindow(hwnd)

        if fg_tid and fg_tid != cur_tid:
            user32.AttachThreadInput(fg_tid, cur_tid, False)
        if target_tid and target_tid != cur_tid:
            user32.AttachThreadInput(target_tid, cur_tid, False)
    except Exception:
        pass


def minimize_launcher_window():
    """Minimize the launcher's Edge app window so the launched game takes center stage."""
    try:
        for hwnd, pid, title in _enum_visible_windows():
            if "Galgame 启动器" in title:
                user32.ShowWindow(hwnd, SW_MINIMIZE)
    except Exception:
        pass


def bring_new_window_to_front(target_pid=None, before_hwnds=None, timeout=6.0):
    """Watch for the launched game's window (by PID or newly appeared top-level window) and focus it."""
    before = set(before_hwnds or [])

    def worker():
        deadline = time.time() + timeout
        focused = set()
        while time.time() < deadline:
            wins = _enum_visible_windows()
            # 1. Exact PID match first
            if target_pid:
                for hwnd, pid, title in wins:
                    if pid == target_pid and hwnd not in focused and "Galgame 启动器" not in title:
                        _force_foreground_hwnd(hwnd)
                        focused.add(hwnd)
                        time.sleep(0.35)
                        _force_foreground_hwnd(hwnd)
                        return
            # 2. Newly created window (for wrapper launchers / Steam games spawning child process)
            for hwnd, pid, title in wins:
                if hwnd not in before and hwnd not in focused and "Galgame 启动器" not in title:
                    low = title.lower()
                    if any(skip in low for skip in ("default ime", "msctfime", "program manager", "steam webhelper")):
                        continue
                    _force_foreground_hwnd(hwnd)
                    focused.add(hwnd)
                    time.sleep(0.35)
                    _force_foreground_hwnd(hwnd)
                    return
            time.sleep(0.2)

    threading.Thread(target=worker, daemon=True).start()


def spawn_foreground(cmd, cwd=None):
    user32.AllowSetForegroundWindow(ASFW_ANY)
    si = subprocess.STARTUPINFO()
    si.dwFlags |= STARTF_USESHOWWINDOW
    si.wShowWindow = SW_SHOWNORMAL
    return subprocess.Popen(cmd, cwd=cwd, startupinfo=si)


# ---------------- Data & Detection ----------------
def load_games():
    with DATA_LOCK:
        if not os.path.exists(GAMES_FILE):
            # Never replace a library concurrently created by another launcher.
            try:
                with open(GAMES_FILE, "x", encoding="utf-8") as stream:
                    stream.write("[]")
            except FileExistsError:
                pass
        return launcher_tools.read_library(GAMES_FILE)


def save_games(games):
    with DATA_LOCK:
        tmp = GAMES_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(games, f, ensure_ascii=False, indent=2)
        if os.path.isfile(GAMES_FILE):
            snapshots.save_library(GAMES_FILE)
        os.replace(tmp, GAMES_FILE)


SKIP_ASSET_DIRS = {
    "bgm", "voice", "htvoice", "koe", "g00", "wav", "mov", "se", "image", "cg",
    "dat", "ptclpi", "fes", "config", "cursor", "manual", "dic", "save",
    "savedata", "save_chs", "amgm_tg_save", "plugin", "screenshots", "截图",
    "模拟器", "全cg存档", "原版备份", "汉化补丁备份", "机翻补丁备份",
    "ex1", "ex2", "ex3", "ex4", "ex5", "ex6",
}


def _score_exe_candidates(directory, depth=0):
    ignore_tokens = ("unins", "setup", "install", "crash", "config", "redist", "dxsetup", "vcredist", "._cache_", "bootmenu")
    found = []
    try:
        entries = list(os.scandir(directory))
    except OSError:
        return found
    for entry in entries:
        try:
            if not entry.is_file():
                continue
        except OSError:
            continue
        fn = entry.name
        if not fn.lower().endswith(".exe") or fn.startswith("."):
            continue
        low = fn.lower()
        if any(tok in low for tok in ignore_tokens):
            continue
        score = 0
        if "chs" in low or "_cn" in low or "中文" in low or "汉化" in low:
            score += 50
        if "启动" in low:
            score += 40
        if depth == 0:
            score += 20
        try:
            size_mb = entry.stat().st_size / (1024 * 1024)
        except OSError:
            size_mb = 0
        found.append((score, size_mb, entry.path))
    return found


def find_best_exe(folder, preferred_target=""):
    """Ultra-fast shallow exe detector using os.scandir (skips voice/CG asset trees)."""
    if preferred_target and os.path.isfile(preferred_target):
        return preferred_target
    if not folder or not os.path.isdir(folder):
        return ""

    # Level 0 first (instant, handles 99% of galgames)
    candidates = _score_exe_candidates(folder, depth=0)
    if candidates:
        candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return candidates[0][2]

    # Level 1 fallback only if root has no exe (e.g. single wrapper folder)
    try:
        for entry in os.scandir(folder):
            if not entry.is_dir():
                continue
            dlow = entry.name.lower()
            if dlow in SKIP_ASSET_DIRS or any(tok in dlow for tok in ("备份", "backup", "补丁", "patch", "voice", "ボイス")):
                continue
            candidates.extend(_score_exe_candidates(entry.path, depth=1))
    except OSError:
        pass

    if not candidates:
        return ""
    candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return candidates[0][2]


def enrich_game(game):
    g = dict(game)
    g.setdefault("use_locale_emulator", False)
    g.setdefault("native_bilingual", None)
    g.setdefault("scaling_mode", "inherit")
    g.setdefault("megulit_game_id", None)
    ltype = g.get("launch_type", "exe")
    workdir = launcher_tools.launch_directory(g)
    target = g.get("launch_target", "")

    if ltype == "steam":
        g["ready"] = True
        g["ready_label"] = "Steam · 目录存在" if os.path.isdir(workdir) else "Steam · 安装状态未知"
        g["resolved_target"] = f"steam://rungameid/{target}"
    elif ltype == "ppsspp":
        exe, iso = platforms.psp_paths(g)
        iso_ok = iso.is_file() and iso.suffix.lower() in (".iso",".cso")
        target = str(exe)
        emu_ok = exe.is_file()
        g["ready"] = iso_ok and emu_ok
        g["ready_label"] = "PPSSPP 就绪" if g["ready"] else "缺少模拟器或 ISO"
        g["resolved_target"] = target
    elif ltype == "folder_auto":
        found = find_best_exe(workdir, target)
        if found:
            g["ready"] = True
            g["ready_label"] = f"就绪 ({os.path.basename(found)})"
            g["resolved_target"] = found
        else:
            has_archive = False
            if os.path.isdir(workdir):
                for fn in os.listdir(workdir):
                    if fn.lower().endswith((".7z", ".zip", ".rar")):
                        has_archive = True
                        break
            g["ready"] = False
            g["ready_label"] = "内层压缩包待解压" if has_archive else "缺少启动 exe"
            g["resolved_target"] = ""
    else:
        ok = os.path.isfile(target)
        g["ready"] = ok
        g["ready_label"] = "就绪" if ok else "找不到启动文件"
        g["resolved_target"] = target if ok else ""

    if uses_locale_emulator(g) and not original_jp.le_exe().is_file():
        g["ready"] = False
        g["ready_label"] = "缺少 Locale Emulator（LEProc.exe）"

    cover_rel = g.get("cover", "")
    cover_abs = os.path.join(BASE_DIR, cover_rel.replace("/", os.sep)) if cover_rel else ""
    if not cover_abs or not os.path.isfile(cover_abs):
        g["cover"] = ""
    hero_rel = g.get("hero", "")
    hero_abs = os.path.join(BASE_DIR, hero_rel.replace("/", os.sep)) if hero_rel else ""
    if not hero_abs or not os.path.isfile(hero_abs):
        g["hero"] = g["cover"]

    g["save_exists"] = bool(g.get("save_dir")) and os.path.isdir(g["save_dir"])
    g["workdir_exists"] = bool(workdir) and os.path.isdir(workdir)
    g["running"] = g["id"] in ACTIVE
    g["japanese_launch"] = original_jp.status(g)
    if g["id"] == original_jp.PLUS:
        g["ready_label"] += " · " + original_jp.PLUS_NOTICE
    if g["id"] == original_jp.SUMMER and not g["japanese_launch"]["ready"]:
        g.update(ready=False, ready_label=g["japanese_launch"]["reason"], resolved_target="")
    g["has_native_bilingual"] = native_bilingual(g)
    g["needs_external_study_tool"] = (g["has_native_bilingual"] is False
                                      and ltype != "ppsspp")
    g["megulit_available"] = reader_exe().is_file()
    try:
        snapshots.paths(g)
        g["can_backup"] = True
    except (OSError, ValueError):
        g["can_backup"] = False
    try:
        profile = PROFILES.get(g["id"])
        if profile and isinstance(profile[2], str):
            g["study_hint"] = profile[2]
    except (AttributeError, IndexError, KeyError, TypeError):
        pass
    return g


def default_reader_target(game):
    kind = game.get("launch_type", "exe")
    if kind == "steam":
        directory, exe = platforms.steam_target(game)
        return exe or find_best_exe(directory)
    if kind == "folder_auto":
        return find_best_exe(launcher_tools.launch_directory(game), game.get("launch_target"))
    return game.get("launch_target")


def launch_game_by_id(game_id, minimize_launcher=True, auto=False, variant="default",
                      with_megulit=False):
    with DATA_LOCK:
        if variant not in ("default", "ja"):
            return False, "无效启动版本", None
        if type(with_megulit) is not bool:
            return False, "with_megulit 须为布尔值", None
        if dedupe.LOCK.locked() and game_id in original_jp.GAMES:
            return False, "正在核验日文副本，请稍后再启动", None
        if game_id in ACTIVE or time.monotonic() < COOLDOWN.get(game_id, 0):
            return False, "游戏已运行或正在启动", None
        if not with_megulit:
            return _launch(game_id, minimize_launcher, auto, variant)
        game = next((g for g in load_games() if g["id"] == game_id), None)
        japanese = variant == "ja"
        if not game or (japanese and native_bilingual(game) is not False):
            return False, "未配置外部学习入口", None
        if game.get("launch_type", "exe") not in ("exe", "folder_auto", "steam"):
            return False, "仅支持本地或 Steam 游戏联动", None
        tool = reader_exe()
        if not tool.is_file():
            return False, "未找到 MeguLit.exe", None
        if not STUDY_LOCK.acquire(False):
            return False, "MeguLit 正在启动游戏", None
        ACTIVE.add(game_id)
    # Never hold the library lock across a cold desktop launch.
    tracking = False
    handle = None
    try:
        options = {}
        if japanese:
            exe = original_jp.check(game, full=True)
        else:
            if game_id == original_jp.SUMMER:
                original_jp.check(game, full=True)
            if game_id == sprb_bilingual.ID:
                sprb_bilingual.verify_entry(game)
            exe, mid = megulit.library_target(tool, game, lambda: default_reader_target(game))
            steam_id = str(game["launch_target"]) if game.get("launch_type") == "steam" else None
            options = dict(generic=True, game_id=mid, steam_id=steam_id)
        if minimize_launcher:
            minimize_launcher_window()
        user32.AllowSetForegroundWindow(ASFW_ANY)
        info = megulit.desktop.launch(tool, exe, game["title"], **options)
        if not japanese:
            exe = Path(info.get("image") or exe)
        pid = info["pid"]
        handle = scaling.k.OpenProcess(0x100000, False, pid)
        if not handle or scaling.path_for(pid) != exe:
            raise RuntimeError("无法跟踪游戏进程")
        hwnd = scaling.reveal_game(pid, exe)
        if hwnd:
            _force_foreground_hwnd(hwnd)
        if scaling.authorization_dialog(pid):
            # The host can hide the game again while minimizing its library.
            time.sleep(.45)
            dialog = scaling.reveal_game(pid, exe)
            if dialog and dialog == scaling.authorization_dialog(pid):
                _force_foreground_hwnd(dialog)
            return False, "SdWrap 授权窗口阻止启动，请检查正版 SoftDenchi 授权和运行库", None
        if auto and not japanese:
            try:
                snapshots.paths(game)
            except (OSError, ValueError):
                auto = False
        threading.Thread(target=track_session, args=(None, game_id, auto, exe),
                         kwargs=dict(japanese_copy=japanese, game_handle=handle), daemon=False).start()
        tracking = True
        with DATA_LOCK:
            games = load_games()
            current = next(g for g in games if g["id"] == game_id)
            if not japanese and not current.get("megulit_game_id"):
                current["megulit_game_id"] = info["id"]
            record_start(current, games)
            result = enrich_game(current)
        result.update(launched_variant=variant, resolved_target=str(exe),
                      game_pid=pid, megulit_game_id=info["id"])
        return True, "已由 MeguLit 启动，正在连接阅读层", result
    except Exception as exc:
        return False, f"MeguLit 启动失败：{exc}", None
    finally:
        if not tracking:
            if handle:
                scaling.k.CloseHandle(handle)
            with DATA_LOCK:
                ACTIVE.discard(game_id)
        STUDY_LOCK.release()


def record_start(game, games):
    COOLDOWN[game["id"]] = time.monotonic() + 5
    game["play_count"] = int(game.get("play_count", 0)) + 1
    game["last_played"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if game.get("status") == "未玩":
        game["status"] = "在玩"
    save_games(games)


def _launch(game_id, minimize_launcher, auto, variant="default"):
    games = load_games()
    idx = next((i for i, x in enumerate(games) if x["id"] == game_id), None)
    if idx is None:
        return False, "未找到该游戏条目", None

    g = games[idx]
    if game_id == original_jp.SUMMER and variant == "default":
        try:
            original_jp.check(g, full=True)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            return False, f"日文入口不可用：{exc}", None
    if game_id == sprb_bilingual.ID:
        # Never fall back to the Japanese engine or counter if this edition is incomplete.
        try:
            sprb_bilingual.verify_entry(g)
        except (OSError, ValueError) as exc:
            return False, f"中日双语注音版不可用：{exc}", None
    ltype = g.get("launch_type", "exe")
    workdir = launcher_tools.launch_directory(g)
    target = g.get("launch_target", "")
    args = g.get("launch_args") or []

    jp = None
    use_le = variant == "default" and uses_locale_emulator(g)
    if use_le and not original_jp.le_exe().is_file():
        return False, f"找不到 Locale Emulator（LEProc.exe）：{original_jp.le_exe()}", None
    if variant == "ja":
        try:
            jp = original_jp.check(g, full=True)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            return False, f"日文入口不可用：{exc}", None

    le_target = jp
    if jp or use_le:
        existing_pids = {pid for _, pid in scaling.windows()}
    else:
        before_hwnds = [h for h, _, _ in _enum_visible_windows()]
    user32.AllowSetForegroundWindow(ASFW_ANY)

    try:
        if jp:
            if minimize_launcher:
                minimize_launcher_window()
            proc = spawn_foreground([str(original_jp.le_exe()), "-run", str(jp)], cwd=str(jp.parent))
            msg = f"已向 Locale Emulator 提交《{g['title']}》日文启动请求"
        elif ltype == "steam":
            if minimize_launcher:
                minimize_launcher_window()
            platforms.steam_target(g)
            os.startfile(f"steam://rungameid/{target}")
            bring_new_window_to_front(None, before_hwnds, timeout=10.0)
            msg = f"已通过 Steam 启动《{g['title']}》"
        elif ltype == "ppsspp":
            cmd = platforms.psp_command(g)
            if minimize_launcher:
                minimize_launcher_window()
            proc = spawn_foreground(cmd, cwd=workdir or os.path.dirname(cmd[0]))
            bring_new_window_to_front(proc.pid, before_hwnds, timeout=6.0)
            msg = f"已通过 PPSSPP 启动《{g['title']}》"
        else:
            folder_auto = ltype == "folder_auto"
            if folder_auto:
                exe = find_best_exe(workdir, target)
            else:
                if not target or not os.path.isfile(target):
                    return False, f"找不到启动文件：{target}", None
                exe = target
            if not exe:
                if os.path.isdir(workdir):
                    os.startfile(workdir)
                    if folder_auto:
                        return False, "目录内目前是内层压缩包，已为你打开目录，解压后再点即可直接启动！", None
                return False, f"找不到游戏目录与启动文件：{target}", None
            cwd = os.path.dirname(exe) if folder_auto else workdir or os.path.dirname(exe)
            if use_le:
                le_target = Path(exe).resolve(strict=True)
                cmd = platforms.locale_command(le_target, args)
            else:
                cmd = [exe] + list(args)
            if minimize_launcher:
                minimize_launcher_window()
            proc = spawn_foreground(cmd, cwd=cwd)
            if use_le:
                msg = f"已向 Locale Emulator 提交《{g['title']}》启动请求"
            else:
                bring_new_window_to_front(proc.pid, before_hwnds, timeout=6.0)
                msg = f"已启动《{g['title']}》"
            if folder_auto:
                msg += f"（{os.path.basename(exe)}）"

        if ltype != "steam":
            ACTIVE.add(game_id)
            backup = auto and (jp is not None or enrich_game(g)["can_backup"])
            options = {}
            if le_target:
                options = dict(japanese_copy=jp is not None, existing_pids=existing_pids)
            threading.Thread(target=track_session, args=(proc, game_id, backup, le_target),
                             kwargs=options, daemon=False).start()
        record_start(g, games)
        result = enrich_game(g)
        result["launched_variant"] = variant
        if le_target or ltype in ("exe", "folder_auto"):
            result["resolved_target"] = str(le_target or exe)
        return True, msg, result
    except Exception as e:
        return False, f"启动失败：{e}", None


def download_and_save_cover(url, prefix="custom"):
    requests = optional_requests()
    if not requests:
        raise RuntimeError("requests 库不可用")
    r = requests.get(url, headers={"User-Agent": "GalgameLauncher/2.0"}, timeout=20)
    r.raise_for_status()
    safe_prefix = re.sub(r"[^a-zA-Z0-9_-]", "_", prefix)[:40] or "cover"
    fname = f"{safe_prefix}_{time.time_ns()}.jpg"
    out_path = os.path.join(COVERS_DIR, fname)
    Image = optional_image()
    if Image:
        im = Image.open(io.BytesIO(r.content)).convert("RGB")
        w, h = im.size
        if w > 720:
            im = im.resize((720, int(h * 720 / w)), Image.Resampling.LANCZOS)
        im.save(out_path, "JPEG", quality=92, optimize=True)
    else:
        with open(out_path, "wb") as f:
            f.write(r.content)
    return f"covers/{fname}"


def pick_file_dialog(mode="file_exe", initial_dir=GALGAME_ROOT):
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        init = initial_dir if initial_dir and os.path.isdir(initial_dir) else GALGAME_ROOT
        if mode == "dir":
            res = filedialog.askdirectory(initialdir=init, title="选择目录")
        elif mode == "file_image":
            res = filedialog.askopenfilename(
                initialdir=init,
                title="选择游戏封面图片",
                filetypes=[("图片文件", "*.jpg;*.jpeg;*.png;*.webp;*.bmp"), ("所有文件", "*.*")],
            )
        elif mode == "file_iso":
            res = filedialog.askopenfilename(
                initialdir=init,
                title="选择模拟器镜像 (ISO/CSO)",
                filetypes=[("镜像文件", "*.iso;*.cso"), ("所有文件", "*.*")],
            )
        else:
            res = filedialog.askopenfilename(
                initialdir=init,
                title="选择游戏启动程序 (.exe)",
                filetypes=[("可执行程序", "*.exe;*.bat;*.cmd;*.lnk"), ("所有文件", "*.*")],
            )
        return res or ""
    finally:
        root.destroy()


def scan_new_games(root_dir=None):
    t0 = time.perf_counter()
    scan_root = root_dir or GALGAME_ROOT
    games = load_games()
    known_dirs = {os.path.normcase(os.path.normpath(g.get("workdir", ""))) for g in games if g.get("workdir")}
    ignore_top = {"tools", "launcher", "_补丁与压缩包备份", "covers", "heroes", "$recycle.bin", "system volume information"}
    found = []
    if not os.path.isdir(scan_root):
        return found, 0

    def inspect_candidate(path, series_hint=""):
        norm = os.path.normcase(os.path.normpath(path))
        if norm in known_dirs:
            return
        for kd in known_dirs:
            if kd.startswith(norm + os.sep):
                return
        exe = find_best_exe(path)
        has_iso = False
        iso_path = ""
        if not exe:
            try:
                for ent in list(os.scandir(path)):
                    if ent.is_file() and ent.name.lower().endswith((".iso", ".cso")):
                        has_iso = True
                        iso_path = ent.path
                        break
            except OSError:
                pass
        if exe or has_iso:
            found.append({
                "title": os.path.basename(path),
                "series": series_hint or "独立游戏",
                "workdir": path,
                "launch_type": "exe" if exe else "ppsspp",
                "launch_target": exe or iso_path,
                "iso": iso_path,
                "platform": "PC 独立" if exe else "PSP",
            })

    try:
        top_entries = list(os.scandir(scan_root))
    except OSError:
        top_entries = []

    for ent in top_entries:
        if not ent.is_dir():
            continue
        if ent.name.lower() in ignore_top or ent.name.startswith(".") or ent.name.startswith("_"):
            continue
        full = ent.path
        norm = os.path.normcase(os.path.normpath(full))
        if norm in known_dirs:
            continue
        # Check if this directory directly has an exe/iso OR is a series container holding game subfolders
        try:
            direct = any(p.is_file() and p.name.lower().endswith((".iso", ".cso"))
                         for p in list(os.scandir(full))) or _score_exe_candidates(full)
        except OSError:
            continue
        if direct:
            inspect_candidate(full, series_hint="独立游戏")
        else:
            try:
                for sub in os.scandir(full):
                    if not sub.is_dir():
                        continue
                    if sub.name.lower() in SKIP_ASSET_DIRS or sub.name.startswith("."):
                        continue
                    inspect_candidate(sub.path, series_hint=ent.name.split("(")[0].strip())
            except OSError:
                pass

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return found, elapsed_ms


STUDY_LOCK = threading.Lock()
study_process = None


def open_study():
    global study_process
    with STUDY_LOCK:
        hwnd = user32.FindWindowW("TkTopLevel", "中日学习 · Galgame")
        if hwnd:
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
        elif study_process is None or study_process.poll() is not None:
            pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            study_process = subprocess.Popen([pythonw, os.path.join(BASE_DIR, "study.pyw")], cwd=BASE_DIR)
    return "Alt + F7 读中文，Alt + F8 读日文，Alt + F6 切换已配对的原句"


class LauncherHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def do_GET(self):
        global LAST_HEARTBEAT
        LAST_HEARTBEAT = time.time()
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)

        if path == "/api/study/config":
            try:
                import study_config
                gid = urllib.parse.parse_qs(parsed.query,keep_blank_values=True).get("game_id",[None])[0]
                return self._send_json({"ok": True, "config": study_config.get(load_games(),gid)})
            except (ValueError, OSError, ImportError) as e:
                return self._send_json({"ok": False, "message": str(e)},400)

        if path == "/api/study/progress":
            try:
                report = study_stats.progress(reader_exe(), load_games())
            except (OSError, ValueError, RuntimeError):
                report = study_stats.empty(datetime.now().date(), "unreadable")
            return self._send_json(dict(ok=True, **report))

        if path == "/api/ping":
            return self._send_json({"ok": True, "app": "GalgameLauncher"})

        if path == "/api/tools/megulit/status":
            try:
                return self._send_json(dict(ok=True, reader=megulit.desktop.status()))
            except (RuntimeError, ValueError, OSError) as exc:
                return self._send_json(dict(ok=False, message=str(exc)))

        if path == "/api/tools":
            health = {key: {"available": item["available"]} for key,item in launcher_tools.describe().items()}
            health["megulit"]["available"] = reader_exe().is_file()
            health["locale_emulator"]["available"] = original_jp.le_ready()
            return self._send_json({"ok":True, **health})

        if path == "/api/tools/config":
            try:
                return self._send_json({"ok":True, "tools":launcher_tools.describe()})
            except (OSError, ValueError) as exc:
                return self._send_json({"ok":False, "message":str(exc)},400)

        if path == "/api/games":
            games = [enrich_game(g) for g in load_games()]
            # Keep optional study overrides off the normal game launch path.
            try:
                import study_config
                profiles=study_config.profiles(games,study_config.get(games))
                for game in games:
                    if game["id"] in profiles:
                        game["study_hint"]=profiles[game["id"]][2]
                    else:
                        game.pop("study_hint",None)
            except (ImportError,OSError,ValueError,TypeError,RecursionError):
                pass
            return self._send_json({"ok": True, "games": games})

        if path == "/api/scan_megulit":
            query = urllib.parse.parse_qs(parsed.query)
            try:
                rescan = query.get("rescan", ["false"])[0]
                if rescan not in ("true", "false"):
                    raise ValueError("rescan 需要 true 或 false")
                result = catalog.discover(load_games(), reader_exe(), scan_new_games,
                                          query.get("source", ["auto"])[0],
                                          query.get("dir", [None])[0], rescan == "true")
                return self._send_json(dict(ok=True, **result))
            except (OSError, ValueError) as exc:
                return self._send_json(dict(ok=False, message=str(exc)), 400)

        if path == "/api/scan_new":
            qs = urllib.parse.parse_qs(parsed.query)
            custom_dir = (qs.get("dir") or [""])[0]
            try:
                cands, ms = scan_new_games(custom_dir or None)
                return self._send_json({"ok": True, "candidates": cands, "elapsed_ms": ms, "root": custom_dir or GALGAME_ROOT})
            except Exception as e:
                return self._send_json({"ok": False, "candidates": [], "message": f"扫描出错：{e}"})

        if path in ("/", "/index.html"):
            fp = os.path.join(BASE_DIR, "index.html")
        elif path in ("/app.js", "/style.css"):
            fp = os.path.join(BASE_DIR, path[1:])
        elif path.startswith("/covers/") or path.startswith("/heroes/") or path in ("/icon.ico", "/icon.png", "/icon_custom_q.ico", "/icon_chibi.ico", "/icon_chibi.png"):
            rel = path.lstrip("/").replace("/", os.sep)
            fp = os.path.normpath(os.path.join(BASE_DIR, rel))
            folder = BASE_DIR
            if path.startswith(("/covers/", "/heroes/")):
                folder = os.path.join(BASE_DIR, path.split("/")[1])
            allowed = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif", ".ico")
            if os.path.dirname(os.path.realpath(fp)) != folder or not fp.lower().endswith(allowed):
                self.send_error(403)
                return
        else:
            self.send_error(404)
            return

        if not os.path.isfile(fp):
            self.send_error(404)
            return

        ctype, _ = mimetypes.guess_type(fp)
        if fp.endswith(".html"):
            ctype = "text/html; charset=utf-8"
        elif not ctype:
            ctype = "application/octet-stream"
        with open(fp, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if fp.endswith((".jpg", ".jpeg", ".png", ".webp", ".ico")):
            self.send_header("Cache-Control", "public, max-age=3600")
        else:
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.headers.get_content_type() != "application/json" and self.path != "/api/heartbeat":
            return self.send_error(415)
        origin = self.headers.get("Origin")
        if origin and origin != f"http://127.0.0.1:{self.server.server_port}":
            return self.send_error(403)
        try:
            if self.path in ("/api/update_game", "/api/delete_game", "/api/add_game", "/api/saves"):
                with DATA_LOCK:
                    return self.post_action()
            return self.post_action()
        except Exception as exc:
            return self._send_json({"ok": False, "message": str(exc)}, 400)

    def post_action(self):
        global LAST_HEARTBEAT
        LAST_HEARTBEAT = time.time()
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path.startswith("/api/study/"):
            size = int(self.headers.get("Content-Length",0))
            limit = 64*1024*1024 if path=="/api/study/import" else 64*1024
            if not 0 < size <= limit:
                return self._send_json({"ok":False,"message":"请求为空或过大"},413)
        try:
            body = self._read_json()
        except Exception as e:
            return self._send_json({"ok": False, "message": f"请求格式错误：{e}"}, 400)

        if path == "/api/tools/config":
            try:
                return self._send_json({"ok":True, "tools":launcher_tools.update(body)})
            except (OSError, ValueError) as exc:
                return self._send_json({"ok":False, "message":str(exc)},400)

        if path == "/api/tools/dedupe_hardlinks":
            if not isinstance(body, dict) or set(body) - {"preview", "game_ids"}:
                raise ValueError("仅接受 preview 和可选 game_ids")
            if "game_ids" in body and not isinstance(body["game_ids"], list):
                raise ValueError("game_ids 需要数组")
            with DATA_LOCK:
                if ACTIVE or not dedupe.LOCK.acquire(False):
                    return self._send_json(dict(ok=False, message="有游戏或去重任务正在运行"), 409)
            try:
                report = dedupe.run(body.get("preview"), body.get("game_ids"))
            finally:
                dedupe.LOCK.release()
            return self._send_json(dict(ok=True, **report))

        if path == "/api/tools/rescan":
            if body != {}:
                raise ValueError("重新探测只接受空对象")
            # Re-read current config and probe each executable on every request.
            return self._send_json({"ok": True, "tools": launcher_tools.describe()})

        if path == "/api/import_games":
            if not isinstance(body, dict) or set(body) - {"source", "dir", "rescan", "keys", "all"}:
                raise ValueError("无效批量导入请求")
            result = catalog.discover(load_games(), reader_exe(), scan_new_games,
                                      body.get("source", "auto"), body.get("dir"), body.get("rescan", False))
            with DATA_LOCK:
                games = load_games()
                report = catalog.import_selected(games, result.pop("candidates"), body.get("keys"),
                                                 body.get("all", False), ACTIVE)
                if report["added"] or report["bound"]:
                    save_games(games)
            return self._send_json(dict(ok=True, **result, **report))

        if path == "/api/heartbeat":
            return self._send_json({"ok": True})

        if path == "/api/shutdown":
            # Do not kill server immediately on beforeunload (e.g. F5 refresh);
            # let the window-existence watchdog handle genuine window close cleanly.
            return self._send_json({"ok": True})

        if path == "/api/saves":
            gid = body["id"]
            game = next(g for g in load_games() if g["id"] == gid)
            action = body.get("action")
            if action != "list" and gid in ACTIVE:
                raise ValueError("游戏运行中，请关闭后操作")
            if action == "save":
                snapshots.snapshot(game)
            elif action == "restore":
                snapshots.restore(game, body["version"])
            return self._send_json({"ok": True, "versions": snapshots.history(game)})

        if path == "/api/study/import":
            import importer
            import study_config
            import sqlite3
            if not isinstance(body,dict) or set(body)-{"game_id","files","preview"}:
                raise ValueError("需要 game_id、files，可选 preview")
            gid=study_config.find(load_games(),body.get("game_id"))["id"]
            try:
                report=importer.import_files(gid,body.get("files"),body.get("preview",False))
            except sqlite3.Error:
                return self._send_json({"ok":False,"message":"对照库不可写或损坏，本批未提交"},409)
            return self._send_json({"ok":True,"report":report})

        if path == "/api/study/config":
            import study_config
            if not isinstance(body,dict) or set(body)!={"game_id","config"}:
                raise ValueError("需要 game_id 和 config")
            cfg=study_config.update(load_games(),body["game_id"],body["config"])
            return self._send_json({"ok":True,"config":cfg,"restart_study":True})

        if path == "/api/study":
            return self._send_json({"ok": True, "message": open_study()})

        if path == "/api/tools/megulit":
            if body != {}:
                return self._send_json({"ok": False, "message": "仅接受空对象"}, 400)
            ok, msg = open_megulit()
            return self._send_json({"ok": ok, "message": msg})

        if path == "/api/launch":
            validate_scaling(body)
            if body.get("scaling") not in (None, "quality", "lite", "simple", "off"):
                raise ValueError("scaling 必须是 quality、lite、simple、off 或 null")
            min_win = body.get("minimize_launcher", True)
            auto = body.get("auto_backup", body.get("with_megulit") is True)
            if type(auto) is not bool or type(min_win) is not bool:
                raise ValueError("auto_backup 和 minimize_launcher 需要布尔值")
            ok, msg, game = launch_game_by_id(
                body.get("id", ""), minimize_launcher=bool(min_win),
                auto=auto, variant=body.get("variant", "default"),
                with_megulit=body.get("with_megulit", False))
            if ok and game:
                preset = launch_scaling(body, game)
                game["effective_scaling_mode"] = preset
                if preset != "off":
                    scale_game = game
                    if game.get("game_pid") or game.get("launch_type", "exe") in ("exe", "folder_auto"):
                        scale_game = dict(game, workdir=os.path.dirname(game["resolved_target"]))
                    msg += scaling.start(scale_game, preset)
            return self._send_json({"ok": ok, "message": msg, "game": game})

        if path == "/api/open_dir":
            target_dir = body.get("path", "")
            if not target_dir or not os.path.exists(target_dir):
                return self._send_json({"ok": False, "message": "目标目录不存在"})
            if os.path.isfile(target_dir):
                target_dir = os.path.dirname(target_dir)
            before = [h for h, _, _ in _enum_visible_windows()]
            user32.AllowSetForegroundWindow(ASFW_ANY)
            os.startfile(target_dir)
            bring_new_window_to_front(None, before, timeout=3.0)
            return self._send_json({"ok": True, "message": "已在资源管理器中打开"})

        if path in ("/api/add_game", "/api/update_game"):
            validate_launch_options(body)

        if path == "/api/update_game":
            gid = body.get("id", "")
            games = load_games()
            idx = next((i for i, x in enumerate(games) if x["id"] == gid), None)
            if idx is None:
                return self._send_json({"ok": False, "message": "未找到游戏"}, 404)
            allowed = ("title", "subtitle", "studio", "series", "platform", "cover", "hero",
                       "launch_type", "launch_target", "launch_args", "workdir", "save_dir",
                       "status", "favorite", "notes", "routes", "native_bilingual",
                       "use_locale_emulator","psp_resolution","psp_id","steam_exe","megulit_game_id","scaling_mode")
            if gid in ACTIVE and any(k in body for k in ("save_dir", "workdir", "launch_target", "megulit_game_id", "launch_type") if k in body and body[k] != games[idx].get(k)):
                raise ValueError("请在游戏退出后修改启动和存档路径")
            if "cover" in body and "hero" not in body and games[idx].get("hero") in ("", None, games[idx].get("cover")):
                body["hero"] = body["cover"]
            previous = games[idx].copy()
            for k in allowed:
                if k in body:
                    games[idx][k] = body[k]
            if any(previous.get(k) != games[idx].get(k) for k in ("launch_type", "launch_target", "workdir")):
                games[idx]["workdir"] = launcher_tools.launch_directory(games[idx], previous)
            save_games(games)
            return self._send_json({"ok": True, "game": enrich_game(games[idx])})

        if path == "/api/add_game":
            title = (body.get("title") or "").strip()
            if not title:
                return self._send_json({"ok": False, "message": "游戏名称不能为空"}, 400)
            games = load_games()
            gid = f"custom_{time.time_ns()}"
            cover = body.get("cover", "")
            cover_url = (body.get("cover_url") or "").strip()
            if cover_url and not cover:
                try:
                    cover = download_and_save_cover(cover_url, gid)
                except Exception as e:
                    return self._send_json({"ok": False, "message": f"封面下载失败：{e}"})

            launch_type = body.get("launch_type", "exe")
            launch_target = (body.get("launch_target") or "").strip()
            workdir = (body.get("workdir") or "").strip()
            workdir = launcher_tools.launch_directory(dict(launch_type=launch_type, launch_target=launch_target,
                                                           workdir=workdir))
            if not workdir and launch_target and os.path.isfile(launch_target):
                workdir = os.path.dirname(launch_target)
            save_dir = (body.get("save_dir") or "").strip() or workdir

            new_game = {
                "id": gid,
                "title": title,
                "subtitle": (body.get("subtitle") or "").strip(),
                "studio": (body.get("studio") or "未知开发商").strip(),
                "series": (body.get("series") or "独立游戏").strip(),
                "platform": (body.get("platform") or ("Steam" if launch_type == "steam" else "PC 独立")).strip(),
                "cover": cover,
                "hero": cover,
                "launch_type": launch_type,
                "launch_target": launch_target,
                "launch_args": body.get("launch_args") or [],
                "use_locale_emulator": body.get("use_locale_emulator", False),
                "native_bilingual": body.get("native_bilingual"),
                "scaling_mode": body.get("scaling_mode", "inherit"),
                "workdir": workdir,
                "save_dir": save_dir,
                "status": body.get("status") or "未玩",
                "favorite": bool(body.get("favorite", False)),
                "play_count": 0,
                "last_played": "",
                "notes": (body.get("notes") or "").strip(),
            }
            for key in ("steam_exe","psp_resolution","psp_id","megulit_game_id"):
                if key in body:
                    new_game[key] = body[key]
            games.insert(0, new_game)
            save_games(games)
            return self._send_json({"ok": True, "message": f"已添加《{title}》", "game": enrich_game(new_game)})

        if path == "/api/delete_game":
            gid = body.get("id", "")
            if gid in ACTIVE:
                raise ValueError("请先关闭游戏")
            games = load_games()
            new_games = [g for g in games if g["id"] != gid]
            if len(new_games) == len(games):
                return self._send_json({"ok": False, "message": "未找到游戏"}, 404)
            save_games(new_games)
            return self._send_json({"ok": True, "message": "已从启动器移除（游戏本体文件不会被删除）"})

        if path == "/api/pick_file":
            mode = body.get("mode", "file_exe")
            init_dir = body.get("initial_dir", GALGAME_ROOT)
            picked = pick_file_dialog(mode, init_dir)
            if not picked:
                return self._send_json({"ok": False, "cancelled": True, "path": ""})
            if mode == "file_image":
                ext = os.path.splitext(picked)[1].lower() or ".jpg"
                gid = body.get("game_id") or "custom"
                fname = f"{re.sub(r'[^a-zA-Z0-9_-]', '_', gid)}_{time.time_ns()}{ext}"
                out = os.path.join(COVERS_DIR, fname)
                Image = optional_image()
                if Image:
                    im = Image.open(picked).convert("RGB")
                    w, h = im.size
                    if w > 720:
                        im = im.resize((720, int(h * 720 / w)), Image.Resampling.LANCZOS)
                    out = os.path.splitext(out)[0] + ".jpg"
                    fname = os.path.basename(out)
                    im.save(out, "JPEG", quality=92, optimize=True)
                else:
                    shutil.copy2(picked, out)
                rel = f"covers/{fname}"
                return self._send_json({"ok": True, "path": rel})
            return self._send_json({"ok": True, "path": picked})

        if path == "/api/vndb_search":
            q = (body.get("query") or "").strip()
            if not q:
                return self._send_json({"ok": False, "message": "请输入搜索关键词"})
            requests = optional_requests()
            if not requests:
                return self._send_json({"ok": False, "message": "缺少 requests 模块"})
            try:
                r = requests.post(
                    "https://api.vndb.org/kana/vn",
                    json={
                        "filters": ["search", "=", q],
                        "fields": "id, title, alttitle, released, image.url, image.dims, developers.name",
                        "results": 8,
                    },
                    headers={"User-Agent": "GalgameLauncher/2.0"},
                    timeout=15,
                )
                r.raise_for_status()
                items = []
                for it in r.json().get("results", []):
                    img = (it.get("image") or {}).get("url") or ""
                    devs = [d.get("name", "") for d in (it.get("developers") or []) if d.get("name")]
                    items.append({
                        "vndb_id": it.get("id", ""),
                        "title": it.get("title", ""),
                        "alttitle": it.get("alttitle") or "",
                        "released": it.get("released") or "",
                        "studio": " / ".join(devs[:2]),
                        "image_url": img,
                    })
                return self._send_json({"ok": True, "results": items})
            except Exception as e:
                return self._send_json({"ok": False, "message": f"VNDB 搜索失败：{e}"})

        if path == "/api/download_cover":
            url = (body.get("url") or "").strip()
            gid = (body.get("game_id") or "custom").strip()
            if not url:
                return self._send_json({"ok": False, "message": "封面链接为空"})
            try:
                rel = download_and_save_cover(url, gid)
                return self._send_json({"ok": True, "path": rel})
            except Exception as e:
                return self._send_json({"ok": False, "message": f"下载失败：{e}"})

        return self._send_json({"ok": False, "message": "未知接口"}, 404)


def _launcher_window_exists():
    """Return True if any launcher window (normal, maximized, or minimized) still exists."""
    found = [False]
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

    def cb(hwnd, lparam):
        if user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if "Galgame 启动器" in buf.value:
                    found[0] = True
                    return False
        return True

    try:
        user32.EnumWindows(EnumWindowsProc(cb), 0)
    except Exception:
        return True
    return found[0]


def start_server(port=DEFAULT_PORT, auto_exit=False):
    global AUTO_EXIT_ON_IDLE, SERVER_REF, LAST_HEARTBEAT
    AUTO_EXIT_ON_IDLE = auto_exit
    LAST_HEARTBEAT = time.time()
    load_games()
    server = ThreadingHTTPServer(("127.0.0.1", port), LauncherHandler)
    SERVER_REF = server

    if auto_exit:
        def watchdog():
            # Give browser time to open its window
            time.sleep(15)
            missing_streak = 0
            while True:
                recent_hb = (time.time() - LAST_HEARTBEAT) < 12
                # The authenticated desktop socket belongs to this server. A reopened
                # launcher can reuse it only while its owner is alive.
                if (recent_hb or ACTIVE or scaling.BUSY.is_set() or _launcher_window_exists()
                        or megulit.desktop.connected()):
                    missing_streak = 0
                else:
                    missing_streak += 1
                    # Only shut down after window is genuinely closed for ~9s straight
                    if missing_streak >= 3:
                        server.shutdown()
                        break
                time.sleep(3)
        threading.Thread(target=watchdog, daemon=True).start()

    try:
        server.serve_forever()
    finally:
        server.server_close()
        if not ACTIVE:
            try:
                megulit.desktop.close()
            except (RuntimeError, ValueError, OSError) as exc:
                scaling.log(f"MeguLit 退出检查失败：{exc}")


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PORT
    auto_exit = "--auto-exit" in sys.argv
    start_server(port=port, auto_exit=auto_exit)
