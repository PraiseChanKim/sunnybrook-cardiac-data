"""케이스 상태 변경 이력을 화면에 보여 줄 형태로 바꾸는 순수 함수.

입력은 ReviewStore.list_history()가 돌려주는 이력 목록이다.
    {"action", "from_status", "to_status", "by", "role", "assignee", "reason", "at"}

쓰임
- latest_revision_request: 등록 담당자가 '왜 보완 요청을 받았는지' 보게 한다.
  (지금은 그 사유가 등록 담당자가 열 수 없는 검토 화면에만 있다)
- timeline: 케이스 화면의 진행 이력 표.

Guest(mask=True) 처리
- 검토 담당자는 worklist.masked_names로 '검토 담당자 A, B, …'로 바꾼다.
  글자는 이 이력에 나온 검토 담당자끼리만 매기므로, 다른 화면의 글자와 다를 수 있다.
- 관리·등록 담당자는 이름 대신 역할 이름('관리 담당자', '등록 담당자')만 보인다.
- 사유는 모두 비운다. 자유롭게 쓴 글이라 이름·소견이 들어 있을 수 있기 때문이다.
mask=False이면 사유가 있는 모든 동작(보완 요청, 재검토, 담당자 변경 등)의 사유를 보여 준다.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.backend import users
from src.backend.worklist import masked_names
from src.review.review_status import ACTION_LABELS, STATUS_LABELS

# 상태는 그대로 두고 남기는 기록 (review_store.set_public)
# 상태는 그대로 두고 남기는 기록 (review_store.set_public, delete_memo)
EXTRA_ACTION_LABELS = {"publish": "Guest 공개", "unpublish": "공개 해제", "memo_delete": "메모 삭제"}

KST = timezone(timedelta(hours=9))

# Guest에게 이름 대신 보여 줄 역할 이름
ROLE_LABELS = {
    users.REGISTRAR: "등록 담당자",
    users.REVIEWER: "검토 담당자",
    users.ADMIN: "관리 담당자",
}


def _sorted(history: list[dict]) -> list[dict]:
    """at(ISO 문자열) 오름차순. at이 없는 기록은 맨 앞(가장 오래된 것)으로 본다."""
    return sorted(history or [], key=lambda h: h.get("at") or "")


def latest_revision_request(history: list[dict]) -> dict | None:
    """아직 처리되지 않은 가장 최근 보완 요청 {"reason", "by", "at"}.

    보완 요청 뒤에 재제출(resubmit)이 있었으면 이미 처리된 것이므로 None.
    """
    latest = None
    for entry in _sorted(history):
        action = entry.get("action")
        if action == "request_revision":
            latest = entry
        elif action == "resubmit" and latest is not None:
            latest = None
    if latest is None:
        return None
    return {"reason": latest.get("reason", ""), "by": latest.get("by"), "at": latest.get("at")}


def format_kst(iso: str | None) -> str:
    """ISO 시각을 한국 시간 'YYYY-MM-DD HH:MM'으로. 비었거나 읽을 수 없으면 빈 문자열/원문."""
    if not iso:
        return ""
    try:
        moment = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return str(iso)
    if moment.tzinfo is None:  # 저장소는 UTC로 쓰므로 시간대가 없으면 UTC로 본다
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(KST).strftime("%Y-%m-%d %H:%M")


def _short(uid: str | None) -> str:
    return (uid or "")[:8]


def timeline(history: list[dict], names: dict[str, str], *, mask: bool = False) -> list[dict]:
    """최신 기록이 위로 오는 이력 표 행 목록.

    각 행: {"at", "action_label", "from_label", "to_label", "who", "assignee", "reason"}
    - at: 한국 시간 'YYYY-MM-DD HH:MM'
    - who: 동작한 사람, assignee: 그 동작 뒤의 담당 검토자 (배정·담당자 변경 때 확인용)
    names: uid -> 화면 이름. mask=True(Guest)이면 쓰지 않는다. (모듈 설명 참고)
    """
    entries = _sorted(history)
    names = names or {}

    if mask:
        reviewer_uids = [e.get("assignee") for e in entries]
        reviewer_uids += [e.get("by") for e in entries if e.get("role") == users.REVIEWER]
        masked = masked_names(reviewer_uids)

    def person(uid: str | None, role: str | None) -> str:
        if not uid:
            return ""
        if mask:
            return masked.get(uid) or ROLE_LABELS.get(role, "담당자")
        return names.get(uid) or _short(uid)

    rows = []
    for entry in reversed(entries):
        action = entry.get("action", "")
        if mask and action == "memo_delete":
            continue  # 지운 메모는 담당자끼리의 기록이라 Guest에게는 보이지 않는다
        from_status = entry.get("from_status")
        to_status = entry.get("to_status")
        rows.append({
            "at": format_kst(entry.get("at")),
            "action_label": ACTION_LABELS.get(action) or EXTRA_ACTION_LABELS.get(action, action),
            "from_label": STATUS_LABELS.get(from_status, from_status or ""),
            "to_label": STATUS_LABELS.get(to_status, to_status or ""),
            "who": person(entry.get("by"), entry.get("role")),
            "assignee": person(entry.get("assignee"), users.REVIEWER),
            "reason": "" if mask else (entry.get("reason") or "").strip(),
        })
    return rows
