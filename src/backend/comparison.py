"""AI 분할과 알고리즘 분할의 비교 수치와 겹친 영상.

마스크는 부위 이름을 키로 한 dict로 받는다. 값은 원본과 같은 크기의 2차원 배열이며
0이 아닌 픽셀이 해당 부위다. 예: {"lv_cavity": mask}
"""

from __future__ import annotations

import cv2
import numpy as np

from src.backend.llm import STRUCTURES

# AI 모델(cine)의 클래스 번호
AI_CLASS_IDS = {"lv_cavity": 1, "lv_myocardium": 2, "rv_cavity": 3}

_AI_COLOR = (0, 0, 255)  # BGR 빨강
_ALGORITHM_COLOR = (0, 255, 0)  # BGR 초록


def masks_from_labels(labels: np.ndarray) -> dict[str, np.ndarray]:
    """AI 모델의 클래스 번호 지도를 부위별 마스크로 나눈다."""
    labels = np.asarray(labels)
    return {name: labels == class_id for name, class_id in AI_CLASS_IDS.items()}


def _common_structures(shape, ai_masks: dict, algorithm_masks: dict) -> list[tuple]:
    """양쪽에 모두 있는 부위를 (이름, AI 마스크, 알고리즘 마스크)로 돌려준다."""
    unknown = (set(ai_masks) | set(algorithm_masks)) - set(STRUCTURES)
    if unknown:
        raise ValueError(f"알 수 없는 부위 이름입니다: {', '.join(sorted(unknown))}")

    common = []
    for name in STRUCTURES:
        if name not in ai_masks or name not in algorithm_masks:
            continue
        ai = np.asarray(ai_masks[name]) != 0
        algorithm = np.asarray(algorithm_masks[name]) != 0
        if ai.shape != shape or algorithm.shape != shape:
            raise ValueError("마스크와 원본 영상의 크기가 다릅니다.")
        common.append((name, ai, algorithm))
    if not common:
        raise ValueError("비교할 수 있는 부위가 없습니다.")
    return common


def compare_masks(
    ai_masks: dict,
    algorithm_masks: dict,
    *,
    pixel_spacing: tuple[float, float] | None = None,
) -> dict:
    """부위별 비교 수치. pixel_spacing(mm)을 주면 면적을 mm²로도 담는다.

    양쪽 다 빈 마스크면 dice는 None (일치로 볼 근거가 없음).
    """
    if not ai_masks:
        raise ValueError("비교할 수 있는 부위가 없습니다.")
    if pixel_spacing is not None:
        row_mm, col_mm = (float(value) for value in pixel_spacing)
        if not (row_mm > 0 and col_mm > 0):
            raise ValueError("PixelSpacing 값이 올바르지 않습니다.")

    shape = np.shape(next(iter(ai_masks.values())))
    metrics = {}
    for name, ai, algorithm in _common_structures(shape, ai_masks, algorithm_masks):
        areas = {
            "ai_area": int(ai.sum()),
            "algorithm_area": int(algorithm.sum()),
            "ai_only": int((ai & ~algorithm).sum()),
            "algorithm_only": int((algorithm & ~ai).sum()),
        }
        total = areas["ai_area"] + areas["algorithm_area"]
        overlap = int((ai & algorithm).sum())
        entry = {"dice": round(2 * overlap / total, 4) if total else None}
        entry.update({f"{key}_px": value for key, value in areas.items()})
        if pixel_spacing is not None:
            entry.update(
                {
                    f"{key}_mm2": round(value * row_mm * col_mm, 2)
                    for key, value in areas.items()
                }
            )
        metrics[name] = entry
    return metrics


def _png(image: np.ndarray) -> bytes:
    ok, buffer = cv2.imencode(".png", image)
    if not ok:
        raise ValueError("PNG 영상을 만들 수 없습니다.")
    return buffer.tobytes()


def build_images(
    image: np.ndarray, ai_masks: dict, algorithm_masks: dict
) -> list[tuple[str, bytes]]:
    """원본과 부위별 겹친 윤곽 영상을 (설명, PNG) 목록으로 만든다.

    image: load_dicom이 돌려주는 0~255 uint8 2차원 영상
    """
    image = np.asarray(image)
    if image.ndim != 2 or image.dtype != np.uint8:
        raise ValueError("0~255(uint8) 2차원 영상이 필요합니다.")

    images = [("원본", _png(image))]
    for name, ai, algorithm in _common_structures(
        image.shape, ai_masks, algorithm_masks
    ):
        overlay = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        for mask, color in ((ai, _AI_COLOR), (algorithm, _ALGORITHM_COLOR)):
            contours, _ = cv2.findContours(
                mask.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE
            )
            cv2.drawContours(overlay, contours, -1, color, 1)
        images.append((f"{name} 윤곽: 빨강=AI, 초록=알고리즘", _png(overlay)))
    return images
