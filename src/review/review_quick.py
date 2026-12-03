"""원클릭 검토 (특화 기능 후보)

기존 방식: 검토 시작 클릭 → 처리 결과 직접 선택 → 메모 작성 → 저장 → 검토 완료 클릭
간소화:    메모 작성 → [저장] 또는 [저장하고 완료] 한 번

- 배정된 케이스에 담당 검토자가 첫 메모를 저장하면 자동으로 '검토 중'으로 전환 (이력에 기록)
- 지금 화면에 띄운 처리 결과(viewing)를 메모에 자동 연결
- '저장하고 완료'는 메모 저장과 검토 완료를 한 번에 처리
- 중간에 하나라도 실패하면 아무것도 반영하지 않음 (상태·메모·이력이 어긋나지 않게)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .review_memo import create_memo
from .review_status import ASSIGNED, REVIEWER, apply_action

QUICK_PHRASES = [
    "좌심실 윤곽 정합 양호",
    "윤곽 일부 불일치, 확인 필요",
    "영상 노이즈로 경계 불분명",
    "수축기·이완기 프레임 확인 완료",
    "보완 촬영 필요",
]


@dataclass
class QuickResult:
    case: dict                      # 갱신된 케이스 (status, assignee)
    memo: dict                      # 새 메모
    history: list = field(default_factory=list)  # 이번에 생긴 상태 변경 기록들
    steps_saved: int = 0            # 기존 방식 대비 줄어든 클릭 수 (자동 처리된 단계)


def quick_save(
    case: dict,
    user_uid: str,
    user_role: str,
    text: str,
    *,
    viewing: dict | None = None,
    complete: bool = False,
    now: datetime | None = None,
) -> QuickResult:
    """메모 저장 한 번으로 필요한 상태 변경까지 처리한다.

    실패하면 TransitionError 또는 MemoError를 던지고, 원본 case는 바꾸지 않는다.
    """
    current = dict(case)
    history = []
    steps_saved = 0

    # 1) 배정 상태면 자동으로 검토 시작
    if (current.get("status") == ASSIGNED and user_role == REVIEWER
            and current.get("assignee") == user_uid):
        r = apply_action(current, "start", user_uid, user_role, now=now)
        current = {**current, "status": r.new_status}
        history.append({**r.history_entry, "auto": True})
        steps_saved += 1

    # 2) 메모 작성 (보고 있는 처리 결과 자동 연결)
    memo = create_memo(current, user_uid, user_role, text, processing_record=viewing, now=now)
    if viewing is not None:
        steps_saved += 1  # 처리 결과를 직접 고르는 단계 생략

    # 3) 저장하고 완료
    if complete:
        r = apply_action(current, "complete", user_uid, user_role, now=now)
        current = {**current, "status": r.new_status}
        history.append(r.history_entry)
        steps_saved += 1

    return QuickResult(current, memo, history, steps_saved)
