"""3단계 화면이 쓰는 AI 수치: 판정 칸의 프레임 비교, 관리 담당자의 '확인할 점'(Dice가 낮은 단면).

AI 추론과 비교는 팀원 코드(src/imaging, src/backend/comparison)를 그대로 부르기만 한다.
같은 프레임·케이스는 한 번만 계산하도록 결과를 캐시에 둔다. 모델은 app.py의 get_ai_model을 받아 쓴다.
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from src.ui.review_data import LOW_DICE

AI_MODEL_NAME = "ai_cine_mobileunetv2"  # ai_comment_view.ALGORITHM_NAME과 같다 (메모에 남는 이름)


@st.cache_data(show_spinner=False, max_entries=64)
def frame_metrics(dicom_path: str, case_id: str, contour_dir: str, _model) -> dict:
    """한 프레임의 AI 분할을 전문가 윤곽과 비교한 수치 (comparison.compare_masks 결과). 못 구하면 {}.

    전문가 윤곽이 없는 프레임이면 부위마다 expert_available가 False라 Dice가 없다.
    """
    from src.backend import comparison
    from src.imaging.ai_segmentation import predict_dicom
    from src.imaging.contour import load_contours
    from src.imaging.dicom_loader import load_dicom
    from src.ui.ai_comment_view import _pixel_spacing

    try:
        path = Path(dicom_path)
        image, _ = load_dicom(path)
        ai_masks = comparison.masks_from_labels(predict_dicom(path, _model()))
        expert = comparison.expert_masks_from_contours(image.shape, load_contours(contour_dir, case_id, path.stem))
        return comparison.compare_masks(ai_masks, expert, pixel_spacing=_pixel_spacing(path))
    except Exception:  # 모델이나 영상을 못 읽어도 판정 칸은 보인다 (Dice 없이)
        return {}


@st.cache_data(show_spinner=False, max_entries=16)
def case_dice_rows(case_id: str, dicom_files: tuple[str, ...], contour_dir: str, _model) -> list[dict]:
    """케이스에서 전문가 좌심실 내강 윤곽이 있는 프레임마다의 AI Dice [{"파일", "Dice"}]. 못 구하면 [].

    2단계 성능 검증과 같은 함수(run_case_evaluation)를 쓰므로 수치가 같다.
    """
    from src.imaging.ai_batch_evaluation import LV_CAVITY, run_case_evaluation
    from src.imaging.ai_class_labels import class_for_expert_region
    from src.imaging.ai_segmentation import predict_dicom
    from src.imaging.contour import load_contours

    try:
        session = _model()
        result = run_case_evaluation(
            dicom_files=[Path(f) for f in dicom_files], contour_root=contour_dir, case_name=case_id,
            region=LV_CAVITY, ai_class=int(class_for_expert_region(LV_CAVITY)),
            predict=lambda frame: predict_dicom(frame, session), load_expert=load_contours)
        return [{"파일": r["파일"], "Dice": float(r["Dice"])} for r in result["rows"]]
    except Exception:
        return []


def session_rows(state, case_id: str) -> list[dict] | None:
    """2단계 성능 검증에서 이미 돌린 결과가 이 케이스의 좌심실 내강이면 그 값을 쓴다 (다시 계산하지 않는다)."""
    from src.imaging.ai_batch_evaluation import LV_CAVITY

    done = state.get("ai_batch_results") if hasattr(state, "get") else None
    if done and done.get("case") == case_id and done.get("region") == LV_CAVITY:
        return [{"파일": r["파일"], "Dice": float(r["Dice"])} for r in done.get("rows", [])]
    return None


def lowest_dice(rows: list[dict], positions: dict, markers: dict | None) -> dict | None:
    """Dice가 가장 낮은 프레임 {"dice", "slice", "phase", "label", "text"}. 위치를 모르거나 rows가 비면 None.

    text는 시안의 '단면 3 ED, 0.74' 모양. ED, ES 위상이 아니면 '단면 3 위상 5, 0.74'.
    """
    found = [(r["Dice"], positions.get(Path(r["파일"]).stem)) for r in rows]
    found = [(d, pos) for d, pos in found if pos]
    if not found:
        return None
    dice, (slice_no, phase) = min(found, key=lambda x: x[0])
    label = (markers or {}).get(phase)
    where = f"단면 {slice_no} {label}" if label else f"단면 {slice_no} 위상 {phase}"
    return {"dice": dice, "slice": slice_no, "phase": phase, "label": label,
            "text": f"{where}, {dice:.2f}", "below": dice < LOW_DICE}
