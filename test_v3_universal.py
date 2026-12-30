"""Headless only. Isolated SQLite/config, loopback HTTP and simulated input."""
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch, Mock

import learning
import server
import study_config as config

ROOT=Path(__file__).resolve().parent
NEW=dict(id='custom',title='Example',workdir='C:/Example',launch_target='C:/Example/start.exe')
from library_fixture import examples
GAMES=examples()+[NEW]


class Temporary(unittest.TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config,'CONFIG',self.folder/'config.json'))


class ConfigTests(Temporary):
    def test_defaults(self):
        self.assertEqual(len(config.get(GAMES)),13)
        self.assertEqual(config.get(GAMES,learning.SENREN)['jp_key'],'J')
        self.assertEqual(config.get(GAMES,'custom')['source'],'ocr')
        json.loads((ROOT/'study-config.schema.json').read_text())

    def test_validation(self):
        for value in [dict(source='bad'),dict(processes=['../bad.exe']),dict(debounce_ms=True),
                      dict(jp_key='ALT+J',zh_key='alt+j'),dict(jp_key='x.exe'),dict(foo='a')]:
            with self.assertRaises(ValueError):
                config.update(GAMES,'custom',value)
        self.assertFalse(config.CONFIG.exists())

    def test_atomic(self):
        original=config.update(GAMES,'custom',dict(mode='native',jp_key='ctrl+j',zh_key='C'))
        self.assertEqual(original['jp_key'],'CTRL+J')
        self.assertIn('CTRL+J',config.profiles(GAMES,config.get(GAMES))['custom'][2])
        with patch.object(config.os,'replace',side_effect=OSError),self.assertRaises(OSError):
            config.update(GAMES,'custom',dict(mode='off'))
        self.assertEqual(original,config.get(GAMES,'custom'))
        config.CONFIG.write_text('bad')
        with self.assertRaises(ValueError):
            config.update(GAMES,'custom',dict(mode='off'))
        self.assertEqual(config.CONFIG.read_text(),'bad')


class HTTP(Temporary):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(server,'load_games',return_value=GAMES))
        self.enterContext(patch.object(server.LauncherHandler,'log_message'))
        self.srv=server.ThreadingHTTPServer(('127.0.0.1',0),server.LauncherHandler)
        t=threading.Thread(target=self.srv.serve_forever,args=(.02,),daemon=True)
        t.start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def request(self,route='config',body=None,code=200):
        c=http.client.HTTPConnection('127.0.0.1',self.srv.server_port,timeout=4)
        try:
            c.request('GET' if body is None else 'POST','/api/study/'+route,
                      None if body is None else json.dumps(body),{'Content-Type':'application/json'})
            r=c.getresponse()
            result=json.loads(r.read())
            self.assertEqual(r.status,code,result)
            return result
        finally:
            c.close()

    def test_config_http(self):
        self.assertEqual(len(self.request()['config']),13)
        self.request(body={'game_id':'custom','config':{'source':'clipboard','clipboard_lang':'zh'}})
        self.assertEqual(self.request('config?game_id=custom')['config']['clipboard_lang'],'zh')
        self.request('config?game_id=absent',code=400)
        self.request(body={'game_id':'custom','config':{'source':'invalid'}},code=400)


    def test_import_http(self):
        import pairs
        data=dict(game_id='custom',files=[dict(name='story.csv',content='ja,zh\n今日は晴れです,今天是晴天')])
        with patch.object(pairs,'DB',self.folder/'db.sqlite'):
            self.assertEqual(self.request('import',dict(data,preview=True))['report']['matched'],1)
            self.assertFalse(pairs.DB.exists())
            self.assertEqual(self.request('import',data)['report']['inserted'],1)
            self.request('import',dict(data,game_id='absent'),400)
            self.request('import',dict(data,files=[{'name':'../file.csv','content':'x'}]),400)
            pairs.DB.write_bytes(b'not sqlite')
            self.request('import',data,409)
            self.assertEqual(pairs.DB.read_bytes(),b'not sqlite')


    def test_script_http_to_new_game_clipboard(self):
        import runpy
        import pairs
        body={'game_id':'custom','config':{'source':'clipboard','processes':['story.exe'],
                                          'clipboard_lang':'zh','mode':'pairs'}}
        self.assertTrue(self.request('config',body)['restart_study'])
        files=[dict(name='story.ja.txt',lang='ja',content='voice=vo_007 今日は図書館へ行く'),
               dict(name='story.zh.txt',lang='zh',content='vo_007.ogg 今天去图书馆')]
        with patch.object(pairs,'DB',self.folder/'db.sqlite'):
            report=self.request('import',dict(game_id='custom',files=files))['report']
            self.assertEqual(report['by_method'],{'voice':1})
            self.assertEqual(report['inserted'],1)
            with patch.object(config,'get',return_value=self.request()['config']),patch.object(
                    server.launcher_tools,'read_library',return_value=GAMES):
                app=runpy.run_path(str(ROOT/'study.pyw'))['start_clipboard'].__globals__
            # No real clipboard call, no event loop, no capture.
            self.assertEqual(app['TARGETS'][Path('C:/Example/story.exe')],'custom')
            fake={k:Mock() for k in 'jp cn translation status text tokens result entry heading hint root button notice u'.split()}
            fake['tokens'].winfo_children.return_value=[]
            fake['root'].clipboard_get.return_value='今天去图书馆'
            fake['u'].GetForegroundWindow.return_value=42
            seq=fake['u'].GetClipboardSequenceNumber
            seq.return_value=10
            clock=Mock()
            clock.monotonic.return_value=10
            source=('custom',1,42)
            lookup=pairs.lookup
            with patch.dict(app,**fake,time=clock,identify_foreground=lambda h:source),patch.object(
                    pairs,'lookup',lambda *args:lookup(*args,pairs.DB)):
                app['start_clipboard']()
                poll=fake['root'].after.call_args.args[1]
                fake['root'].clipboard_get.assert_not_called()
                seq.return_value=11
                poll()
                clock.monotonic.return_value=11
                poll()
                self.assertEqual(app['pair_source'],(source,'今日は図書館へ行く','今天去图书馆'))
                self.request('config',{'game_id':'custom','config':{'source':'ocr'}})
                fake['root'].after.reset_mock()
                poll()
                fake['root'].after.assert_not_called()
                fake['root'].clipboard_get.assert_called_once()


