"""모든 페이지가 같이 쓰는 화면 틀: 상단 바(로고 · 메뉴 · 계정)와 공통 스타일.

시안: personal/han/design/main-redesign.html
- 사이드바를 쓰지 않고 위쪽 한 줄에 메뉴를 둔다. 가로 공간을 작업 영역에 모두 쓰기 위해서다.
- 색은 퍼스널 컬러(하트 #ff5a5f)와 그 명도·채도만 바꾼 값, 흰색·검정·회색만 쓴다.
"""

from __future__ import annotations

import html

import streamlit as st

from src.backend.auth import AuthUser
from src.backend import access
from src.ui.auth_view import ROLE_LABELS, _sign_out, pages_for, render_account
from src.ui.help_content import DATA_SOURCE
from src.ui.help_view import render_help

NAV_KEY = "nav_page"
CASE_PAGE = "케이스"  # 모든 역할이 같이 쓰는 케이스 작업 공간. 첫 화면은 역할별 메뉴 첫 칸

HEART_SVG = (
    '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#ff5a5f" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M19.5 12.572 12 20l-7.5-7.428A5 5 0 1 1 12 6.006a5 5 0 1 1 7.5 6.572"/>'
    '<path d="M5 12h3l2-3 3 6 2-3h4"/></svg>'
)

