"""Research-only cardiac cine MRI ONNX inference for Sunnybrook PACS.

Reference preprocessing: intensity 1st-99.5th percentile [0,1], 1.367 mm
isotropic in-plane spacing, center crop / zero pad to 224 x 224.
Model: xf4j/cmrsegmentation (Cine MobileUNetV2). Confirm the model
class-ID meaning against its official implementation before clinical naming.
"""
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
import pydicom

TARGET_SPACING_MM = 1.367
MODEL_SIZE = 224


def _normalize(image: np.ndarray) -> np.ndarray:
    image = np.asarray(image, dtype=np.float32)
    p_low, p_high = np.percentile(image, (1.0, 99.5))
    if not np.isfinite(p_low) or not np.isfinite(p_high) or p_high <= p_low:
        raise ValueError("MRI 이미지의 밝기 범위를 정규화할 수 없습니다.")
    return np.clip((image - p_low) / (p_high - p_low), 0.0, 1.0)


def _to_model_grid(image: np.ndarray, spacing: tuple[float, float]):
    """Return 224 x 224 float image plus exact inverse-mapping metadata."""
    rows, cols = image.shape
    row_mm, col_mm = spacing
    if row_mm <= 0 or col_mm <= 0:
        raise ValueError("DICOM PixelSpacing 값이 올바르지 않습니다.")

    target_rows = max(1, round(rows * row_mm / TARGET_SPACING_MM))
    target_cols = max(1, round(cols * col_mm / TARGET_SPACING_MM))
    normalized = _normalize(image)
    resampled = cv2.resize(
        normalized, (target_cols, target_rows), interpolation=cv2.INTER_LINEAR
    )

    source_y = max(0, (target_rows - MODEL_SIZE) // 2)
    source_x = max(0, (target_cols - MODEL_SIZE) // 2)
    dest_y = max(0, (MODEL_SIZE - target_rows) // 2)
    dest_x = max(0, (MODEL_SIZE - target_cols) // 2)
    copy_h = min(target_rows, MODEL_SIZE)
    copy_w = min(target_cols, MODEL_SIZE)

    network_input = np.zeros((MODEL_SIZE, MODEL_SIZE), dtype=np.float32)
    network_input[dest_y:dest_y+copy_h, dest_x:dest_x+copy_w] = (
        resampled[source_y:source_y+copy_h, source_x:source_x+copy_w]
    )
    geometry = {
        "shape": (rows, cols),
        "resampled_shape": (target_rows, target_cols),
        "source_y": source_y,
        "source_x": source_x,
        "dest_y": dest_y,
        "dest_x": dest_x,
        "copy_h": copy_h,
        "copy_w": copy_w,
    }
    return network_input[None, None, :, :], geometry


def _restore_label_map(label_map: np.ndarray, geometry: dict) -> np.ndarray:
    rows, cols = geometry["resampled_shape"]
    native_grid = np.zeros((rows, cols), dtype=np.uint8)
    sy = geometry["source_y"]
    sx = geometry["source_x"]
    dy = geometry["dest_y"]
    dx = geometry["dest_x"]
    h = geometry["copy_h"]
    w = geometry["copy_w"]
    native_grid[sy:sy+h, sx:sx+w] = label_map[dy:dy+h, dx:dx+w]
    original_rows, original_cols = geometry["shape"]
    return cv2.resize(
        native_grid,
        (original_cols, original_rows),
        interpolation=cv2.INTER_NEAREST,
    )


def load_model(model_file: str | Path) -> ort.InferenceSession:
    model_file = Path(model_file)
    if not model_file.is_file() or model_file.stat().st_size < 1_000_000:
        raise FileNotFoundError(
            f"실제 Cine ONNX 모델 파일을 찾을 수 없습니다: {model_file}"
        )
    return ort.InferenceSession(
        str(model_file), providers=["CPUExecutionProvider"]
    )


def predict_dicom(dicom_file: str | Path, session: ort.InferenceSession) -> np.ndarray:
    """Return per-pixel AI class labels (0 = background) in DICOM pixel grid."""
    dicom = pydicom.dcmread(str(dicom_file))
    pixels = dicom.pixel_array
    if pixels.ndim != 2:
        raise ValueError("현재 1장짜리 2D DICOM 영상만 지원합니다.")
    spacing = getattr(dicom, "PixelSpacing", None)
    if spacing is None or len(spacing) != 2:
        raise ValueError("DICOM PixelSpacing 정보가 없어 정확한 AI 전처리를 할 수 없습니다.")

    input_tensor, geometry = _to_model_grid(
        pixels, (float(spacing[0]), float(spacing[1]))
    )
    input_name = session.get_inputs()[0].name
    result = session.run(None, {input_name: np.ascontiguousarray(input_tensor)})[0]
    if (
        result.ndim != 4
        or result.shape[0] != 1
        or result.shape[2:] != (MODEL_SIZE, MODEL_SIZE)
        or result.shape[1] < 2
    ):
        raise ValueError(f"지원되지 않는 모델 출력 형태: {result.shape}")
    label_map = np.argmax(result[0], axis=0).astype(np.uint8)
    return _restore_label_map(label_map, geometry)


def overlay_ai(image: np.ndarray, labels: np.ndarray, opacity: float = 0.40) -> np.ndarray:
    """Overlay raw class IDs without asserting unverified anatomical mappings."""
    if image.ndim != 2 or image.shape != labels.shape:
        raise ValueError("원본 MRI와 AI 마스크의 크기가 같아야 합니다.")
    if image.dtype != np.uint8:
        image = np.clip(image, 0, 255).astype(np.uint8)
    overlay = cv2.cvtColor(image, cv2.COLOR_GRAY2RGB)
    palette = {1: (255, 90, 90), 2: (65, 225, 135), 3: (80, 165, 255)}
    for class_id, rgb in palette.items():
        selected = labels == class_id
        if selected.any():
            blended = (
                overlay[selected].astype(np.float32) * (1.0 - opacity)
                + np.asarray(rgb, dtype=np.float32) * opacity
            )
            overlay[selected] = np.rint(blended).astype(np.uint8)
    return overlay


def dice_score(pred_mask: np.ndarray, gt_mask: np.ndarray) -> float:
    pred_mask, gt_mask = np.asarray(pred_mask, bool), np.asarray(gt_mask, bool)
    if pred_mask.shape != gt_mask.shape:
        raise ValueError("Dice 계산용 마스크의 크기가 다릅니다.")
    den = np.count_nonzero(pred_mask) + np.count_nonzero(gt_mask)
    if den == 0:
        return 1.0
    return float(2 * np.count_nonzero(pred_mask & gt_mask) / den)


def contour_mask(shape: tuple[int, int], points: np.ndarray) -> np.ndarray:
    mask = np.zeros(shape, dtype=np.uint8)
    cv2.fillPoly(mask, [np.rint(points).astype(np.int32)], 1)
    return mask.astype(bool)
