"""Optional Magpie integration for the portable Windows launcher."""
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import subprocess
import threading
import time

BASE = Path(__file__).resolve().parent
import launcher_tools
TOOL = None


def tool_dir():
    return TOOL or launcher_tools.path("magpie").parent
LOG = BASE / "scaling.log"
LOCK = threading.Lock()
BUSY = threading.Event()
u, k = c.WinDLL("user32"), c.WinDLL("kernel32")
k.OpenProcess.restype = w.HANDLE
k.CloseHandle.argtypes = [w.HANDLE]
k.QueryFullProcessImageNameW.argtypes = [w.HANDLE,w.DWORD,w.LPWSTR,c.POINTER(w.DWORD)]
k.WaitForSingleObject.argtypes = [w.HANDLE,w.DWORD]
u.GetForegroundWindow.restype = w.HWND
u.GetWindowThreadProcessId.argtypes = [w.HWND,c.POINTER(w.DWORD)]
u.GetClassNameW.argtypes = [w.HWND,w.LPWSTR,c.c_int]
u.GetClientRect.argtypes = [w.HWND,c.POINTER(w.RECT)]
u.GetWindowRect.argtypes = [w.HWND,c.POINTER(w.RECT)]
u.MonitorFromWindow.argtypes = [w.HWND,w.DWORD]
u.MonitorFromWindow.restype = w.HANDLE
u.GetMonitorInfoW.argtypes = [w.HANDLE,c.c_void_p]
u.IsZoomed.argtypes = [w.HWND]
u.IsIconic.argtypes = [w.HWND]
u.PostMessageW.argtypes = [w.HWND,w.UINT,w.WPARAM,w.LPARAM]
u.FindWindowW.restype = w.HWND
u.SetThreadDpiAwarenessContext.argtypes = [c.c_void_p]
u.SetThreadDpiAwarenessContext.restype = c.c_void_p
ENUM = c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
PREFIX = "Galgame · "
MODE = "Galgame · 轻量 2x"
PRESETS = {"lite": MODE, "quality": "Galgame_CuNNy_4x24 (推荐)", "simple": "Lanczos"}
EXCLUDE = {"launcher.exe","unitycrashhandler64.exe","uninst.exe","bootmenu.exe","magpie.exe","setup.exe"}


