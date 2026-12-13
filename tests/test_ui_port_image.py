"""2단계 영상 탭·좌심실 기능 탭 이식(src/ui/step2_image.py, components/image_events.py)의 Python 쪽 테스트.

화면(JS)은 눌린 것을 이벤트로 알려 주기만 하므로, 값을 정하는 규칙(범위 맞추기, 허용 목록, 같은 이벤트 한 번만)을 확인한다.
"""

import numpy as np
import pytest

from src.ui import step2_image
from src.ui.components import image_events as ev

CTX = {"case_id": "SC-X-01", "slices": [1, 2, 3, 4], "phase_count": 20, "shape": (256, 256), "image": None}


def run(state, kind, payload=None, event_id=None):
    ev.handle({"id": event_id or f"{kind}-{len(state)}-{np.random.randint(1e9)}", "type": kind, "payload": payload or {}},
              CTX, state)


# ── 설정값 ──────────────────────────────────────────
def test_params_default_and_clamped_to_range():
    assert ev.current_params({}, "CLAHE") == {"clip_limit": 2.0, "tile_size": 8}
    assert ev.current_params({}, "Original") == {}
    state = {ev.PARAMS_KEY: {"CLAHE": {"clip_limit": 99, "tile_size": 1}}}
    assert ev.current_params(state, "CLAHE") == {"clip_limit": 10.0, "tile_size": 2}


def test_gaussian_kernel_is_odd_and_canny_high_stays_above_low():
    state = {ev.PARAMS_KEY: {"Gaussian Blur": {"kernel_size": 6}, "Canny Edge": {"low": 200, "high": 100}}}
    assert ev.current_params(state, "Gaussian Blur")["kernel_size"] % 2 == 1
    canny = ev.current_params(state, "Canny Edge")
    assert canny["low"] < canny["high"]


def test_three_or_more_algorithms_with_settings():
    assert len(ev.ALGORITHMS) >= 4 and set(ev.PARAM_SPECS) == {"CLAHE", "Gaussian Blur", "Canny Edge"}
    gray = (np.arange(256 * 256).reshape(256, 256) % 251).astype(np.uint8)
    for algo in ev.PARAM_SPECS:
        out = step2_image.process_image(gray, algo, ev.current_params({}, algo))
        assert out.shape == gray.shape and out.dtype == np.uint8
    assert step2_image.process_image(gray, "Original", {}) is gray


# ── 이벤트 ──────────────────────────────────────────
def test_slice_event_keeps_phase_and_rejects_unknown_slice():
    state = {"slice_SC-X-01": 2, "phase_SC-X-01_2": 7}
    run(state, "slice", {"slice": 3})
    assert state["slice_SC-X-01"] == 3 and state["phase_SC-X-01_3"] == 7
    run(state, "slice", {"slice": 99})
    assert state["slice_SC-X-01"] == 3


def test_phase_event_is_clamped():
    state = {"slice_SC-X-01": 1}
    run(state, "phase", {"phase": 99})
    assert state["phase_SC-X-01_1"] == 20
    run(state, "phase", {"phase": -4})
    assert state["phase_SC-X-01_1"] == 1


def test_algo_and_param_whitelist():
    state = {}
    run(state, "algo", {"algo": "Canny Edge"})
    assert state["view_algorithm"] == "Canny Edge"
    run(state, "algo", {"algo": "rm -rf"})
    assert state["view_algorithm"] == "Canny Edge"
    run(state, "param", {"key": "low", "value": 80})
    run(state, "param", {"key": "unknown", "value": 1})
    run(state, "param", {"key": "high", "value": "abc"})
    assert state[ev.PARAMS_KEY] == {"Canny Edge": {"low": 80.0}}


def test_toggle_window_and_png_events():
    state = {}
    run(state, "toggle", {"key": "cmp", "value": False})
    run(state, "toggle", {"key": "nope", "value": True})
    assert ev.view_toggles(state) == {"cmp": False, "roi": True, "exp": True, "ai": True}
    run(state, "window", {"level": 500, "width": -3})
    assert state[ev.LEVEL_KEY] == 255.0 and state[ev.WIDTH_KEY] == 1.0
    run(state, "png", {"name": "SC-X-01_s03_p07.png"})
    assert state[ev.SAVED_KEY] == "SC-X-01_s03_p07.png"


def test_roi_event_is_clamped_to_image_and_records_box():
    state = {}
    run(state, "roi", {"x": -20, "y": 250, "w": 80, "h": 80})
    roi = state[ev.ROI_PREFIX + "SC-X-01"]
    assert roi == {"x": 0, "y": 176, "w": 80, "h": 80}
    run(state, "roi", {"x": 10, "y": 10, "w": 1, "h": 1})
    assert state[ev.ROI_PREFIX + "SC-X-01"]["w"] == ev.MIN_ROI
    default = ev.default_roi(256, 256)
    assert default == {"x": 97, "y": 92, "w": 56, "h": 56}  # 시안: 38%, 36%, 22%


def test_roi_mode_whitelist():
    state = {}
    run(state, "roi_mode", {"mode": "myocardium"})
    run(state, "roi_mode", {"mode": "x"})
    assert state[ev.ROI_MODE_KEY] == "myocardium"


def test_same_event_id_is_handled_once():
    state = {"slice_SC-X-01": 1}
    run(state, "slice", {"slice": 2}, event_id="same")
    state["slice_SC-X-01"] = 4
    run(state, "slice", {"slice": 2}, event_id="same")
    assert state["slice_SC-X-01"] == 4


def test_auto_window_uses_current_image():
    state = {}
    image = np.tile(np.linspace(40, 200, 256).astype(np.uint8), (256, 1))
    ev.handle({"id": "aw", "type": "auto_window", "payload": {}}, {**CTX, "image": image}, state)
    assert 0 < state[ev.WIDTH_KEY] < 255 and ev.FLASH_KEY in state


# ── ROI 수치 ────────────────────────────────────────
def test_hist_heights_are_18_small_bars():
    heights = step2_image.hist_heights(np.bincount(np.array([10, 10, 10, 200, 201, 255]), minlength=256))
    assert len(heights) == step2_image.HIST_BARS and max(heights) == step2_image.HIST_MAX_PX
    assert all(0 <= h <= step2_image.HIST_MAX_PX for h in heights)


def test_roi_summary_text():
    result = {"mean": 118.64, "std": 21.3, "area": 1000, "x": 5, "y": 6, "width": 40, "height": 25,
              "histogram": np.ones(256, dtype=int)}
    out = step2_image.roi_summary(result, (1.5, 1.5))
    assert out["mean"] == "118.6" and out["std"] == "21.3" and out["area"] == "2,250 mm²"
    assert "x 5" in out["box"] and "40 × 25" in out["box"]
    assert step2_image.roi_summary(result, None)["area"] == "1,000 px²"


def test_available_regions_follow_expert_contours():
    ring = np.array([[0, 0], [9, 0], [9, 9]], dtype=np.float32)
    assert step2_image.available_regions({}) == []
    assert step2_image.available_regions({"inner": ring}) == ["inner"]
    assert step2_image.available_regions({"inner": ring, "outer": ring}) == ["inner", "myocardium", "outer"]


@pytest.mark.parametrize("points,expected", [(np.array([[0.0, 0.0], [255.0, 255.0]]), [[0.2, 0.2], [99.8, 99.8]])])
def test_norm_points_are_percent_of_image(points, expected):
    assert step2_image._norm(points, 256, 256) == expected
