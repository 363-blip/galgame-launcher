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
        self.guid = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        self.le.with_name("LEConfig.xml").write_text(
            f'<Profiles><Profile Guid="{self.guid}"><Location>ja-JP</Location></Profile></Profiles>')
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
        self.windows = self.enterContext(patch.object(server.scaling, "windows", return_value=[(1, 10)]))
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

    def test_tool_health_rescan_preserves_custom_config(self):
        with patch.object(server.launcher_tools, "CONFIG", self.folder / "settings.json"):
            data = self.request("tools/config", {"tools":{"locale_emulator":str(self.le)}})
            self.assertEqual(data["tools"]["locale_emulator"]["source"], "custom")
            self.le.unlink()
            scan = self.request("tools/rescan", {})["tools"]
            self.assertEqual(set(scan), set(server.launcher_tools.NAMES))
            for item in scan.values():
                self.assertIn(item["source"], ("auto","custom","missing"))
                self.assertRegex(item["download_url"], r"^https://github\.com/[^/]+/[^/]+/releases$")
                for k in ("description","display_name","status_label"):
                    self.assertTrue(item[k])
            self.assertEqual(scan["locale_emulator"]["source"], "missing")
            self.le.touch()
            self.assertEqual(self.request("tools/rescan", {})["tools"], data["tools"])
            self.request("tools/rescan", {"delete":True}, 400)

    def test_per_game_scaling(self):
        self.assertEqual(self.add()["scaling_mode"], "inherit")
        game = self.add(scaling_mode="quality")
        self.assertEqual(game["scaling_mode"], "quality")
        self.assertEqual(self.request("games")["games"][0]["scaling_mode"], "quality")
        result = self.request("launch", dict(id=game["id"], scaling="lite"))
        self.assertEqual(result["game"]["effective_scaling_mode"], "quality")
        self.assertEqual(self.scale.call_args.args[1], "quality")
        second = self.add(scaling_mode="simple")
        self.request("update_game",dict(id=second["id"], scaling_mode="off"))
        self.scale.reset_mock()
        self.request("launch", dict(id=second["id"], scaling="quality"))
        self.scale.assert_not_called()
        third = self.add(scaling_mode="off")
        response = self.request("launch", dict(id=third["id"], scaling="lite", scaling_mode="simple"))
        self.assertEqual(response["game"]["effective_scaling_mode"], "simple")
        self.assertEqual(response["game"]["scaling_mode"], "off")
        self.assertEqual(self.scale.call_args.args[1], "simple")
        self.assertNotIn("effective_scaling_mode",server.load_games()[0])
        self.assertEqual(server.launch_scaling(dict(with_megulit=True), {}), "quality")
        self.assertEqual(server.launch_scaling(dict(scaling="lite"), dict(scaling_mode="inherit")), "lite")
        self.assertEqual(server.launch_scaling(dict(scaling_mode="quality"), dict(launch_type="ppsspp")), "off")

    def test_invalid_scaling_before_launch(self):
        game = self.add()
        for option in (None, 42, "ultra", [], False):
            for name in ("add_game", "update_game", "launch"):
                self.request(name, dict(id=game["id"], scaling_mode=option), 400)
        self.request("launch", dict(id=game["id"], scaling="ultra"), 400)
        server.spawn_foreground.assert_not_called()

    def test_readonly_progress_and_maintenance_api(self):
        with patch.object(server, "MEGULIT", self.folder / "missing.exe"):
            report = self.request("study/progress")
            self.assertTrue(report["ok"])
            self.assertFalse(report["available"])
            self.assertEqual(len(report["last_7_days"]),7)
        for body in ({}, {"preview":"false"}, {"preview":False,"dir":"."},
                     {"preview":0}, {"preview":True,"game_ids":[]},
                     {"preview":False, "game_ids":[server.original_jp.PLUS]}):
            self.request("tools/dedupe_hardlinks",body,400)
        with patch.object(server.dedupe, "eligible_ids", return_value=[]):
            result = self.request("tools/dedupe_hardlinks", {"preview":True})
            self.assertEqual(result["estimated_bytes"], 0)
        server.ACTIVE.add("running")
        self.request("tools/dedupe_hardlinks", {"preview":False},409)
        self.assertFalse(server.dedupe.LOCK.locked())

    def test_fields_round_trip(self):
        for native, needs in [(False, True), (True, False), (None, False)]:
            added = self.add(use_locale_emulator=True, native_bilingual=native)
            self.assertIs(added["native_bilingual"], native)
            self.assertIs(added["needs_external_study_tool"], needs)
            listed = self.request("games")["games"][0]
            self.assertIs(listed["use_locale_emulator"], True)
            self.assertIs(listed["native_bilingual"], native)
            self.assertIs(listed["has_native_bilingual"], native)
            self.assertIs(listed["needs_external_study_tool"], needs)
        gid = added["id"]
        for flag in (False, True):
            changed = self.request("update_game", dict(id=gid, use_locale_emulator=flag))
            self.assertIs(changed["game"]["use_locale_emulator"], flag)
        for native in (False, True, None):
            self.request("update_game", dict(id=gid, native_bilingual=native))
            listed = self.request("games")["games"][0]
            self.assertIs(listed["native_bilingual"], native)
            self.assertIs(listed["needs_external_study_tool"], native is False)
            self.assertTrue(listed["use_locale_emulator"])
        self.assertFalse(self.profile.exists())

    def test_invalid_fields_rejected_without_write(self):
        game = self.add()
        before = server.load_games()
        for key in ("use_locale_emulator", "native_bilingual"):
            for value in [1, 0, "false", [], {}] + ([None] if key == "use_locale_emulator" else []):
                for route in ("add_game", "update_game"):
                    body = {"title": "changed", "id": game["id"], key: value}
                    result = self.request(route, body, 400)
                    self.assertFalse(result["ok"])
                    self.assertIn(key, result["message"])
        self.assertEqual(server.load_games(), before)

    def test_defaults_and_legacy_library(self):
        added = self.add()
        self.assertFalse(added["use_locale_emulator"])
        self.assertIsNone(added["native_bilingual"])
        old = server.load_games()[0]
        del old["use_locale_emulator"], old["native_bilingual"]
        server.save_games([old])
        listed = self.request("games")["games"][0]
        self.assertIs(listed["use_locale_emulator"], False)
        self.assertIsNone(listed["native_bilingual"])
        self.assertEqual(server.load_games(), [old])
        self.assertTrue(self.request("launch", dict(id=added["id"]))["ok"])
        server.spawn_foreground.assert_called_once_with([str(self.exe)], cwd=str(self.folder))
        self.assertFalse(self.profile.exists())

    def test_edit_moves_default_workdir_but_keeps_save_and_binding(self):
        game = self.add(workdir=str(self.exe.parent), megulit_game_id="pinned")
        new = self.exe.parent / "日本語" / "Novel.exe"
        new.parent.mkdir()
        new.touch()
        self.request("update_game", dict(id=game["id"], launch_target=new.as_posix()))
        stored, = server.load_games()
        self.assertEqual(Path(stored["workdir"]), new.parent)
        self.assertEqual(stored["save_dir"], str(self.save))
        self.assertEqual(stored["megulit_game_id"], "pinned")
        self.request("update_game", dict(id=game["id"], launch_target=str(self.exe),
                                         workdir=str(new.parent)))
        self.assertEqual(Path(server.load_games()[0]["workdir"]), self.exe.parent)

    def test_legacy_stale_directory_direct_and_le(self):
        new = self.folder.parent / "別のゲーム" / "Game.exe"
        new.parent.mkdir()
        new.touch()
        for le in (False, True):
            with self.subTest(le=le):
                game = self.add(use_locale_emulator=le)
                games = server.load_games()
                games[0]["launch_target"] = new.as_posix()
                server.save_games(games)
                result = self.request("launch", dict(id=game["id"], scaling="lite"))
                self.assertTrue(result["ok"], result)
                call = server.spawn_foreground.call_args
                self.assertEqual(Path(call.kwargs["cwd"]), new.parent)
                self.assertEqual(Path(call.args[0][-1]), new)
                self.assertEqual(Path(self.scale.call_args.args[0]["workdir"]), new.parent)
                self.assertEqual(server.load_games()[0]["save_dir"], str(self.save))

    def test_missing_explicit_target_does_not_launch_old_exe(self):
        game = self.add()
        self.request("update_game", dict(id=game["id"], launch_target=str(self.exe.with_name("lost.exe"))))
        self.assertFalse(self.request("launch", dict(id=game["id"]))["ok"])
        server.spawn_foreground.assert_not_called()
        self.shell.assert_not_called()

    def test_le_tracks_game_and_backs_up_configured_save(self):
        game = self.add(use_locale_emulator=True, launch_args=["-lang", "ja JP"])
        gid = game["id"]
        body = self.request("launch", dict(id=gid, scaling="lite", auto_backup=True))
        self.assertTrue(body["ok"], body)
        server.spawn_foreground.assert_called_once_with(
            [str(self.le), "-runas", self.guid, str(self.exe), "-lang", '"ja JP"'], cwd=str(self.folder))
        self.assertFalse(self.profile.exists())
        self.assertEqual(self.scale.call_args.args[0]["workdir"], str(self.exe.parent))
        self.assertEqual(body["game"]["resolved_target"], str(self.exe))
        self.assertEqual(body["game"]["workdir"], str(self.folder))
        self.assertFalse(self.request("launch", dict(id=gid))["ok"])
        job = server.threading.Thread.call_args.kwargs
        self.windows.return_value = [(1, 10), (2, 11), (3, 12)]
        kernel = Mock()
        kernel.WaitForSingleObject.return_value = 0
        with patch.object(server.scaling, "k", kernel), \
             patch.object(server.scaling, "reveal_game", return_value=3) as reveal, \
             patch.object(server.scaling, "authorization_dialog", return_value=None), \
             patch.object(server.scaling, "path_for", side_effect=lambda pid:
                          self.le if pid == 11 else self.exe), \
             patch.object(server, "_force_foreground_hwnd") as focus, \
             patch.object(server, "time") as clock:
            clock.monotonic.side_effect = [100, 100, 101, 152]
            job["target"](*job["args"], **job["kwargs"])
        reveal.assert_called_once_with(12, self.exe)
        focus.assert_called_once_with(3)
        kernel.OpenProcess.assert_called_once_with(0x100000, False, 12)
        kernel.WaitForSingleObject.assert_called_once()
        kernel.CloseHandle.assert_called_once()
        server.spawn_foreground.return_value.wait.assert_not_called()
        self.assertEqual(server.load_games()[0]["seconds"], 52)
        self.assertNotIn(gid, server.ACTIVE)
        source, automatic = self.backup.call_args.args
        self.assertTrue(automatic)
        self.assertEqual((source["id"], source["save_dir"]), (gid, str(self.save)))

    def test_le_authorization_dialog_is_not_a_game_session(self):
        gid = self.add(use_locale_emulator=True)["id"]
        self.request("launch", dict(id=gid, auto_backup=True))
        job = server.threading.Thread.call_args.kwargs
        self.windows.return_value = [(1, 10), (3, 12)]
        kernel = Mock()
        with patch.multiple(server.scaling, k=kernel, path_for=Mock(return_value=self.exe),
                            reveal_game=Mock(return_value=3), authorization_dialog=Mock(return_value=3)), \
                patch.object(server, "_force_foreground_hwnd"):
            job["target"](*job["args"], **job["kwargs"])
        kernel.WaitForSingleObject.assert_not_called()
        kernel.CloseHandle.assert_called_once()
        self.assertNotIn(gid, server.ACTIVE)
        self.backup.assert_not_called()

    def test_folder_auto_keeps_existing_profile(self):
        self.profile.write_bytes(b"custom profile")
        game = self.add(launch_type="folder_auto", launch_target="", use_locale_emulator=True)
        result = self.request("launch", {"id": game["id"]})
        self.assertTrue(result["ok"], result)
        server.spawn_foreground.assert_called_once_with(
            [str(self.le), "-run", str(self.exe)], cwd=str(self.exe.parent))
        self.assertEqual(self.profile.read_bytes(), b"custom profile")

    def test_missing_window_releases_lock_without_backup(self):
        gid = self.add(use_locale_emulator=True)["id"]
        self.assertTrue(self.request("launch", dict(id=gid, auto_backup=True))["ok"])
        job = server.threading.Thread.call_args.kwargs
        with patch.object(server, "time") as clock:
            clock.monotonic.side_effect = [100, 100, 101, 161]
            job["target"](*job["args"], **job["kwargs"])
        self.assertNotIn(gid, server.ACTIVE)
        self.assertEqual(server.load_games()[0].get("seconds", 0), 0)
        self.backup.assert_not_called()

    def test_profile_creation_blocked(self):
        self.profile.mkdir()
        game = self.add(use_locale_emulator=True)
        result = self.request("launch", {"id": game["id"]})
        self.assertFalse(result["ok"])
        self.assertIn("LE 配置", result["message"])
        self.assertTrue(self.profile.is_dir())
        server.spawn_foreground.assert_not_called()
        self.assertFalse(server.ACTIVE)

    def test_toggle_affects_next_launch(self):
        game = self.add(use_locale_emulator=True, native_bilingual=False)
        self.request("update_game", dict(id=game["id"], use_locale_emulator=False))
        self.le.unlink()
        self.assertTrue(self.request("launch", {"id": game["id"]})["ok"])
        server.spawn_foreground.assert_called_once_with([str(self.exe)], cwd=str(self.folder))
        self.assertFalse(self.profile.exists())

    def test_le_missing_no_fallback_or_stats(self):
        game = self.add(use_locale_emulator=True)
        self.le.unlink()
        self.assertFalse(self.request("games")["games"][0]["ready"])
        result = self.request("launch", dict(id=game["id"], scaling="quality"))
        self.assertFalse(result["ok"])
        self.assertIn("LEProc.exe", result["message"])
        self.assertFalse(self.profile.exists())
        server.spawn_foreground.assert_not_called()
        server.minimize_launcher_window.assert_not_called()
        self.scale.assert_not_called()
        self.assertFalse(server.ACTIVE or server.COOLDOWN)
        self.assertEqual(server.load_games()[0]["play_count"], 0)

    def test_v4_http_scan_import_and_binding(self):
        with patch.object(server, "MEGULIT", self.folder / "missing.exe"), \
                patch.object(server.platforms, "steam_libraries", return_value=[]), \
                patch.object(server, "GALGAME_ROOT", str(self.folder)), \
                patch.object(server.launcher_tools, "CONFIG", self.folder / "tools.json"):
            found = self.request("scan_megulit?source=auto")
            self.assertEqual(found["source"], "native")
            key = found["candidates"][0]["key"]
            result = self.request("import_games", dict(source="native", keys=[key]))
            gid, = result["added"]
            self.request("update_game", dict(id=gid, megulit_game_id="game-test"))
            self.assertEqual(self.request("games")["games"][0]["megulit_game_id"], "game-test")
            self.request("update_game", dict(id=gid, megulit_game_id=None))
            self.assertIsNone(self.request("games")["games"][0]["megulit_game_id"])
            self.request("import_games", dict(all=True, keys=[key]), 400)
            self.request("scan_megulit?source=megulit", status=400)
            self.request("tools/config", {"tools":{"locale_emulator":str(self.le)}})
            self.assertEqual(self.request("tools/config")["tools"]["locale_emulator"]["path"], str(self.le))
            self.request("tools/config", {"tools":{"locale_emulator":None}})
            status = self.request("tools/config")["tools"]["locale_emulator"]
            self.assertEqual(status["source"], "auto" if status["available"] else "missing")
            self.assertIsNone(status["configured"])

    def test_steam_and_ppsspp_ignore_le(self):
        self.le.unlink()
        steam = self.add(launch_type="steam", launch_target="123", use_locale_emulator=True)
        self.assertTrue(self.request("launch", {"id": steam["id"]})["ok"])
        self.shell.assert_called_once_with("steam://rungameid/123")
        iso = self.folder / "test.iso"
        iso.touch()
        psp = self.add(launch_type="ppsspp", launch_args=[str(iso)], psp_resolution=0,
                       use_locale_emulator=True, native_bilingual=False)
        self.assertFalse(psp["needs_external_study_tool"])
        self.assertTrue(self.request("launch", {"id": psp["id"]})["ok"])
        server.spawn_foreground.assert_called_once_with(
            [str(self.exe), str(iso)], cwd=str(self.folder))
        self.assertFalse(self.profile.exists())
