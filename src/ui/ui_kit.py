"""역할별 첫 화면이 같이 쓰는 화면 부품.

시안: personal/han/design/ia-redesign.html
- 가운데 큰 제목 하나 (설명 문장·큰 상태 막대 없음)
- 탭: 바탕 없이 글자만, 고른 탭 아래 하트색 밑줄. 상태 탭은 글자 앞에 작은 색 점
- 표: 바탕·테두리 없음, 열 위치 고정, 탭을 바꿔도 높이 고정 (화면이 위로 튀지 않게)
- 고르는 표는 어두운 체크 상자, 동작은 맨 아래 글자 한 줄 ("○○ 에게 배정하기")
- 상태는 글자색만. 색은 하트색(#ff5a5f)의 명도·채도만 바꾼 값과 회색
"""

from __future__ import annotations

import html
import re
from typing import Callable

import streamlit as st

from src.ui.layout import NAV_KEY

# 홈 화면에서 케이스를 누르면 케이스 작업 공간에서 그 케이스를 연다 (app.py가 읽는다)
FOCUS_KEY = "focus_case"
CASE_PAGE = "케이스"

# 화면에 보이는 상태 이름 (검토 규칙 파일의 STATUS_LABELS는 그대로 두고 화면에서만 바꿔 부른다)
STATUS_NAMES = {
    "received": "검토 전",
    "assigned": "배정",
    "in_review": "검토 중",
    "revision": "재검토 요청",
    "completed": "검토 완료",
}
STATUS_COLORS = {
    "received": "rgba(237, 235, 232, 0.45)",
    "assigned": "hsl(358 100% 90%)",
    "in_review": "#ff5a5f",
    "revision": "hsl(358 62% 52%)",
    "completed": "#ff999c",
}
# 탭 앞 점 색 (검토자 업무량 막대와 같은 값)
DOT_COLORS = {
    "wait": "rgba(255, 255, 255, 0.3)",
    "doing": "#d0393e",
    "rev": "hsl(358 58% 40%)",
    "done": "#ff999c",
}

KIT_CSS = """
<style>
.hero-title { text-align: center; font-size: 34px; font-weight: 700; letter-spacing: -0.01em; margin: 26px 0 14px; }
.kit-empty { text-align: center; opacity: .55; margin: 48px 0; }
.kit-th p { font-size: 12px !important; font-weight: 600; opacity: .5; margin: 0; }
.kit-cell { font-size: 14px; line-height: 1.5; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.kit-cell.id { font-weight: 600; }
.kit-cell.sub { opacity: .62; }
.kit-reason { font-size: 13px; opacity: .8; padding-left: 10px; border-left: 2px solid hsl(358 58% 40%); margin: 2px 0 8px 4%; }
.kit-reason b { margin-right: 6px; }
/* 표 칸 글자를 체크 상자와 같은 높이에 (Streamlit 글 칸의 아래 음수 여백 제거) */
[data-testid="stMarkdownContainer"]:has(> .kit-cell), [data-testid="stMarkdownContainer"]:has(> .kit-th),
[data-testid="stMarkdownContainer"]:has(> .kit-join), [data-testid="stMarkdownContainer"]:has(> .kit-lead),
[data-testid="stMarkdownContainer"]:has(> .kit-reason) { margin-bottom: 0 !important; }
[class*="_open_"] button { min-height: 0; padding-top: 0; padding-bottom: 0; }
@keyframes kit-row-in { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
@media (prefers-reduced-motion: reduce) { * { animation: none !important; transition: none !important; } }
</style>
"""


def safe_key(text: str) -> str:
    """위젯 key·CSS 클래스에 쓸 수 있는 글자만 남긴다."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(text))


def status_html(status: str | None) -> str:
    status = status or "received"
    return (f'<span style="color:{STATUS_COLORS.get(status, STATUS_COLORS["received"])};'
            f'font-weight:600">{STATUS_NAMES.get(status, status)}</span>')


def hero(title: str) -> None:
    st.markdown(KIT_CSS + f'<div class="hero-title">{html.escape(title)}</div>', unsafe_allow_html=True)


def empty(text: str) -> None:
    st.markdown(f'<div class="kit-empty">{html.escape(text)}</div>', unsafe_allow_html=True)


def open_case(case_id: str) -> None:
    """버튼 콜백: 케이스 작업 공간으로 이동해 이 케이스를 연다."""
    st.session_state[FOCUS_KEY] = case_id
    st.session_state[NAV_KEY] = CASE_PAGE


def css(text: str) -> None:
    st.markdown(f"<style>{text}</style>", unsafe_allow_html=True)


# ── 탭 ──────────────────────────────────────────────
def tabs(key: str, options: list[tuple[str, str, int, str | None]]) -> str:
    """가운데 정렬 탭. options: (값, 이름, 건수, 점 색 이름 또는 None). 고른 값을 돌려준다."""
    values = [o[0] for o in options]
    labels = {o[0]: f"{o[1]} {o[2]}" for o in options}
    if st.session_state.get(key) not in values:
        st.session_state[key] = values[0]
    dots = "".join(
        f'.st-key-{key} [role="radiogroup"] label:nth-child({i + 1}) p::before '
        f'{{ background: {DOT_COLORS[o[3]]}; }}'
        for i, o in enumerate(options) if o[3]
    )
    css(f"""
