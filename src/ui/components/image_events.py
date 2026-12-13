"""영상 탭·좌심실 기능 탭 컴포넌트가 보낸 이벤트를 처리한다.

화면(JS)은 눌린 것을 {id, type, payload}로 알려 주기만 하고, 값을 정하고 범위를 맞추는 일은 모두 여기
(Python)에서 한다. 같은 id는 두 번 처리하지 않는다 (case_events.already_seen).

state는 st.session_state 또는 같은 방식으로 쓰는 dict다 (테스트에서 직접 넘긴다). 키 이름은 케이스 화면의
다른 곳(case_events.jump_to, review_page)과 같다: slice_<케이스>, phase_<케이스>_<단면>, view_algorithm.
"""

from __future__ import annotations

from src.imaging import viewing
from src.ui.components import case_events

LEVEL_KEY = "view_level"
WIDTH_KEY = "view_width"
VIEW_KEY = "img_view"          # {"cmp", "roi", "exp", "ai"} 영상 위 표시 켜고 끄기
PARAMS_KEY = "img_params"      # {알고리즘: {설정 이름: 값}}
FLASH_KEY = "img_flash"        # 오른쪽 칸 맨 위에 잠깐 보이는 안내 (한 번 보이고 지워진다)
ROI_PREFIX = "img_roi_"        # img_roi_<케이스>: {"x", "y", "w", "h"} 영상 픽셀 좌표
ROI_MODE_KEY = "img_roi_mode"  # box(직접 고르기) | inner | myocardium | outer (전문가 윤곽 안쪽)
ROI_MODES = ("box", "inner", "myocardium", "outer")
SAVED_KEY = "img_png_saved"    # PNG 저장 알림 (한 번 보이고 지워진다)

ALGORITHMS = ("Original", "CLAHE", "Gaussian Blur", "Canny Edge")
# 알고리즘마다 (설정 이름, 화면 이름, 최소, 최대, 간격, 기본값). 첫 줄이 시안의 설정값이고 아래는 이 앱이 더 가진 설정
PARAM_SPECS = {
    "CLAHE": (("clip_limit", "Clip Limit", 1.0, 10.0, 0.5, 2.0), ("tile_size", "Tile Grid Size", 2, 16, 1, 8)),
    "Gaussian Blur": (("sigma", "Sigma", 0.0, 5.0, 0.5, 1.0), ("kernel_size", "Kernel Size", 3, 15, 2, 5)),
    "Canny Edge": (("low", "Low Threshold", 0, 250, 5, 50), ("high", "High Threshold", 1, 300, 5, 150)),
}
TOGGLES = ("cmp", "roi", "exp", "ai")
DEFAULT_TOGGLES = {"cmp": True, "roi": True, "exp": True, "ai": True}
MIN_ROI = 4  # 영상 픽셀


def view_toggles(state) -> dict:
    return {**DEFAULT_TOGGLES, **(state[VIEW_KEY] if VIEW_KEY in state else {})}


def current_params(state, algo: str) -> dict:
    """알고리즘의 설정값 (고른 값이 없으면 기본값). 범위를 벗어나거나 규칙에 어긋나면 맞춘다."""
    specs = PARAM_SPECS.get(algo, ())
    saved = (state[PARAMS_KEY] if PARAMS_KEY in state else {}).get(algo, {})
    values = {}
    for key, _label, low, high, step, default in specs:
        raw = saved.get(key, default)
        value = min(max(float(raw), low), high)
        values[key] = value if isinstance(default, float) else int(round(value))
    if algo == "Gaussian Blur" and values["kernel_size"] % 2 == 0:
        values["kernel_size"] += 1
    if algo == "Canny Edge" and values["low"] >= values["high"]:
        values["high"] = min(values["low"] + 1, 300)
        values["low"] = min(values["low"], values["high"] - 1)
    return values


def default_roi(width: int, height: int) -> dict:
    """처음 ROI: 시안의 점선 상자 (영상의 38%, 36% 위치, 크기 22%)."""
    return {"x": round(width * 0.38), "y": round(height * 0.36), "w": round(width * 0.22), "h": round(height * 0.22)}


