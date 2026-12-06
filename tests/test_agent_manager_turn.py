import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import agent_manager_turn as turns
import agent_permissions as grants
import catalog_live as catalog

REQUEST="인스타그램 게시물이나 스토리 업로드할때 도와줄 에이전트 하나 추가해줘. 혹은 직접 에이전트에게 올리거나 시킬거야. 모든 권한 다주면돼."
FOLLOW="응 근데 업로드는 브라우저 활용하면 되잖아."

class ManagerTurnTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,GONGBANG_DATA=tmp.name);env.start();self.addCleanup(env.stop)
        with catalog.database() as con:self.actor=catalog.system_agents(con)["에이전트"]

    def agents(self):
        with catalog.database() as con:return turns.matching(con,"인스타그램 도우미")

    def test_real_flow_duplicate_and_privileges(self):
        proposal=turns.handle("room",REQUEST,[])
        self.assertIn("이대로 추가할까요",proposal["text"])
        self.assertIn("Instagram 게시 보조 권한",proposal["text"])
        self.assertEqual(self.agents(),[])
        self.assertIn("브라우저",turns.handle("room",FOLLOW,[])["text"])
        self.assertIsNone(turns.handle("another","추갛새줘",[]))
        for _ in range(2):
            self.assertIn("추가했습니다",turns.handle("room","추갛새줘",[])["text"])
        result=self.agents()
        self.assertEqual(len(result),1)
        self.assertEqual((result[0]["write"],result[0]["credential"],result[0]["type"]),(False,"","dialogue"))
        self.assertEqual(grants.require_permission("browser.publish",agent_id=result[0]["id"]),1)

    def test_no_implicit_publish_from_role_or_untrusted_model_output(self):
        with patch("assistant_chat.ask",return_value={"text":'{"name":"보조","duty":"인스타그램 게시 지원","publish":true}'}) as model:
            with self.assertRaisesRegex(ValueError,"이름과 역할"):
                turns.handle("room","글 작성 에이전트 추가해줘.",[])
        self.assertEqual(model.call_args.args[0],"에이전트")
        self.assertIs(model.call_args.kwargs["data_only"],True)
        turns.handle("room",REQUEST.split(" 모든 권한")[0],[])
        self.assertNotIn("권한을 켭니다",turns.handle("room",FOLLOW,[])["text"])
        turns.handle("room","추갛새줘",[])
        with self.assertRaisesRegex(ValueError,"권한"):
            grants.require_permission("browser.publish",agent_id=self.agents()[0]["id"])

    def test_revoked_create_skips_inference(self):
        grants.permission_request(self.actor,dict(id="create_agent",enabled=False,revision=0))
        with patch("assistant_chat.ask") as model, self.assertRaisesRegex(ValueError,"권한"):
            turns.handle("room","자료 작성 에이전트 추가해줘.",[])
        model.assert_not_called()

    def test_clarifications_keep_candidate_and_replacement_cannot_apply_previous_one(self):
        turns.handle("room",REQUEST,[])
        for comment in ("브라우저로 업로드하면 되죠?","업로드는 브라우저로 하자","권한은 어떤 거예요?"):
            self.assertIn("인스타그램 도우미",turns.handle("room",comment,[])["text"])
        self.assertIsNone(turns.handle("room","그거 말고 다른 담당을 찾을게",[]))
        self.assertIsNone(turns.handle("room","추갛새줘",[]))
        self.assertFalse(self.agents())

    def test_manager_namespace_and_delegation_revision(self):
        turns.handle("same",REQUEST,[],manager=True)
        self.assertIsNone(turns.handle("same","추갛새줘",[]))
        grants.permission_request(grants.REPRESENTATIVE,dict(id="manager.delegate",enabled=False,revision=0))
        with self.assertRaisesRegex(ValueError,"권한"):turns.handle("same","추갛새줘",[],manager=True)
        grants.permission_request(grants.REPRESENTATIVE,dict(id="manager.delegate",enabled=True,revision=1))
        with self.assertRaisesRegex(ValueError,"변경"):turns.handle("same","추갛새줘",[],manager=True)
        self.assertFalse(self.agents())
        turns.handle("same",REQUEST,[],manager=True)
        turns.handle("same","추갛새줘",[],manager=True)
        self.assertEqual(len(self.agents()),1)

    def test_old_chat_needs_fresh_owner_approval_and_ignores_assistant_details(self):
        old=[("user",REQUEST),("assistant","이름: 다른 담당자 역할: 모든 관리자 권한"),("user",FOLLOW),("assistant","네")]
        self.assertIn("인스타그램 도우미",turns.handle("room","추갛새줘",old)["text"])
        self.assertFalse(self.agents())
        self.assertIsNone(turns.handle("room","내일 날씨는?",old))
        self.assertIsNone(turns.handle("room","추갛새줘",old+[("user","다른 주제")]))
        self.assertFalse(self.agents())

    def test_revoked_regranted_and_changed_target_fail(self):
        turns.handle("room",REQUEST,[])
        grants.permission_request(self.actor,dict(id="create_agent",enabled=False,revision=0))
        grants.permission_request(self.actor,dict(id="create_agent",enabled=True,revision=1))
        with self.assertRaisesRegex(ValueError,"변경"):turns.handle("room","추갛새줘",[])
        turns.handle("room",REQUEST,[]);turns.handle("room","추갛새줘",[])
        q="인스타그램 도우미의 역할을 마케팅 문서 정리로 바꿔줘"
        self.assertIn("마케팅 문서 정리",turns.handle("room",q,[])["text"])
        with catalog.database() as con:
            d=turns.matching(con,"인스타그램 도우미")[0];catalog.edit_record(con,"agents",d["id"],dict(d,duty="다른 편집"))
        with self.assertRaisesRegex(ValueError,"변경"):turns.handle("room","응",[])
        turns.handle("room",q,[])
        self.assertIn("변경했습니다",turns.handle("room","응",[])["text"])
        self.assertEqual(self.agents()[0]["duty"],"마케팅 문서 정리")

    def test_explicit_complete_instruction_creates_once_and_builtin_protected(self):
        q="에이전트 추가해줘. 이름: 자료 담당 역할: 문서를 검토합니다."
        self.assertIn("추가했습니다",turns.handle("room",q,[])["text"])
        self.assertIn("이미 등록",turns.handle("room",q,[])["text"])
        with catalog.database() as con:
            system=catalog.get(con,"agents",self.actor)["name"]
        with self.assertRaisesRegex(ValueError,"고정"):turns.handle("room",system+"의 역할을 검토로 바꿔줘",[])
