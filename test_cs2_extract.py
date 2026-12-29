from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zlib

import cs2_extract as cs
import struct


def scene(items):
    strings = bytearray()
    table = bytearray()
    for kind, raw in items:
        table.extend(struct.pack('<I', len(strings)))
        strings.extend(bytes([1, kind])+raw+b'\0')
    body = struct.pack('<II', len(items), 0)+table+strings
    raw = struct.pack('<IIII', len(body), 1, 8, 8+len(table))+body
    compressed = zlib.compress(raw)
    return cs.HEADER.pack(b'CatScene', len(compressed), len(raw))+compressed


def kif(name, data):
    return b'KIF\0'+struct.pack('<I', 1)+cs.ENTRY.pack(name, 80, len(data))+data


class Reader(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'scene.int'
        self.blob = scene([(48,b'pcm B_01_common_01_001'),(33,b'name'),
                           (32,br'\$20320;'+'好啊'.encode('gbk')),(2,b''),
                           (32,'再见'.encode('gbk'))])

    def test_readonly_kif(self):
        data = kif(b'test.cst', self.blob)
        self.path.write_bytes(data)
        self.assertEqual(list(cs.extract(self.path, 'gbk')), [
            cs.Dialogue('test',3,'B_01_common_01_001','你好啊'),
            cs.Dialogue('test',5,'','再见')])
        self.assertEqual(data, self.path.read_bytes())
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_protection_and_invalid_offsets(self):
        data = kif(b'test.cst', self.blob)
        self.path.write_bytes(kif(b'__key__.dat', self.blob))
        with self.assertRaises(cs.ProtectedArchive):
            list(cs.extract(self.path,'cp932'))
        for invalid in (data[:75], data[:-1], data[:72]+bytes(4)+data[76:],
                        data[:92]+bytes(4)+data[96:], data[:-2]+b'xx'):
            self.path.write_bytes(invalid)
            with self.assertRaises(ValueError):
                list(cs.extract(self.path,'cp932'))

    def test_standalone_and_anonymous(self):
        script = self.path.with_suffix('.cst')
        script.write_bytes(scene([(32,'おはよう'.encode('cp932'))]))
        self.assertEqual(list(cs.extract(script,'cp932')), [cs.Dialogue('scene',1,'','おはよう')])
        patch = self.path.with_suffix('.exe')
        patch.write_bytes(b'noise'+self.blob+b'CatScene')
        self.assertEqual(next(cs.extract(patch,'gbk')).scene,'')

    def test_no_guessed_voice_or_text(self):
        stats = Counter()
        data = scene([(48,b'pcm A_001'),(48,b'pcm B_001'),(32,b'abc'),
                      (32,b'\x81'),(48,b'pcm 0 end 90'),(32,b'xyz')])
        self.assertEqual(list(cs.dialogue('s',data,'cp932',stats)),[cs.Dialogue('s',6,'','xyz')])
        self.assertEqual((stats['bad_encoding'],stats['multiple_pcm']), (1,1))
