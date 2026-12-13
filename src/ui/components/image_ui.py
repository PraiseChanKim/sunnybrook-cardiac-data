"""2단계 영상 탭과 좌심실 기능 탭을 시안(personal/han/design/ia-redesign.html)대로 그리는 custom component (v2).

HTML/CSS/JS는 같은 폴더의 image_ui.css, image_ui.js에 있다 (빌드 단계 없음). JS는 화면을 그리고, 영상 재생과 확대,
이동, 밝기 조절의 표시처럼 바로 보여야 하는 것만 브라우저에서 처리한다. 값을 정하는 일은 눌린 것을
{id, type, payload} 이벤트로 넘기면 image_events.handle이 Python에서 한다.
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from . import image_events

_DIR = Path(__file__).parent
_component = st.components.v2.component(
    "image_ui", css=(_DIR / "image_ui.css").read_text(encoding="utf-8"),
    js=(_DIR / "image_ui.js").read_text(encoding="utf-8"),
)


def mount(kind: str, data: dict, *, key: str, ctx: dict) -> None:
    """kind: stage(영상 탭의 영상과 오른쪽 옵션), lv(좌심실 기능 탭). ctx는 이벤트를 처리할 때 쓰는 값."""

    def on_event():
        result = st.session_state[key]
        event = result.get("event") if hasattr(result, "get") else getattr(result, "event", None)
        image_events.handle(event, ctx, st.session_state)

    _component(key=key, data={**data, "kind": kind}, on_event_change=on_event)
