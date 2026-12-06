"""Local-only ownership and browser exchange against an isolated loopback gateway."""
import concurrent.futures
from contextlib import closing, ExitStack
import http.client
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from test_project_ui import CHROME, browser_output
LIVE=Path(__file__).resolve().parents[1]/"live"
sys.path.insert(0,str(LIVE))
import local_ingress as login


@unittest.skipUnless(sys.platform=="darwin","Local owner loopback authentication uses macOS")
class LocalIngressTests(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        self.tmp=Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.data=self.tmp/"data"
        self.stack.enter_context(patch.dict(os.environ,GONGBANG_ACCESS="local",GONGBANG_DATA=str(self.data)))
        spec=importlib.util.spec_from_file_location("local_gateway_fixture",LIVE/"server.py")
        self.server=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.server)
        class Handler(self.server.Handler):
            def log_message(self,*_): pass
            def reply(handler,status,content,mime="application/json",**options):
                if handler.path=="/" and status==200:
                    content=b'<output>OWNER PAGE</output>'
                return super().reply(status,content,mime,**options)
        gateway=self.stack.enter_context(self.server.LocalOwnerServer(("127.0.0.1",0),Handler))
        self.port=gateway.server_address[1]
        self.origin=f"http://127.0.0.1:{self.port}"
        self.server.ORIGIN=self.origin
        thread=threading.Thread(target=gateway.serve_forever,kwargs={"poll_interval":.025},daemon=True)
        thread.start()
        self.stack.callback(thread.join,3)
        self.stack.callback(gateway.shutdown)

    def request(self,path,body=None,**headers):
        with closing(http.client.HTTPConnection("127.0.0.1",self.port,timeout=5)) as con:
            defaults={"Connection":"close"}
            if body is not None: defaults.update({"Origin":self.origin,"Content-Type":"application/json"})
            con.request("POST" if body is not None else "GET",path,json.dumps(body) if body is not None else None,dict(defaults,**headers))
            response=con.getresponse()
            return response.status,response.headers,response.read()

    def test_real_owner_challenge_and_restrictions(self):
        self.assertEqual(self.request("/")[0],403)
        self.assertEqual(self.request("/studio.js")[0],403)
        endpoint="/api/dev-services/mac/example"
        start={"action":"start","name":"frontend"}
        self.assertEqual(self.request(endpoint,start)[0],403)
        self.assertEqual(self.request("/terminal-stream/gb-"+"1"*24+"/")[0],403)
        self.assertEqual(self.request("/local-login",Host="other.test")[0],403)
        self.assertEqual(self.request("/local-login",**{"Tailscale-User-Login":"local-owner"})[0],403)
        self.assertEqual(self.request("/local-login",**{"X-Forwarded-For":"127.0.0.1"})[0],403)
        token,probe,proof=login.issue(self.data)
        self.assertEqual(self.request("/local-login/"+token)[0],403)
        status,_,data=self.request("/local-login/probe",{"probe":probe})
        self.assertEqual((status,json.loads(data)["proof"]),(200,proof))
        self.assertEqual(self.request("/local-login/redeem",{"token":token},Origin="http://127.0.0.1:9999")[0],403)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.request("/local-login/redeem",{"token":token}),range(2)))
        self.assertCountEqual([r[0] for r in results],[200,403])
        cookie=next(r[1]["Set-Cookie"] for r in results if r[0]==200)
        self.assertIn("HttpOnly",cookie)
        self.assertIn("SameSite=Strict",cookie)
        cookie=cookie.split(";")[0]
        self.assertEqual(self.request("/",Cookie=cookie)[0],200)
        with patch("dev_services.request",return_value={"services":[]}) as lifecycle:
            self.assertEqual(self.request(endpoint,start,Cookie=cookie,Origin="https://other.invalid")[0],403)
            lifecycle.assert_not_called()
            self.assertEqual(self.request(endpoint,Cookie=cookie)[0],200)
            lifecycle.assert_called_once_with("GET",["api","dev-services","mac","example"],{})
        self.assertEqual(self.request("/",Cookie=cookie+"; "+cookie)[0],403)
        self.assertEqual(self.request("/",Cookie=cookie,Origin="https://other.invalid")[0],403)
        self.assertEqual(self.request("/api/terminal/mac/demo",Cookie=cookie)[0],200)
        self.assertEqual(self.request("/terminal-stream/gb-"+"2"*24+"/ws",Cookie=cookie)[0],403)

    def test_launcher_checks_registered_gateway_without_printing_tickets(self):
        installed={"GONGBANG_ORIGIN":self.origin,"GONGBANG_ACCESS":"local","GONGBANG_PORT":str(self.port),
                   "GONGBANG_DATA":str(self.data)}
        with patch.object(login,"installed_env",return_value=installed),patch.object(login,"open_browser") as browser:
            login.open_installation()
            url=browser.call_args.args[0]
            self.assertTrue(url.startswith(self.origin+"/local-login#"))
            self.assertEqual(self.request("/local-login/redeem",{"token":url.partition("#")[2]})[0],200)
        wrong=installed.copy();wrong["GONGBANG_DATA"]=str(self.tmp/"other-data")
        with patch.object(login,"installed_env",return_value=wrong),patch.object(login,"open_browser") as browser,self.assertRaises(ValueError):
            login.open_installation()
        browser.assert_not_called()

    @unittest.skipUnless(CHROME and shutil.which("node"),"Chrome and Node")
    def test_chromium_uses_one_time_fragment_and_cookie(self):
        token,_,_=login.issue(self.data)
        self.assertIn("OWNER PAGE",browser_output(self.origin+"/local-login#"+token,self.tmp/"profile",["OWNER PAGE"]))
        self.assertIsNone(login.redeem(self.data,token))

    def test_local_cookie_and_real_private_herdr_mount(self):
        import terminal_access
        import terminal_sandbox
        try:
            terminal_sandbox._program("herdr")
            terminal_sandbox._program("ttyd")
        except ValueError as exc:
            self.skipTest(str(exc))
        roots=self.tmp/"projects"
        (roots/"demo").mkdir(parents=True)
        (roots/"demo/source.py").write_text("fixture")
        self.stack.enter_context(patch("project_groups.root",return_value=roots))
        token,_,_=login.issue(self.data)
        main=self.request("/local-login/redeem",{"token":token})[1]["Set-Cookie"].split(";")[0]
        status,headers,payload=self.request("/api/terminal/mac/demo",{"action":"open","code":terminal_access.issue()},Cookie=main)
        self.assertEqual(status,200,payload)
        mount=json.loads(payload)["ttyd"]
        key=mount.split("/")[2]
        self.stack.callback(terminal_sandbox.revoke_session,key)
        second=headers["Set-Cookie"].split(";")[0]
        self.assertTrue(second.startswith("gongbang-terminal="))
        both=main+"; "+second
        self.assertEqual(self.request(mount,Cookie=main)[0],403)
        self.assertEqual(self.request(mount,Cookie=second)[0],403)
        self.assertEqual(self.request(mount,Cookie=both,**{"Tailscale-User-Login":"local-owner"})[0],403)
        self.assertEqual(self.request(mount,Cookie=both)[0],200)
        self.assertEqual(self.request("/api/terminal/mac/demo",{"action":"close","session":key},Cookie=both)[0],200)

    def test_nonmatching_peer_and_expiry_fail_closed(self):
        client=unittest.mock.Mock()
        client.getsockname.return_value=("127.0.0.1",self.port)
        with patch("local_ingress.subprocess.run") as run:
            run.return_value.returncode=0
            run.return_value.stdout=f"n127.0.0.1:1122->127.0.0.1:{self.port}\n"
            self.assertFalse(login.owner_connection(client,("127.0.0.1",2200)))
            self.assertFalse(login.owner_connection(client,("10.1.1.1",1122)))
        token,_,_=login.issue(self.data)
        with patch("local_ingress.time.time",return_value=10**12): self.assertIsNone(login.redeem(self.data,token))
