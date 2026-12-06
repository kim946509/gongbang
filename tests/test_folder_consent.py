"""Exercise the real AppKit host through its private gateway without presenting a consent panel."""
import http.client
import json
import os
from pathlib import Path
import plistlib
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

LIVE=Path(__file__).resolve().parents[1]/"live"
sys.path.insert(0,str(LIVE))
import folder_consent
import project_groups
import workspace_bundle


class FolderConsentTests(unittest.TestCase):
    def test_absent_native_channel_fails_closed(self):
        with patch.dict(os.environ,{},clear=True),patch.object(folder_consent,"_channel",None):
            self.assertEqual(folder_consent.request_folder("/somewhere")["status"],"error")

    @unittest.skipUnless(sys.platform=="darwin" and shutil.which("xcrun"),"requires Apple AppKit")
    def test_embedded_gateway_owner_check_and_native_status(self):
        with tempfile.TemporaryDirectory(dir="/tmp",prefix="gwqa") as tmp:
            base=Path(tmp).resolve()
            source=base/"Dev"/"demo"
            source.mkdir(parents=True)
            env=dict(os.environ,GONGBANG_OWNER="qa",GONGBANG_ORIGIN="https://qa.test",GONGBANG_DATA=str(base/"data"),
                     GONGBANG_IMPORT_ROOTS=str(base/"Dev"),GONGBANG_SOCKET=str(base/"run"/"g.sock"))
            env.pop("GONGBANG_INGRESS",None)
            for name in ("api","ios"):
                path=source/name
                path.mkdir()
                subprocess.run(["git","-C",path,"init","-q"],check=True)
                subprocess.run(["git","-C",path,"remote","add","origin","https://github.com/example/"+name],check=True)
            with patch.dict(os.environ,env),patch.object(project_groups,"root",return_value=base/"empty"):
                project_groups.save("api",{"revision":0,"title":"Test","directory":str(source),"members":[
                    dict(name=name,folder=name,kind=kind) for name,kind in [("api","server"),("ios","ios")]]})
            app=workspace_bundle.install_bundle(LIVE,base/"Apps","-")
            self.assertEqual(workspace_bundle.install_bundle(LIVE,base/"Apps","-"),app)
            meta=plistlib.loads((app.parents[1]/"Info.plist").read_bytes())
            self.assertEqual(meta["CFBundleIdentifier"],"local.gongbang.workspace")
            server=subprocess.Popen([str(app)],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
            try:
                endpoint=Path(env["GONGBANG_SOCKET"])
                for _ in range(160):
                    if endpoint.is_socket() or server.poll() is not None:break
                    time.sleep(.05)
                self.assertTrue(endpoint.is_socket(),server.stderr.read() if server.poll() is not None else "gateway not ready")
                def get(path,owner="qa"):
                    with socket.socket(socket.AF_UNIX) as client:
                        client.settimeout(5)
                        client.connect(str(endpoint))
                        client.sendall(("GET "+path+" HTTP/1.1\r\nHost: qa.test\r\nTailscale-User-Login: "+owner+"\r\nConnection: close\r\n\r\n").encode())
                        with http.client.HTTPResponse(client) as response:
                            response.begin()
                            return response.status,response.read()
                self.assertEqual(get("/","other")[0],403)
                self.assertEqual(get("/")[0],200)
                status,body=get("/api/project-groups/api/folder-access")
                self.assertEqual(status,200)
                self.assertEqual(json.loads(body)["status"],"idle")
                self.assertFalse((base/"data/folder-bookmarks.plist").exists())
            finally:
                server.terminate()
                server.wait(timeout=8)
                server.stderr.close()
