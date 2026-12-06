import json
import hashlib
import os
from pathlib import Path
import sqlite3
import sys
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import monitoring
import monitor_host
import project_groups as groups
import project_ops as ops
from monitor_host import service_binding
from runtime_live import origin_binding


class GroupMonitoringTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ,GONGBANG_DATA=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        self.db = lambda: sqlite3.connect(Path(tmp.name)/"metrics.sqlite")
        with self.db() as con:
            con.execute("""CREATE TABLE metrics(source TEXT,project TEXT,time INTEGER,target TEXT,container TEXT,
                        cpu REAL,memory REAL,latency REAL,PRIMARY KEY(source,project,time))""")
        monitoring.initialize(self.db)
        self.specs = {}
        with groups.database() as con, ops.database() as registry:
            con.execute("INSERT INTO groups VALUES('web','Example',1)")
            con.execute("INSERT INTO workspaces VALUES('web','/Developer/example','{}')")
            for i,(name,kind,target) in enumerate((("web","server","mini"),("worker","server","mac"),
                    ("app","ios",None),("docs","docs",None),("bare","server",None))):
                repo = "owner/"+name
                con.execute("INSERT INTO members VALUES(?,?,?,?,?,?,?,?,?)",(name,"web",i,name,name,kind,repo,"",""))
                if target:
                    spec = dict(name=name,repository=repo,mode="import",target=target,container=name+"-service")
                    registry.execute("INSERT INTO projects VALUES(?,?)",(name,json.dumps(spec)))
                    self.specs[name] = spec
        self.now = int(time.time())

    def sample(self,name,when,container,cpu,binding,target):
        monitoring.record(self.db,[dict(source="mac",project=name,target=target,container=container*64,
                                        cpu=cpu,memory=16,latency=None,binding=binding)],self.now+when)

    def test_known_service_only_across_targets_and_legacy_rows(self):
        web,worker = map(service_binding,(self.specs["web"],self.specs["worker"]))
        self.sample("web",-9,"f",50,None,"mini")
        self.sample("web",-8,"a",2,None,"mini")
        self.sample("web",-7,"a",3,web,"mini")
        self.sample("web",-6,"b",90,"runtime","mac")
        self.sample("web",-5,"c",88,web,"mac")
        self.sample("web",-4,"d",19,worker,"mini")
        self.sample("worker",-3,"e",7,worker,"mac")
        logs = Mock(side_effect=lambda host,args:host+" "+args[-1])
        chart = monitoring.group_report(self.db,logs,"web","web","monitoring")
        self.assertEqual([s[1] for s in chart["samples"]],[2,3])
        self.assertEqual(chart["target"],"mini")
        logs.assert_not_called()
        for name,target,ident in (("web","mini","a"),("worker","mac","e")):
            report = monitoring.group_report(self.db,logs,"web",name,"logs")
            self.assertEqual(report["logs"],target+" "+ident*64)
            self.assertEqual(report["samples"],[])
        self.assertEqual(monitoring.project_report(self.db,logs,"mac","web")["logs"],"mini "+"a"*64)
        for name in ("app","docs","bare","outside"):
            with self.subTest(name=name),self.assertRaises(ValueError):
                monitoring.group_report(self.db,logs,"web",name,"logs")
        with self.assertRaises(ValueError):
            monitoring.project_report(self.db,logs,"mac","docs")
        with ops.database() as con:
            spec = dict(self.specs["web"],repository="other/web")
            con.execute("UPDATE projects SET doc=? WHERE name='web'",(json.dumps(spec),))
        with self.assertRaisesRegex(ValueError,"원본 저장소"):
            monitoring.group_report(self.db,logs,"web","web","logs")

    def test_collection_reserves_aliases_on_the_mac(self):
        def run(host,args,timeout):
            scope = json.loads(args[5])
            reserved = set(json.loads(args[6]))
            self.assertEqual([s["name"] for s in scope],["worker"] if host=="mac" else ["web"])
            self.assertEqual(reserved,{"web","worker","app","docs","bare"} if host=="mac" else set())
            return "[]"
        for host in ("mini","mac"):
            self.assertEqual(monitoring.collect_host(host,run),[])

    def test_legacy_group_requires_origin_of_deployed_container(self):
        with groups.database() as con:
            con.execute("DELETE FROM workspaces")
        projects = ops.data_dir().resolve()/"projects"
        path = projects/"bare"
        path.mkdir(parents=True)
        ops.git(path,"init","-q")
        ops.git(path,"remote","add","origin","https://github.com/owner/bare.git")
        origin = origin_binding(path)
        self.assertRegex(origin,r"^[0-9a-f]{64}$")
        self.sample("bare",-3,"a",1,"runtime","mac")
        self.sample("bare",-2,"b",2,"runtime:"+"0"*64,"mac")
        self.sample("bare",-1,"c",3,"runtime:"+origin,"mac")
        with patch.object(groups,"root",return_value=projects):
            chart = monitoring.group_report(self.db,None,"web","bare","monitoring")
            self.assertEqual([s[1] for s in chart["samples"]],[3])
            ops.git(path,"remote","set-url","origin","https://github.com/other/bare")
            with self.assertRaisesRegex(ValueError,"Git 원본"):
                monitoring.group_report(self.db,None,"web","bare","monitoring")

    def test_release_container_name_requires_repository_ownership(self):
        spec = {"name":"web","mode":"new","repository":"owner/web"}
        key = hashlib.sha256(spec["repository"].encode()).hexdigest()[:20]
        home = ops.data_dir()
        state = home/".gongbang/delivery-v1/projects"/key
        state.mkdir(parents=True)
        (state/"state.json").write_text('{"container":"occupied-name"}')
        def listed(label):
            return subprocess.CompletedProcess([],0,"a"*64+" occupied-name "+label+"|:::\n","")
        with patch.object(Path,"home",return_value=home),patch.object(monitor_host,"docker") as docker:
            docker.return_value = listed("unrelated")
            self.assertEqual(monitor_host.sample("mac",[spec]),[])
            docker.assert_called_once()
            docker.return_value = listed(key)
            self.assertEqual(monitor_host.sample("mac",[spec],inventory=True),[dict(host="mac",name="web",running=True)])
