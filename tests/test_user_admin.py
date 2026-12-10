"""사용자 관리(역할 지정) 테스트 — 저장소 맨 위 폴더에서: python -m pytest tests/test_user_admin.py -v

Firebase 없이 확인하려고 계정 목록, 역할 확인, 역할 저장을 바꿔 끼운다.
역할 저장 규칙(관리자 확인·트랜잭션·자기 변경 금지)은 tests/test_users.py가 확인한다.
"""

from dataclasses import dataclass
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

import src.review.review_page as review_page  # noqa: E402
import src.ui.auth_view as auth_view  # noqa: E402
from src.backend.review_store import MemoryReviewStore  # noqa: E402
from src.backend import user_directory, users  # noqa: E402
from tests.component_helpers import MOUNTS, install, send  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


# ── 계정 목록 (Authentication 계정 + users 역할) ─────────────
class FakeSnapshot:
    def __init__(self, uid, data):
        self.id, self._data = uid, data

    def to_dict(self):
        return dict(self._data)


class FakeDB:
    def __init__(self, docs):
        self.docs = docs

    def collection(self, name):
        assert name == users.USERS_COLLECTION
        return self

    def stream(self):
        return [FakeSnapshot(uid, d) for uid, d in self.docs.items()]


def test_list_accounts_merges_auth_and_roles():
    db = FakeDB({"u1": {"role": "admin"}, "u2": {"role": "owner"}, "ghost": {"role": "reviewer"}})
    accounts = user_directory.list_accounts(
        db=db, auth_accounts=lambda: [("u2", "b@test"), ("u1", "a@test"), ("u3", "")])
    assert accounts == [
        {"uid": "u1", "email": "a@test", "role": "admin"},
        {"uid": "u2", "email": "b@test", "role": None},  # 잘못된 역할 값은 없는 것으로
        {"uid": "u3", "email": "", "role": None},         # 역할 미등록 계정도 보여 줌
    ]  # Authentication에 없는 users 문서(ghost)는 목록에 넣지 않음


# ── 화면 ─────────────────────────────────────────────────
@dataclass
class FakeUser:
    uid: str
    email: str = ""
    id_token: str = ""
    refresh_token: str = ""


ACCOUNTS = [
    {"uid": "me", "email": "yusin@test", "role": "admin"},
    {"uid": "yc", "email": "yechan@test", "role": None},
    {"uid": "hw", "email": "hanwool@test", "role": "registrar"},
]


@pytest.fixture
def env(monkeypatch):
    install(monkeypatch)  # 사용자 화면 컴포넌트는 AppTest가 그리지 못하므로 값을 기록하고 이벤트는 직접 넣는다
    state = {"uid": "me", "role": "admin", "server_role": "admin", "saved": []}
    monkeypatch.setattr(auth_view, "require_login",
                        lambda: (FakeUser(state["uid"], "x@test"), state["role"]))

    def fake_require_role(uid, *allowed, db=None):
        if state["server_role"] not in allowed:
            raise users.PermissionDenied("이 작업을 할 권한이 없습니다.")
        return state["server_role"]

    def fake_set_role(actor, target, role, **kw):
        if actor == target:
            raise users.UserError("자신의 역할은 바꿀 수 없습니다.")
        state["saved"].append((actor, target, role))

    monkeypatch.setattr(users, "require_role", fake_require_role)
    monkeypatch.setattr(users, "set_role", fake_set_role)
    monkeypatch.setattr(user_directory, "list_accounts", lambda **kw: [dict(a) for a in ACCOUNTS])
    # 첫 화면(MRI 뷰어)의 검토 패널이 실제 Firestore를 읽지 않도록 메모리 저장소를 쓴다.
    memory = MemoryReviewStore()
    monkeypatch.setattr(review_page, "get_store", lambda: memory)
    monkeypatch.setattr(review_page, "list_reviewers", lambda: ["rev1", "rev2"])
    return state


def open_page(env):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    at.radio(key="nav_page").set_value("사용자").run()
    assert not at.exception, at.exception
    return at


def rows():
    return {r["id"]: r for r in MOUNTS["ui_users"]["data"]["rows"]["all"]}


def test_admin_assigns_reviewer_role(env):
    at = open_page(env)
    assert rows()["me"]["pick"] is False  # 나는 바꿀 수 없다
    assert [t["count"] for t in MOUNTS["ui_users"]["data"]["tabs"]] == [3, 1, 0, 1, 1]
    send(at, "ui_users", "act", {"action": "set_role", "ids": ["yc"], "role": "reviewer"})
    assert env["saved"] == [("me", "yc", "reviewer")]
    assert "검토 담당자" in at.session_state["pages_msg"][1]


def test_cannot_change_own_role(env):
    at = open_page(env)
    send(at, "ui_users", "act", {"action": "set_role", "ids": ["me"], "role": "reviewer"})
    assert env["saved"] == [] and at.session_state["pages_msg"][0] == "error"


def test_granting_admin_needs_confirmation(env):
    at = open_page(env)
    send(at, "ui_users", "act", {"action": "set_role", "ids": ["hw"], "role": "admin"})
    assert env["saved"] == [] and at.session_state["pages_msg"][0] == "error"
    assert MOUNTS["ui_users"]["data"]["actions"]["all"]["confirmRole"] == "admin"  # 화면은 한 번 더 누르게 한다
    send(at, "ui_users", "act", {"action": "set_role", "ids": ["hw"], "role": "admin", "confirm": True})
    assert env["saved"] == [("me", "hw", "admin")]


def test_role_must_be_a_known_role(env):
    at = open_page(env)
    send(at, "ui_users", "act", {"action": "set_role", "ids": ["yc"], "role": "owner"})
    assert env["saved"] == []


def test_page_blocked_when_server_role_is_not_admin(env):
    """메뉴가 보여도 서버 역할이 관리자가 아니면 화면을 열지 않는다."""
    env["server_role"] = "reviewer"  # 서버에서 역할이 바뀐 상황 (화면 역할 캐시는 아직 관리자)
    at = open_page(env)
    assert any("관리 담당자만" in e.value for e in at.error)
    assert "ui_users" not in MOUNTS  # 목록은 그리지도 않는다
