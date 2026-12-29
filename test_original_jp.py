"""Exercise launch contracts using disposable resources and mocked processes only."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import learning
import original_jp as jp
import server
import study_config


class LaunchTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.multiple(jp, ROOT=root, RUNTIMES=root/"runtime",
                                          LE=root/"LEProc.exe"))
        for name in ("LEProc.exe", "LoaderDll.dll", "LocaleEmulator.dll"):
            (root/name).touch()
        self.gid = "amakano_ss"
        self.src = jp.source_dir(self.gid)
        self.exe = jp.target(self.gid)
        self.zh = self.src/"中文.exe"
        self.game = dict(id=self.gid, title="SS", workdir=str(self.src), launch_type="exe",
                         launch_target=str(self.zh), launch_args=["-chs"],
                         save_dir=str(self.src/"save"))
        (self.src/"config").mkdir(parents=True)
        (self.src/"save").mkdir()
        (self.src/"save/manual").write_bytes(b"original")
        self.zh.touch()
        (self.src/self.exe.name).write_bytes(b"original-executable")
        (self.src/"config/startup.xml").write_bytes(
            b"<save>%USERPROFILE%\\%brand%\\%title%</save>")
        for name in ("scene.int", "fes.int", "config.int", "update01.int"):
            (self.src/name).write_bytes(b"KIF\0\x02\0\0\0__key__.dat\0")
        for name in ("update04.int", "UPDATE09.int", "winmm.dll", "cs2_Crack.exe"):
            (self.src/name).touch()
        jp.prepare(self.gid)
        self.spawn = Mock()
        self.enterContext(patch.multiple(
            server, load_games=Mock(return_value=[self.game]), save_games=Mock(),
            spawn_foreground=self.spawn, user32=Mock(), threading=Mock(),
            _enum_visible_windows=Mock(return_value=[]), bring_new_window_to_front=Mock(),
            ACTIVE=set(), COOLDOWN={}))
        self.enterContext(patch.object(study_config, "CONFIG", root/"study.json"))

    def post(self, body, path="/api/launch"):
        req = Mock(path=path, headers={"Content-Length": "2"})
        req._read_json.return_value = body
        req._send_json.side_effect = lambda data, *args: data
        return server.LauncherHandler.post_action(req)

    def test_isolation(self):
        out = self.exe.parent
        self.assertTrue((out/"update01.int").is_file())
        for name in ("update04.int", "UPDATE09.int", "winmm.dll", "cs2_Crack.exe",
                     self.zh.name, "save/manual"):
            self.assertFalse((out/name).exists())
        self.assertEqual((out/"config/startup.xml").read_bytes(), jp.LOCAL_SAVE)
        self.assertIn(b"USERPROFILE", (self.src/"config/startup.xml").read_bytes())
        self.assertEqual((self.src/"save/manual").read_bytes(), b"original")
        self.assertIn(b"ja-JP", self.exe.with_suffix(".exe.le.config").read_bytes())
        with self.assertRaises(FileExistsError):
            jp.prepare(self.gid)

    def test_variant_and_magpie(self):
        with patch.object(server.scaling, "start", return_value="") as scale:
            reply = self.post(dict(id=self.gid, variant="ja", scaling="lite", auto_backup=True))
        self.assertTrue(reply["ok"], reply)
        self.spawn.assert_called_once_with([str(jp.LE), "-run", str(self.exe)],
                                           cwd=str(self.exe.parent))
        self.assertEqual(scale.call_args.args[0]["workdir"], str(self.exe.parent))
        self.assertEqual(server.threading.Thread.call_args.kwargs["args"][2:], (True, self.exe))
        self.assertEqual(reply["game"]["resolved_target"], str(self.exe))
        self.assertEqual(self.game["launch_target"], str(self.zh))
        self.assertNotIn("launched_variant", self.game)
        self.assertFalse(self.post(dict(id=self.gid))["ok"])

    def test_default_unchanged(self):
        self.assertTrue(self.post(dict(id=self.gid))["ok"])
        self.spawn.assert_called_once_with([str(self.zh), "-chs"], cwd=str(self.src))

    def test_no_fallback(self):
        self.assertFalse(self.post(dict(id=self.gid, variant="other"))["ok"])
        for gid in ("amakano_1", "amakano_2", "unknown"):
            self.assertFalse(jp.status(dict(self.game, id=gid))["ready"])
        for path in (jp.LE, jp.LE.with_name("LoaderDll.dll"), self.exe,
                     self.exe.parent/"scene.int", self.exe.with_suffix(".exe.le.config")):
            data = path.read_bytes()
            path.unlink()
            self.assertFalse(self.post(dict(id=self.gid, variant="ja"))["ok"])
            path.write_bytes(data)
        (self.exe.parent/"UPDATE09.int").touch()
        self.assertFalse(self.post(dict(id=self.gid, variant="ja"))["ok"])
        self.spawn.assert_not_called()

    def test_v3_routing(self):
        games = [self.game]
        cfg = study_config.update(games, self.gid, jp.status(self.game)["study_preset"])
        self.assertEqual((cfg["source"], cfg["clipboard_lang"], cfg["jp_key"], cfg["zh_key"]),
                         ("clipboard", "ja", "J", "C"))
        self.assertEqual(cfg["mode"], "pairs")
        paths = learning.targets(games, study_config.profiles(games, {self.gid: cfg}))
        for p in (self.zh, self.exe):
            self.assertEqual(paths[p], self.gid)
        self.assertNotIn(jp.LE, paths)
        cfg["mode"] = "off"
        self.assertFalse(learning.targets(games, study_config.profiles(games, {self.gid: cfg})))

    def test_session_uses_child_and_separate_snapshots(self):
        with patch.object(server, "wait_for_japanese_game", side_effect=[False, True]), \
             patch.object(server.snapshots, "snapshot") as backup:
            proc = Mock()
            server.track_session(proc, self.gid, True, self.exe)
            backup.assert_not_called()
            server.track_session(proc, self.gid, True, self.exe)
            proc.wait.assert_not_called()
            game = backup.call_args.args[0]
            self.assertEqual(game["id"], self.gid + "_ja")
            self.assertEqual(game["save_dir"], str(self.exe.parent/"save"))
