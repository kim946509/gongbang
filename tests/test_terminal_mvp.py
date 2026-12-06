"""Verify owner unlock, browser-bound project mounts and the private ttyd transport."""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import http.client
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import terminal_live as terminal
from terminal_live import terminal_request


class TerminalGatewayTest(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        home = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.dict(os.environ, HOME=home, GONGBANG_OWNER="owner",
                                            GONGBANG_ORIGIN="https://studio.test", GONGBANG_DATA=home))
        import server
        self.stack.enter_context(patch.multiple(server, ACCESS="tailscale", OWNER="owner", ORIGIN="https://studio.test"))
        self.handler = server.Handler
        self.stack.enter_context(patch.object(self.handler, "log_message"))
        for name in ("subprocess.Popen", "socket.create_connection", "server.run",
                     "terminal_live._herdr_request", "terminal_live._proxy_transport", "terminal_proxy._relay_terminal"):
            self.stack.enter_context(patch(name, side_effect=AssertionError("disabled terminal invoked "+name)))

    def exchange(self, path, method="GET", body=None, authenticated=True, upgrade=False, status=403, cookie=None):
        client, gateway = socket.socketpair()
        def serve():
            with gateway:
                self.handler(gateway, ("local", 0), None)
        serving = threading.Thread(target=serve, daemon=True)
        serving.start()
        try:
            client.settimeout(3)
            with client:
                conn = http.client.HTTPConnection("studio.test")
                conn.sock = client
                headers = {"Host": "studio.test", "Origin": "https://studio.test", "Content-Type": "application/json"}
                if authenticated:
                    headers["Tailscale-User-Login"] = "owner"
                if cookie: headers["Cookie"]=cookie
                if upgrade:
                    headers.update({"Connection": "Upgrade", "Upgrade": "websocket", "Sec-WebSocket-Version": "13",
                                    "Sec-WebSocket-Protocol": "tty", "Sec-WebSocket-Key": base64.b64encode(os.urandom(16)).decode("ascii")})
                try:
                    conn.request(method, path, json.dumps(body) if body is not None else None, headers)
                except BrokenPipeError:
                    # The gateway can finish its denial after the headers, before http.client sends the body.
                    # Still require the complete HTTP response below.
                    if body is None:
                        raise
                with conn.getresponse() as response:
                    self.assertEqual(response.status, status, path)
                    self.cookie=response.getheader("Set-Cookie")
                    self.assertEqual(response.getheader("X-Frame-Options"), "DENY")
                    self.assertEqual(response.getheader("Cache-Control"), "no-store")
                    self.assertIsNone(response.getheader("Sec-WebSocket-Accept"))
                    return json.load(response)
        finally:
            serving.join(timeout=3)
            self.assertFalse(serving.is_alive())

    def test_status_never_launches_a_shell_and_old_commands_are_rejected(self):
        run=Mock(side_effect=AssertionError("unexpected runner"))
        self.assertIsNone(terminal_request("GET",["api","projects"],None,run))
        for host in ("mac","group","mini"):
            path="/api/terminal/"+host+"/project"
            self.assertTrue(self.exchange(path,status=200)["requiresCode"])
            self.assertEqual(self.exchange(path,"POST",{"action":"open"})["code"],"terminal_confirmation")
            self.exchange(path,"POST",{"action":"run","command":"pwd"},status=400)
            self.exchange(path,authenticated=False)
        self.exchange("/api/terminal/unknown/project",status=400)
        run.assert_not_called()

    def test_one_time_unlock_and_stream_binding(self):
        import terminal_access as access
        import terminal_sandbox
        path="/api/terminal/group/project"
        session="gb-"+"1"*24
        mount="/terminal-stream/"+session+"/"
        state={"available":True,"active":True,"ttyd":mount,"expiresAt":time.time()+900}
        with patch.object(terminal_sandbox,"open_session",return_value=state) as create, patch.object(terminal_sandbox,"is_active",return_value=True):
            code=access.issue()
            self.assertTrue(self.exchange(path,"POST",{"action":"open","code":code},status=200)["active"])
            self.assertIn("HttpOnly",self.cookie)
            cookie=self.cookie.split(";")[0]
            self.exchange(path,"POST",{"action":"open","code":code})
            self.assertEqual(self.exchange(path,status=200,cookie=cookie)["ttyd"],mount)
            self.assertFalse(self.exchange("/api/terminal/mac/other",status=200,cookie=cookie)["active"])
            self.assertEqual(self.exchange(mount+"ws",upgrade=True)["code"],"terminal_confirmation")
            create.assert_called_once()
            self.exchange(path,status=403,cookie=cookie,authenticated=False)
            with patch("terminal_access.time.time",return_value=time.time()+access.SECONDS+1):
                self.assertTrue(self.exchange(path,status=200,cookie=cookie)["requiresCode"])
                self.exchange(mount+"ws",upgrade=True,cookie=cookie)

    def test_owner_mail_and_four_hour_grant(self):
        import terminal_access as access
        path="/api/terminal/group/project"
        with patch("terminal_mail.send_code") as send:
            self.exchange(path,"POST",{"action":"email-code"},authenticated=False)
            self.exchange(path,"POST",{"action":"email-code","to":"untrusted"},status=400)
            send.assert_not_called()
            self.assertTrue(self.exchange(path,"POST",{"action":"email-code"},status=200)["sent"])
            cookie=self.cookie.split(";")[0]
            self.exchange(path,"POST",{"action":"email-code"},cookie=cookie,status=200)
            send.assert_called_once()
            code=send.call_args.args[0]
            with self.assertRaises(access.TerminalDenied): access.unlock(code)
            token=access.unlock(code,cookie.partition("=")[2])
            with self.assertRaises(access.TerminalDenied): access.unlock(code,cookie.partition("=")[2])
            with patch.object(access,"_browsers",{}), patch("terminal_access.time.time",return_value=time.time()+3*3600):
                self.assertTrue(access.authorized(token))
            with patch("terminal_access.time.time",return_value=time.time()+4*3600+1):
                self.assertFalse(access.authorized(token))
            owner_code=access.issue(access.EMAIL_SECONDS)
            self.assertTrue(access.authorized(access.unlock(owner_code,cookie.partition("=")[2])))

    def test_close_is_bound_to_project_and_browser(self):
        import terminal_access as access
        token=access.unlock(access.issue())
        session="gb-"+"2"*24
        access.remember(token,("group","one"),session,time.time()+90)
        cookie=access.COOKIE+"="+token
        body={"action":"close","session":session}
        with patch("terminal_sandbox.revoke_session") as revoke:
            self.exchange("/api/terminal/group/other","POST",body,cookie=cookie)
            self.exchange("/api/terminal/group/one","POST",body)
            revoke.assert_not_called()
            self.assertFalse(self.exchange("/api/terminal/group/one","POST",body,cookie=cookie,status=200)["active"])
            revoke.assert_called_once_with(session)
            self.exchange("/terminal-stream/"+session+"/ws",cookie=cookie,upgrade=True)

    def test_codes_expire_and_attempts_are_limited(self):
        import terminal_access as access
        code=access.issue()
        wrong="000000" if code!="000000" else "000001"
        for _ in range(5):
            with self.assertRaises(access.TerminalDenied): access.unlock(wrong)
        with self.assertRaises(access.TerminalDenied): access.unlock(code)
        code=access.issue()
        with patch("terminal_access.time.time",return_value=time.time()+121), self.assertRaises(access.TerminalDenied):
            access.unlock(code)


