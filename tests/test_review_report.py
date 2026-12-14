"""review_report.py 테스트 — 저장소 맨 위 폴더에서: python -m pytest tests/test_review_report.py -v"""

from datetime import datetime, timedelta, timezone

from src.review.review_memo import create_memo, edit_memo
from src.review.review_quick import quick_save
from src.review.review_report import DISCLAIMER, build_report, report_to_markdown
from src.review.review_status import ADMIN, REVIEWER, apply_action

T0 = datetime(2026, 11, 30, 1, 0, tzinfo=timezone.utc)


def at(minutes):
    return T0 + timedelta(minutes=minutes)


def run_scenario():
    """배정 → (자동)검토 시작 + 메모 → 메모 수정 → 보완 요청 → 재제출 → 메모 → 완료"""
    case = {"case_id": "SC-HF-I-01", "status": "received", "assignee": None}
    history, memos = [], []

    r = apply_action(case, "assign", "admin1", ADMIN, assignee="rev1", now=at(0))
    case = {**case, "status": r.new_status, "assignee": r.assignee}
    history.append(r.history_entry)

    viewing = {"record_id": "p1", "case_id": "SC-HF-I-01", "frame": "IM-0001-0001",
               "algorithm": "clahe", "params": {"clip_limit": 2.0}}
    q = quick_save(case, "rev1", REVIEWER, "윤곽 일부 불일치", viewing=viewing, now=at(2))
    case, memos, history = q.case, memos + [q.memo], history + q.history

    memos[0] = edit_memo(case, memos[0], "rev1", REVIEWER, "윤곽 일부 불일치, 확인 필요", now=at(3))

    r = apply_action(case, "request_revision", "rev1", REVIEWER, reason="영상 흐림", now=at(4))
    case = {**case, "status": r.new_status}
    history.append(r.history_entry)
    r = apply_action(case, "resubmit", "reg1", "registrar", now=at(10))
    case = {**case, "status": r.new_status}
    history.append(r.history_entry)

    viewing2 = {**viewing, "record_id": "p2", "frame": "IM-0001-0005", "algorithm": "canny",
                "params": {"low": 50, "high": 150}}
    q = quick_save(case, "rev1", REVIEWER, "재촬영 영상 확인 완료", viewing=viewing2,
                   complete=True, now=at(15))
    case, memos, history = q.case, memos + [q.memo], history + q.history
    return case, memos, history


def test_report_summary_fields():
    case, memos, history = run_scenario()
    rep = build_report(case, memos, history, generated_by="admin1", now=at(20))
    assert rep["status"] == "완료" and rep["assignee"] == "rev1"
    assert rep["memo_count"] == 2 and rep["linked_memo_count"] == 2 and rep["edited_memo_count"] == 1
    assert rep["algorithms"] == {"CLAHE": 1, "Canny Edge": 1}
    assert rep["images"] == ["IM-0001-0001", "IM-0001-0005"]
    assert rep["reasons"][0]["reason"] == "영상 흐림"
    assert rep["review_time"] == "13분 0초"  # 마지막 검토 시작(재제출 10분 무시, 자동 시작 2분) ~ 완료 15분
    assert rep["disclaimer"] == DISCLAIMER


def test_timeline_order_and_auto_flag():
    case, memos, history = run_scenario()
    rep = build_report(case, memos, history, generated_by="admin1")
    assert [t["action"] for t in rep["timeline"]] == [
        "담당자 배정", "검토 시작", "보완 요청", "보완 후 재제출", "검토 완료"]
    assert rep["timeline"][1]["auto"] is True


def test_other_case_records_excluded():
    case, memos, history = run_scenario()
    other_memo = {**memos[0], "case_id": "SC-999", "memo_id": "x"}
    other_hist = {**history[0], "case_id": "SC-999"}
    rep = build_report(case, memos + [other_memo], history + [other_hist], generated_by="a")
    assert rep["memo_count"] == 2 and len(rep["timeline"]) == 5


def test_empty_case_report():
    case = {"case_id": "SC-002", "status": "received", "assignee": None}
    rep = build_report(case, [], [], generated_by="admin1")
    assert rep["memo_count"] == 0 and rep["review_time"] is None and rep["algorithms"] == {}
    md = report_to_markdown(rep)
    assert "메모 없음" in md and "원본만 검토" in md


def test_markdown_contains_key_lines():
    case, memos, history = run_scenario()
    md = report_to_markdown(build_report(case, memos, history, generated_by="admin1", now=at(20)))
    assert md.startswith("# 검토 요약 리포트 · SC-HF-I-01")
    assert DISCLAIMER in md
    assert "CLAHE (clip_limit=2.0) · IM-0001-0001" in md
    assert "(수정 1회)" in md and "영상 흐림" in md and "(자동)" in md


def test_inputs_not_modified():
    case, memos, history = run_scenario()
    before = [dict(m) for m in memos]
    build_report(case, memos, history, generated_by="admin1")
    assert memos == before


def test_after_completion_memo_marked_in_report():
    case, memos, history = run_scenario()
    # 2026-12-14부터 완료 후에는 메모를 쓸 수 없다. 예전에 완료 후 쓴 기록이 리포트에 계속 표시되는지만 확인한다.
    extra = create_memo({**case, "status": "in_review"}, "rev1", REVIEWER, "완료 후 다시 보니 추가 소견", now=at(30))
    extra["after_completion"] = True
    rep = build_report(case, memos + [extra], history, generated_by="admin1")
    assert rep["after_completion_count"] == 1
    assert "[완료 후 추가]" in report_to_markdown(rep)
