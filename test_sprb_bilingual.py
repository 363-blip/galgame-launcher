"""Use disposable mock files; never start either edition."""
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import sprb_bilingual as sp


class BilingualTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.multiple(sp, SOURCE=root / "original", V2=root / "patch",
                                          DEST=root / "new"))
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
