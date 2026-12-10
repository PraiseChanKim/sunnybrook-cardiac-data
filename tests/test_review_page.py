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
from src.ui.components import image_events, image_ui  # noqa: E402  [han 수정 2026-12-10] 영상 탭 컴포넌트
from tests.component_helpers import MOUNTS, install, send  # noqa: E402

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
    install(monkeypatch)
    monkeypatch.setattr(image_ui, "mount", lambda kind, data, *, key, ctx: MOUNTS.__setitem__(
        key, {"kind": kind, "data": data, "ctx": ctx}))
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


def open_step(at, cid, step):
    """케이스 화면에서 이 케이스를 그 단계로 연다 (1 고르기 → 2 영상 분석 → 3 검토하기)."""
    at.session_state["case_pick"] = cid
    at.session_state["case_step"] = step
    at.run()
    assert not at.exception, at.exception
    return at


def send_image(at, event_type, payload=None):
    """영상 탭 컴포넌트(ui_image_stage)가 이벤트를 보낸 것처럼 처리하고 다시 그린다."""
    import uuid

    image_events.handle({"id": uuid.uuid4().hex, "type": event_type, "payload": payload or {}},
                        MOUNTS["ui_image_stage"]["ctx"], at.session_state)
    at.run()


def store():
    return review_page.get_store()


def all_cases():
    return sorted(p.name for p in DATA[0].iterdir() if p.is_dir())


def first_case():
    return next(iter(store().cases))


def assign(env, cid, to="rev1"):
    """관리 담당자: 3단계 '기록'의 관리 칸에서 배정한다."""
    at = open_step(run_as(env, "admin1"), cid, 3)
    assert MOUNTS["ui_rv_side"]["data"]["admin"]["mode"] == "assign"  # 배정 전에는 '배정하기'
    assert send(at, "ui_rv_side", "admin", {"action": "assign", "to": to})  # 오른쪽 관리 칸
    assert not at.exception, at.exception
    return at


def write_memo(at, text):
    """검토 담당자: 2단계 아래 메모 칸에 쓰고 저장하기."""
    assert send(at, "ui_strip", "memo_save", {"text": text})
    assert not at.exception, at.exception


def test_case_page_starts_with_pick_table(env):
    at = run_as(env, "admin1")
    assert all_cases()[0] in [r["id"] for r in MOUNTS["ui_pick"]["data"]["rows"]]  # 1단계: 케이스 고르기 표
    assert send(at, "ui_pick", "open_case", {"case_id": all_cases()[0]})  # 줄을 누르면 열린다
    assert at.session_state["case_step"] == 2 and not at.exception
    assert not send(at, "ui_pick", "open_case", {"case_id": "없는 케이스"})  # 목록에 없는 케이스는 무시


def test_admin_assigns_and_reviewer_writes_in_viewer(env):
    cid = all_cases()[0]
    assign(env, cid)
    assert store().cases[cid] == {"case_id": cid, "status": "assigned", "assignee": "rev1"}

    # 다른 세션(검토자)에서도 같은 기록이 보여야 함
    at = open_step(run_as(env, "rev1"), cid, 2)
    send_image(at, "algo", {"algo": "CLAHE"})  # 영상 탭 오른쪽 칸에서 영상처리를 고른다
    write_memo(at, "윤곽 정합 양호")
    assert store().cases[cid]["status"] == "in_review"  # 첫 메모로 자동 검토 시작
    memo = store().memos[0]
    assert memo["by"] == "rev1" and memo["processing"]["algorithm"] == "clahe"
    assert memo["processing"]["frame"]  # 메모 → 그 시점으로 이동할 수 있게 프레임이 남는다


def test_original_memo_also_keeps_frame(env):
    cid = all_cases()[0]
    assign(env, cid)
    at = open_step(run_as(env, "rev1"), cid, 2)
    write_memo(at, "원본으로 확인")
    p = store().memos[0]["processing"]
    assert p["algorithm"] == "original" and p["frame"]


def test_admin_reassigns_case_to_another_reviewer(env):
    cid = all_cases()[0]
    at = assign(env, cid)
    # 배정된 케이스에는 '담당자 변경'이 보이고, 지금 담당자(rev1)는 고를 수 없다.
    admin = MOUNTS["ui_rv_side"]["data"]["admin"]
    assert admin["mode"] == "change" and "rev1" not in [u for u, _ in admin["options"]]
    send(at, "ui_rv_side", "admin", {"action": "reassign", "to": "rev2"})
    assert not at.exception, at.exception
    assert store().cases[cid]["assignee"] == "rev2"
    assert store().cases[cid]["status"] == "assigned"
    assert store().history[-1]["action"] == "reassign"


def test_other_reviewer_cannot_see_unfinished_case(env):
    # 다른 검토자에게 배정되어 아직 끝나지 않은 케이스는 보이지 않는다 (docs/access-policy.md)
    assign(env, all_cases()[0])
    MOUNTS.clear()
    at = run_as(env, "rev2")
    assert "ui_pick" not in MOUNTS and "ui_strip" not in MOUNTS
    assert any("볼 수 있는 케이스가 없습니다" in i.value for i in at.info)



def test_reviewer_completes_in_review_step_and_others_read_only(env):
    cid = all_cases()[0]
    assign(env, cid)
    at = open_step(run_as(env, "rev1"), cid, 2)
    write_memo(at, "검토 끝")
    at = open_step(at, cid, 3)
    assert MOUNTS["ui_pager"]["data"]["decide"]["canComplete"]
    send(at, "ui_pager", "decide", {"action": "complete"})  # 아래 이동 줄의 판정 버튼
    assert store().cases[cid]["status"] == "completed"

    at = run_as(env, "rev2")
    assert [r["id"] for r in MOUNTS["ui_pick"]["data"]["rows"]] == [cid]
    at = open_step(at, cid, 2)
    assert not MOUNTS["ui_strip"]["data"]["writable"]  # 완료된 다른 사람 케이스는 읽기만
    assert not send(at, "ui_strip", "memo_save", {"text": "안 됨"}) or len(store().memos) == 1


