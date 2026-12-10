"""도움말 화면: 역할별 사용 안내, 영상 보기 안내·단축키, 용어 사전.

모든 역할(Guest 포함)이 같이 쓴다. 상단 바의 도움말 메뉴 안이나 별도 화면 어디에 두어도
되도록 그리는 위치(where)를 받는다. 글은 help_content.py에 있다.
"""

from __future__ import annotations

import html

import streamlit as st

from src.ui import help_content

_HELP_CSS = """
<style>
.help-term { margin: 0 0 10px; }
.help-term b { color: #ff999c; }
.help-term div { opacity: 0.8; font-size: 14px; }
.help-keys { margin-bottom: 14px; }
.help-keys div { margin: 5px 0; }
.help-keys kbd { display: inline-block; min-width: 72px; padding: 1px 6px; margin-right: 8px;
  border: 1px solid rgba(255,255,255,0.25); border-radius: 4px; font-size: 12px; text-align: center; }
</style>
"""


def _guide(role: str, where) -> None:
    where.markdown("**내 역할에서 하는 일**")
    for line in help_content.ROLE_GUIDES.get(role, []):
        where.markdown(f"- {line}")
    where.markdown("**영상 보기**")
    for line in help_content.VIEWER_TIPS:
        where.markdown(f"- {line}")
    keys = "".join(
        f"<div><kbd>{html.escape(key)}</kbd>{html.escape(text)}</div>"
        for key, text in help_content.SHORTCUTS
    )
    where.markdown("**재생 단축키** (플레이어를 한 번 누른 뒤)")
    where.markdown(f'<div class="help-keys">{keys}</div>', unsafe_allow_html=True)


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
