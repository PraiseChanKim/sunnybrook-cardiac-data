"""AI 결과 검토 테스트 — 저장소 맨 위 폴더에서: python -m pytest tests/test_review_ai.py -v"""

from datetime import datetime, timezone

import pytest

from src.review.review_ai import (
    APPROVE, NEEDS_FIX, REJECT, ai_summary, describe_ai, save_ai_review,
)
from src.review.review_memo import MemoError
from src.review.review_report import build_report, report_to_markdown
from src.review.review_status import ADMIN, REVIEWER, TransitionError

T = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
AI = {"result_id": "ai_1", "case_id": "SC-001", "frame": "IM-0001-0001",
      "model": "MONAI ventricular_short_axis_3label", "task": "segmentation",
      "metrics": {"dice_lv": 0.912, "lv_area_mm2": 1234}}


def case(status="assigned", assignee="rev1"):
    return {"case_id": "SC-001", "status": status, "assignee": assignee}


def test_approve_without_comment_auto_starts_review():
    r = save_ai_review(case(), "rev1", REVIEWER, APPROVE, "", AI, now=T)
    assert r.case["status"] == "in_review"
    assert r.memo["ai"]["verdict"] == APPROVE and r.memo["ai"]["metrics"]["dice_lv"] == 0.912
    assert r.memo["text"].startswith("[AI 승인]")


@pytest.mark.parametrize("verdict", [NEEDS_FIX, REJECT])
def test_needs_fix_and_reject_require_reason(verdict):
    with pytest.raises(MemoError, match="이유"):
        save_ai_review(case(), "rev1", REVIEWER, verdict, "  ", AI)
    r = save_ai_review(case(), "rev1", REVIEWER, verdict, "심근 경계가 안쪽으로 밀림", AI)
    assert r.memo["ai"]["verdict"] == verdict


@pytest.mark.parametrize("bad, msg", [
    ({**AI, "case_id": "SC-999"}, "다른 케이스"),
    ({**AI, "model": ""}, "형식"),
    ({**AI, "metrics": {"dice": "0.9"}}, "숫자"),
    ({**AI, "metrics": {"dice": True}}, "숫자"),
])
def test_invalid_ai_result_rejected_before_saving(bad, msg):
    c = case()
    with pytest.raises(MemoError, match=msg):
        save_ai_review(c, "rev1", REVIEWER, APPROVE, "", bad)
    assert c["status"] == "assigned"  # 아무것도 바뀌지 않음


def test_unknown_verdict_and_wrong_people():
    with pytest.raises(MemoError, match="판정을 선택"):
        save_ai_review(case(), "rev1", REVIEWER, None, "", AI)
    with pytest.raises((MemoError, TransitionError)):
        save_ai_review(case(), "rev2", REVIEWER, APPROVE, "", AI)  # 다른 검토자
    with pytest.raises((MemoError, TransitionError)):
        save_ai_review(case(), "admin1", ADMIN, APPROVE, "", AI)


def test_completed_case_cannot_get_new_ai_review_until_reopened():
    # 2026-12-14: 완료된 케이스는 읽기 전용이다. 고치려면 재검토(reopen)로 다시 열어야 한다.
    with pytest.raises((MemoError, TransitionError)):
        save_ai_review(case("completed"), "rev1", REVIEWER, REJECT, "다시 보니 경계 오류", AI)


def test_describe_and_summary_and_report():
    c = case()
    a = save_ai_review(c, "rev1", REVIEWER, APPROVE, "", AI, now=T)
    c = a.case
    b = save_ai_review(c, "rev1", REVIEWER, NEEDS_FIX, "근육 일부 누락",
                       {**AI, "frame": "IM-0001-0005", "metrics": {"dice_lv": 0.70}}, now=T)
    memos = [a.memo, b.memo]
    assert describe_ai(a.memo) == ("AI 승인 · MONAI ventricular_short_axis_3label (분할)"
                                   " · dice_lv=0.912, lv_area_mm2=1.23e+03")
    s = ai_summary(memos)
    assert s["counts"] == {"승인": 1, "수정 필요": 1, "거절": 0}
    assert s["metric_means"]["dice_lv"] == pytest.approx(0.806)
    assert s["issues"][0]["frame"] == "IM-0001-0005"
    md = report_to_markdown(build_report(b.case, memos, a.history + b.history, generated_by="rev1"))
    assert "## AI 분할 결과 판정" in md and "수정 필요 · IM-0001-0005" in md
