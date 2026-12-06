import io
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import browser_rooms as br


class BrowserRoomTest(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db=lambda:sqlite3.connect(Path(folder.name)/"chat.sqlite")
        with self.db() as db:
            db.execute("CREATE TABLE chats(id TEXT PRIMARY KEY)")
            db.execute("CREATE TABLE screen_sessions(id TEXT PRIMARY KEY)")
            db.execute("INSERT INTO chats VALUES ('mine')")
            db.execute("INSERT INTO screen_sessions VALUES ('theirs')")
        factory=br.Session
        def launch():
            with patch("browser_rooms.subprocess.Popen") as popen,patch("browser_rooms.shutil.which",return_value="node"):
                s=factory()
                popen.return_value.poll.return_value=None
            s.rpc=Mock(return_value={})
            return s
        self.factory=patch.object(br,"Session",side_effect=launch)
        self.factory.start()
        self.addCleanup(self.factory.stop)
        self.addCleanup(br.discard,("personal","mine"))

    def request(self,action,**body):
        return br.request(self.db,"personal","mine",dict(action=action,**body))

    def test_control_and_approval_are_bound_to_the_room_and_turn(self):
        self.assertEqual(self.request("state"),{"active":False})
        with self.assertRaises(ValueError):br.request(self.db,"screen","mine",{"action":"open","url":"https://example.com"})
        self.request("open",url="https://example.com")
        self.assertIsNone(br.claim("personal","mine"))
        self.request("control",mode="agent")
        first=br.claim("personal","mine")
        second=br.claim("personal","mine")
        with self.assertRaises(ValueError):first.command("links")
        with self.assertRaises(ValueError):second.command("text",text="no")
        with self.assertRaises(ValueError):self.request("text",text="no")
        self.assertIsNone(br.claim("screen","theirs"))
        s=second.session
        s.rpc.return_value={"canShare":True,"composeToken":"preview-A"}
        second.check=Mock()
        with self.assertRaises(ValueError):second.request_share(expected_token="old")
        second.request_share(expected_token="preview-A")
        state=self.request("state")
        self.assertEqual(state["mode"],"owner")
        self.assertFalse(second.valid())
        with self.assertRaises(ValueError):self.request("confirmShare",ticket="different")
        self.request("confirmShare",ticket=state["shareTicket"])
        second.check.assert_called_with("browser.publish")
        s.rpc.assert_called_with("share",composeToken="preview-A")
        with self.assertRaises(ValueError):self.request("confirmShare",ticket=state["shareTicket"])
        self.request("close")
        self.assertFalse(self.request("state")["active"])

    def test_upload_checks_origin_type_and_only_keeps_latest_selection(self):
        self.request("open",url="https://www.instagram.com")
        origin="https://www.instagram.com"
        def upload(content,site=origin):
            br.upload(self.db,"personal","mine",io.BytesIO(content),"image/png",len(content),site)
        with self.assertRaises(ValueError):upload(b"fake")
        with self.assertRaises(ValueError):upload(b"fake","https://example.com")
        upload(b"\x89PNG\r\n\x1a\nexample")
        upload(b"\x89PNG\r\n\x1a\nnew")
        s=br.rooms["personal","mine"]
        self.assertEqual(len(list(Path(s.media.name).iterdir())),1)
        self.request("control",mode="agent")
        with self.assertRaises(ValueError):upload(b"abc")
