"""Offline tests only. No real windows, shortcuts, game launches or screen capture."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock, patch

from learning import HERE, PROFILES, SENREN, targets, remember, vocabulary


class LearningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env=runpy.run_path(str(HERE/'study.pyw'))['recognize'].__globals__
        cls.games=json.loads((HERE/'games.json').read_text('utf-8-sig'))

    def test_directory_mapping(self):
        mapping=targets(self.games)
        self.assertEqual(set(mapping.values()),set(PROFILES))
        self.assertEqual(len(PROFILES),12)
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
