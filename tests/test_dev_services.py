"""Lifecycle, source and ownership boundaries without creating containers."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import dev_services as dev


class Docker:
    def __init__(self):
        self.calls=[]
        self.net=None
        self.containers={}
        self.next=0

    def __call__(self,*args,**kwargs):
        self.calls.append((args,kwargs))
        if args[:2]==("network","inspect"):
            return (self.net+(" 0" if "len .Containers" in args[-2] else "")) if self.net else None
        if args[:2]==("network","create"):
            self.net="a"*64+" "+args[-2].split("=")[1]
            return "a"*64
        if args[:2]==("network","rm"):
            self.net=None
            return ""
        if args[0]=="create":
            self.next+=1
            cid=f"{self.next:064x}"
            labels=dict(args[i+1].split("=",1) for i,x in enumerate(args) if x=="--label")
            port=args[args.index("-p")+1].split(":")[-1]
            self.containers[cid]=dict(Id=cid,Labels=labels,State="created",Ports={port:[dict(HostIp="127.0.0.1",HostPort="52251")]})
            return cid
        if args[0]=="inspect":
            item=self.containers.get(args[-1])
            return json.dumps(item) if item else None
        if args[0]=="start":
            self.containers[args[1]]["State"]="running"
        if args[0]=="rm":
            del self.containers[args[-1]]
        if args[0]=="logs":
            return "listening\npassword=private-value"
        return ""


class DevelopmentServices(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.src=self.base/"source"
        self.src.mkdir()
        self.row=dict(name="front",member="app",port=3000,hostPort=0,url="",command="")
        self.rows=[self.row]
        self.binding=dict(identity="b"*64,name="demo",members={"app":self.src})
        self.docker=Docker()
        self.routes=["api","dev-services","mac","demo"]
        self.probes=[]
        for p in (patch.object(dev.config,"workspace",lambda p:contextlib.nullcontext(self.binding)),
                  patch.object(dev.config,"read",lambda *a:self.rows),patch.object(dev,"docker",self.docker),
                  patch.object(dev.project_ops,"data_dir",lambda:self.base/"data"),
                  patch.object(dev,"listening",lambda p:self.probes.append(p) or True),
                  patch.object(dev,"schedule",lambda *args:None)):
            p.start()
            self.addCleanup(p.stop)
        (self.src/"package.json").write_text('{"scripts":{"dev":"vite"}}')
        (self.src/"package-lock.json").write_text('{}')
        (self.src/"index.js").write_text("first")

    def act(self,action,name="front"):
        return dev.request("POST",self.routes,dict(action=action,name=name))["services"]

    def launch(self,name="front"):
        rec=dev.records(dev.folder("demo"))[name]
        dev.launch("demo",name,rec["claim"])

    def status(self):
        return dev.request("GET",self.routes,None)["services"]

    def test_managed_restart_loads_new_source_and_stop_removes_only_owned(self):
        self.assertEqual(self.status()[0]["state"],"stopped")
        self.assertFalse(self.docker.calls)
        self.assertEqual(self.act("start")[0]["state"],"starting")
        self.launch()
        row=self.status()[0]
        self.assertEqual((row["state"],row["url"]),("ready","http://127.0.0.1:52251"))
        self.assertNotIn("private-value",row["logs"])
        self.act("start")
        self.assertEqual(self.docker.next,1)
        args=next(a for a,k in self.docker.calls if a[0]=="create")
        for arg in ["--read-only","ALL","1000:1000","no-new-privileges","--pids-limit","--cpus","--memory","127.0.0.1::3000/tcp","ci"]:
            self.assertIn(arg,args)
        for arg in ["--privileged","--mount","-v","--env-file","--network=host"]:
            self.assertNotIn(arg,args)
        (self.src/"index.js").write_text("updated")
        self.act("restart")
        self.launch()
        payload=[k["data"] for a,k in self.docker.calls if "data" in k][-1]
        with tarfile.open(fileobj=io.BytesIO(payload)) as tar:
            self.assertEqual(tar.extractfile("index.js").read(),b"updated")
        self.assertEqual(self.docker.next,2)
        self.act("stop")
        self.assertFalse(self.docker.containers)
        self.assertIsNone(self.docker.net)

    def test_mismatched_labels_public_port_and_stale_rows(self):
        self.act("start")
        self.launch()
        item=next(iter(self.docker.containers.values()))
        item["Ports"]["3000/tcp"][0]["HostIp"]="0.0.0.0"
        self.assertFalse(self.status()[0]["ready"])
        self.assertEqual(self.probes,[])
        item["Labels"][dev.PREFIX+"instance"]="foreign"
        self.assertEqual(self.status()[0]["state"],"unavailable")
        with self.assertRaises(ValueError):
            self.act("stop")
        self.assertFalse(any(a[0]=="rm" for a,k in self.docker.calls))
        item["Labels"][dev.PREFIX+"instance"]=dev.records(dev.folder("demo"))["front"]["claim"]
        self.rows.clear()
        self.assertTrue(self.status()[0]["stale"])
        with self.assertRaises(ValueError):
            self.act("restart")
        self.assertEqual(self.act("stop"),[])

    def test_cancel_claim_and_two_components_one_network(self):
        self.act("start")
        old=dev.records(dev.folder("demo"))["front"]
        self.act("stop")
        dev.launch("demo","front",old["claim"])
        self.assertFalse(self.docker.containers)
        self.rows.append(dict(self.row,name="api",command="mvn spring-boot:run",port=8080))
        self.act("start","api")
        self.launch("api")
        self.act("start")
        self.launch()
        creates=[a for a,_ in self.docker.calls if a[0]=="create"]
        self.assertEqual({a[a.index("--network")+1] for a in creates},{"a"*64})
        self.assertEqual({a[a.index("--network-alias")+1] for a in creates},{"front","api"})
        self.act("stop","api")
        self.assertIsNotNone(self.docker.net)
        self.act("stop")
        self.assertIsNone(self.docker.net)

    def test_files_confined_filtered_and_large_lock_retained(self):
        outside=self.base/"outside.js"
        outside.write_text("do not copy")
        (self.src/"symbolic.js").symlink_to(outside)
        os.link(outside,self.src/"linked.js")
        for path in [".env","private.key","credentials.json","node_modules/alien.js","embedded/.git/HEAD","embedded/src.js"]:
            p=self.src/path
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text("private")
        (self.src/"application.properties").write_text("spring.datasource.password=mock-test-only")
        (self.src/"inline.js").write_text('const password="fake-fixture-value"')
        (self.src/"package-lock.json").write_text("x"*80000)
        assets=self.src/"public"/"assets"
        assets.mkdir(parents=True)
        (assets/"logo.png").write_bytes(b"\x89PNG\r\n\x1a\nfixture")
        (assets/"forged.png").write_text("not an image")
        (self.src/"private-photo.png").write_bytes(b"\x89PNG\r\n\x1a\nprivate")
        archive,manifest=dev.snapshot(self.src)
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            self.assertEqual(set(tar.getnames()),{"package-lock.json","package.json","index.js","public/assets/logo.png"})
            self.assertEqual(tar.getmember("package-lock.json").size,80000)
        self.assertEqual(dev.recipe(self.row,manifest)[0:2],("node","ci"))
        self.assertEqual(dev.recipe(dict(self.row,command="./gradlew bootRun"),{})[2][0],"gradle")

    def test_external_receipt_and_unrelated_listener_are_never_managed(self):
        self.row["hostPort"]=8123
        with patch.object(dev,"local_process",return_value=101):
            self.assertEqual(self.act("start")[0]["state"],"external")
            self.assertFalse(self.act("restart")[0]["owned"])
        self.rows.clear()
        self.assertEqual(self.status(),[])
        self.rows.append(dict(self.row,hostPort=8124))
        with patch.object(dev,"local_process",return_value=None):
            self.assertEqual(self.act("start")[0]["state"],"starting")
        self.assertFalse(self.docker.calls)

    def test_stale_claim_and_wrong_network_do_not_create_or_remove(self):
        self.act("start")
        self.binding["identity"]="c"*64
        self.launch()
        self.assertEqual(self.status()[0]["state"],"unavailable")
        self.assertEqual(self.status()[0]["logs"],"")
        self.assertFalse(self.docker.containers)
        self.act("stop")
        self.act("start")
        self.docker.net="a"*64+" foreign"
        self.launch()
        self.assertFalse(self.docker.containers)
        self.assertEqual(self.docker.net,"a"*64+" foreign")
