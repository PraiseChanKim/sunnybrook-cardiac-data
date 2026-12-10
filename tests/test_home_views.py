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


def test_assign_page_dims_other_reviewers_and_reassigns(env):
    put(env["store"], CASES[0], "assigned", "rev1")
    put(env["store"], CASES[1], "in_review", "rev2")
    at = open_as(env, "admin1")
    assert at.radio(key="nav_page").value == "배정"
    at.radio(key="assign_tab").set_value("doing").run()
    at.button(key="rv_rev1").click().run()
    styles = " ".join(m.value for m in at.markdown)
    assert f".st-key-asg_row_{CASES[1]} {{ opacity: .3; }}" in styles  # 다른 사람 케이스는 흐리게
    # rev2의 케이스를 rev1에게 넘긴다
    at.checkbox(key=f"asg_pick_{CASES[1]}").check().run()
    at.button(key="asg_act_btn").click().run()
    assert not at.exception, at.exception
    assert env["store"].cases[CASES[1]]["assignee"] == "rev1"
    assert env["store"].cases[CASES[1]]["status"] == "assigned"


def test_assign_needs_reviewer_and_case(env):
    at = open_as(env, "admin1")
    assert at.button(key="asg_act_btn").disabled  # 아무것도 안 골랐다
    at.checkbox(key=f"asg_pick_{CASES[0]}").check().run()
    assert at.button(key="asg_act_btn").disabled  # 검토 담당자를 안 골랐다
    at.button(key="rv_rev2").click().run()
    assert not at.button(key="asg_act_btn").disabled


def test_reviewer_my_work_shows_revision_reason(env):
    put(env["store"], CASES[2], "revision", "rev1", history=[{
        "action": "request_revision", "from_status": "in_review", "to_status": "revision",
        "by": "rev1", "role": "reviewer", "assignee": "rev1", "reason": "기저부가 흐림",
        "at": "2026-12-10T06:00:00+00:00"}])
    at = open_as(env, "rev1")
    assert at.radio(key="nav_page").value == "내 업무"
    at.radio(key="mine_tab").set_value("revision").run()
    assert any("기저부가 흐림" in m.value for m in at.markdown)


def test_registrar_resubmits_from_intake(env):
    put(env["store"], CASES[3], "revision", "rev1")
    at = open_as(env, "reg1")
    assert at.radio(key="nav_page").value == "접수"
    assert at.radio(key="intake_tab").value == "revision"
    at.checkbox(key=f"intake_pick_{CASES[3]}").check().run()
    at.button(key="intake_act_btn").click().run()
    assert env["store"].cases[CASES[3]]["status"] == "in_review"
    # 새 케이스 등록 칸은 눌러야 펼쳐진다
    assert "new_case_id" not in [t.key for t in at.text_input]
    at.button(key="intake_reg_btn").click().run()
    assert "new_case_id" in [t.key for t in at.text_input]


def test_admin_cannot_resubmit_in_intake(env):
    put(env["store"], CASES[3], "revision", "rev1")
    at = open_as(env, "admin1")
    at.radio(key="nav_page").set_value("접수").run()
    assert at.checkbox(key=f"intake_pick_{CASES[3]}").disabled  # 재제출은 등록 담당자만


def test_guest_explore_lists_completed_only_and_opens_case(env, monkeypatch):
    put(env["store"], CASES[4], "completed", "rev1")
    env["store"].set_public(CASES[4], "rev1", "reviewer", True)  # 공개한 완료 케이스만
    put(env["store"], CASES[5], "in_review", "rev1")
    put(env["store"], CASES[6], "completed", "rev1")  # 완료했지만 비공개
    monkeypatch.setattr(auth_view, "require_login", lambda: (auth_view.GUEST_USER, "guest"))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90).run()
    assert not at.exception, at.exception
    assert at.radio(key="nav_page").value == "둘러보기"
    keys = [b.key for b in at.button]
    assert f"gal_open_{CASES[4]}" in keys and f"gal_open_{CASES[5]}" not in keys
    assert f"gal_open_{CASES[6]}" not in keys
    at.button(key=f"gal_open_{CASES[4]}").click().run()
    assert at.radio(key="nav_page").value == "케이스"
    # 카드를 누르면 1단계를 건너뛰고 그 케이스의 2단계(영상 분석)부터
    assert at.session_state["case_pick"] == CASES[4] and at.session_state["case_step"] == 2