def test_server_role_recheck_blocks_stale_role(env):
    """화면은 검토자로 보이지만 서버 역할이 바뀌었으면 저장하지 않는다."""
    cid = all_cases()[0]
    assign(env, cid)
    at = open_step(run_as(env, "rev1"), cid, 2)
    env["server_roles"]["rev1"] = "registrar"  # 서버에서 역할이 바뀐 상황
    send(at, "ui_strip", "memo_save", {"text": "저장되면 안 됨"})
    assert store().memos == []
    assert "권한" in MOUNTS["ui_toast"]["data"]["text"]  # 결과는 시안처럼 화면 아래 가운데 작은 알림으로 보인다


def test_assign_page_then_review_memo_edit_and_report_in_workspace(env):
    # 관리 담당자 첫 화면 '배정': 검토자를 고르고 케이스를 골라 배정하기
    at = run_as(env, "admin1", page="배정")
    cid = all_cases()[0]
    send(at, "ui_assign", "act", {"action": "assign", "ids": [cid], "target": "rev1"})
    assert not at.exception, at.exception
    assert store().cases[cid] == {"case_id": cid, "status": "assigned", "assignee": "rev1"}

    # 검토 담당자: 첫 화면 '내 업무'에서 케이스를 열면 1단계를 건너뛰고 2단계부터
    at = run_as(env, "rev1", page="내 업무")
    send(at, "ui_mine", "open_case", {"case_id": cid, "step": 2})
    assert at.radio(key="nav_page").value == "케이스"
    assert at.session_state["case_step"] == 2 and at.session_state["case_pick"] == cid
    write_memo(at, "확인 중")
    memo = store().memos[-1]

    # 3단계 검토하기: 내 메모를 고친다
    at = open_step(at, cid, 3)
    items = next(b for b in MOUNTS["ui_rv_center"]["data"]["blocks"] if b["t"] == "memos")["items"]
    assert items[0]["own"] and items[0]["by"]  # 내 메모만 수정, 삭제 가능
    send(at, "ui_rv_center", "memo_edit", {"memo_id": memo["memo_id"], "text": "윤곽 정합 확인"})
    assert store().memos[-1]["text"] == "윤곽 정합 확인"
    send(at, "ui_rv_center", "memo_delete", {"memo_id": memo["memo_id"]})
    assert store().memos == []
    report = MOUNTS["ui_rv_side"]["data"]["report"]  # 오른쪽 리포트 (내려받기는 화면이 이 글로 만든다)
    assert [n[1] for n in report["nums"]] == ["메모", "EF", "검토 소요"] and report["md"]


def test_revision_and_registrar_resubmit_in_viewer(env):
    cid = all_cases()[0]
    assign(env, cid)

    at = open_step(run_as(env, "rev1"), cid, 2)
    write_memo(at, "영상 흐림")
    at = open_step(at, cid, 3)
    send(at, "ui_pager", "decide", {"action": "revision_toggle"})
    assert MOUNTS["ui_rv_center"]["data"]["blocks"][-1] == {"t": "reason", "open": True}
    send(at, "ui_rv_center", "revision_send", {"reason": "재촬영 필요"})
    assert store().cases[cid]["status"] == "revision"

    # 등록 담당자: 3단계 '보완'에서 사유를 보고 재제출
    at = open_step(run_as(env, "reg1"), cid, 3)
    notice = next(b for b in MOUNTS["ui_rv_center"]["data"]["blocks"] if b.get("cls") == "rev")
    assert "재촬영 필요" in str(notice)
    after = next(b for b in MOUNTS["ui_rv_center_b"]["data"]["blocks"] if b["t"] == "acts")  # 점선 올리기 칸 아래의 버튼 줄
    assert [x["id"] for x in after["buttons"]] == ["topup", "resubmit"]
    assert at.get("file_uploader")
    send(at, "ui_rv_center", "resubmit")
    assert store().cases[cid]["status"] == "in_review"
    assert [h["action"] for h in store().history] == [
        "assign", "start", "request_revision", "resubmit"]


def test_viewer_shows_case_header_tools_and_lv_function(env):
    cid = all_cases()[0]
    at = open_step(run_as(env, "admin1"), cid, 2)
    text = " ".join(m.value for m in at.markdown)
    assert MOUNTS["ui_head"]["data"]["caseId"] == cid  # 가운데 큰 케이스 머리글
    assert "영상 출처" in text  # 하단 안내
    lv = MOUNTS["ui_image_lv"]["data"]  # 좌심실 기능 탭 (정상 범위 표시 없음)
    assert lv["ef"].endswith("%") and "정상" not in text and "정상" not in str(lv)
    stage = MOUNTS["ui_image_stage"]["data"]
    assert stage["fileName"].endswith(".png") and stage["dcm"]  # PNG 저장 이름과 DICOM 정보
    assert not at.error, [e.value for e in at.error]

    # 밝기·대비를 바꿔도 화면이 깨지지 않는다.
    send_image(at, "window", {"level": 127.5, "width": 120})
    assert not at.exception and at.session_state["view_width"] == 120.0
    assert MOUNTS["ui_image_stage"]["data"]["view"]["width"] == 120.0
    send_image(at, "toggle", {"key": "cmp", "value": False})
    assert not at.exception
