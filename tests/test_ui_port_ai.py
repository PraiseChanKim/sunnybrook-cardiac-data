"""케이스 2단계 'AI 분할', '성능 검증' 탭 (시안 이식): 이벤트 처리, 화면용 값 가공, LLM 칸 규칙, 고전 분할."""

import cv2
import numpy as np
import pytest

from src.backend import cases, users
from src.imaging import classic_segmentation as classic
from src.ui import ai_comment_view, llm_panel, llm_tab_view, step2_ai
from src.ui.components import ai_events

CTX = {"case_id": "c1", "role": "reviewer", "slice_key": "slice_c1", "slice": 5, "slices": list(range(1, 13)),
       "phase": 8, "phase_count": 20, "phases": {"ED": 19, "ES": 8}, "contour_phases": [8, 19], "llm_key": "ai|c1|f"}


def ev(i, kind, **payload):
    return {"id": i, "type": kind, "payload": payload}


def ctx(**over):
    return {**CTX, **over}


# ---------------- 이벤트 처리 ----------------
def test_same_event_id_is_handled_once():
    state = {}
    assert ai_events.handle(ev("a", "ai_method", method=1), ctx(), state)
    assert not ai_events.handle(ev("a", "ai_method", method=2), ctx(), state)
    assert state[ai_events.METHOD_KEY] == 1


def test_phase_chip_moves_the_phase_slider():
    state = {}
    assert ai_events.handle(ev("p", "ai_phase", name="ED"), ctx(), state)
    assert state["phase_c1_5"] == 19
    assert not ai_events.handle(ev("q", "ai_phase", name="XX"), ctx(), state)


def test_phase_chip_with_contour_only_select_uses_contour_phase_key():
    state = {"only_contours": True}
    assert ai_events.handle(ev("p", "ai_phase", name="ES"), ctx(), state)
    assert state["phase_c_c1_5"] == 8
    assert "phase_c1_5" not in state


def test_slice_step_stays_inside_range_and_keeps_phase():
    state = {}
    assert ai_events.handle(ev("1", "ai_slice", delta=1), ctx(), state)
    assert state["slice_c1"] == 6 and state["phase_c1_6"] == 8
    state = {}
    assert ai_events.handle(ev("2", "ai_slice", delta=-1), ctx(slice=1), state)
    assert state["slice_c1"] == 1
    assert not ai_events.handle(ev("3", "ai_slice", delta=2), ctx(), state)


@pytest.mark.parametrize("method", [-1, 3, "1", True, None])
def test_bad_method_is_ignored(method):
    state = {}
    assert not ai_events.handle(ev("m", "ai_method", method=method), ctx(), state)
    assert ai_events.METHOD_KEY not in state


def test_algorithm_method_goes_back_to_cavity_region():
    state = {ai_events.REGION_KEY: "myo"}
    assert ai_events.handle(ev("m", "ai_method", method=2), ctx(), state)
    assert state[ai_events.REGION_KEY] == "cavity"
    assert not ai_events.handle(ev("r", "val_region", region="myo"), ctx(), state)  # 알고리즘은 내강만


def test_heat_cell_opens_ai_tab_at_that_frame():
    state = {}
    assert ai_events.handle(ev("g", "ai_goto", slice=8, phase=19), ctx(), state)
    assert state["slice_c1"] == 8 and state["phase_c1_8"] == 19
    assert state[ai_events.TAB_KEY] == ai_events.AI_TAB_LABEL
    assert not ai_events.handle(ev("h", "ai_goto", slice=99, phase=19), ctx(), {})
    assert not ai_events.handle(ev("i", "ai_goto", slice="8", phase=19), ctx(), {})


def test_recalc_and_diff_flags():
    state = {}
    assert ai_events.handle(ev("r", "val_recalc"), ctx(), state)
    assert state[ai_events.FORCE_KEY] is True
    assert ai_events.handle(ev("d", "ai_diff", on=True), ctx(), state)
    assert state[ai_events.DIFF_KEY] is True


@pytest.mark.parametrize("role,ok", [("reviewer", True), ("admin", False), ("registrar", False), ("guest", False)])
def test_only_reviewer_can_start_llm_request(role, ok):
    state = {}
    assert ai_events.handle(ev("l", "llm_ai"), ctx(role=role), state) is ok
    assert (ai_events.PENDING_KEY in state) is ok


def test_unknown_or_malformed_events_are_ignored():
    assert not ai_events.handle(None, ctx(), {})
    assert not ai_events.handle({"id": "x", "type": "nope"}, ctx(), {})
    assert not ai_events.handle("ai_method", ctx(), {})


# ---------------- LLM 칸의 규칙 (시안 renderLlm, llmPanel) ----------------
ROWS = [{"id": "lv_cavity", "name": "좌심실 내강", "num": "Dice 0.91, IoU 0.83", "small": [],
         "overlap": {"label": "겹침 큼", "level": "high"}}]
