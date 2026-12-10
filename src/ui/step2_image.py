"""케이스 화면 2단계의 '영상' 탭과 '좌심실 기능' 탭 (시안 personal/han/design/ia-redesign.html).

- 영상 탭: 정사각 영상(처리하면 원본과 결과를 나란히), 영상 위 전문가 윤곽·AI 윤곽·ROI 점선 상자, 재생 줄,
  오른쪽 칸(단면과 위상, 표시, 밝기 창, 영상처리와 설정값, ROI 수치와 히스토그램), LLM 참고 코멘트
- 좌심실 기능 탭: EF와 용적, 단면별 면적 그래프, ED·ES 영상, 수식

화면은 custom component(components/image_ui.*)가 그리고, 값을 정하는 일(단면, 위상, 알고리즘, 설정값, ROI)과
계산(영상처리, ROI 통계, 윤곽, AI 추론)은 모두 이 모듈과 components/image_events.py(Python)가 한다.
계산 함수(src/imaging/*)는 그대로 부르기만 한다.
"""

from __future__ import annotations

import base64
import html
import io
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import streamlit as st
from PIL import Image

from src.backend import llm, users
from src.backend.access import GUEST
from src.backend.llm_payloads import image_payload, image_rows
from src.imaging import dicom_info, viewing
from src.imaging.contour import analyze_contour_roi, load_contours
from src.imaging.dicom_loader import load_dicom
from src.imaging.image_processing import apply_canny, apply_clahe, apply_gaussian_blur
from src.imaging.roi_analysis import analyze_roi
from src.ui.components import case_events, image_events, image_ui

ALGO_LABELS = {"Original": "원본", "CLAHE": "CLAHE", "Gaussian Blur": "Gaussian Blur", "Canny Edge": "Canny"}
REGION_NAMES = {"box": "직접 고르기", "inner": "좌심실 내강", "myocardium": "심근", "outer": "외벽 안쪽"}
MODEL_PATH = Path(__file__).resolve().parents[2] / "models" / "cine_model.onnx"
HIST_BARS = 18
HIST_MAX_PX = 46
MAX_POINTS = 70   # 윤곽선 한 개에 쓰는 점의 최대 수 (화면으로 보내는 양을 줄인다)

_CSS = """
<style>
/* 영상 탭 아래 LLM 참고 코멘트 (시안 .llm). 시안의 .ana처럼 최대 1240px, 가운데 */
.st-key-img_llm_wrap { max-width: 1240px; margin: 0 auto; }
.img-llm { margin-top: 34px; font-size: 14px; color: rgb(237,235,232); }
.img-llm .llm-head { display: flex; align-items: baseline; gap: 14px; margin-bottom: 10px; }
.img-llm .work-title { font-size: 12px; color: rgba(237,235,232,.42); letter-spacing: .04em; margin: 0; }
.img-llm .disc { font-size: 12px; color: rgba(237,235,232,.42); }
.img-llm .sub { font-size: 13px; color: rgba(237,235,232,.62); }
.img-llm .lr { display: grid; grid-template-columns: 170px 240px minmax(0, 1fr); gap: 16px; align-items: baseline; padding: 9px 0; border-bottom: 1px solid rgba(74,71,66,.4); font-size: 13px; }
.img-llm .lr-h { font-size: 12px; color: rgba(237,235,232,.42); padding-top: 0; }
.img-llm .lr b { font-weight: 600; }
.img-llm .lr .num { font-variant-numeric: tabular-nums; }
.img-llm .lr .txt { color: rgba(237,235,232,.86); font-size: 14px; line-height: 1.7; }
.img-llm .sum, .img-llm .cp { margin-top: 18px; font-size: 14px; color: rgba(237,235,232,.86); line-height: 1.8; }
.img-llm .sum b, .img-llm .cp b { display: block; color: rgb(237,235,232); font-weight: 600; font-size: 14px; margin-bottom: 2px; }
.img-llm .cp small { display: block; color: rgba(237,235,232,.55); font-size: 12px; padding-left: 14px; }
.img-llm .foot { font-size: 12px; color: rgba(237,235,232,.55); margin-top: 10px; }
.st-key-img_llm_btn { display: flex; justify-content: flex-end; }
.st-key-img_llm_btn button { background: transparent; border: 0; padding: 2px 4px; min-height: 0; color: #ff999c; }
.st-key-img_llm_btn button p { font-size: 14px; font-weight: 700; }
.st-key-img_llm_btn button:hover { background: transparent; color: #ff5a5f; text-decoration: underline; text-underline-offset: 4px; }
/* 탭 줄은 이제 오른쪽 옵션 칸 없이 영상 탭 전체 폭의 가운데 */
.st-key-viewer_tabs [role="tablist"] { transform: none; }
</style>
"""


