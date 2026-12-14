"""검토 메모 기능 (review 파트)

Firebase·Streamlit 없이 동작하는 순수 함수 모듈입니다.
메모는 dict로 만들고, 백엔드(Firestore)에서는 돌려받은 dict를 그대로 저장하면 됩니다.

- 메모 작성: 검토 중인 케이스의 담당 검토자. 완료된 케이스는 읽기 전용이고, 고치려면 관리 담당자가
  '완료 후 재검토'(사유 필수, 이력에 남음)로 다시 연 뒤에 쓴다. (2026-12-14 변경: 병원 시스템처럼 확정 기록은
  재검토 절차 없이 바뀌지 않게 함. 예전에 완료 후 쓴 메모의 after_completion 표시는 리포트에 그대로 남는다)
- 메모 수정: 작성자 본인만, 이전 내용은 edits 목록에 남김
- 처리 기록 연결(선택): imaging 파트의 processing_record를 받으면
  algorithm·params·frame을 메모에 함께 저장 → "어떤 처리 결과를 보고 쓴 메모인지" 추적
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from .review_status import COMPLETED, REVIEWER, can_edit_memo

MAX_MEMO_LENGTH = 2000


def can_write_memo(case: dict, user_uid: str, user_role: str) -> bool:
    """메모 작성·수정·삭제 가능 여부: 검토 중인 케이스의 담당 검토자만.

    완료된 케이스는 읽기 전용이다. 완료 후 고치려면 재검토(reopen)로 '검토 중'으로 되돌려야 한다.
    """
    return can_edit_memo(case, user_uid, user_role)


class MemoError(Exception):
    """메모 작성·수정 실패. message는 화면에 그대로 보여줄 수 있는 한국어 안내."""


def _now_iso(now: datetime | None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat()


def _check_text(text: str) -> str:
    text = (text or "").strip()
    if not text:
        raise MemoError("메모 내용을 입력해야 합니다.")
    if len(text) > MAX_MEMO_LENGTH:
        raise MemoError(f"메모는 {MAX_MEMO_LENGTH}자까지 쓸 수 있습니다. (현재 {len(text)}자)")
    return text


def _processing_snapshot(case: dict, record: dict | None) -> dict | None:
    """처리 기록에서 메모에 남길 정보만 복사. 다른 케이스의 기록이면 거절."""
    if record is None:
        return None
    if "record_id" not in record or "algorithm" not in record:
        raise MemoError("처리 기록 형식이 올바르지 않습니다. (record_id, algorithm 필요)")
    if record.get("case_id") != case.get("case_id"):
        raise MemoError("다른 케이스의 처리 결과는 이 메모에 연결할 수 없습니다.")
    return {
        "record_id": record["record_id"],
        "algorithm": record["algorithm"],
        "params": dict(record.get("params", {})),
        "frame": record.get("frame"),
    }


def create_memo(
    case: dict,
    user_uid: str,
    user_role: str,
    text: str,
    *,
    processing_record: dict | None = None,
    now: datetime | None = None,
    memo_id: str | None = None,
) -> dict:
    """새 메모 dict를 만든다. 작성할 수 없으면 MemoError."""
    if not can_write_memo(case, user_uid, user_role):
        raise MemoError("검토 중인 케이스의 담당 검토자만 메모를 작성할 수 있습니다. 완료된 케이스는 재검토로 다시 열어야 합니다.")

    return {
        "memo_id": memo_id or f"memo_{uuid.uuid4().hex[:8]}",
        "case_id": case.get("case_id"),
        "text": _check_text(text),
        "by": user_uid,
        "at": _now_iso(now),
        "processing": _processing_snapshot(case, processing_record),
        "edits": [],  # 수정 이력: [{"old_text", "by", "at", "after_completion"}]
        "after_completion": case.get("status") == COMPLETED,  # 검토 완료 후 추가한 메모
    }


def edit_memo(
    case: dict,
    memo: dict,
    user_uid: str,
    user_role: str,
    new_text: str,
    *,
    now: datetime | None = None,
) -> dict:
    """메모를 수정한 새 dict를 돌려준다. (원본 memo는 바꾸지 않음)"""
    if memo.get("case_id") != case.get("case_id"):
        raise MemoError("이 케이스의 메모가 아닙니다.")
    if memo.get("by") != user_uid:
        raise MemoError("메모 작성자만 수정할 수 있습니다.")
    if not can_write_memo(case, user_uid, user_role):
        raise MemoError("검토 중인 케이스에서만 메모를 수정할 수 있습니다. 완료된 케이스는 재검토로 다시 열어야 합니다.")

    text = _check_text(new_text)
    if text == memo["text"]:
        raise MemoError("변경된 내용이 없습니다.")

    edited = dict(memo)
    edited["edits"] = list(memo.get("edits", [])) + [
        {"old_text": memo["text"], "by": user_uid, "at": _now_iso(now),
         "after_completion": case.get("status") == COMPLETED}
    ]
    edited["text"] = text
    edited["updated_at"] = _now_iso(now)
    return edited


def check_delete_memo(case: dict, memo: dict, user_uid: str, user_role: str) -> None:
    """메모를 지울 수 있는지 검사한다. 지울 수 없으면 MemoError. (수정과 같은 조건)"""
    # [han 수정 2026-12-10] 메모 삭제 추가: 작성자 본인만, 쓸 수 있는 케이스에서만
    if memo.get("case_id") != case.get("case_id"):
        raise MemoError("이 케이스의 메모가 아닙니다.")
    if memo.get("by") != user_uid:
        raise MemoError("메모 작성자만 지울 수 있습니다.")
    if not can_write_memo(case, user_uid, user_role):
        raise MemoError("검토 중인 케이스에서만 메모를 지울 수 있습니다. 완료된 케이스는 재검토로 다시 열어야 합니다.")


def describe_processing(memo: dict) -> str:
    """리포트·이력 화면용 한 줄 설명. 예: 'CLAHE (clip_limit=2.0, tile_size=8) · 12번 프레임'"""
    p = memo.get("processing")
    if not p:
        return "원본 영상 기준"
    names = {"clahe": "CLAHE", "gaussian_blur": "Gaussian Blur", "canny": "Canny Edge",
             "original": "원본"}  # [han 추가 2026-12-10] 원본도 프레임을 남긴다
    name = names.get(p["algorithm"], p["algorithm"])
    params = ", ".join(f"{k}={v}" for k, v in p.get("params", {}).items())
    text = f"{name} ({params})" if params else name
    frame = p.get("frame")
    if isinstance(frame, int):
        text += f" · {frame}번 프레임"
    elif frame:
        text += f" · {frame}"
    return text


def memos_for_case(memos: list[dict], case_id: str) -> list[dict]:
    """한 케이스의 메모를 작성 시간순으로."""
    return sorted((m for m in memos if m.get("case_id") == case_id), key=lambda m: m["at"])