SAVED = {"opinion": {"summary": "요약", "structures": [{"name": "lv_cavity", "explanation": "설명"}],
                     "possibilities": [{"statement": "가능성", "basis": "근거"}], "check_points": ["볼 것"],
                     "limitations": "한계"}}


def build(role, load=lambda: None, **extra):
    return llm_panel.build(role=role, rows=ROWS, load_saved=load,
                           explanations=lambda s: {i["name"]: i["explanation"] for i in s["opinion"]["structures"]},
                           unassigned=llm_panel.UNASSIGNED_AI, ask="llm_ai", columns="ai", **extra)


def test_guest_sees_only_the_notice():
    panel = build("guest")
    assert panel["mode"] == "guest" and panel["text"] == llm_panel.GUEST_TEXT


def test_reviewer_without_saved_gets_ask_button():
    panel = build("reviewer")
    assert panel["button"] == {"label": "LLM 설명 받기"} and panel["after"] is None
    assert panel["rows"][0]["txt"] is None


def test_reviewer_with_saved_sees_text_and_reask_button():
    panel = build("reviewer", load=lambda: SAVED)
    assert panel["button"] == {"label": "다시 받기"}
    assert panel["rows"][0]["txt"] == "설명"
    assert panel["after"]["kind"] == "text" and panel["after"]["poss"] == [["가능성", "근거"]]


def test_registrar_gets_notice_and_no_button():
    def deny():
        raise users.PermissionDenied("x")

    panel = build("registrar", load=deny)
    assert panel["after"]["text"] == llm_panel.NO_VIEW
    assert panel["button"] is None and panel["hint"] is None


def test_unassigned_case_message_and_no_button():
    def unassigned():
        raise cases.CaseError("x")

    panel = build("reviewer", load=unassigned)
    assert panel["after"]["text"] == llm_panel.UNASSIGNED_AI and panel["button"] is None


def test_admin_without_saved_is_told_only_reviewer_can_ask():
    panel = build("admin")
    assert panel["button"] is None and panel["hint"] == llm_panel.ONLY_REVIEWER
    assert build("admin", load=lambda: SAVED)["hint"] is None


def test_pending_shows_loading_text_and_failure_shows_reason():
    assert build("reviewer", pending=True)["after"]["text"] == llm_panel.LOADING
    assert build("reviewer", error="받지 못했습니다")["after"]["text"] == "받지 못했습니다"


def test_load_failure_keeps_numbers_visible():
    def boom():
        raise ValueError("저장소 오류")

    panel = build("reviewer", load=boom)
    assert panel["rows"] and panel["after"]["text"] == llm_panel.LOAD_FAILED


def test_validation_panel_hidden_for_guest_and_without_payload():
    assert llm_tab_view.validation_panel(case_id="c", payload=None, user=None, role="reviewer") == {"mode": "none"}
    assert llm_tab_view.validation_panel(case_id="c", payload={"x": 1}, user=None, role="guest") == {"mode": "none"}


def test_validation_rows_use_mockup_labels():
    payload = {"summary": {"evaluated": 24, "failed": 0, "mean_dice": 0.87, "min_dice": 0.66, "max_dice": 0.93,
                           "mean_dice_ed": 0.89, "mean_dice_es": 0.85,
                           "mean_dice_by_position": {"upper": 0.84, "middle": 0.89, "lower": 0.89},
                           "frames_below_low": 2}}
    rows = llm_tab_view.validation_view_rows(payload)
    assert [(r["id"], r["name"], r["num"]) for r in rows] == [
        ("overall", "평균 Dice (최소 ~ 최대)", "0.87 (0.66 ~ 0.93)"),
        ("phase", "ED 평균 / ES 평균", "0.89 / 0.85"),
        ("position", "위 / 가운데 / 아래 단면 평균", "0.84 / 0.89 / 0.89"),
        ("low_frames", "기준(0.70) 미만 프레임", "2 / 24"),
    ]


def test_metric_row_matches_mockup_lines():
    entry = {"expert_available": True, "dice": 0.91, "iou": 0.83, "overlap": "high", "area_error_percent": 2.7,
             "ai_area_mm2": 1200.0, "expert_area_mm2": 1234.0, "false_positive_mm2": 71.0, "false_negative_mm2": 140.0}
    row = ai_comment_view.metric_row("lv_cavity", entry)
    assert row["num"] == "Dice 0.91, IoU 0.83"
    assert row["small"] == ["전문가 1,234 / AI 1,200 mm², 면적 오차 2.7%", "AI에만 71, 전문가에만 140 mm²"]
    assert row["overlap"] == {"label": "겹침 큼", "level": "high"}
    only_ai = ai_comment_view.metric_row("rv_cavity", {"expert_available": False, "ai_area_mm2": 1050.0, "overlap": "none"})
    assert only_ai["num"] == "AI 면적 1,050 mm²" and only_ai["overlap"]["label"] == "비교 기준 없음"