# ── 지금 보는 곳 (단면, 위상, 알고리즘, 설정값) ─────────────────
def resolve_view(case_id: str, series: dict, ctx: dict, state=None) -> SimpleNamespace:
    """세션 값에서 지금 보는 곳을 정한다 (없으면 기본값, 3단계에서 돌아오면 ctx로 되살린다)."""
    state = st.session_state if state is None else state
    slices = list(series)
    key = f"slice_{case_id}"
    if key not in state or state[key] not in series:
        state[key] = ctx.get("slice") if ctx.get("slice") in series else slices[(len(slices) - 1) // 2]
    selected_slice = state[key]
    frames = series[selected_slice]
    count = len(frames)
    pkey = f"phase_{case_id}_{selected_slice}"
    if pkey not in state:
        state[pkey] = int(ctx["phase"]) if ctx.get("slice") == selected_slice and ctx.get("phase") else 1
    phase = int(min(max(int(state[pkey]), 1), count))
    state[pkey] = phase
    if "view_algorithm" not in state and ctx.get("algorithm") in image_events.ALGORITHMS:
        state["view_algorithm"] = ctx["algorithm"]
    algo = state["view_algorithm"] if "view_algorithm" in state else "Original"
    if algo not in image_events.ALGORITHMS:
        algo = "Original"
    toggles = image_events.view_toggles(state)
    return SimpleNamespace(
        slices=slices, selected_slice=selected_slice, slice_frames=frames, phase_count=count,
        selected_phase=phase, selected_file=frames[phase - 1].path, algorithm=algo,
        params=image_events.current_params(state, algo), compare=toggles["cmp"], roi_enabled=toggles["roi"],
        show_exp=toggles["exp"], show_ai=toggles["ai"],
    )


# ── 영상과 윤곽 (캐시) ────────────────────────────────
def _png_url(image: np.ndarray) -> str:
    buffer = io.BytesIO()
    Image.fromarray(np.asarray(image, dtype=np.uint8)).save(buffer, format="PNG", optimize=False)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def process_image(image: np.ndarray, algo: str, params: dict) -> np.ndarray:
    """영상처리 알고리즘을 그대로 부른다 (src/imaging/image_processing.py)."""
    if algo == "CLAHE":
        return apply_clahe(image, clip_limit=params["clip_limit"], tile_size=params["tile_size"])
    if algo == "Gaussian Blur":
        return apply_gaussian_blur(image, kernel_size=params["kernel_size"], sigma=params["sigma"])
    if algo == "Canny Edge":
        return apply_canny(image, low_threshold=params["low"], high_threshold=params["high"])
    return image


@st.cache_data(show_spinner="영상을 읽는 중...", max_entries=48)
def _slice_urls(paths: tuple[str, ...], algo: str, params: tuple) -> list[str]:
    """한 단면의 위상 전체를 (영상처리를 거쳐) PNG 주소로. 밝기 조절은 브라우저에서 한다."""
    values = dict(params)
    return [_png_url(process_image(load_dicom(path)[0], algo, values)) for path in paths]


def _norm(points: np.ndarray, width: int, height: int) -> list[list[float]]:
    return [[round((float(x) + 0.5) / width * 100, 2), round((float(y) + 0.5) / height * 100, 2)] for x, y in points]


@st.cache_data(show_spinner=False, max_entries=48)
def _expert_overlay(contour_root: str, case_id: str, paths: tuple[str, ...], width: int, height: int) -> list:
    """위상마다 전문가 윤곽(내벽, 외벽)을 영상 크기에 대한 % 좌표로. 윤곽이 없는 위상은 빈 목록."""
    result = []
    for path in paths:
        found = load_contours(contour_root, case_id, Path(path).stem)
        result.append([_norm(points, width, height) for points in found.values()])
    return result


@st.cache_resource(show_spinner=False)
def _ai_model():
    from src.imaging.ai_segmentation import load_model

    return load_model(MODEL_PATH)


def _outline(mask: np.ndarray, width: int, height: int) -> list[list[float]] | None:
    found, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not found:
        return None
    biggest = max(found, key=cv2.contourArea)
    if cv2.contourArea(biggest) < 12:
        return None
    eps = 0.6
    shaped = cv2.approxPolyDP(biggest, eps, True)
    while len(shaped) > MAX_POINTS:
        eps *= 1.5
        shaped = cv2.approxPolyDP(biggest, eps, True)
    return _norm(shaped.reshape(-1, 2), width, height)


@st.cache_data(show_spinner="AI 윤곽을 계산하는 중...", max_entries=24)
def _ai_overlay(paths: tuple[str, ...], width: int, height: int) -> list:
    """위상마다 AI가 나눈 좌심실 내강 윤곽 (시안의 AI 윤곽 한 줄). class 대응은 잠정이다 (ai_class_labels.py)."""
    from src.imaging.ai_segmentation import predict_dicom

    model, result = _ai_model(), []
    for path in paths:
        labels = predict_dicom(path, model)
        line = _outline(labels == 1, width, height)
        result.append([line] if line else [])
    return result


# ── ROI 수치 ───────────────────────────────────────
def hist_heights(histogram) -> list[int]:
    """0~255 밝기 히스토그램을 18개 막대 높이(px)로."""
    edges = np.linspace(0, 256, HIST_BARS + 1).astype(int)[:-1]
    bins = np.add.reduceat(np.asarray(histogram, dtype=float), edges)
    peak = bins.max() or 1
    return [int(max(1, round(b / peak * HIST_MAX_PX))) if b > 0 else 0 for b in bins]


def available_regions(contours: dict) -> list[str]:
    """이 프레임의 전문가 윤곽으로 만들 수 있는 ROI 영역."""
    found = []
    if "inner" in contours:
        found.append("inner")
    if "inner" in contours and "outer" in contours:
        found.append("myocardium")
    if "outer" in contours:
        found.append("outer")
    return found


def roi_summary(roi_result: dict, spacing, box: str | None = None) -> dict:
    area_mm2 = dicom_info.area_px_to_mm2(roi_result["area"], spacing)
    return {
        "mean": f"{roi_result['mean']:.1f}", "std": f"{roi_result['std']:.1f}",
        "area": f"{area_mm2:,.0f} mm²" if area_mm2 is not None else f"{roi_result['area']:,} px²",
        "box": box or f"위치 x {roi_result['x']}, y {roi_result['y']}, 크기 {roi_result['width']} × {roi_result['height']} px",
        "hist": hist_heights(roi_result["histogram"]),
    }


# ── 영상 탭 ────────────────────────────────────────
def render_image_tab(*, case_id: str, view: SimpleNamespace, original: np.ndarray, processed: np.ndarray,
                     markers: dict, contour_dir, user, role: str, slice_count: int, dicom_path) -> None:
    """영상 탭 전체: 영상과 오른쪽 옵션, 아래 LLM 참고 코멘트. 값이 바뀌면 이벤트를 거쳐 다시 그린다."""
    state = st.session_state
    st.markdown(_CSS, unsafe_allow_html=True)
    height, width = original.shape
    paths = tuple(str(frame.path) for frame in view.slice_frames)
    algo, params = view.algorithm, view.params
    is_processed = algo != "Original"

    flash = state.pop(image_events.FLASH_KEY, None)
    saved = state.pop(image_events.SAVED_KEY, None)
    if saved:
        st.toast(f"{saved} 저장 완료")

    sig = f"{case_id}|{view.selected_slice}|{len(paths)}"
    data = {
        "sig": sig, "frames": _slice_urls(paths, "Original", ()), "imgW": width, "imgH": height,
        "processed": is_processed, "algo": algo, "slice": view.selected_slice, "slices": view.slices,
        "sliceCount": slice_count, "phase": view.selected_phase,
        "ed": next((p for p, name in markers.items() if name == "ED"), None),
        "es": next((p for p, name in markers.items() if name == "ES"), None),
        "algos": [{"key": key, "label": ALGO_LABELS[key]} for key in image_events.ALGORITHMS],
        "view": {"cmp": view.compare, "roi": view.roi_enabled, "exp": view.show_exp, "ai": view.show_ai,
                 "level": float(state.get(image_events.LEVEL_KEY, viewing.DEFAULT_LEVEL)),
                 "width": float(state.get(image_events.WIDTH_KEY, viewing.DEFAULT_WIDTH))},
        "exp": _expert_overlay(str(contour_dir), case_id, paths, width, height),
        "ai": None, "dcm": [], "flash": flash,
        "fileName": viewing.snapshot_filename(case_id, view.selected_slice, view.selected_phase,
                                              ALGO_LABELS[algo] if is_processed else ""),
        "params": [{"key": k, "label": label, "min": lo, "max": hi, "step": step, "value": params[k]}
                   for k, label, lo, hi, step, _ in image_events.PARAM_SPECS.get(algo, ())],
        "roi": None, "roiStats": None,
    }
    if is_processed:
        data["procSig"] = f"{sig}|{algo}|{sorted(params.items())}"
        data["proc"] = _slice_urls(paths, algo, tuple(sorted(params.items())))
    if view.show_ai:
        try:
            data["ai"] = _ai_overlay(paths, width, height)
        except Exception as error:  # 모델 파일이 없거나 추론이 안 돼도 영상 보기는 계속한다
            data["flash"] = data["flash"] or f"AI 윤곽을 표시하지 못했습니다 ({error})"
    try:
        data["dcm"] = dicom_info.dicom_details(dicom_path)
    except ValueError:
        pass

    roi = state.get(image_events.ROI_PREFIX + case_id) or image_events.default_roi(width, height)
    roi = image_events.clamp_roi(roi, width, height)
    data["roi"] = roi
    spacing = dicom_info.pixel_spacing_mm(dicom_path)
    # 이 프레임에 전문가 윤곽이 있으면 윤곽 안쪽(내강, 심근, 외벽 안쪽)도 ROI로 고를 수 있다
    frame_contours = load_contours(str(contour_dir), case_id, Path(dicom_path).stem)
    regions = available_regions(frame_contours)
    mode = state.get(image_events.ROI_MODE_KEY, "box")
    mode = mode if mode in regions else "box"
    data["roiMode"] = mode
    data["roiModes"] = [{"key": key, "label": REGION_NAMES[key]} for key in ("box", *regions)] if regions else []
    roi_result = processed_roi = None
    if view.roi_enabled:
        try:
            if mode == "box":
                roi_result = analyze_roi(original, roi["x"], roi["y"], roi["w"], roi["h"])
                data["roiStats"] = roi_summary(roi_result, spacing)
                if is_processed:
                    processed_roi = analyze_roi(processed, roi["x"], roi["y"], roi["w"], roi["h"])
            else:
                roi_result = analyze_contour_roi(original, frame_contours, mode)
                data["roiStats"] = roi_summary(roi_result, spacing, box=f"윤곽 안쪽: {REGION_NAMES[mode]}")
                if is_processed:
                    processed_roi = analyze_contour_roi(processed, frame_contours, mode)
            if processed_roi is not None and "edge_density" not in processed_roi:  # Canny 에지 픽셀 밀도
                processed_roi["edge_density"] = float(np.count_nonzero(processed_roi["roi_image"])
                                                      / processed_roi["area"] * 100)
        except ValueError as error:
            roi_result = processed_roi = None
            data["flash"] = data["flash"] or str(error)

    ctx = {**(state.get(case_events.CTX_KEY) or {}), "case_id": case_id, "slices": view.slices,
           "phase_count": view.phase_count, "image": original, "shape": original.shape}
    image_ui.mount("stage", data, key="ui_image_stage", ctx=ctx)

    if roi_result is not None and processed_roi is not None:
        payload = image_payload(
            frame_info={"slice": int(view.selected_slice), "slice_count": slice_count,
                        "phase": int(view.selected_phase), "phase_count": view.phase_count,
                        "phase_label": (markers or {}).get(view.selected_phase)},
            algorithm=algo, params=params,
            roi_box={k: roi_result[k] for k in ("x", "y", "width", "height")} if mode == "box" else None,
            before=roi_result, after=processed_roi,
            window=dict(zip(("level", "width"), (data["view"]["level"], data["view"]["width"]))),
            pixel_spacing=spacing,
        )
    else:
        payload = None
    render_image_llm(case_id=case_id, frame=Path(dicom_path).stem, payload=payload, user=user, role=role)


# ── 좌심실 기능 탭 ──────────────────────────────────
def _gray_url(image) -> str | None:
    try:
        return _png_url(np.asarray(image, dtype=np.uint8))
    except Exception:
        return None


def render_lv_tab(lv_result: dict, view: SimpleNamespace, ed_es_images, case_id: str, contour_dir=None) -> None:
    """좌심실 기능 탭. 정상 범위나 높다, 낮다는 쓰지 않는다 (안내문 7쪽: 진단처럼 표현하지 않는다)."""
    if "error" in lv_result:
        data = {"error": lv_result["error"], "sig": "err"}
    else:
        have = {r["slice"]: r for r in lv_result["per_slice"]}  # 윤곽이 없는 단면은 막대 없이 자리만 둔다
        rows = [{"slice": n, "ed": (have.get(n) or {}).get("ed_area_mm2") or 0,
                 "es": (have.get(n) or {}).get("es_area_mm2") or 0, "none": n not in have} for n in view.slices]
        data = {
            "sig": f"{case_id}|{lv_result['ed_phase']}|{lv_result['es_phase']}",
            "ef": f"{lv_result['ef_pct']:.1f}%", "edv": f"{lv_result['edv_ml']:.1f}",
            "esv": f"{lv_result['esv_ml']:.1f}", "sv": f"{lv_result['sv_ml']:.1f}",
            "rows": rows, "slice": view.selected_slice,
            "edPhase": lv_result["ed_phase"], "esPhase": lv_result["es_phase"],
            "edImg": _gray_url(ed_es_images[0]) if ed_es_images else None,
            "esImg": _gray_url(ed_es_images[1]) if ed_es_images else None,
            "dz": f"{lv_result['spacing_mm']:g}", "used": len(lv_result["slices_used"]),
            "edLines": [], "esLines": [],
        }
        if ed_es_images and contour_dir is not None:  # ED, ES 영상 위에도 전문가 윤곽을 겹친다 (시안의 ES 영상)
            height, width = ed_es_images[0].shape
            for key, phase in (("edLines", lv_result["ed_phase"]), ("esLines", lv_result["es_phase"])):
                path = view.slice_frames[min(int(phase), view.phase_count) - 1].path
                data[key] = [_norm(points, width, height)
                             for points in load_contours(str(contour_dir), case_id, Path(path).stem).values()]
    ctx = {"case_id": case_id, "slices": view.slices, "phase_count": view.phase_count}
    image_ui.mount("lv", data, key="ui_image_lv", ctx=ctx)


# ── LLM 참고 코멘트 (영상 탭) ───────────────────────
def _head() -> str:
    from src.ui.llm_tab_view import DISCLAIMER

    return ('<div class="llm-head"><span class="work-title">LLM 참고 코멘트</span>'
            f'<span class="disc">{html.escape(DISCLAIMER)}</span></div>')


def _rows_html(rows: list[tuple[str, str]], explanations: dict | None) -> str:
    labels = llm.ITEM_NAMES[llm.IMAGE_PROCESSING]
    out = ['<div class="lr lr-h"><span>항목</span><span>앱이 계산한 수치</span><span>LLM 설명</span></div>']
    for name, text in rows:
        explain = (explanations or {}).get(name)
        out.append(f'<div class="lr"><b>{html.escape(labels.get(name, name))}</b>'
                   f'<span class="num">{html.escape(text)}</span>'
                   f'<span class="txt">{html.escape(explain) if explain else "<i class=sub>—</i>"}</span></div>')
    return "".join(out)


def _opinion_html(saved: dict) -> str:
    opinion = saved["opinion"]
    parts = [f'<div class="sum"><b>요약</b>{html.escape(opinion["summary"])}</div>']
    if opinion["possibilities"]:
        parts.append('<div class="cp"><b>이 수치로 생각할 수 있는 것</b>' + "".join(
            f'<div>+ {html.escape(i["statement"])}<small>근거: {html.escape(i["basis"])}</small></div>'
            for i in opinion["possibilities"]) + "</div>")
    if opinion["check_points"]:
        parts.append('<div class="cp"><b>영상에서 확인해 볼 것</b>' + "".join(
            f"<div>+ {html.escape(p)}</div>" for p in opinion["check_points"]) + "</div>")
    parts.append(f'<div class="foot">한계: {html.escape(opinion["limitations"])}</div>')
    return "".join(parts)


def render_image_llm(*, case_id: str, frame: str, payload: dict | None, user, role: str) -> None:
    """시안 .llm 모양의 LLM 참고 코멘트. 수치는 앱이 계산하고, 설명은 담당 검토자가 버튼을 눌러야 받는다."""
    from google.api_core.exceptions import GoogleAPICallError

    from src.backend import cases
    from src.ui import llm_tab_view as tab

    if role == GUEST:
        return
    with st.container(key="img_llm_wrap"):
        if payload is None:
            st.markdown('<div class="img-llm">' + _head() + '<div class="sub">영상처리를 고르고 ROI를 지정하면, '
                        '원본과 결과의 ROI 수치를 비교해 설명을 받을 수 있습니다.</div></div>', unsafe_allow_html=True)
            return
        rows = image_rows(payload)
        saved, note = None, None
        try:
            saved = tab._saved_opinion(user.uid, case_id, frame, payload)
        except users.PermissionDenied:
            note = "이 케이스의 코멘트는 담당 검토자와 관리 담당자만 볼 수 있습니다."
        except cases.CaseError:
            note = "아직 배정되지 않은 케이스입니다. 담당 검토자를 배정한 뒤 사용하세요."
        except (*tab._ERRORS, GoogleAPICallError):
            note = "저장된 코멘트를 불러오지 못했습니다."
        error = None
        if note is None and role == users.REVIEWER:
            if st.session_state.pop("img_llm_ask", None) == frame:
                try:
                    with st.spinner("LLM 설명을 받는 중..."):
                        saved = tab._create_opinion(
                            user.uid, case_id, frame, payload, algorithm=tab.IMAGE_ALGORITHM,
                            params=payload.get("algorithm", {}), refresh=bool(saved))
                except tab._ERRORS as exc:
                    error = str(exc)
                except GoogleAPICallError:
                    error = "저장소에 연결하지 못했습니다. 잠시 후 다시 시도하세요."
        explanations = ({i["name"]: i["explanation"] for i in saved["opinion"].get("items", [])} if saved else None)
        body = _head() + _rows_html(rows, explanations)
        if note:
            body += f'<div class="sub" style="margin-top:12px">{html.escape(note)}</div>'
        elif error:
            body += f'<div class="sub" style="margin-top:12px">{html.escape(error)}</div>'
        elif saved:
            body += _opinion_html(saved)
        st.markdown('<div class="img-llm">' + body + "</div>", unsafe_allow_html=True)
        if note is None and role == users.REVIEWER:
            with st.container(key="img_llm_btn"):
                st.button("다시 받기" if saved else "LLM 설명 받기", key=f"img_llm_{case_id}_{frame}",
                          type="tertiary", on_click=lambda: st.session_state.__setitem__("img_llm_ask", frame))
        elif note is None and not saved:
            st.markdown('<div class="img-llm"><div class="sub">코멘트 생성은 담당 검토자만 할 수 있습니다.</div></div>',
                        unsafe_allow_html=True)
