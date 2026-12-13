"""케이스 화면 이벤트 처리 (Firebase 없이, 순수 Python)."""

import pytest

import src.review.review_page as review_page
from src.backend.review_store import Change, MemoryReviewStore
from src.review.review_memo import MemoError, check_delete_memo
from src.ui.components import case_events

CASE = {"case_id": "c1", "status": "in_review", "assignee": "rev1"}


@pytest.fixture
def env(monkeypatch):
    store = MemoryReviewStore()
    store.apply("c1", "rev1", lambda c: Change("in_review", "rev1", memos=[
        {"memo_id": "m1", "case_id": "c1", "text": "a", "by": "rev1", "at": "2026-12-10T03:00:00+00:00", "edits": [], "processing": None}]))
    monkeypatch.setattr(review_page, "get_store", lambda: store)
    roles = {"rev1": "reviewer", "rev2": "reviewer", "admin1": "admin", "reg1": "registrar"}

    def check(uid, *allowed):
        if roles.get(uid) not in allowed:
            raise review_page.AccessDenied("권한 없음")

    monkeypatch.setattr(review_page, "check_role", check)
    return store


def ctx(uid="rev1", role="reviewer"):
    return {"uid": uid, "role": role, "case_id": "c1", "case_ids": ["c1", "c2"], "positions": {}, "next_case": "c2"}


def ev(i, t, **p):
    return {"id": i, "type": t, "payload": p}


def test_same_event_id_is_handled_once(env):
    state = {}
    assert case_events.handle(ev("a", "memo_save", text="새 메모"), ctx(), state)
    assert not case_events.handle(ev("a", "memo_save", text="새 메모"), ctx(), state)
    assert len(env.memos) == 2


def test_delete_only_by_author(env):
    state = {}
    case_events.handle(ev("1", "memo_delete", memo_id="m1"), ctx("rev2"), state)
    assert len(env.memos) == 1 and state["review_msg"][0] == "error"
    case_events.handle(ev("2", "memo_delete", memo_id="m1"), ctx("rev1"), state)
    assert env.memos == []


def test_delete_blocked_when_role_changed_on_server(env):
    state = {}
    case_events.handle(ev("1", "memo_delete", memo_id="m1"), ctx("rev1", "registrar"), state)
    assert len(env.memos) == 1


def test_check_delete_rules():
    memo = {"case_id": "c1", "by": "rev1"}
    check_delete_memo(CASE, memo, "rev1", "reviewer")
    with pytest.raises(MemoError):
        check_delete_memo(CASE, memo, "rev2", "reviewer")
    with pytest.raises(MemoError):
        check_delete_memo({**CASE, "status": "revision"}, memo, "rev1", "reviewer")


def test_open_case_only_from_allowed_list_and_complete_moves_next(env):
    state = {}
    assert not case_events.handle(ev("1", "open_case", case_id="zzz"), ctx(), state)
    assert case_events.handle(ev("2", "open_case", case_id="c2"), ctx(), state)
    assert state["case_pick"] == "c2" and state["case_step"] == 2
    case_events.handle(ev("3", "decide", action="complete"), ctx(), state)
    assert env.cases["c1"]["status"] == "completed" and state["case_pick"] == "c2"


# ── 3단계 검토 화면의 동작 ───────────────────────────────
def test_llm_check_is_kept_per_session_and_only_for_reviewer(env):
    state = {}
    case_events.handle(ev("1", "llm_check", key="c1|확인", on=True), ctx(), state)
    assert state[case_events.CHECKED_KEY] == {"c1|확인": True}
    case_events.handle(ev("2", "llm_check", key="c1|다른", on=True), ctx("admin1", "admin"), state)
    assert "c1|다른" not in state[case_events.CHECKED_KEY]


def test_public_toggle_only_by_assigned_reviewer(env):
    state = {}
    case_events.handle(ev("1", "public", on=True), ctx("rev2"), state)
    assert env.cases["c1"].get("public") is not True and state["review_msg"][0] == "error"
    case_events.handle(ev("2", "public", on=True), ctx("rev1"), state)
    assert env.cases["c1"]["public"] is True


def test_ai_verdict_saves_memo_with_dice_and_needs_reason(env):
    ai = {"result_id": "ai_c1_f", "case_id": "c1", "frame": "f", "model": "m", "task": "segmentation",
          "metrics": {"dice_lv_cavity": 0.9}}
    state = {case_events.AI_RESULT_KEY: ai}
    case_events.handle(ev("1", "ai_verdict", verdict="needs_fix", reason=""), ctx(), state)
    assert len(env.memos) == 1 and state["review_msg"][0] == "error"
    case_events.handle(ev("2", "ai_verdict", verdict="needs_fix", reason="경계가 안쪽"), ctx(), state)
    assert len(env.memos) == 2 and env.memos[-1]["ai"]["verdict"] == "needs_fix"
    # AI 결과가 다른 케이스 것이면 저장하지 않는다
    other = {case_events.AI_RESULT_KEY: {**ai, "case_id": "c9"}}
    case_events.handle(ev("3", "ai_verdict", verdict="approve", reason=""), ctx(), other)
    assert len(env.memos) == 2


def test_revision_send_needs_reason_and_closes_box(env):
    state = {case_events.REVISION_OPEN_KEY: True}
    case_events.handle(ev("1", "revision_send", reason=""), ctx(), state)
    assert env.cases["c1"]["status"] == "in_review" and state[case_events.REVISION_OPEN_KEY]
    case_events.handle(ev("2", "revision_send", reason="위상 3~6 흐림"), ctx(), state)
    assert env.cases["c1"]["status"] == "revision" and not state[case_events.REVISION_OPEN_KEY]


def test_admin_and_registrar_actions_are_checked_on_the_server(env):
    state = {}
    case_events.handle(ev("1", "admin", action="reassign", to="rev2"), ctx("rev1"), state)  # 검토 담당자는 못 한다
    assert env.cases["c1"]["assignee"] == "rev1"
    case_events.handle(ev("2", "admin", action="reassign", to="rev2"), ctx("admin1", "admin"), state)
    assert env.cases["c1"]["assignee"] == "rev2"
    assert not case_events.handle(ev("3", "admin", action="delete_everything"), ctx("admin1", "admin"), state)
    case_events.handle(ev("4", "memo_save", text="시작"), ctx("rev2"), state)  # 첫 메모로 검토 시작
    case_events.handle(ev("5", "revision_send", reason="x"), ctx("rev2"), state)
    assert env.cases["c1"]["status"] == "revision"
    case_events.handle(ev("6", "resubmit"), ctx("rev2"), state)  # 검토 담당자는 재제출을 못 한다
    assert env.cases["c1"]["status"] == "revision"
    case_events.handle(ev("7", "resubmit"), ctx("reg1", "registrar"), state)
    assert env.cases["c1"]["status"] == "in_review"


def test_nav_event_only_moves_to_allowed_pages(env):
    state = {}
    allowed = {"pages": ["내 업무", "케이스"], "role": "reviewer"}
    assert case_events.handle(ev("1", "nav", page="케이스"), allowed, state)
    assert state["nav_page"] == "케이스"
    assert not case_events.handle(ev("2", "nav", page="사용자"), allowed, state)  # 이 역할에 없는 메뉴
    assert state["nav_page"] == "케이스"
