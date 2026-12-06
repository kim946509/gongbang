"""A disposable project fixture and, when present, the real local Docker and ttyd."""
import base64
from contextlib import ExitStack, closing
import http.client
import io
import json
import os
from pathlib import Path
import socket
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import terminal_sandbox as sandbox


class TerminalSandboxTest(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.home = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.root = self.home / ".gongbang/projects"
        self.project = self.root / "demo"
        self.project.mkdir(parents=True)
        self.stack.enter_context(patch.dict(os.environ, GONGBANG_DATA=str(self.home / "data")))
        self.stack.enter_context(patch("project_groups.root", return_value=self.root))
        (self.project / "README.md").write_text("fixture workspace")
        package = self.project / "module"
        package.mkdir()
        (package / "main.py").write_text("print('project')")
        (self.project / ".env").write_text("LOCAL=value")
        (self.project / "note.py").write_text("marker='ghp_" + "F"*38 + "'")
        (self.project / "settings.py").write_text("REDIS = 'redis://:test_fixture@localhost'")
        outside = self.home / "private.py"
        outside.write_text("outside source")
        (self.project / "link.py").symlink_to(outside)
        os.link(outside, self.project / "hard.py")
        hidden_repo = self.project / "unregistered"
        (hidden_repo / ".git").mkdir(parents=True)
        (hidden_repo / "hidden.py").write_text("unregistered")
        self.calls = []

    def remote(self, host, command, timeout):
        self.assertEqual(host, "mini")
        self.assertEqual(command[:2], ["python3", "-c"])
        self.assertIn(command[3], {"files", "read", "terminal-identity"})
        self.calls.append(command[3])
        return subprocess.check_output(command, timeout=timeout, text=True,
                                       env=dict(os.environ, HOME=str(self.home)))

    def test_local_and_mini_filtered_archives(self):
        for host in ("mac", "mini"):
            with self.subTest(host=host):
                identity, data, count, partial = sandbox._snapshot(host, "demo", self.remote)
                self.assertEqual(len(identity),64)
                self.assertEqual(count, 2)
                self.assertFalse(partial)
                with tarfile.open(fileobj=io.BytesIO(data)) as archive:
                    self.assertEqual(set(archive.getnames()), {"README.md", "module/main.py"})
                    self.assertTrue(all(info.isfile() and info.mode==0o600 for info in archive.getmembers()))
        self.assertEqual(set(self.calls), {"terminal-identity","files","read"})
        identity, _, _ = sandbox._sources("mini", "demo", self.remote)
        import projects
        with self.assertRaisesRegex(ValueError, "인증"):
            projects.invoke(self.remote,"mini","read",dict(project="demo",path="note.py",terminalIdentity=identity))
        self.project.rename(self.root / "retired")
        self.project.mkdir()
        with self.assertRaises(ValueError):
            projects.invoke(self.remote,"mini","read",dict(project="demo",path="README.md",terminalIdentity=identity))

    def test_group_roots_include_declared_worktrees_only(self):
        member=self.project / "unregistered"
        config={"revision":1,"members":[{"name":"child","folder":member.name}]}
        with patch("project_groups.physical_group",return_value=(config,self.project)):
            before, archive, _, _=sandbox._snapshot("group","demo",None)
            with tarfile.open(fileobj=io.BytesIO(archive)) as stream:
                self.assertIn("unregistered/hidden.py",stream.getnames())
            member.rename(self.project / "old")
            member.mkdir()
            self.assertNotEqual(before,sandbox._sources("group","demo",None)[0])
        with patch("project_groups.member_directory",return_value=member),self.assertRaises(ValueError):
            sandbox._snapshot("mac","demo",None)

    def start(self):
        if os.environ.get("GONGBANG_TEST_TERMINAL_DOCKER") != "1":
            self.skipTest("set GONGBANG_TEST_TERMINAL_DOCKER=1 to create a temporary terminal container")
        try:
            sandbox._program("ttyd")
            docker=sandbox._docker()
            sandbox._command(docker,"image","inspect","--format","{{.Id}}",sandbox.IMAGE)
        except (ValueError,OSError,subprocess.SubprocessError) as exc:
            self.skipTest(str(exc))
        result=sandbox.open_session("mini","demo",self.remote)
        token=result["ttyd"].split("/")[2]
        self.addCleanup(sandbox.revoke_session,token)
        return token,sandbox._sessions[token]

    def test_real_container_and_active_websocket(self):
        session, state = self.start()
        command=lambda *args: sandbox._command(state.docker,*args)
        details=json.loads(command("inspect",state.container))[0]
        hc=details["HostConfig"]
        self.assertFalse(hc["Privileged"] or hc["Binds"] or hc["PortBindings"])
        self.assertTrue(hc["ReadonlyRootfs"] and hc["AutoRemove"])
        self.assertEqual(hc["NetworkMode"],"none")
        self.assertEqual(hc["CapDrop"],["ALL"])
        self.assertIn("no-new-privileges",hc["SecurityOpt"])
        self.assertEqual(set(hc["Tmpfs"]),{"/tmp","/workspace"})
        self.assertEqual((hc["Memory"],hc["PidsLimit"],hc["NanoCpus"]),(128*1024**2,64,500000000))
        self.assertTrue(sandbox.is_active(session))
        self.assertLessEqual(state.expires-time.time(),900)
        with sandbox.transport(session) as (mount,endpoint), socket.socket(socket.AF_UNIX) as sock:
            self.assertEqual(stat.S_IMODE(Path(endpoint).stat().st_mode),0o600)
            self.assertEqual(stat.S_IMODE(Path(endpoint).parent.stat().st_mode),0o700)
            sock.settimeout(4)
            sock.connect(endpoint)
            key=base64.b64encode(os.urandom(16)).decode()
            sock.sendall((f"GET {mount}ws HTTP/1.1\r\nHost: studio.test\r\nOrigin: https://studio.test\r\n"
                          "Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                          f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Protocol: tty\r\nX-Gongbang-Owner: fixture\r\n\r\n").encode())
            with closing(http.client.HTTPResponse(sock)) as response:
                response.begin()
                self.assertEqual(response.status,101)
                def send(data):
                    mask=os.urandom(4)
                    self.assertLess(len(data),126)
                    sock.sendall(bytes((0x82,0x80|len(data)))+mask+bytes(b^mask[i%4] for i,b in enumerate(data)))
                send(b'{"columns":80,"rows":24,"AuthToken":""}')
                received=b""
                sent=False
                for _ in range(30):
                    header=response.fp.read(2)
                    self.assertEqual(len(header),2)
                    length=header[1]&127
                    if length==126: length=struct.unpack("!H",response.fp.read(2))[0]
                    if length==127: length=struct.unpack("!Q",response.fp.read(8))[0]
                    self.assertLess(length,1024*1024)
                    data=response.fp.read(length)
                    if data.startswith(b"0"):
                        received+=data[1:]
                    if not sent and b"$ " in received:
                        send(b"0printf 'SHELL-%s-' \"$(id -u)\"; cat README.md; touch my-edit; printf '\\n'\r")
                        sent=True
                    if b"SHELL-65534-fixture workspace" in received: break
                self.assertIn(b"SHELL-65534-fixture workspace",received)
                self.assertFalse((self.project/"my-edit").exists())
                self.project.rename(self.root/"retired")
                self.project.mkdir()
                with self.assertRaises(ValueError),sandbox.transport(session):
                    self.fail("replaced project served a new connection")
                self.assertFalse(sandbox.is_active(session))
                # Existing connection terminates when binding validation revokes the session.
                self.assertLess(len(response.fp.read()),65536)
        self.assertFalse(command("ps","-aq","--filter","id="+state.container))

    def test_absolute_expiry_without_gateway_monitor(self):
        with patch.object(sandbox,"TTL",2),patch.object(sandbox,"_monitor",lambda state:None):
            session,state=self.start()
        with sandbox.transport(session) as (_,endpoint):
            until=time.monotonic()+5
            while (Path(endpoint).is_socket() or sandbox.is_active(session)) and time.monotonic()<until:
                time.sleep(.05)
            self.assertFalse(Path(endpoint).is_socket())
            self.assertFalse(sandbox.is_active(session))
            while sandbox._command(state.docker,"ps","-aq","--filter","id="+state.container) and time.monotonic()<until:
                time.sleep(.05)
            self.assertFalse(sandbox._command(state.docker,"ps","-aq","--filter","id="+state.container))


if __name__=="__main__":
    unittest.main()
