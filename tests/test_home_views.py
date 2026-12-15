"""역할별 첫 화면(배정 · 내 업무 · 케이스 접수 · 둘러보기) 테스트.

Firebase 없이 AppTest로 app.py 전체를 실행한다. data/에 Sunnybrook 데이터가 없으면 건너뛴다.
"""

from dataclasses import dataclass
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

import src.review.review_page as review_page  # noqa: E402
import src.ui.auth_view as auth_view  # noqa: E402
from src.backend.review_store import Change, MemoryReviewStore  # noqa: E402
from tests.component_helpers import MOUNTS, install, send  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = list((ROOT / "data").glob("*/*/TrainingDataDICOM"))
pytestmark = pytest.mark.skipif(not DATA, reason="data/에 Sunnybrook DICOM이 없음")
CASES = sorted(p.name for p in DATA[0].iterdir() if p.is_dir()) if DATA else []

ROLES = {"admin1": "admin", "rev1": "reviewer", "rev2": "reviewer", "reg1": "registrar"}


@dataclass
class FakeUser:
    uid: str
    email: str = ""
    id_token: str = ""
    refresh_token: str = ""


@pytest.fixture
def env(monkeypatch):
    state = {"uid": "admin1"}

    def fake_check_role(uid, *allowed):
        if ROLES.get(uid) not in allowed:
            raise review_page.AccessDenied("이 작업을 할 권한이 없습니다.")

    install(monkeypatch)  # 페이지 컴포넌트는 AppTest가 그리지 못하므로 보내는 값을 기록하고 이벤트는 직접 넣는다
    memory = MemoryReviewStore()
    monkeypatch.setattr(auth_view, "require_login",
                        lambda: (FakeUser(state["uid"], f"{state['uid']}@test"), ROLES[state["uid"]]))
    monkeypatch.setattr(review_page, "check_role", fake_check_role)
    monkeypatch.setattr(review_page, "list_reviewers", lambda: ["rev1", "rev2"])
    monkeypatch.setattr(review_page, "get_store", lambda: memory)
    state["store"] = memory
    return state


def open_as(env, uid):
    env["uid"] = uid
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90).run()
    assert not at.exception, at.exception
    return at


def put(store, cid, status, assignee, **extra):
    store.apply(cid, "admin1", lambda case: Change(status, assignee, history=extra.get("history", [])))


def rows(key, tab):
    return {r["id"]: r for r in MOUNTS[key]["data"]["rows"][tab]}


def test_assign_page_lists_workload_and_reassigns(env):
    put(env["store"], CASES[0], "assigned", "rev1")
    put(env["store"], CASES[1], "in_review", "rev2")
    at = open_as(env, "admin1")
    assert at.radio(key="nav_page").value == "배정"
    data = MOUNTS["ui_assign"]["data"]
    assert [t["key"] for t in data["tabs"]] == ["todo", "doing", "revision", "done"]
    # 검토자 막대: (검토 중, 재검토 요청, 검토 완료). 검토자를 고르면 다른 사람 줄을 흐리게 하는 것은 화면이 하므로 담당자 값만 확인
    assert {r["uid"]: r["counts"] for r in data["team"]} == {"rev1": [1, 0, 0], "rev2": [1, 0, 0]}
    assert rows("ui_assign", "doing")[CASES[1]]["who"] == "rev2"
    # rev2의 케이스를 rev1에게 넘긴다
    send(at, "ui_assign", "act", {"action": "reassign", "ids": [CASES[1]], "target": "rev1"})
    assert not at.exception, at.exception
    assert env["store"].cases[CASES[1]]["assignee"] == "rev1"
    assert env["store"].cases[CASES[1]]["status"] == "assigned"
    assert rows("ui_assign", "doing")[CASES[1]]["who"] == "rev1"


def test_assign_needs_reviewer_and_case(env):
    at = open_as(env, "admin1")
    todo = MOUNTS["ui_assign"]["data"]["actions"]["todo"]
    assert todo["needTarget"] and todo["verb"] == "배정하기"  # 담당자를 안 고르면 화면에서 버튼이 꺼진다
    # 화면을 거치지 않은 요청도 서버가 막는다: 담당자 없음, 고른 케이스 없음
    send(at, "ui_assign", "act", {"action": "assign", "ids": [CASES[0]], "target": ""})
    assert env["store"].cases == {} and at.session_state["pages_msg"][0] == "error"
    send(at, "ui_assign", "act", {"action": "assign", "ids": [], "target": "rev2"})
    assert env["store"].cases == {} and at.session_state["pages_msg"][0] == "error"
    send(at, "ui_assign", "act", {"action": "assign", "ids": [CASES[0]], "target": "rev2"})
    assert env["store"].cases[CASES[0]]["assignee"] == "rev2"


