import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import launcher_tools as tools
import platforms
import server


class PortableTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.base = self.root / "Launcher"
        self.base.mkdir()
        self.config = self.base / "launcher-tools.json"
        self.library = self.base / "games.json"
        self.enterContext(patch.multiple(tools, BASE=self.base, ROOT=self.root, CONFIG=self.config))
        self.enterContext(patch.object(server, "GAMES_FILE", str(self.library)))

    def test_empty_then_damaged_library(self):
        self.assertEqual(server.load_games(), [])
        self.assertEqual(json.loads(self.library.read_text()), [])
        for data in ("{", "{}", "[null]"):
            self.library.write_text(data)
            with self.assertRaises(ValueError):
                server.load_games()
            self.assertEqual(self.library.read_text(), data)

    def test_auto_override_and_reset(self):
        for key, (folder, exe, *_) in tools.NAMES.items():
            path = self.root / "Tools" / folder / exe
            path.parent.mkdir(parents=True)
            path.touch()
            self.assertEqual(tools.path(key), path)
            custom = self.base / "custom" / exe
            custom.parent.mkdir(exist_ok=True)
            custom.touch()
            info = tools.update({"tools": {key: "custom"}})[key]
            self.assertEqual(tools.path(key), custom)
            self.assertEqual(info["detected_path"], str(path))
            self.assertEqual(info["source"], "custom")
            self.assertFalse(Path(info["configured"]).is_absolute())
            self.assertTrue(info["available"])
            before = self.config.read_bytes()
            with self.assertRaises(ValueError):
                tools.update({"tools": {key: "missing"}})
            self.assertEqual(before, self.config.read_bytes())
            self.assertEqual(tools.update({"tools": {key: None}})[key]["source"], "auto")

    def test_psp_iso_keeps_emulator_settings(self):
        exe = self.base / "PPSSPPWindows64.exe"
        exe.touch()
        ini = self.base / "memstick/PSP/SYSTEM/ppsspp.ini"
        ini.parent.mkdir(parents=True)
        ini.write_text("[Graphics]\nInternalResolution = 6\nOther = 1\n")
        before = ini.read_bytes()
        tools.update({"tools": {"ppsspp": str(exe)}})
        iso = self.root / "image.cso"
        iso.touch()
        game = dict(id="local", launch_target=str(iso))
        cmd = platforms.psp_command(game)
        self.assertEqual([cmd[0],cmd[-1]], [str(exe),str(iso)])
        profile = Path(cmd[1].removeprefix("--config="))
        self.assertIn("InternalResolution = 6", profile.read_text("utf-8-sig"))
        platforms.psp_command(dict(game, psp_resolution=3))
        self.assertIn("InternalResolution = 3", profile.read_text("utf-8-sig"))
        self.assertEqual(before, ini.read_bytes())

    def test_stock_magpie_fallback(self):
        cfg = self.base / "config/config.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps(dict(profiles=[{}], scalingModes=[dict(name="Lanczos", effects=[])])))
        with patch.object(server.scaling, "log"):
            self.assertTrue(server.scaling.configure(self.base / "game.exe", "game", "quality", tool=self.base))
        data = json.loads(cfg.read_text("utf8"))
        self.assertEqual(data["profiles"][-1]["scalingMode"], 0)
        server.scaling.cleanup(self.base)
        self.assertEqual(json.loads(cfg.read_text("utf8"))["profiles"], [{}])

    def test_multiple_siblings_and_iso(self):
        for name in ("series/a/game.exe", "series/b/game.exe", "psp/game.iso"):
            path = self.root / name
            path.parent.mkdir(parents=True)
            path.touch()
        items, _ = server.scan_new_games(str(self.root))
        self.assertEqual({x["title"] for x in items}, {"a", "b", "psp"})
        self.assertEqual(next(x["launch_target"] for x in items if x["title"] == "psp"),
                         str(self.root / "psp/game.iso"))
