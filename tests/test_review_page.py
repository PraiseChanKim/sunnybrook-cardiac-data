"""검토 화면 통합 테스트 — 저장소 맨 위 폴더에서: python -m pytest tests/test_review_page.py -v

Firebase 없이 확인하려고 로그인(require_login)과 역할 재확인(check_role)을 바꿔 끼운다.
실제 app.py 전체를 Streamlit AppTest로 실행한다. data/ 폴더에 Sunnybrook 데이터가 없으면 건너뛴다.
"""

from dataclasses import dataclass
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

import src.review.review_page as review_page  # noqa: E402
import src.ui.auth_view as auth_view  # noqa: E402
from src.backend.review_store import MemoryReviewStore  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = list((ROOT / "data").glob("*/*/TrainingDataDICOM"))
pytestmark = pytest.mark.skipif(not DATA, reason="data/에 Sunnybrook DICOM이 없음")

ROLES = {"admin1": "admin", "rev1": "reviewer", "rev2": "reviewer", "reg1": "registrar"}


@dataclass
class FakeUser:
    uid: str
    email: str = ""
    id_token: str = ""
    refresh_token: str = ""


@pytest.fixture
def env(monkeypatch):
    state = {"uid": "admin1", "server_roles": dict(ROLES)}

    def fake_login():
        return FakeUser(state["uid"], f"{state['uid']}@test"), ROLES[state["uid"]]

    def fake_check_role(uid, *allowed):
        if state["server_roles"].get(uid) not in allowed:
            raise review_page.AccessDenied("이 작업을 할 권한이 없습니다.")

    monkeypatch.setattr(auth_view, "require_login", fake_login)
    monkeypatch.setattr(review_page, "check_role", fake_check_role)
    monkeypatch.setattr(review_page, "list_reviewers", lambda: ["rev1", "rev2"])
    memory = MemoryReviewStore()  # 테스트마다 새 저장소 (실제 Firestore를 쓰지 않음)
    monkeypatch.setattr(review_page, "get_store", lambda: memory)
    return state


def run_as(env, uid, page="케이스", at=None):
    env["uid"] = uid
    at = at or AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
    at.run()
    if at.radio(key="nav_page").value != page:
        at.radio(key="nav_page").set_value(page).run()
    assert not at.exception, at.exception
    return at


def store():
    return review_page.get_store()


def first_case():
    return next(iter(store().cases))


def test_admin_assigns_and_reviewer_writes_in_viewer(env):
    at = run_as(env, "admin1")
    at.selectbox(key="review_assign_to").set_value("rev1").run()
    at.button(key="panel_act_assign").click().run()
    cid = first_case()
    assert store().cases[cid] == {"case_id": cid, "status": "assigned", "assignee": "rev1"}

    # 다른 세션(검토자)에서도 같은 기록이 보여야 함
    at = run_as(env, "rev1")
    [s for s in at.selectbox if s.label == "영상처리 선택"][0].set_value("CLAHE").run()
    at.text_area(key="review_new_memo").set_value("윤곽 정합 양호").run()
    at.button(key="panel_save").click().run()
    assert not at.exception
    assert store().cases[cid]["status"] == "in_review"  # 첫 메모로 자동 검토 시작
    memo = store().memos[0]
    assert memo["by"] == "rev1" and memo["processing"]["algorithm"] == "clahe"


def test_admin_reassigns_case_to_another_reviewer(env):
    at = run_as(env, "admin1")
    at.selectbox(key="review_assign_to").set_value("rev1").run()
    at.button(key="panel_act_assign").click().run()
    cid = first_case()

    # 배정하면 목록 순서가 바뀌므로 방금 배정한 케이스를 다시 고른다.
    radio = at.radio(key="work_case")
    radio.set_value(radio.options.index(cid)).run()

    # 배정된 케이스에는 '담당자 변경'이 보이고, 지금 담당자(rev1)는 고를 수 없다.
    box = at.selectbox(key="review_assign_to")
    assert "rev1" not in box.options
    box.set_value("rev2").run()
    at.button(key="panel_act_reassign").click().run()
    assert not at.exception, at.exception
    assert store().cases[cid]["assignee"] == "rev2"
    assert store().cases[cid]["status"] == "assigned"
    assert store().history[-1]["action"] == "reassign"


def test_other_reviewer_cannot_see_unfinished_case(env):
    # 다른 검토자에게 배정되어 아직 끝나지 않은 케이스는 보이지 않는다 (docs/access-policy.md)
    at = run_as(env, "admin1")
    at.selectbox(key="review_assign_to").set_value("rev1").run()
    at.button(key="panel_act_assign").click().run()
    at = run_as(env, "rev2")
    assert "panel_save" not in [b.key for b in at.button]
    assert any("볼 수 있는 케이스가 없습니다" in i.value for i in at.info)


