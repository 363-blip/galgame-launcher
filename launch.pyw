import os
import subprocess
import sys
import threading
import time
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

import server

PORT = server.DEFAULT_PORT
URL = f"http://127.0.0.1:{PORT}/"


def is_server_running():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/ping", timeout=1.2) as r:
            return r.status == 200
    except Exception:
        return False


def find_browser():
    candidates = [os.path.join(os.environ[key], *parts)
                  for parts in [("Microsoft","Edge","Application","msedge.exe"),
                                ("Google","Chrome","Application","chrome.exe")]
                  for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")
                  if os.environ.get(key)]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return ""


def main():
    started_here = False
    if not is_server_running():
        started_here = True
        t = threading.Thread(target=server.start_server, kwargs={"port": PORT, "auto_exit": True}, daemon=False)
        t.start()
        for _ in range(30):
            if is_server_running():
                break
            time.sleep(0.1)

    browser = find_browser()
    profile_dir = os.path.join(BASE_DIR, ".edge_profile")
    os.makedirs(profile_dir, exist_ok=True)

    if browser:
        subprocess.Popen([
            browser,
            f"--app={URL}",
            "--start-maximized",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
        ])
    else:
        os.startfile(URL)

    if started_here:
        # Keep process alive until server shuts down via watchdog / window close
        t.join()


if __name__ == "__main__":
    main()
