import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

import dedupe
import ntfs_assets as ntfs
import original_jp as jp


class AssetTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.gid = "amakano_ss"
        self.enterContext(patch.multiple(jp, ROOT=self.root, RUNTIMES=self.root / "OriginalJP"))
        self.src, self.dst = jp.source_dir(self.gid), jp.target(self.gid).parent
        self.src.mkdir(parents=True)
        self.dst.mkdir(parents=True)
        jp.target(self.gid).write_bytes(b"program")
        self.data = b"KIF\0\x02\0\0\0__key__.dat\0".ljust(dedupe.MIN_SIZE, b"a")
        self.sizes = {}
        self.add("bgm.int")

    def add(self, name, src=None, dst=None, readonly=True):
        for folder, data in ((self.src,src), (self.dst,dst)):
            path = folder/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(self.data if data is None else data)
            if readonly:
                path.chmod(stat.S_IREAD)
        self.sizes[name] = path.stat().st_size
        self.write_manifest()

    def write_manifest(self):
        (self.dst/"runtime.json").write_text(json.dumps(
            dict(sizes=self.sizes,exe_sha256=jp.digest(jp.target(self.gid)))),encoding="utf8")

    def test_real_ntfs_preview_commit_idempotence(self):
        src, dst = self.src/"bgm.int", self.dst/"bgm.int"
        src_stat, dst_stat = src.stat(), dst.stat()
        report = dedupe.run(True)
        self.assertEqual(report["eligible_files"],1)
        self.assertEqual(report["released_bytes"],0)
        self.assertEqual(report["estimated_bytes"],dedupe.MIN_SIZE)
        self.assertFalse(src.samefile(dst))
        self.assertTrue(os.path.samestat(dst_stat,dst.stat()))
        result = dedupe.run(False)
        self.assertEqual(result["linked_files"],1)
        self.assertEqual(result["released_bytes"],report["estimated_bytes"])
        self.assertFalse(result["retained_backups"])
        self.assertTrue(src.samefile(dst))
        self.assertTrue(dedupe.same_stat(src_stat,src.stat()))
        self.assertTrue(src.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY)
        self.assertEqual(src.read_bytes(), self.data)
        self.assertEqual(dst.read_bytes(), self.data)
        self.assertEqual(src.stat().st_nlink, 2)
        self.assertEqual(dedupe.run(False)["skipped"], {"already_linked":1})
        self.assertFalse(list(self.dst.glob(".dedupe-*")))

    def test_allowlist_and_path_boundaries(self):
        for name in ("x.exe", "exe.dll", "data.txt", "config.ini", "foo.json",
                     "key.dat", "game.exe.le.config", "image.exe.png", "image.int:ads",
                     "../image00.int", "/image00.int", r"dir\image00.int", "Z:/movie.int",
                     "save01/movie.int", "savedata/CG.png", "SaveState.png", "cache/music.wav",
                     "update01.int","scene.int","config.int","export.int","unknown.int"):
            self.assertFalse(dedupe.safe_relative(name), name)
        for name in ("movie.int","se-20151209.int","image00.INT","pcm_A.int","CG/12.png","sound/1.ogg"):
            self.assertTrue(dedupe.safe_relative(name),name)
        for gid in (jp.PLUS, jp.SUMMER, "../other", "unknown"):
            with self.assertRaises(ValueError):
                dedupe.run(False,[gid])

    def test_filtered_and_hash_mismatch(self):
        self.add("movie.int",dst=self.data[:-1]+b"b")
        self.add("pcm_A.int",readonly=False)
        self.add("image00.int",src=b"x"*dedupe.MIN_SIZE,dst=b"x"*dedupe.MIN_SIZE)
        self.add("save/scene.png")
        self.add("test.ogg",src=b"a",dst=b"a")
        self.add("scene.int")
        self.add("exe.exe")
        self.add("se.int")
        os.link(self.src/"se.int",self.src/"extra.int")
        report = dedupe.run(False)
        self.assertEqual(report["linked_files"],1)
        self.assertEqual(report["skipped"],dict(hash_mismatch=1,not_readonly=1,
                         unknown_format=1,excluded=4,multiple_links=1))
        for name in self.sizes:
            self.assertEqual((self.src/name).samefile(self.dst/name),name=="bgm.int")

    def test_alternate_data_stream_and_disguised_executable(self):
        self.add("movie.int", readonly=False)
        Path(str(self.dst / "movie.int") + ":private").write_bytes(b"other")
        for folder in (self.src,self.dst):
            (folder / "movie.int").chmod(stat.S_IREAD)
        self.add("fake.png", src=b"MZ"+self.data[2:], dst=b"MZ"+self.data[2:])
        report = dedupe.run(True)
        self.assertEqual(report["skipped"], dict(volume_or_streams=1, unknown_format=1))
        self.assertEqual(report["eligible_files"],1)

    def test_no_named_streams_or_other_filesystems(self):
        with patch.object(ntfs,"allocation",return_value=None):
            self.assertEqual(dedupe.run(False)["skipped"], {"volume_or_streams":1})
        self.assertFalse((self.src/"bgm.int").samefile(self.dst/"bgm.int"))

    def test_late_failure_restores_entire_batch(self):
        self.add("movie.int")
        before = {p:p.stat() for folder in [self.src,self.dst] for p in folder.iterdir()}
        real_replace = ntfs.replace
        def fail_second(stage, target):
            if target.name == "movie.int" and stage.suffix != ".old":
                raise PermissionError("locked")
            return real_replace(stage,target)
        with patch.object(ntfs, "replace", side_effect=fail_second), self.assertRaisesRegex(RuntimeError, "已回滚"):
            dedupe.run(False)
        self.assertEqual(set(before), set(self.src.iterdir()) | set(self.dst.iterdir()))
        for file, attrs in before.items():
            self.assertTrue(dedupe.same_stat(attrs, file.stat()))
            self.assertEqual(file.stat().st_nlink,1)

    def test_failed_link_creation_keeps_original_copy(self):
        original = os.link
        def fail_link(src, dst):
            if src.parent == self.src:
                raise PermissionError("failed link")
            original(src,dst)
        with patch.object(os,"link",side_effect=fail_link), self.assertRaisesRegex(RuntimeError,"已回滚"):
            dedupe.run(False)
        self.assertFalse((self.src/"bgm.int").samefile(self.dst/"bgm.int"))
        self.assertFalse(list(self.dst.glob(".dedupe-*")))

    def test_invalid_manifest_and_active_writer(self):
        self.add("movie.int",readonly=False)
        with (self.dst/"movie.int").open("r+b"):
            self.assertEqual(dedupe.run(True)["skipped"], {"inaccessible":1})
        jp.target(self.gid).write_bytes(b"different")
        with self.assertRaises(ValueError):
            dedupe.run(False)
        self.assertFalse((self.src/"bgm.int").samefile(self.dst/"bgm.int"))
