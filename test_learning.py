"""Offline tests only. No real windows, shortcuts, game launches or screen capture."""
import json
from pathlib import Path
from itertools import product
import runpy
import tempfile
import unittest
from unittest.mock import Mock, patch

from learning import HERE, PROFILES, SENREN, targets, remember, vocabulary


class LearningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from library_fixture import examples
        cls.games = examples()
        with patch("launcher_tools.read_library", return_value=cls.games):
            cls.env=runpy.run_path(str(HERE/'study.pyw'))['recognize'].__globals__

    def test_directory_mapping(self):
        mapping=targets(self.games)
        self.assertEqual(set(mapping.values()),set(PROFILES))
        self.assertEqual(len(PROFILES),14)
        self.assertNotIn(Path('C:/other/SenrenBanka.exe'),mapping)
        self.assertEqual(sum(g==SENREN for g in mapping.values()),1)

    def test_favorites(self):
        with tempfile.TemporaryDirectory(dir=HERE) as folder:
            db=Path(folder)/'test.db'
            args=('天気','てんき','天气','いい天気','sample',db)
            self.assertTrue(remember(*args))
            self.assertFalse(remember(*args))
            self.assertEqual(vocabulary(db)[0][:5],args[:5])
            with self.assertRaises(ValueError):
                remember(' ','','','','',db)

    def read(self,output,lang='ja',gid=SENREN,wide=False):
        exe=next(p for p,g in self.env['TARGETS'].items() if g==gid)
        fake=Mock(returncode=0,stdout=output.encode('utf8'))
        with patch.dict(self.env,game_window=lambda:(1,720,gid,10),pid_for=lambda h:10,path_for=lambda p:exe),patch('subprocess.run',return_value=fake) as run:
            result=self.env['recognize'](lang,wide)
            self.assertEqual(run.call_args.args[0][-2:],[lang,'wide' if wide else 'default' if gid==SENREN else 'standard'])
            return result

    def test_ocr(self):
        self.assertIn('そうでしたね',self.read('そうでしたね\tそう\tでし\tた\tね')[1][0]['tokens'])
        self.assertEqual(self.read('天气','zh')[1][0]['tokens'],[])
        self.read('天気','ja','steam_1829980')
        self.read('天気','ja','amakano_ss',True)
        for case in ('NO_ENGINE','BLANK','NO_TEXT',''):
            with self.assertRaises(ValueError):
                self.read(case)

    def test_display(self):
        fake={k:Mock() for k in 'jp cn translation status text tokens result entry heading hint root'.split()}
        fake['tokens'].winfo_children.return_value=[]
        button=Mock()
        fake['button']=Mock(return_value=button)
        with patch.dict(self.env,fake):
            show=self.env['display']
            show(*self.frame('今日','ja'))
            hover=button.bind.call_args.args[1]
            hover(None)
            self.assertIn('今天',fake['result'].config.call_args.kwargs['text'])
            fake['text'].reset_mock()
            show(*self.frame('今天','zh'))
            fake['text'].delete.assert_not_called()
            fake['cn'].insert.assert_called_with('end','今天')
            show(*self.frame('其他','zh','summer_pockets_rb'))
            fake['text'].delete.assert_called_once()
            fake['root'].attributes.assert_not_called()
            fake['root'].lift.assert_not_called()
            fake['root'].after.assert_not_called()

    def frame(self,word,lang,gid=SENREN):
        source,lines=self.read(word,lang,gid)
        return source,lang,lines

    def test_speaker_ocr(self):
        samples = (
            ("【母・都5】", "【母・都子】", ["母","都子"]),
            ("【母・都子】", "【母・都子】", ["母","都子"]),
            ("〔母親･都５〕", "【母親･都子】", ["母親","都子"]),
            ("[母都5]", "【母・都子】", ["母","都子"]),
            ("【汚乃】", "【芳乃】", ["芳乃"]),
            ("【茉5】", "【茉子】", ["茉子"]),
            ("【将臣】", "【将臣】", ["将臣"]),
        )
        for raw,expected,tokens in samples:
            with self.subTest(raw=raw):
                lines=self.read(raw+"\t母\t都\t5\n「5時だよ」\t5\t時\tだ\tよ")[1]
                self.assertEqual(lines[0],dict(text=expected,tokens=tokens))
                self.assertEqual(lines[1]["text"],"「5時だよ」")
                self.assertIn("5",lines[1]["tokens"])
        cn=self.read("（母亲·都5〕\n「已经5点了」","zh")[1]
        self.assertEqual(cn[0],dict(text="【母亲·都子】",tokens=[]))
        self.assertEqual(cn[1]["text"],"「已经5点了」")

    def test_speaker_is_not_applied_to_dialogue(self):
        for sample in ("【学生5】","「都5」","都5","（都5）","【都5】号线","【母・芳乃】"):
            with self.subTest(sample=sample):
                self.assertEqual(self.read(sample)[1][0]["text"],sample)
        self.assertEqual(self.read("【将臣】\n【都5】")[1][1]["text"],"【都5】")
        for game in set(PROFILES)-{SENREN}:
            self.assertEqual(self.read("【母・都5】",gid=game)[1][0]["text"],"【母・都5】")

    def test_merged_header_keeps_dialogue(self):
        lines=self.read("【母・都5】「今日は晴れ」\t母\t都\t5\t今日\tは\t晴れ")[1]
        self.assertEqual(lines[0]["tokens"],["母","都子"])
        self.assertEqual(lines[1]["text"],"「今日は晴れ」")
        self.assertNotIn("5",lines[1]["tokens"])
        self.assertIn("晴れ",lines[1]["tokens"])

    def test_name_lookup_and_favorite(self):
        fake={n:Mock() for n in "text entry status result".split()}
        fake["entry"].get.return_value="都子"
        fake["text"].get.return_value="【母・都子】\n「おはよう」"
        save=Mock(return_value=True)
        with patch.dict(self.env,**fake,last_game=SENREN,remember=save):
            self.env["lookup"]("都子")
            explanation=fake["result"].config.call_args.kwargs["text"]
            self.assertIn("母亲",explanation)
            self.assertNotIn("〔〕",explanation)
            self.env["star"]()
            self.assertEqual(save.call_args.args[0],"都子")
            self.assertIn("母亲",save.call_args.args[2])
            self.assertEqual(self.env["dictionary_entry"]("茉子")[0],"まこ")
            self.env["last_game"]="steam_1277930"
            self.assertIsNone(self.env["dictionary_entry"]("都子"))

    def test_pair_hint_priority(self):
        for same,has_text,failed,again in product((True,False),repeat=4):
            with self.subTest(same=same,has_text=has_text,failed=failed,again=again):
                hint=self.env["pair_hint"](same,has_text,failed,again)
                expected=("仅显示中文" if not (same and has_text) else
                          "未更新" if failed else "上一句" if again else "同一句")
                self.assertIn(expected,hint)

    def test_pair_warnings_and_reset(self):
        fake={n:Mock() for n in "jp cn translation status text tokens result entry heading hint".split()}
        fake["tokens"].winfo_children.return_value=[]
        fake["text"].get.return_value="今日は"
        def status():
            return fake["status"].config.call_args.kwargs["text"]
        with patch.dict(self.env,**fake,button=Mock()):
            show=self.env["display"]
            fail=self.env["failed"]
            ja=self.frame("今日は","ja")
            zh=self.frame("今天","zh")
            show(*ja)
            fail("中文失败","zh")
            show(*zh)
            self.assertIn("同一句",status())
            show(*zh)
            self.assertIn("上一句",status())
            show(*ja)
            fail("日文失败","ja")
            self.assertIn("未更新",fake["jp"].config.call_args.kwargs["text"])
            show(*zh)
            self.assertIn("未更新",status())
            show(*ja)
            show(*zh)
            self.assertIn("同一句",status())
            show(*self.frame("另一款游戏","zh","summer_pockets_rb"))
            self.assertIn("仅显示中文",status())

    def test_filter(self):
        user=Mock()
        user.GetForegroundWindow.return_value=1
        user.IsIconic.return_value=False
        def bounds(h,p):
            p._obj.right,p._obj.bottom=960,540
            return True
        user.GetClientRect.side_effect=bounds
        def title(h,buf,n):
            buf.value='PPSSPP - ULJS-00339'
        path=next(p for p,g in self.env['TARGETS'].items() if g=='amagami_psp')
        with patch.dict(self.env,u=user,windows=lambda:[(1,5)],path_for=lambda pid:path):
            with self.assertRaises(ValueError):
                self.env['game_window']()
            user.GetWindowTextW.side_effect=title
            self.assertEqual(self.env['game_window']()[2],'amagami_psp')
            user.IsIconic.return_value=True
            with self.assertRaises(ValueError):
                self.env['game_window']()


if __name__=='__main__':
    unittest.main()
