"""로그인 화면과 역할별 메뉴.

메뉴를 숨기는 것은 화면 편의일 뿐입니다. 데이터를 읽거나 바꾸는 함수에서는
users.require_role()로 권한을 다시 검사해야 합니다.
"""

from __future__ import annotations

import logging
import time

import streamlit as st

from src.backend import auth, users
from src.backend.auth import AuthError, AuthUser
from src.backend.firebase_client import FirebaseConfigError

ROLE_CACHE_KEY = "auth_role"
ROLE_CACHE_SECONDS = 60

ROLE_LABELS = {
    users.REGISTRAR: "등록 담당자",
    users.REVIEWER: "검토 담당자",
    users.ADMIN: "관리 담당자",
}

PAGES_BY_ROLE = {
    users.REGISTRAR: ("대시보드", "MRI 뷰어", "케이스 관리"),
    users.REVIEWER: ("대시보드", "MRI 뷰어", "검토 관리"),
    users.ADMIN: ("대시보드", "MRI 뷰어", "케이스 관리", "검토 관리", "사용자 관리"),
}

logger = logging.getLogger(__name__)


def pages_for(role: str) -> list[str]:
    return list(PAGES_BY_ROLE[role])


def _sign_out() -> None:
    auth.logout()
    # 이전 사용자의 선택값과 권한이 다음 사용자에게 남지 않게 모두 지운다.
    st.session_state.clear()


def _login_form() -> None:
    st.title("Sunnybrook Cardiac PACS")
    st.caption("교육 및 연구용 시스템입니다. 실제 의료 진단용이 아닙니다.")

    with st.form("login_form"):
        email = st.text_input("이메일")
        password = st.text_input("비밀번호", type="password")
        submitted = st.form_submit_button("로그인")

    if submitted:
        try:
            auth.login(email, password)
        except (AuthError, FirebaseConfigError) as error:
            st.error(str(error))
        else:
            st.rerun()


def _current_role(uid: str) -> str | None:
    """역할을 읽는다. 화면을 조작할 때마다 DB를 읽지 않도록 잠시 보관한다."""
    cached = st.session_state.get(ROLE_CACHE_KEY)
    if cached:
        cached_uid, role, read_at = cached
        if cached_uid == uid and time.monotonic() - read_at < ROLE_CACHE_SECONDS:
            return role

    role = users.get_role(uid)
    if role is None:
        st.session_state.pop(ROLE_CACHE_KEY, None)
    else:
        st.session_state[ROLE_CACHE_KEY] = (uid, role, time.monotonic())
    return role


def require_login() -> tuple[AuthUser, str]:
    """로그인했고 역할이 있는 사용자만 통과시킨다. 아니면 화면 실행을 멈춘다."""
    user = auth.current_user()
    if user is None:
        _login_form()
        st.stop()

    try:
        role = _current_role(user.uid)
    except Exception:
        # 권한을 확인하지 못하면 접근을 허용하지 않는다.
        logger.exception("역할 조회 실패")
        st.error("권한 정보를 불러올 수 없습니다. 잠시 후 다시 시도하세요.")
        st.button("로그아웃", on_click=_sign_out)
        st.stop()

    if role is None:
        st.warning("등록된 역할이 없습니다. 관리자에게 문의하세요.")
        st.button("로그아웃", on_click=_sign_out)
        st.stop()

    return user, role


def render_account(user: AuthUser, role: str) -> None:
    """사이드바에 로그인한 사용자와 로그아웃 버튼을 표시한다."""
    st.sidebar.text(user.email)
    st.sidebar.caption(ROLE_LABELS[role])
    st.sidebar.button("로그아웃", on_click=_sign_out)
