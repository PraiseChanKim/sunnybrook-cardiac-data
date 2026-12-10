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
    roles = {"rev1": "reviewer", "rev2": "reviewer"}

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
