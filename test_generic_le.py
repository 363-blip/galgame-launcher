"""Exercise the local API with a temporary library and no real process launches."""
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import original_jp
import server
import study_config


class GenericLaunchTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.le = root / "LEProc.exe"
        self.le.touch()
        self.folder = root / "本地游戏"
        self.exe = self.folder / "game files" / "Example.exe"
        self.exe.parent.mkdir(parents=True)
        self.exe.touch()
        self.profile = self.exe.with_suffix(".exe.le.config")
        self.save = self.folder / "save"
        self.save.mkdir()
        self.enterContext(patch.multiple(original_jp, LE=self.le, RUNTIMES=root / "isolated"))
        self.enterContext(patch.object(study_config, "CONFIG", root / "study.json"))
        self.enterContext(patch.multiple(
            server, GAMES_FILE=str(root / "games.json"), ACTIVE=set(), COOLDOWN={},
            user32=Mock(), threading=Mock(), spawn_foreground=Mock(),
            minimize_launcher_window=Mock(), bring_new_window_to_front=Mock(),
            _enum_visible_windows=Mock(return_value=[(1, 10, "existing")])))
        self.shell = self.enterContext(patch.object(server.os, "startfile"))
        self.enterContext(patch.object(server.snapshots, "save_library"))
        self.backup = self.enterContext(patch.object(server.snapshots, "snapshot"))
        self.scale = self.enterContext(patch.object(server.scaling, "start", return_value=""))
        self.http = self.enterContext(server.ThreadingHTTPServer(
            ("127.0.0.1", 0), server.LauncherHandler))
        worker = threading.Thread(target=self.http.serve_forever, args=(.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(self.http.shutdown)

    def request(self, endpoint, body=None, status=200):
        conn = http.client.HTTPConnection("127.0.0.1", self.http.server_port, timeout=5)
        try:
            if body is None:
                conn.request("GET", "/api/" + endpoint)
            else:
                conn.request("POST", "/api/" + endpoint, json.dumps(body).encode(),
                             {"Content-Type": "application/json"})
            response = conn.getresponse()
            result = json.loads(response.read())
            self.assertEqual(response.status, status, result)
            return result
        finally:
            conn.close()

    def add(self, **kwargs):
        body = dict(title="Example", launch_target=str(self.exe), workdir=str(self.folder),
                    save_dir=str(self.save))
        return self.request("add_game", {**body, **kwargs})["game"]

    def test_fields_round_trip(self):
        for native, needs in [(False, True), (True, False), (None, False)]:
            added = self.add(native_bilingual=native)
            self.assertIs(added["native_bilingual"], native)
            self.assertIs(added["needs_external_study_tool"], needs)
            listed = self.request("games")["games"][0]
            self.assertIs(listed["native_bilingual"], native)
            self.assertIs(listed["has_native_bilingual"], native)
            self.assertIs(listed["needs_external_study_tool"], needs)
        gid = added["id"]
        for native in (False, True, None):
            self.request("update_game", dict(id=gid, native_bilingual=native))
            listed = self.request("games")["games"][0]
            self.assertIs(listed["native_bilingual"], native)
            self.assertIs(listed["needs_external_study_tool"], native is False)
