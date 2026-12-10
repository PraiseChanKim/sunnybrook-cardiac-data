import uuid

import pytest
from google.api_core.exceptions import ServiceUnavailable

from src.backend import firebase_client
from src.backend.review_store import Change, ReviewStore, ReviewStoreError


def history(action):
    return {"action": action, "at": f"2026-12-09T00:00:0{len(action) % 10}+00:00"}


def assign(case):
    return Change("assigned", "rev", history=[history("assign")])


class FailingDB:
    def collection(self, name):
        raise ServiceUnavailable("down")


@pytest.mark.parametrize(
    "call",
    [
        lambda s: s.get_case("C1"),
        lambda s: s.get_cases(["C1"]),
        lambda s: s.list_memos("C1"),
        lambda s: s.get_names(),
        lambda s: s.apply("C1", "boss", assign),
    ],
)
def test_server_error_becomes_korean_message(call):
    with pytest.raises(ReviewStoreError, match="저장소"):
        call(ReviewStore(FailingDB()))


@pytest.mark.skipif(
    not firebase_client.SECRETS_PATH.exists(), reason="secrets.toml 없음"
)
def test_firestore_write_read_delete():
    store = ReviewStore()
    case_id = f"_pytest_{uuid.uuid4().hex[:8]}"
    db = firebase_client.get_db()
    case_ref = db.collection("cases").document(case_id)
    try:
        assert store.get_case(case_id)["status"] == "received"
        store.apply(case_id, "boss", assign)
        assert store.get_case(case_id) == {
            "case_id": case_id,
            "status": "assigned",
            "assignee": "rev",
        }

        memo = {"memo_id": "m1", "case_id": case_id, "text": "a", "at": "2026-12-09"}
        store.apply(
            case_id, "rev", lambda case: Change(case["status"], "rev", memos=[memo])
        )
        store.update_memo(case_id, "m1", lambda case, old: {**old, "text": "b"})
        assert [m["text"] for m in store.list_memos(case_id)] == ["b"]
        assert [h["action"] for h in store.list_history(case_id)] == ["assign"]

        # 규칙 검사에서 실패하면 아무것도 저장되지 않아야 한다.
        def fail(case):
            raise ValueError("rule")

        with pytest.raises(ValueError):
            store.apply(case_id, "rev", fail)
        assert len(store.list_history(case_id)) == 1
    finally:
        for name in ("memos", "history"):
            for snapshot in case_ref.collection(name).stream():
                snapshot.reference.delete()
        case_ref.delete()


def test_memory_store_public_toggle_keeps_flag_and_history():
    from src.backend.review_store import Change, MemoryReviewStore
    from src.backend.users import PermissionDenied

    store = MemoryReviewStore()
    store.apply("C1", "boss", lambda c: Change(status="completed", assignee="rev"))
    assert store.get_case("C1")["public"] is False  # 기본은 비공개

    with pytest.raises(PermissionDenied):
        store.set_public("C1", "other", "reviewer", True)
    store.set_public("C1", "rev", "reviewer", True)
    assert store.get_case("C1")["public"] is True
    assert store.list_history("C1")[-1]["action"] == "publish"

    # 상태가 바뀌어도(다시 열기) 공개 표시는 남지만, 완료가 아니면 Guest는 보지 못한다
    store.apply("C1", "boss", lambda c: Change(status="in_review", assignee="rev"))
    assert store.get_case("C1")["public"] is True
    with pytest.raises(ValueError):
        store.set_public("C1", "rev", "reviewer", "yes")


def test_public_toggle_in_viewer_saves_for_assigned_reviewer():
    from streamlit.testing.v1 import AppTest

    def app():
        import streamlit as st

        from src.backend.review_store import Change, MemoryReviewStore
        from src.ui import viewer_tools

        if "store" not in st.session_state:
            store = MemoryReviewStore()
            store.apply("C1", "boss", lambda c: Change(status="completed", assignee="rev"))
            st.session_state.store = store

        class User:
            uid = st.session_state.get("uid", "rev")

        store = st.session_state.store
        viewer_tools.render_public_toggle("C1", store.get_case("C1"), store=store,
                                          user=User(), role=st.session_state.get("role", "reviewer"))

    at = AppTest.from_function(app).run()
    at.toggle(key="public_C1").set_value(True).run()
    assert not at.exception
    assert at.session_state.store.get_case("C1")["public"] is True

    other = AppTest.from_function(app)
    other.session_state["uid"] = "other"
    other.run()
    assert len(other.toggle) == 0 and "비공개" in other.caption[0].value
