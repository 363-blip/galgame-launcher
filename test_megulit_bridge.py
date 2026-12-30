"""Exercise the actual preload and loopback protocol with an isolated Node host."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock

import megulit


NODE = shutil.which("node") or Path(__file__).resolve().parent.parent / "Tools/MeguLit/runtime/node.exe"


@unittest.skipUnless(Path(NODE).is_file(), "Node runtime required")
class CS2Tests(unittest.TestCase):
    def run_node(self, script):
        subprocess.run([NODE, "-e", """
            const assert = require('node:assert/strict');
            const ss = require('./megulit_ss.cjs');
        """ + script], cwd=megulit.BRIDGE.parent, check=True, timeout=10)

    def test_only_calibrate_uncalibrated_writable_plane(self):
        self.run_node("""
            const profiles = {apply:(p,layer)=>({...p,...layer})};
            const p = {engine:'catsystem2',exeSha256:'ss',draw:{cs2Plane:true}};
            const fix = input => ss.calibrate(profiles,input,{image:'ss',area:{client:[1024,768]}});
            const area = fix(p).placement.dialogueArea;
            assert.deepEqual(area.client,[1024,768]);
            for (const other of [{...p,exeSha256:'other'}, {...p,draw:{}},
                                  {...p,placement:{dialogueArea:area}}, {...p,engine:'other'}])
                assert.equal(fix(other),other);
        """)

    def test_current_text_and_voice_must_match(self):
        self.run_node("""
            const rows = ['one','two','three','four'].map((text,i)=>
                ({text,kind:'dialogue',id:'scene#'+i,voice:i===1?'v1':''}));
            const scenes = {'0:,1:v1,2:,3:':['a','b','c','d']};
            const index = ss.translations(rows,scenes);
            assert.equal(index.lookup('fo ur','scene#3'),'d');
            assert.equal(index.lookup('three','scene#3'),undefined);
            assert.equal(index.lookup('four','scene#2'),undefined);
            assert.equal(ss.translations(rows.slice(1),scenes).count,0);
            assert.equal(ss.translations(rows.map(r=>({...r,voice:''})),scenes).count,0);
            const repeated = rows.map(r=>({...r,id:r.id.replace('scene','replay')}));
            assert.equal(ss.translations([...rows,...repeated],scenes).count,0);
            const partial = ss.translations([...rows,repeated[0]],scenes);
            assert.equal(partial.lookup('one'),null);
            assert.equal(partial.lookup('one','scene#0'),'a');
        """)

    @unittest.skipUnless((megulit.BRIDGE.parent.parent / "Tools/MeguLit/services/study-dialogue.cjs").is_file(),
                         "Optional MeguLit runtime required")
    def test_real_reader_crosses_third_line_without_step_down(self):
        # Exercise the installed runtime without a game, user settings or a network provider.
        self.run_node("""
            const root = require('node:path').resolve('../Tools/MeguLit');
            const {HookNative} = require(root+'/core/hook-native.cjs');
            const {ScriptLineSync} = require(root+'/core/script-line-sync.cjs');
            const profiles = require(root+'/core/profiles/index.cjs');
            const study = require(root+'/services/study-dialogue.cjs');
            const ja = ['朝です。','昼です。','夕方です。','夜です。'];
            const zh = ['早晨。','中午。','傍晚。','夜晚。'];
            const records = ja.map((text,index)=>({id:'test#'+index,text,index,kind:'narration'}));
            const choice = {id:'test',mode:'learn',languages:['ja','zh'],inventory:{current:'ja'}};
            const image = 'a'.repeat(64);
            const runtime = {launchChoice:choice,launcherSS:{id:choice.id,image,area:{client:[1024,768],x:96,y:544,w:832,h:184},scenes:{'0:,1:,2:,3:':zh}}};
            const input = {engine:'catsystem2',exeSha256:image,exe:'test.exe'};
            const before = profiles.profileFor(input);
            ss.install(root,runtime);
            const hooks = {enabled:true,identity:'test',profile:profiles.profileFor(input),
                           scriptSync:new ScriptLineSync([{name:'test',records}])};
            assert.equal(profiles.placesExpected(before),true);
            assert.equal(hooks.profile.draw.cs2Plane,true);
            const reader = {runtime,gameId:choice.id,gal:{hooks},emit:()=>{},active:()=>true,prefs:()=>({})};
            ja.forEach((hookSource,index)=>{
                HookNative.prototype.placesDue.call(hooks,hookSource);
                study.present(reader,{hookSource,hookSequence:index+1},choice);
                assert.equal(reader.studyLine.hookSequence,index+1);
                assert.equal(reader.studyLine.text,hookSource);
                assert.equal(reader.studyLine.assist.text,zh[index]);
                assert.equal(hooks.placeTimer,undefined);
            });
            study.present(reader,{hookSource:'別の場面です。',hookSequence:5},choice);
            assert.equal(reader.studyLine.assist.state,'unverified');
            assert.equal(reader.studyLine.assist.text,undefined);
        """)


@unittest.skipUnless(Path(NODE).is_file(), "Node runtime required")
class DesktopProtocolTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        services = self.root / "services"
        services.mkdir()
        core = self.root / "core"
        core.mkdir()
        self.exe = self.root / "独立游戏.exe"
        self.exe.touch()
        (core / "drm-wrap.cjs").write_text("exports.plan=()=>null;")
        (services / "server.cjs").write_text("""
            if (process.env.NODE_OPTIONS || process.env.GALGAME_SESSION) throw Error("leak");
            const {Runtime} = require('./runtime.cjs');
            new Runtime(process.env.MEGULIT_ROOT);
        """)
        (services / "runtime.cjs").write_text("""
            exports.Runtime = class {
                readerStatus() { return {game:false,phase:this.readerReady?'ready':'standby'}; }
                libraryOnly() { return false; }
                emit(event) { if(event==='reader-wanted') this.readerReady=true; }
            };
        """)
        (services / "import-source.cjs").write_text("exports.targetOf=()=>null;")
        (services / "store.cjs").write_text("""
            exports.openStore=()=>({close(){},prepare(){return {get:id=>global.row?.id===id?global.row:null}}});
        """)
        (services / "launch-options.cjs").write_text("""
            exports.get=()=>({saved:{mode:'learn',languages:['en','zh']}});
        """)
        (services / "library.cjs").write_text("exports.matchGame=()=>global.row;")
        (services / "bridge.cjs").write_text("""
            exports.dispatch = async (req,runtime) => {
                const id='test';
                require('node:fs').appendFileSync('calls',req.action+'\\n');
                if (req.action==='save_game') {
                    global.row={id,executable:req.executable,original:'{}'};
                    return {id};
                }
                if (req.action==='game_locale_mode' && req.japanese) return {};
                if (req.action==='launch_prepare' && req.languages.join()==='en,zh')
                    return {mode:'learn',custom:true};
                if (req.custom) {
                    runtime.playing={id,pid:72,executable:global.row.executable};
                    return {pid:21,action:'launched'};
                }
                if (req.action==='launch_prepare' && req.languages.join()==='ja,zh')
                    return {mode:'learn'};
                if (req.action==='launch' && runtime.readerReady && req.mode==='learn')
                    return {pid:42,action:'launched'};
                throw Error('WRONG_ORDER');
            };
        """)
        listener = self.enterContext(socket.socket())
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        token = "only-for-this-test"
        opts = json.dumps(dict(port=listener.getsockname()[1], token=token))
        env = dict(os.environ, MEGULIT_ROOT=str(self.root), GALGAME_SESSION=opts,
                   NODE_OPTIONS=f'--require="{megulit.BRIDGE.as_posix()}"')
        self.desktop = megulit.Desktop()
        proc = subprocess.Popen([NODE, services/"server.cjs"], cwd=self.root, env=env,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(self.finish, proc)
        self.desktop.proc = proc
        # In production Node's parent is the desktop exe. Here Python is its parent.
        host = Mock(pid=os.getpid(), poll=proc.poll)
        self.desktop.link = self.enterContext(megulit.accept(listener, host, token))

    @staticmethod
    def finish(proc):
        try:
            proc.wait(3)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(3)

    def start(self, exe):
        return self.desktop.request("launch", exe=str(exe), title="SS",
                                    until=int((time.time()+5)*1000))

    def test_expired_request_does_not_register_or_launch(self):
        with self.assertRaisesRegex(RuntimeError, "CANCELLED"):
            self.desktop.request("launch", generic=True, exe=str(self.exe), title="Test", until=1)
        self.assertFalse((self.root / "calls").exists())

    def test_unready_reader_never_dispatches_game(self):
        with self.assertRaisesRegex(RuntimeError, "READER_TIMEOUT"):
            self.desktop.request("launch", generic=True, exe=str(self.exe), title="Test",
                                 until=int(time.time()*1000) + 900)
        self.assertEqual((self.root / "calls").read_text().splitlines(), ["save_game", "launch_prepare"])
        self.assertFalse(self.desktop.status()["ready"])

    def test_real_protocol_and_reuse(self):
        status = self.desktop.status()
        self.assertFalse(status["ready"])
        self.assertEqual(status["translationState"], "idle")
        self.assertEqual(status["sequence"], 0)
        self.assertEqual(self.start(self.exe), {"pid": 42, "id": "test"})
        self.assertTrue(self.desktop.status()["ready"])
        self.start(self.exe)
        actions = (self.root / "calls").read_text().splitlines()
        self.assertEqual(actions, ["save_game", "game_locale_mode"] + ["launch_prepare", "launch"]*2)
        with self.assertRaisesRegex(RuntimeError, "INVALID_REQUEST"):
            self.desktop.request("save_game")

    def test_existing_binding_uses_saved_choice_and_final_pid(self):
        self.start(self.exe)
        req = dict(exe=str(self.exe), generic=True, title="another", until=int((time.time()+5)*1000))
        with self.assertRaisesRegex(RuntimeError, "LIBRARY_CONFLICT"):
            self.desktop.request("launch", gameId="gone", **req)
        result = self.desktop.request("launch", gameId="test", **req)
        self.assertEqual(result, dict(id="test", pid=72, image=str(self.exe)))
        self.assertEqual((self.root / "calls").read_text().splitlines(),
                         ["save_game","game_locale_mode","launch_prepare","launch","launch_prepare","launch"])

    def test_other_edition_never_repointed(self):
        self.start(self.exe)
        other = self.root / "other.exe"
        other.touch()
        with self.assertRaisesRegex(RuntimeError, "LIBRARY_CONFLICT"):
            self.start(other)
        self.assertEqual((self.root / "calls").read_text().count("save_game"), 1)