def clamp_roi(roi: dict, width: int, height: int) -> dict:
    w = int(min(max(round(roi["w"]), MIN_ROI), width))
    h = int(min(max(round(roi["h"]), MIN_ROI), height))
    x = int(min(max(round(roi["x"]), 0), width - w))
    y = int(min(max(round(roi["y"]), 0), height - h))
    return {"x": x, "y": y, "w": w, "h": h}


def _num(value, default=None):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if number == number and abs(number) != float("inf") else default


def _set_slice(state, case_id: str, slices: list, target) -> None:
    """단면을 바꾼다. 위상은 그대로 이어 간다 (단면마다 따로 기억하는 위상 키에 복사)."""
    target = int(_num(target, 0))
    if target not in slices:
        return
    key = f"slice_{case_id}"
    old = state[key] if key in state else None
    if old is not None and f"phase_{case_id}_{old}" in state:
        state[f"phase_{case_id}_{target}"] = state[f"phase_{case_id}_{old}"]
    state[key] = target


def handle(event, ctx: dict, state) -> None:
    if not isinstance(event, dict) or case_events.already_seen(state, event.get("id")):
        return
    kind, payload = event.get("type"), event.get("payload") or {}
    case_id = ctx.get("case_id")
    slices = list(ctx.get("slices") or [])
    if not case_id or not slices:
        return

    if kind == "slice":
        _set_slice(state, case_id, slices, payload.get("slice"))
    elif kind == "lv_slice":
        _set_slice(state, case_id, slices, payload.get("slice"))
        state[FLASH_KEY] = f"단면 {int(_num(payload.get('slice'), 0))}로 맞췄습니다. 영상 탭에서 볼 수 있습니다."
        case_events.set_open_tab(state, "img")  # 시안처럼 영상 탭까지 이동한다
    elif kind == "phase":
        current = state[f"slice_{case_id}"] if f"slice_{case_id}" in state else slices[0]
        count = int(ctx.get("phase_count") or 1)
        state[f"phase_{case_id}_{current}"] = int(min(max(_num(payload.get("phase"), 1), 1), count))
    elif kind == "algo":
        algo = payload.get("algo")
        if algo in ALGORITHMS:
            state["view_algorithm"] = algo
    elif kind == "param":
        algo = state["view_algorithm"] if "view_algorithm" in state else "Original"
        names = {spec[0] for spec in PARAM_SPECS.get(algo, ())}
        key, value = payload.get("key"), _num(payload.get("value"))
        if key in names and value is not None:
            saved = dict(state[PARAMS_KEY]) if PARAMS_KEY in state else {}
            saved[algo] = {**saved.get(algo, {}), key: value}
            state[PARAMS_KEY] = saved
    elif kind == "toggle":
        key = payload.get("key")
        if key in TOGGLES:
            state[VIEW_KEY] = {**view_toggles(state), key: bool(payload.get("value"))}
    elif kind == "window":
        level, width = _num(payload.get("level")), _num(payload.get("width"))
        if level is not None and width is not None:
            state[LEVEL_KEY] = float(min(max(level, 0.0), 255.0))
            state[WIDTH_KEY] = float(min(max(width, 1.0), 255.0))
    elif kind == "auto_window":
        image = ctx.get("image")
        if image is not None:
            level, width = viewing.auto_window(image)
            state[LEVEL_KEY], state[WIDTH_KEY] = float(level), float(width)
            state[FLASH_KEY] = "영상 밝기 분포에 맞춰 밝기, 대비를 조정했습니다"
    elif kind == "roi":
        shape = ctx.get("shape")
        values = {k: _num(payload.get(k)) for k in ("x", "y", "w", "h")}
        if shape and None not in values.values():
            height, width = shape
            state[ROI_PREFIX + case_id] = clamp_roi(values, width, height)
    elif kind == "roi_mode":
        if payload.get("mode") in ROI_MODES:
            state[ROI_MODE_KEY] = payload["mode"]
    elif kind == "png":
        state[SAVED_KEY] = str(payload.get("name") or "")[:120]
