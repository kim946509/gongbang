"""One project lead may ask one scoped, read-only colleague for evidence per assignment."""
import json

from engine_rooms import EngineRoom
from model_input import checked_model_input

FOCUSES = {
    "status": "현재 확인되는 상태는 무엇인가요?",
    "evidence": "판단을 뒷받침하는 근거를 확인해 주시겠어요?",
    "gaps": "아직 확인되지 않은 항목은 무엇인가요?",
    "changes": "최근 확인된 변화는 무엇인가요?",
}
READ_SCREENS = {"Git", "소스", "ERD", "소스 흐름", "테스트", "배포", "로그", "모니터링", "정보"}


def identity(row):
    return {key: row.get(key) for key in ("host","project","directory","repository","revision","members","claim")}


def actor_dto(actor):
    return {key: actor[key] for key in ("id","name","screen")}


class Consultation:
    def __init__(self, manager, run, session, turn, lead, topic, projects):
        self.m = manager
        self.run, self.session, self.turn = run, session, turn
        self.lead, self.topic = lead, topic
        self.rows = {(p["host"],p["project"]): p for p in projects}
        self.peers = {}
        self.scope = None
        self.allowed = None
        self.requested = None
        self.material = ""

    def row(self, actor):
        bound = actor if actor.get("kind") == "project" else self.lead
        return self.rows[(bound["host"],bound["project"])]

    def grants(self, actor):
        index = {"projects":[self.row(actor)]}
        check = self.m.caps().require_permission
        role = "project.consult" if actor.get("kind") == "project" else "screen.consult"
        options = dict(screen=actor["screen"],agent_id=actor["id"],index=index)
        revisions = [check(role,**options)]
        if self.topic == "소스":
            revisions.append(check("file.read",**options))
        return revisions

    def candidates(self):
        if (self.lead["host"],self.lead["project"]) not in self.rows:
            return []
        actors = self.m.caps().roster({"projects":list(self.rows.values())})
        for actor in actors:
            if actor["id"] == self.lead["id"] or (self.allowed is not None and actor["id"] not in self.allowed):
                continue
            if actor.get("kind") == "project":
                if (actor["host"],actor["project"]) not in self.rows:
                    continue
            elif actor.get("kind") != "screen" or actor["screen"] != self.topic or self.topic not in READ_SCREENS:
                continue
            try:
                revisions = self.grants(actor)
            except ValueError:
                continue
            self.peers[actor["id"]] = (actor,revisions)
            if len(self.peers) == 12:
                break
        return [actor_dto(a) for a,_ in self.peers.values()]

    def authority(self, peer=None, *, check_audience=False):
        # A pending model call may outlive a role edit or a project moving to a new registration.
        caps = self.m.caps()
        current = {(p["host"],p["project"]):p for p in caps.project_index()["projects"]}
        actors = [self.lead] + ([peer] if peer else [])
        if check_audience:
            actors.extend(a for a,_ in self.peers.values() if a != peer)
        for actor in actors:
            row = self.row(actor)
            fresh = current.get((row["host"],row["project"]))
            if fresh is None or identity(row) != identity(fresh):
                raise ValueError("협업 중 프로젝트 등록 정보가 변경되었습니다.")
            if check_audience and actor["id"] in self.peers and self.grants(actor) != self.peers[actor["id"]][1]:
                raise ValueError("협업 중 동료 권한이 변경되었습니다.")
        return [caps.require_permission("manager.delegate",agent_id="office:representative"),
                self.grants(self.lead),self.grants(peer) if peer else None]

    def trace(self, kind, text, sender, recipient):
        text = checked_model_input(text)
        with self.m.database() as con:
            event = self.m.event(con,self.run,kind,text,recipient)
            con.execute("INSERT INTO peer_routes(event_id,sender,recipient) VALUES(?,?,?)",
                        (event,*[json.dumps(actor_dto(a),ensure_ascii=False) for a in (sender,recipient)]))

    def handle(self, report, permissions, data, previous):
        choices = self.candidates()
        if self.requested and self.requested not in self.peers:
            raise ValueError("지정한 동료에게 이 자료를 요청할 권한이 없습니다.")
        if not choices:
            return report(data,previous)
        # Decisions and responses from wider audiences must never seed a single-project report.
        audience = [(actor_dto(a),identity(self.row(a)),rev) for a,rev in self.peers.values()]
        self.scope = (self.m.caps().fingerprint([self.topic,audience,permissions])
                      if any(a.get("kind")=="project" for a,_ in self.peers.values()) else None)
        hint = {"가능한 동료":choices,"조회 초점":FOCUSES,
                "지시":"직접 답할 수 있으면 peerId와 focus를 비워 둔다. 동료 확인이 필요하거나 요청되면 대상 id와 조회 초점 하나를 고른다. "
                       "answer에는 지금 본인의 자료만으로 확인한 내용을 쓴다."}
        schema = self.m.shape(answer=self.m.TEXT,peerId=self.m.TEXT,focus=self.m.TEXT)
        raw = report(dict(data,**hint),previous,suffix="choose",audience=self.scope,schema=schema)
        decision = json.loads(raw)
        own = self.m.answer_of(decision)
        chosen = self.peers.get(self.requested or decision.get("peerId"))
        focus = FOCUSES.get(decision.get("focus")) or (FOCUSES["evidence"] if self.requested else None)
        def verify_lead(*, check_audience=False):
            authority = self.authority(check_audience=check_audience)
            if [authority[0],authority[1][0]] != permissions:
                raise ValueError("프로젝트 담당자의 권한이 변경되었습니다.")
        if not chosen or not focus:
            try:
                verify_lead(check_audience=True)
            except ValueError:
                verify_lead()
                return report(data,previous)
            return own
        peer, revision = chosen
        asked = False
        try:
            authority = self.authority(peer,check_audience=True)
            if authority[0] != permissions[0] or authority[1][0] != permissions[1] or authority[2] != revision:
                raise ValueError("협업 전에 담당자 권한이 변경되었습니다.")
            row = self.row(peer)
            # Only a bounded question assembled from approved fields crosses projects.
            question = f'{row["project"]} 프로젝트의 {self.topic} 자료에서 {focus}'
            if peer.get("kind") == "screen":
                assignment = data["업무"]
                named = self.m.mentioned_projects(assignment,self.rows.values())
                if not named - {(row["host"],row["project"])}:
                    question += " 현재 맡은 질문은 다음과 같습니다. "+checked_model_input(assignment)[:900]
            self.trace("peer_request",question,self.lead,peer)
            asked = True
            index = {"projects":[row]}
            scope_screen = "project/"+row["host"]+"/"+row["project"]
            facts = self.m.caps().snapshot(scope_screen,question,index=index,topic=self.topic)
            if isinstance(facts,dict) and facts.get("error"):
                raise ValueError("동료가 요청한 자료를 조회하지 못했습니다.")
            if self.material:
                facts={"자료":facts,"사용자첨부":self.material}
            peer_key = json.dumps([self.session,"peer",self.lead["id"],peer["id"],self.topic,
                                   self.m.caps().fingerprint(identity(row)),self.scope],ensure_ascii=False)
            if self.authority(peer,check_audience=True) != authority:
                raise ValueError("자료 확인 중 담당자 권한이 변경되었습니다.")
            if peer.get("kind") == "project":
                reply = self.m.project_report(peer_key,self.turn+"/peer",peer,index,authority,
                        {"직원":peer["name"],"업무":question,"자료":self.m.bounded(facts,14000)},[])
            else:
                room = EngineRoom("manager-screen",peer_key,self.turn+"/peer",self.m.project_ops.data_dir(),
                                  generation=self.m.caps().fingerprint(authority))
                result = self.m.assistant_chat.ask(peer["screen"],question,
                        "이 프로젝트에 한정해 근거를 확인하고 동료에게 짧게 보고하세요. 자료\n"+self.m.bounded(facts,14000),
                        [],data_only=True,room=room,project=row["host"]+"/"+row["project"])
                reply = result["text"]
            reply = self.m.answer_of({"answer":reply})[:3600]
            if self.authority(peer,check_audience=True) != authority:
                raise ValueError("동료 보고 전달 전에 권한이 변경되었습니다.")
            self.trace("peer_reply",reply,peer,self.lead)
        except Exception:
            if asked:
                self.trace("error","동료 보고를 전달할 수 없었습니다.",peer,self.lead)
            verify_lead()
            solo = report(data,previous) if self.scope else own
            return solo+"\n\n동료 확인을 완료하지 못해 제 자료로 확인한 내용만 보고합니다."
        final = report({"지시":"방금 받은 참고 답변을 검토해 본인이 대표에게 보낼 최종 보고를 작성하세요.",
                        "동료":actor_dto(peer),"문의":question,"동료 보고":reply},[],
                       suffix="followup",audience=self.scope)
        if self.authority(peer,check_audience=True) != authority:
            raise ValueError("최종 보고 전에 협업 권한이 변경되었습니다.")
        return final


