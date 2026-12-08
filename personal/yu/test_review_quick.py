"""review_quick.py 테스트 — 실행: pytest test_review_quick.py -v"""

import pytest

from review_memo import MemoError
from review_quick import quick_save
from review_status import (
    ADMIN, ASSIGNED, COMPLETED, IN_REVIEW, RECEIVED, REVIEWER, TransitionError,
)

VIEWING = {"record_id": "proc_001", "case_id": "SC-001", "frame": 12,
           "algorithm": "clahe", "params": {"clip_limit": 2.0}}


def make_case(status=ASSIGNED, assignee="rev1"):
    return {"case_id": "SC-001", "status": status, "assignee": assignee}


def test_auto_start_on_first_memo():
    r = quick_save(make_case(), "rev1", REVIEWER, "윤곽 양호")
    assert r.case["status"] == IN_REVIEW
    assert r.history[0]["action"] == "start" and r.history[0]["auto"] is True
    assert r.steps_saved == 1


def test_no_auto_start_when_already_in_review():
    r = quick_save(make_case(IN_REVIEW), "rev1", REVIEWER, "추가 메모")
    assert r.history == [] and r.case["status"] == IN_REVIEW


def test_viewing_record_linked_automatically():
    r = quick_save(make_case(), "rev1", REVIEWER, "경계 선명", viewing=VIEWING)
    assert r.memo["processing"]["record_id"] == "proc_001"
    assert r.steps_saved == 2


def test_save_and_complete_in_one_step():
    r = quick_save(make_case(), "rev1", REVIEWER, "확인 완료", viewing=VIEWING, complete=True)
    assert r.case["status"] == COMPLETED
    assert [h["action"] for h in r.history] == ["start", "complete"]
    assert r.steps_saved == 3


def test_original_case_unchanged():
    case = make_case()
    quick_save(case, "rev1", REVIEWER, "메모", complete=True)
    assert case["status"] == ASSIGNED


@pytest.mark.parametrize("case, uid, role", [
    (make_case(), "rev2", REVIEWER),            # 다른 검토자
    (make_case(), "admin1", ADMIN),             # 관리자
    (make_case(RECEIVED, None), "rev1", REVIEWER),  # 배정 전
])
def test_rejected_users_and_states(case, uid, role):
    with pytest.raises((MemoError, TransitionError)):
        quick_save(case, uid, role, "메모")


def test_empty_memo_rejected_without_auto_start_leak():
    """메모가 비어서 실패하면 자동 검토 시작도 반영되지 않아야 함"""
    case = make_case()
    with pytest.raises(MemoError):
        quick_save(case, "rev1", REVIEWER, "   ")
    assert case["status"] == ASSIGNED


def test_after_completion_memo_allowed_but_not_complete_again():
    r = quick_save(make_case(COMPLETED), "rev1", REVIEWER, "추가 소견")
    assert r.memo["after_completion"] is True and r.case["status"] == COMPLETED
    with pytest.raises(TransitionError):
        quick_save(make_case(COMPLETED), "rev1", REVIEWER, "추가 소견", complete=True)
