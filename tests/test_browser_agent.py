import sys
from pathlib import Path
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import browser_agent as agent


class BrowserTurnTests(unittest.TestCase):
    def setUp(self):
        self.lease=Mock()
        self.lease.valid.return_value=True
        for obj in (patch("browser_rooms.claim",return_value=self.lease),patch.object(agent.time,"sleep")):
            obj.start();self.addCleanup(obj.stop)
        self.plan=Mock()
        self.auth=Mock()

    def run_turn(self,question="문서 목록을 열어줘"):
        return agent.run_turn("personal","room",question,self.plan,authorize=self.auth)

    def test_observed_opaque_link_only_then_answer(self):
        self.lease.command.side_effect=[
            dict(title="시작",sensitive=False,links=[dict(id="opaque",label="문서"),dict(id="private",label="name@example.com"),
                dict(id="mutation",label="게시하기")],image="mock-pixels",cookies="mock-credentials",url="https://fixture.test"),
            {},dict(title="사용 안내",sensitive=False,links=[])]
        self.plan.side_effect=['{"action":"follow","link":1}','{"action":"answer","text":"사용 안내 페이지를 열었습니다."}']
        self.assertIn("사용 안내",self.run_turn())
        self.lease.command.assert_any_call("follow",linkId="opaque")
        for marker in ("mock-","fixture.test","opaque","private","name@example.com","mutation"):
            self.assertNotIn(marker,self.plan.call_args_list[0].args[0])
        self.assertTrue(self.lease.check is self.auth)

    def test_only_filtered_public_paragraphs_reach_model(self):
        self.lease.command.return_value=dict(sensitive=False,title="공개 문서",links=[],
            passages=["색상 설정은 환경 설정에서 변경합니다.", "writer@example.com",
                      "Bearer " + "a"*32, {"text":"form value"}])
        self.plan.return_value='{"action":"answer","text":"환경 설정에서 변경합니다."}'
        self.run_turn("색상 변경 방법 알려줘")
        prompt=self.plan.call_args.args[0]
        self.assertIn("색상 설정은 환경 설정에서 변경합니다.",prompt)
        self.assertNotIn("writer@",prompt)
        self.assertNotIn("a"*32,prompt)
        self.assertNotIn("form value",prompt)

    def test_handoff_and_bad_index_do_not_navigate(self):
        self.lease.command.return_value=dict(sensitive=True,links=[],title="private")
        self.assertIn("로그인",self.run_turn())
        self.plan.assert_not_called()
        self.lease.command.return_value=dict(sensitive=False,links=[],title="확인")
        self.plan.return_value='{"action":"follow","link":99}'
        self.assertIn("넘겼습니다",self.run_turn())
        self.assertEqual([c.args[0] for c in self.lease.command.call_args_list],["links","links"])

    def test_owner_interrupts_during_delay(self):
        self.lease.command.return_value=dict(sensitive=False,title="시작",links=[dict(id="q",label="문서")])
        self.plan.return_value='{"action":"follow","link":1}'
        agent.time.sleep.side_effect=lambda *_:setattr(self.lease.valid,"return_value",False)
        self.assertEqual(self.run_turn(),agent.TAKEOVER)
        self.lease.command.assert_called_once_with("links")

    def test_owner_interrupts_just_before_observation(self):
        def interrupted(_):
            self.lease.valid.return_value=False
            raise ValueError("조작권 변경")
        self.lease.command.side_effect=interrupted
        self.assertEqual(self.run_turn(),agent.TAKEOVER)
        self.plan.assert_not_called()

    def test_publish_confined_to_owner_selected_composer_and_confirm(self):
        base=dict(origin="https://www.instagram.com",kind="post",available=True,mediaPresent=True)
        self.lease.command.side_effect=[dict(base,canNext=True),{},dict(base,canCaption=True),{},dict(base,canShare=True,composeToken="state-1")]
        self.assertIn("승인 요청",self.run_turn("인스타그램에 올려줘. 캡션: 새 소식"))
        self.assertEqual([c.args[0] for c in self.lease.command.call_args_list],
                         ["composeState","next","composeState","caption","composeState"])
        self.lease.command.assert_any_call("caption",text="새 소식")
        self.lease.request_share.assert_called_once_with(expected_token="state-1")
        self.plan.assert_not_called()
        self.auth.assert_any_call("browser.publish")

    def test_story_does_not_use_feed_composer(self):
        self.lease.command.return_value=dict(origin="https://www.instagram.com",kind="post",available=True,
                                             mediaPresent=True,canShare=True,composeToken="state-2")
        self.assertIn("게시 대상",self.run_turn("인스타그램 스토리에 올려줘"))
        self.lease.request_share.assert_not_called()
        self.lease.command.return_value["kind"]="story"
        self.assertIn("승인 요청",self.run_turn("인스타그램 스토리에 올려줘"))
        self.lease.request_share.assert_called_once_with(expected_token="state-2")

    def test_login_handoff_and_resume_only_original_question(self):
        self.lease.command.return_value=dict(sensitive=True)
        self.assertIn("로그인",self.run_turn("문서 목록 열어줘"))
        self.lease.remember.assert_called_once_with("문서 목록 열어줘")
        self.lease.resume.return_value="문서 목록 열어줘"
        self.lease.command.return_value=dict(sensitive=False,title="문서",links=[])
        self.plan.return_value='{"action":"answer","text":"문서 화면이 열려 있습니다."}'
        self.assertIn("문서 화면",self.run_turn("로그인했어 이어서 해줘"))
        self.assertIn("문서 목록 열어줘",self.plan.call_args.args[0])
        self.assertNotIn("로그인했어",self.plan.call_args.args[0])
        self.lease.remember.assert_called_with(None)
        self.lease.resume.return_value=None
        self.assertIn("이어갈 작업이 없습니다",self.run_turn("파일 선택했어 계속"))
        self.run_turn("인증번호: 123456")
        self.lease.remember.assert_called_with(None)
        self.assertNotIn("123456",str(self.lease.remember.call_args_list))

    def test_no_account_or_media_never_publishes(self):
        self.lease.command.return_value=dict(origin="https://www.instagram.com",available=True,mediaPresent=False,canShare=True)
        self.assertIn("미디어를 직접 선택",self.run_turn("인스타그램에 올려줘"))
        self.lease.request_share.assert_not_called()
        self.auth.side_effect=ValueError("권한 없음")
        with self.assertRaisesRegex(ValueError,"권한"):
            self.run_turn()
