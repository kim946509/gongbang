import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"live"))
import manager_board
import manager_room


class BoardTest(unittest.TestCase):
    def test_all_open_work_and_recent_closed_work_across_sessions(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ,GONGBANG_DATA=temp):
            with manager_room.database() as con:
                con.executemany("INSERT INTO sessions VALUES(?,?,?)", [("a","첫 대화",1),("b","둘째 대화",2)])
                for i in range(16):
                    state="awaiting_confirmation" if i==0 else "completed"
                    con.execute("INSERT INTO runs(id,session,request_id,question,status,created) VALUES(?,?,?,?,?,?)",
                                (str(i),"a" if i%2 else "b",str(i),"요청 "+str(i),state,i))
                worker={"id":"project-id","screen":"project/mac/fixture","name":"프로젝트 담당"}
                manager_room.event(con,"15","delegated","task",worker)
                manager_room.event(con,"15","result","private report text",worker)
            rows=manager_board.overview()["work"]
            self.assertEqual(len(rows),13)
            self.assertEqual(rows[-1]["id"],"0")
            self.assertEqual(rows[0]["staff"],[{"name":"프로젝트 담당","state":"result"}])
            self.assertEqual({r["session"] for r in rows},{"a","b"})
            self.assertNotIn("private report text",str(rows))
            initial=manager_board.activity()
            self.assertEqual(initial["events"],[])
            with manager_room.database() as con:
                manager_room.event(con,"0","applied","완료")
            follow=manager_board.activity(str(initial["cursor"]))
            self.assertEqual([(e["session"],e["kind"]) for e in follow["events"]],[("b","applied")])
            self.assertEqual(manager_board.activity(str(follow["cursor"]))["events"],[])
            with self.assertRaises(ValueError):
                manager_board.activity("-1")
