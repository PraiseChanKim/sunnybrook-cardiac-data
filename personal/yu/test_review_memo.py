"""review_memo.py 테스트 — 실행: pytest test_review_memo.py -v"""

from datetime import datetime, timezone

import pytest

from review_memo import (
    MAX_MEMO_LENGTH, MemoError,
    can_write_memo, create_memo, describe_processing, edit_memo, memos_for_case,
)
from review_status import ADMIN, ASSIGNED, COMPLETED, IN_REVIEW, REVIEWER

T1 = datetime(2026, 11, 24, 3, 0, tzinfo=timezone.utc)
T2 = datetime(2026, 11, 24, 4, 0, tzinfo=timezone.utc)


def make_case(status=IN_REVIEW, assignee="rev1", case_id="SC-001"):
    return {"case_id": case_id, "status": status, "assignee": assignee}


# imaging 파트와 맞출 처리 기록 형식 (가짜 데이터)
FAKE_RECORD = {
    "record_id": "proc_001",
    "case_id": "SC-001",
    "frame": 12,
    "algorithm": "clahe",
    "params": {"clip_limit": 2.0, "tile_size": 8},
    "by": "rev1",
    "at": "2026-11-24T12:00:00+09:00",
}


# ── 작성 ──────────────────────────────────────────────
def test_create_memo_basic():
    m = create_memo(make_case(), "rev1", REVIEWER, "  좌심실 윤곽 확인  ", now=T1)
    assert m["text"] == "좌심실 윤곽 확인"  # 앞뒤 공백 제거
    assert m["by"] == "rev1" and m["case_id"] == "SC-001"
    assert m["processing"] is None and m["edits"] == []
    assert m["after_completion"] is False


def test_create_memo_with_processing_record():
    m = create_memo(make_case(), "rev1", REVIEWER, "경계 선명", processing_record=FAKE_RECORD)
    assert m["processing"]["record_id"] == "proc_001"
    assert m["processing"]["params"] == {"clip_limit": 2.0, "tile_size": 8}


def test_processing_params_are_copied():
    """처리 기록 원본이 나중에 바뀌어도 메모에 남긴 설정값은 그대로"""
    record = {**FAKE_RECORD, "params": {"clip_limit": 2.0}}
    m = create_memo(make_case(), "rev1", REVIEWER, "메모", processing_record=record)
    record["params"]["clip_limit"] = 9.9
    assert m["processing"]["params"]["clip_limit"] == 2.0


@pytest.mark.parametrize("case, uid, role", [
    (make_case(status=ASSIGNED), "rev1", REVIEWER),   # 검토 시작 전
    (make_case(status=COMPLETED), "rev2", REVIEWER),  # 완료 후라도 다른 검토자
    (make_case(), "rev2", REVIEWER),                  # 다른 검토자
    (make_case(), "admin1", ADMIN),                   # 관리자
])
def test_create_memo_rejected(case, uid, role):
    with pytest.raises(MemoError, match="담당 검토자"):
        create_memo(case, uid, role, "메모")


@pytest.mark.parametrize("text", ["", "   ", None, "가" * (MAX_MEMO_LENGTH + 1)])
def test_invalid_text_rejected(text):
    with pytest.raises(MemoError):
        create_memo(make_case(), "rev1", REVIEWER, text)


def test_record_from_other_case_rejected():
    record = {**FAKE_RECORD, "case_id": "SC-999"}
    with pytest.raises(MemoError, match="다른 케이스"):
        create_memo(make_case(), "rev1", REVIEWER, "메모", processing_record=record)


def test_malformed_record_rejected():
    with pytest.raises(MemoError, match="형식"):
        create_memo(make_case(), "rev1", REVIEWER, "메모", processing_record={"case_id": "SC-001"})


# ── 수정 ──────────────────────────────────────────────
def test_edit_keeps_history():
    case = make_case()
    m = create_memo(case, "rev1", REVIEWER, "첫 메모", now=T1)
    m2 = edit_memo(case, m, "rev1", REVIEWER, "고친 메모", now=T2)
    assert m2["text"] == "고친 메모"
    assert m2["edits"] == [{"old_text": "첫 메모", "by": "rev1", "at": T2.isoformat(),
                            "after_completion": False}]
    assert m["text"] == "첫 메모" and m["edits"] == []  # 원본은 그대로


def test_edit_twice_accumulates():
    case = make_case()
    m = create_memo(case, "rev1", REVIEWER, "v1")
    m = edit_memo(case, m, "rev1", REVIEWER, "v2")
    m = edit_memo(case, m, "rev1", REVIEWER, "v3")
    assert [e["old_text"] for e in m["edits"]] == ["v1", "v2"]


def test_edit_rejected_cases():
    case = make_case()
    m = create_memo(case, "rev1", REVIEWER, "메모")
    with pytest.raises(MemoError, match="작성자"):
        edit_memo(make_case(assignee="rev2"), m, "rev2", REVIEWER, "남이 수정")
    with pytest.raises(MemoError, match="수정할 수 있습니다"):
        edit_memo(make_case(status=ASSIGNED), m, "rev1", REVIEWER, "검토 시작 전 수정")
    with pytest.raises(MemoError, match="변경된 내용"):
        edit_memo(case, m, "rev1", REVIEWER, "메모")
    with pytest.raises(MemoError, match="이 케이스"):
        edit_memo(make_case(case_id="SC-002"), m, "rev1", REVIEWER, "다른 케이스")


# ── 화면 보조 ─────────────────────────────────────────
def test_describe_processing():
    m = create_memo(make_case(), "rev1", REVIEWER, "메모", processing_record=FAKE_RECORD)
    assert describe_processing(m) == "CLAHE (clip_limit=2.0, tile_size=8) · 12번 프레임"
    plain = create_memo(make_case(), "rev1", REVIEWER, "메모")
    assert describe_processing(plain) == "원본 영상 기준"


def test_memos_for_case_sorted():
    case = make_case()
    late = create_memo(case, "rev1", REVIEWER, "나중", now=T2)
    early = create_memo(case, "rev1", REVIEWER, "먼저", now=T1)
    other = create_memo(make_case(case_id="SC-002"), "rev1", REVIEWER, "다른", now=T1)
    result = memos_for_case([late, other, early], "SC-001")
    assert [m["text"] for m in result] == ["먼저", "나중"]


# ── 완료 후 추가·수정 (허락 없이 가능, 기록에 표시) ─────────
def test_add_memo_after_completion_is_flagged():
    m = create_memo(make_case(status=COMPLETED), "rev1", REVIEWER, "다시 보니 추가 소견")
    assert m["after_completion"] is True


def test_edit_after_completion_is_flagged():
    m = create_memo(make_case(), "rev1", REVIEWER, "처음 소견")
    m2 = edit_memo(make_case(status=COMPLETED), m, "rev1", REVIEWER, "완료 후 고친 소견")
    assert m2["text"] == "완료 후 고친 소견"
    assert m2["edits"][-1]["after_completion"] is True and m2["edits"][-1]["old_text"] == "처음 소견"


def test_can_write_memo_rules():
    assert can_write_memo(make_case(), "rev1", REVIEWER)
    assert can_write_memo(make_case(status=COMPLETED), "rev1", REVIEWER)
    assert not can_write_memo(make_case(status=COMPLETED), "rev2", REVIEWER)
    assert not can_write_memo(make_case(status=COMPLETED), "admin1", ADMIN)
    assert not can_write_memo(make_case(status=ASSIGNED), "rev1", REVIEWER)