class ImportTests(Temporary):
    def setUp(self):
        super().setUp()
        self.db=self.folder/'对照.sqlite3'

    def run_files(self,files,preview=False):
        import importer
        return importer.import_files('custom',files,preview,self.db)

    def scripts(self,ja,zh,scene=''):
        return self.run_files([dict(name=lang+'.txt',lang=lang,scene=scene,content=text)
                               for lang,text in [('zh',zh),('ja',ja)]])

    def test_table_formats(self):
        for suffix,body in [('tsv','\ufeffja\tzh\n今日は晴れです\t今天是晴天'),
                            ('csv','id,zh,ja\n1,"今天是晴天","今日は晴れです"'),
                            ('json',json.dumps({'pairs':[{'ja':'今日は晴れです','zh':'今天是晴天'}]}))]:
            r=self.run_files([dict(name='a.'+suffix,content=body)])
            self.assertEqual((r['matched'],r['coverage']),(1,1))
            self.assertEqual(r['duplicates'],int(suffix!='tsv'))

    def test_voice_wins_even_when_rows_reordered(self):
        import pairs
        r=self.scripts('[scene=A]\nvoice="path/VO_00123.ogg" 雪が降っている\n[vo_002]明日は晴れる',
                       '[scene=B]\nvo_002.wav|明天会放晴\nvoice=vo_00123 正在下雪了')
        self.assertEqual(r['by_method'],{'voice':2})
        self.assertEqual(pairs.lookup('custom','zh','正在下雪了',self.db)[0][0],'雪が降っている')

    def test_scene_line_and_order(self):
        r=self.scripts('scene=a line=01 こんにちは\nb|4|明日は晴れる\n[c]\n今日は雪です',
                       'b|4|明天会放晴\nscene=A line=1 你好啊\n[c]\n今天下雪了')
        self.assertEqual(r['by_method'],{'scene_line':2,'scene_order':1})

    def test_duplicate_missing_and_no_fallback(self):
        r=self.scripts('vo_1 桜が咲いた\nvo_1 空が青い\nvo_2 雪が降る\nline=4 voice=x また明日',
                       'vo_1 樱花开了\nvo_2 下雪了\nline=4 明天见','s')
        self.assertEqual((r['matched'],r['conflicts'],r['unmatched_ja'],r['coverage']),(1,1,3,.25))
        self.assertEqual(r['reasons'],dict(duplicate_voice=1,missing_ja=1,missing_zh=1))

    def test_unsafe_implicit_rows(self):
        r=self.scripts('今日は雪です\n明日は晴れる','明天会放晴','intro')
        self.assertEqual(r['inserted'],0)
        self.assertIn('misaligned_scene',r['reasons'])
        self.assertFalse(self.db.exists())
        self.assertIn('no_anchor',self.scripts('こんにちは','你好')['reasons'])

    def test_bad_and_missing_originals(self):
        data=[dict(name='a.json',content=json.dumps([{'zh':'今天下雪了'},['两个汉化版本的文本','今天放晴了']]))]
        r=self.run_files(data)
        self.assertEqual(r['matched'],0)
        self.assertEqual(r['reasons'],{'invalid_language_or_text':1,'missing_ja_text':1})
        self.assertFalse(self.db.exists())

    def test_database_atomic_abort_and_ambiguous(self):
        import sqlite3
        from contextlib import closing
        import pairs
        pairs.save('custom',[('今日は晴れです','今天晴天')],self.db)
        data=[dict(name='x.tsv',content='今日は晴れです\t今天天气晴朗\n明日は雨です\t明天有雨')]
        with closing(sqlite3.connect(self.db)) as con:
            con.execute("""CREATE TRIGGER fail BEFORE INSERT ON pairs WHEN NEW.zh='明天有雨'
                        BEGIN SELECT RAISE(ABORT,'simulated failure'); END""")
            with self.assertRaises(sqlite3.Error):
                self.run_files(data)
            self.assertEqual(con.execute('select count(*) from pairs').fetchone()[0],1)
            con.execute('DROP TRIGGER fail')
        self.assertEqual(self.run_files(data)['ambiguous_insertions'],1)
        self.assertEqual(pairs.lookup('custom','ja','今日は晴れです',self.db)[1],'ambiguous')

    def test_malformed_batch(self):
        with self.assertRaises(ValueError):
            self.run_files([dict(name='scene.tsv',content='今日は晴れです\t今天天气晴朗\ninvalid')])
        self.assertFalse(self.db.exists())


    def test_scene_filename_and_no_blind_zip(self):
        files=[dict(lang='ja',name='act_02.ja.txt',content='空が青いです\n今日は晴れです'),
               dict(lang='zh',name='act_02_zh-CN.txt',content='天空是蓝色的\n今天天晴了')]
        self.assertEqual(self.run_files(files,True)['by_method'],{'scene_order':2})
        files[1]['name']='act_03_zh.txt'
        self.assertEqual(self.run_files(files,True)['matched'],0)
        self.assertFalse(self.db.exists())

    def test_duplicate_line_and_swapped_voice_block_order(self):
        r=self.scripts('line=2 私は学生です\nline=2 青い空です','line=2 我是学生','school')
        self.assertEqual(r['reasons'],{'duplicate_scene_line':1})
        r=self.scripts('vo_a おはよう\n今日は晴れです\nvo_b また明日',
                       'vo_b 明天见\n今天天晴了\nvo_a 早上好','s')
        self.assertEqual(r['matched'],2)
        self.assertEqual(r['reasons'],{'misaligned_scene':1})

    def test_duplicate_id_in_table(self):
        data='id,ja,zh\n1,今日は晴れです,今天是晴天\n1,明日は雪です,明天下雪了\n2,雨が降る,下雨了'
        r=self.run_files([dict(name='test.csv',content=data)])
        self.assertEqual((r['inserted'],r['conflicts'],r['unmatched_ja']),(1,1,2))



