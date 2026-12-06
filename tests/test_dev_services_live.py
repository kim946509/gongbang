"""Exercise registered service definitions through the same routes as the browser."""
from contextlib import suppress
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.request import urlopen

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import project_templates
import project_view_routes
import project_views


class DevServiceIntegration(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name).resolve()
        self.project="dev-preview-"+base.name.lower().replace("_","-")
        self.root=base/"projects"/self.project
        self.root.mkdir(parents=True)
        env=patch.dict(os.environ,GONGBANG_DATA=str(base/"data"),
                       GONGBANG_PROJECT_ROOT=str(self.root.parent),GONGBANG_ORIGIN="https://workshop.invalid")
        env.start()
        self.addCleanup(env.stop)

    def configure(self, name, command, port, host_port):
        service=dict(name=name,member=self.project,command=command,port=port,hostPort=host_port,url="")
        route=["api","project-views","mac",self.project]
        revision=project_views.request("GET",route,{})["revision"]
        project_views.request("POST",route,dict(revision=revision,devServices=[service]))

    def lifecycle(self, action=None, name="web"):
        return project_view_routes.request("POST" if action else "GET",["api","dev-services","mac",self.project],
                                           dict(action=action,name=name) if action else {},None)["services"]

    @unittest.skipUnless(sys.platform=="darwin" and shutil.which("node"),"Mac and Node required")
    def test_existing_native_server_is_reused(self):
        (self.root/"package.json").write_text('{"name":"demo","private":true}')
        (self.root/"app.js").write_text(
            "const http=require('http');const s=http.createServer((q,r)=>r.end('existing fixture'));"
            "s.listen(0,'127.0.0.1',()=>console.log(s.address().port));")
        with subprocess.Popen(["node","app.js"],cwd=self.root,stdout=subprocess.PIPE,text=True) as proc:
            try:
                with selectors.DefaultSelector() as events:
                    events.register(proc.stdout,selectors.EVENT_READ)
                    self.assertTrue(events.select(8),"Native test server did not start")
                port=int(proc.stdout.readline())
                self.configure("web","node app.js",port,port)
                # An available external service must not cause a new container to be created.
                with patch("dev_services.launch",side_effect=AssertionError("Existing service must be reused")) as launch, \
                     patch("dev_services.docker",side_effect=AssertionError("External service requires no Docker")):
                    service=self.lifecycle("start")[0]
                    self.assertFalse(service["owned"])
                    self.assertTrue(service["ready"])
                    with urlopen(f"http://127.0.0.1:{port}/",timeout=3) as response:
                        self.assertEqual(response.read(),b"existing fixture")
                    with suppress(ValueError):
                        self.lifecycle("stop")
                    self.assertIsNone(proc.poll())
                    launch.assert_not_called()
            finally:
                proc.terminate()

    @unittest.skipUnless(os.getenv("GONGBANG_TEST_DEV_SERVICES_DOCKER")=="1","explicit development container integration")
    def test_spring_server_start_reuse_and_stop(self):
        for name,content in project_templates._spring(False,False).items():
            target=self.root/name
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_text(content)
        self.configure("api","mvn spring-boot:run",8080,0)
        try:
            self.lifecycle("start","api")
            deadline=time.monotonic()+240
            while time.monotonic()<deadline:
                service=self.lifecycle()[0]
                if service["ready"]:
                    break
                if service["state"] in {"failed","unavailable"}:
                    self.fail("Fixture Spring Boot service failed: "+str(service.get("logs",""))[-800:])
                time.sleep(2)
            self.assertTrue(service["ready"])
            address=service["url"].rstrip("/")
            with urlopen(address+"/healthz",timeout=5) as response:
                self.assertEqual(json.load(response),{"status":"ok"})
            self.assertEqual(self.lifecycle("start","api")[0]["url"],service["url"])
        finally:
            self.lifecycle("stop","api")
        self.assertFalse(self.lifecycle()[0]["running"])
