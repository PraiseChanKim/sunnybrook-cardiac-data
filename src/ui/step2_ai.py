"""케이스 2단계의 'AI 분할'과 '성능 검증' 탭 (시안 personal/han/design/ia-redesign.html의 renderAi, renderVal).

계산은 기존 함수를 부르기만 한다: AI 추론(ai_segmentation.predict_dicom), 비교(ai_evaluation.compare_masks),
케이스 전체 검증(ai_batch_evaluation.run_case_evaluation). 여기서는 그 결과를 화면에 보낼 값으로 가공한다.
화면 그리기는 components/ai_ui(JS), 눌린 것의 처리는 components/ai_events(Python)에 있다.
"""

from __future__ import annotations

import base64
import io
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
import streamlit as st
from PIL import Image

from src.backend.access import GUEST
from src.backend.llm_payloads import case_positions, validation_payload
from src.imaging import classic_segmentation as classic
from src.imaging.ai_batch_evaluation import LV_CAVITY, LV_MYO, eligible_case_frames, run_case_evaluation
from src.imaging.ai_class_labels import CLASS_NAMES, class_for_expert_region
from src.imaging.ai_evaluation import compare_masks, difference_overlay, expert_region_masks
from src.imaging.ai_segmentation import predict_dicom
from src.imaging.contour import load_contours
from src.imaging.dicom_loader import load_dicom
from src.ui import ai_comment_view, llm_panel, llm_tab_view
from src.ui.components import ai_events, ai_ui

METHOD_NAMES = ("AI 모델 (ONNX)", "알고리즘 (Otsu + 형태학)", "알고리즘 (영역 확장)")
CACHE_KEY = "ai_val_cache"        # {(케이스, 방법, 전문가 영역): run_case_evaluation 결과}
AI_PANE = "ai_pane"
VAL_PANE = "val_pane"
CLASS_NOTE = (
    "클래스 대응(잠정): Class 1은 좌심실 내강, Class 2는 좌심실 심근, Class 3은 우심실 내강입니다. "
    "모델 원본의 클래스 인덱스와 최종 교차검증이 필요합니다. "
    "한 장의 2D MRI에서 계산한 값이며 심장 부피나 진단 정확도를 뜻하지 않습니다."
)
VAL_NOTE = (
    "Class 1은 좌심실 내강, Class 2는 심근, Class 3은 우심실 내강으로 보는 것은 해부학적 모양을 근거로 한 "
    "잠정 대응입니다. 최종 인덱스 검증 전까지 임상적 해석에 쓰지 마세요. "
    "Dice 평균은 검증할 수 있는 2D 프레임들의 평균이며, 3D 부피나 진단 성능을 뜻하지 않습니다."
)
PREVIEW_NOTE = "같은 케이스 안에서 상대적으로 비교한 영상입니다. 임상적 성공이나 실패를 가르는 기준이 아닙니다."

# 화면 틀: 이 탭에는 전체 폭을 쓰고 탭 줄은 가운데에 둔다 (오른쪽 수치 칸은 컴포넌트 안에 있다).
# 옵션 칸이 따로 있던 예전 틀(stage2)에서도 같은 모양이 되도록 남겨 둔 규칙이다
_PANE_CSS = """<style>
.st-key-stage2:has(.st-key-ai_pane) > div:nth-child(2), .st-key-stage2:has(.st-key-val_pane) > div:nth-child(2) { display: none !important; }
.st-key-stage2:has(.st-key-ai_pane) .st-key-viewer_tabs [role="tablist"],
.st-key-stage2:has(.st-key-val_pane) .st-key-viewer_tabs [role="tablist"] { transform: none !important; }
.st-key-ai_pane, .st-key-val_pane { gap: 0 !important; }
</style>"""


