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

    def test_plain_patch_record_ids_and_ruby(self):
        blob = scene([(48, b"pcm A_002"), (32, br"\$20320;\n\$22909;"),
                      (32, b""), (32, "[町/まち]".encode("gbk")), (32, b"$str20")])
        data = kif(b"scene.cst", blob)
        self.path.write_bytes(data)
        self.assertEqual(cs.patch_scenes(self.path), {"1:A_002,3:,4:": ["你好", "町", ""]})
        self.assertEqual(self.path.read_bytes(), data)

    def test_ambiguous_scene_signature_is_dropped(self):
        from unittest.mock import patch
        blob = scene([(32,b"a"), (32,b"b"), (32,b"c")])
        with patch.object(cs, "chunks", return_value=[(s,0,blob) for s in "abc"]):
            self.assertEqual(cs.patch_scenes(self.path), {})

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


class Preflight(unittest.TestCase):
    def test_structured_anchor_priority_and_missing_original(self):
        row = cs.Dialogue
        zh = [row('s',3,'v1','今天天气很好'), row('s',4,'','明天也去')]
        ja = [row('s',4,'','明日も行こう'), row('a',10,'V1','今日はいい天気です')]
        report = cs.preview('demo', ja, zh)
        self.assertEqual(report['by_method'], {'scene_line':1,'voice':1})
        self.assertEqual(report['inserted'],0)
        self.assertEqual(cs.preview('demo',[],zh)['reasons'],{'missing_ja':2})
        self.assertIsNone(cs.preview('demo',[],[]))
        self.assertEqual(cs.preview('demo', ja, zh+zh)['matched'],0)
        self.assertEqual(cs.preview('demo', ja, [row('',4,'','明天也去')])['matched'],0)
        self.assertEqual(cs.preview('demo', ja, [row('s',4,'','[山/やま]在这里')])['matched'],0)

    def test_only_explicit_original_and_highest_patch(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            jp = root/'scene.int'
            jp.write_bytes(kif(b's.cst',scene([(32,'おはようございます'.encode('cp932'))])))
            for name in ('UPDATE08.int','UPDATE09.int'):
                (root/name).write_bytes(kif(b's.cst',scene([(32,'大家早上好'.encode('gbk'))])))
            self.assertEqual(cs.audit('amakano_ss',root)['preview']['matched'],0)
            result = cs.audit('amakano_ss',root,verified_ja=jp)
            self.assertEqual(result['stats']['shadowed_scripts'],1)
            self.assertEqual(result['preview']['matched'],1)
            with self.assertRaises(ValueError):
                cs.audit('amakano_ss',root,verified_ja=root/'UPDATE09.int')
            self.assertEqual(len(list(root.iterdir())),3)


class LocalSamples(unittest.TestCase):
    """Read local plaintext samples only. No game, GUI, keyboard or production DB."""
    def sample(self, game, voice):
        from contextlib import closing
        folder = cs.games().get(game)
        if not folder or not (folder/cs.PATCHES[game][0]).is_file():
            self.skipTest('Local translation unavailable')
        with closing(cs.patch_dialogue(folder, cs.PATCHES[game], Counter())) as rows:
            return next(r for r in rows if r.voice == voice)

    def test_real_patch_voice_line(self):
        cases = [
            ('amakano_1','A_01_common_04_001','01_common_04',52,'辛苦'),
            ('amakano_1_plus','C_day_koh_015','eventday_k_1106',77,'今天'),
            ('amakano_ss','D_s01_01_032','01_s01_01',1198,'雪国'),
            ('amakano_ss_plus','B_sys_135','eventday_K_0811',94,'山之日'),
            ('amakano_2_plus','AA_01_YU02_005','',205,'今天'),
        ]
        for game,voice,scene_id,number,word in cases:
            with self.subTest(game=game):
                record = self.sample(game,voice)
                self.assertEqual((record.scene,record.line),(scene_id,number))
                self.assertIn(word,record.text)
                self.assertEqual(cs.preview(game, [], [record])['matched'],0)

    def test_real_hover_and_unpaired_switch(self):
        import pairs
        import runpy
        from unittest.mock import Mock, patch
        r = self.sample('amakano_ss','B_s01_02_012')
        env = runpy.run_path(str(Path(cs.__file__).with_name('study.pyw')))['display'].__globals__
        fake = {k:Mock() for k in 'jp cn translation status text tokens result entry heading hint root button lookup'.split()}
        fake['tokens'].winfo_children.return_value = []
        fake['text'].get.return_value = ''
        fake['cn'].get.return_value = r.text
        source = ('amakano_ss',10,1)
        lookup = pairs.lookup
        with TemporaryDirectory() as tmp, patch.dict(env, fake), patch.object(
                pairs,'lookup',lambda *args:lookup(*args,Path(tmp)/'empty.db')):
            env['display'](source,'zh',[dict(text=r.text,tokens=[])])
            env['switch_view']()
            self.assertIsNone(env['pair_source'])
            self.assertIn('未找到',fake['status'].config.call_args.kwargs['text'])
            self.assertIn((r.text.index('前辈'),'前辈'), list(env['chinese_spans'](r.text)))
            self.assertIn('前辈',env['cn_words'].values())
            self.assertFalse(list(Path(tmp).iterdir()))

            tag = next(t for t,w in env['cn_words'].items() if w == '前辈')
            fake['cn'].tag_ranges.return_value = ()
            fake['cn'].tag_names.return_value = (tag,)
            fake['cn'].get.return_value = '前辈'
            env['chinese_lookup'](Mock(),True)
            fake['lookup'].assert_called_once_with('先輩')
            self.assertIn('非原文',fake['result'].config.call_args.kwargs['text'])

    def test_synthetic_cst_to_switch_handler(self):
        import pairs
        import importer
        import runpy
        from unittest.mock import Mock, patch
        report = importer.Report()
        def rows(line, codec):
            raw = scene([(48,b'pcm A_scene_001'),(32,line.encode(codec))])
            return list(cs.candidates(cs.dialogue('test',raw,codec,Counter())))
        ja, zh = '明日も図書館に行きます','明天也要去图书馆'
        importer.align(rows(ja,'cp932'),rows(zh,'gbk'),report)
        source = ('amakano_1',10,1)
        env = runpy.run_path(str(Path(cs.__file__).with_name('study.pyw')))['display'].__globals__
        fake = {k:Mock() for k in 'jp cn translation status text tokens result entry heading hint root button'.split()}
        fake['tokens'].winfo_children.return_value = []
        fake['text'].get.return_value = ja
        fake['cn'].get.return_value = zh
        lookup = pairs.lookup
        with TemporaryDirectory() as tmp, patch.dict(env, fake), patch.object(
                pairs,'lookup',lambda *args:lookup(*args,db)):
            db = Path(tmp)/'test.sqlite3'
            self.assertEqual(report.finish(source[0],False,db)['inserted'],1)
            env['display'](source,'zh',[dict(text=zh,tokens=[])])
            self.assertEqual(env['pair_source'],(source,ja,zh))
            for mode in (1,2,0):
                env['switch_view']()
                self.assertEqual(env['view_mode'],mode)
