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
        (services / "store.cjs").write_text("exports.openStore=()=>({close(){}});")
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

    def test_real_protocol_and_reuse(self):
        self.assertFalse(self.desktop.status()["ready"])
        self.assertEqual(self.start(self.exe), {"pid": 42, "id": "test"})
        self.assertTrue(self.desktop.status()["ready"])
        self.start(self.exe)
        actions = (self.root / "calls").read_text().splitlines()
        self.assertEqual(actions, ["save_game"] + ["game_locale_mode", "launch_prepare", "launch"]*2)
        with self.assertRaisesRegex(RuntimeError, "INVALID_REQUEST"):
            self.desktop.request("save_game")

    def test_other_edition_never_repointed(self):
        self.start(self.exe)
        other = self.root / "other.exe"
        other.touch()
        with self.assertRaisesRegex(RuntimeError, "LIBRARY_CONFLICT"):
            self.start(other)
        self.assertEqual((self.root / "calls").read_text().count("save_game"), 1)