# ---------------- 그림 (윤곽, 영상) ----------------
def data_url(image) -> str:
    """영상 한 장을 화면에 바로 쓸 수 있는 주소 글로 (JPEG)."""
    array = np.asarray(image)
    if array.dtype != np.uint8:
        array = np.clip(array, 0, 255).astype(np.uint8)
    buffer = io.BytesIO()
    Image.fromarray(array).convert("RGB").save(buffer, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _view_points(points, shape, shift: float = 0.0) -> list[list[float]]:
    """픽셀 좌표를 0~100 화면 좌표로. 영상이 정사각형이 아니면 가운데를 정사각형으로 잘라 보이므로 그에 맞춘다."""
    height, width = shape
    side = min(height, width)
    ox, oy = (width - side) / 2, (height - side) / 2
    return [[round((float(x) + shift - ox) / side * 100, 2), round((float(y) + shift - oy) / side * 100, 2)]
            for x, y in points]


def mask_outlines(mask: np.ndarray, cls: str) -> list[dict]:
    """마스크의 바깥 경계선들을 화면 좌표 도형으로 (cls: exp 전문가, ai AI)."""
    found, _ = cv2.findContours(np.asarray(mask, np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    shapes = []
    for contour in found:
        if cv2.contourArea(contour) < 12:
            continue
        simple = cv2.approxPolyDP(contour, 0.5, True).reshape(-1, 2)
        if len(simple) >= 3:
            shapes.append({"cls": cls, "pts": _view_points(simple, mask.shape, shift=0.5)})
    return shapes


def expert_outlines(contours: dict, shape) -> list[dict]:
    """전문가 윤곽(안쪽, 바깥쪽)을 화면 좌표 도형으로."""
    shapes = []
    for name in ("inner", "outer"):
        points = contours.get(name)
        if points is not None and len(points) >= 3:
            shapes.append({"cls": "exp", "pts": _view_points(points, shape)})
    return shapes


def ai_outlines(labels: np.ndarray, method: int, has_outer: bool) -> list[dict]:
    """AI 분할의 윤곽. 좌심실 내강, 전문가에 바깥 윤곽이 있으면 심근 바깥 경계도."""
    shapes = mask_outlines(labels == 1, "ai")
    if method == 0 and has_outer:
        shapes += mask_outlines((labels == 1) | (labels == 2), "ai")
    return shapes


# ---------------- 분할 결과 ----------------
@st.cache_data(show_spinner=False, max_entries=512)
def method_labels(path: str, method: int, _session) -> np.ndarray:
    """방법 0은 AI 모델, 1과 2는 고전 알고리즘. 모두 클래스 지도(0 배경, 1 좌심실 내강 ...)로 돌려준다."""
    if method == 0:
        return predict_dicom(path, _session)
    image, _ = load_dicom(Path(path))
    return classic.predict_labels(image, classic.METHODS[method - 1])


def _pair_scores(pred: np.ndarray, expert: np.ndarray | None) -> dict | None:
    return None if expert is None or not expert.any() else compare_masks(pred, expert)


def _area_text(expert_px, ai_px, spacing) -> str:
    unit, scale = ("mm²", float(spacing[0]) * float(spacing[1])) if spacing else ("px²", 1.0)
    left = "-" if expert_px is None else f"{expert_px * scale:,.0f}"
    return f"{left} / {ai_px * scale:,.0f} {unit}"


def ed_es_phases(markers: dict | None, contour_phases, phase_count: int) -> dict[str, int]:
    """ED와 ES 위상 번호. 좌심실 기능 계산이 없으면 전문가 윤곽이 있는 위상을 쓴다."""
    found = {name: phase for phase, name in (markers or {}).items() if name in ("ED", "ES")}
    if len(found) == 2:
        return found
    phases = sorted(set(contour_phases or ()))
    if len(phases) >= 2:
        return {"ED": phases[0], "ES": phases[-1]}
    return {"ED": 1, "ES": max(1, round(phase_count * 0.4))}


def _spacing(dicom_file):
    try:
        return ai_comment_view._pixel_spacing(dicom_file)
    except Exception:  # noqa: BLE001 - 간격을 못 읽으면 픽셀 단위로 보여 준다
        return None


# ---------------- AI 분할 탭 ----------------
def render_ai_tab(*, case_id: str, selected_file, original, contour_dir, slice_no: int, slice_count: int, slices,
                  slice_key: str, phase: int, phase_count: int, markers: dict | None, contour_phases, get_model,
                  user, role: str) -> None:
    st.markdown(_PANE_CSS, unsafe_allow_html=True)
    state = st.session_state
    method = state.get(ai_events.METHOD_KEY, 0)
    phases = ed_es_phases(markers, contour_phases, phase_count)
    phase_name = next((name for name, p in phases.items() if p == phase), None)

    try:
        session = get_model()
        labels = {m: method_labels(str(selected_file), m, session) for m in range(len(METHOD_NAMES))}
    except Exception as error:  # noqa: BLE001 - 모델 파일이 없거나 읽을 수 없는 경우
        st.error(f"AI 분할을 실행하지 못했습니다: {error}")
        return

    contours = load_contours(contour_dir, case_id, Path(selected_file).stem)
    expert = expert_region_masks(original.shape, contours).get(LV_CAVITY)
    spacing = _spacing(selected_file)

    chosen = labels[method]
    scores = _pair_scores(chosen == 1, expert)
    method_rows = [{"name": name, "dice": (None if expert is None else compare_masks(labels[i] == 1, expert)["dice"])}
                   for i, name in enumerate(METHOD_NAMES)]
    classes = []
    if method == 0:
        for class_id in (1, 2, 3):
            part = _pair_scores(labels[0] == class_id, expert)
            classes.append({
                "name": CLASS_NAMES[class_id], "dice": None if part is None else part["dice"],
                "area": _area_text(None, int((labels[0] == class_id).sum()), spacing).replace("- / ", ""),
            })
    diff = bool(state.get(ai_events.DIFF_KEY, False))
    data = {
        "image": data_url(original),
        "diff": diff,
        "diffImage": data_url(difference_overlay(original, chosen == 1, expert)) if diff and expert is not None else data_url(original),
        "shapes": expert_outlines(contours, original.shape) + ai_outlines(chosen, method, "outer" in contours),
        "methodName": METHOD_NAMES[method],
        "loc": {
            "phase": phase_name, "method": method, "methods": method_rows,
            "dice": None if scores is None else scores["dice"],
            "iou": None if scores is None else scores["iou"],
            "area": _area_text(None if scores is None else scores["expert_area"], int((chosen == 1).sum()), spacing),
            "noExpert": expert is None,
            "classes": classes, "classNote": CLASS_NOTE,
        },
    }

    frame_info = {"slice": int(slice_no), "slice_count": slice_count, "phase": int(phase), "phase_count": phase_count,
                  "phase_label": (markers or {}).get(phase)}
    llm_key = f"ai|{case_id}|{Path(selected_file).stem}"
    pending = state.get(ai_events.PENDING_KEY) == llm_key
    failed = state.get(ai_events.ERROR_KEY)
    payload = None
    if role == GUEST:
        data["llm"] = llm_panel.build(role=role, rows=[], load_saved=lambda: None,
                                                      explanations=lambda s: {}, unassigned="", ask="llm_ai", columns="ai")
    else:
        try:
            metrics, payload = ai_comment_view.frame_comparison(
                original, labels[0], contours, selected_file, frame_info, batch_for_ai_comment(case_id))
            ai_comment_view.remember_for_review(case_id, Path(selected_file).stem, metrics)
            data["llm"] = ai_comment_view.ai_panel(
                case_id=case_id, frame=Path(selected_file).stem, metrics=metrics, payload=payload, user=user, role=role,
                pending=pending, error=failed[1] if failed and failed[0] == llm_key else None)
        except (ValueError, KeyError) as error:
            data["llm"] = {"mode": "table", "disclaimer": ai_comment_view.DISCLAIMER, "columns": "ai", "ask": "llm_ai",
                           "rows": [], "after": {"kind": "note", "text": str(error)}, "button": None, "hint": None}

    ctx = {"case_id": case_id, "role": role, "slice_key": slice_key, "slice": slice_no, "slices": list(slices),
           "phase": phase, "phase_count": phase_count, "phases": phases, "contour_phases": list(contour_phases or ()),
           "llm_key": llm_key}
    with st.container(key=AI_PANE):
        ai_ui.mount("ai", data, key="ai_pane_ui", ctx=ctx)
    if pending and payload is not None:
        state.pop(ai_events.PENDING_KEY, None)
        error = ai_comment_view.request_ai_opinion(
            case_id=case_id, frame=Path(selected_file).stem, payload=payload, user=user)
        state[ai_events.ERROR_KEY] = (llm_key, error) if error else None
        st.rerun()


def batch_for_ai_comment(case_id: str) -> dict | None:
    """AI 모델로 돌려 본 케이스 검증 결과 (있으면 요약 수치만 LLM에 함께 보낸다)."""
    cache = st.session_state.get(CACHE_KEY) or {}
    for region in (LV_CAVITY, LV_MYO):
        if (case_id, 0, region) in cache:
            return cache[(case_id, 0, region)]
    return None


# ---------------- 성능 검증 탭 ----------------
def _predictor(method: int, session):
    if method == 0:
        return lambda frame: predict_dicom(frame, session)
    return lambda frame: classic.predict_labels(load_dicom(frame)[0], classic.METHODS[method - 1])


def run_validation(*, case_id, dicom_files, contour_dir, method: int, region: str, session) -> dict:
    """케이스 전체 검증 (yechan의 run_case_evaluation을 그대로 부른다)."""
    progress = st.progress(0, text="검증 준비 중")
    with st.spinner("전문가가 표시한 프레임들을 분할하고 비교하는 중..."):
        results = run_case_evaluation(
            dicom_files=dicom_files, contour_root=contour_dir, case_name=case_id, region=region,
            ai_class=int(class_for_expert_region(region)) if method == 0 else 1,
            predict=_predictor(method, session), load_expert=load_contours,
            on_progress=lambda n, total: progress.progress(n / total, text=f"검증: {n}/{total}장"),
        )
    progress.empty()
    return results


def _frame_label(position, labels: dict[int, str]) -> str:
    slice_no, phase = position
    return f"단면 {slice_no} " + labels.get(phase, f"위상 {phase}")


def val_numbers(results: dict, positions: dict, phase_labels: dict[int, str]) -> dict:
    """성능 검증 탭 위쪽 숫자 넷과 단면 x 위상 표 (시안 renderVal)."""
    rows = results["rows"]
    dices = [row["Dice"] for row in rows]
    worst = min(rows, key=lambda row: row["Dice"])
    where = positions.get(Path(worst["파일"]).stem)
    top = [
        {"value": f"{np.mean(dices):.2f}", "label": "평균 Dice"},
        {"value": f"{np.mean([row['IoU'] for row in rows]):.2f}", "label": "평균 IoU"},
        {"value": f"{sum(d >= 0.8 for d in dices)} / {len(dices)}", "label": "Dice 0.8 이상"},
        {"value": _frame_label(where, phase_labels) if where else worst["파일"],
         "label": f"가장 낮은 곳 ({worst['Dice']:.2f})"},
    ]
    return {"top": top, "worst": worst}


def heat_data(results: dict, positions: dict, phase_labels: dict[int, str], slice_count: int, current) -> dict:
    by_frame = {}
    for row in results["rows"]:
        position = positions.get(Path(row["파일"]).stem)
        if position:
            by_frame[position] = row["Dice"]
    if phase_labels:
        order = [(name, phase) for phase, name in sorted(phase_labels.items(), key=lambda kv: kv[1] != "ED")]
    else:
        counts = Counter(phase for (_, phase) in by_frame)
        order = [(f"위상 {phase}", phase) for phase, _ in counts.most_common(2)]
    heat_rows = []
    for name, phase in order:
        cells = [{"s": s, "p": phase, "dice": by_frame.get((s, phase)), "cur": (s, phase) == current}
                 for s in range(1, slice_count + 1)]
        heat_rows.append({"lab": name, "cells": cells})
    return {"n": slice_count, "rows": heat_rows}


def _preview(row: dict, results: dict, files_by_name: dict, contour_dir, case_id, region_class: int, positions: dict,
             phase_labels: dict[int, str], title: str) -> dict | None:
    path = files_by_name.get(row["파일"])
    prediction = results["predictions"].get(str(path)) if path else None
    if path is None or prediction is None:
        return None
    image, _ = load_dicom(path)
    contours = load_contours(contour_dir, case_id, path.stem)
    position = positions.get(path.stem) or (0, 0)
    mask = prediction == region_class
    return {"image": data_url(image), "s": position[0], "p": position[1],
            "shapes": expert_outlines(contours, image.shape) + mask_outlines(mask, "ai"),
            "title": f"{title}: {_frame_label(position, phase_labels)}, Dice {row['Dice']:.2f}"}


def render_val_tab(*, case_id: str, dicom_files, contour_dir, series: dict, slice_no: int, slice_count: int,
                   slices, slice_key: str, phase: int, phase_count: int, markers: dict | None, contour_phases,
                   positions: dict, get_model, user, role: str) -> None:
    st.markdown(_PANE_CSS, unsafe_allow_html=True)
    state = st.session_state
    method = state.get(ai_events.METHOD_KEY, 0)
    region_key = state.get(ai_events.REGION_KEY, "cavity") if method == 0 else "cavity"
    region = LV_MYO if region_key == "myo" else LV_CAVITY
    cache = state.setdefault(CACHE_KEY, {})
    key = (case_id, method, region)
    eligible = eligible_case_frames(dicom_files, contour_dir, case_id, region)
    forced = bool(state.pop(ai_events.FORCE_KEY, False))
    phase_labels = {p: n for p, n in (markers or {}).items() if n in ("ED", "ES")}

    if eligible and (forced or key not in cache):
        try:
            cache[key] = run_validation(case_id=case_id, dicom_files=dicom_files, contour_dir=contour_dir,
                                        method=method, region=region, session=get_model())
        except Exception as error:  # noqa: BLE001 - 모델 파일이 없는 경우 등
            st.error(f"케이스 성능 검증을 실행하지 못했습니다: {error}")
            return
    results = cache.get(key)

    sum_text = f"{METHOD_NAMES[method]} 기준" + (", 심근" if region_key == "myo" else "") + "."
    regions = []
    if method == 0:
        regions = [{"key": "cavity", "label": "좌심실 내강", "on": region_key == "cavity"},
                   {"key": "myo", "label": "심근", "on": region_key == "myo"}]
    llm_key = f"val|{case_id}|{method}|{region_key}"
    val: dict = {"sum": sum_text, "regions": regions, "note": VAL_NOTE}
    payload = None
    if not eligible:
        val["sum"] = "이 케이스에는 전문가 윤곽이 있는 프레임이 없어 검증할 수 없습니다."
    elif results and results["rows"]:
        numbers = val_numbers(results, positions, phase_labels)
        val["top"] = numbers["top"]
        val["heat"] = heat_data(results, positions, phase_labels, slice_count, (slice_no, phase))
        rows = sorted(results["rows"], key=lambda row: row["Dice"])
        region_class = int(class_for_expert_region(region)) if method == 0 else 1
        files_by_name = {Path(f).name: Path(f) for f in dicom_files}
        previews = [_preview(rows[0], results, files_by_name, contour_dir, case_id, region_class, positions,
                             phase_labels, "Dice 낮은 영상"),
                    _preview(rows[-1], results, files_by_name, contour_dir, case_id, region_class, positions,
                             phase_labels, "Dice 높은 영상")]
        val["previews"] = [p for p in previews if p]
        val["previewNote"] = PREVIEW_NOTE
        header = list(rows[0].keys())
        val["table"] = {"header": header, "rows": [[str(row[h]) for h in header] for row in rows]}
        val["csv"] = {"name": f"{case_id}_{region_key}_{method}_dice.csv", "header": header,
                      "rows": [[row[h] for h in header] for row in rows]}
        val["errors"] = [{"file": e["파일"], "error": e["오류"]} for e in results["errors"]]
        if len(results["rows"]) != results["eligible_count"]:  # 평가하지 못한 프레임이 있을 때만 알린다
            val["sum"] += f" 검증 대상 {results['eligible_count']}장 중 {len(results['rows'])}장만 평가했습니다."
        payload = validation_payload(results, case_positions(series, markers), slice_count)
    elif results is not None:
        val["sum"] += " 이번 평가에서 성공한 프레임이 없습니다."
        val["errors"] = [{"file": e["파일"], "error": e["오류"]} for e in results["errors"]]
        val["table"] = {"header": [], "rows": []}

    pending = state.get(ai_events.PENDING_KEY) == llm_key
    failed = state.get(ai_events.ERROR_KEY)
    llm_data = llm_tab_view.validation_panel(
        case_id=case_id, payload=payload, user=user, role=role, pending=pending,
        error=failed[1] if failed and failed[0] == llm_key else None)
    if llm_data.get("mode") == "none" and role != GUEST and payload is None and eligible:
        llm_data = {"mode": "none"}
    ctx = {"case_id": case_id, "role": role, "slice_key": slice_key, "slice": slice_no, "slices": list(slices),
           "phase": phase, "phase_count": phase_count, "phases": ed_es_phases(markers, contour_phases, phase_count),
           "contour_phases": list(contour_phases or ()), "llm_key": llm_key}
    with st.container(key=VAL_PANE):
        ai_ui.mount("val", {"val": val, "llm": llm_data}, key="val_pane_ui", ctx=ctx)
    if pending and payload is not None:
        state.pop(ai_events.PENDING_KEY, None)
        error = llm_tab_view.request_validation_opinion(case_id=case_id, payload=payload, user=user)
        state[ai_events.ERROR_KEY] = (llm_key, error) if error else None
        st.rerun()
