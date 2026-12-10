"""모든 역할이 쓰는 영상 보기 도우미 (창 조절, 화면 저장).

Streamlit에 의존하지 않는 순수 함수만 둔다. 입력 영상은 dicom_loader.load_dicom이
돌려주는 표시용 uint8(0~255) 영상이다.

창 조절(window level/width)
- level(중심)과 width(폭)로 [level - width/2, level + width/2] 구간을 0~255로 늘린다.
- 구간 밖은 0 또는 255로 자른다.
- DEFAULT_LEVEL=127.5, DEFAULT_WIDTH=255이면 구간이 [0, 255]라 영상이 그대로 나온다.
"""

from __future__ import annotations

import io
import re

import numpy as np
from PIL import Image

from src.imaging.contour import draw_contours

DEFAULT_LEVEL = 127.5  # 바꾸지 않음을 뜻하는 창 중심
DEFAULT_WIDTH = 255.0  # 바꾸지 않음을 뜻하는 창 폭
MIN_AUTO_WIDTH = 1.0  # 자동 창 폭의 최솟값 (0으로 나누기 방지)
AUTO_PERCENTILES = (1, 99)  # 자동 창 조절에 쓰는 하위·상위 백분위수

_UNSAFE_NAME_CHARS = re.compile(r"[^A-Za-z0-9_-]")


# ==========================================
# 1. 창 조절 (밝기/대비)
# ==========================================

def apply_window(
    image: np.ndarray,
    level: float = DEFAULT_LEVEL,
    width: float = DEFAULT_WIDTH,
) -> np.ndarray:
    """표시용 영상에 창 조절을 적용한다. 결과는 같은 모양의 uint8 영상."""

    level = float(level)
    width = float(width)

    if not np.isfinite(level) or not np.isfinite(width):
        raise ValueError("창 중심과 폭은 숫자여야 합니다.")

    if width <= 0:
        raise ValueError("창 폭은 0보다 커야 합니다.")

    low = level - width / 2
    scaled = (np.asarray(image, dtype=np.float32) - low) / width * 255.0

    return np.clip(np.rint(scaled), 0, 255).astype(np.uint8)


def auto_window(image: np.ndarray) -> tuple[float, float]:
    """1~99 백분위수 구간으로 (창 중심, 창 폭)을 제안한다. ("자동" 버튼용)

    값이 모두 같은 영상처럼 구간을 정할 수 없으면 바꾸지 않는 기본값을 돌려준다.
    """

    pixels = np.asarray(image, dtype=np.float32)

    if pixels.size == 0:
        return DEFAULT_LEVEL, DEFAULT_WIDTH

    low, high = (float(v) for v in np.percentile(pixels, AUTO_PERCENTILES))

    if high - low < MIN_AUTO_WIDTH:
        return DEFAULT_LEVEL, DEFAULT_WIDTH

    return round((low + high) / 2, 1), round(high - low, 1)


# ==========================================
# 2. 현재 화면 저장 (PNG)
# ==========================================

def to_png_bytes(image: np.ndarray, contours: dict | None = None) -> bytes:
    """현재 프레임을 PNG 바이트로 만든다. 윤곽선이 있으면 그려서 저장한다.

    image: 2D 흑백 또는 (H, W, 3) RGB uint8 영상
    contours: {"inner": 좌표, "outer": 좌표} (흑백 영상에만 그릴 수 있다)
    """

    image = np.asarray(image)

    if image.dtype != np.uint8:
        raise ValueError("uint8 영상만 저장할 수 있습니다.")

    is_gray = image.ndim == 2
    is_rgb = image.ndim == 3 and image.shape[2] == 3

    if not (is_gray or is_rgb):
        raise ValueError("흑백(2D) 또는 RGB 영상만 저장할 수 있습니다.")

    if contours:
        if not is_gray:
            raise ValueError("윤곽선은 흑백 영상에만 그릴 수 있습니다.")
        image = draw_contours(image, contours)

    buffer = io.BytesIO()
    Image.fromarray(image).save(buffer, format="PNG")
    return buffer.getvalue()


def _safe_part(text) -> str:
    """파일 이름에 쓸 수 있는 글자(영문, 숫자, _, -)만 남긴다."""

    return _UNSAFE_NAME_CHARS.sub("", str(text))


def snapshot_filename(case_id, slice_no, phase, suffix="") -> str:
    """저장 파일 이름. 예: SC-HF-I-01_s05_p03.png, SC-HF-I-01_s05_p03_contour.png"""

    case_part = _safe_part(case_id) or "case"
    name = f"{case_part}_s{int(slice_no):02d}_p{int(phase):02d}"

    suffix_part = _safe_part(suffix).strip("_-")
    if suffix_part:
        name += f"_{suffix_part}"

    return f"{name}.png"
