import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from src.backend import analysis, cases, llm, users


def app():
    import numpy as np
    import streamlit as st

    from src.ui import ai_comment_view as view

    view._pixel_spacing = lambda path: (1.0, 1.0)
    labels = np.zeros((32, 32), np.uint8)
    labels[8:20, 8:20] = 1
    inner = np.array([[10, 8], [20, 8], [20, 19], [10, 19]])

    class User:
        uid = "u1"

    view.render_ai_comment(
        case_id="C1",
        frame="IM-1",
        dicom_file="unused",
        image=np.zeros((32, 32), np.uint8),
        ai_labels=labels,
        contours={"inner": inner} if st.session_state.get("expert", True) else {},
        user=User(),
        role=st.session_state.get("role", "reviewer"),
        frame_info={"slice": 3, "slice_count": 10, "phase": 1, "phase_count": 20, "phase_label": "ED"},
    )


OPINION = {
    "opinion": {
        "summary": "요약 문장",
        "structures": [{"name": "lv_cavity", "explanation": "부위 설명"}],
        "possibilities": [{"statement": "좁게 칠했을 수 있습니다.", "basis": "dice=0.8"}],
        "check_points": ["내강 경계"],
        "limitations": "한 장",
    },
    "instruction": llm.DEFAULT_INSTRUCTION,
    "model": "test-model",
    "requested_at": "2026-12-09T00:00:00+00:00",
}


@pytest.fixture
def backend(monkeypatch):
    state = {"saved": None, "calls": [], "error": None}

    def list_analyses(uid, case_id):
        if state["error"]:
            raise state["error"]
        return [state["saved"]] if state["saved"] else []

    def save_analysis(uid, case_id, **values):
        state["saved"] = {"record_id": "analysis_x", **values}
        return state["saved"]

    def get_or_create(uid, case_id, record_id, *, refresh=False):
        state["calls"].append(refresh)
        return OPINION

    monkeypatch.setattr(analysis, "list_analyses", list_analyses)
    monkeypatch.setattr(analysis, "save_analysis", save_analysis)
    monkeypatch.setattr(analysis, "list_opinions", lambda *a: [OPINION])
    monkeypatch.setattr(analysis, "get_or_create_opinion", get_or_create)
    return state


def run(**session):
    at = AppTest.from_function(app, default_timeout=30)
    for key, value in session.items():
        at.session_state[key] = value
    at.run()
    assert not at.exception, at.exception
    return at


def texts(elements):
    return " ".join(str(e.value) for e in elements)


def test_reviewer_creates_comment_and_sees_it(backend):
    at = run()
    assert backend["calls"] == []  # 버튼을 누르기 전에는 호출하지 않음
    at.button[0].click().run()

    assert not at.exception
    assert backend["calls"][0] is False
    payload = backend["saved"]["metrics"]
    assert payload["structures"]["lv_cavity"]["expert_available"] is True
    assert payload["frame"]["phase_label"] == "ED"  # 영상 대신 프레임 위치를 수치로
    assert "요약 문장" in texts(at.markdown) and "좁게 칠했을 수 있습니다" in texts(at.markdown)
    assert "진단이나 판정이 아니며" in texts(at.caption)
    assert "영상, 환자 정보는 보내지 않음" in texts(at.caption)


def test_old_format_comment_is_not_shown(backend, monkeypatch):
    # 예전 요청 문구(영상을 보내던 때)로 받은 코멘트는 보여주지 않는다
    at = run()
    at.button[0].click().run()
    monkeypatch.setattr(analysis, "list_opinions", lambda *a: [{**OPINION, "instruction": "old"}])
    at = run()
    assert at.button[0].label == "LLM 설명 받기"


def test_saved_comment_is_shown_without_calling(backend):
    at = run()
    at.button[0].click().run()
    backend["calls"].clear()

    at = run()
    assert "요약 문장" in texts(at.markdown)
    assert at.button[0].label == "코멘트 다시 생성"
    assert backend["calls"] == []


def test_frame_without_expert_contour_uses_ai_only(backend):
    at = run(expert=False)
    assert "AI 결과만 설명하는 부위" in texts(at.caption)
    at.button[0].click().run()
    entry = backend["saved"]["metrics"]["structures"]["lv_cavity"]
    assert entry["expert_available"] is False and entry["overlap"] == "none"


def test_non_reviewer_cannot_create(backend):
    at = run(role="admin")
    assert len(at.button) == 0
    assert "담당 검토자만" in texts(at.info)


@pytest.mark.parametrize(
    "error, message",
    [
        (users.PermissionDenied("x"), "담당 검토자"),
        (cases.CaseError("x"), "배정되지 않은"),
    ],
)
def test_no_access_shows_reason(backend, error, message):
    backend["error"] = error
    at = run()
    assert len(at.button) == 0
    assert message in texts(at.info)


def test_llm_failure_shows_message(backend, monkeypatch):
    def fail(*args, **kwargs):
        raise llm.LLMError("LLM 서버에 오류가 있습니다.")

    monkeypatch.setattr(analysis, "get_or_create_opinion", fail)
    at = run()
    at.button[0].click().run()
    assert not at.exception
    assert "LLM 서버" in texts(at.error)
