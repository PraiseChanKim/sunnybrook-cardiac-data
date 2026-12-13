import json

import numpy as np
import pytest

from src.backend import comparison


def square(left, size=4):
    mask = np.zeros((16, 16), bool)
    mask[4 : 4 + size, left : left + size] = True
    return mask


def test_labels_are_split_by_class_id():
    masks = comparison.masks_from_labels(np.array([[0, 1], [2, 3]]))
    assert masks["lv_cavity"].tolist() == [[False, True], [False, False]]
    assert masks["lv_myocardium"][1, 0] and masks["rv_cavity"][1, 1]


def test_metrics_with_and_without_expert_contour():
    metrics = comparison.compare_masks(
        {"lv_cavity": square(4), "rv_cavity": square(0), "lv_myocardium": square(4, 0)},
        {"lv_cavity": square(6)},
        pixel_spacing=(1.5, 2.0),
    )
    assert list(metrics) == ["lv_cavity", "rv_cavity"]  # 칠하지 않은 부위는 제외
    lv = metrics["lv_cavity"]
    # 화면의 'AI vs Expert' 평가와 같은 함수(ai_evaluation.compare_masks)의 값
    assert lv["expert_available"] is True and lv["dice"] == 0.5 and lv["iou"] == 0.3333
    assert lv["overlap"] == "low"  # 겹침 구분은 앱이 Dice 기준값으로 정한다
    assert (lv["ai_area_px"], lv["expert_area_px"], lv["area_difference_px"]) == (16, 16, 0)
    assert (lv["false_positive_px"], lv["false_negative_px"], lv["true_positive_px"]) == (8, 8, 8)
    assert lv["area_error_percent"] == 0.0
    assert lv["ai_area_mm2"] == 48.0
    assert metrics["rv_cavity"] == {
        "expert_available": False,
        "overlap": "none",
        "ai_area_px": 16,
        "ai_area_mm2": 48.0,
    }
    json.dumps(metrics, allow_nan=False)


@pytest.mark.parametrize(
    "dice, level", [(0.9, "high"), (0.85, "high"), (0.8, "medium"), (0.7, "medium"), (0.69, "low"), (None, "none")]
)
def test_overlap_level_uses_fixed_thresholds(dice, level):
    assert comparison.overlap_level(dice) == level


def test_case_validation_summary_sends_numbers_only():
    batch = {
        "case": "C1", "region": "좌심실 내강 (LV cavity)", "ai_class": 1, "eligible_count": 3,
        "rows": [
            {"파일": "a", "Dice": 0.9, "IoU": 0.8, "절대 면적 오차(%)": 5.0},
            {"파일": "b", "Dice": 0.6, "IoU": 0.4, "절대 면적 오차(%)": 15.0},
        ],
        "errors": [{"파일": "c", "오류": "x"}],
        "predictions": {"a": np.zeros((2, 2))},
    }
    summary = comparison.case_validation_summary(batch)
    assert summary == {
        "region": "lv_cavity", "ai_class": 1, "eligible_frames": 3, "evaluated_frames": 2,
        "failed_frames": 1, "mean_dice": 0.75, "min_dice": 0.6, "max_dice": 0.9,
        "mean_iou": 0.6, "mean_area_error_percent": 10.0, "frames_below_low": 1,
    }
    json.dumps(summary, allow_nan=False)  # 마스크·파일 이름은 담지 않는다
    assert comparison.case_validation_summary(None) is None
    assert comparison.case_validation_summary({**batch, "rows": []}) is None


def test_expert_region_missed_by_ai_is_kept():
    metrics = comparison.compare_masks(
        {"lv_cavity": np.zeros((16, 16))}, {"lv_cavity": square(4)}
    )
    assert metrics["lv_cavity"]["dice"] == 0.0


def test_contours_become_cavity_and_myocardium():
    contours = {
        "inner": np.array([[6, 6], [9, 6], [9, 9], [6, 9]]),
        "outer": np.array([[4, 4], [11, 4], [11, 11], [4, 11]]),
    }
    masks = comparison.expert_masks_from_contours((16, 16), contours)
    assert set(masks) == {"lv_cavity", "lv_myocardium"}
    assert not (masks["lv_cavity"] & masks["lv_myocardium"]).any()
    assert comparison.expert_masks_from_contours((16, 16), {}) == {}


@pytest.mark.parametrize(
    "ai, expert",
    [
        ({}, {}),
        ({"lv_cavity": np.zeros((16, 16))}, {}),
        ({"rv_cavity": square(4)}, {"lv_cavity": square(4)}),
        ({"aorta": square(4)}, {}),
        ({"lv_cavity": square(4)}, {"lv_cavity": np.zeros((8, 8))}),
    ],
)
def test_invalid_masks_are_rejected(ai, expert):
    with pytest.raises(ValueError):
        comparison.compare_masks(ai, expert)


def test_no_image_builder_remains():
    # 영상은 LLM에 보내지 않으므로 영상을 만드는 함수 자체를 두지 않는다
    assert not hasattr(comparison, "build_images")
