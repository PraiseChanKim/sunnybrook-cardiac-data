"""AI 분할 탭과 성능 검증 탭의 'LLM 참고 코멘트' 칸을 화면에 보낼 값으로 만든다 (시안 renderLlm, llmPanel).

화면(JS)은 이 값을 그리기만 한다. 누가 무엇을 볼 수 있는지, 버튼을 보일지는 모두 여기(Python)에서 정한다.
LLM 호출과 저장은 ai_comment_view, llm_tab_view의 기존 함수가 한다. 여기서는 부르지 않는다.
"""

from __future__ import annotations

from typing import Callable

from google.api_core.exceptions import GoogleAPICallError

from src.backend import analysis, cases, llm, users
from src.backend.access import GUEST
from src.backend.firebase_client import FirebaseConfigError

DISCLAIMER = (
    "LLM은 영상을 보지 않고 수치 정보를 토대로 아래 답변을 작성합니다. "
    "진단이나 판정이 아니며, 판단은 검토자가 영상을 보고 합니다."
)
GUEST_TEXT = "LLM 코멘트는 담당 검토자와 관리 담당자만 볼 수 있습니다."
NO_VIEW = "이 케이스의 코멘트는 담당 검토자와 관리 담당자만 볼 수 있습니다."
UNASSIGNED_AI = "아직 배정되지 않은 케이스입니다. 담당 검토자를 배정한 뒤 사용할 수 있습니다."
UNASSIGNED_VAL = "아직 배정되지 않은 케이스입니다."
LOADING = "LLM 설명을 받는 중입니다…"
ONLY_REVIEWER = "설명 받기는 담당 검토자만 할 수 있습니다."
LOAD_FAILED = "저장된 코멘트를 불러오지 못했습니다."

LLM_ERRORS = (
    llm.LLMError,
    analysis.AnalysisError,
    cases.CaseError,
    users.UserError,
    FirebaseConfigError,
    ValueError,
)


def opinion_view(saved: dict | None) -> dict | None:
    """저장된 의견에서 화면에 보일 글만 (요약, 생각할 수 있는 것과 근거, 확인해 볼 것, 한계)."""
    if not saved:
        return None
    opinion = saved["opinion"]
    return {
        "summary": opinion.get("summary", ""),
        "poss": [[item["statement"], item["basis"]] for item in opinion.get("possibilities", [])],
        "points": [str(point) for point in opinion.get("check_points", [])],
        "limit": opinion.get("limitations", ""),
    }


def build(
    *,
    role: str,
    rows: list[dict],
    load_saved: Callable[[], dict | None],
    explanations: Callable[[dict], dict[str, str]],
    unassigned: str,
    pending: bool = False,
    error: str | None = None,
    ask: str,
    columns: str,
) -> dict:
    """칸 하나의 내용.

    rows: [{"id", "name", "num", "small": [..], "overlap": {"label", "level"} 또는 None}]
    load_saved: 같은 수치로 받아 둔 의견 (없으면 None). 권한이 없으면 PermissionDenied 등을 던진다.
    explanations: 저장된 의견 -> {행 id: 설명}
    ask: 버튼을 눌렀을 때 화면이 보낼 이벤트 이름
    columns: "ai"(부위, 수치, 겹침, 설명) 또는 "val"(항목, 수치, 설명)
    """
    base = {"disclaimer": DISCLAIMER, "columns": columns, "ask": ask}
    if role == GUEST:
        return {**base, "mode": "guest", "text": GUEST_TEXT}

    saved, note, can_ask = None, None, role == users.REVIEWER
    try:
        saved = load_saved()
    except users.PermissionDenied:
        note, can_ask = NO_VIEW, False
    except cases.CaseError:
        note, can_ask = unassigned, False
    except (*LLM_ERRORS, GoogleAPICallError):
        note = LOAD_FAILED

    names = explanations(saved) if saved else {}
    shown = [{**row, "txt": names.get(row["id"])} for row in rows]
    result = {**base, "mode": "table", "rows": shown, "after": None, "button": None, "hint": None}

    if note:
        result["after"] = {"kind": "note", "text": note}
    elif pending:
        result["after"] = {"kind": "note", "text": LOADING}
    elif error:
        result["after"] = {"kind": "note", "text": error}
    elif saved:
        result["after"] = {"kind": "text", **opinion_view(saved)}

    if can_ask:
        result["button"] = {"label": "다시 받기" if saved else "LLM 설명 받기"}
    elif role != users.REGISTRAR and note in (None, LOAD_FAILED) and not saved:
        # 관리 담당자 등 받은 설명이 없는데 받을 수 없는 경우
        result["hint"] = ONLY_REVIEWER
    return result


def can_ask(role: str) -> bool:
    return role == users.REVIEWER

