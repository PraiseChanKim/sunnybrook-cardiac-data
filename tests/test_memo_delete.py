"""메모 삭제 (백엔드): 작성자만, 쓸 수 있는 케이스에서만."""

import pytest

from src.backend.review_store import Change, MemoryReviewStore, ReviewStoreError
from src.review.review_memo import MemoError, check_delete_memo


def make():
    store = MemoryReviewStore()
    store.apply("c1", "rev1", lambda c: Change("in_review", "rev1", memos=[
        {"memo_id": "m1", "case_id": "c1", "text": "a", "by": "rev1", "at": "2026-12-10T03:00:00+00:00",
         "edits": [], "processing": None}]))
    return store


def test_author_deletes_memo():
    store = make()
    store.delete_memo("c1", "m1", lambda case, memo: check_delete_memo(case, memo, "rev1", "reviewer"))
    assert store.memos == []


def test_other_user_cannot_delete():
    store = make()
    with pytest.raises(MemoError):
        store.delete_memo("c1", "m1", lambda case, memo: check_delete_memo(case, memo, "rev2", "reviewer"))
    assert len(store.memos) == 1


def test_missing_memo():
    with pytest.raises(ReviewStoreError):
        make().delete_memo("c1", "zzz", lambda case, memo: None)


def test_delete_leaves_a_history_line_that_guest_does_not_see():
    from src.backend import case_timeline

    store = make()
    store.delete_memo("c1", "m1", lambda case, memo: check_delete_memo(case, memo, "rev1", "reviewer"),
                      "rev1", "reviewer")
    entry = store.history[-1]
    assert entry["action"] == "memo_delete" and entry["by"] == "rev1" and entry["memo_id"] == "m1"
    assert entry["from_status"] == entry["to_status"] == "in_review"  # 상태는 그대로
    rows = case_timeline.timeline(store.history, {}, mask=False)
    assert rows[0]["action_label"] == "메모 삭제"
    assert all(r["action_label"] != "메모 삭제" for r in case_timeline.timeline(store.history, {}, mask=True))


def test_failed_delete_leaves_no_history():
    store = make()
    with pytest.raises(MemoError):
        store.delete_memo("c1", "m1", lambda case, memo: check_delete_memo(case, memo, "rev2", "reviewer"),
                          "rev2", "reviewer")
    assert not any(h["action"] == "memo_delete" for h in store.history)
