"""Local, single-owner integration with MeguLit's bundled desktop service."""
import ctypes
import json
import os
from pathlib import Path
import secrets
import select
import socket
import sqlite3
import subprocess
import threading
import time

import catalog
import scaling
import original_jp

BRIDGE = Path(__file__).with_name("megulit_bridge.cjs").resolve()
LOCK = threading.RLock()
ERRORS = {
    "LEARNING_DISABLED": "请先在 MeguLit 中启用学习模式",
    "READER_TIMEOUT": "阅读层未就绪，已取消启动",
    "CANCELLED": "MeguLit 请求已过期或连接已断开，请检查阅读层状态",
    "LAUNCH_BUSY": "已有游戏绑定 MeguLit",
    "LIBRARY_CONFLICT": "库中存在其他版本的启动映射，已阻止串版",
    "STEAM_MISMATCH": "未识别到对应的 Steam 安装，请在 MeguLit 中添加并绑定此游戏",
    "GAME_NOT_STARTED": "MeguLit 未确认游戏启动",
    "GAME_PROCESS_EXITED": "原版程序提前退出，请检查正版授权或运行库",
}


def receive(link):
    buf = bytearray()
    while len(buf) < 4096:
        b = link.recv(1)
        if not b:
            raise ConnectionError("MeguLit 服务已断开")
        if b == b"\n":
            result = json.loads(buf)
            if not isinstance(result, dict):
                raise ValueError("MeguLit 返回格式错误")
            return result
        buf.extend(b)
    raise ValueError("MeguLit 响应过长")


def accept(listener, proc, token):
    deadline = time.monotonic() + 35
    listener.settimeout(.5)
    while time.monotonic() < deadline and proc.poll() is None:
        try:
            link, _ = listener.accept()
        except TimeoutError:
            continue
        try:
            link.settimeout(2)
            hello = receive(link)
            if hello == dict(token=token, parent=proc.pid, version=1):
                link.sendall((json.dumps({"confirm": token}) + "\n").encode())
                return link
        except (OSError, ValueError):
            pass
        link.close()
    if proc.poll() is not None:
        raise RuntimeError("MeguLit 在握手前退出，请检查是否已在后台运行或发生了权限切换")
    raise RuntimeError("MeguLit 桌面服务 35 秒内未连接，请退出该实例并检查版本及普通权限设置")


def home_window(pid):
    for hwnd, _ in scaling.windows(pid):
        title = ctypes.create_unicode_buffer(128)
        scaling.u.GetWindowTextW(hwnd, title, len(title))
        if title.value == "MeguLit":
            return hwnd


def close_home(pid):
    hwnd = home_window(pid)
    if hwnd:
        scaling.u.PostMessageW(hwnd, 0x10, 0, 0)


def reading_profile(exe):
    from compatibility import GAMES
    for gid, entry in GAMES.items():
        plane = entry.get("plane")
        if not plane or exe != original_jp.target(gid) or original_jp.digest(exe) != plane["image"]:
            continue
        import cs2_extract
        patch = original_jp.source_dir(gid) / plane["file"]
        area = {k: plane[k] for k in ("client","x","y","w","h")}
        profile = {"image": plane["image"], "area": area, "scenes": {}}
        if patch.is_file() and original_jp.digest(patch) == plane["patch"]:
            profile["scenes"] = cs2_extract.patch_scenes(patch)
        return {"ss": profile}
    return {}


def library_target(tool, game, fallback):
    """Resolve an explicit binding before considering any launcher-side program."""
    mid = game.get("megulit_game_id")
    try:
        rows = catalog.read_megulit(tool)
    except FileNotFoundError:
        rows = []
    except sqlite3.Error as exc:
        raise ValueError("MeguLit 游戏库读取失败，请检查版本或稍后重试") from exc
    if mid:
        hits = [g for g in rows if g["megulit_game_id"] == mid]
        if not hits:
            raise ValueError("MeguLit 绑定已失效，请重新选择条目")
    else:
        hits = catalog.matches(rows, game)
    if len(hits) > 1:
        raise ValueError("发现多个 MeguLit 条目，请指定 megulit_game_id")
    if hits:
        return Path(hits[0]["executable"]), hits[0]["megulit_game_id"]
    exe = fallback()
    if not exe or not Path(exe).is_absolute() or not Path(exe).is_file() or Path(exe).suffix.lower() != ".exe":
        raise ValueError("请设置游戏程序或绑定 MeguLit 条目")
    return Path(exe), None


