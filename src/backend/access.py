"""역할별로 볼 수 있는 케이스의 범위 (docs/access-policy.md).

원칙: 검토가 끝나지 않은 케이스는 그 케이스를 맡은 사람(등록·관리 담당자와 담당 검토자)만
본다. Guest(로그인 없음)는 검토가 끝났고 **담당 검토자가 공개로 정한** 케이스만 본다.
실제 병원 자료라고 가정하면 검토가 끝났다는 것만으로 외부에 보여 줄 수 없기 때문이다.

Firestore·Streamlit 없이 동작하는 순수 함수만 둔다. 화면에서 목록을 거를 때와,
영상을 읽거나 AI를 실행하기 직전에 다시 검사할 때 같은 함수를 쓴다.
"""

from __future__ import annotations

from collections.abc import Iterable

from src.backend import users

# 로그인 없이 둘러보는 사용자. Firestore users 컬렉션에 저장하는 역할은 아니다.
GUEST = "guest"

# cases.COMPLETED·IN_REVIEW와 같아야 한다. (cases가 이 모듈을 가져오므로 여기서 cases를 가져오지 않는다)
COMPLETED = "completed"
IN_REVIEW = "in_review"
# 공개 여부를 정할 수 있는 상태: 검토 중에 미리 정하거나, 끝낸 뒤 바꾼다
_PUBLIC_EDITABLE = frozenset({IN_REVIEW, COMPLETED})

# 상태와 관계없이 모든 케이스를 보는 역할
_SEE_ALL = frozenset({users.ADMIN, users.REGISTRAR})


def can_view_case(case: dict | None, uid: str | None, role: str | None) -> bool:
    """이 사용자가 케이스의 영상·결과·메모를 볼 수 있는지.

    case: 상태(status)와 담당 검토자(assignee)가 들어 있는 dict.
          Firestore에 아직 없는 케이스는 None이나 상태 없는 dict로 넘기며, '접수'로 본다.
    """
    if role in _SEE_ALL:
        return True
    case = case or {}
    if case.get("status") == COMPLETED:
        if role == GUEST:
            return case.get("public") is True
        return role == users.REVIEWER
    if role == users.REVIEWER:
        return uid is not None and case.get("assignee") == uid
    return False


def can_set_public(case: dict | None, uid: str | None, role: str | None) -> bool:
    """Guest 공개 여부를 정할 수 있는지. 그 케이스의 담당 검토자만, 검토 중이거나 완료일 때."""
    case = case or {}
    return (
        role == users.REVIEWER
        and uid is not None
        and case.get("assignee") == uid
        and case.get("status") in _PUBLIC_EDITABLE
    )


def visible_cases(cases: Iterable[dict], uid: str | None, role: str | None) -> list[dict]:
    """볼 수 있는 케이스만 원래 순서대로 남긴다."""
    return [case for case in cases if can_view_case(case, uid, role)]


def require_view(case: dict | None, uid: str | None, role: str | None) -> None:
    """볼 수 없으면 PermissionDenied. 있는지 여부도 알려주지 않도록 같은 문구를 쓴다."""
    if not can_view_case(case, uid, role):
        raise users.PermissionDenied("이 케이스를 볼 권한이 없습니다.")
