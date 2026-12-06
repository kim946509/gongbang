from contextlib import ExitStack
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import chat_extras as extras
import catalog_live


class ExplicitTargets(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ,GONGBANG_DATA=stack.enter_context(tempfile.TemporaryDirectory())))
        self.index={"projects":[{"host":host,"project":"weather","title":"Weather"} for host in ("mac","mini")]}
        self.actors=catalog_live.project_agents(self.index)
        self.caps=Mock(wraps=extras.capabilities)
        self.caps.project_index.return_value=self.index
        self.caps.roster.return_value=self.actors
        self.caps.require_permission.return_value=1
        self.caps.snapshot.return_value={"workingTree":"clean"}
        stack.enter_context(patch.object(extras,"capabilities",self.caps))
        self.engine=stack.enter_context(patch("assistant_chat.codex_room_reply",return_value="검토 완료"))
        stack.enter_context(patch("research.codex_environment",return_value={}))
        self.material=stack.enter_context(patch.object(extras,"material",return_value="첨부 근거"))
        self.default=Mock(side_effect=AssertionError("unexpected default actor"))
        self.tags=extras.parse({"mentions":[self.actors[1]["id"]]})

    def test_duplicate_labels_route_by_registration_and_room(self):
        for kind,sid in (("screen","one"),("screen","one"),("personal","one"),("screen","two")):
            result=extras.answer(kind,sid,"turn","Git 변경?",self.tags,self.default)
            self.assertEqual(result["agent"],self.actors[1]["name"])
        rooms=[call.args[0] for call in self.engine.call_args_list]
        self.assertEqual(rooms[0].storage.home,rooms[1].storage.home)
        self.assertEqual(len({r.storage.home for r in rooms}),3)
        for call in self.caps.snapshot.call_args_list:
            self.assertEqual(call.kwargs["topic"],"Git")
            self.assertEqual(call.kwargs["index"]["projects"],[self.index["projects"][1]])
        self.assertIn("첨부 근거",self.engine.call_args.args[3]([]))
        extras.remove_rooms("screen","one")
        with self.assertRaisesRegex(ValueError,"삭제"):
            extras.answer("screen","one","later","다시",self.tags,self.default)

    def test_all_recipients_checked_before_vision(self):
        self.caps.require_permission.side_effect=ValueError("권한이 해제되었습니다")
        with self.assertRaisesRegex(ValueError,"권한"):
            extras.answer("personal","room","turn","첨부",self.tags,self.default)
        self.material.assert_not_called()
        self.engine.assert_not_called()
