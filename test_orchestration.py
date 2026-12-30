import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import Mock, patch

import megulit
import scaling
import server


class BridgeTests(unittest.TestCase):
    def test_framing(self):
        a, b = socket.socketpair()
        with a, b:
            a.sendall(b'{"id":1}\n{"pid":42}\n')
            self.assertEqual(megulit.receive(b), {"id": 1})
            self.assertEqual(megulit.receive(b), {"pid": 42})
            a.sendall(b'[]\n')
            with self.assertRaises(ValueError):
                megulit.receive(b)
            a.close()
            with self.assertRaises(ConnectionError):
                megulit.receive(b)

    def test_managed_session_survives_ui_close_but_not_socket_loss(self):
        desktop = megulit.Desktop()
        desktop.proc = Mock(**{"poll.return_value": None})
        peer, desktop.link = socket.socketpair()
        with peer, desktop.link, patch.object(megulit.subprocess, "Popen") as spawn:
            self.assertTrue(desktop.connected())
            self.assertFalse(desktop.open(Path("managed.exe")))
            peer.close()
            self.assertFalse(desktop.connected())
            with self.assertRaisesRegex(RuntimeError, "断开"):
                desktop.open(Path("managed.exe"))
            spawn.assert_not_called()

    def test_exit_before_handshake_is_distinct_from_timeout(self):
        with self.assertRaisesRegex(RuntimeError, "握手前退出"):
            megulit.accept(Mock(), Mock(**{"poll.return_value": 1}), "token")

    def test_invalid_peer_rejected(self):
        listener = Mock()
        peer, valid = Mock(), Mock()
        listener.accept.side_effect = [(peer, None), (valid, None)]
        hello = dict(token="test", parent=10, version=1)
        with patch.object(megulit, "receive", side_effect=[dict(hello, parent=11), hello]):
            self.assertIs(megulit.accept(listener, Mock(pid=10, **{"poll.return_value": None}), "test"), valid)
        peer.close.assert_called_once()
        self.assertEqual(json.loads(valid.sendall.call_args.args[0]), {"confirm": "test"})

    def test_wrong_image_and_missing_pid(self):
        d = megulit.Desktop()
        d.open = Mock()
        d.request = Mock(side_effect=[{}, {"pid": 42}, {"pid": True}])
        with patch.object(scaling, "path_for", return_value=Path("other.exe")):
            for _ in range(3):
                with self.assertRaises(RuntimeError):
                    d.launch(Path("tool.exe"), Path("game.exe"), "test")

    def test_no_takeover(self):
        tool = Path("manual.exe")
        with patch.object(scaling, "windows", return_value=[(11, 45)]), \
             patch.object(scaling, "path_for", return_value=tool), \
             patch.object(megulit.subprocess, "Popen") as spawn:
            with self.assertRaises(RuntimeError):
                megulit.Desktop().open(tool)
            spawn.assert_not_called()

    def test_only_backup_on_signaled_game_handle(self):
        game = {"id": "summer_pockets_rb_jp"}
        exe = Path("copy/SiglusEngine.exe")
        with patch.object(scaling, "k") as api, patch.object(server, "load_games", return_value=[game]), \
             patch.object(server, "save_games"), patch.object(server.snapshots, "snapshot") as snap:
            api.WaitForSingleObject.side_effect = [0xffffffff, 0]
            for result in [0, 1]:
                server.track_session(None, game["id"], True, exe, japanese_copy=True, game_handle=123)
                self.assertEqual(snap.call_count, result)
            self.assertEqual(api.CloseHandle.call_count, 2)
            self.assertEqual(Path(snap.call_args.args[0]["save_dir"]), exe.parent / "savedata")


class ScalingTests(unittest.TestCase):
    def test_plain_launch_uses_resolved_image_even_with_stale_root(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(scaling, "TOOL", Path(tmp)), \
                patch.object(scaling.threading, "Thread") as thread:
            (Path(tmp) / "Magpie.exe").touch()
            exe = Path(tmp).resolve() / "Game.exe"
            game = dict(launch_type="exe", workdir=str(exe.parent / "old"), resolved_target=str(exe))
            with patch.object(scaling, "LOCK", Mock()), patch.object(scaling, "BUSY"):
                scaling.start(game, "lite")
            self.assertEqual(thread.call_args.kwargs["args"], (exe.parent, "lite", exe, None))

    def test_foreground_reader_and_unrelated_windows(self):
        root = Path("games")
        exe = root / "game.exe"
        windows = [(10, 12), (20, 12), (30, 22)]
        with patch.object(scaling, "u") as api, \
             patch.object(scaling, "windows", return_value=windows) as enum, \
             patch.object(scaling, "path_for", side_effect=lambda pid: exe if pid==12 else root/"helper.exe"), \
             patch.object(scaling, "measure", side_effect=lambda h,p,f,*_: (h,p,f,"class",h*60,600)):
            api.GetForegroundWindow.return_value = 999
            api.IsIconic.return_value = False
            self.assertEqual(scaling.candidate(root,target=exe,game_pid=12)[0], 20)
            enum.assert_called_once_with(12)
            self.assertIsNone(scaling.candidate(root,target=root/"missing.exe"))
            self.assertIsNone(scaling.candidate(root))

    def test_reading_profile_is_temporary(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(scaling, "TOOL", Path(tmp)):
            cfg = Path(tmp)/"config/config.json"
            cfg.parent.mkdir()
            profile = dict(name="personal", autoScale=1)
            data = dict(scalingModes=[dict(name="Lanczos",effects=[])],shortcuts={},profiles=[profile])
            cfg.write_text(json.dumps(data))
            self.assertTrue(scaling.configure(Path("game.exe"),"game","simple",reading=True))
            temp = json.loads(cfg.read_text("utf8"))["profiles"][-1]
            self.assertEqual(temp["autoScale"], 1)
            self.assertTrue(temp["disableDirectFlip"])
            self.assertEqual(temp["fullscreenInitialToolbarState"], 0)
            scaling.cleanup()
            self.assertEqual(json.loads(cfg.read_text("utf8"))["profiles"], [profile])
