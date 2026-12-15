"""검토 상태 규칙의 '담당자 변경(reassign)' 테스트 (src/review/review_status.py)."""

from datetime import datetime, timezone

import pytest

from src.review.review_status import (
    ACTION_LABELS, ADMIN, ASSIGNED, COMPLETED, IN_REVIEW, RECEIVED, REGISTRAR, REVIEWER,
    REVISION, RULES, TransitionError, allowed_actions, apply_action,
)

NOW = datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc)


def make_case(status, assignee=None):
    return {"case_id": "MOCK-001", "status": status, "assignee": assignee}


@pytest.mark.parametrize("status", [ASSIGNED, IN_REVIEW])
def test_admin_reassigns_from_assigned_or_in_review(status):
    r = apply_action(make_case(status, "rev1"), "reassign", "admin1", ADMIN,
                     assignee="rev2", now=NOW)
    assert r.new_status == ASSIGNED  # 새 담당자는 '배정'부터 다시 시작
    assert r.assignee == "rev2"


def test_reassign_history_entry():
    r = apply_action(make_case(IN_REVIEW, "rev1"), "reassign", "admin1", ADMIN,
                     assignee="rev2", reason="  휴가  ", now=NOW)
    assert r.history_entry == {
        "action": "reassign",
        "from_status": IN_REVIEW,
        "to_status": ASSIGNED,
        "by": "admin1",
        "role": ADMIN,
        "assignee": "rev2",
        "reason": "휴가",
        "at": NOW.isoformat(),
    }


def test_reassign_reason_is_optional():
    r = apply_action(make_case(ASSIGNED, "rev1"), "reassign", "admin1", ADMIN, assignee="rev2")
    assert r.history_entry["reason"] == ""


def test_reassign_to_same_reviewer_is_rejected():
    with pytest.raises(TransitionError, match="같은 검토 담당자"):
        apply_action(make_case(ASSIGNED, "rev1"), "reassign", "admin1", ADMIN, assignee="rev1")


@pytest.mark.parametrize("assignee", [None, ""])
def test_reassign_needs_new_assignee(assignee):
    with pytest.raises(TransitionError, match="선택해야"):
        apply_action(make_case(IN_REVIEW, "rev1"), "reassign", "admin1", ADMIN,
                     assignee=assignee)


def test_reviewer_cannot_reassign():
    with pytest.raises(TransitionError, match="권한"):
        apply_action(make_case(IN_REVIEW, "rev1"), "reassign", "rev1", REVIEWER, assignee="rev2")


def test_registrar_can_assign_and_reassign():
    r = apply_action(make_case(RECEIVED), "assign", "reg1", REGISTRAR, assignee="rev1")
    assert r.new_status == ASSIGNED and r.assignee == "rev1"
    r = apply_action(make_case(IN_REVIEW, "rev1"), "reassign", "reg1", REGISTRAR, assignee="rev2")
    assert r.new_status == ASSIGNED and r.assignee == "rev2"


@pytest.mark.parametrize("status", [RECEIVED, REVISION, COMPLETED])
def test_reassign_not_allowed_from_other_states(status):
    with pytest.raises(TransitionError, match="배정·검토 중"):
        apply_action(make_case(status, "rev1"), "reassign", "admin1", ADMIN, assignee="rev2")


def test_allowed_actions_include_reassign_for_admin_only():
    assert allowed_actions(make_case(ASSIGNED, "rev1"), "admin1", ADMIN) == ["reassign"]
    assert allowed_actions(make_case(IN_REVIEW, "rev1"), "admin1", ADMIN) == ["reassign"]
    assert "reassign" not in allowed_actions(make_case(IN_REVIEW, "rev1"), "rev1", REVIEWER)
    assert allowed_actions(make_case(RECEIVED), "admin1", ADMIN) == ["assign"]
    assert allowed_actions(make_case(COMPLETED, "rev1"), "admin1", ADMIN) == ["reopen"]


def test_existing_rules_keep_single_start_state():
    # 다른 동작은 출발 상태가 하나뿐이고, 오류 문구도 예전과 같다
    assert all(not rule.also_from for name, rule in RULES.items() if name != "reassign")
    with pytest.raises(TransitionError, match=r"\('배정' 상태에서만 가능\)"):
        apply_action(make_case(RECEIVED), "start", "rev1", REVIEWER)
    assert ACTION_LABELS["reassign"] == "담당자 변경"