def consultation_for(run, session, task, actor, topic):
    import re
    import manager_room
    projects = task.get("peerProjects")
    if not projects:
        return None
    with manager_room.database() as con:
        owner = con.execute("SELECT question FROM runs WHERE id=? AND session=?", (run,session)).fetchone()
    if not owner:
        return None
    # The representative may also explicitly ask the lead to seek another opinion in its assignment.
    request = owner[0]+"\n"+task["question"]
    separate = len(manager_room.mentioned_projects(owner[0],projects)) > 1 or bool(
        re.search(r"동료|다른\s*(?:담당|직원|에이전트)|(?:담당|직원|에이전트).{1,30}(?:담당|직원|에이전트)",request))
    if not task.get("requestedPeer") and not re.search(r"협업|협조|상의|협의|자문|교차\s*검토|도움.{0,8}(?:받|구하|요청)|(?:같이|함께).{0,16}(?:확인|검토)|\b(?:consult|collaborat\w*|coordinate|ask (?:the |another )?.*?(?:agent|colleague))\b",request,re.I) and not (separate and re.search(r"물어|문의|의견|답변.{0,6}받|확인.{0,6}받",request)):
        return None
    exchange=Consultation(manager_room,run,session,run+"/"+str(task["position"]),actor,topic,projects)
    exchange.allowed=task.get("allowedPeers")
    exchange.requested=task.get("requestedPeer")
    exchange.material=task.get("attachedMaterial","")
    return exchange