class RoutingTests(Temporary):
    def test_new_game_mode_and_exe_override(self):
        config.update(GAMES,'custom',dict(processes=['child.exe'],mode='native',jp_key='J',zh_key='C'))
        profiles=config.profiles(GAMES,config.get(GAMES))
        paths=learning.targets(GAMES,profiles)
        self.assertEqual(paths[Path('C:/Example/child.exe')],'custom')
        self.assertNotIn(Path('C:/Example/start.exe'),paths)
        self.assertIn('日文 J',profiles['custom'][2])
        config.update(GAMES,'custom',dict(mode='off'))
        self.assertNotIn('custom',config.profiles(GAMES,config.get(GAMES)))

    def test_ambiguous_executable(self):
        games=[NEW,dict(NEW,id='other')]
        for g in games:
            config.update(games,g['id'],dict(source='clipboard'))
        self.assertFalse(learning.targets(games,config.profiles(games,config.get(games))))



class ClipboardTests(Temporary):
    def setUp(self):
        super().setUp()
        self.cfg={'custom':dict(mode='pairs',source='clipboard',clipboard_lang='ja',debounce_ms=250)}
        self.clock=0.0
        self.seq=1
        self.hwnd=42
        self.source=('custom',333,42)
        self.read=Mock(return_value='今日は雪です')
        self.emit=Mock()
        self.ch=learning.ClipboardChannel(self.cfg,lambda:self.seq,lambda:self.hwnd,
                lambda h:self.source,self.read,self.emit,lambda:self.clock)
        self.ch.tick()

    def step(self,new=False,dt=.3,busy=False):
        self.clock+=dt
        if new:
            self.seq+=1
        self.ch.tick(busy)

    def test_default_off_and_old_text(self):
        self.step()
        self.read.assert_not_called()
        blocked=Mock(side_effect=AssertionError('disabled'))
        for cfg in ({},{'x':dict(source='ocr')},{'x':dict(mode='off',source='clipboard')}):
            learning.ClipboardChannel(cfg,*([blocked]*6)).tick()

    def test_debounce_and_dedup(self):
        self.step(True)
        self.step(True,.1)
        self.step(dt=.15)
        self.read.assert_not_called()
        self.step()
        self.emit.assert_called_once_with(self.source,'ja','今日は雪です')
        self.step(True)
        self.step()
        self.emit.assert_called_once()

    def test_background_and_source_change(self):
        self.step(True)
        self.hwnd=55
        self.step()
        self.source=None
        self.step(True)
        self.step()
        self.hwnd=42
        self.source=('custom',334,42)
        self.step()
        self.step()
        self.step(True)
        self.source=('custom',335,42)
        self.step()
        self.read.assert_not_called()
        self.step(True)
        self.step(busy=True)
        self.step()
        self.read.assert_not_called()

    def test_race_during_read(self):
        def change():
            self.seq+=1
            return '今日は雪です'
        self.read.side_effect=change
        self.step(True)
        self.step()
        self.emit.assert_not_called()

    def test_noise(self):
        for sample in ['1234','---','セーブ','https://example.org/日本','C:\\遊戯\\game.exe',
                       'debug: これはログ','あ'*4097,'\ufffd文字','']:
            self.assertEqual(learning.clipboard_text(sample,'ja'),'')
        self.assertEqual(learning.clipboard_text('MENU\n今日も\n今日も\n晴れです','ja'),'今日も\n晴れです')

    def test_pipeline_both_languages(self):
        import runpy
        import pairs
        import importer
        env=runpy.run_path(str(ROOT/'study.pyw'))['display'].__globals__
        fake={k:Mock() for k in 'jp cn translation status text tokens result entry heading hint root button notice'.split()}
        fake['tokens'].winfo_children.return_value=[]
        fake['PROFILES']={'custom':('Example','game.exe','test')}
        fake['TARGETS']={}
        db=self.folder/'library.sqlite3'
        importer.import_files('custom',[dict(name='ja.txt',lang='ja',content='vo_01 今日は図書館へ行く'),
                                        dict(name='zh.txt',lang='zh',content='vo_01 今天去图书馆')],db=db)
        lookup=pairs.lookup
        self.ch.emit=env['receive_clipboard']
        with patch.dict(env,fake),patch.object(pairs,'lookup',lambda *args:lookup(*args,db)),patch('subprocess.run') as proc:
            for lang,txt in [('ja','今日は図書館へ行く'),('zh','今天去图书馆')]:
                self.cfg['custom']['clipboard_lang']=lang
                self.read.return_value=txt
                self.step(True)
                self.step()
                self.assertEqual(env['pair_source'],(self.source,'今日は図書館へ行く','今天去图书馆'))
                self.assertIn('图书馆',env['cn_words'].values())
                self.assertTrue(env['dictionary_entry']('図書館'))
                self.assertIn('剪贴板',fake['notice'].config.call_args.kwargs['text'])
            proc.assert_not_called()
            fake['root'].lift.assert_not_called()