.st-key-{key} {{ margin: 6px auto 4px; width: fit-content !important; }}  /* 탭 줄 가운데 */
.st-key-{key} [role="radiogroup"] {{ justify-content: center; gap: 6px; flex-wrap: wrap; }}
.st-key-{key} [role="radiogroup"] label {{ position: relative; padding: 4px 14px 9px; margin: 0; cursor: pointer; }}
.st-key-{key} [role="radiogroup"] label > div > div:first-child:not([data-testid]) {{ display: none; }}
.st-key-{key} [role="radiogroup"] label p {{ font-size: 14px; opacity: .55; transition: opacity 200ms ease; }}
.st-key-{key} [role="radiogroup"] label:hover p {{ opacity: .85; }}
.st-key-{key} [role="radiogroup"] label:has(input:checked) p {{ opacity: 1; font-weight: 600; }}
.st-key-{key} [role="radiogroup"] label p::before {{ content: ""; display: none; width: 8px; height: 8px;
  border-radius: 2px; margin-right: 7px; vertical-align: 1px; }}
{dots.replace("p::before {", "p::before { display: inline-block; ")}
.st-key-{key} [role="radiogroup"] label::after {{ content: ""; position: absolute; left: 14px; right: 14px; bottom: 0;
  height: 2px; border-radius: 2px; background: #ff5a5f; transform: scaleX(0);
  transition: transform 260ms cubic-bezier(.2,.8,.2,1); }}
