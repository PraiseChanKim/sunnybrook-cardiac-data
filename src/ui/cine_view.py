"""한 단면의 cine 프레임을 브라우저에서 재생하는 플레이어.

서버가 프레임마다 rerun하면 느리므로 프레임 전체를 PNG(base64)로 한 번에 보내고,
streamlit.components.v1.html 안의 JS가 재생/정지, 속도, 위상 슬라이더, 반복 재생을 처리한다.
"""

from __future__ import annotations

import base64
import html
import io
import json
from pathlib import Path

import numpy as np
import streamlit as st
import streamlit.components.v1 as components
from PIL import Image

from src.imaging import cine

SPEEDS = (0.5, 1.0, 2.0)
DEFAULT_INTERVAL_MS = 40.0  # TriggerTime이 없을 때 1x 속도 (25fps)
CONTROLS_HEIGHT = 64  # 영상 아래 컨트롤 영역 높이 (px)


def encode_png_base64(image: np.ndarray) -> str:
    """2D 흑백 또는 RGB uint8 배열을 PNG base64 문자열로 만든다."""

    buffer = io.BytesIO()
    Image.fromarray(np.asarray(image, dtype=np.uint8)).save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


@st.cache_data(show_spinner="cine 단면을 정리하는 중...", max_entries=32)
def load_case_series(dicom_root: str, case_id: str) -> dict[int, list[cine.CineFrame]]:
    """케이스를 단면 번호 → 위상 순 프레임 목록으로 묶는다. (캐시)"""

    return cine.group_case_cine(dicom_root, case_id)


@st.cache_data(show_spinner="cine 프레임을 읽는 중...", max_entries=32)
def load_slice_pngs(
    paths: tuple[str, ...],
    case_id: str | None,
    contour_root: str | None,
    overlay: bool,
) -> tuple[list[str], list[bool]]:
    """한 단면의 프레임을 읽어 PNG base64 목록과 윤곽 유무를 돌려준다. (캐시)"""

    frames = [cine.CineFrame(i, Path(p), 0.0) for i, p in enumerate(paths, start=1)]
    images, has_contour = cine.load_slice_frames(
        frames, contour_root=contour_root, case_id=case_id, overlay=overlay
    )
    return [encode_png_base64(image) for image in images], has_contour