def log(text):
    try:
        if LOG.exists() and LOG.stat().st_size > 128000:
            LOG.replace(LOG.with_suffix(".previous.log"))
        with LOG.open("a",encoding="utf8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(text) + "\n")
    except OSError:
        pass


def pid_for(hwnd):
    pid=w.DWORD()
    u.GetWindowThreadProcessId(hwnd,c.byref(pid))
    return pid.value


def path_for(pid):
    handle=k.OpenProcess(0x1000,False,pid)
    if not handle:
        return None
    try:
        buf=c.create_unicode_buffer(32768)
        n=w.DWORD(len(buf))
        if k.QueryFullProcessImageNameW(handle,0,buf,c.byref(n)):
            return Path(buf.value)
    finally:
        k.CloseHandle(handle)


def windows(pid=None):
    result=[]
    @ENUM
    def cb(h,_):
        number=pid_for(h)
        if pid is None or pid==number:
            result.append((h,number))
        return True
    u.EnumWindows(cb,0)
    return result


def magpie_open():
    found=set()
    for h,pid in windows():
        if pid in found:
            continue
        found.add(pid)
        path=path_for(pid)
        if path and path.name.lower()=="magpie.exe":
            return True
    return False


def quit_owned(proc):
    if proc.poll() is not None:
        return
    msg=u.RegisterWindowMessageW("WM_MAGPIE_QUIT")
    if msg:
        for h,_ in windows(proc.pid):
            u.PostMessageW(h,msg,0,0)
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        log("Magpie 未响应正常退出请求，已保留托盘实例")


def settings(config):
    # Keep user presets and all unrelated profiles.
    modes=config["scalingModes"]
    if not any(m["name"]==MODE for m in modes):
        modes.append(dict(name=MODE,effects=[
            dict(name=r"CuNNy2\CuNNy-fast-NVL"),
            dict(name="Lanczos",scalingType=1,scale={"x":1.0,"y":1.0})]))
    return config


def save(file, config):
    tmp=file.with_suffix(".launcher.tmp")
    tmp.write_text(json.dumps(config,ensure_ascii=False,indent=4),encoding="utf8")
    os.replace(tmp,file)


def configure(path, cls, preset, *, reading=False, tool=None):
    tool=tool or tool_dir()
    cfg=tool/"config/config.json"
    data=settings(json.loads(cfg.read_text("utf-8-sig")))
    modes=data["scalingModes"]
    def usable(mode):
        return all((tool / "effects" / (effect["name"] + ".hlsl")).is_file()
                   for effect in mode["effects"])

    # A fresh Magpie installation need not contain the optional custom presets.
    quality = PRESETS["quality"]
    if preset == "quality" and not any(m["name"] == quality for m in modes):
        mode = dict(name=quality, effects=[
            dict(name=r"CuNNy2\CuNNy-4x24-NVL"),
            dict(name="Lanczos", scalingType=1, scale={"x": 1.0, "y": 1.0}),
            dict(name=r"Sharpen\AdaptiveSharpen", parameters={"curveHeight": 0.25})])
        if usable(mode):
            modes.append(mode)
    choices = [PRESETS[preset], PRESETS["simple"]]
    index = next((i for name in choices for i, mode in enumerate(modes)
                  if mode["name"] == name and usable(mode)), None)
    if index is None:
        raise ValueError("Magpie 缺少可用的缩放模式或着色器")
    if modes[index]["name"] != choices[0]:
        log("缺少目标超分模式，已回退 Lanczos")
    profiles=data["profiles"]
    profiles[:]=[p for p in profiles if not p.get("name","").startswith(PREFIX+"临时 / ")]
    if any(p.get("pathRule","").casefold()==str(path).casefold() and p.get("classNameRule")==cls for p in profiles):
        log("保留用户已有的同名窗口配置")
        return False
    profiles.append(dict(profiles[0],name=PREFIX+"临时 / "+path.stem,packaged=False,
        pathRule=str(path),classNameRule=cls,launcherPath="",launchParameters="",
        autoScale=1,scalingMode=index,captureMethod=0,multiMonitorUsage=0,
        frameRateLimiterEnabled=True,maxFrameRate=60.0,croppingEnabled=False,
        graphicsCardId=dict(idx=-1,vendorId=0,deviceId=0)))
    if reading:
        # autoScale=1 fills the monitor. Keep DWM composing the reader over Magpie.
        profiles[-1].update(disableDirectFlip=True, fullscreenInitialToolbarState=0)
    save(cfg,data)
    return True


def cleanup(tool=None):
    cfg=(tool or tool_dir())/"config/config.json"
    data=json.loads(cfg.read_text("utf-8-sig"))
    data["profiles"]=[p for p in data["profiles"] if not p.get("name","").startswith(PREFIX+"临时 / ")]
    save(cfg,data)


class Monitor(c.Structure):
    _fields_=[("size",w.DWORD),("screen",w.RECT),("work",w.RECT),("flags",w.DWORD)]


def _under_root(path, root):
    try:
        rp = str(path.resolve()).casefold()
        rr = str(root.resolve()).casefold().rstrip("\\") + "\\"
        return rp.startswith(rr)
    except OSError:
        return False


def _send_alt_enter():
    VK_MENU, VK_RETURN, KEYEVENTF_KEYUP = 0x12, 0x0D, 0x0002
    u.keybd_event(VK_MENU, 0, 0, 0)
    u.keybd_event(VK_RETURN, 0, 0, 0)
    u.keybd_event(VK_RETURN, 0, KEYEVENTF_KEYUP, 0)
    u.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)


def authorization_dialog(pid):
    """Some launch helpers report the licence dialog as a ready game window."""
    for hwnd, _ in windows(pid):
        cls, title = c.create_unicode_buffer(128), c.create_unicode_buffer(256)
        u.GetClassNameW(hwnd, cls, len(cls))
        u.GetWindowTextW(hwnd, title, len(title))
        if cls.value == "#32770" and title.value.casefold() == "sdwrap":
            return hwnd


def reveal_game(pid, target):
    """LE can create the first mode selector with SW_HIDE. Restore only this PID."""
    if path_for(pid) != target:
        return
    blocker = authorization_dialog(pid)
    if blocker:
        u.ShowWindowAsync(blocker, 5)
        return blocker
    dialogs = []
    for hwnd, _ in windows(pid):
        cls = c.create_unicode_buffer(128)
        title = c.create_unicode_buffer(256)
        u.GetClassNameW(hwnd, cls, len(cls))
        u.GetWindowTextW(hwnd, title, len(title))
        if not title.value or cls.value.casefold() == "sdwrap":
            continue
        if u.IsWindowVisible(hwnd) and cls.value not in ("IME", "MSCTFIME UI"):
            return hwnd
        if cls.value not in ("IME", "MSCTFIME UI") and title.value != "kcMenuWindow":
            box = w.RECT()
            if u.GetClientRect(hwnd, c.byref(box)) and box.right >= 600 and box.bottom >= 350:
                if pid_for(hwnd) == pid:
                    u.ShowWindowAsync(hwnd, 5)
                    return hwnd
        if cls.value == "#32770":
            dialogs.append(hwnd)
    if len(dialogs) == 1 and pid_for(dialogs[0]) == pid:
        u.ShowWindowAsync(dialogs[0], 5)
        return dialogs[0]


