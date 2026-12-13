"""고전 영상처리로 좌심실 내강만 나누는 두 가지 방법 (AI 분할 탭에서 AI 모델과 비교하려고 쓴다).

- otsu_morph: 가운데 영역에서 Otsu 문턱값으로 밝은 부분을 고르고 형태학(열기, 닫기)으로 다듬은 뒤,
  영상 가운데에 가장 가까운 덩어리 하나를 좌심실 내강으로 본다.
- region_growing: 가운데 부근에서 가장 밝은 곳을 씨앗으로 해 밝기가 비슷한 이웃으로 영역을 넓힌다.

전문가 윤곽은 쓰지 않는다 (정답을 보고 나누면 비교가 되지 않는다). 결과는 AI 모델과 같은 모양인
클래스 지도(0 배경, 1 좌심실 내강)로 돌려준다. 교육용 비교이며 진단에 쓰는 방법이 아니다.
"""

from __future__ import annotations

import cv2
import numpy as np

OTSU_MORPH = "otsu_morph"
REGION_GROWING = "region_growing"
METHODS = (OTSU_MORPH, REGION_GROWING)

_MIN_AREA = 120      # px, 이보다 작은 덩어리는 좌심실 내강으로 보지 않는다
_MAX_AREA = 9000     # px


def _to_uint8(image: np.ndarray) -> np.ndarray:
    array = np.asarray(image)
    if array.ndim != 2:
        raise ValueError("영상은 2차원이어야 합니다.")
    if array.dtype != np.uint8:
        low, high = float(array.min()), float(array.max())
        array = np.zeros(array.shape, np.uint8) if high <= low else np.clip(
            (array.astype(np.float32) - low) / (high - low) * 255, 0, 255).astype(np.uint8)
    return array


def _fill_holes(mask: np.ndarray) -> np.ndarray:
    """덩어리 안의 빈 곳(유두근 등)을 채운다."""
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros(mask.shape, np.uint8)
    cv2.drawContours(filled, contours, -1, 1, thickness=cv2.FILLED)
    return filled.astype(bool)


def _nearest_component(mask: np.ndarray, center: tuple[float, float]) -> np.ndarray:
    """가운데에 가장 가까운 덩어리 하나. 크기가 알맞은 덩어리가 없으면 빈 마스크."""
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=4)
    best, best_distance = 0, None
    for index in range(1, count):
        area = int(stats[index, cv2.CC_STAT_AREA])
        if not _MIN_AREA <= area <= _MAX_AREA:
            continue
        distance = float(np.hypot(centroids[index][0] - center[0], centroids[index][1] - center[1]))
        if best_distance is None or distance < best_distance:
            best, best_distance = index, distance
    return labels == best if best else np.zeros(mask.shape, bool)


def _stretch(image: np.ndarray) -> np.ndarray:
    """밝은 잡음에 끌려가지 않도록 상위 0.5%를 잘라 0~255로 펴 준다."""
    gray = _to_uint8(image).astype(np.float32)
    high = max(float(np.percentile(gray, 99.5)), 1.0)
    return np.clip(gray / high * 255, 0, 255).astype(np.uint8)


def _central_window(shape: tuple[int, int]) -> tuple[slice, slice]:
    height, width = shape
    return slice(height * 3 // 10, height * 7 // 10), slice(width * 3 // 10, width * 7 // 10)


def _center(shape: tuple[int, int]) -> tuple[float, float]:
    """좌심실은 영상 가운데에서 조금 오른쪽 아래에 있는 경우가 많다 (Sunnybrook 표본 기준)."""
    return shape[1] * 0.52, shape[0] * 0.53


def otsu_morph(image: np.ndarray) -> np.ndarray:
    gray = cv2.GaussianBlur(_stretch(image), (5, 5), 0)
    rows, cols = _central_window(gray.shape)
    threshold, _ = cv2.threshold(gray[rows, cols], 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    mask = (gray > threshold).astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    return _fill_holes(_nearest_component(mask.astype(bool), _center(gray.shape)))


def region_growing(image: np.ndarray) -> np.ndarray:
    gray = _stretch(image)
    smooth = cv2.GaussianBlur(gray, (0, 0), 4)
    cx, cy = _center(gray.shape)
    yy, xx = np.mgrid[0:gray.shape[0], 0:gray.shape[1]]
    near = (xx - cx) ** 2 + (yy - cy) ** 2 <= 22 ** 2   # 가운데 부근에서만 씨앗을 고른다
    seed_flat = int(np.argmax(np.where(near, smooth.astype(np.int16), -1)))
    seed = (seed_flat % gray.shape[1], seed_flat // gray.shape[1])
    base = cv2.GaussianBlur(gray, (5, 5), 0)
    seed_value = float(smooth[seed[1], seed[0]])
    tolerance = max(10, int(seed_value * 0.30))
    flood_mask = np.zeros((gray.shape[0] + 2, gray.shape[1] + 2), np.uint8)
    cv2.floodFill(base.copy(), flood_mask, seed, 255, loDiff=tolerance, upDiff=tolerance,
                  flags=4 | cv2.FLOODFILL_MASK_ONLY | cv2.FLOODFILL_FIXED_RANGE | (255 << 8))
    region = flood_mask[1:-1, 1:-1] > 0
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    region = cv2.morphologyEx(region.astype(np.uint8), cv2.MORPH_OPEN, kernel).astype(bool)
    return _fill_holes(_nearest_component(region, (float(seed[0]), float(seed[1]))))


def segment_lv_cavity(image: np.ndarray, method: str) -> np.ndarray:
    """method: OTSU_MORPH 또는 REGION_GROWING. 좌심실 내강 마스크(bool)."""
    if method == OTSU_MORPH:
        return otsu_morph(image)
    if method == REGION_GROWING:
        return region_growing(image)
    raise ValueError(f"알 수 없는 분할 방법입니다: {method}")


def predict_labels(image: np.ndarray, method: str) -> np.ndarray:
    """AI 모델 결과와 같은 모양의 클래스 지도 (1 = 좌심실 내강)."""
    labels = np.zeros(np.asarray(image).shape, np.uint8)
    labels[segment_lv_cavity(image, method)] = 1
    return labels
