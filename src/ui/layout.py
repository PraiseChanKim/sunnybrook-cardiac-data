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
from src.ui.auth_view import ROLE_LABELS, pages_for, render_account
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

/* 로고와 메뉴 탭은 컴포넌트(case_ui.js, kind topbar)가 그린다. 메뉴 선택값을 담는 라디오는 보이지 않게 둔다 */
.st-key-nav_hidden { display: none; }
.st-key-top_bar { position: relative; gap: 0; }
.st-key-top_bar > div > .stElementContainer:has(iframe), .st-key-top_bar .stElementContainer:has([data-testid="stCustomComponentV2"]) { margin: 0; }

/* 상단 바는 한 줄 (로고 · 메뉴 | 도움말 · 계정). 좁아져도 겹치지 않고 서로 자리를 나눠 쓴다 */
.st-key-top_bar { display: flex; flex-direction: row; flex-wrap: nowrap; align-items: center; }
.st-key-top_bar > div:has(.st-key-nav_hidden) { display: none; }
.st-key-top_bar > .stElementContainer { flex: 1 1 0; min-width: 0; }
.st-key-top_bar > div:has(.st-key-top_tools) { flex: 0 0 auto; width: auto; min-width: 0; }

/* 도움말, 계정: 오른쪽 끝에 한 덩어리 (시안 .tool: 높이 34, 안쪽 여백 12, 글자 14, 아이콘 18) */
.st-key-top_tools { position: static; justify-content: flex-end; width: auto !important; z-index: 3; gap: 6px !important; flex-wrap: nowrap; }
.st-key-top_tools [data-testid="stPopover"] > div { display: flex; }  /* 줄 높이 때문에 버튼 위에 생기는 빈 틈을 없앤다 */
.st-key-top_tools button { height: 34px; min-height: 34px; padding: 0 12px; gap: 6px; border-radius: 8px; font-size: 14px; }
.st-key-top_tools button p { white-space: nowrap; font-size: 14px; font-weight: 400; }
/* 아이콘은 시안의 선 아이콘(두께 2)으로 바꾼다 */
.st-key-top_tools button [data-testid="stIconMaterial"] { font-size: 0; width: 18px; height: 18px; flex: none; display: inline-block; background: currentColor;
  -webkit-mask: var(--icon) center / contain no-repeat; mask: var(--icon) center / contain no-repeat; }
