"""AI 분할과 전문가 윤곽의 비교 수치 (LLM 참고 코멘트에 보내는 값).

마스크는 부위 이름을 키로 한 dict로 다룬다. 값은 원본과 같은 크기의 2차원 배열이며
0이 아닌 픽셀이 해당 부위다. 예: {"lv_cavity": mask}

전문가 윤곽은 일부 영상의 좌심실에만 있다. 윤곽이 없는 부위는 AI 결과만 담는다.
수치는 화면의 'AI vs Expert' 평가와 같은 함수(ai_evaluation.compare_masks)로 계산한다.
영상은 만들지도 보내지도 않는다. 실제 병원 영상이라면 외부 서비스로 보낼 수 없기 때문이다.
"""

from __future__ import annotations

import numpy as np

from src.backend.llm import STRUCTURES
from src.imaging import ai_evaluation
from src.imaging.ai_batch_evaluation import LV_CAVITY, LV_MYO
from src.imaging.ai_evaluation import expert_region_masks

# AI 모델(cine)의 클래스 번호
AI_CLASS_IDS = {"lv_cavity": 1, "lv_myocardium": 2, "rv_cavity": 3}
_EXPERT_REGION_NAMES = {LV_CAVITY: "lv_cavity", LV_MYO: "lv_myocardium"}

# 겹침 정도 구분. LLM이 고르지 않고 이 기준값으로 앱이 정한다 (잠정값, 팀에서 확정 필요)
OVERLAP_HIGH = 0.85
OVERLAP_LOW = 0.70


def overlap_level(dice: float | None) -> str:
    """Dice로 겹침 정도를 high / medium / low로 나눈다. 비교 기준이 없으면 none."""
    if dice is None:
        return "none"
    if dice >= OVERLAP_HIGH:
        return "high"
    return "medium" if dice >= OVERLAP_LOW else "low"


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

    전문가 윤곽이 있는 부위: dice, iou, 겹침 구분, AI·전문가 면적, 면적 차이·오차율,
        겹친 영역(true_positive)과 한쪽에만 있는 영역(false_positive=AI에만, false_negative=전문가에만)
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
            scores = ai_evaluation.compare_masks(ai, expert)
            entry["dice"] = round(scores["dice"], 4)
            entry["iou"] = round(scores["iou"], 4)
            entry["overlap"] = overlap_level(entry["dice"])
            entry["area_error_percent"] = round(scores["area_error_percent"], 2)
            areas.update(
                expert_area=scores["expert_area"],
                area_difference=scores["area_difference"],  # AI - 전문가
                true_positive=scores["true_positive"],
                false_positive=scores["false_positive"],
                false_negative=scores["false_negative"],
            )
        else:
            entry["overlap"] = overlap_level(None)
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


def case_validation_summary(batch_results: dict | None) -> dict | None:
    """케이스 성능 검증(ai_batch_evaluation.run_case_evaluation) 결과를 LLM에 보낼 요약 수치로.

    프레임별 표 전체 대신 개수·평균·최소·최대만 보낸다. 결과가 없으면 None.
    """
    if not batch_results or not batch_results.get("rows"):
        return None
    dice = [float(row["Dice"]) for row in batch_results["rows"]]
    iou = [float(row["IoU"]) for row in batch_results["rows"]]
    errors = [float(row["절대 면적 오차(%)"]) for row in batch_results["rows"]]
    return {
        "region": _EXPERT_REGION_NAMES.get(batch_results["region"], batch_results["region"]),
        "ai_class": batch_results["ai_class"],
        "eligible_frames": batch_results["eligible_count"],
        "evaluated_frames": len(dice),
        "failed_frames": len(batch_results.get("errors", [])),
        "mean_dice": round(sum(dice) / len(dice), 4),
        "min_dice": round(min(dice), 4),
        "max_dice": round(max(dice), 4),
        "mean_iou": round(sum(iou) / len(iou), 4),
        "mean_area_error_percent": round(sum(errors) / len(errors), 2),
        "frames_below_low": sum(value < OVERLAP_LOW for value in dice),
    }
