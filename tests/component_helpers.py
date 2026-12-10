"""AppTest는 custom component를 그리지 못한다. 컴포넌트에 보내는 데이터를 기록하고,
화면에서 누른 것은 이벤트로 직접 Python 처리 함수에 넣어 같은 효과를 낸다."""

import uuid

from src.ui.components import case_events, case_ui, pages_events, pages_ui

MOUNTS: dict = {}


def install(monkeypatch):
    MOUNTS.clear()
    monkeypatch.setattr(case_ui, "mount", lambda kind, data, *, key, ctx: MOUNTS.__setitem__(
        key, {"kind": kind, "data": data, "ctx": ctx}))
    # 케이스 화면이 아닌 페이지(배정, 내 업무, 접수, 둘러보기, 사용자)의 컴포넌트도 같은 방식으로 기록한다
    monkeypatch.setattr(pages_ui, "mount", lambda kind, data, *, key, ctx: MOUNTS.__setitem__(
        key, {"kind": kind, "data": data, "ctx": ctx, "pages": True}))


def send(at, key, event_type, payload=None, *, event_id=None):
    """key 컴포넌트가 이벤트를 보낸 것처럼 처리하고 화면을 다시 그린다. 처리됐는지 돌려준다."""
    event = {"id": event_id or uuid.uuid4().hex, "type": event_type, "payload": payload or {}}
    handler = pages_events if MOUNTS[key].get("pages") else case_events
    done = handler.handle(event, MOUNTS[key]["ctx"], at.session_state)
    at.run()
    return done