.st-key-help_menu { --icon: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Ccircle cx='12' cy='12' r='9'/%3E%3Cpath d='M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6V14M12 17h.01'/%3E%3C/svg%3E"); }
.st-key-account_menu { --icon: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Ccircle cx='12' cy='8' r='4'/%3E%3Cpath d='M4 21a8 8 0 0 1 16 0'/%3E%3C/svg%3E"); }
.st-key-top_tools [data-testid="stPopoverButton"] > div { margin: 0 !important; gap: 0; }
.st-key-top_tools [data-testid="stPopoverButton"] span:has(> [data-testid="stIconMaterial"]) { width: 18px; height: 18px; display: inline-flex; }
/* 시안 버튼에는 아래 화살표가 없다 */
.st-key-top_tools [data-testid="stPopoverButton"] > div > div[aria-hidden="true"] { display: none; }
.st-key-top_tools [data-testid="stPopoverButton"] > div > div:first-child span { gap: 6px; }
.st-key-help_menu button { border-color: transparent; background: transparent; color: rgba(237,235,232,.62); }
.st-key-help_menu button:hover { background: rgba(237,235,232,.05); color: rgb(237,235,232); }
.st-key-account_menu button { border: 1px solid rgba(74,71,66,.75); background: transparent; color: rgb(237,235,232); }
.st-key-account_menu button p::after { content: var(--role); margin-left: 6px; font-size: 12px; color: #ff999c; }
.st-key-guest_exit { width: auto !important; }
.st-key-guest_exit .stElementContainer { width: auto; }

/* 좁은 화면: 글자를 줄이고 접어서 로고, 메뉴, 도구가 겹치지 않게 한다 (시안은 이때 글자가 세로로 깨진다) */
@media (max-width: 720px) {
  .st-key-top_tools button { padding: 0 9px; }
  .st-key-top_tools button p { display: none; }
}

/* 팝오버(도움말, 계정) 안쪽: 시안과 같은 바탕, 테두리, 글자 크기 */
[data-testid="stPopoverBody"] { background: rgb(33, 32, 29); border: 1px solid rgba(74, 71, 66, 0.75); border-radius: 12px;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.45); padding: 18px 20px; }
[data-testid="stPopoverBody"] [data-testid="stMarkdownContainer"] strong { display: block; font-size: 12px; font-weight: 400; letter-spacing: .04em;
  color: rgba(237, 235, 232, 0.42); margin: 14px 0 6px; }
[data-testid="stPopoverBody"] [data-testid="stMarkdownContainer"] li { font-size: 14px; color: rgb(237, 235, 232); line-height: 1.55; margin: 2px 0; }
[data-testid="stPopoverBody"] [data-testid="stMarkdownContainer"] ul { padding-left: 18px; margin: 0 0 6px; }
[data-testid="stPopoverBody"] [data-testid="stCaptionContainer"], [data-testid="stPopoverBody"] [data-testid="stCaptionContainer"] p { font-size: 12px; color: rgba(237, 235, 232, 0.42); }
[data-testid="stPopoverBody"] [data-testid="stTabs"] [role="tablist"] { border: 0; box-shadow: none; gap: 6px; margin-bottom: 8px; }
[data-testid="stPopoverBody"] [data-testid="stTabs"] [role="tab"] { padding: 5px 14px; font-size: 14px; color: rgba(237, 235, 232, 0.62); background: none; height: auto; position: relative; }
[data-testid="stPopoverBody"] [data-testid="stTabs"] [role="tab"] p { font-size: 14px; font-weight: 400; color: inherit; }
[data-testid="stPopoverBody"] [data-testid="stTabs"] [role="tab"][aria-selected="true"] { color: rgb(237, 235, 232); }
[data-testid="stPopoverBody"] [data-testid="stTabs"] [role="tab"][aria-selected="true"] p { font-weight: 600; }
[data-testid="stPopoverBody"] [data-testid="stTabs"] [role="tab"][aria-selected="true"]::after { content: ""; position: absolute; left: 14px; right: 14px; bottom: -2px; height: 2px; border-radius: 2px; background: #ff5a5f; }
[data-testid="stPopoverBody"] [data-testid="stTabs"] [role="tab"] .react-aria-SelectionIndicator, [data-testid="stPopoverBody"] [data-testid="stTabs"] [role="tablist"]::after { display: none; }
[data-testid="stPopoverBody"] .help-keys kbd { background: transparent; border: 1px solid rgba(74, 71, 66, 0.75); color: rgba(237, 235, 232, 0.62); }
[data-testid="stPopoverBody"] button { font-size: 14px; }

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


def render_top_bar(user: AuthUser, role: str) -> str:
    """로고 · 역할별 메뉴 · 계정 메뉴를 그리고, 선택한 페이지 이름을 돌려준다.

    로고와 메뉴 탭은 컴포넌트가 그리고 눌린 메뉴만 Python으로 알린다 (case_events의 nav 이벤트).
    메뉴 값은 라디오(보이지 않음)가 그대로 들고 있어, 다른 화면이 NAV_KEY를 바꾸는 방식은 그대로다.
    Guest는 메뉴 없이 로고를 가운데에 둔다 (둘러보기에서 카드를 눌러 케이스로 들어간다).
    """
    from src.ui.components import case_ui

    pages = pages_for(role)
    guest = role == access.GUEST
    current = st.session_state.get(NAV_KEY)
    if current not in pages:
        current = pages[0]  # 역할별 첫 화면
    # 스타일 한 덩어리로 (스타일만 든 칸을 숨기는 규칙이 style 태그가 하나일 때만 맞는다)
    role_css = "" if guest else f'.st-key-account_menu {{ --role: "{ROLE_LABELS[role]}"; }}\n'
    st.markdown(_SHELL_CSS.replace("</style>", role_css + "</style>"), unsafe_allow_html=True)
    with st.container(key="top_bar"):
        case_ui.mount("topbar", {"pages": pages, "current": current, "guest": guest}, key="ui_topbar",
                      ctx={"pages": pages, "role": role})
        with st.container(key="nav_hidden"):
            page = st.radio("메뉴", pages, index=0, horizontal=True, key=NAV_KEY, label_visibility="collapsed")
        with st.container(key="top_tools", horizontal=True, horizontal_alignment="right",
                          vertical_alignment="center", gap="small", width="content"):
            with st.container(key="help_menu", width="content"):
                with st.popover("도움말", icon=":material/help:"):
                    render_help(role)
            if guest:
                # Guest 버튼: 누르면 '로그아웃 →'로 바뀌고, 한 번 더 누르면 나간다. 바깥을 누르면 원래대로 (시안, 컴포넌트가 그린다)
                with st.container(key="guest_exit", width="content"):
                    case_ui.mount("guest_exit", {}, key="ui_guest_exit", ctx={"role": role})
            else:
                with st.container(key="account_menu", width="content"):
                    with st.popover(user.email or ROLE_LABELS[role], icon=":material/account_circle:"):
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
