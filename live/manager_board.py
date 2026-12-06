"""Read-only summary of the representative's active and recent requests across chats."""
import manager_room


def activity(cursor=None):
    """Initialize from live runs, then follow new office events using durable event IDs."""
    if cursor is not None and (not cursor.isascii() or not cursor.isdigit() or len(cursor)>18):
        raise ValueError("업무 기록 위치를 확인하세요.")
    manager_room.recover()
    with manager_room.database() as con:
        con.execute("BEGIN")
        head = con.execute("SELECT COALESCE(MAX(id),0) FROM events").fetchone()[0]
        query = """SELECT e.id,e.runId,e.kind,e.screen,e.agent,e.agentId,substr(e.text,1,1500) AS text,
                          r.session,r.status,p.sender,p.recipient FROM events e JOIN runs r ON e.runId=r.id LEFT JOIN peer_routes p ON p.event_id=e.id """
        if cursor is None or int(cursor)>head:
            rows = con.execute(query+"WHERE r.status IN ('running','applying') ORDER BY e.id")
        else:
            rows = con.execute(query+"WHERE e.id>? ORDER BY e.id LIMIT 256",(int(cursor),))
        events = [manager_room.event_payload(row) for row in rows]
        position = events[-1]["id"] if cursor is not None and events else head
        return {"cursor":position,"events":events}


def overview():
    manager_room.recover()
    with manager_room.database() as con:
        con.execute("BEGIN")
        rows = con.execute("""
            WITH pending AS (
                SELECT id FROM runs WHERE status IN ('running','applying','awaiting_confirmation')
            ), recent AS (
                SELECT id FROM runs WHERE id NOT IN (SELECT id FROM pending)
                ORDER BY created DESC LIMIT 12
            )
            SELECT id, session, status, substr(question,1,180) AS question
            FROM runs WHERE id IN pending OR id IN recent ORDER BY created DESC, id
        """)
        requests = []
        for row in rows:
            item = dict(row)
            staff = {}
            for event in con.execute("""
                SELECT e.agentId,e.agent,e.kind,p.sender,p.recipient FROM events e LEFT JOIN peer_routes p ON p.event_id=e.id
                WHERE e.runId=? AND e.agentId IS NOT NULL AND e.kind IN
                ('delegated','result','error','interrupted','peer_request','peer_reply') ORDER BY e.id
            """, (item["id"],)):
                state = event["kind"]
                if event["sender"] is not None:
                    routed=manager_room.event_payload(event)
                    actor=routed["recipient"] if state=="peer_request" else routed["sender"]
                    staff[actor["id"]]={"name":actor["name"], "state":{"peer_request":"delegated","peer_reply":"result"}.get(state,state)}
                    continue
                if state == "delegated" and item["status"] in ("failed", "interrupted"):
                    state = "interrupted"
                staff[event["agentId"]] = {"name":event["agent"], "state":state}
            requests.append(dict(item, staff=list(staff.values())))
        return {"work":requests}