def build_player_html(
    frames_b64: list[str],
    has_contour: list[bool] | None = None,
    *,
    size: int = 384,
    interval_ms: float = DEFAULT_INTERVAL_MS,
    start_phase: int = 1,
    loop: bool = True,
    autoplay: bool = False,
    title: str = "",
) -> str:
    """플레이어 HTML 문자열을 만든다. (Streamlit 없이 테스트 가능)"""

    if not frames_b64:
        raise ValueError("재생할 프레임이 없습니다.")

    count = len(frames_b64)
    has_contour = list(has_contour or [False] * count)
    start = min(max(int(start_phase), 1), count)

    # 윤곽이 있는 위상 표시 점 (슬라이더 범위에 맞춰 위치)
    dots = "".join(
        f'<span class="dot" style="left:{(i / (count - 1) * 100) if count > 1 else 0:.3f}%"'
        f' title="위상 {i + 1}: 전문가 윤곽"></span>'
        for i, flag in enumerate(has_contour)
        if flag
    )
    speed_options = "".join(
        f'<option value="{s}"{" selected" if s == 1.0 else ""}>{s:g}x</option>'
        for s in SPEEDS
    )
    title_html = f'<div class="title">{html.escape(title)}</div>' if title else ""

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: transparent; font-family: "Source Sans Pro", sans-serif;
          color: rgb(240, 238, 234); }}
  .player {{ width: {size}px; border-radius: 6px; overflow: hidden;
             background: rgb(45, 43, 39); }}
  .title {{ font-size: 12px; padding: 4px 10px; color: rgb(190, 186, 178); }}
  .screen {{ width: {size}px; height: {size}px; background: #000;
             display: flex; align-items: center; justify-content: center; }}
  .screen img {{ max-width: 100%; max-height: 100%; image-rendering: auto; }}
  .controls {{ display: flex; align-items: center; gap: 8px; padding: 8px 10px 4px;
               height: {CONTROLS_HEIGHT - 16}px; }}
  button {{ width: 32px; height: 28px; border: none; border-radius: 4px; cursor: pointer;
            background: rgb(207, 66, 80); color: #fff; font-size: 14px; flex: none; }}
  button:hover {{ filter: brightness(1.1); }}
  .track {{ position: relative; flex: 1; min-width: 60px; }}
  input[type=range] {{ width: 100%; margin: 0; accent-color: rgb(207, 66, 80); }}
  .dots {{ position: relative; height: 6px; margin: 0 7px; }}
  .dot {{ position: absolute; top: 1px; width: 4px; height: 4px; margin-left: -2px;
          border-radius: 50%; background: rgb(0, 220, 120); }}
  .label {{ font-size: 12px; white-space: nowrap; min-width: 64px; text-align: center;
            font-variant-numeric: tabular-nums; }}
  select {{ background: rgb(62, 59, 54); color: inherit; border: 1px solid rgb(80, 76, 70);
            border-radius: 4px; font-size: 12px; padding: 2px; flex: none; }}
</style></head><body>
<div class="player">
  {title_html}
  <div class="screen"><img id="frame" alt="cine frame"></div>
  <div class="controls">
    <button id="play" title="재생/정지">&#9654;</button>
    <div class="track">
      <input id="slider" type="range" min="1" max="{count}" value="{start}" step="1">
      <div class="dots">{dots}</div>
    </div>
    <span class="label" id="label"></span>
    <select id="speed" title="재생 속도">{speed_options}</select>
  </div>
</div>
<script>
  const frames = {json.dumps(frames_b64)};
  const contour = {json.dumps(has_contour)};
  const baseInterval = {float(interval_ms)};
  const loop = {json.dumps(bool(loop))};
  const img = document.getElementById("frame");
  const slider = document.getElementById("slider");
  const label = document.getElementById("label");
  const playBtn = document.getElementById("play");
  const speed = document.getElementById("speed");
  // 디코딩을 미리 해 두어 재생 중 깜빡임을 줄인다.
  const sources = frames.map(b => "data:image/png;base64," + b);
  sources.forEach(src => {{ const i = new Image(); i.src = src; }});
  let phase = {start};
  let timer = null;

  function show(p) {{
    phase = p;
    img.src = sources[p - 1];
    slider.value = p;
    label.textContent = "위상 " + p + " / " + frames.length + (contour[p - 1] ? " ●" : "");
  }}
  function stop() {{
    if (timer) clearInterval(timer);
    timer = null;
    playBtn.innerHTML = "&#9654;";
  }}
  function start() {{
    stop();
    if (!loop && phase >= frames.length) show(1);
    timer = setInterval(() => {{
      if (phase < frames.length) show(phase + 1);
      else if (loop) show(1);
      else stop();
    }}, baseInterval / parseFloat(speed.value));
    playBtn.innerHTML = "&#10074;&#10074;";
  }}
  playBtn.addEventListener("click", () => (timer ? stop() : start()));
  slider.addEventListener("input", () => {{ stop(); show(parseInt(slider.value, 10)); }});
  speed.addEventListener("change", () => {{ if (timer) start(); }});
  show(phase);
  if ({json.dumps(bool(autoplay))} && frames.length > 1) start();
</script>
</body></html>"""


def render_cine_frames(
    frames_b64: list[str],
    has_contour: list[bool] | None = None,
    *,
    size: int = 384,
    interval_ms: float = DEFAULT_INTERVAL_MS,
    start_phase: int = 1,
    loop: bool = True,
    autoplay: bool = False,
    title: str = "",
) -> None:
    """이미 PNG base64로 만든 프레임 목록을 플레이어로 그린다."""

    player = build_player_html(
        frames_b64,
        has_contour,
        size=size,
        interval_ms=interval_ms,
        start_phase=start_phase,
        loop=loop,
        autoplay=autoplay,
        title=title,
    )
    height = size + CONTROLS_HEIGHT + (22 if title else 0) + 8
    components.html(player, width=size + 4, height=height)


def render_cine_player(
    frames: list[cine.CineFrame],
    *,
    case_id: str | None = None,
    contour_root=None,
    overlay: bool = False,
    size: int = 384,
    start_phase: int = 1,
    loop: bool = True,
    autoplay: bool = False,
    title: str = "",
) -> list[bool]:
    """한 단면(group_case_cine 결과의 값 하나)을 cine 플레이어로 재생한다.

    1x 속도는 TriggerTime 간격(실제 심장 박동 속도)을 따른다.
    Returns: 위상별 전문가 윤곽 유무 (화면에서 안내 문구 등에 쓸 수 있다)
    """

    if not frames:
        st.info("이 단면에는 재생할 프레임이 없습니다.")
        return []

    frames_b64, has_contour = load_slice_pngs(
        tuple(str(frame.path) for frame in frames),
        case_id,
        None if contour_root is None else str(contour_root),
        bool(overlay),
    )
    render_cine_frames(
        frames_b64,
        has_contour,
        size=size,
        interval_ms=cine.frame_interval_ms(frames) or DEFAULT_INTERVAL_MS,
        start_phase=start_phase,
        loop=loop,
        autoplay=autoplay,
        title=title,
    )
    return has_contour