class Desktop:
    def __init__(self):
        self.proc = self.link = self.tool = None

    def connected(self):
        """Check the owned session without sending a request or consuming a reply."""
        with LOCK:
            if not self.link or not self.proc or self.proc.poll() is not None:
                return False
            try:
                if not select.select([self.link], [], [], 0)[0] or self.link.recv(1, socket.MSG_PEEK):
                    return True
            except (OSError, ValueError):
                pass
            self.link.close()
            self.link = None
            return False

    def open(self, tool, *, library_only=False):
        """Return True for a new process. A shortcut may reuse a standalone library."""
        if self.proc and self.proc.poll() is None:
            if self.tool and tool != self.tool:
                raise RuntimeError("MeguLit 路径已更改，请先退出原实例")
            if library_only or self.connected():
                return False
            raise RuntimeError("联动已断开，请退出 MeguLit 后重试")
        if self.link:
            self.link.close()
            self.link = None
        if any(scaling.path_for(p) == tool for p in {p for _, p in scaling.windows()}):
            if library_only:
                return False
            raise RuntimeError("MeguLit 已运行但未连接当前启动器，请完全退出 MeguLit 后从启动器重试")
        root = tool.parent
        if not all(p.is_file() for p in (tool, BRIDGE, BRIDGE.with_name("megulit_ss.cjs"), root/"services/server.cjs",
                                         root/"services/runtime.cjs", root/"runtime/node.exe")):
            raise FileNotFoundError("MeguLit 桌面组件不完整")
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            token = secrets.token_hex(32)
            env = dict(os.environ, NODE_OPTIONS=f'--require="{BRIDGE.as_posix()}"',
                       GALGAME_SESSION=json.dumps(dict(port=listener.getsockname()[1], token=token)))
            # Native relaunch as administrator loses the channel and is unnecessary.
            # Use the application's regular-user option only during managed startup.
            flag = root / "data/elevation-off.json"
            mark = json.dumps({"launcher": secrets.token_hex(12)}).encode()
            created = False
            try:
                try:
                    with flag.open("xb") as stream:
                        stream.write(mark)
                        created = True
                except FileExistsError:
                    pass
                self.proc = subprocess.Popen([str(tool)], cwd=root, env=env)
                self.tool = tool
                self.link = accept(listener, self.proc, token)
            finally:
                if created and flag.is_file() and flag.read_bytes() == mark:
                    flag.unlink()
        return True

    def request(self, action, timeout=3, **kwargs):
        with LOCK:
            if not self.link or self.proc.poll() is not None:
                raise RuntimeError("MeguLit 未连接")
            self.link.settimeout(timeout)
            payload = dict(action=action, **kwargs)
            try:
                self.link.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode())
                result = receive(self.link)
            except (ValueError, OSError) as exc:
                self.link.close()
                self.link = None
                reason = "响应超时" if isinstance(exc, TimeoutError) else "通信中断"
                raise RuntimeError(f"MeguLit {reason}，请先确认游戏是否已启动，完全退出 MeguLit 后再重试") from exc
            if "error" in result:
                code = result["error"]
                raise RuntimeError(ERRORS.get(code, "MeguLit 启动失败") + f" ({code})")
            return result

    def launch(self, tool, exe, title, *, generic=False, game_id=None, steam_id=None):
        with LOCK:
            self.open(tool)
            options = (dict(generic=True, gameId=game_id, steamId=steam_id)
                       if generic else reading_profile(exe))
            result = self.request("launch", timeout=110, exe=str(exe), title=title,
                                  until=int((time.time()+55)*1000), **options)
            pid = result.get("pid")
            image = Path(result.get("image") or exe)
            if (type(pid) is not int or pid < 1 or scaling.path_for(pid) != image
                    or (not generic and image != exe) or not result.get("id")
                    or (game_id and result["id"] != game_id)):
                raise RuntimeError("MeguLit 未返回可验证的目标游戏进程")
            home = home_window(self.proc.pid)
            if home:
                scaling.u.ShowWindowAsync(home, 7)
            return result

    def attach(self, tool, exe, title, pid):
        with LOCK:
            if scaling.path_for(pid) != exe:
                raise RuntimeError("目标进程已变更")
            self.open(tool)
            return self.request("attach", timeout=65, exe=str(exe), title=title,
                                pid=pid, until=int((time.time()+55)*1000))

    def close(self):
        with LOCK:
            if not self.proc or self.proc.poll() is not None:
                return
            if self.link:
                if self.status().get("pid"):
                    return
                self.link.close()
                self.link = None
            close_home(self.proc.pid)

    def status(self):
        return self.request("status")


desktop = Desktop()
