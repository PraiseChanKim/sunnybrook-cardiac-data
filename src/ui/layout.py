"""모든 페이지가 같이 쓰는 화면 틀: 상단 바(로고 · 메뉴 · 계정)와 공통 스타일.

시안: personal/han/design/main-redesign.html
- 사이드바를 쓰지 않고 위쪽 한 줄에 메뉴를 둔다. 가로 공간을 작업 영역에 모두 쓰기 위해서다.
- 색은 퍼스널 컬러(하트 #ff5a5f)와 그 명도·채도만 바꾼 값, 흰색·검정·회색만 쓴다.
"""

from __future__ import annotations

import html

import streamlit as st

from src.backend.auth import AuthUser
from src.ui.auth_view import ROLE_LABELS, pages_for, render_account
from src.ui.help_content import DATA_SOURCE
from src.ui.help_view import render_help

NAV_KEY = "nav_page"
DEFAULT_PAGE = "MRI 뷰어"

HEART_SVG = (
    '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#ff5a5f" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M19.5 12.572 12 20l-7.5-7.428A5 5 0 1 1 12 6.006a5 5 0 1 1 7.5 6.572"/>'
    '<path d="M5 12h3l2-3 3 6 2-3h4"/></svg>'
)

# 상단 바와 메뉴 모양. Streamlit 위젯의 data-testid와 st-key-<key> 클래스를 쓴다.
_SHELL_CSS = """
<style>
/* 기본 머리글(Deploy·⋮) 아래 여백을 줄여 내용이 바로 시작하게 한다 */
[data-testid="stMainBlockContainer"] { padding-top: 3.2rem; padding-left: 2rem; padding-right: 2rem; }

/* 상단 바 */
.st-key-top_bar { border-bottom: 1px solid rgba(74, 71, 66, 0.7); padding-bottom: 2px; margin-bottom: 8px; }
.top-brand { display: flex; align-items: center; gap: 8px; height: 42px; white-space: nowrap; }
.top-brand b { font-size: 17px; font-weight: 700; }

/* 메뉴: 라디오 버튼을 탭처럼 보이게 (동그라미 숨김, 선택한 메뉴에 하트색 밑줄) */
.st-key-nav_page [role="radiogroup"] { gap: 2px; flex-wrap: nowrap; }
.st-key-nav_page [role="radiogroup"] label {
  padding: 9px 14px 7px; margin: 0; border-bottom: 2px solid transparent; border-radius: 0;
  transition: border-color 150ms ease, color 150ms ease; cursor: pointer;
}
.st-key-nav_page [role="radiogroup"] label > div > div:first-child:not([data-testid]) { display: none; }  /* 동그라미 */
.st-key-nav_page [role="radiogroup"] label p { font-size: 15px; font-weight: 600; opacity: 0.6; }
.st-key-nav_page [role="radiogroup"] label:hover p { opacity: 1; }
.st-key-nav_page [role="radiogroup"] label:has(input:checked) { border-bottom-color: #ff5a5f; }
.st-key-nav_page [role="radiogroup"] label:has(input:checked) p { opacity: 1; }

/* 도움말·계정 메뉴 버튼은 오른쪽 끝에 */
.st-key-account_menu, .st-key-help_menu { display: flex; justify-content: flex-end; }
.st-key-account_menu button p, .st-key-help_menu button p { white-space: nowrap; }

/* 페이지 제목 */
.page-title { font-size: 26px; font-weight: 700; margin: 6px 0 2px; }
.page-sub { opacity: 0.6; font-size: 14px; margin-bottom: 12px; }
.page-notice { opacity: 0.45; font-size: 12px; margin-top: 32px; }

/* 페이지가 바뀔 때 짧게 나타나는 효과 */
[data-testid="stMainBlockContainer"] > div { animation: page-enter 200ms ease-out; }
@keyframes page-enter { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
@media (prefers-reduced-motion: reduce) { * { animation: none !important; transition: none !important; } }
</style>
"""


def render_top_bar(user: AuthUser, role: str) -> str:
    """로고 · 역할별 메뉴 · 계정 메뉴를 그리고, 선택한 페이지 이름을 돌려준다."""
    st.markdown(_SHELL_CSS, unsafe_allow_html=True)
    pages = pages_for(role)
    with st.container(key="top_bar"):
        brand, nav, help_col, account = st.columns([2.2, 5.8, 1.5, 2], vertical_alignment="center")
        brand.markdown(
            f'<div class="top-brand">{HEART_SVG}<b>Sunnybrook PACS</b></div>',
            unsafe_allow_html=True,
        )
        with nav:
            page = st.radio(
                "메뉴",
                pages,
                index=pages.index(DEFAULT_PAGE) if DEFAULT_PAGE in pages else 0,
                horizontal=True,
                key=NAV_KEY,
                label_visibility="collapsed",
            )
        with help_col.container(key="help_menu"):
            with st.popover("도움말", icon=":material/help:"):
                render_help(role)
        with account.container(key="account_menu"):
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
