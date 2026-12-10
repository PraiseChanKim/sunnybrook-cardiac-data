"""Guest(로그인 없이 둘러보기)용 검토 칸.

docs/access-policy.md
- Guest는 검토가 끝난(완료) 케이스만 본다. 목록은 worklist/access가 거른다.
- 공식 검토 메모는 읽기만 하고, 쓴 사람은 이메일 대신 "검토 담당자 A, B…"로 보인다.
- 연습 메모는 이 접속(세션) 동안만 남는다. Firestore에 쓰지 않고, 상태·이력·리포트·대시보드에 들어가지 않는다.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import streamlit as st

from src.backend import access
from src.backend.review_store import ReviewStoreError
from src.backend.worklist import masked_names
from src.review import review_page

KST = timezone(timedelta(hours=9))
PRACTICE_PREFIX = "practice_memos_"


def _when(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso).astimezone(KST).strftime("%m-%d %H:%M")
    except ValueError:
        return ""


def _add_practice(case_id: str) -> None:
    key = f"practice_input_{case_id}"
    text = (st.session_state.get(key) or "").strip()
    if not text:
        return
    memos = st.session_state.setdefault(PRACTICE_PREFIX + case_id, [])
    memos.append({"text": text[:2000], "at": datetime.now(timezone.utc).isoformat()})
    st.session_state[key] = ""


def render_guest_panel(case_id: str, case_state: dict | None) -> None:
    """완료 케이스의 공식 메모(읽기 전용)와 연습 메모 칸."""
    # 목록에서 걸렀더라도 읽기 직전에 한 번 더 확인한다.
    if not access.can_view_case(case_state, None, access.GUEST):
        st.info("검토가 끝나고 공개된 케이스만 볼 수 있습니다.")
        return

    st.markdown("**검토 기록** (읽기 전용)")
    try:
        memos = review_page.get_store().list_memos(case_id)
    except ReviewStoreError as e:
        st.error(str(e))
        memos = []
    # AI 분할 결과 판정(승인·수정 필요·거절) 메모는 담당자끼리의 기록이라 Guest에게 보이지 않는다 (2026-12-10)
    memos = [m for m in memos if not m.get("ai")]
    names = masked_names(m.get("by") for m in memos)
    if not memos:
        st.caption("남겨진 검토 메모가 없습니다.")
    for memo in reversed(memos):
        with st.container(border=True):
            st.write(memo.get("text", ""))
            st.caption(f"commented by {names.get(memo.get('by'), '검토 담당자')} at {_when(memo.get('at'))}")

    st.divider()
    st.markdown("**연습 메모**")
    st.caption("이 영상에서 확인한 점을 연습으로 써 보세요. 저장되지 않으며 나가면 사라집니다. "
               "공식 검토 기록·리포트에는 들어가지 않습니다.")
    st.text_area("연습 메모", key=f"practice_input_{case_id}", height=90,
                 label_visibility="collapsed", placeholder="예: 좌심실 윤곽이 전문가 윤곽과 잘 맞음")
    st.button("연습 메모 추가", key=f"practice_add_{case_id}", on_click=_add_practice,
              args=(case_id,), width="stretch")
    for memo in reversed(st.session_state.get(PRACTICE_PREFIX + case_id, [])):
        with st.container(border=True):
            st.write(memo["text"])
            st.caption(f"연습 메모 at {_when(memo['at'])}")