# ---------------- 화면용 값 가공 ----------------
def test_outlines_are_in_0_to_100_view_coordinates():
    mask = np.zeros((100, 100), bool)
    mask[25:75, 25:75] = True
    (shape,) = step2_ai.mask_outlines(mask, "ai")
    xs = [p[0] for p in shape["pts"]]
    assert shape["cls"] == "ai" and 24 < min(xs) < 27 and 73 < max(xs) < 76


def test_non_square_image_is_center_cropped_like_object_fit_cover():
    points = step2_ai._view_points([(50, 10)], (100, 200))   # 높이 100, 너비 200: 가운데 100x100이 보인다
    assert points == [[0.0, 10.0]]


def test_expert_outlines_use_inner_and_outer():
    contours = {"inner": np.array([[10, 10], [20, 10], [20, 20]]), "outer": np.array([[5, 5], [30, 5], [30, 30]])}
    assert [s["cls"] for s in step2_ai.expert_outlines(contours, (100, 100))] == ["exp", "exp"]
    assert step2_ai.expert_outlines({}, (100, 100)) == []


def test_ed_es_phases_prefer_markers_then_contours():
    assert step2_ai.ed_es_phases({19: "ED", 8: "ES"}, [], 20) == {"ED": 19, "ES": 8}
    assert step2_ai.ed_es_phases({}, [8, 19], 20) == {"ED": 8, "ES": 19}
    assert step2_ai.ed_es_phases(None, [], 20) == {"ED": 1, "ES": 8}


def test_data_url_is_jpeg():
    assert step2_ai.data_url(np.zeros((8, 8), np.uint8)).startswith("data:image/jpeg;base64,")


RESULTS = {"rows": [
    {"파일": "a.dcm", "Dice": 0.9, "IoU": 0.82}, {"파일": "b.dcm", "Dice": 0.66, "IoU": 0.49},
    {"파일": "c.dcm", "Dice": 0.85, "IoU": 0.74}], "errors": [], "eligible_count": 3}
POSITIONS = {"a": (1, 19), "b": (1, 8), "c": (2, 19)}


def test_validation_numbers_and_worst_frame():
    numbers = step2_ai.val_numbers(RESULTS, POSITIONS, {19: "ED", 8: "ES"})
    assert [t["value"] for t in numbers["top"]] == ["0.80", "0.68", "2 / 3", "단면 1 ES"]
    assert numbers["top"][3]["label"] == "가장 낮은 곳 (0.66)"


def test_heat_has_ed_row_first_and_empty_cells_without_expert():
    heat = step2_ai.heat_data(RESULTS, POSITIONS, {19: "ED", 8: "ES"}, 3, (2, 19))
    assert [r["lab"] for r in heat["rows"]] == ["ED", "ES"]
    ed, es = heat["rows"]
    assert [c["dice"] for c in ed["cells"]] == [0.9, 0.85, None]
    assert [c["dice"] for c in es["cells"]] == [0.66, None, None]
    assert [c["cur"] for c in ed["cells"]] == [False, True, False]


# ---------------- 고전 분할 (AI 모델과 비교용) ----------------
def disk_image(radius=22, center=(135, 138)):
    image = np.full((256, 256), 25, np.uint8)
    cv2.circle(image, center, radius, 170, -1)
    cv2.circle(image, (40, 200), 10, 230, -1)   # 가운데에서 먼 밝은 점은 좌심실이 아니다
    return cv2.GaussianBlur(image, (5, 5), 0)


@pytest.mark.parametrize("method", classic.METHODS)
def test_classic_methods_find_the_central_bright_blob(method):
    image = disk_image()
    truth = np.zeros(image.shape, bool)
    cv2.circle(truth.view(np.uint8), (135, 138), 22, 1, -1)
    found = classic.segment_lv_cavity(image, method)
    overlap = np.count_nonzero(found & truth) * 2 / (np.count_nonzero(found) + np.count_nonzero(truth))
    assert overlap > 0.85
    assert not found[190:210, 30:50].any()


def test_classic_labels_use_class_1_only_and_unknown_method_fails():
    labels = classic.predict_labels(disk_image(), classic.OTSU_MORPH)
    assert set(np.unique(labels)) <= {0, 1} and labels.dtype == np.uint8
    with pytest.raises(ValueError):
        classic.segment_lv_cavity(disk_image(), "nope")


def test_classic_methods_take_only_the_image():
    """정답(전문가 윤곽)을 받지 않는다: 보고 나누면 비교가 되지 않는다."""
    import inspect
    for function in (classic.otsu_morph, classic.region_growing, classic.predict_labels, classic.segment_lv_cavity):
        assert "contours" not in inspect.signature(function).parameters
