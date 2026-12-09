"""Educational-only expert contour comparison for cine cardiac MRI segmentation.

Source masks are rasterized in the ORIGINAL DICOM pixel coordinate system.
The returned measurements are 2D per-frame pixel areas, NOT cardiac volume.
"""

from typing import Mapping

import cv2
import numpy as np


def polygon_mask(shape: tuple[int, int], points: np.ndarray) -> np.ndarray:
    """Convert (x, y) contour points to a boolean HxW pixel mask."""
    if len(shape) != 2 or any(int(v) <= 0 for v in shape):
        raise ValueError("영상 크기는 (height, width) 형식이어야 합니다.")
    coords = np.asarray(points, dtype=np.float64)
    if coords.ndim != 2 or coords.shape[1] != 2 or len(coords) < 3:
        raise ValueError("윤곽선은 최소 3개의 (x, y) 좌표가 필요합니다.")
    if not np.all(np.isfinite(coords)):
        raise ValueError("윤곽선 좌표에 유효하지 않은 값이 있습니다.")
    canvas = np.zeros(shape, dtype=np.uint8)
    cv2.fillPoly(canvas, [np.rint(coords).astype(np.int32)], color=1)
    return canvas.astype(bool)


def expert_region_masks(
    shape: tuple[int, int], contours: Mapping[str, np.ndarray]
) -> dict[str, np.ndarray]:
    """Sunnybrook inner=LV cavity; outer minus inner=LV myocardium.

    Outer alone is NOT equivalent to a myocardium mask. Only return valid
    regions when the necessary manual contours actually exist.
    """
    masks = {}
    if "inner" in contours:
        inner = polygon_mask(shape, contours["inner"])
        if np.any(inner):
            masks["좌심실 내강 (LV cavity)"] = inner
    if "inner" in contours and "outer" in contours:
        outer = polygon_mask(shape, contours["outer"])
        myocardium = outer & ~inner
        if np.any(myocardium):
            masks["심근 (LV myocardium)"] = myocardium
    return masks


def compare_masks(predicted: np.ndarray, expert: np.ndarray) -> dict:
    """Dice, IoU, per-frame area/count errors in original pixel units."""
    pred = np.asarray(predicted, dtype=bool)
    truth = np.asarray(expert, dtype=bool)
    if pred.ndim != 2 or pred.shape != truth.shape:
        raise ValueError("AI 예측과 전문가 마스크의 크기가 다릅니다.")
    pred_area = int(np.count_nonzero(pred))
    expert_area = int(np.count_nonzero(truth))
    if expert_area == 0:
        raise ValueError("전문가 영역이 비어 있어 Dice를 계산할 수 없습니다.")
    intersection = int(np.count_nonzero(pred & truth))
    union = pred_area + expert_area - intersection
    return {
        "dice": (2.0 * intersection / (pred_area + expert_area)),
        "iou": (intersection / union),
        "ai_area": pred_area,
        "expert_area": expert_area,
        "area_difference": pred_area - expert_area,
        "area_error_percent": 100.0 * abs(pred_area - expert_area) / expert_area,
        "true_positive": intersection,
        "false_positive": pred_area - intersection,
        "false_negative": expert_area - intersection,
    }


def difference_overlay(
    image: np.ndarray, predicted: np.ndarray, expert: np.ndarray, opacity: float = 0.65
) -> np.ndarray:
    """Green=overlap, orange=AI only, blue=expert only, in RGB."""
    base = np.asarray(image)
    pred = np.asarray(predicted, dtype=bool)
    truth = np.asarray(expert, dtype=bool)
    if base.ndim != 2 or base.shape != pred.shape or pred.shape != truth.shape:
        raise ValueError("MRI·AI·전문가 마스크의 크기가 일치해야 합니다.")
    if not 0.0 <= opacity <= 1.0:
        raise ValueError("opacity는 0~1 사이여야 합니다.")
    if base.dtype != np.uint8:
        base = np.clip(base, 0, 255).astype(np.uint8)
    rgb = cv2.cvtColor(base, cv2.COLOR_GRAY2RGB)
    groups = (
        (pred & truth, (54, 211, 107)),  # True positive
        (pred & ~truth, (255, 132, 54)),  # False positive
        (~pred & truth, (73, 150, 255)),  # False negative
    )
    for area, color in groups:
        if np.any(area):
            mixed = (rgb[area].astype(np.float32) * (1 - opacity)
                     + np.asarray(color, dtype=np.float32) * opacity)
            rgb[area] = np.rint(mixed).astype(np.uint8)
    return rgb
