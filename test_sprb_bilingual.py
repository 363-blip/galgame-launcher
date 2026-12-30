"""Use disposable mock files; never start either edition."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

import sprb_bilingual as sp
import server


class BilingualTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.multiple(sp, SOURCE=root / "original", V2=root / "patch",
                                          DEST=root / "new", BACKUP=root / "backups"))
        sp.BACKUP.mkdir()
        self.library = root / "games.json"
        self.original = dict(id="summer_pockets_rb", title="1.04", play_count=13,
                             workdir=str(sp.SOURCE), save_dir=str(sp.SOURCE / "save_chs"))
        self.library.write_text(json.dumps([self.original]), encoding="utf-8")
        for folder in (sp.SOURCE, sp.V2, sp.DEST):
            folder.mkdir()
        (sp.SOURCE / "save_chs").mkdir()
        (sp.SOURCE / "save_chs/manual.sav").write_bytes(b"original save")
        (sp.SOURCE / "g00").mkdir()
        self.asset = Path("g00/example.g00")
        (sp.SOURCE / self.asset).write_bytes(b"background")
        self.resources = {self.asset: sp.sha(sp.SOURCE / self.asset)}
        self.archive = self.enterContext(zipfile.ZipFile(io.BytesIO(), "w"))
        (sp.V2 / sp.ENGINE).write_bytes(b"engine fixture")
        self.archive.writestr("还原.bat", "not to be installed")
        for name in sp.BASE:
            (sp.V2 / name).write_bytes(b"base")
            self.archive.writestr(name, b"annotated")
        self.package = list(sp.V2.iterdir())
        self.enterContext(patch.multiple(
            sp, ENGINE_SHA=sp.sha(sp.V2 / sp.ENGINE),
            BASE={name: sp.sha(sp.V2 / name) for name in sp.BASE},
            ANNOTATED={name: hashlib.sha256(b"annotated").hexdigest()
                       for name in sp.BASE}))

    def install(self):
        return sp.assemble(sp.DEST, self.resources, self.package, self.archive)

    def test_share_only_base_assets(self):
        for rel in ("g00/cn__ui.g00", "g00/cg_cn.g00", "dat/data_cn.dbs", "dat/spfont.otf",
                    "save_chs/manual.sav", "Gameexe.dat", "Scene.chs", "game.exe", "koe/m/1.ovk"):
            self.assertFalse(sp.shared_asset(Path(rel)), rel)
        for rel in ("bgm/1.owp", "koe/1.ovk", "mov/1.omv", "wav/1.ogg", "g00/cg.g00"):
            self.assertTrue(sp.shared_asset(Path(rel)), rel)

    def test_isolated_assets_rollback_and_saves(self):
        self.assertEqual(self.install(), (1, len(b"background")))
        self.assertTrue((sp.DEST / self.asset).samefile(sp.SOURCE / self.asset))
        for name in sp.BASE:
            self.assertEqual((sp.DEST / name).read_bytes(), b"annotated")
            backup = sp.DEST / (name + ".orig.bak")
            self.assertEqual(backup.read_bytes(), b"base")
            self.assertFalse(backup.samefile(sp.V2 / name))
        self.assertFalse((sp.DEST / "还原.bat").exists())
        self.assertFalse((sp.DEST / "save_chs").exists())
        self.assertEqual(list((sp.DEST / "savedata").iterdir()), [])
        self.assertEqual((sp.SOURCE / "save_chs/manual.sav").read_bytes(), b"original save")
        with self.assertRaises(FileExistsError):
            sp.build()

    def test_collision_never_writes_through_link(self):
        same_name = sp.V2 / self.asset
        same_name.parent.mkdir()
        same_name.write_bytes(b"patch")
        self.package.append(same_name)
        with self.assertRaisesRegex(ValueError, "冲突"):
            self.install()
        self.assertEqual((sp.SOURCE / self.asset).read_bytes(), b"background")

    def test_bad_resource_stops_before_link(self):
        self.resources[self.asset] = "incorrect"
        with self.assertRaisesRegex(ValueError, "清单"):
            self.install()
        self.assertFalse((sp.DEST / self.asset).exists())

    def test_missing_rollback_or_wrong_overlay(self):
        self.install()
        backup = sp.DEST / "Scene.gbk.orig.bak"
        backup.unlink()
        with self.assertRaisesRegex(ValueError, "回滚"):
            sp.verify_runtime(sp.DEST)
        backup.write_bytes(b"base")
        (sp.DEST / "Gameexe.gbk").write_bytes(b"base")
        with self.assertRaisesRegex(ValueError, "Gameexe.gbk"):
            sp.verify_runtime(sp.DEST)

    def test_registration_is_separate_and_idempotent(self):
        self.install()
        before = self.library.read_bytes()
        self.assertTrue(sp.register(self.library))
        self.assertFalse(sp.register(self.library))
        self.assertEqual(next(sp.BACKUP.glob("*.json")).read_bytes(), before)
        old, new = json.loads(self.library.read_bytes())
        self.assertEqual(old, self.original)
        self.assertEqual(new["id"], sp.ID)
        self.assertEqual(new["play_count"], 0)
        self.assertEqual(new["save_dir"], str(sp.DEST / "savedata"))
        info = server.enrich_game(new)
        for key in ("native_bilingual", "has_native_bilingual", "ready", "can_backup"):
            self.assertTrue(info[key], key)
        self.assertFalse(info["needs_external_study_tool"])
        self.assertFalse(info["use_locale_emulator"])

    def test_replace_only_recognized_unavailable_jp(self):
        self.install()
        jp = server.original_jp
        old = [{"id":jp.SUMMER}, self.original]
        self.library.write_text(json.dumps(old))
        with patch.object(jp, "status", return_value={"ready":True}):
            with self.assertRaises(ValueError):
                sp.register(self.library, replace_unavailable_jp=True)
        self.assertEqual(json.loads(self.library.read_bytes()), old)
        with patch.object(jp, "status", return_value={"reason":jp.SUMMER_NOTICE}):
            self.assertTrue(sp.register(self.library, replace_unavailable_jp=True))
            self.assertFalse(sp.register(self.library, replace_unavailable_jp=True))
        new, original = json.loads(self.library.read_bytes())
        self.assertEqual(new["id"], sp.ID)
        self.assertEqual(new["cover"], "covers/summer_pockets_rb.jpg")
        self.assertEqual(original, self.original)

    def test_missing_engine_blocks_registration_and_fallback(self):
        self.install()
        sp.register(self.library)
        (sp.DEST / sp.ENGINE).unlink()
        (sp.DEST / "SiglusEngine.exe").touch()
        with patch.multiple(server, GAMES_FILE=str(self.library), ACTIVE=set(), COOLDOWN={},
                            spawn_foreground=Mock(), find_best_exe=Mock()):
            ok, message, _ = server.launch_game_by_id(sp.ID, False)
            self.assertFalse(ok)
            self.assertIn(sp.ENGINE, message)
            server.spawn_foreground.assert_not_called()
            server.find_best_exe.assert_not_called()
        with self.assertRaises(ValueError):
            sp.register(self.library)

    def test_launch_only_gbk_with_own_workdir(self):
        self.install()
        sp.register(self.library)
        with patch.multiple(server, GAMES_FILE=str(self.library), ACTIVE=set(), COOLDOWN={},
                            spawn_foreground=Mock(), save_games=Mock(), user32=Mock(),
                            _enum_visible_windows=Mock(return_value=[]), threading=Mock(),
                            bring_new_window_to_front=Mock()):
            ok, message, game = server.launch_game_by_id(sp.ID, False, auto=True)
            self.assertTrue(ok, message)
            server.spawn_foreground.assert_called_once_with(
                [str(sp.DEST / sp.ENGINE)], cwd=str(sp.DEST))
            self.assertEqual(game["save_dir"], str(sp.DEST / "savedata"))
            self.assertEqual(server.threading.Thread.call_args.kwargs["args"][1:],
                             (sp.ID, True, None))

    def test_original_save_path_is_rejected(self):
        self.install()
        sp.register(self.library)
        _, game = json.loads(self.library.read_bytes())
        game["save_dir"] = self.original["save_dir"]
        with self.assertRaisesRegex(ValueError, "独立目录"):
            sp.verify_entry(game)
