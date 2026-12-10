"""대시보드·배정 보드·케이스 관리 화면 테스트 (Firebase 없이 AppTest로 app.py 전체 실행)."""

from dataclasses import dataclass
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

import src.review.review_page as review_page  # noqa: E402
import src.ui.auth_view as auth_view  # noqa: E402
from src.backend import cases, storage  # noqa: E402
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
    state = {"uid": "admin1"}
    monkeypatch.setattr(auth_view, "require_login",
                        lambda: (FakeUser(state["uid"], f"{state['uid']}@test"), ROLES[state["uid"]]))

    def fake_check_role(uid, *allowed):
        if ROLES.get(uid) not in allowed:
            raise review_page.AccessDenied("이 작업을 할 권한이 없습니다.")

    memory = MemoryReviewStore()
    monkeypatch.setattr(review_page, "check_role", fake_check_role)
    monkeypatch.setattr(review_page, "list_reviewers", lambda: ["rev1", "rev2"])
    monkeypatch.setattr(review_page, "get_store", lambda: memory)
    state["store"] = memory
    return state


def open_page(env, uid, page):
    env["uid"] = uid
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90).run()
    at.radio(key="nav_page").set_value(page).run()
    assert not at.exception, at.exception
    return at


def test_admin_assigns_from_board(env):
    at = open_page(env, "admin1", "대시보드")
    first = sorted(p.name for p in DATA[0].iterdir() if p.is_dir())[0]
    at.selectbox(key=f"assign_to_{first}").set_value("rev2").run()
    at.button(key=f"assign_{first}").click().run()
    assert not at.exception, at.exception
    assert env["store"].cases[first] == {"case_id": first, "status": "assigned", "assignee": "rev2"}
    assert any("배정했습니다" in s.value for s in at.success)


def test_non_admin_cannot_assign_even_if_callback_runs(env, monkeypatch):
    # 화면에 버튼이 없어도, 서버 역할 재확인이 배정을 막는지 확인한다.
    from src.ui import dashboard_view

    env["uid"] = "rev1"
    monkeypatch.setattr(dashboard_view.st, "session_state", {"assign_to_X": "rev1"})
    dashboard_view._on_assign("X", "rev1")
    assert "X" not in env["store"].cases
    assert dashboard_view.st.session_state["dash_msg"][0] == "error"


def test_reviewer_dashboard_lists_my_cases_and_opens_workspace(env):
    at = open_page(env, "admin1", "대시보드")
    first = sorted(p.name for p in DATA[0].iterdir() if p.is_dir())[0]
    at.selectbox(key=f"assign_to_{first}").set_value("rev1").run()
    at.button(key=f"assign_{first}").click().run()

    at = open_page(env, "rev1", "대시보드")
    assert not at.exception, at.exception
    at.button(key=f"dash_todo_{first}").click().run()
    assert at.radio(key="nav_page").value == "MRI 뷰어"
    case_list = at.radio(key="work_case")
    assert case_list.options[case_list.index] == first


def test_case_admin_validates_files_before_creating_case(env, monkeypatch):
    calls = []
    monkeypatch.setattr(cases, "register_case", lambda *a, **k: calls.append("register"))

    def reject(files):
        raise storage.StorageError("DICOM 파일이 아닙니다.")

    monkeypatch.setattr(storage, "check_dicom_files", reject)
    monkeypatch.setattr(cases, "search_cases", lambda *a, **k: [])  # 실제 Firestore를 읽지 않게
    at = open_page(env, "reg1", "케이스 관리")
    assert any(b.label == "접수하고 영상 저장" for b in at.button)
    from src.ui import case_admin_view

    class Upload:
        name = "bad.dcm"

        def getvalue(self):
            return b"not dicom"

    monkeypatch.setattr(case_admin_view.st, "session_state",
                        {"new_case_id": "SC-NEW-01", "new_case_files": [Upload()]})
    case_admin_view._register("reg1", ROOT / "data")
    assert calls == []  # 파일이 잘못되면 케이스 문서를 만들지 않는다
    assert case_admin_view.st.session_state["case_admin_msg"][0] == "error"
