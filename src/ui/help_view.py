"""도움말 화면: 역할별 사용 안내, 영상 보기 안내·단축키, 용어 사전.

모든 역할(Guest 포함)이 같이 쓴다. 상단 바의 도움말 메뉴 안이나 별도 화면 어디에 두어도
되도록 그리는 위치(where)를 받는다. 글은 help_content.py에 있다.
"""

from __future__ import annotations

import html

import streamlit as st

from src.ui import help_content

# 시안(ia-redesign.html)의 규칙: 칸 제목은 작은 회색 글씨(.cw-col-title), 목록은 가는 선으로 나눈 줄(.cw-item),
# 글자 크기는 14px 안팎, 강조색은 링크색 #ff999c
_HELP_CSS = """
<style>
.help-h { font-size: 12px; color: rgba(237,235,232,.42); letter-spacing: .04em; margin: 16px 0 6px; }
.help-h:first-child { margin-top: 2px; }
.help-li { font-size: 14px; line-height: 1.55; padding: 8px 2px; border-bottom: 1px solid rgba(74,71,66,.4); }
.help-li:first-of-type { border-top: 1px solid rgba(74,71,66,.75); }
.help-term { margin: 0; padding: 9px 2px; border-bottom: 1px solid rgba(74,71,66,.4); }
.help-term b { color: #ff999c; font-size: 14px; font-weight: 600; }
.help-term div { color: rgba(237,235,232,.62); font-size: 13px; line-height: 1.55; margin-top: 1px; }
.help-keys { margin-bottom: 4px; }
.help-keys div { display: flex; align-items: center; gap: 12px; font-size: 14px; padding: 6px 2px; border-bottom: 1px solid rgba(74,71,66,.4); }
.help-keys kbd { display: inline-block; min-width: 96px; padding: 1px 8px; border: 1px solid rgba(74,71,66,.75);
  border-radius: 5px; font-size: 12px; line-height: 1.55; text-align: center; font-family: inherit; color: rgba(237,235,232,.62); }
</style>
"""


def _lines(items) -> str:
    return "".join(f'<div class="help-li">{html.escape(line)}</div>' for line in items)


def _guide(role: str, where) -> None:
    keys = "".join(
        f"<div><kbd>{html.escape(key)}</kbd>{html.escape(text)}</div>"
        for key, text in help_content.SHORTCUTS
    )
    where.markdown(
        '<div class="help-h">내 역할에서 하는 일</div>' + _lines(help_content.ROLE_GUIDES.get(role, []))
        + '<div class="help-h">영상 보기</div>' + _lines(help_content.VIEWER_TIPS)
        + '<div class="help-h">재생 단축키 (플레이어를 한 번 누른 뒤)</div>'
        + f'<div class="help-keys">{keys}</div>',
        unsafe_allow_html=True,
    )


def _glossary(where) -> None:
    keyword = where.text_input(
        "용어 찾기", placeholder="예: EF, 위상, Dice", key="help_glossary_search"
    )
    found = help_content.search_glossary(keyword)
    if not found:
        where.caption("찾는 용어가 없습니다.")
        return
    where.markdown(
        "".join(
            f'<div class="help-term"><b>{html.escape(term)}</b><div>{html.escape(text)}</div></div>'
            for term, text in found
        ),
        unsafe_allow_html=True,
    )


def render_help(role: str, where=None) -> None:
    """사용 안내 / 용어 사전 두 탭을 그린다."""
    where = where or st
    where.markdown(_HELP_CSS, unsafe_allow_html=True)
    guide_tab, glossary_tab = where.tabs(["사용 안내", "용어 사전"])
    with guide_tab:
        _guide(role, st)
    with glossary_tab:
        _glossary(st)
    where.caption(f"영상 출처: {help_content.DATA_SOURCE}")
