"""로그인 화면과 역할별 메뉴.

메뉴를 숨기는 것은 화면 편의일 뿐입니다. 데이터를 읽거나 바꾸는 함수에서는
users.require_role()로 권한을 다시 검사해야 합니다.
"""

from __future__ import annotations

import logging
import time

import streamlit as st

from src.backend import access, auth, users
from src.backend.auth import AuthError, AuthUser
from src.backend.firebase_client import FirebaseConfigError

ROLE_CACHE_KEY = "auth_role"
ROLE_CACHE_SECONDS = 60

ROLE_LABELS = {
    users.REGISTRAR: "등록 담당자",
    users.REVIEWER: "검토 담당자",
    users.ADMIN: "관리 담당자",
    access.GUEST: "Guest",
}

PAGES_BY_ROLE = {
    # 첫 칸은 역할별 첫 화면, "케이스"는 모두가 같이 쓰는 케이스 작업 공간 (시안 ia-redesign.html)
    users.REGISTRAR: ("접수", "배정", "케이스"),
    users.REVIEWER: ("내 업무", "케이스"),
    users.ADMIN: ("배정", "케이스", "접수", "사용자"),
    # 로그인 없이 둘러보기: 검토가 끝난 케이스만 읽는다 (docs/access-policy.md)
    access.GUEST: ("둘러보기", "케이스"),
}

GUEST_KEY = "guest_mode"
# Guest는 Firebase 계정이 없다. uid가 없으므로 Firestore에 쓰는 기능은 화면에서 막는다.
GUEST_USER = AuthUser(uid=None, email="Guest", id_token="", refresh_token="")


def _enter_as_guest() -> None:
    st.session_state.pop(LOGIN_ERROR_KEY, None)
    st.session_state[GUEST_KEY] = True

logger = logging.getLogger(__name__)


def pages_for(role: str) -> list[str]:
    return list(PAGES_BY_ROLE[role])


def _sign_out() -> None:
    auth.logout()
    # 이전 사용자의 선택값과 권한이 다음 사용자에게 남지 않게 모두 지운다.
    st.session_state.clear()


LOGIN_ERROR_KEY = "login_error"

# 하트 아이콘 (심전도 선이 들어간 하트). 색은 퍼스널 컬러 #ff5a5f
_HEART_SVG = (
    '<svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="#ff5a5f" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M19.5 12.572 12 20l-7.5-7.428A5 5 0 1 1 12 6.006a5 5 0 1 1 7.5 6.572"/>'
    '<path d="M5 12h3l2-3 3 6 2-3h4"/></svg>'
)

# 로그인 화면에만 넣는 스타일 (personal/han/design/login-mockup.html 기준)
# - 가운데 380px 폭, 위에서 18% 지점부터 시작해 오류가 생겨도 위쪽 위치가 변하지 않는다.
# - 오류는 버튼 아래에 붉은 테두리 띠로만 보인다 (배경색 없음).
_LOGIN_CSS = """
<style>
@import url("https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css");
/* 서체 Pretendard, 입력 칸은 밑줄만, 칸 이름은 작은 회색 글씨 (역할별 화면과 같은 규칙, 시안 ia-redesign.html) */
html, body, [data-testid="stAppViewContainer"], p, li, label, input, textarea, button, h1, h2, h3,
[data-testid="stMarkdownContainer"], [data-testid="stCaptionContainer"], [data-testid="stWidgetLabel"] {
  font-family: "Pretendard Variable", Pretendard, -apple-system, "Apple SD Gothic Neo", sans-serif !important; }
[data-testid="stIconMaterial"], .material-symbols-rounded { font-family: "Material Symbols Rounded" !important; }
[data-testid="stHeader"] { display: none; }
[data-testid="stTextInputRootElement"] { background: transparent !important; border: 0 !important;
  border-bottom: 1px solid rgba(74, 71, 66, 0.75) !important; border-radius: 0 !important; box-shadow: none !important; }
[data-testid="stTextInputRootElement"]:focus-within { border-bottom-color: #ff5a5f !important; }
[data-testid="stTextInput"] input { background: transparent !important; }
[data-testid="stMain"] label[data-testid="stWidgetLabel"] p { font-size: 12px !important; font-weight: 400 !important;
  color: rgba(237, 235, 232, 0.42); }
[data-testid="stMainBlockContainer"] { max-width: 412px; padding: 18vh 16px 48px; }
.login-brand { display: flex; align-items: center; justify-content: center; gap: 10px;
  animation: login-rise 420ms cubic-bezier(0.2, 0.8, 0.2, 1) both; }
.login-brand h1 { margin: 0; padding: 0; font-size: 22px; font-weight: 700; white-space: nowrap; }
.login-tagline { text-align: center; opacity: 0.6; font-size: 15px; margin: 4px 0 28px;
  animation: login-rise 420ms 60ms cubic-bezier(0.2, 0.8, 0.2, 1) both; }
[data-testid="stCaptionContainer"] { text-align: center; text-wrap: balance; word-break: keep-all; }
.login-or { text-align: center; opacity: 0.45; font-size: 13px; margin: 14px 0 6px; }
.login-heading { text-align: center; font-size: 18px; font-weight: 600; margin: 20px 0 4px; }
[data-testid="InputInstructions"] { display: none; }  /* "Press Enter to submit form" 안내 숨김 */
[data-testid="stForm"] { border: none; padding: 0;
  animation: login-rise 420ms 120ms cubic-bezier(0.2, 0.8, 0.2, 1) both; }
[data-testid="stFormSubmitButton"] button { height: 44px; font-weight: 600; }
[data-testid="stAlertContainer"] { background: transparent; border: 1px solid hsl(358 100% 68% / 0.6);
  animation: login-drop 200ms ease-out; }
[data-testid="stAlertContainer"] p, [data-testid="stAlertContainer"] svg { color: hsl(358 100% 80%); }
@keyframes login-rise { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: none; } }
@keyframes login-drop { from { opacity: 0; transform: translateY(-6px); } to { opacity: 1; transform: none; } }
@media (prefers-reduced-motion: reduce) { * { animation: none !important; } }
</style>
"""


