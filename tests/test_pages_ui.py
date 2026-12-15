"""페이지 화면(배정, 내 업무, 접수, 둘러보기, 사용자)의 값 만들기와 이벤트 처리 테스트.

화면 모양은 브라우저에서 시안과 비교한다. 여기서는 컴포넌트에 보내는 값과 Python 쪽 규칙만 확인한다.
"""

import pytest

pytest.importorskip("streamlit")

from src.backend import users  # noqa: E402
from src.backend.review_store import Change, MemoryReviewStore  # noqa: E402
from src.review import review_page  # noqa: E402
from src.ui import assign_view, pages_common as pc, user_admin_view  # noqa: E402
from src.ui.components import pages_events  # noqa: E402


def test_group_label_drops_the_space_before_parenthesis():
    assert pc.group_label("SC-HF-I-01") == "심부전(허혈성)"
    assert pc.group_label("SC-N-02") == "정상"
    assert pc.group_label("UP-1") == "—"
    assert pc.group_key("SC-HYP-03") == "HYP"


def test_when_text_is_korean_time_or_dash():
    assert pc.when_text("2026-12-10T06:02:00+00:00") == "12-10 15:02"
    assert pc.when_text(None) == "—" and pc.when_text("깨진 값") == "—"


def test_assign_page_values_follow_the_mockup(tmp_path):
    states = [
        {"case_id": "SC-N-01", "status": "received", "assignee": None},
        {"case_id": "SC-N-02", "status": "assigned", "assignee": "rev1"},
        {"case_id": "SC-N-03", "status": "revision", "assignee": "rev1"},
        {"case_id": "SC-N-04", "status": "completed", "assignee": "rev2"},
    ]
    data = assign_view.build_page(states, {"rev1": "김검토", "rev2": "이검토"}, ["rev1", "rev2"], tmp_path)
    assert [(t["label"], t["count"]) for t in data["tabs"]] == [
        ("검토 전", 1), ("검토 중", 1), ("재검토 요청", 1), ("검토 완료", 1)]
    assert [c["label"] for c in data["cols"]] == ["케이스", "환자 그룹", "영상", "상태", "담당", "접수"]
    assert data["actions"]["revision"] is None  # 재검토 요청은 보기만
    assert data["actions"]["done"]["needReason"]  # 다시 열기는 사유가 있어야 켜진다
    assert {r["uid"]: r["counts"] for r in data["team"]} == {"rev1": [1, 1, 0], "rev2": [0, 0, 1]}
    assert data["rows"]["doing"][0]["who"] == "rev1"


def test_user_load_text_counts_only_reviewers_cases():
    states = [{"case_id": "a", "status": "in_review", "assignee": "u"}, {"case_id": "b", "status": "assigned", "assignee": "u"},
              {"case_id": "c", "status": "completed", "assignee": "u"}, {"case_id": "d", "status": "revision", "assignee": "x"}]
    reviewer = {"uid": "u", "role": users.REVIEWER}
    assert user_admin_view._load_text(reviewer, states) == "검토 중 2, 완료 1"
    assert user_admin_view._load_text({"uid": "x", "role": users.REVIEWER}, states) == "재검토 요청 1"
    assert user_admin_view._load_text({"uid": "u", "role": users.REGISTRAR}, states) == "—"
    assert user_admin_view._load_text({"uid": "z", "role": users.REVIEWER}, states) == "—"


def test_users_page_marks_own_row_unpickable():
    accounts = [{"uid": "me", "email": "me@t", "role": users.ADMIN, "seen": ""},
                {"uid": "n", "email": "n@t", "role": None, "seen": "12-10 09:12"}]
    data = user_admin_view.build_page(accounts, [], "me")
    rows = {r["id"]: r for r in data["rows"]["all"]}
    assert rows["me"]["pick"] is False and rows["n"]["pick"] is True
    assert [t["count"] for t in data["tabs"]] == [2, 1, 0, 0, 1]
    assert rows["n"]["cells"][1] == {"t": "역할 없음", "c": "sub"} and rows["n"]["cells"][3] == {"t": "12-10 09:12"}
    assert [o["value"] for o in data["actions"]["all"]["options"]] == [users.REVIEWER, users.REGISTRAR, users.ADMIN]


