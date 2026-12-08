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


def test_metrics_for_common_structure_only():
    metrics = comparison.compare_masks(
        {"lv_cavity": square(4), "rv_cavity": square(0)},
        {"lv_cavity": square(6)},
        pixel_spacing=(1.5, 2.0),
    )
    assert list(metrics) == ["lv_cavity"]
    lv = metrics["lv_cavity"]
    assert lv["dice"] == 0.5
    assert (lv["ai_area_px"], lv["algorithm_area_px"]) == (16, 16)
    assert (lv["ai_only_px"], lv["algorithm_only_px"]) == (8, 8)
    assert lv["ai_area_mm2"] == 48.0
    json.dumps(metrics, allow_nan=False)


def test_two_empty_masks_have_no_dice():
    empty = np.zeros((8, 8))
    metrics = comparison.compare_masks({"lv_cavity": empty}, {"lv_cavity": empty})
    assert metrics["lv_cavity"]["dice"] is None


@pytest.mark.parametrize(
    "ai, algorithm",
    [
        ({}, {}),
        ({"lv_cavity": square(4)}, {"rv_cavity": square(4)}),
        ({"aorta": square(4)}, {"aorta": square(4)}),
        ({"lv_cavity": square(4)}, {"lv_cavity": np.zeros((8, 8))}),
    ],
)
def test_invalid_masks_are_rejected(ai, algorithm):
    with pytest.raises(ValueError):
        comparison.compare_masks(ai, algorithm)


def test_images_are_png_with_original_first():
    image = np.zeros((16, 16), np.uint8)
    images = comparison.build_images(
        image, {"lv_cavity": square(4)}, {"lv_cavity": square(6)}
    )
    assert [label.split()[0] for label, _ in images] == ["원본", "lv_cavity"]
    assert all(data.startswith(b"\x89PNG") for _, data in images)
    assert not image.any()
