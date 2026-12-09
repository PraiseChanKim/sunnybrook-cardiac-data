"""AI 분할과 전문가 윤곽의 비교 수치, 겹친 영상.

마스크는 부위 이름을 키로 한 dict로 다룬다. 값은 원본과 같은 크기의 2차원 배열이며
0이 아닌 픽셀이 해당 부위다. 예: {"lv_cavity": mask}

전문가 윤곽은 일부 영상의 좌심실에만 있다. 윤곽이 없는 부위는 AI 결과만 담는다.
"""

from __future__ import annotations

import cv2
import numpy as np

from src.backend.llm import STRUCTURES
from src.imaging.ai_batch_evaluation import LV_CAVITY, LV_MYO
from src.imaging.ai_evaluation import expert_region_masks

# AI 모델(cine)의 클래스 번호
AI_CLASS_IDS = {"lv_cavity": 1, "lv_myocardium": 2, "rv_cavity": 3}
_EXPERT_REGION_NAMES = {LV_CAVITY: "lv_cavity", LV_MYO: "lv_myocardium"}

_AI_COLOR = (0, 0, 255)  # BGR 빨강
_EXPERT_COLOR = (0, 255, 0)  # BGR 초록


def masks_from_labels(labels: np.ndarray) -> dict[str, np.ndarray]:
    """AI 모델의 클래스 번호 지도를 부위별 마스크로 나눈다."""
    labels = np.asarray(labels)
    return {name: labels == class_id for name, class_id in AI_CLASS_IDS.items()}


def expert_masks_from_contours(shape, contours: dict) -> dict[str, np.ndarray]:
    """load_contours의 결과를 부위별 마스크로 바꾼다. 없는 부위는 담지 않는다."""
    return {
        _EXPERT_REGION_NAMES[name]: mask
        for name, mask in expert_region_masks(shape, contours).items()
    }


def _structures(shape, ai_masks: dict, expert_masks: dict) -> list[tuple]:
    """보여줄 부위를 (이름, AI 마스크, 전문가 마스크 또는 None)으로 돌려준다.

    AI가 칠하지 않았고 전문가 윤곽도 없는 부위는 뺀다.
    """
    unknown = (set(ai_masks) | set(expert_masks)) - set(STRUCTURES)
    if unknown:
        raise ValueError(f"알 수 없는 부위 이름입니다: {', '.join(sorted(unknown))}")

    found = []
    for name in STRUCTURES:
        expert = expert_masks.get(name)
        if name not in ai_masks:
            if expert is not None:
                raise ValueError("AI 분할 결과에 없는 부위가 있습니다.")
            continue
        ai = np.asarray(ai_masks[name]) != 0
        if expert is not None:
            expert = np.asarray(expert) != 0
        if ai.shape != shape or (expert is not None and expert.shape != shape):
            raise ValueError("마스크와 원본 영상의 크기가 다릅니다.")
        if ai.any() or expert is not None:
            found.append((name, ai, expert))
    if not found:
        raise ValueError("분석할 영역이 없습니다. AI가 아무 부위도 찾지 못했습니다.")
    return found


def compare_masks(
    ai_masks: dict,
    expert_masks: dict | None = None,
    *,
    pixel_spacing: tuple[float, float] | None = None,
) -> dict:
    """부위별 수치. pixel_spacing(mm)을 주면 면적을 mm²로도 담는다.

    전문가 윤곽이 있는 부위: dice, AI·전문가 면적, 한쪽에만 있는 영역
    없는 부위: AI 면적만 (expert_available=False)
    """
    if not ai_masks:
        raise ValueError("분석할 영역이 없습니다.")
    if pixel_spacing is not None:
        row_mm, col_mm = (float(value) for value in pixel_spacing)
        if not (row_mm > 0 and col_mm > 0):
            raise ValueError("PixelSpacing 값이 올바르지 않습니다.")

    shape = np.shape(next(iter(ai_masks.values())))
    metrics = {}
    for name, ai, expert in _structures(shape, ai_masks, expert_masks or {}):
        entry = {"expert_available": expert is not None}
        areas = {"ai_area": int(ai.sum())}
        if expert is not None:
            areas.update(
                expert_area=int(expert.sum()),
                ai_only=int((ai & ~expert).sum()),
                expert_only=int((expert & ~ai).sum()),
            )
            total = areas["ai_area"] + areas["expert_area"]
            overlap = int((ai & expert).sum())
            entry["dice"] = round(2 * overlap / total, 4) if total else None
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
    image: np.ndarray, ai_masks: dict, expert_masks: dict | None = None
) -> list[tuple[str, bytes]]:
    """원본과 부위별 윤곽 영상을 (설명, PNG) 목록으로 만든다.

    image: load_dicom이 돌려주는 0~255 uint8 2차원 영상
    """
    image = np.asarray(image)
    if image.ndim != 2 or image.dtype != np.uint8:
        raise ValueError("0~255(uint8) 2차원 영상이 필요합니다.")

    images = [("원본", _png(image))]
    for name, ai, expert in _structures(image.shape, ai_masks, expert_masks or {}):
        overlay = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        layers = [(ai, _AI_COLOR)]
        label = f"{name} 윤곽: 빨강=AI (전문가 윤곽 없음)"
        if expert is not None:
            layers.append((expert, _EXPERT_COLOR))
            label = f"{name} 윤곽: 빨강=AI, 초록=전문가"
        for mask, color in layers:
            contours, _ = cv2.findContours(
                mask.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE
            )
            cv2.drawContours(overlay, contours, -1, color, 1)
        images.append((label, _png(overlay)))
    return images