def _on_login() -> None:
    """로그인 버튼을 누르면 화면을 다시 그리기 전에 실행된다."""
    email = st.session_state.get("login_email", "")
    password = st.session_state.get("login_password", "")
    try:
        auth.login(email, password)
    except (AuthError, FirebaseConfigError) as error:
        # 오류는 다시 성공할 때까지 남겨 두어 입력칸 위치가 흔들리지 않게 한다.
        st.session_state[LOGIN_ERROR_KEY] = str(error)
        st.session_state["login_password"] = ""  # 이메일은 남기고 비밀번호만 지운다
    else:
        st.session_state.pop(LOGIN_ERROR_KEY, None)
        st.session_state["login_password"] = ""  # 로그인 뒤 세션에 비밀번호를 남기지 않는다


def _login_form() -> None:
    st.markdown(_LOGIN_CSS, unsafe_allow_html=True)
    st.markdown(
        f'<div class="login-brand">{_HEART_SVG}<h1>Sunnybrook Cardiac PACS</h1></div>'
        '<p class="login-tagline">심장 MRI 영상 관리 시스템</p>',
        unsafe_allow_html=True,
    )

    with st.form("login_form", border=False):
        st.markdown('<p class="login-heading">담당자 로그인</p>', unsafe_allow_html=True)
        st.text_input("이메일", key="login_email", placeholder="name@example.com")
        st.text_input("비밀번호", type="password", key="login_password")
        st.form_submit_button("로그인", type="primary", on_click=_on_login, width="stretch")

    error = st.session_state.get(LOGIN_ERROR_KEY)
    if error:
        st.error(error, icon=":material/error:")

    st.markdown('<p class="login-or">또는</p>', unsafe_allow_html=True)
    st.button("Guest로 둘러보기", on_click=_enter_as_guest, width="stretch",
              icon=":material/visibility:", key="guest_button")
    st.caption("검토가 끝난 케이스와 검토 기록을 읽고, 연습 메모를 써 볼 수 있습니다.")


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
    if st.session_state.get(GUEST_KEY):
        return GUEST_USER, access.GUEST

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


def render_account(user: AuthUser, role: str, where=None) -> None:
    """로그인한 사용자와 로그아웃 버튼을 표시한다.

    where: 그릴 곳. 기본은 사이드바이고, 상단 바의 계정 메뉴에서는 st(현재 위치)를 넘긴다.
    """
    where = st.sidebar if where is None else where
    where.text(user.email)
    where.caption(ROLE_LABELS[role])
    if role != access.GUEST:
        where.button("비밀번호 재설정 메일 받기", on_click=_send_reset, args=(user.email,),
                     key="password_reset_button", icon=":material/lock_reset:")
        message = st.session_state.pop(RESET_MSG_KEY, None)
        if message:
            (where.success if message[0] == "success" else where.error)(message[1])
    label = "나가기" if role == access.GUEST else "로그아웃"
    where.button(label, on_click=_sign_out, key="logout_button")


RESET_MSG_KEY = "password_reset_msg"


def _send_reset(email: str) -> None:
    try:
        auth.send_password_reset(email)
    except AuthError as error:
        st.session_state[RESET_MSG_KEY] = ("error", str(error))
    else:
        st.session_state[RESET_MSG_KEY] = ("success", f"{email}로 재설정 메일을 보냈습니다.")
