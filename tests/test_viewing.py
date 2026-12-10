import io

import numpy as np
import pytest
from PIL import Image

from src.imaging import viewing


def gradient():
    return np.arange(256, dtype=np.uint8).reshape(16, 16)


def test_default_window_keeps_image():
    image = gradient()
    result = viewing.apply_window(image, viewing.DEFAULT_LEVEL, viewing.DEFAULT_WIDTH)

    assert result.dtype == np.uint8
    assert np.array_equal(result, image)
    assert np.array_equal(viewing.apply_window(image), image)


def test_narrow_window_stretches_and_clips():
    image = np.array([[0, 50, 100, 150, 200, 255]], np.uint8)
    # 구간 [50, 150] → [0, 255]
    result = viewing.apply_window(image, level=100, width=100)

    assert result.tolist() == [[0, 0, 128, 255, 255, 255]]


def test_window_works_on_rgb_shape():
    image = np.full((4, 4, 3), 100, np.uint8)
    result = viewing.apply_window(image, level=100, width=50)

    assert result.shape == (4, 4, 3) and result.dtype == np.uint8
    assert np.all(result == 128)


@pytest.mark.parametrize("width", [0, -10, float("nan")])
def test_invalid_window_width(width):
    with pytest.raises(ValueError, match="창"):
        viewing.apply_window(gradient(), 100, width)


def test_auto_window_uses_percentiles():
    image = np.zeros((10, 10), np.uint8)
    image[:, 5:] = 200
    level, width = viewing.auto_window(image)

    assert (level, width) == (100.0, 200.0)
    windowed = viewing.apply_window(image, level, width)
    assert windowed.min() == 0 and windowed.max() == 255


def test_auto_window_ignores_outliers():
    image = np.full((100, 100), 100, np.uint8)
    image[:50] = 50
    image[0, 0] = 255  # 백분위수 밖의 튀는 값
    level, width = viewing.auto_window(image)

    assert level == pytest.approx(75.0)
    assert width == pytest.approx(50.0)


def test_auto_window_constant_image_returns_default():
    image = np.full((8, 8), 42, np.uint8)
    assert viewing.auto_window(image) == (viewing.DEFAULT_LEVEL, viewing.DEFAULT_WIDTH)
    assert viewing.auto_window(np.zeros((0, 0), np.uint8)) == (
        viewing.DEFAULT_LEVEL, viewing.DEFAULT_WIDTH
    )


def decode(data):
    return np.array(Image.open(io.BytesIO(data)))


def test_png_grayscale_round_trip():
    image = gradient()
    data = viewing.to_png_bytes(image)

    assert data.startswith(b"\x89PNG")
    assert np.array_equal(decode(data), image)


def test_png_rgb_round_trip():
    image = np.zeros((8, 8, 3), np.uint8)
    image[..., 0] = 255
    assert np.array_equal(decode(viewing.to_png_bytes(image)), image)


def test_png_draws_contours():
    image = np.zeros((32, 32), np.uint8)
    square = np.array([[5, 5], [25, 5], [25, 25], [5, 25]], np.float32)
    decoded = decode(viewing.to_png_bytes(image, {"inner": square}))

    assert decoded.shape == (32, 32, 3)
    # 내벽 윤곽은 초록색으로 그려진다.
    assert decoded[5, 15, 1] > 0 and decoded[5, 15, 0] == 0
    # 빈 dict는 윤곽 없음과 같다.
    assert decode(viewing.to_png_bytes(image, {})).shape == (32, 32)


def test_png_rejects_bad_input():
    with pytest.raises(ValueError, match="uint8"):
        viewing.to_png_bytes(np.zeros((4, 4), np.float32))
    with pytest.raises(ValueError, match="RGB"):
        viewing.to_png_bytes(np.zeros((4, 4, 4), np.uint8))
    with pytest.raises(ValueError, match="흑백"):
        viewing.to_png_bytes(
            np.zeros((4, 4, 3), np.uint8),
            {"inner": np.array([[0, 0], [3, 0], [3, 3]], np.float32)},
        )


def test_snapshot_filename():
    assert viewing.snapshot_filename("SC-HF-I-01", 5, 3) == "SC-HF-I-01_s05_p03.png"
    assert (
        viewing.snapshot_filename("SC-HF-I-01", 12, 20, suffix="contour")
        == "SC-HF-I-01_s12_p20_contour.png"
    )


def test_snapshot_filename_strips_unsafe_characters():
    name = viewing.snapshot_filename("../../etc/pa ss", 1, 2, suffix="_윤곽/..")

    assert name == "etcpass_s01_p02.png"
    assert viewing.snapshot_filename("한글", 1, 1) == "case_s01_p01.png"
