"""역할별 업무 목록과 상태 집계.

새 화면(작업 화면 왼쪽 목록, 대시보드, 배정 보드)이 쓰는 순수 함수다.
입력은 ReviewStore.get_cases()가 돌려주는 케이스 상태 목록
({"case_id", "status", "assignee"})이고, 먼저 access.visible_cases()로
볼 수 있는 케이스만 남긴 뒤 묶는다. 그래서 어느 함수를 써도 접근 범위
(docs/access-policy.md)를 넘는 케이스는 나오지 않는다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from src.backend import access, users
from src.backend.cases import ASSIGNED, COMPLETED, IN_REVIEW, RECEIVED, REVISION, STATUSES

# 역할별 목록 묶음: (키, 화면 제목, 포함할 상태, 내 케이스만?)
# 순서가 화면에 보이는 순서다. 할 일이 먼저 온다.
_GROUPS = {
    users.REVIEWER: (
        ("todo", "할 일", (ASSIGNED, IN_REVIEW), True),
        ("waiting", "보완 대기", (REVISION,), True),
        ("mine_done", "내가 완료", (COMPLETED,), True),
        ("shared", "다른 검토자가 완료", (COMPLETED,), False),
    ),
    users.ADMIN: (
        ("unassigned", "배정 필요", (RECEIVED,), False),
        ("revision", "보완 요청", (REVISION,), False),
        ("in_progress", "검토 진행 중", (ASSIGNED, IN_REVIEW), False),
        ("done", "완료", (COMPLETED,), False),
    ),
    users.REGISTRAR: (
        ("revision", "보완 후 재제출 필요", (REVISION,), False),
        ("in_progress", "접수·검토 진행 중", (RECEIVED, ASSIGNED, IN_REVIEW), False),
        ("done", "완료", (COMPLETED,), False),
    ),
    access.GUEST: (
        ("done", "검토가 끝난 케이스", (COMPLETED,), False),
    ),
}


def _status(case: dict) -> str:
    # Firestore에 아직 문서가 없는 케이스는 '접수'로 본다 (review_store._state와 같음)
    return case.get("status") or RECEIVED


def build_worklist(cases: Iterable[dict], uid: str | None, role: str | None) -> list[dict]:
    """역할에 맞게 묶은 업무 목록.

    Returns:
        [{"key": "todo", "title": "할 일", "cases": [...]}, ...]
        모든 묶음을 돌려준다 (비어 있어도). 화면은 빈 묶음을 숨길 수 있다.
        검토 담당자의 'shared'에는 내 케이스가 들어가지 않는다.
    """
    groups = _GROUPS.get(role)
    if groups is None:
        return []
    visible = access.visible_cases(cases, uid, role)
    result = []
    for key, title, statuses, mine_only in groups:
        picked = []
        for case in visible:
            if _status(case) not in statuses:
                continue
            mine = uid is not None and case.get("assignee") == uid
            if role == users.REVIEWER and mine != mine_only:
                continue
            picked.append(case)
        result.append({"key": key, "title": title, "cases": picked})
    return result


def status_counts(cases: Iterable[dict], uid: str | None, role: str | None) -> dict[str, int]:
    """볼 수 있는 케이스의 상태별 개수. 모든 상태 키를 0부터 채운다."""
    counts = Counter(_status(c) for c in access.visible_cases(cases, uid, role))
    return {status: counts.get(status, 0) for status in STATUSES}


def reviewer_load(cases: Iterable[dict], reviewer_uids: Iterable[str]) -> dict[str, int]:
    """검토자별 진행 중인 업무 수 (배정·검토 중·보완 요청). 배정 보드에서 쓴다.

    배정할 사람을 고를 때 보는 값이라 관리 담당자 화면에서만 쓴다.
    목록에 없는 사람에게 배정된 케이스는 세지 않는다.
    """
    load = {uid: 0 for uid in reviewer_uids}
    for case in cases:
        assignee = case.get("assignee")
        if assignee in load and _status(case) in (ASSIGNED, IN_REVIEW, REVISION):
            load[assignee] += 1
    return load


def masked_names(uids: Iterable[str | None]) -> dict[str, str]:
    """Guest에게 보여 줄 담당자 이름. 실제 이메일 대신 '검토 담당자 A, B, …'.

    같은 목록을 넣으면 항상 같은 이름이 나오도록 uid를 정렬해 글자를 매긴다.
    """
    unique = sorted({uid for uid in uids if uid})
    names = {}
    for index, uid in enumerate(unique):
        label = ""
        n = index
        while True:  # A..Z, AA, AB, ...
            label = chr(ord("A") + n % 26) + label
            n = n // 26 - 1
            if n < 0:
                break
        names[uid] = f"검토 담당자 {label}"
    return names