# 상단 바와 메뉴 모양. Streamlit 위젯의 data-testid와 st-key-<key> 클래스를 쓴다.
_SHELL_CSS = """
<style>
@import url("https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css");
/* 서체: Pretendard (2026-12-10 결정). 아이콘 글꼴은 건드리지 않는다 */
html, body, [data-testid="stAppViewContainer"], p, li, label, input, textarea, button, td, th, h1, h2, h3, h4,
[data-testid="stMarkdownContainer"], [data-testid="stCaptionContainer"], [data-testid="stWidgetLabel"] {
  font-family: "Pretendard Variable", Pretendard, -apple-system, "Apple SD Gothic Neo", sans-serif !important; }
[data-testid="stIconMaterial"], .material-symbols-rounded { font-family: "Material Symbols Rounded" !important; }

/* 본문은 최대 1320px로 가운데, 좌우 여백 40px. 상단 바도 같은 폭이라 로고와 본문 왼쪽 끝이 맞는다 */
[data-testid="stMainBlockContainer"] { padding-top: 0; padding-left: 40px; padding-right: 40px;
  max-width: 1320px; margin: 0 auto; }
/* Streamlit 기본 머리줄(빈 띠)을 숨겨 위쪽 빈 공간을 없앤다. 상단 바가 그 자리를 쓴다 */
[data-testid="stHeader"] { display: none; }
[data-testid="stAppViewContainer"] > section, [data-testid="stMain"] { padding-top: 0 !important; }

/* 스타일만 담은 빈 칸은 높이가 0이어도 칸 사이 간격(16px)을 만든다: 숨긴다 */
.stElementContainer:has(style:only-child) { display: none; }

/* 상단 바 */
.st-key-top_bar { border-bottom: 1px solid rgba(74, 71, 66, 0.75); margin-bottom: 0; min-height: 57px;
  background: rgb(33, 32, 29); box-shadow: 0 0 0 100vmax rgb(33, 32, 29); clip-path: inset(0 -100vmax); }
.top-brand { display: flex; align-items: center; gap: 8px; height: 42px; white-space: nowrap; }
.top-brand b { font-size: 16px; font-weight: 700; }

/* 메뉴: 라디오 버튼을 탭처럼 보이게 (동그라미 숨김). 고른 메뉴 밑줄이 가운데서 펼쳐진다 */
.st-key-nav_page [role="radiogroup"] { gap: 2px; flex-wrap: nowrap; }
.st-key-nav_page [role="radiogroup"] label { position: relative; padding: 9px 14px 9px; margin: 0; cursor: pointer; }
.st-key-nav_page [role="radiogroup"] label > div > div:first-child:not([data-testid]) { display: none; }  /* 동그라미 */
.st-key-nav_page [role="radiogroup"] label p { font-size: 15px; font-weight: 600; opacity: 0.6; transition: opacity 200ms ease; }
.st-key-nav_page [role="radiogroup"] label:hover p { opacity: 1; }
.st-key-nav_page [role="radiogroup"] label:has(input:checked) p { opacity: 1; }
.st-key-nav_page [role="radiogroup"] label::after { content: ""; position: absolute; left: 14px; right: 14px; bottom: -3px;
  height: 2px; border-radius: 2px; background: #ff5a5f; transform: scaleX(0); transition: transform 280ms cubic-bezier(.2,.8,.2,1); }
.st-key-nav_page [role="radiogroup"] label:has(input:checked)::after { transform: scaleX(1); }
/* 메뉴 앞 작은 네모 점 (케이스 탭 줄과 같은 모양) */
.st-key-nav_page [role="radiogroup"] label p { display: flex; align-items: center; gap: 7px; }
.st-key-nav_page [role="radiogroup"] label p::before { content: ""; width: 8px; height: 8px; border-radius: 2px; flex: none; background: var(--tc, #888); }
.st-key-nav_page [role="radiogroup"] label:nth-child(1) { --tc: rgba(255,255,255,.3); }
.st-key-nav_page [role="radiogroup"] label:nth-child(2) { --tc: #d0393e; }
.st-key-nav_page [role="radiogroup"] label:nth-child(3) { --tc: hsl(358 58% 40%); }
.st-key-nav_page [role="radiogroup"] label:nth-child(4) { --tc: #ff999c; }
/* Guest: 메뉴 없이 로고 가운데 */
.st-key-nav_hidden { display: none; }
.top-brand.center { justify-content: center; }
.st-key-guest_exit button { border-color: rgba(74,71,66,.75); }
.st-key-guest_exit.armed button, .st-key-guest_exit_armed button { border-color: #d0393e; color: #ff999c; }

/* 도움말·계정: 오른쪽 끝에 한 덩어리, 같은 높이·글자 크기 */
.st-key-top_tools { justify-content: flex-end; }
.st-key-top_tools button { min-height: 34px; padding: 0 12px; }
.st-key-top_tools button p { white-space: nowrap; font-size: 14px; }
.st-key-help_menu button { border-color: transparent; }

/* 글 입력 칸: 회색 바탕 상자 대신 밑줄만 (시안의 입력 칸 모양) */
[data-testid="stTextInputRootElement"], [data-testid="stTextAreaRootElement"],
[data-testid="stTextInput"] [data-baseweb="input"], [data-testid="stTextArea"] [data-baseweb="textarea"] {
  background: transparent !important; border: 0 !important; border-bottom: 1px solid rgba(74,71,66,.75) !important;
  border-radius: 0 !important; box-shadow: none !important; }
[data-testid="stTextInputRootElement"]:focus-within, [data-testid="stTextAreaRootElement"]:focus-within {
  border-bottom-color: #ff5a5f !important; }
[data-testid="stTextInput"] input, [data-testid="stTextArea"] textarea { background: transparent !important; }

/* 페이지 제목 */
.page-title { font-size: 26px; font-weight: 700; margin: 6px 0 2px; }
.page-sub { opacity: 0.6; font-size: 14px; margin-bottom: 12px; }
.page-notice { opacity: 0.45; font-size: 12px; margin-top: 32px; }

/* 메뉴를 바꿀 때 새 화면이 살짝 올라오며 나타난다 (화면마다 key가 달라 새로 그려질 때만) */
[class*="st-key-page_"] { animation: page-enter 320ms cubic-bezier(.2,.8,.2,1) both; }
@keyframes page-enter { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: none; } }
@media (prefers-reduced-motion: reduce) { * { animation: none !important; transition: none !important; } }
</style>
"""


GUEST_EXIT_KEY = "guest_exit_armed"


def _guest_exit() -> None:
    """Guest 버튼: 한 번 누르면 '로그아웃 →'으로 바뀌고, 한 번 더 누르면 나간다."""
    if st.session_state.get(GUEST_EXIT_KEY):
        st.session_state.pop(GUEST_EXIT_KEY, None)
        _sign_out()
    else:
        st.session_state[GUEST_EXIT_KEY] = True


