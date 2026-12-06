"""The owner may toggle only capabilities backed by an agent's assigned role."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import agent_permissions as grants
import catalog_live as catalog


class AgentPermissionsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, GONGBANG_DATA=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        with catalog.database() as con:
            self.assigned = catalog.system_agents(con)

    def request(self, ident, body=None):
        return catalog.catalog_request("POST" if body is not None else "GET",
                                       ["api","catalog","agents",ident,"permissions"], body, None)

    def test_role_defaults_and_unavailable_operations(self):
        for screen, ident in self.assigned.items():
            with self.subTest(screen=screen):
                result = self.request(ident)
                self.assertEqual(result["revision"], 0)
                rows = result["permissions"]
                self.assertEqual({row["id"] for row in rows},{"screen.consult","browser.use","file.read","file.write","folder.find",*grants.SCREEN_ACTIONS.get(screen,())})
                self.assertTrue(all(row["enabled"] and row["label"] and row["description"] for row in rows))
        web=self.assigned["웹 검색"]
        with self.assertRaisesRegex(ValueError,"역할에 등록"):
            self.request(web, {"revision":0,"id":"project.register","enabled":True})
        self.assertFalse(grants.has_permission("project.register",screen="웹 검색"))
        self.assertFalse(grants.has_permission("project.register",screen="프로젝트",agent_id=web))
        self.assertFalse(grants.has_permission("screen.consult",agent_id=web))
        self.assertFalse(grants.has_permission("chat.reply",agent_id=web))
        self.assertTrue(grants.has_permission("project.register",screen="프로젝트"))
        with self.assertRaises(ValueError):
            self.request("missing")

    def test_old_write_flag_controls_only_fixed_tool_role(self):
        tool=self.assigned["도구"]
        with catalog.database() as con:
            agent=catalog.get(con,"agents",tool)
            agent["write"]=False
            catalog.put(con,"agents",agent)
        self.assertFalse(grants.has_permission("tool_change",screen="도구"))
        updated=self.request(tool, {"id":"tool_change","enabled":True,"revision":0})
        with catalog.database() as con:
            self.assertTrue(catalog.get(con,"agents",tool)["write"])
            self.assertEqual(grants.require_permission("tool_change",screen="도구",agent_id=tool,con=con),1)
        self.assertEqual(updated["revision"],1)
        self.assertEqual(self.request(tool, {"id":"tool_change","enabled":True,"revision":1}),updated)
        self.request(tool, {"id":"tool_change","enabled":False,"revision":1})
        with catalog.database() as con:
            self.assertFalse(catalog.get(con,"agents",tool)["write"])

    def test_shared_legacy_id_cannot_act_outside_current_screen(self):
        fixed=dict(self.assigned)
        fixed["테스트"]=fixed["Git"]
        with catalog.database() as con:
            catalog.put(con,"settings",{"id":"system_agents","screens":fixed})
        ident=fixed["Git"]
        self.assertIn("run_project_tests",[r["id"] for r in self.request(ident)["permissions"]])
        self.assertFalse(grants.has_permission("run_project_tests",agent_id=ident,screen="Git"))
        self.assertTrue(grants.has_permission("run_project_tests",agent_id=ident,screen="테스트"))

    def test_custom_dialogue_worker_and_removal(self):
        base=["api","catalog","agents"]
        agent=catalog.catalog_request("POST",base,{"type":"dialogue","name":"도구 관리자","duty":"도구 관리",
                                     "engine":"Codex CLI","write":True},None)
        ident=agent["id"]
        self.assertEqual({row["id"] for row in self.request(ident)["permissions"]},{"chat.reply","browser.publish",*grants.COMMON_OPERATIONS})
        self.assertTrue(grants.has_permission("chat.reply",agent_id=ident))
        self.assertFalse(grants.has_permission("tool_change",agent_id=ident,screen="도구"))
        self.request(ident,{"id":"chat.reply","enabled":False,"revision":0})
        catalog.catalog_request("POST",base+[ident],{"type":"worker"},None)
        worker=self.request(ident)
        self.assertEqual(worker["revision"],2)
        self.assertFalse(grants.has_permission("chat.reply",agent_id=ident))
        self.assertTrue(grants.has_permission("file.write",agent_id=ident))
        catalog.catalog_request("POST",base+[ident],{"type":"dialogue"},None)
        self.assertFalse(grants.has_permission("chat.reply",agent_id=ident))
        with self.assertRaisesRegex(ValueError,"다른 창"):
            self.request(ident,{"id":"chat.reply","enabled":True,"revision":1})
        catalog.catalog_request("POST",base+[ident,"delete"],{},None)
        with catalog.database() as con:
            self.assertIsNone(catalog.get(con,"agent_permissions",ident))

    def test_personal_tools_are_revocable_per_role(self):
        for role in grants.PERSONAL_ROLES:
            ident=grants.personal_actor(role)
            self.assertEqual({p["id"] for p in self.request(ident)["permissions"] if p["enabled"]},
                             {"file.read","file.write","browser.use","folder.find"})
        ident=grants.personal_actor("일반")
        self.request(ident,{"id":"file.write","enabled":False,"revision":0})
        self.assertFalse(grants.has_permission("file.write",agent_id=ident))
        self.assertTrue(grants.has_permission("file.write",agent_id=grants.personal_actor("개발")))
        self.assertFalse(grants.has_permission("browser.publish",agent_id=ident))

    def test_two_owner_windows_use_compare_and_swap(self):
        project=self.assigned["프로젝트"]
        barrier=Barrier(2)
        def change(operation):
            barrier.wait(timeout=3)
            try:
                return self.request(project,{"id":operation,"enabled":False,"revision":0})["revision"]
            except ValueError as exc:
                self.assertIn("다른 창",str(exc))
                return "stale"
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(set(pool.map(change,("project.register","rename_project"))),{1,"stale"})
        latest=self.request(project)
        self.assertEqual(latest["revision"],1)
        disabled=[r["id"] for r in latest["permissions"] if not r["enabled"]]
        self.assertEqual(len(disabled),1)
        with self.assertRaisesRegex(ValueError,"권한이 없습니다"):
            grants.require_permission(disabled[0],screen="프로젝트")

    def test_invalid_requests_do_not_change_rights(self):
        project=self.assigned["프로젝트"]
        for body in ({"id":"project.register","enabled":1,"revision":0},
                     {"id":"project.register","enabled":False,"revision":False},
                     {"id":"project.register","enabled":False,"revision":0,"screen":"도구"},
                     {"id":[],"enabled":True,"revision":0}):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.request(project,body)
        self.assertEqual(grants.require_permission("project.register",screen="프로젝트"),0)

    def test_operational_actors_and_host_scoped_project_revocation(self):
        index={"projects":[{"project":"app","host":"mac","title":"앱"},{"project":"app","host":"mac","title":"앱"},
                           {"project":"app","host":"mini","title":"앱"}]}
        with patch("manager_capabilities.project_index",return_value=index):
            listed=catalog.catalog_request("GET",["api","catalog","operational-agents"],None,None)["agents"]
            self.assertEqual([a["kind"] for a in listed],["manager","project","project"])
            representative,mac,mini=listed
            self.assertNotEqual(mac["id"],mini["id"])
            self.assertEqual(mac["screen"],"project/mac/app")
            self.assertEqual(self.request(mac["id"])["permissions"][0]["id"],"project.consult")
            self.assertTrue(grants.has_permission("manager.delegate",agent_id=representative["id"]))
            self.request(representative["id"],{"id":"manager.delegate","enabled":False,"revision":0})
            self.assertFalse(grants.has_permission("manager.delegate",agent_id=representative["id"]))
            self.request(mac["id"],{"id":"project.consult","enabled":False,"revision":0})
            self.assertFalse(grants.has_permission("project.consult",screen=mac["screen"],agent_id=mac["id"],index=index))
            self.assertTrue(grants.has_permission("project.consult",screen=mini["screen"],agent_id=mini["id"],index=index))
            self.assertFalse(grants.has_permission("project.consult",screen=mac["screen"],agent_id=mini["id"],index=index))
            self.assertFalse(grants.has_permission("project.consult",agent_id=mini["id"],index=index))
            self.assertFalse(grants.has_permission("rename_project",screen=mini["screen"],agent_id=mini["id"],index=index))
            with self.assertRaisesRegex(ValueError,"역할에 등록"):
                self.request(mac["id"],{"id":"project.register","enabled":True,"revision":1})
            with self.assertRaisesRegex(ValueError,"역할에 등록"):
                self.request(representative["id"],{"id":"tool_change","enabled":True,"revision":1})
            with self.assertRaisesRegex(ValueError,"프로젝트 담당자"):
                self.request("project-"+"f"*24)
            index["projects"]=[{"project":"app","host":"mini"}]
            with self.assertRaisesRegex(ValueError,"프로젝트 담당자"):
                self.request(mac["id"])
            index["projects"].append({"project":"app","host":"mac","title":"새 표시 이름"})
            self.assertFalse(grants.has_permission("project.consult",screen=mac["screen"],agent_id=mac["id"],index=index))

    def test_development_requires_a_registered_managed_mac_component(self):
        index={"projects":[{"host":"mac","project":"managed","framework":"python"},
                           {"host":"mac","project":"group","members":[{"name":"server","framework":"spring"}]},
                           {"host":"mac","project":"plain"},{"host":"mini","project":"managed","framework":"node"}]}
        with patch("manager_capabilities.project_index",return_value=index):
            for actor,expected in zip(catalog.project_agents(index),(True,True,False,False)):
                operations=[p["id"] for p in self.request(actor["id"])["permissions"]]
                self.assertEqual("project.develop" in operations,expected)
                self.assertEqual(grants.has_permission("project.develop",screen=actor["screen"],
                                                      agent_id=actor["id"],index=index),expected)
                if expected:
                    self.request(actor["id"],{"id":"project.develop","enabled":False,"revision":0})
                    self.assertFalse(grants.has_permission("project.develop",screen=actor["screen"],
                                                           agent_id=actor["id"],index=index))
                    self.assertTrue(grants.has_permission("project.consult",screen=actor["screen"],
                                                          agent_id=actor["id"],index=index))

    def test_project_duty_migrates_only_the_old_canned_duty(self):
        ident=self.assigned["프로젝트"]
        for previous,expected in (("프로젝트별 실행 상태를 정리합니다.",catalog.SCREENS["프로젝트"]),
                                  ("직접 작성한 담당 역할입니다.","직접 작성한 담당 역할입니다.")):
            with catalog.database() as con:
                agent=catalog.get(con,"agents",ident)
                catalog.put(con,"agents",{**agent,"duty":previous})
            with catalog.database() as con:
                self.assertEqual(catalog.get(con,"agents",ident)["duty"],expected)
