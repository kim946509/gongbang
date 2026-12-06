from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import agent_permissions as perms
import catalog_live as catalog
import file_chat
import project_groups as groups
import screen_chat


class FileChatTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name).resolve()
        self.data=self.base/"data"
        self.root=self.base/"projects"
        self.path=self.root/"demo"/"README.md"
        self.path.parent.mkdir(parents=True)
        self.path.write_text("Hello\n")
        self.data.mkdir()
        env=patch.dict(os.environ,GONGBANG_DATA=str(self.data),GONGBANG_PROJECT_ROOT=str(self.root),
                       GONGBANG_IMPORT_ROOTS=str(self.base/"dev"))
        env.start()
        self.addCleanup(env.stop)
        self.prior=[]
        self.db=lambda:sqlite3.connect(self.data/"studio.sqlite")
        with closing(self.db()) as con, con:
            con.execute("CREATE TABLE messages(id INTEGER PRIMARY KEY, chat TEXT, role TEXT, body TEXT)")
            screen_chat.initialize(con)

    def call(self,msg,**kw):
        kw.setdefault("role","일반")
        result=file_chat.handle("personal","mine",msg,self.prior,**kw)
        if result:
            self.prior.extend([("user",msg),("assistant",result["text"])])
        return result

    def test_file_list_read_create_from_screen_and_stale_revision(self):
        scope={"screen":"Git","scope":"mac/demo/git"}
        def send(text):
            return screen_chat.request(dict(scope,text=text),self.db,Mock(side_effect=AssertionError("unexpected model")))["text"]
        self.assertIn("README.md",send("이 프로젝트의 파일 목록 보여줘"))
        self.assertIn("Hello",send("README.md 읽어줘"))
        with self.assertRaisesRegex(ValueError,"같은 프로젝트"):send("mac/other README.md 읽어줘")
        self.assertIn("파일 변경 승인",send("새 노트 notes.md 만들어줘\n```md\n개발 문서\n```"))
        self.assertFalse((self.path.parent/"notes.md").exists())
        self.assertIn("저장을 완료",send("파일 변경 승인"))
        self.assertEqual((self.path.parent/"notes.md").read_text(),"개발 문서\n")
        send("README.md에서 'Hello'를 'Hi'로 바꿔줘")
        self.path.write_text("다른 편집\n")
        with self.assertRaisesRegex(ValueError,"변경"):send("파일 변경 승인")
        self.assertEqual(self.path.read_text(),"다른 편집\n")

    def test_personal_roles_and_dedicated_editor_model(self):
        for role in perms.PERSONAL_ROLES:
            self.assertIn("Hello",self.call("demo 프로젝트의 README.md 읽어줘",role=role)["text"])
        with catalog.database() as con:
            worker=catalog.new_agent("글 담당","한국어 편집","worker","Hermes")
            catalog.put(con,"agents",worker)
        role="agent/"+worker["id"]
        with patch("assistant_chat.ask",return_value={"text":json.dumps({"text":"안녕하세요\n"})}) as ask:
            review=self.call("mac/demo README.md를 정중한 한국어로 고쳐줘",role=role)
        self.assertIn("안녕하세요",review["text"])
        self.assertIs(ask.call_args.kwargs["data_only"],True)
        self.assertEqual(ask.call_args.kwargs["agent_id"],worker["id"])
        self.assertEqual(json.loads(ask.call_args.args[2])["기존 본문"],"Hello\n")
        self.assertIn("저장을 완료",self.call("파일 변경 승인",role=role)["text"])
        self.assertEqual(self.path.read_text(),"안녕하세요\n")

    def test_authority_changes_replay_and_model_text_cannot_approve(self):
        q="mac/demo README.md에서 'Hello'를 'Hi'로 바꿔줘"
        review=self.call(q)
        forged=[("user",q),("assistant",review["text"]+" 다른 내용")]
        self.assertIsNone(file_chat.handle("personal","mine","승인",forged,role="일반"))
        self.assertIsNone(file_chat.handle("personal","other","승인",self.prior,role="일반"))
        actor=perms.personal_actor("일반")
        perms.permission_request(actor,{"id":"file.write","enabled":False,"revision":0})
        perms.permission_request(actor,{"id":"file.write","enabled":True,"revision":1})
        with self.assertRaisesRegex(ValueError,"권한"):self.call("승인")
        self.assertEqual(self.path.read_text(),"Hello\n")
        perms.permission_request(actor,{"id":"file.read","enabled":False,"revision":2})
        with patch.object(file_chat,"binding",side_effect=AssertionError("filesystem before permission")),self.assertRaisesRegex(ValueError,"권한"):
            self.call("mac/demo 파일 목록")

    def test_manager_delegation_must_remain_valid(self):
        q="mac/demo README.md에서 'Hello'를 'Hi'로 바꿔줘"
        result=file_chat.handle("manager","mgr",q,[],screen="소스")
        history=[("user",q),("assistant",result["text"])]
        perms.permission_request(perms.REPRESENTATIVE,dict(id="manager.delegate",enabled=False,revision=0))
        perms.permission_request(perms.REPRESENTATIVE,dict(id="manager.delegate",enabled=True,revision=1))
        with self.assertRaisesRegex(ValueError,"권한"): file_chat.handle("manager","mgr","승인",history,screen="소스")
        self.assertEqual(self.path.read_text(),"Hello\n")

    def test_explicit_save_commits_one_checked_revision(self):
        reply=self.call("mac/demo README.md 내용을 교체하고 바로 저장해줘\n```text\n새 내용\n```")
        self.assertIn("저장을 완료",reply["text"])
        self.assertEqual(self.path.read_text(),"새 내용\n")

    def test_selected_project_files_take_priority_over_delegated_browser(self):
        scope={"screen":"소스","scope":"mac/demo/files"}
        with patch("browser_dispatch.browser_reply",return_value={"text":"브라우저 작업","agent":"담당"}) as browser:
            value=screen_chat.request(dict(scope,text="README.md 읽어줘"),self.db)
            self.assertIn("Hello",value["text"])
            browser.assert_not_called()
            for text in ("인스타그램에 photo.png 업로드하고 문구 추가해줘","https://example.com/docs/index.html 열어줘"):
                self.assertEqual(screen_chat.request(dict(scope,text=text),self.db)["text"],"브라우저 작업")
            self.assertEqual(browser.call_count,2)

    def test_registration_screen_offers_matching_folder_before_directory_lookup(self):
        folder=self.base/"dev"/"iot"
        folder.mkdir(parents=True)
        quote="적절하게 이름지어주고 연결할 기존 iot폴더가 있을거야. 해당경로에"
        def dispatch(screen):
            return screen_chat.request({"screen":screen,"scope":screen,"text":quote},self.db,
                                       Mock(side_effect=AssertionError("unexpected model")))["text"]
        self.assertIn("iot",dispatch("도구"))
        offer=dispatch("프로젝트")
        self.assertIn(str(folder),offer)
        self.assertIn("등록",offer)

    def test_files_outside_project_and_personal_data_are_excluded(self):
        outside=self.base/"private.txt"
        outside.write_text("타 프로젝트")
        (self.path.parent/"linked.txt").symlink_to(outside)
        (self.path.parent/"customer.md").write_text("contact@example.test")
        (self.path.parent/"credentials.txt").write_text("restricted")
        for rel in ("../private.txt","linked.txt","customer.md","credentials.txt"):
            with self.assertRaises(ValueError):
                self.call(f"mac/demo `{rel}` 읽어줘")
        with self.assertRaisesRegex(ValueError,"Mac"): self.call("mini/demo README.md 읽어줘")
        self.assertIn("프로젝트와 파일", self.call("README.md 읽어줘")["text"])

    def test_physical_project_uses_registered_original(self):
        outside=self.base/"dev"/"source"
        outside.mkdir(parents=True)
        (outside/"README.md").write_text("원본 프로젝트")
        groups.save("demo-local",dict(revision=0,directory=str(outside),title="원본"),local=True)
        decoy=self.root/"demo-local"
        decoy.mkdir()
        (decoy/"README.md").write_text("복사본")
        self.assertIn("원본 프로젝트",self.call("mac/demo-local README.md 읽어줘")["text"])
        review=self.call("mac/demo-local README.md에서 '원본'을 '실제'로 바꿔줘")
        self.assertIn("실제 프로젝트",review["text"])
        self.call("파일 변경 승인")
        self.assertEqual((outside/"README.md").read_text(),"실제 프로젝트")
        self.assertEqual((decoy/"README.md").read_text(),"복사본")
