"""Real, private Herdr on a temporary Mac project, including the browser protocol."""
import base64
from contextlib import ExitStack
import http.client
import json
import os
from pathlib import Path
import select
import shlex
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import terminal_sandbox as sandbox
import terminal_workspace as workspace


@unittest.skipUnless(sys.platform=="darwin","Mac Herdr workspace")
class WorkspaceTerminalTests(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        try:
            sandbox._program("ttyd")
            sandbox._program("herdr")
        except ValueError as exc:
            self.skipTest(str(exc))
        tmp=Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir="/private/tmp"))).resolve()
        self.root=tmp/"projects";self.root.mkdir()
        self.data=tmp/"data"
        self.stack.enter_context(patch.dict(os.environ,GONGBANG_DATA=str(self.data)))
        self.stack.enter_context(patch("project_groups.root",return_value=self.root))
        self.outside=tmp/"private-fixture"
        self.outside.write_text("outside fixture")
        self.project=self.root/"demo"
        self.project.mkdir()
        (self.project/"source.py").write_text("existing")
        (self.project/"conflict.py").write_text("before")
        (self.project/".env").write_text("fixture private")
        (self.project/"link.py").symlink_to(self.outside)
        os.link(self.outside,self.project/"hard.py")
        (self.project/"alt/.git").mkdir(parents=True)
        (self.project/"alt/inside.py").write_text("unregistered")
        self.stack.enter_context(patch.object(sandbox,"_docker",side_effect=AssertionError("Mac opened Docker")))

    def start(self,secs=14400):
        result=sandbox.open_session("mac","demo",None,expires=time.time()+secs)
        token=result["ttyd"].split("/")[2]
        self.stack.callback(sandbox.revoke_session,token)
        return token,workspace.sessions[token],result

    def wait(self,fn,seconds=7):
        limit=time.monotonic()+seconds
        while time.monotonic()<limit:
            if fn(): return
            time.sleep(.05)
        self.assertTrue(fn())

    def cli(self,state,*args):
        return subprocess.check_output(workspace.prefix(state.base,state.herdr)+list(args),
            env=workspace.environment(state.base),cwd=state.base/"r/work",timeout=4)

    def browser_command(self,token,command,keys=(),observed=None):
        with sandbox.transport(token) as (mount,endpoint),socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(7)
            sock.connect(endpoint)
            key=base64.b64encode(os.urandom(16)).decode()
            sock.sendall((f"GET {mount}ws HTTP/1.1\r\nHost: studio.test\r\nOrigin: https://studio.test\r\n"
                          "Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                          f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Protocol: tty\r\nX-Gongbang-Owner: fixture\r\n\r\n").encode())
            res=http.client.HTTPResponse(sock)
            res.begin()
            self.assertEqual(res.status,101)
            def send(data):
                mask=os.urandom(4)
                self.assertLess(len(data),126)
                sock.sendall(bytes((0x82,128+len(data)))+mask+bytes(b^mask[i%4] for i,b in enumerate(data)))
            send(b'{"columns":95,"rows":30,"AuthToken":""}')
            output=b""
            for _ in range(200):
                header=res.fp.read(2)
                self.assertEqual(len(header),2,"Herdr closed the attachment before rendering the pane")
                length=header[1]&127
                if length==126: length=struct.unpack("!H",res.fp.read(2))[0]
                if length==127: length=struct.unpack("!Q",res.fp.read(8))[0]
                self.assertLess(length,1024*1024)
                data=res.fp.read(length)
                if data.startswith(b"0"): output+=data[1:]
                if b"$" in output and (b"bash" in output or b"-sh-" in output):
                    for key in keys:
                        send(b"0"+key)
                        time.sleep(.12)
                    if observed:
                        # A real terminal consumes the new screen as Herdr paints it.
                        deadline=time.monotonic()+6
                        while time.monotonic()<deadline and not observed():
                            if select.select([sock],[],[],.15)[0]:
                                self.assertTrue(res.fp.read1(65536))
                        self.assertTrue(observed())
                        res.close()
                        return
                    data=command.encode()+b"\r"
                    for i in range(0,len(data),100):
                        send(b"0"+data[i:i+100])
                    # Keep the connection until Herdr acknowledges actual terminal output.
                    self.wait(lambda:(workspace.sessions[token].base/"r/work/.frame").exists())
                    res.close()
                    return
            self.fail("Herdr did not paint the shell prompt")

    def test_project_cli_and_real_prefix_shortcuts(self):
        token,state,_=self.start()
        tree=state.base/"r/work"
        self.browser_command(token,
            'command -v herdr > .cli; echo "$BASH_VERSION" > .bash; herdr > .help; '
            'herdr workspace list > .ws; herdr pane list > .panes; herdr pane current --current > .current; '
            'herdr --session elsewhere pane list 2>/dev/null; echo $? > .denied; touch .frame')
        self.assertEqual((tree/".cli").read_text().strip(),str(state.base/"bin/herdr"))
        self.assertRegex((tree/".bash").read_text(),r"^\d+\.")
        self.assertIn("Ctrl+B",(tree/".help").read_text())
        self.assertIn("demo",(tree/".ws").read_text())
        self.assertIn("w1:p1",(tree/".current").read_text())
        self.assertEqual((tree/".denied").read_text().strip(),"2")
        self.assertNotIn("w1:p2",(tree/".panes").read_text())
        self.browser_command(token,"",keys=(b"\x02",b"v"),
                             observed=lambda:len(json.loads(self.cli(state,"pane","list"))["result"]["panes"])==2)
        self.browser_command(token,"",keys=(b"\x02",b"c",b"\r"),
                             observed=lambda:len(json.loads(self.cli(state,"tab","list"))["result"]["tabs"])==2)

    def test_real_ws_reconnect_writes_and_conflict(self):
        token,state,result=self.start()
        self.assertEqual(result["copyMode"],"write-through")
        self.assertGreater(result["expiresAt"]-time.time(),14390)
        self.assertEqual(set(p.name for p in (state.base/"r/work").iterdir()),{"source.py","conflict.py",".gongbang-status"})
        self.browser_command(token,'VAR=still_here; printf edited > source.py; touch .frame')
        self.wait(lambda:(self.project/"source.py").read_text()=="edited")
        (state.base/"r/work/.frame").unlink()
        self.browser_command(token,'printf "$VAR" > new.py; touch .frame')
        self.wait(lambda:(self.project/"new.py").exists())
        self.assertEqual((self.project/"new.py").read_text(),"still_here")
        (self.project/"conflict.py").write_text("changed outside")
        self.cli(state,"pane","run","w1:p1","printf inside > conflict.py; mv source.py renamed.py")
        self.wait(lambda:"conflict.py" in sandbox.session_status(token)["sync"]["conflicts"])
        self.assertEqual((self.project/"conflict.py").read_text(),"changed outside")
        self.assertEqual((self.data/"terminal-recovery"/token/"conflict.py").read_text(),"inside")
        self.wait(lambda:(self.project/"renamed.py").exists())
        self.assertEqual((self.project/"source.py").read_text(),"edited")

    def test_scope_and_revoke_actual_child(self):
        token,state,_=self.start()
        try:
            with socket.socket(socket.AF_UNIX) as sentinel:
                endpoint=self.outside.parent/"private.sock"
                sentinel.bind(str(endpoint));sentinel.listen(1);sentinel.settimeout(.1)
                script=("cat "+shlex.quote(str(self.outside))+" > /dev/null 2>.outside; "
                        "/usr/bin/nc -v -w 1 -U "+shlex.quote(str(endpoint))+" </dev/null 2>.socket; echo $? > .socket-result; "
                        "/usr/bin/nc -v -w 1 -z 127.0.0.1 9 2>.network; "
                        "/usr/bin/nohup /bin/sleep 90 >/dev/null 2>&1 & echo $! > .pid")
                self.cli(state,"pane","run","w1:p1",script)
                scratch=state.base/"r/work"
                self.wait(lambda:(scratch/".pid").is_file() and (scratch/".pid").read_text().strip().isdigit())
                self.assertIn("Operation not permitted",(scratch/".outside").read_text())
                self.assertNotEqual((scratch/".socket-result").read_text().strip(),"0")
                self.assertIn("Operation not permitted",(scratch/".network").read_text())
                with self.assertRaises(socket.timeout): sentinel.accept()
                child=int((scratch/".pid").read_text())
                child_coalition=workspace.coalition(child)
                self.assertTrue(child_coalition and child_coalition!=workspace.coalition(os.getpid()))
                self.project.rename(self.root/"old")
                self.project.mkdir()
                with self.assertRaises(ValueError),sandbox.transport(token): pass
                self.wait(lambda:workspace.coalition(child)!=child_coalition)
                self.assertFalse(sandbox.is_active(token))
        finally: sandbox.revoke_session(token)

    def test_browser_deadline_drives_server_expiry(self):
        token,state,result=self.start(3)
        self.assertLessEqual(result["expiresAt"],time.time()+3)
        self.wait(lambda:not sandbox.is_active(token))
        self.wait(lambda:not state.base.exists())
        with self.assertRaises(ValueError),sandbox.transport(token): pass


if __name__=="__main__": unittest.main()