def candidate(root, allow_fullscreen=False, *, target=None, game_pid=None):
    # Prefer the largest eligible client. Never match the launcher, LE or an
    # unrelated copy by basename; an authenticated PID also pins the exact image.
    fg = u.GetForegroundWindow()
    hits = []
    for h, pid in windows(game_pid):
        if not u.IsWindowVisible(h) or u.IsIconic(h):
            continue
        if not target and not game_pid and h != fg:
            continue
        path = path_for(pid)
        if target and path != target:
            continue
        hit = measure(h, pid, path, root, allow_fullscreen)
        if hit:
            hits.append(hit)
    return max(hits, key=lambda hit: (hit[4]*hit[5], hit[0] == fg), default=None)


def measure(h, pid, path, root, allow_fullscreen):
    if not h or u.IsIconic(h):
        return
    if not allow_fullscreen and u.IsZoomed(h):
        return
    if not path or not _under_root(path, root) or path.name.lower() in EXCLUDE:
        return
    cls=c.create_unicode_buffer(256)
    if not u.GetClassNameW(h,cls,256) or cls.value.casefold() in ("#32770","consolewindowclass","sdwrap"):
        return
    box=w.RECT()
    info=Monitor()
    info.size=c.sizeof(info)
    if not u.GetClientRect(h,c.byref(box)) or not u.GetMonitorInfoW(u.MonitorFromWindow(h,2),c.byref(info)):
        return
    width=info.screen.right-info.screen.left
    height=info.screen.bottom-info.screen.top
    if box.right < 600 or box.bottom < 350:
        return
    if not allow_fullscreen and (box.right>=width or box.bottom>=height):
        return
    return h,pid,path,cls.value,box.right,box.bottom


def watch(root, preset, target=None, game_pid=None):
    def find(full=False):
        return candidate(root, full, target=target, game_pid=game_pid)
    owned=None
    generated=False
    game_handle=None
    try:
        tool = tool_dir()
        u.SetThreadDpiAwarenessContext(-4)
        if magpie_open():
            log("发现手动打开的 Magpie，未接管，请用快捷键缩放")
            return
        last=None
        count=0
        tried_windowed=False
        for _ in range(150):
            time.sleep(.4)
            if game_pid and path_for(game_pid) != target:
                log("目标进程已退出，停止等待超分")
                return
            hit=find()
            if not hit and not tried_windowed:
                fs_hit=find(True)
                if fs_hit and fs_hit[0] == u.GetForegroundWindow() and pid_for(fs_hit[0]) == fs_hit[1]:
                    tried_windowed=True
                    log(f"检测到全屏/最大化老游戏 {fs_hit[2].name}，尝试发送 Alt+Enter 切换窗口化以便超分")
                    if u.GetForegroundWindow() == fs_hit[0]:
                        _send_alt_enter()
                    time.sleep(1.0)
                    continue
            count=count+1 if hit and hit==last else 0
            last=hit
            if count>=3:
                break
        else:
            log(f"60 秒内没有符合条件的游戏窗口 目标={target.name if target else root.name} "
                f"PID={game_pid or '未指定'} 尝试切换窗口化={tried_windowed}")
            return
        h,pid,path,cls,width,height=hit
        game_handle=k.OpenProcess(0x100000,False,pid)
        if not game_handle or magpie_open() or find()!=hit:
            return
        generated=configure(path,cls,preset,reading=bool(game_pid),tool=tool)
        log(f"已锁定 PID={pid} HWND={h} 阅读协同={bool(game_pid)}")
        owned=subprocess.Popen([str(tool/"Magpie.exe"),"-t"],cwd=str(tool))
        log(f"已启动 Magpie {path.name} {cls} {width}x{height} {preset}")
        while k.WaitForSingleObject(game_handle,1500)==258:
            if owned.poll() is not None:
                break
    except Exception as exc:
        log(exc)
    finally:
        try:
            if game_handle:
                k.CloseHandle(game_handle)
            if owned:
                quit_owned(owned)
            if generated and (not owned or owned.poll() is not None):
                cleanup(tool)
        except Exception as exc:
            log(exc)
        BUSY.clear()
        LOCK.release()


def start(game,preset):
    if preset not in PRESETS or game.get("launch_type")=="ppsspp":
        return ""
    pid = game.get("game_pid")
    local = game.get("launch_type", "exe") in ("exe", "folder_auto")
    image = game.get("resolved_target") or (game.get("launch_target") if local else None)
    target = Path(image) if image and (local or pid) else None
    root = target.parent if target else Path(game.get("workdir") or "")
    if not root.is_absolute() or not root.is_dir() or not (tool_dir()/"Magpie.exe").is_file():
        return " · 缺少超分工具或游戏目录"
    if not LOCK.acquire(False):
        return " · 超分正在服务其他游戏"
    BUSY.set()
    threading.Thread(target=watch,args=(root.resolve(),preset,target,pid),
                     daemon=False).start()
    return " · 等待窗口化游戏"
