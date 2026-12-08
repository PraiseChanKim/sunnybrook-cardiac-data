import numpy as np
import pytest
from src.imaging.ai_evaluation import (
    compare_masks, difference_overlay, expert_region_masks, polygon_mask
)


def test_expert_regions_polygon_area_and_ring():
    inner = np.array([[4,4],[6,4],[6,6],[4,6]], dtype=np.float32)
    outer = np.array([[2,2],[8,2],[8,8],[2,8]], dtype=np.float32)
    masks = expert_region_masks((12,12), {'inner': inner, 'outer': outer})
    assert masks['좌심실 내강 (LV cavity)'].sum() == 9
    assert masks['심근 (LV myocardium)'].sum() == 40
    assert np.logical_and(*masks.values()).sum() == 0


def test_inner_only_is_valid_and_outer_only_not_a_myo_mask():
    inner = np.array([[4,4],[6,4],[6,6],[4,6]])
    outer = np.array([[2,2],[8,2],[8,8],[2,8]])
    assert len(expert_region_masks((12,12), {'inner':inner})) == 1
    assert expert_region_masks((12,12), {'outer':outer}) == {}


def test_identical_masks_dice_iou_and_area_are_exact():
    mask = np.zeros((5,5), dtype=bool)
    mask[2:4, 1:3] = True
    got = compare_masks(mask, mask)
    assert got['dice'] == 1.0
    assert got['iou'] == 1.0
    assert got['area_error_percent'] == 0
    assert got['false_positive'] == 0
    assert got['false_negative'] == 0


def test_partial_overlap_metrics():
    gt = np.zeros((4,4), bool)
    gt[0,0] = gt[0,1] = True
    pred = np.zeros((4,4), bool)
    pred[0,0] = pred[1,1] = True
    score = compare_masks(pred, gt)
    assert score['dice'] == 0.5
    assert score['iou'] == 1/3
    assert score['true_positive'] == 1
    assert score['false_positive'] == 1
    assert score['false_negative'] == 1


def test_difference_overlay_and_guardrails():
    img = np.full((5,5), 100, dtype=np.uint8)
    pred = np.zeros((5,5), bool)
    gt = np.zeros((5,5), bool)
    pred[1,1] = pred[2,2] = True
    gt[2,2] = gt[3,3] = True
    rgb = difference_overlay(img, pred, gt, 1.0)
    assert tuple(rgb[2,2]) == (54,211,107)
    assert tuple(rgb[1,1]) == (255,132,54)
    assert tuple(rgb[3,3]) == (73,150,255)
    with pytest.raises(ValueError):
        compare_masks(pred, np.zeros((3,3)))
    with pytest.raises(ValueError):
        compare_masks(pred, np.zeros((5,5)))
