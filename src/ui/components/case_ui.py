"""케이스 화면 시안(personal/han/design/ia-redesign.html)의 틀을 그리는 custom component (v2).

HTML/CSS/JS는 같은 폴더의 case_ui.css, case_ui.js에 있다 (빌드 단계 없음). JS는 화면을 그리고 눌린 것을
{id, type, payload} 이벤트로 넘기기만 한다. 이벤트는 case_events.handle이 Python에서 처리한다.
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from . import case_events

_DIR = Path(__file__).parent
_component = st.components.v2.component(
    "case_ui", css=(_DIR / "case_ui.css").read_text(encoding="utf-8"),
    js=(_DIR / "case_ui.js").read_text(encoding="utf-8"),
)


def mount(kind: str, data: dict, *, key: str, ctx: dict) -> None:
    """kind: steps, head, pick, memos, pager. ctx는 이벤트를 처리할 때 쓰는 값(역할, 케이스 등)."""

    def on_event():
        result = st.session_state[key]
        event = result.get("event") if hasattr(result, "get") else getattr(result, "event", None)
        case_events.handle(event, ctx, st.session_state)

    _component(key=key, data={**data, "kind": kind}, on_event_change=on_event)
