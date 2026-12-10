"""LLM 코멘트 아래 'AI 분할 결과 판정' 칸 테스트 — python -m pytest tests/test_ai_verdict.py -v

Firebase 없이 메모리 저장소를 끼워서, 검토자가 AI 결과를 판정하면 검토 메모로 저장되는지 확인한다.
"""

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

import src.review.review_page as review_page  # noqa: E402
from src.backend.review_store import Change, MemoryReviewStore  # noqa: E402
from src.review.review_status import ADMIN, apply_action  # noqa: E402


def app():
    import streamlit as st

    from src.review.review_page import render_ai_verdict

    class User:
        uid = st.session_state.get("uid", "rev1")

    metrics = {
        "lv_cavity": {"expert_available": True, "dice": 0.91, "ai_area_px": 100},
        "rv_cavity": {"expert_available": False, "ai_area_px": 40},
    }
    render_ai_verdict("SC-001", "IM-0001-0001", "ai_cine_mobileunetv2", metrics,
                      User(), st.session_state.get("role", "reviewer"))


@pytest.fixture
def memory(monkeypatch):
    store = MemoryReviewStore()

    def assign(case):
        r = apply_action(case, "assign", "admin1", ADMIN, assignee="rev1")
        return Change(r.new_status, r.assignee, history=[r.history_entry])

    store.apply("SC-001", "admin1", assign)
    monkeypatch.setattr(review_page, "get_store", lambda: store)
    monkeypatch.setattr(review_page, "check_role", lambda uid, *allowed: None)
    return store


def run(**state):
    at = AppTest.from_function(app, default_timeout=30)
    for k, v in state.items():
        at.session_state[k] = v
    at.run()
    assert not at.exception, at.exception
    return at


def test_reject_needs_reason_then_saves_memo_with_dice(memory):
    at = run()
    assert "dice_lv_cavity=0.91" in " ".join(c.value for c in at.caption)
    at.radio(key="review_ai_verdict").set_value("reject").run()
    at.button(key="ai_verdict_save").click().run()
    assert memory.memos == [] and any("이유" in e.value for e in at.error)

    at.text_area(key="review_ai_comment").set_value("심근 경계가 안쪽으로 밀림").run()
    at.button(key="ai_verdict_save").click().run()
    memo = memory.memos[0]
    assert memo["text"] == "[AI 거절] 심근 경계가 안쪽으로 밀림"
    assert memo["ai"]["verdict"] == "reject"
    assert memo["ai"]["metrics"] == {"dice_lv_cavity": 0.91}  # 윤곽 없는 우심실은 빠짐
    assert memory.get_case("SC-001")["status"] == "in_review"  # 자동으로 검토 시작


def test_approve_without_reason(memory):
    at = run()
    at.radio(key="review_ai_verdict").set_value("approve").run()
    at.button(key="ai_verdict_save").click().run()
    assert memory.memos[0]["ai"]["verdict"] == "approve"


def test_hidden_for_non_reviewer_and_locked_for_other_reviewer(memory):
    at = run(role="registrar", uid="reg1")
    assert not at.radio and not at.button
    at = run(uid="rev2")
    assert not at.radio and "담당 검토자" in " ".join(c.value for c in at.caption)
