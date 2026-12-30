import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

import catalog
import megulit
import platforms
import server


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.exe = self.root / "Edition" / "engine.exe"
        self.exe.parent.mkdir()
        self.exe.touch()
        self.tool = self.root / "MeguLit.exe"
        self.tool.touch()
        self.db = self.root / "data/megulit.sqlite"
        self.db.parent.mkdir()
        db = sqlite3.connect(self.db)
        with db:
            db.execute("create table games(id,title,executable,original,removed_at,hidden_at)")
            db.executemany("insert into games values(?,?,?,?,?,?)", [
                (mid,"Novel",str(self.exe),json.dumps({"library":{
                    "engine":"Test", "localeMode":"custom", "launchScript":"personal.cmd"}}),r,h)
                for mid,r,h in [("mine",None,None),("gone",1,None),("hidden",None,1)]])
        db.close()
        self.before = self.db.read_bytes()
        self.enterContext(patch.multiple(server, GAMES_FILE=str(self.root/"games.json"),
                                         MEGULIT=self.tool, ACTIVE=set(), COOLDOWN={}))
        self.enterContext(patch.object(server.snapshots,"save_library"))
        self.game = dict(id="first", launch_type="exe", launch_target=str(self.exe), title="Custom",
                         workdir=str(self.exe.parent), notes="personal", use_locale_emulator=True)

    def request(self, action, body=None):
        req = Mock(path="/api/"+action)
        req._read_json.return_value = body
        req._send_json.side_effect = lambda payload,*a:payload
        method = server.LauncherHandler.do_GET if body is None else server.LauncherHandler.post_action
        return method(req)

    def test_scan_batch_and_repeat(self):
        found = self.request("scan_megulit")
        self.assertEqual(len(found["candidates"]),1)
        item = found["candidates"][0]
        self.assertEqual((item["engine"],item["megulit_game_id"]),("Test","mine"))
        self.assertFalse(item["already_added"])
        self.assertNotIn("launchScript",json.dumps(found))
        result = self.request("import_games",dict(keys=[item["key"]]*2))
        self.assertEqual(len(result["added"]),1)
        self.assertTrue(self.request("scan_megulit")["candidates"][0]["already_added"])
        self.assertFalse(self.request("import_games",dict(all=True))["added"])
        self.assertEqual(len(server.load_games()),1)
        self.assertEqual(self.before,self.db.read_bytes())

    def test_existing_binding_only(self):
        server.save_games([self.game])
        self.assertEqual(self.request("import_games",dict(all=True))["bound"],["first"])
        self.assertEqual(server.load_games(),[dict(self.game,megulit_game_id="mine")])
        self.assertEqual(self.before,self.db.read_bytes())
        self.request("update_game",dict(id="first",megulit_game_id="different"))
        self.assertEqual(self.request("import_games",dict(all=True))["skipped"][0]["reason"],"conflict")
        self.assertEqual(server.load_games()[0]["megulit_game_id"],"different")

    def test_no_implicit_rebinding_or_ambiguous_directory(self):
        fallback = Mock()
        with self.assertRaises(ValueError):
            megulit.library_target(self.tool,dict(self.game,megulit_game_id="gone"),fallback)
        rows = catalog.read_megulit(self.tool)
        with patch.object(catalog,"read_megulit",return_value=rows*2), self.assertRaises(ValueError):
            megulit.library_target(self.tool,self.game,fallback)
        fallback.assert_not_called()
        with self.assertRaises(ValueError):
            self.request("import_games",dict(keys=[],all=True))

    def test_fallback_directory_and_steam(self):
        self.tool.unlink()
        lib = self.root/"steamapps"
        (lib/"common/App").mkdir(parents=True)
        (lib/"appmanifest_42.acf").write_text('"appid" "42"\n"name" "Example"\n"installdir" "App"')
        (lib/"appmanifest_43.acf").write_text('"appid" "43"\n"installdir" ".."')
        with patch.object(platforms,"steam_libraries",return_value=[lib]), patch.object(
                server,"GALGAME_ROOT",str(self.root)):
            found = self.request("scan_megulit")
            self.assertEqual(found["source"],"native")
            self.assertEqual({g["launch_type"] for g in found["candidates"]},{"exe","steam"})
            result = self.request("import_games",dict(all=True))
            self.assertEqual(len(result["added"]),2)
            self.assertFalse(self.request("import_games",dict(all=True))["added"])
            self.assertEqual(platforms.steam_folder("42"),str(lib/"common/App"))

    def test_rescan_failure_preserves_readable_library(self):
        with patch.object(catalog.subprocess, "run", side_effect=OSError("no node")):
            found = catalog.discover([], self.tool, Mock(), rescan=True)
            self.assertEqual(found["source"], "megulit")
            self.assertTrue(found["warning"])
            self.assertEqual(found["candidates"][0]["megulit_game_id"], "mine")
            self.assertEqual(self.before, self.db.read_bytes())

    def test_stale_folder_cannot_bind_an_old_edition(self):
        new = self.root / "New" / "game.exe"
        new.parent.mkdir()
        new.touch()
        game = dict(self.game, launch_target=str(new))
        self.assertEqual(megulit.library_target(self.tool, game, lambda: new), (new, None))
        server.save_games([game])
        self.assertFalse(self.request("import_games", dict(all=True))["bound"])
        self.assertFalse(next(g for g in server.load_games() if g["id"]=="first").get("megulit_game_id"))

    def test_ambiguous_folder_never_picks_first(self):
        server.save_games([dict(self.game, launch_target="", launch_type="folder_auto")])
        other = self.exe.parent / "alternate.exe"
        other.touch()
        rows = catalog.read_megulit(self.tool) + [catalog.entry("Alt", str(other), {}, "second")]
        with patch.object(catalog, "read_megulit", return_value=rows):
            report = self.request("import_games", dict(all=True))
            self.assertFalse(report["bound"])
            self.assertEqual([g["reason"] for g in report["skipped"]], ["conflict", "conflict"])
            server.save_games([])
            self.assertEqual(len(self.request("import_games", dict(all=True))["added"]), 2)
            self.assertFalse(self.request("import_games", dict(all=True))["added"])

    def test_rejected_pid_never_counts_or_scales(self):
        server.save_games([self.game])
        with patch.object(megulit.desktop, "launch", return_value=dict(pid=89, id="mine")), \
                patch.multiple(server.scaling, k=Mock(), path_for=Mock(return_value=Path("wrong.exe")),
                               start=Mock()), patch.object(server, "user32", Mock()):
            result = self.request("launch", dict(id="first", with_megulit=True, minimize_launcher=False))
            self.assertFalse(result["ok"])
            server.scaling.k.CloseHandle.assert_called_once()
            server.scaling.start.assert_not_called()
            self.assertEqual(server.load_games(), [self.game])
            self.assertFalse(server.ACTIVE)

    def test_default_and_steam_track_the_handoff_image(self):
        (self.exe.parent/"save").mkdir()
        child = self.exe.parent/"bin/child.exe"
        child.parent.mkdir()
        child.touch()
        for kind in ("exe","steam"):
            gid = "test_"+kind
            game = dict(self.game,id=gid,launch_type=kind,megulit_game_id="mine",
                        launch_target="42" if kind=="steam" else "not-the-entry.exe",
                        save_dir=str(self.exe.parent/"save"))
            server.save_games([game])
            response = dict(pid=151,id="mine",image=str(child))
            with self.subTest(kind=kind), patch.object(megulit.desktop,"launch",return_value=response) as launch, \
                    patch.multiple(server, threading=Mock(),user32=Mock(),spawn_foreground=Mock()), \
                    patch.multiple(server.scaling,path_for=Mock(return_value=child), k=Mock(),
                                   reveal_game=Mock(return_value=0), start=Mock(return_value=""),
                                   authorization_dialog=Mock(return_value=None)), \
                    patch.object(server.os,"startfile") as shell, patch.object(server.snapshots,"snapshot") as save:
                result = self.request("launch",dict(id=gid,with_megulit=True,minimize_launcher=False))
                self.assertTrue(result["ok"],result)
                self.assertEqual(launch.call_args.args[1],self.exe)
                self.assertEqual(launch.call_args.kwargs["game_id"],"mine")
                self.assertEqual(result["game"]["game_pid"],151)
                scale, preset = server.scaling.start.call_args.args
                self.assertEqual((scale["workdir"],preset),(str(child.parent),"quality"))
                self.assertEqual(scale["resolved_target"],str(child))
                job = server.threading.Thread.call_args.kwargs
                server.scaling.k.WaitForSingleObject.return_value=0
                with patch.object(server.time,"monotonic",side_effect=[10,35]):
                    job["target"](*job["args"],**job["kwargs"])
                self.assertNotIn(gid,server.ACTIVE)
                self.assertEqual(server.load_games()[0]["seconds"],25)
                self.assertEqual(save.call_args.args[0]["id"],gid)
                self.assertEqual(save.call_args.args[0]["save_dir"],game["save_dir"])
                server.spawn_foreground.assert_not_called()
                shell.assert_not_called()