def test_other_reviewer_reads_completed_case_without_writing(env):
    at = run_as(env, "admin1")
    at.selectbox(key="review_assign_to").set_value("rev1").run()
    at.button(key="panel_act_assign").click().run()
    cid = first_case()
    at = run_as(env, "rev1")
    at.text_area(key="review_new_memo").set_value("검토 끝").run()
    at.button(key="panel_save_done").click().run()
    assert store().cases[cid]["status"] == "completed"

    at = run_as(env, "rev2")
    case_list = at.radio(key="work_case")
    assert case_list.options == [cid]  # 완료된 케이스만 보인다
    assert "panel_save" not in [b.key for b in at.button]
    assert any("담당 검토자는" in i.value for i in at.info)


def test_server_role_recheck_blocks_stale_role(env):
    """화면은 검토자로 보이지만 서버 역할이 바뀌었으면 저장하지 않는다."""
    at = run_as(env, "admin1")
    at.selectbox(key="review_assign_to").set_value("rev1").run()
    at.button(key="panel_act_assign").click().run()
    at = run_as(env, "rev1")
    env["server_roles"]["rev1"] = "registrar"  # 서버에서 역할이 바뀐 상황
    at.text_area(key="review_new_memo").set_value("저장되면 안 됨").run()
    at.button(key="panel_save").click().run()
    assert store().memos == []
    assert any("권한" in e.value for e in at.error)


def test_assign_page_then_review_memo_edit_and_report_in_workspace(env):
    # 관리 담당자 첫 화면 '배정': 검토자를 고르고 케이스를 골라 배정하기
    at = run_as(env, "admin1", page="배정")
    cid = sorted(p.name for p in DATA[0].iterdir() if p.is_dir())[0]
    at.button(key="rv_rev1").click().run()
    at.checkbox(key=f"asg_pick_{cid}").check().run()
    at.button(key="asg_act_btn").click().run()
    assert not at.exception, at.exception
    assert store().cases[cid] == {"case_id": cid, "status": "assigned", "assignee": "rev1"}

    # 검토 담당자: 첫 화면 '내 업무'에서 케이스를 열고 메모를 남긴다
    at = run_as(env, "rev1", page="내 업무")
    at.button(key=f"mine_open_{cid}").click().run()
    assert at.radio(key="nav_page").value == "케이스"
    case_list = at.radio(key="work_case")
    assert case_list.options[case_list.index] == cid
    at.text_area(key="review_new_memo").set_value("확인 중").run()
    at.button(key="panel_save").click().run()
    memo = store().memos[-1]

    # 리포트 탭에서 내 메모를 고친다 (예전 '검토 관리' 메뉴 기능)
    at.text_area(key=f"review_edit_{memo['memo_id']}").set_value("윤곽 정합 양호").run()
    at.button(key=f"review_save_{memo['memo_id']}").click().run()
    assert store().memos[-1]["text"] == "윤곽 정합 양호"
    assert [m.label for m in at.metric][-2:] == ["메모", "검토 소요"]
    assert any(d.proto.label == "리포트 내려받기 (.md)" for d in at.get("download_button"))

    at.text_area(key="review_new_memo").set_value("검토 끝").run()
    at.button(key="panel_save_done").click().run()
    assert store().cases[cid]["status"] == "completed"


def test_revision_and_registrar_resubmit_in_viewer(env):
    at = run_as(env, "admin1")
    at.selectbox(key="review_assign_to").set_value("rev1").run()
    at.button(key="panel_act_assign").click().run()
    cid = first_case()

    at = run_as(env, "rev1")
    at.text_area(key="review_new_memo").set_value("영상 흐림").run()
    at.button(key="panel_save").click().run()
    at.text_input(key="review_reason").set_value("재촬영 필요").run()
    at.button(key="panel_act_request_revision").click().run()
    assert store().cases[cid]["status"] == "revision"

    # 등록 담당자는 검토 관리 메뉴가 없어도 MRI 뷰어 패널에서 재제출
    at = run_as(env, "reg1")
    # 등록 담당자에게 보완 요청 사유와 보완 영상 추가 칸이 보인다.
    assert any("재촬영 필요" in w.value for w in at.warning)
    assert "영상 추가" in [b.label for b in at.button]
    at.button(key="panel_act_resubmit").click().run()
    assert store().cases[cid]["status"] == "in_review"
    assert [h["action"] for h in store().history] == [
        "assign", "start", "request_revision", "resubmit"]


def test_viewer_shows_case_header_tools_and_lv_function(env):
    at = run_as(env, "admin1")
    cid = at.radio(key="work_case").options[0]
    text = " ".join(m.value for m in at.markdown)
    assert f'<span class="case-id">{cid}</span>' in text  # 케이스 머리글
    assert "영상 출처" in text  # 하단 안내
    labels = [m.label for m in at.metric]
    assert "박출률 (EF)" in labels  # 좌심실 기능 탭
    assert any(d.proto.label == "PNG 저장" for d in at.get("download_button"))
    assert not at.error, [e.value for e in at.error]
    assert any(e.label == "DICOM 정보" for e in at.expander)

    # 밝기·대비를 바꿔도 화면이 깨지지 않는다.
    at.slider(key="view_width").set_value(120.0).run()
    assert not at.exception
    at.radio(key="view_mode").set_value("분석").run()
    assert not at.exception
