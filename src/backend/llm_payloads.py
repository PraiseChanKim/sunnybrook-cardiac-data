"""영상처리·성능 검증 탭의 LLM 참고 코멘트에 보내는 수치 (personal/han/design/llm-prompts.md).

영상은 보내지 않는다. 밝기 통계, Dice 같은 숫자만 담는다. 결과는 JSON으로 바꿀 수 있고
NaN이 없다. 화면의 표(항목 | 앱이 계산한 수치 | LLM 설명)에 쓸 줄도 여기서 만든다.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from src.backend import llm
from src.backend.comparison import OVERLAP_LOW
from src.imaging.ai_batch_evaluation import LV_CAVITY, LV_MYO

_REGION_NAMES = {LV_CAVITY: "lv_cavity", LV_MYO: "lv_myocardium"}
POSITION_LABELS = {"upper": "위", "middle": "가운데", "lower": "아래"}
_ROI_KEYS = ("x", "y", "width", "height")


def _number(value, digits: int = 2):
    """JSON에 넣을 수 있는 수. 수가 아니거나 NaN·무한대면 None."""
    if isinstance(value, (bool, np.bool_)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if float(number).is_integer() and isinstance(value, (int, np.integer)):
        return int(number)
    return round(number, digits)


def _plain(value):
    """설정값을 JSON에 넣을 수 있게 (numpy 수, 튜플 등)."""
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, (str, bool)) or value is None:
        return value
    number = _number(value, 4)
    return number if number is not None else str(value)


def _drop_none(values: dict) -> dict:
    return {key: value for key, value in values.items() if value is not None}


def _histogram_16(stats: dict, pixels) -> list[int] | None:
    """0~255 밝기를 16구간(구간마다 16단계)으로 나눈 픽셀 수."""
    histogram = stats.get("histogram")
    if histogram is not None:
        histogram = np.asarray(histogram).ravel()
        if histogram.size == 256:
            return [int(count) for count in histogram.reshape(16, 16).sum(axis=1)]
    if pixels is not None and pixels.size:
        counts, _ = np.histogram(pixels, bins=16, range=(0, 256))
        return [int(count) for count in counts]
    return None


def roi_stats(stats: dict, pixels=None) -> dict:
    """ROI 통계(analyze_roi 결과)에서 숫자만 남긴다.

    pixels를 주지 않으면 stats["roi_image"]를 쓴다. 픽셀이 있으면 p5·p95와 빠진 통계를 계산한다.
    """
    stats = stats or {}
    if pixels is None:
        pixels = stats.get("roi_image")
    pixels = None if pixels is None else np.asarray(pixels, dtype=float).ravel()
    pixels = None if pixels is None else pixels[np.isfinite(pixels)]
    has_pixels = pixels is not None and pixels.size > 0

    def pick(key, compute):
        value = stats.get(key)
        if value is None and has_pixels:
            value = compute(pixels)
        return value

    result = {
        "mean": _number(pick("mean", np.mean)),
        "std": _number(pick("std", np.std)),
        "min": _number(pick("min", np.min)),
        "max": _number(pick("max", np.max)),
        "p5": _number(np.percentile(pixels, 5)) if has_pixels else None,
        "p95": _number(np.percentile(pixels, 95)) if has_pixels else None,
        "area_px": _number(stats.get("area", pixels.size if has_pixels else None)),
        "edge_density_percent": _number(stats.get("edge_density")),
        "histogram_16": _histogram_16(stats, pixels if has_pixels else None),
    }
    return _drop_none(result)


def image_payload(
    *,
    frame_info: dict | None,
    algorithm: str,
    params: dict,
    roi_box: dict | None,
    before: dict,
    after: dict,
    window: dict | None = None,
    before_pixels=None,
    after_pixels=None,
    pixel_spacing: tuple[float, float] | None = None,
) -> dict:
    """영상 탭: 같은 ROI의 영상처리 전후 밝기 통계.

    before / after: analyze_roi 결과 (처리 전 / 처리 후). roi_image가 있으면 p5·p95도 계산한다.
    roi_box: {"x", "y", "width", "height"}. None이면 before의 좌표를 쓴다.
    window: {"level", "width"} 화면 표시 범위 (있으면)
    pixel_spacing: (행 mm, 열 mm). 있으면 ROI 넓이를 mm²로도 담는다.
    """
    box = roi_box if roi_box is not None else before or {}
    roi = _drop_none({key: _number(box.get(key)) for key in _ROI_KEYS})
    original = roi_stats(before, before_pixels)
    if "area_px" in original:
        roi["area_px"] = original["area_px"]
    if pixel_spacing is not None and {"width", "height"} <= set(roi):
        area = roi["width"] * roi["height"] * float(pixel_spacing[0]) * float(pixel_spacing[1])
        if _number(area) is not None:
            roi["area_mm2"] = _number(area, 1)

    payload = {
        "kind": llm.IMAGE_PROCESSING,
        "algorithm": {"name": str(algorithm), "params": _plain(params or {})},
        "roi": roi,
        "original": original,
        "processed": roi_stats(after, after_pixels),
    }
    if frame_info:
        payload["frame"] = _plain(_drop_none(dict(frame_info)))
    if window:
        payload["window"] = _plain(_drop_none(dict(window)))
    return payload


def _position(slice_number: int, slice_count: int) -> str | None:
    """단면 번호를 3등분한 위치 (1이 심장 위쪽)."""
    if not slice_count or not 1 <= slice_number <= slice_count:
        return None
    return ("upper", "middle", "lower")[min(2, (slice_number - 1) * 3 // slice_count)]


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def case_positions(series: dict, markers: dict | None) -> dict[str, tuple[int, str | None]]:
    """load_case_series 결과와 phase_markers({위상: "ED"/"ES"})로 파일 이름 → (단면, ED/ES/None)."""
    markers = markers or {}
    positions = {}
    for slice_number, frames in series.items():
        for frame in frames:
            positions[Path(frame.path).name] = (int(slice_number), markers.get(frame.phase))
    return positions


def validation_payload(
    batch_results: dict | None,
    positions: dict[str, tuple[int, str | None]],
    slice_count: int,
) -> dict | None:
    """성능 검증 탭: 케이스 전체 프레임의 Dice 분포. 검증 결과가 없으면 None.

    positions: 파일 이름(또는 확장자를 뺀 이름) → (단면 번호, "ED"/"ES"/None)
    """
    if not batch_results or not batch_results.get("rows"):
        return None
    positions = positions or {}

    frames = []
    for row in batch_results["rows"]:
        name = str(row.get("파일", ""))
        found = positions.get(name) or positions.get(Path(name).stem) or (None, None)
        slice_number, label = found
        dice = _number(row.get("Dice"), 4)
        if dice is None:
            continue
        frames.append(
            {
                "slice": None if slice_number is None else int(slice_number),
                "phase_label": label,
                "dice": dice,
                "iou": _number(row.get("IoU"), 4),
                "area_error_percent": _number(row.get("절대 면적 오차(%)"), 2),
            }
        )
    if not frames:
        return None
    frames.sort(key=lambda f: (f["slice"] is None, f["slice"] or 0, f["phase_label"] or "~"))

    dice = [f["dice"] for f in frames]
    by_position = {key: [] for key in POSITION_LABELS}
    for frame in frames:
        if frame["slice"] is not None:
            position = _position(frame["slice"], slice_count)
            if position:
                by_position[position].append(frame["dice"])

    region = batch_results.get("region")
    return {
        "kind": llm.CASE_VALIDATION,
        "region": _REGION_NAMES.get(region, region),
        "ai_class": _plain(batch_results.get("ai_class")),
        "slice_count": int(slice_count),
        "frames": frames,
        "summary": {
            "evaluated": len(frames),
            "failed": len(batch_results.get("errors") or []),
            "mean_dice": _mean(dice),
            "min_dice": round(min(dice), 4),
            "max_dice": round(max(dice), 4),
            "mean_dice_ed": _mean([f["dice"] for f in frames if f["phase_label"] == "ED"]),
            "mean_dice_es": _mean([f["dice"] for f in frames if f["phase_label"] == "ES"]),
            "mean_dice_by_position": {key: _mean(values) for key, values in by_position.items()},
            "frames_below_low": sum(value < OVERLAP_LOW for value in dice),
        },
    }


# ---- 화면 표의 '앱이 계산한 수치' 줄 (항목 이름, 글) ----


def _fmt(value, digits: int = 1) -> str:
    return "-" if value is None else f"{value:,.{digits}f}"


def image_rows(payload: dict) -> list[tuple[str, str]]:
    """영상 탭 표의 줄. 항목 이름은 llm.ITEM_NAMES[IMAGE_PROCESSING]의 키."""
    before, after = payload["original"], payload["processed"]

    def pair(key, digits=1):
        return f"{_fmt(before.get(key), digits)} → {_fmt(after.get(key), digits)}"

    rows = [
        ("mean", f"처리 전 → 후 {pair('mean')}"),
        ("spread", f"std {pair('std')}, p5~p95 "
                   f"{_fmt(before.get('p5'), 0)}~{_fmt(before.get('p95'), 0)} → "
                   f"{_fmt(after.get('p5'), 0)}~{_fmt(after.get('p95'), 0)}"),
        ("range", f"{_fmt(before.get('min'), 0)}~{_fmt(before.get('max'), 0)} → "
                  f"{_fmt(after.get('min'), 0)}~{_fmt(after.get('max'), 0)}"),
    ]
    hist_before, hist_after = before.get("histogram_16"), after.get("histogram_16")
    if hist_before and hist_after:
        def peak(histogram):
            index = int(np.argmax(histogram))
            return f"{index * 16}~{index * 16 + 15}"

        rows.append(("histogram", f"가장 많은 구간 {peak(hist_before)} → {peak(hist_after)}"))
    return rows


def validation_rows(payload: dict) -> list[tuple[str, str]]:
    """성능 검증 탭 표의 줄. 항목 이름은 llm.ITEM_NAMES[CASE_VALIDATION]의 키."""
    summary = payload["summary"]
    rows = [
        ("overall", f"평가 {summary['evaluated']}장, 실패 {summary['failed']}장, "
                    f"Dice 평균 {_fmt(summary['mean_dice'], 2)} "
                    f"({_fmt(summary['min_dice'], 2)}~{_fmt(summary['max_dice'], 2)})"),
    ]
    positions = summary["mean_dice_by_position"]
    if any(value is not None for value in positions.values()):
        rows.append(("position", " · ".join(
            f"{label} {_fmt(positions.get(key), 2)}" for key, label in POSITION_LABELS.items()
        )))
    if summary["mean_dice_ed"] is not None or summary["mean_dice_es"] is not None:
        rows.append(("phase", f"ED {_fmt(summary['mean_dice_ed'], 2)} · "
                              f"ES {_fmt(summary['mean_dice_es'], 2)}"))
    low = [
        f"단면 {f['slice'] if f['slice'] is not None else '?'}"
        + (f" {f['phase_label']}" if f["phase_label"] else "")
        for f in payload["frames"]
        if f["dice"] < OVERLAP_LOW
    ]
    rows.append(("low_frames", f"Dice {OVERLAP_LOW:.2f} 미만 {summary['frames_below_low']}장"
                               + (f": {', '.join(low)}" if low else "")))
    return rows

