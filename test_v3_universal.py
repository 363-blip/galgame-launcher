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
GAMES=json.loads((ROOT/'games.json').read_text('utf-8-sig'))+[NEW]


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
