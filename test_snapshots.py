import tempfile
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch

import snapshots


class SnapshotTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.enterContext(patch.object(snapshots, "ROOT", root / "history"))
        self.folder = root / "game" / "save"
        self.folder.mkdir(parents=True)
        self.game = dict(id="demo", workdir=str(self.folder.parent), save_dir=str(self.folder))
        self.file = self.folder / "progress.dat"
        self.file.write_bytes(b"one")

    def test_restore_preserves_new_files_and_current_progress(self):
        first = snapshots.snapshot(self.game)
        self.file.write_bytes(b"two")
        extra = self.folder / "extra.dat"
        extra.write_bytes(b"extra")
        snapshots.restore(self.game, first)
        self.assertEqual(self.file.read_bytes(), b"one")
        self.assertTrue(extra.exists())
        snapshots.restore(self.game, snapshots.history(self.game)[0])
        self.assertEqual(self.file.read_bytes(), b"two")

    def test_retention(self):
        manual = snapshots.snapshot(self.game)
        for _ in range(7):
            snapshots.snapshot(self.game, True)
        versions = snapshots.history(self.game)
        self.assertEqual(len(versions), 6)
        self.assertIn(manual, versions)

    def test_reject_install_folder_and_program_files(self):
        with self.assertRaises(ValueError):
            snapshots.snapshot(dict(self.game, save_dir=self.game["workdir"]))
        (self.folder / "game.exe").touch()
        with self.assertRaises(ValueError):
            snapshots.snapshot(self.game)


if __name__ == "__main__":
    main()
