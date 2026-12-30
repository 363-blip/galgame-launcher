"""No UI, network, game process, input, or live DB writes."""
from pathlib import Path
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch, Mock

import pairs
import readings
import learning
import server

ROOT = Path(__file__).resolve().parent
IDS = ('amakano_1','amakano_1_plus','amakano_ss','amakano_ss_plus','amakano_2',
       'amakano_2_plus','summer_pockets_rb','steam_1144400','steam_1277930',
       'steam_1829980','steam_2458530','steam_1230140','steam_1388880')
from library_fixture import examples
GAMES = [g for g in examples() if g['id'] in IDS]
LOCAL_DICTIONARIES = [dict(workdir=g.get('workdir')) for g in server.launcher_tools.read_library(ROOT/'games.json')
                      if g['id'] in IDS]
SAMPLE = ('今日は図書館に行きます。','今天要去图书馆。')


class Study25(unittest.TestCase):
    def setUp(self):
        self.db = Path(self.enterContext(tempfile.TemporaryDirectory()))/'pairs.db'
        self.enterContext(patch.object(server.launcher_tools, 'read_library', return_value=GAMES))

    def test_scope_and_keys(self):
        self.assertEqual({g['id'] for g in GAMES},set(IDS))
        for i,gid in enumerate(IDS):
            self.assertIsNone(pairs.lookup(gid,'zh',SAMPLE[1],self.db)[0])
            self.assertEqual(pairs.save(gid,[SAMPLE,SAMPLE],self.db),1)
            self.assertEqual(pairs.lookup(gid,'ja','「今日は図書館に\n行きます。」',self.db),(SAMPLE,'exact'))
            self.assertEqual(pairs.lookup(gid,'zh',SAMPLE[1],self.db),(SAMPLE,'exact'))
            self.assertIsNone(pairs.lookup(gid,'zh','今天要去图书',self.db)[0])
            self.assertEqual(pairs.remove(gid,*SAMPLE,self.db),1)

    def test_ambiguity(self):
        pairs.save(IDS[0],[SAMPLE,('今日は図書館に行くよ。',SAMPLE[1]),('はい','是的')],self.db)
        self.assertEqual(pairs.lookup(IDS[0],'zh',SAMPLE[1],self.db),(None,'ambiguous'))
        self.assertEqual(len(pairs.candidates(IDS[0],'zh',SAMPLE[1],self.db)),2)
        self.assertEqual(pairs.lookup(IDS[0],'zh','是的',self.db),(None,'short'))

    def test_import_atomic(self):
        f=self.db.with_suffix('.tsv')
        doc='ja\tzh\n'+'\t'.join(SAMPLE)+'\n'
        f.write_text(doc+'坏行\n','utf-8-sig')
        with self.assertRaises(ValueError):
            pairs.import_file(IDS[0],f,self.db)
        self.assertIsNone(pairs.lookup(IDS[0],'ja',SAMPLE[0],self.db)[0])
        f.write_text(doc,'utf-8-sig')
        self.assertEqual(pairs.import_file(IDS[0],f,self.db),1)
        with self.assertRaises(ValueError):
            pairs.validate('这句同样是中文','这句也是中文')

    def test_reading_fallback(self):
        self.assertFalse(readings.Readings([]).parse('試験'))
        d=self.db.parent/'dic'
        d.mkdir()
        (d/'sys.dic').write_bytes(b'broken')
        bad=readings.Readings([dict(id='amakano_2',workdir=str(d.parent))])
        self.assertFalse(bad.parse('試験'))

    def test_local_lexicon(self):
        d=readings.Readings(LOCAL_DICTIONARIES)
        if not any((p/'sys.dic').exists() for p in d.paths):
            self.skipTest('optional dictionary absent')
        parts=d.parse('図書館でご飯を食べた。')
        self.assertTrue(any(x[1:3]==('図書館','としょかん') for x in parts))
        self.assertTrue(any(x[3]=='食べる' for x in parts))

    def installed_examples(self):
        # Never probe or forward a user's real executable to a launch test.
        for game in GAMES:
            folder = self.db.parent / game["id"]
            folder.mkdir()
            exe = folder / (learning.PROFILES[game["id"]][1].split("|")[0] if game["launch_type"] == "steam"
                            else "Example.exe")
            exe.touch()
            yield dict(game, workdir=str(folder), launch_target=str(exe) if game["launch_type"] == "exe"
                       else game["launch_target"])

    def test_launch_with_damaged_study(self):
        # Mock every effect, including shell launches, tracking and library updates.
        for game in self.installed_examples():
            gid=game['id']
            with self.subTest(game=gid), patch.multiple(server,
                    PROFILES={gid:()},load_games=Mock(return_value=[dict(game)]),save_games=Mock(),
                    COOLDOWN={},ACTIVE=set(),_enum_visible_windows=Mock(return_value=[]),
                    user32=Mock(),bring_new_window_to_front=Mock(),
                    spawn_foreground=Mock(),threading=Mock()), patch.object(server.os,'startfile') as steam:
                ok,msg,_=server._launch(gid,False,False)
                self.assertTrue(ok,msg)
                if game['launch_type']=='steam':
                    steam.assert_called_once_with('steam://rungameid/'+str(game['launch_target']))
                    server.spawn_foreground.assert_not_called()
                else:
                    server.spawn_foreground.assert_called_once_with(
                        [game['launch_target']]+list(game.get('launch_args') or []),cwd=game['workdir'])
                    steam.assert_not_called()


    def test_installed_window_paths(self):
        games = list(self.installed_examples())
        allowed=learning.targets(games)
        self.assertEqual(set(allowed.values()),set(IDS))
        for game in games:
            with self.subTest(game=game['id']):
                matches=[p for p,g in allowed.items() if g==game['id'] and p.is_file()]
                self.assertTrue(matches)
                expected = {Path(game['workdir'])}
                if game['id'] in server.original_jp.GAMES:
                    expected.add(server.original_jp.target(game['id']).parent)
                self.assertTrue(all(p.parent in expected or p == Path(game['launch_target']) for p in matches))
                if game['launch_type']=='exe':
                    self.assertIn(Path(game['launch_target']),matches)
                for p in matches:
                    self.assertNotIn(self.db.parent/p.name,allowed)


    def test_panel_for_all_profiles(self):
        import runpy
        env=runpy.run_path(str(ROOT/'study.pyw'))['display'].__globals__
        fake={k:Mock() for k in 'jp cn translation status text tokens result entry heading hint root button'.split()}
        fake['tokens'].winfo_children.return_value=[]
        fake['text'].get.return_value=SAMPLE[0]
        fake['cn'].get.return_value=SAMPLE[1]
        find=pairs.lookup
        with patch.dict(env,fake),patch.object(pairs,'lookup',lambda *args:find(*args,self.db)):
            for gid in IDS:
                source=(gid,100,88)
                pairs.save(gid,[SAMPLE],self.db)
                for lang,raw in zip(('ja','zh'),SAMPLE):
                    env['display'](source,lang,[dict(text='【名字】'+raw,tokens=[])])
                    self.assertEqual(env['pair_source'],(source,*SAMPLE))
                    for mode in [1,2,0]:
                        env['switch_view']()
                        self.assertEqual(env['view_mode'],mode)
                env['failed']('超时','ja')
                self.assertIsNone(env['pair_source'])
                self.assertIsNone(env['current_read'])
                env['switch_view']()
                self.assertEqual(env['view_mode'],0)
            fake['root'].lift.assert_not_called()

    def test_manual_pair_is_only_a_draft(self):
        import runpy
        env=runpy.run_path(str(ROOT/'study.pyw'))['display'].__globals__
        fake={k:Mock() for k in 'jp cn translation status text tokens result entry heading hint root button'.split()}
        fake['tokens'].winfo_children.return_value=[]
        fake['text'].get.return_value=''
        source=(IDS[0],10,1)
        line=lambda txt:[dict(text=txt,tokens=[])]
        with patch.dict(env,fake),patch.object(pairs,'lookup',return_value=(None,'empty')):
            env['display'](source,'zh',line(SAMPLE[1]))
            self.assertIn('没有这句',fake['status'].config.call_args.kwargs['text'])
            env['display'](source,'ja',line(SAMPLE[0]))
            self.assertEqual(env['manual_candidate'][2],SAMPLE[1])
            self.assertIsNone(env['pair_source'])
            env['display']((IDS[0],11,1),'zh',line(SAMPLE[1]))
            self.assertIsNone(env['manual_candidate'])
            env['current_read']=(*env['current_read'][:3],-1000)
            env['display']((IDS[0],11,1),'ja',line(SAMPLE[0]))
            self.assertIsNone(env['manual_candidate'])
            with patch.object(pairs,'lookup',side_effect=sqlite3.DatabaseError('corrupt')):
                env['display'](source,'zh',line(SAMPLE[1]))
                self.assertIn('仍可',fake['status'].config.call_args.kwargs['text'])
                self.assertIsNone(env['pair_source'])


    def test_chinese_glossary_hover_without_japanese_line(self):
        import runpy
        env=runpy.run_path(str(ROOT/'study.pyw'))['chinese_lookup'].__globals__
        fake={k:Mock() for k in 'cn entry result lookup'.split()}
        with patch.dict(env,fake):
            self.assertIn((2,'图书馆'),list(env['chinese_spans']('今天图书馆开放。')))
            env['show_chinese']('前辈')
            cn=fake['cn']
            cn.tag_ranges.return_value=()
            cn.tag_names.return_value=('zh_0',)
            cn.get.return_value='前辈'
            env['chinese_lookup'](Mock(),True)
            fake['lookup'].assert_called_once_with('先輩')
            self.assertIn('非原文',fake['result'].config.call_args.kwargs['text'])
            env['show_chinese']('')
            self.assertFalse(env['cn_words'])


    def test_recheck_after_correcting_ocr(self):
        import runpy
        env=runpy.run_path(str(ROOT/'study.pyw'))['display'].__globals__
        fake={k:Mock() for k in 'jp cn translation status text tokens result entry heading hint root button'.split()}
        fake['tokens'].winfo_children.return_value=[]
        fake['text'].get.return_value=''
        fake['cn'].get.return_value='【同学】'+SAMPLE[1]
        source=(IDS[0],10,1)
        pairs.save(IDS[0],[SAMPLE],self.db)
        find=pairs.lookup
        with patch.dict(env,fake),patch.object(pairs,'lookup',lambda *args:find(*args,self.db)),patch('subprocess.run') as run:
            env['display'](source,'zh',[dict(text=SAMPLE[1].replace('馆','诓'),tokens=[])])
            self.assertIsNone(env['pair_source'])
            env['switch_view']()
            self.assertEqual(env['pair_source'],(source,*SAMPLE))
            env['failed']('未读取','zh')
            env['switch_view']()
            self.assertIsNone(env['pair_source'])
            run.assert_not_called()
