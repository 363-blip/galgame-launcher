"""Exercise launch contracts using disposable resources and mocked processes only."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, call, patch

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
        self.tool = root/"MeguLit.exe"
        self.tool.touch()
        self.spawn.return_value.poll.return_value = None
        self.enterContext(patch.object(server.scaling, "windows", return_value=[]))
        self.enterContext(patch.multiple(
            server, load_games=Mock(return_value=[self.game]), save_games=Mock(),
            MEGULIT=self.tool,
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
        self.game["use_locale_emulator"] = True
        with patch.object(server.scaling, "start", return_value="") as scale:
            reply = self.post(dict(id=self.gid, variant="ja", scaling="lite", auto_backup=True))
        self.assertTrue(reply["ok"], reply)
        self.spawn.assert_called_once_with([str(jp.LE), "-run", str(self.exe)],
                                           cwd=str(self.exe.parent))
        self.assertEqual(scale.call_args.args[0]["workdir"], str(self.exe.parent))
        self.assertEqual(server.threading.Thread.call_args.kwargs["args"][2:], (True, self.exe))
        self.assertTrue(server.threading.Thread.call_args.kwargs["kwargs"]["japanese_copy"])
        self.assertEqual(reply["game"]["resolved_target"], str(self.exe))
        self.assertEqual(self.game["launch_target"], str(self.zh))
        self.assertNotIn("launched_variant", self.game)
        self.assertFalse(self.post(dict(id=self.gid))["ok"])

    def test_new_plus_is_never_the_legacy_copy(self):
        self.assertIn("amakano_2_plus_jp", jp.target(jp.PLUS).parts)
        with self.assertRaises(ValueError):
            jp.prepare(jp.PLUS)
        self.assertFalse(jp.status(dict(self.game, id=jp.PLUS))["ready"])

    def test_plus_blocked_before_access_to_japanese_copy(self):
        self.game["id"] = jp.PLUS
        with patch.object(jp, "target", side_effect=AssertionError("must not touch install")), \
             patch.object(server.megulit.desktop, "launch") as launch:
            info = server.enrich_game(self.game)
            self.assertTrue(info["ready"])
            self.assertIn("SoftDenchi", info["ready_label"])
            self.assertFalse(info["japanese_launch"]["ready"])
            for linked in (False, True):
                answer = self.post(dict(id=jp.PLUS, variant="ja", with_megulit=linked))
                self.assertFalse(answer["ok"])
                self.assertIn("SoftDenchi", answer["message"])
            launch.assert_not_called()
            self.spawn.assert_not_called()

    def test_summer_separate_manifest_and_savedata(self):
        exe = jp.target(jp.SUMMER)
        (exe.parent / "savedata").mkdir(parents=True)
        exe.write_bytes(b"game")
        (exe.parent / "Gameexe.dat").write_bytes(b"data")
        exe.with_suffix(".exe.le.config").write_bytes(jp.PROFILE)
        (exe.parent / "runtime.json").write_text(jp.json.dumps({
            "sizes": {exe.name: 4, "Gameexe.dat": 4}, "exe_sha256": jp.digest(exe)}))
        game = dict(self.game, id=jp.SUMMER, launch_target=str(exe),
                    workdir=str(exe.parent), save_dir=str(exe.parent / "savedata"))
        self.assertEqual(jp.check(game, full=True), exe)
        self.assertFalse(jp.status(dict(game, save_dir=str(self.src / "save")))["ready"])
        with patch.object(jp, "check", side_effect=ValueError(jp.SUMMER_NOTICE)), \
             patch.object(server, "load_games", return_value=[game]):
            self.assertFalse(server.enrich_game(game)["ready"])
            self.assertFalse(self.post(dict(id=jp.SUMMER))["ok"])
            self.assertFalse(self.post(dict(id=jp.SUMMER, variant="ja", with_megulit=True))["ok"])
            self.spawn.assert_not_called()
        (exe.parent / "unverified.exe").touch()
        with self.assertRaises(ValueError):
            jp.check(game, full=True)

    def test_default_unchanged(self):
        self.assertTrue(self.post(dict(id=self.gid))["ok"])
        self.spawn.assert_called_once_with([str(self.zh), "-chs"], cwd=str(self.src))

    def test_tools_and_bilingual_flags(self):
        req = Mock(path="/api/tools")
        req._send_json.side_effect = lambda data: data
        tools = server.LauncherHandler.do_GET(req)
        self.assertTrue(tools["megulit"]["available"])
        self.assertTrue(tools["locale_emulator"]["available"])
        for gid, native, external in (("steam_1230140", True, False),
                                      (learning.SENREN, True, False),
                                      ("unknown", None, False),
                                      ("summer_pockets_rb", False, True),
                                      (self.gid, False, True)):
            game = server.enrich_game(dict(self.game, id=gid))
            self.assertIs(game["has_native_bilingual"], native)
            self.assertIs(game["needs_external_study_tool"], external)
        self.post(dict(id=self.gid, native_bilingual=True), "/api/update_game")
        self.assertFalse(server.enrich_game(self.game)["needs_external_study_tool"])
        self.assertFalse(self.post(dict(id=self.gid, variant="ja", with_megulit=True))["ok"])
        self.post(dict(id=self.gid, native_bilingual=None), "/api/update_game")
        self.assertTrue(server.enrich_game(self.game)["needs_external_study_tool"])
        self.spawn.assert_not_called()

    def test_shortcut_and_deduplication(self):
        endpoint = "/api/tools/megulit"
        self.assertFalse(self.post({"path": "not-allowed.exe"}, endpoint)["ok"])
        desktop = server.megulit.Desktop()
        with patch.object(server.megulit, "desktop", desktop), \
             patch.object(server.megulit, "accept", return_value=Mock()), \
             patch.object(server.megulit.subprocess, "Popen") as start:
            for rel in ("services/server.cjs", "services/runtime.cjs", "runtime/node.exe"):
                file = self.tool.parent / rel
                file.parent.mkdir(exist_ok=True)
                file.touch()
            (self.tool.parent / "data").mkdir()
            start.return_value.poll.return_value = None
            self.assertTrue(self.post({}, endpoint)["ok"])
            self.assertTrue(self.post({}, endpoint)["ok"])
            start.assert_called_once()
        self.spawn.assert_not_called()
        server.save_games.assert_not_called()

    def test_manual_megulit(self):
        server.scaling.windows.return_value = [(3, 45)]
        with patch.object(server.scaling, "path_for", return_value=self.tool):
            self.assertTrue(server.open_megulit()[0])
        self.spawn.assert_not_called()

    def test_linked_launch(self):
        body = dict(id=self.gid, variant="ja", with_megulit=True)
        with patch.object(server.megulit.desktop, "launch", return_value={"pid": 412, "id": "ml"}) as link, \
             patch.object(server.scaling, "path_for", return_value=self.exe), \
             patch.object(server.scaling, "start", return_value="") as scale, \
             patch.object(server.scaling, "k"):
            result = self.post(body)
            self.assertTrue(result["ok"], result)
            self.assertEqual(scale.call_args.args[1], "quality")
            self.assertEqual(scale.call_args.args[0]["game_pid"], 412)
            self.assertEqual(result["game"]["game_pid"], 412)
            link.assert_called_once_with(self.tool, self.exe, "SS")
            self.assertFalse(self.post(body)["ok"])
        self.spawn.assert_not_called()

    def test_authorization_dialog_is_not_playtime(self):
        body = dict(id=self.gid, variant="ja", with_megulit=True, scaling="quality")
        with patch.object(server.megulit.desktop, "launch", return_value={"pid": 99, "id": "test"}), \
             patch.object(server.scaling, "path_for", return_value=self.exe), \
             patch.object(server.scaling, "reveal_game", return_value=None), \
             patch.object(server.scaling, "authorization_dialog", return_value=55), \
             patch.object(server.scaling, "start") as scale, patch.object(server.scaling, "k") as api:
            result = self.post(body)
            self.assertFalse(result["ok"])
            self.assertIn("SdWrap", result["message"])
            self.assertFalse(server.ACTIVE)
            scale.assert_not_called()
            api.CloseHandle.assert_called_once()
            server.save_games.assert_not_called()

    def test_known_shift_jis_label(self):
        data = b'<?xml encoding="Shift_JIS"?>' + jp.LOCAL_SAVE
        data += "<title>甜蜜女友Second Season</title>".encode("gbk")
        fixed = jp.local_startup(data)
        self.assertIn("アマカノ".encode("cp932"), fixed)
        self.assertEqual(fixed, jp.local_startup(fixed))

    def test_linked_rejections(self):
        body = dict(id=self.gid, variant="ja", with_megulit=True)
        for change in (dict(variant="default"), dict(with_megulit="false"), dict(id="bad")):
            self.assertFalse(self.post({**body, **change})["ok"])
        self.tool.unlink()
        self.assertFalse(self.post(body)["ok"])
        self.assertFalse(server.enrich_game(self.game)["megulit_available"])
        self.spawn.assert_not_called()
        self.tool.touch()
        with patch.object(server.megulit.desktop, "launch", side_effect=OSError("mock")):
            self.assertFalse(self.post(body)["ok"])
        self.spawn.assert_not_called()
        self.assertNotIn(self.gid, server.ACTIVE)
        self.assertNotIn(self.gid, server.COOLDOWN)
        server.save_games.assert_not_called()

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
        with patch.object(server, "wait_for_le_game", side_effect=[False, True]), \
             patch.object(server.snapshots, "snapshot") as backup:
            proc = Mock()
            server.track_session(proc, self.gid, True, self.exe, japanese_copy=True)
            backup.assert_not_called()
            server.track_session(proc, self.gid, True, self.exe, japanese_copy=True)
            proc.wait.assert_not_called()
            game = backup.call_args.args[0]
            self.assertEqual(game["id"], self.gid + "_ja")
            self.assertEqual(game["save_dir"], str(self.exe.parent/"save"))