def test_registrar_assigns_from_the_assign_page(env):
    at = open_as(env, "reg1")
    at.radio(key="nav_page").set_value("배정").run()
    assert MOUNTS["ui_assign"]["data"]["actions"]["done"] is None  # 다시 열기는 관리 담당자만
    send(at, "ui_assign", "act", {"action": "assign", "ids": [CASES[0]], "target": "rev1"})
    assert env["store"].cases[CASES[0]]["assignee"] == "rev1"
    assert at.session_state["pages_msg"][0] == "success"


def test_reviewer_cannot_assign(env):
    at = open_as(env, "rev1")
    send(at, "ui_mine", "act", {"action": "assign", "ids": [CASES[0]], "target": "rev1"})
    assert env["store"].cases == {}  # 서버가 검토 담당자의 배정을 막는다


def test_reviewer_my_work_shows_revision_reason(env):
    put(env["store"], CASES[2], "revision", "rev1", history=[{
        "action": "request_revision", "from_status": "in_review", "to_status": "revision",
        "by": "rev1", "role": "reviewer", "assignee": "rev1", "reason": "기저부가 흐림",
        "at": "2026-12-10T06:00:00+00:00"}])
    at = open_as(env, "rev1")
    assert at.radio(key="nav_page").value == "내 업무"
    assert rows("ui_mine", "revision")[CASES[2]]["detail"] == {"label": "내가 남긴 사유", "text": "기저부가 흐림"}
    assert [t["key"] for t in MOUNTS["ui_mine"]["data"]["tabs"]] == ["doing", "revision", "done", "shared"]
    # 줄을 누르면 그 케이스의 2단계로
    send(at, "ui_mine", "open_case", {"case_id": CASES[2], "step": 2})
    assert at.radio(key="nav_page").value == "케이스"
    assert at.session_state["case_pick"] == CASES[2] and at.session_state["case_step"] == 2


def test_registrar_resubmits_from_intake(env):
    put(env["store"], CASES[3], "revision", "rev1")
    at = open_as(env, "reg1")
    assert at.radio(key="nav_page").value == "접수"
    data = MOUNTS["ui_intake"]["data"]
    assert data["tabs"][0]["key"] == "revision" and data["actions"]["revision"]["verb"] == "재제출하기"
    send(at, "ui_intake", "act", {"action": "resubmit", "ids": [CASES[3]]})
    assert env["store"].cases[CASES[3]]["status"] == "in_review"
    # 새 케이스 등록 칸은 눌러야 펼쳐진다
    assert "new_case_id" not in [t.key for t in at.text_input]
    send(at, "ui_intake_hero", "reg_toggle")
    assert "new_case_id" in [t.key for t in at.text_input]


def test_admin_cannot_resubmit_in_intake(env):
    put(env["store"], CASES[3], "revision", "rev1")
    at = open_as(env, "admin1")
    at.radio(key="nav_page").set_value("접수").run()
    assert MOUNTS["ui_intake"]["data"]["actions"]["revision"] is None  # 재제출은 등록 담당자만
    send(at, "ui_intake", "act", {"action": "resubmit", "ids": [CASES[3]]})  # 화면을 거치지 않아도 서버가 막는다
    assert env["store"].cases[CASES[3]]["status"] == "revision"


def test_same_event_id_is_handled_once(env):
    at = open_as(env, "admin1")
    first = send(at, "ui_assign", "act", {"action": "assign", "ids": [CASES[0]], "target": "rev1"}, event_id="same")
    again = send(at, "ui_assign", "act", {"action": "assign", "ids": [CASES[1]], "target": "rev1"}, event_id="same")
    assert first and not again
    assert CASES[1] not in env["store"].cases


def test_guest_explore_lists_completed_only_and_opens_case(env, monkeypatch):
    put(env["store"], CASES[4], "completed", "rev1")
    env["store"].set_public(CASES[4], "rev1", "reviewer", True)  # 공개한 완료 케이스만
    put(env["store"], CASES[5], "in_review", "rev1")
    put(env["store"], CASES[6], "completed", "rev1")  # 완료했지만 비공개
    monkeypatch.setattr(auth_view, "require_login", lambda: (auth_view.GUEST_USER, "guest"))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90).run()
    assert not at.exception, at.exception
    assert at.radio(key="nav_page").value == "둘러보기"
    cards = [c["id"] for c in MOUNTS["ui_explore"]["data"]["cards"]]
    assert cards == [CASES[4]]  # 진행 중, 비공개 케이스는 보이지 않는다
    send(at, "ui_explore", "open_case", {"case_id": CASES[4], "step": 2})
    assert at.radio(key="nav_page").value == "케이스"
    # 카드를 누르면 1단계를 건너뛰고 그 케이스의 2단계(영상 분석)부터
    assert at.session_state["case_pick"] == CASES[4] and at.session_state["case_step"] == 2
    # 보이지 않는 케이스는 이벤트로도 열 수 없다
    at.session_state["case_pick"] = None
    send(at, "ui_explore", "open_case", {"case_id": CASES[6], "step": 2})
    assert at.session_state["case_pick"] != CASES[6]