class IsolatedHerdrImplementationTests(unittest.TestCase):
    """Exercise the retained implementation in a temporary HOME, outside the live router."""
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        home = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp"))).resolve()
        self.project = home / ".gongbang/projects/terminal-test"
        self.project.mkdir(parents=True)
        herdr = terminal._binary("herdr")
        ttyd = terminal._binary("ttyd")
        directories = [str(Path(binary).parent) for binary in (herdr, ttyd) if binary]
        stack.enter_context(patch.dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home/"config"),
                                      ZDOTDIR=str(home), PATH=os.pathsep.join(directories+[os.environ["PATH"]]),
                                      GONGBANG_OWNER="test", GONGBANG_ORIGIN="https://studio.test",
                                      GONGBANG_DATA=str(home/"db")))
        import server
        from terminal_proxy import _relay_terminal
        stack.enter_context(patch.multiple(server, ACCESS="tailscale", OWNER="test", ORIGIN="https://studio.test"))
        class SocketPairHandler(server.Handler):
            def dispatch(handler):
                if not _relay_terminal(handler, "test", "https://studio.test", terminal._proxy_transport,time.time()+60):
                    super().dispatch()
        self.handler = SocketPairHandler
        stack.enter_context(patch.object(SocketPairHandler, "log_message"))
        self.parts = ["api", "terminal", "mac", self.project.name]
        self.herdr = herdr
        self.cleanup_session(terminal._session(self.project))

    def cleanup_session(self, ident):
        self.addCleanup(subprocess.run, [self.herdr, "--session", ident, "server", "stop"],
                        env=terminal._env(), capture_output=True, timeout=5)

    def api(self, body=None):
        return terminal._herdr_request("GET" if body is None else "POST", self.parts, body, None)

    def wait_for_text(self, expected):
        deadline = time.monotonic() + 5
        while expected not in self.api()["text"]:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.05)

    def exchange(self, path, headers):
        client, gateway = socket.socketpair()
        client.settimeout(7)
        def serve():
            with gateway:
                self.handler(gateway, ("local", 0), None)
        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(client.close)
        request = http.client.HTTPConnection("studio.test")
        request.sock = client
        request.request("GET", path, headers=headers)
        response = http.client.HTTPResponse(client)
        response.begin()
        self.addCleanup(response.close)
        return response, client

    def test_persistent_panes(self):
        self.assertFalse(self.api()["active"])
        with ThreadPoolExecutor(4) as pool:
            states = list(pool.map(lambda _: self.api({"action": "open"}), range(4)))
        pane = states[0]["pane"]
        self.assertTrue(all(s["pane"] == pane and len(s["panes"]) == 1 for s in states))
        self.api({"action":"run","pane":pane,"command":'echo "한글-$((6*7)) $HOME $PWD"'})
        self.wait_for_text(f"한글-42 {Path.home()} {self.project}")
        self.assertNotEqual(self.api({"action":"new-pane","pane":pane})["pane"], pane)
        with self.assertRaises(ValueError):
            self.api({"action":"run","pane":"stale","command":"pwd"})
        self.assertFalse(terminal._herdr_request("POST", ["api","terminal","mini","test"], {"action":"open"}, None)["available"])

    def test_terminal_profile_migrates_only_its_own_defaults(self):
        terminal._prepare_profile()
        config = Path(terminal._env()["XDG_CONFIG_HOME"]) / "herdr/config.toml"
        self.assertIn("sidebar_start_collapsed = true", config.read_text())
        config.write_text(terminal._PREVIOUS_PROFILE)
        terminal._prepare_profile()
        self.assertEqual(config.read_text(), terminal._TERMINAL_PROFILE)
        custom = terminal._PREVIOUS_PROFILE + "[ui]\nsidebar_width = 30\n"
        config.write_text(custom)
        terminal._prepare_profile()
        self.assertEqual(config.read_text(), custom)

    def test_native_workspace_shell_cwd_and_stream_revocation(self):
        import project_groups
        old_state = self.api({"action":"open"})
        directory = Path.home()/"Developer/native-root"
        members = []
        for folder, alias in (("backend", self.project.name), ("phone", "ios-app")):
            checkout = directory / folder
            checkout.mkdir(parents=True)
            subprocess.run(["git","init","-q",str(checkout)],check=True)
            subprocess.run(["git","-C",str(checkout),"remote","add","origin","https://github.com/example/"+folder],check=True)
            members.append(dict(name=alias,label=folder,folder=folder,kind="server"))
        group = project_groups.save(self.project.name,dict(title="Group",directory=str(directory),
                                                           members=members,revision=0))["group"]
        self.parts[2] = "group"
        session = terminal._session(directory, self.project.name)
        self.assertNotEqual(terminal._session(directory), session)
        self.cleanup_session(session)
        self.assertFalse(self.api()["active"])
        state = self.api({"action":"open"})
        self.api({"action":"run","pane":state["pane"],"command":'echo "네이티브-$((7*7)) $(pwd -P)"'})
        self.wait_for_text(f"네이티브-49 {directory}")
        for method, data in [("GET",{}),("POST",{"action":"run","pane":old_state["pane"],"command":"touch wrong-copy"})]:
            with self.assertRaisesRegex(ValueError,"프로젝트 그룹"):
                terminal._herdr_request(method, ["api","terminal","mac",self.project.name],data,None)
        self.assertFalse((self.project/"wrong-copy").exists())
        if old_state.get("ttyd"):
            with self.assertRaisesRegex(ValueError,"프로젝트 그룹"), terminal._proxy_transport(terminal._session(self.project)):
                self.fail("prior copy accepted a new stream")
        if state.get("ttyd"):
            response, _ = self.exchange(state["ttyd"],{"Host":"studio.test","Tailscale-User-Login":"test"})
            self.assertEqual(response.status,200)
            self.assertIn(b"<html",response.read().lower())
        project_groups.save(self.project.name,dict(revision=group["revision"],members=[]))
        with self.assertRaises(ValueError):
            self.api()
        if state.get("ttyd"):
            with self.assertRaises(ValueError), terminal._proxy_transport(session):
                self.fail("dissolved workspace accepted a new stream")

    def test_private_ttyd_upgrade(self):
        if not terminal._binary("ttyd"):
            self.skipTest("ttyd required")
        mount = self.api({"action":"open"})["ttyd"]
        owner = {"Host":"studio.test", "Tailscale-User-Login":"test"}
        resp,_ = self.exchange(mount,{"Host":"studio.test"})
        self.assertEqual(resp.status,403)
        resp,_ = self.exchange(mount,owner)
        self.assertEqual(resp.status,200)
        self.assertEqual(resp.getheader("X-Frame-Options"),"SAMEORIGIN")
        self.assertEqual(resp.getheader("Content-Security-Policy"),"frame-ancestors 'self'")
        self.assertIn("<title>프로젝트 터미널</title>",resp.read().decode())
        for resource in ("/",mount+"token"):
            resp,_ = self.exchange(resource,owner)
            self.assertEqual(resp.status,200)
            self.assertEqual(resp.getheader("X-Frame-Options"),"DENY")
        headers = dict(owner,Connection="Upgrade",Upgrade="websocket",Origin="https://other.test")
        headers.update({"Sec-WebSocket-Version":"13","Sec-WebSocket-Protocol":"tty",
                        "Sec-WebSocket-Key":base64.b64encode(os.urandom(16)).decode()})
        resp,_ = self.exchange(mount+"ws", headers)
        self.assertEqual(resp.status,403)
        headers["Origin"]="https://studio.test"
        resp,client = self.exchange(mount+"ws", headers)
        self.assertEqual(resp.status,101)
        init = json.dumps({"columns":80,"rows":24,"AuthToken":""}).encode()
        mask=os.urandom(4)
        client.sendall(bytes([0x82,0x80+len(init)])+mask+bytes(b^mask[i%4] for i,b in enumerate(init)))
        for _ in range(4):
            self.assertEqual(resp.fp.read(1),b"\x82")
            length=resp.fp.read(1)[0]
            if length==126: length=struct.unpack("!H",resp.fp.read(2))[0]
            elif length==127: length=struct.unpack("!Q",resp.fp.read(8))[0]
            self.assertLess(length,1024*1024)
            data=resp.fp.read(length)
            if data[:1]==b"2":
                self.assertEqual(json.loads(data[1:])["titleFixed"],"프로젝트 터미널")
                break
        else:
            self.fail("full-screen terminal did not receive the fixed tab title")
        client.shutdown(socket.SHUT_RDWR)
