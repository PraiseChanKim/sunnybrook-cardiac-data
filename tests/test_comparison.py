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
    assert lv["expert_available"] is True and lv["dice"] == 0.5
    assert (lv["ai_area_px"], lv["expert_area_px"]) == (16, 16)
    assert (lv["ai_only_px"], lv["expert_only_px"]) == (8, 8)
    assert lv["ai_area_mm2"] == 48.0
    assert metrics["rv_cavity"] == {
        "expert_available": False,
        "ai_area_px": 16,
        "ai_area_mm2": 48.0,
    }
    json.dumps(metrics, allow_nan=False)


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


def test_images_are_png_and_say_when_expert_is_missing():
    image = np.zeros((16, 16), np.uint8)
    images = comparison.build_images(
        image,
        {"lv_cavity": square(4), "rv_cavity": square(8)},
        {"lv_cavity": square(6)},
    )
    labels = [label for label, _ in images]
    assert labels[0] == "원본"
    assert "초록=전문가" in labels[1] and "전문가 윤곽 없음" in labels[2]
    assert all(data.startswith(b"\x89PNG") for _, data in images)
    assert not image.any()
