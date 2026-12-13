"""케이스 화면이 아닌 페이지(배정, 내 업무, 케이스 접수, 둘러보기, 사용자)를 그리는 custom component (v2).

시안(personal/han/design/ia-redesign.html)의 모양을 그대로 쓰려고 HTML/CSS/JS는 같은 폴더의 pages_ui.css,
pages_ui.js에 둔다 (빌드 단계 없음). JS는 그리기와 이벤트 전달만 하고, 상태 변경, 권한 확인, 저장은
pages_events.handle이 Python에서 처리한다.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import streamlit as st

from . import pages_events

_DIR = Path(__file__).parent
_component = st.components.v2.component(
    "pages_ui", css=(_DIR / "pages_ui.css").read_text(encoding="utf-8"),
    js=(_DIR / "pages_ui.js").read_text(encoding="utf-8"),
)


def mount(kind: str, data: dict, *, key: str, ctx: dict) -> None:
    """kind: page(탭 표 또는 갤러리), hero(제목과 등록 여는 글자). ctx는 이벤트를 처리할 때 쓰는 값."""

    def on_event():
        result = st.session_state[key]
        event = result.get("event") if hasattr(result, "get") else getattr(result, "event", None)
        pages_events.handle(event, ctx, st.session_state)

    if kind == "page":
        message = st.session_state.pop(pages_events.MSG_KEY, None)
        if message:  # 동작 결과는 이 화면 아래에 잠깐 떴다 사라지는 안내로 보여 준다
            data = {**data, "toast": {"id": uuid.uuid4().hex, "kind": message[0], "text": message[1]}}
    _component(key=key, data={**data, "kind": kind}, on_event_change=on_event)
