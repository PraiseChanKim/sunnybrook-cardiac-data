"""완료된 케이스는 읽기 전용이다 (2026-12-14 정책). 메모는 검토 중인 케이스의 담당 검토자만 쓴다."""

import pytest

from src.review.review_memo import (
    MemoError, can_write_memo, check_delete_memo, create_memo, edit_memo,
)
from src.review.review_status import ADMIN, REGISTRAR, REVIEWER


def case(status="in_review", assignee="rev1"):
    return {"case_id": "C1", "status": status, "assignee": assignee}


def test_assigned_reviewer_writes_only_while_in_review():
    assert can_write_memo(case("in_review"), "rev1", REVIEWER)
    for status in ("received", "assigned", "revision", "completed"):
        assert not can_write_memo(case(status), "rev1", REVIEWER)


@pytest.mark.parametrize("uid,role", [("rev2", REVIEWER), ("admin1", ADMIN), ("reg1", REGISTRAR)])
def test_nobody_else_writes(uid, role):
    assert not can_write_memo(case("in_review"), uid, role)
    assert not can_write_memo(case("completed"), uid, role)


def test_completed_case_rejects_create_edit_and_delete():
    memo = create_memo(case("in_review"), "rev1", REVIEWER, "처음 소견")
    done = case("completed")
    with pytest.raises(MemoError):
        create_memo(done, "rev1", REVIEWER, "완료 뒤 소견")
    with pytest.raises(MemoError):
        edit_memo(done, memo, "rev1", REVIEWER, "고친 소견")
    with pytest.raises(MemoError):
        check_delete_memo(done, memo, "rev1", REVIEWER)


def test_reopened_case_allows_writing_again():
    memo = create_memo(case("in_review"), "rev1", REVIEWER, "처음 소견")
    # 완료 후 재검토로 다시 '검토 중'이 된 케이스
    assert edit_memo(case("in_review"), memo, "rev1", REVIEWER, "고친 소견")["text"] == "고친 소견"
