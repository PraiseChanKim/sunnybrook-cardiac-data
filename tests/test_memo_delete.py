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
