from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src.backend import auth, users
from src.backend.auth import AuthError, AuthUser
from src.ui import auth_view

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"
USER = AuthUser(uid="uid-1", email="a@test.com", id_token="i", refresh_token="r")
PROTECTED = "보호된 화면"


def protected_page():
    import streamlit as st

    from src.ui.auth_view import pages_for, render_account, require_login

    user, role = require_login()
    st.sidebar.radio("메뉴", pages_for(role))
    render_account(user, role)
    st.header("보호된 화면")


@pytest.fixture
def stored_role(monkeypatch):
    """DB 대신 사용할 역할. 값을 바꾸면 다음 조회부터 반영된다."""
    state = {"role": users.REVIEWER, "reads": 0}

    def get_role(uid, db=None):
        state["reads"] += 1
        return state["role"]

    monkeypatch.setattr(users, "get_role", get_role)
    return state


def new_page(logged_in=False):
    page = AppTest.from_function(protected_page, default_timeout=30)
    if logged_in:
        page.session_state[auth.SESSION_KEY] = USER
    return page


def headers(page):
    return [item.value for item in page.header]


def submit_login(page, email, password):
    page.text_input[0].input(email)
    page.text_input[1].input(password)
    page.button[0].click().run()


def test_visitor_sees_only_login_form(stored_role):
    page = new_page().run()
    assert not page.exception
    assert len(page.text_input) == 2
    assert PROTECTED not in headers(page)
    assert len(page.radio) == 0
    assert stored_role["reads"] == 0


@pytest.mark.parametrize(
    "role,menu",
    [
        (users.REGISTRAR, ["대시보드", "MRI 뷰어", "케이스 관리"]),
        (users.REVIEWER, ["대시보드", "MRI 뷰어", "검토 관리"]),
        (
            users.ADMIN,
            ["대시보드", "MRI 뷰어", "케이스 관리", "검토 관리", "사용자 관리"],
        ),
    ],
)
def test_menu_depends_on_role(stored_role, role, menu):
    stored_role["role"] = role
    page = new_page(logged_in=True).run()
    assert not page.exception
    assert PROTECTED in headers(page)
    assert list(page.radio[0].options) == menu


def test_user_without_role_is_blocked(stored_role):
    stored_role["role"] = None
    page = new_page(logged_in=True).run()
    assert "역할" in page.warning[0].value
    assert PROTECTED not in headers(page)


def test_role_lookup_failure_blocks_access(monkeypatch):
    def fail(uid, db=None):
        raise RuntimeError("db down")

    monkeypatch.setattr(users, "get_role", fail)
    page = new_page(logged_in=True).run()
    assert not page.exception
    assert "권한 정보" in page.error[0].value
    assert PROTECTED not in headers(page)


def test_wrong_password_shows_message(monkeypatch, stored_role):
    def reject(email, password, **kwargs):
        raise AuthError("이메일 또는 비밀번호가 올바르지 않습니다.")

    monkeypatch.setattr(auth, "sign_in", reject)
    page = new_page().run()
    submit_login(page, "a@test.com", "bad")
    assert "올바르지 않습니다" in page.error[0].value
    assert PROTECTED not in headers(page)
    # 이메일은 남고 비밀번호만 지워진다
    assert page.text_input[0].value == "a@test.com"
    assert page.text_input[1].value == ""
    # 다시 화면을 그려도 오류 문구가 사라지지 않는다 (입력칸 위치 고정)
    page.run()
    assert "올바르지 않습니다" in page.error[0].value


def test_successful_login_clears_error_and_password(monkeypatch, stored_role):
    answers = iter([AuthError("이메일 또는 비밀번호가 올바르지 않습니다."), USER])

    def sign_in(email, password, **kwargs):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(auth, "sign_in", sign_in)
    page = new_page().run()
    submit_login(page, "a@test.com", "bad")
    submit_login(page, "a@test.com", "pw")
    assert PROTECTED in headers(page)
    assert auth_view.LOGIN_ERROR_KEY not in page.session_state
    assert page.session_state["login_password"] == ""


def test_successful_login_opens_page(monkeypatch, stored_role):
    monkeypatch.setattr(auth, "sign_in", lambda email, password, **kwargs: USER)
    page = new_page().run()
    submit_login(page, "a@test.com", "pw")
    assert not page.exception
    assert PROTECTED in headers(page)


def test_logout_clears_session(stored_role):
    page = new_page(logged_in=True)
    page.session_state["previous_choice"] = "case-1"
    page.run()
    page.button(key="logout_button").click().run()
    assert PROTECTED not in headers(page)
    assert len(page.text_input) == 2
    assert auth.SESSION_KEY not in page.session_state
    assert "previous_choice" not in page.session_state
    assert auth_view.ROLE_CACHE_KEY not in page.session_state


def test_role_is_cached_then_read_again(monkeypatch, stored_role):
    clock = {"now": 1000.0}
    monkeypatch.setattr(auth_view.time, "monotonic", lambda: clock["now"])
    page = new_page(logged_in=True).run()
    page.run()
    assert stored_role["reads"] == 1

    stored_role["role"] = None
    clock["now"] += auth_view.ROLE_CACHE_SECONDS + 1
    page.run()
    assert stored_role["reads"] == 2
    assert PROTECTED not in headers(page)


def test_main_app_requires_login():
    page = AppTest.from_file(str(APP_PATH), default_timeout=60).run()
    assert not page.exception
    assert len(page.text_input) == 2
    assert len(page.radio) == 0
    assert headers(page) == []


@pytest.mark.parametrize("role", sorted(users.ROLES))
def test_main_app_opens_viewer_for_each_role(stored_role, role):
    stored_role["role"] = role
    page = AppTest.from_file(str(APP_PATH), default_timeout=60)
    page.session_state[auth.SESSION_KEY] = USER
    page.run()
    assert not page.exception
    nav = page.radio(key="nav_page")  # 상단 메뉴
    assert nav.value == "MRI 뷰어"
    assert list(nav.options) == auth_view.pages_for(role)
    assert len(page.sidebar.radio) == 0  # 사이드바 메뉴는 없다


def test_password_reset_button_sends_mail(monkeypatch, stored_role):
    sent = []
    monkeypatch.setattr(auth, "send_password_reset", lambda email, **kw: sent.append(email))
    page = new_page(logged_in=True).run()
    page.button(key="password_reset_button").click().run()
    assert sent == [USER.email]
    assert any("재설정 메일을 보냈습니다" in m.value for m in page.success)


def test_password_reset_error_is_shown(monkeypatch, stored_role):
    def fail(email, **kw):
        raise AuthError("요청이 너무 많습니다.")

    monkeypatch.setattr(auth, "send_password_reset", fail)
    page = new_page(logged_in=True).run()
    page.button(key="password_reset_button").click().run()
    assert any("요청이 너무 많습니다" in m.value for m in page.error)