@pytest.fixture
def store(monkeypatch):
    memory = MemoryReviewStore()
    monkeypatch.setattr(review_page, "get_store", lambda: memory)
    monkeypatch.setattr(review_page, "check_role", lambda uid, *allowed: None)
    return memory


def event(kind, payload, event_id="e1"):
    return {"id": event_id, "type": kind, "payload": payload}


def test_events_ignore_unknown_types_and_cases(store):
    state, ctx = {}, {"uid": "admin1", "role": "admin", "case_ids": ["C1"]}
    assert not pages_events.handle(event("nope", {}), ctx, state)
    assert not pages_events.handle(None, ctx, state)
    pages_events.handle(event("act", {"action": "assign", "ids": ["OTHER"], "target": "rev1"}, "e2"), ctx, state)
    assert store.cases == {} and state["pages_msg"][0] == "error"  # 이 화면에 없던 케이스는 건드리지 않는다
    pages_events.handle(event("open_case", {"case_id": "OTHER", "step": 2}, "e3"), ctx, state)
    assert "case_pick" not in state


def test_reopen_needs_a_reason_and_goes_back_to_review(store):
    store.apply("C1", "admin1", lambda case: Change("completed", "rev1"))
    ctx = {"uid": "admin1", "role": "admin", "case_ids": ["C1"]}
    state = {}
    pages_events.handle(event("act", {"action": "reopen", "ids": ["C1"], "reason": ""}, "r1"), ctx, state)
    assert store.cases["C1"]["status"] == "completed" and state["pages_msg"][0] == "error"
    pages_events.handle(event("act", {"action": "reopen", "ids": ["C1"], "reason": "윤곽 재확인"}, "r2"), ctx, state)
    assert store.cases["C1"]["status"] == "in_review" and state["pages_msg"][0] == "success"


def test_open_case_supports_supplement_step(store):
    state, ctx = {}, {"uid": "reg1", "role": "registrar", "case_ids": ["C1"]}
    pages_events.handle(event("open_case", {"case_id": "C1", "step": 3}), ctx, state)
    assert state["case_pick"] == "C1" and state["case_step"] == 3 and state["nav_page"] == "케이스"
    pages_events.handle(event("open_case", {"case_id": "C1", "step": 9}, "e2"), ctx, state)
    assert state["case_step"] == 2  # 알 수 없는 단계는 2단계로


def test_registrar_can_assign_and_reassign_but_not_reopen(store):
    ctx = {"uid": "reg1", "role": "registrar", "case_ids": ["C1", "C2"]}
    state = {}
    pages_events.handle(event("act", {"action": "assign", "ids": ["C1"], "target": "rev1"}, "a1"), ctx, state)
    assert store.cases["C1"]["status"] == "assigned" and store.cases["C1"]["assignee"] == "rev1"
    pages_events.handle(event("act", {"action": "reassign", "ids": ["C1"], "target": "rev2"}, "a2"), ctx, state)
    assert store.cases["C1"]["assignee"] == "rev2" and state["pages_msg"][0] == "success"
    store.apply("C2", "admin1", lambda case: Change("completed", "rev1"))
    pages_events.handle(event("act", {"action": "reopen", "ids": ["C2"], "reason": "다시"}, "a3"), ctx, state)
    assert store.cases["C2"]["status"] == "completed" and state["pages_msg"][0] == "error"


def test_reviewer_cannot_assign_from_the_board(store):
    ctx = {"uid": "rev1", "role": "reviewer", "case_ids": ["C1"]}
    state = {}
    pages_events.handle(event("act", {"action": "assign", "ids": ["C1"], "target": "rev1"}, "b1"), ctx, state)
    assert store.cases == {} and state["pages_msg"][0] == "error"


def test_assign_board_hides_reopen_for_registrar():
    assert assign_view.actions_for(users.ADMIN)["done"]["event"] == "reopen"
    reg = assign_view.actions_for(users.REGISTRAR)
    assert reg["done"] is None and reg["todo"]["event"] == "assign" and reg["doing"]["event"] == "reassign"
