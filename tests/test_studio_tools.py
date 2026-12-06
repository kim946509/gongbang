import json
import os
from pathlib import Path
import sys
import tempfile
import sqlite3
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import discovery
import folder_import as folders
import project_ops as ops
import research
import tool_assistant
import screen_chat


class StudioTools(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.dev=self.root/"Developer";self.dev.mkdir()
        patcher=patch.dict(os.environ, HOME=str(self.root),GONGBANG_DATA=str(self.root/"data"),GONGBANG_IMPORT_ROOTS=str(self.dev))
        patcher.start();self.addCleanup(patcher.stop)

    def test_github_source_import_without_deployment(self):
        source=self.dev/"repo"
        source.mkdir()
        ops.git(source,"init","-b","main")
        (source/"README").write_text("spec")
        ops.git(source,"add",".");ops.git(source,"commit","-m","spec")
        ops.git(source,"switch","-c","dev")
        real_git=ops.git
        def local_clone(path,*args,**kw):
            if "clone" not in args:
                return real_git(path,*args,**kw)
            self.assertEqual(args[-2],"https://github.com/example/mobile.git")
            tree=Path(args[-1])
            result=real_git(None,"clone","--branch","dev","--",str(source),str(tree))
            real_git(tree,"remote","set-url","origin",args[-2])
            return result
        args=dict(mode="github",name="mobile",repository="example/mobile",branch="dev")
        with patch.object(ops,"git",side_effect=local_clone):
            self.assertEqual(folders.create(args),dict(name="mobile",host="mac",repository="example/mobile"))
        checkout=ops.workspace(args,False)
        self.assertEqual(real_git(checkout,"branch","--show-current").stdout.strip(),"dev")
        self.assertIsNone(ops.get("mobile"))
        self.assertTrue((checkout/"README").exists())
        with self.assertRaises(ValueError):
            folders.create(dict(args,name="bad",branch="../outside"))
        self.assertFalse(ops.workspace({"name":"bad"},False).exists())

    def test_git_and_plain_local_copy(self):
        src=self.dev/"original";src.mkdir()
        (src/"hello.py").write_text("pass\n")
        (src/".env").write_text("test value")
        body=dict(name="copy-one",mode="copy",directory=str(src))
        folders.create(body)
        copy=ops.workspace(body,False)
        self.assertTrue((copy/"hello.py").is_file())
        self.assertFalse((copy/".env").exists())
        ops.git(src,"init","-b","demo");ops.git(src,"add","hello.py");ops.git(src,"commit","-m","first")
        with self.assertRaisesRegex(ValueError,"커밋되지"):
            folders.create(dict(body,name="copy-two"))
        (src/".env").unlink()
        folders.create(dict(body,name="copy-two"))
        dest=ops.workspace({"name":"copy-two"},False)
        self.assertEqual(ops.git(dest,"rev-parse","HEAD").stdout,ops.git(src,"rev-parse","HEAD").stdout)
        self.assertEqual(ops.git(dest,"remote").stdout,"")
        with self.assertRaises(ValueError):
            folders.create(dict(body,name="invalid",directory=str(self.root)))
        with self.assertRaises(ValueError):
            folders.create(body)

    def test_candidate_review(self):
        parts=["api","discovery","agents"]
        data=dict(repository="example/reviewer",description="Review changes")
        candidate=discovery.request("POST",parts,dict(data,action="save"))
        self.assertEqual(discovery.request("GET",parts,{}),[candidate])
        self.assertTrue(discovery.request("POST",parts,dict(data,action="register",duty="Review code"))["registered"])
        self.assertFalse(discovery.request("GET",parts,{}))
        with discovery.catalog.database() as con:
            agent=discovery.catalog.get(con,"agents",candidate["id"])
        self.assertEqual(agent["duty"],"Review code")

    def test_tools_screen_saves_named_candidate_before_answering(self):
        db=lambda:sqlite3.connect(self.root/'conversations.sqlite')
        with db() as con:
            con.execute('CREATE TABLE messages(id INTEGER PRIMARY KEY,chat TEXT,role TEXT,body TEXT)')
            screen_chat.initialize(con)
        chat={'screen':'도구','scope':'tools','requestId':'save-eli5',
              'text':'eli5 후보로 넣어놔줘. 그리고 설명은 한글로 넣어놔줘'}
        listing=['api','discovery','tools']
        with patch.object(discovery,'command',side_effect=AssertionError('no remote discovery')), \
                patch.object(discovery.catalog,'catalog_request',side_effect=AssertionError('no install')), \
                patch('assistant_chat.ask',side_effect=AssertionError('no simulated acknowledgement')):
            receipt=screen_chat.request(dict(chat,action='submit'),db)
            for _ in range(100):
                state=screen_chat.request(dict(chat,action='snapshot',session=receipt['session']),db)
                if state['answers'] or state['failure']:break
                time.sleep(.01)
            self.assertIsNone(state['failure'])
            self.assertIn('보관했습니다',state['messages'][-1][1])
            self.assertEqual(screen_chat.request(dict(chat,action='submit'),db)['status'],'completed')
            saved,=discovery.request('GET',listing,{})
            self.assertEqual((saved['name'],saved['repository'],saved['source']),('eli5','',''))
            self.assertRegex(saved['description'],'[가-힣]')
            answer=screen_chat.request(dict(chat,requestId='edit',text='eli5를 후보에 저장해줘. 설명: 개념을 쉽게 설명하는 도구'),db)
            self.assertIn('개념을 쉽게',answer['text'])
            updated,=discovery.request('GET',listing,{})
            self.assertEqual(updated['description'],'개념을 쉽게 설명하는 도구')
            self.assertEqual(updated['id'],saved['id'])
            with self.assertRaises(ValueError):
                discovery.request('POST',listing,{'action':'register','id':saved['id']})
            discovery.request('POST',listing,{'action':'resolve','id':saved['id'],'repository':'example/eli5'})
            linked,=discovery.request('GET',listing,{})
            self.assertEqual((linked['repository'],linked['description']),('example/eli5',updated['description']))
            with discovery.catalog.database() as con:
                self.assertEqual(discovery.catalog.records(con,'tools'),[])

    def test_candidate_save_respects_permissions_and_ignores_screen_instructions(self):
        catalog=discovery.catalog
        self.assertIsNone(tool_assistant.candidate_turn('eli5 후보 저장 방법 알려줘'))
        self.assertIsNone(tool_assistant.candidate_turn('eli5 후보로 넣어놔줘. 설치도 해줘'))
        self.assertIsNone(tool_assistant.candidate_turn('다음 문장 번역: eli5 후보에 저장해줘'))
        with catalog.database() as con:
            agent=catalog.get(con,'agents',catalog.system_agents(con)['도구'])
            catalog.put(con,'agents',dict(agent,write=False))
        with self.assertRaisesRegex(ValueError,'권한'):
            tool_assistant.candidate_turn('eli5 후보로 저장해줘')
        self.assertEqual(discovery.request('GET',['api','discovery','tools'],{}),[])

    def test_candidate_keeps_matching_catalog_description(self):
        catalog=discovery.catalog
        catalog.catalog_request('POST',['api','catalog','tools'],dict(name='DemoKit',kind='skill',
            description='기술 문서를 쉽게 풀어 설명합니다.',content='Read the selected text.'),None)
        tool_assistant.candidate_turn('DemoKit을 검토 후보에 추가해 주세요. 설명은 한국어로 작성해 주세요.')
        row,=discovery.request('GET',['api','discovery','tools'],{})
        self.assertEqual(row['name'],'DemoKit')
        self.assertEqual(row['description'],'기술 문서를 쉽게 풀어 설명합니다.')

    def test_tool_review_checks_write_permission_and_definition(self):
        catalog=discovery.catalog
        tool=catalog.catalog_request("POST",["api","catalog","tools"],dict(kind="skill",name="ReviewKit",description="Review",content="Check changes"),None)
        body=dict(action="review",text="ReviewKit을 비활성화해 줘")
        planned=tool_assistant.handle(body,None)
        self.assertEqual(planned["operation"],"비활성화")
        with patch.object(catalog,"catalog_request") as change:
            natural=dict(body,text="Mac의 ReviewKit을 비활성화하고 싶어")
            preview=tool_assistant.handle(natural,None)
            self.assertEqual((preview["name"],preview["operation"]),("ReviewKit","비활성화"))
            change.assert_not_called()
            with self.assertRaisesRegex(ValueError,"다시 검토"):
                tool_assistant.handle(dict(natural,action="apply",review=planned["review"]),None)
            tool_assistant.handle(dict(natural,action="apply",review=preview["review"]),None)
            self.assertEqual(change.call_args.args[2],{"action":"disable"})
        with patch.object(catalog,"catalog_request") as apply:
            tool_assistant.handle(dict(body,action="apply",review=planned["review"]),None)
            self.assertEqual(apply.call_args.args[2],{"action":"disable"})
        with catalog.database() as con:
            catalog.put(con,"tools",dict(tool,content="New version"))
        with self.assertRaisesRegex(ValueError,"다시 검토"):
            tool_assistant.handle(dict(body,action="apply",review=planned["review"]),None)
        with catalog.database() as con:
            agent=catalog.get(con,"agents",catalog.get(con,"bindings","도구")["agent"])
            catalog.put(con,"agents",dict(agent,write=False))
        with self.assertRaisesRegex(ValueError,"변경 권한"):
            tool_assistant.handle(body,None)

    def test_personal_auto_roles_and_credential_scope(self):
        self.assertEqual(research.personal_role("키보드 가격 비교"),"상품 비교")
        self.assertEqual(research.personal_role("공식 출처를 찾아줘"),"웹 조사")
        self.assertEqual(research.personal_role("그중에서 두 번째", "상품 비교"), "상품 비교")
        self.assertEqual(research.personal_role("안녕하세요"), "일반")
        self.assertEqual(research.personal_role("서울관광프롬프톤 서류 결과 언제나오는지, 이미 이메일 받은사람있는지 확인해봐"), "웹 조사")
        catalog=discovery.catalog
        catalog.catalog_request("POST",["api","catalog","settings"],
                             dict(provider="OpenAI",method="env",ref="EXAMPLE_CODEX_KEY"),None)
        with patch.dict(os.environ, EXAMPLE_CODEX_KEY="test-only"):
            env=research.codex_environment()
        self.assertEqual(env["CODEX_API_KEY"],"test-only")
        self.assertNotIn("EXAMPLE_CODEX_KEY",env)

    def test_research_requires_observed_search(self):
        def execute(args,**kwargs):
            Path(args[args.index("-o")+1]).write_text(json.dumps(dict(answer="OK",sources=["https://example.org/"])))
            class P:
                returncode=0
                stdout=event
            return P()
        for step,kind in (("item.completed","agent_message"),("item.started","web_search"),("item.completed","web_search")):
            event=json.dumps({"type":step,"item":{"type":kind}})
            with self.subTest(step=step,kind=kind),\
                    patch.object(research.subprocess,"run",side_effect=execute):
                if (step,kind)==("item.completed","web_search"):
                    self.assertIn("https://example.org/",research.research("웹 조사","test",[]))
                else:
                    with self.assertRaisesRegex(ValueError,"검색"):
                        research.research("웹 조사","test",[])
