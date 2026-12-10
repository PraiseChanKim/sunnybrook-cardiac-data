"""뷰어 위에 보여 줄 케이스 머리글과 상태 배지 색 (모든 역할 공통).

Firestore·Streamlit 없이 동작하는 순수 함수만 둔다. 화면은 돌려받은 (이름, 값) 목록을
그대로 그리면 된다.

state는 케이스 문서 내용이다. {"case_id", "status", "assignee", "exam_type", "updated_at"}
ReviewStore.get_case()는 상태·담당자만 돌려주므로, 검사 구분·최근 변경까지 보이려면
케이스 문서 전체(cases.get_case 등)를 넘긴다. 없는 값은 기본값으로 채우거나 줄을 뺀다.
"""

from __future__ import annotations

import re

from src.backend import access
from src.backend.case_timeline import format_kst
from src.backend.cases import ASSIGNED, COMPLETED, IN_REVIEW, RECEIVED, REVISION
from src.backend.worklist import masked_names
from src.review.review_status import STATUS_LABELS

DEFAULT_EXAM_TYPE = "cine MRI"
UNASSIGNED_LABEL = "미배정"

# 상태 배지 색 이름. 화면(CSS)에서 이 이름을 실제 색으로 바꾼다.
STATUS_TONES: dict[str, str] = {
    RECEIVED: "muted",
    ASSIGNED: "pale",
    IN_REVIEW: "brand",
    REVISION: "deep",
    COMPLETED: "done",
}

_MASKED_LABEL = re.compile(r"검토 담당자 [A-Z]+")


def _assignee_label(uid: str | None, role: str, names: dict[str, str]) -> str:
    if not uid:
        return UNASSIGNED_LABEL
    if role == access.GUEST:
        # Guest에게는 실제 이름을 보이지 않는다. 목록 화면과 글자를 맞추려고
        # names에 이미 가린 이름('검토 담당자 C')이 있으면 그것을 쓰고, 아니면 새로 가린다.
        given = names.get(uid, "")
        if _MASKED_LABEL.fullmatch(given):
            return given
        return masked_names([uid])[uid]
    return names.get(uid) or uid[:8]


def case_header(
    state: dict | None,
    *,
    slice_count: int,
    phase_count: int,
    role: str,
    names: dict[str, str],
    case_id: str | None = None,
) -> list[tuple[str, str]]:
    """머리글 (이름, 값) 목록.

    케이스 · 상태 · 검사 구분 · 영상 · 담당 · 최근 변경(있을 때만) 순서.
    state가 없으면 아직 Firestore에 기록이 없는 케이스로 보고 '접수'로 보인다.
    case_id를 주면 state보다 먼저 쓴다. (state가 None일 때 케이스 이름을 보이려고)
    """
    state = state or {}
    names = names or {}
    status = state.get("status") or RECEIVED
    exam_type = (state.get("exam_type") or "").strip() or DEFAULT_EXAM_TYPE

    rows = [
        ("케이스", case_id or state.get("case_id") or "-"),
        ("상태", STATUS_LABELS.get(status, status)),
        ("검사 구분", exam_type),
        ("영상", f"단면 {slice_count} × 위상 {phase_count}"),
        ("담당", _assignee_label(state.get("assignee"), role, names)),
    ]
    updated = format_kst(state.get("updated_at"))
    if updated:
        rows.append(("최근 변경", updated))
    return rows