.st-key-{key} [role="radiogroup"] label:has(input:checked)::after {{ transform: scaleX(1); }}
""")
    return st.radio(
        "보기", values, format_func=labels.get, horizontal=True, key=key,
        label_visibility="collapsed",
    )


# ── 표 ──────────────────────────────────────────────
class Column:
    def __init__(self, label: str, width: float, render: Callable[[dict], str], cls: str = ""):
        self.label, self.width, self.render, self.cls = label, width, render, cls


ROW_HEIGHT = 38  # 줄 하나 높이(px). 표 높이를 고정할 때 쓴다


def _clear_picks(scope: str) -> None:
    for k in [k for k in st.session_state if str(k).startswith(f"{scope}_pick_")]:
        del st.session_state[k]


def picked(scope: str, rows: list[dict]) -> list[str]:
    return [r["id"] for r in rows if st.session_state.get(f"{scope}_pick_{safe_key(r['id'])}")]


def table(
    scope: str,
    tab: str,
    rows: list[dict],
    columns: list[Column],
    *,
    selectable: bool | None = None,
    can_pick: bool = False,
    disabled_ids: set[str] = frozenset(),
    min_rows: int = 0,
    detail: Callable[[dict], str] | None = None,
    on_open: Callable[[str], None] | None = None,
    dim_ids: set[str] = frozenset(),
    mine_ids: set[str] = frozenset(),
) -> list[str]:
    """바탕 없는 표. 고른 행 id 목록을 돌려준다.

    selectable: 체크 칸을 둘지 (None이면 둔다). can_pick: 지금 탭에서 고를 수 있는지.
    min_rows: 이 줄 수만큼 높이를 잡아 둔다 (탭을 바꿔도 아래 글자 줄이 움직이지 않게).
    dim_ids / mine_ids: 흐리게 / 강조할 행 (검토자를 골랐을 때).
    """
    check = selectable is not False
    # 탭이 바뀌면 고른 것을 비운다
    if st.session_state.get(f"{scope}_tab") != tab:
        _clear_picks(scope)
        st.session_state[f"{scope}_tab"] = tab

    widths = ([0.5] if check else []) + [c.width for c in columns] + ([1.1] if on_open else [])

    def on_all():
        value = st.session_state.get(f"{scope}_all_{tab}", False)
        for r in rows:
            if r["id"] not in disabled_ids:
                st.session_state[f"{scope}_pick_{safe_key(r['id'])}"] = value

    rule = []
    rule.append(f'[class*="st-key-{scope}_row_"] {{ border-bottom: 1px solid rgba(74,71,66,.45); '
                f'padding: 6px 0 4px; transition: background 160ms ease, opacity 240ms ease; }}')
    rule.append(f'[class*="st-key-{scope}_row_"]:hover {{ background: rgba(237,235,232,.04); }}')
    rule.append(f'[class*="st-key-{scope}_row_"]:has(input:checked) {{ background: hsl(358 100% 68% / .12); }}')
    rule.append(f'.st-key-{scope}_head {{ border-bottom: 1px solid rgba(74,71,66,.75); padding-bottom: 2px; }}')
    rule.append(f'[class*="st-key-{scope}_rows_"] {{ margin-top: -10px; }}')
    rule.append(f'.st-key-{scope}_rows_{safe_key(tab)} > div {{ animation: kit-row-in 260ms cubic-bezier(.2,.8,.2,1) both; }}')
    for i in range(1, 30):
        rule.append(f'.st-key-{scope}_rows_{safe_key(tab)} > div:nth-child({i}) {{ animation-delay: {i * 22}ms; }}')
    if min_rows:
        rule.append(f'[class*="st-key-{scope}_rows_"] {{ min-height: {min_rows * ROW_HEIGHT}px; }}')
    for rid in dim_ids:
        rule.append(f'.st-key-{scope}_row_{safe_key(rid)} {{ opacity: .3; }}')
    for rid in mine_ids:
        rule.append(f'.st-key-{scope}_row_{safe_key(rid)} {{ box-shadow: inset 2px 0 0 #ff5a5f; }}')
    rule.append(f'[class*="st-key-{scope}_open_"] button {{ color: #ff999c; }}')
    css("\n".join(rule))

    with st.container(key=f"{scope}_head"):
        cells = st.columns(widths, vertical_alignment="center")
        offset = 0
        if check:
            all_pickable = [r for r in rows if r["id"] not in disabled_ids]
            cells[0].checkbox("전체 선택", key=f"{scope}_all_{tab}", label_visibility="collapsed",
                              disabled=not (can_pick and all_pickable), on_change=on_all)
            offset = 1
        for cell, col in zip(cells[offset:], columns):
            cell.markdown(f'<div class="kit-th"><p>{html.escape(col.label)}</p></div>', unsafe_allow_html=True)

    with st.container(key=f"{scope}_rows_{safe_key(tab)}", gap=None):
        for r in rows:
            rid = safe_key(r["id"])
            with st.container(key=f"{scope}_row_{rid}", gap=None):
                cells = st.columns(widths, vertical_alignment="center")
                offset = 0
                if check:
                    cells[0].checkbox("고르기", key=f"{scope}_pick_{rid}", label_visibility="collapsed",
                                      disabled=not can_pick or r["id"] in disabled_ids)
                    offset = 1
                for cell, col in zip(cells[offset:], columns):
                    cell.markdown(f'<div class="kit-cell {col.cls}">{col.render(r)}</div>',
                                  unsafe_allow_html=True)
                if on_open:
                    cells[-1].button("열기 →", key=f"{scope}_open_{rid}", type="tertiary",
                                     on_click=on_open, args=(r["id"],))
                if detail:
                    text = detail(r)
                    if text:
                        st.markdown(f'<div class="kit-reason">{text}</div>', unsafe_allow_html=True)
    return picked(scope, rows) if check else []


# ── 아래 글자 동작 줄 ────────────────────────────────
def action_line(key: str, lead: Callable[[object], object] | None, joiner: str, verb: str, *,
                disabled: bool, on_click=None, args=()) -> None:
    """가운데 고정 위치의 한 줄: [lead] [joiner] [verb]. lead는 st 위치를 받아 그린다."""
    css(f"""
.st-key-{key} {{ margin-top: 10px; }}
.st-key-{key} [data-testid="stColumn"]:first-child {{ display: flex; justify-content: flex-end; }}
.st-key-{key} .kit-join {{ text-align: center; opacity: .62; font-size: 15px; }}
.st-key-{key}_go button {{ color: #ff999c; font-weight: 700; font-size: 15px; padding-left: 0; }}
.st-key-{key}_go button:hover:not(:disabled) {{ color: #ff5a5f; text-decoration: underline; text-underline-offset: 4px; }}
.st-key-{key} [data-baseweb="select"] > div {{ background: transparent; border: 0; font-weight: 600; }}
""")
    with st.container(key=key):
        left, mid, right = st.columns([5, 0.8, 5], vertical_alignment="center")
        if lead:
            with left:
                lead(left)
        mid.markdown(f'<div class="kit-join">{html.escape(joiner)}</div>', unsafe_allow_html=True)
        with right.container(key=f"{key}_go"):
            st.button(verb, key=f"{key}_btn", type="tertiary", disabled=disabled,
                      on_click=on_click, args=args)