def render_top_bar(user: AuthUser, role: str) -> str:
    """로고 · 역할별 메뉴 · 계정 메뉴를 그리고, 선택한 페이지 이름을 돌려준다.

    Guest는 메뉴 없이 로고를 가운데에 둔다 (둘러보기에서 카드를 눌러 케이스로 들어간다).
    """
    st.markdown(_SHELL_CSS, unsafe_allow_html=True)
    pages = pages_for(role)
    guest = role == access.GUEST
    with st.container(key="top_bar"):
        brand, nav, tools = st.columns([3.5, 5, 3.5] if guest else [2.2, 6.3, 3.5], vertical_alignment="center")
        (nav if guest else brand).markdown(
            f'<div class="top-brand{" center" if guest else ""}">{HEART_SVG}<b>Sunnybrook PACS</b></div>',
            unsafe_allow_html=True,
        )
        # Guest도 페이지 이동은 같은 라디오로 한다 (보이지 않게 둠)
        with (st.container(key="nav_hidden") if guest else nav):
            page = st.radio(
                "메뉴",
                pages,
                index=0,  # 역할별 첫 화면
                horizontal=True,
                key=NAV_KEY,
                label_visibility="collapsed",
            )
        with tools.container(key="top_tools", horizontal=True, horizontal_alignment="right",
                             vertical_alignment="center", gap="small"):
            with st.container(key="help_menu", width="content"):
                with st.popover("도움말", icon=":material/help:"):
                    render_help(role)
            if guest:
                armed = st.session_state.get(GUEST_EXIT_KEY, False)
                with st.container(key="guest_exit_armed" if armed else "guest_exit", width="content"):
                    st.button("로그아웃 →" if armed else "Guest", key="guest_exit_button",
                              icon=None if armed else ":material/account_circle:", on_click=_guest_exit)
            else:
                with st.container(key="account_menu", width="content"):
                    with st.popover(ROLE_LABELS[role], icon=":material/account_circle:"):
                        render_account(user, role, where=st)
    return page


def page_title(title: str, sub: str = "") -> None:
    """페이지 제목 한 줄과 (있으면) 한 줄 설명."""
    st.markdown(f'<div class="page-title">{title}</div>', unsafe_allow_html=True)
    if sub:
        st.markdown(f'<div class="page-sub">{sub}</div>', unsafe_allow_html=True)


NOTICE_TEXT = "교육 및 연구용 시스템입니다. 실제 의료 진단용이 아닙니다. AI 결과는 참고용입니다."


def page_notice() -> None:
    """화면 맨 아래 교육용 안내와 영상 출처."""
    st.markdown(
        f'<div class="page-notice">{NOTICE_TEXT}<br>영상 출처: {html.escape(DATA_SOURCE)}</div>',
        unsafe_allow_html=True,
    )


# 상태 배지 색. 하트색(#ff5a5f)의 명도·채도만 바꾼 값과 회색만 쓴다.
# tone 이름은 case_info.STATUS_TONES와 같다 (received muted, assigned pale,
# in_review brand, revision deep, completed done).
BADGE_STYLES = {
    "muted": "background: rgba(255,255,255,0.08); color: rgba(255,255,255,0.65);",
    "pale": "border: 1px solid hsl(358 100% 90% / 0.6); color: hsl(358 100% 90%);",
    "brand": "background: #d0393e; color: #fff;",
    "deep": "background: hsl(358 58% 40%); color: #fff;",
    "done": "border: 1px solid #ff999c; color: #ff999c;",
}


def badge_html(text: str, tone: str = "muted") -> str:
    """작은 둥근 배지 HTML. 모르는 tone은 muted로 그린다."""
    style = BADGE_STYLES.get(tone, BADGE_STYLES["muted"])
    return (
        '<span style="display:inline-block; padding: 1px 9px; border-radius: 999px; '
        f'font-size: 12px; font-weight: 600; line-height: 18px; {style}">{html.escape(str(text))}</span>'
    )


def page_key(page: str) -> str:
    """화면마다 다른 container key. 메뉴를 바꾸면 새로 그려져 나타나는 효과가 보인다."""
    return "page_" + "".join(ch if ch.isalnum() else "_" for ch in page.encode("unicode_escape").decode())
