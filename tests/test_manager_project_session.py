"""Delegated Codex conversations are scoped to one HQ room, project and grant revision."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
from manager_room import project_report


class ProjectSessionTest(unittest.TestCase):
    def test_resume_isolate_invalidate_and_retry(self):
        calls=[]
        def invoke(text,directory,native,*,schema):
            calls.append((json.loads(text),native))
            return '{"answer":"확인"}',native or f'thread-{len(calls)}'
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,GONGBANG_DATA=tmp), \
                patch("manager_room.codex_environment",return_value={"HOME":tmp}), \
                patch("codex_session.run_session",side_effect=lambda text,env,directory,native,**kw:
                      invoke(text,directory,native,**kw)):
            def report(room,project,turn,revision=0):
                record={"host":"mac","project":project}
                actor=dict(record,id=project,name=project,duty="개발")
                return project_report(room,turn,actor,{"projects":[record]},[0,revision],
                                      {"업무":turn},[["assistant","legacy"]])
            report("office","a","one")
            report("office","b","one")
            report("office","a","two")
            self.assertEqual(calls[-1],({"업무":"two"},"thread-1"))
            report("office","a","two")
            self.assertEqual(len(calls),3)
            report("new-office","a","three")
            self.assertIsNone(calls[-1][1])
            report("office","a","four",revision=1)
            self.assertIsNone(calls[-1][1])
            self.assertEqual(calls[-1][0]["이전 보고"],[])
