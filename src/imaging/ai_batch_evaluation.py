"""Batch validation of cardiac cine AI predictions against Sunnybrook contours.

Works on expert-annotated 2D frames in a single case. The supplied prediction
callback must perform actual model inference; ground truth is ONLY used after
inference, for evaluation. No training or diagnosis is performed.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Iterable

import numpy as np

from src.imaging.ai_evaluation import compare_masks, expert_region_masks

LV_CAVITY = "좌심실 내강 (LV cavity)"
LV_MYO = "심근 (LV myocardium)"
REGIONS = (LV_CAVITY, LV_MYO)


def eligible_case_frames(
    dicom_files: Iterable[Path], contour_root: str | Path,
    case_name: str, region: str,
) -> list[Path]:
    """Only include DICOM files whose necessary expert contour files exist."""
    if region not in REGIONS:
        raise ValueError(f"지원하지 않는 전문가 영역: {region}")
    folder = (Path(contour_root) / case_name / "contours-manual" / "IRCCI-expert")
    eligible = []
    for file in sorted(map(Path, dicom_files)):
        inner = folder / f"{file.stem}-icontour-manual.txt"
        outer = folder / f"{file.stem}-ocontour-manual.txt"
        if inner.is_file() and (region == LV_CAVITY or outer.is_file()):
            eligible.append(file)
    return eligible


def run_case_evaluation(
    dicom_files: Iterable[Path], contour_root: str | Path,
    case_name: str, region: str, ai_class: int,
    predict: Callable[[Path], np.ndarray],
    load_expert: Callable[[str | Path, str, str], dict],
    on_progress: Callable[[int, int], None] | None = None,
) -> dict:
    """Evaluate one fixed AI class against one fixed expert region.

    The class-to-anatomy mapping is a user's explicit hypothesis, NOT inferred
    by searching for the class with the best Dice on the evaluation data.
    Every failed frame is counted and surfaced, never silently omitted.
    """
    if region not in REGIONS:
        raise ValueError(f"지원하지 않는 전문가 영역: {region}")
    if ai_class not in (1, 2, 3):
        raise ValueError("AI 클래스는 1, 2, 3 중 하나여야 합니다.")
    frames = eligible_case_frames(dicom_files, contour_root, case_name, region)
    rows: list[dict] = []
    errors: list[dict] = []
    predictions: dict[str, np.ndarray] = {}
    total = len(frames)

    for index, file in enumerate(frames, 1):
        try:
            ai_mask = np.asarray(predict(file))
            if ai_mask.ndim != 2:
                raise ValueError(f"AI 마스크 크기가 2D가 아닙니다: {ai_mask.shape}")
            expert = load_expert(contour_root, case_name, file.stem)
            region_masks = expert_region_masks(ai_mask.shape, expert)
            if region not in region_masks:
                raise ValueError("전문가 윤곽선을 유효한 픽셀 마스크로 만들 수 없습니다.")
            scores = compare_masks(ai_mask == ai_class, region_masks[region])
            rows.append({
                "파일": file.name,
                "Dice": round(scores["dice"], 4),
                "IoU": round(scores["iou"], 4),
                "AI 면적(px²)": scores["ai_area"],
                "전문가 면적(px²)": scores["expert_area"],
                "면적 차이(px²)": scores["area_difference"],
                "절대 면적 오차(%)": round(scores["area_error_percent"], 2),
            })
            predictions[str(file)] = ai_mask
        except Exception as exc:
            errors.append({"파일": file.name, "오류": str(exc)})
        finally:
            if on_progress is not None:
                on_progress(index, total)

    return {
        "case": case_name, "region": region, "ai_class": ai_class,
        "eligible_count": total, "rows": rows, "errors": errors,
        "predictions": predictions,
    }
