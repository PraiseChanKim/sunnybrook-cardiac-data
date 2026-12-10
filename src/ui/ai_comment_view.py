"""AI 분석 영역 아래의 'LLM 참고 코멘트' 화면.

앱이 계산한 비교 수치를 먼저 보여 준다. 버튼을 누르면 그 수치를 저장하고, 수치만 LLM에
보내 설명을 받아 저장한다 (영상은 보내지 않는다). 같은 수치의 코멘트가 이미 있으면 다시
호출하지 않고 보여준다. 저장과 호출 권한은 담당 검토자에게만 있다.

LLM은 수치 설명과 "이 수치라면 ~일 수 있다"는 가능성까지만 쓴다. 겹침 구분은 앱이 정한다.
"""

from __future__ import annotations

import pydicom
import streamlit as st
from google.api_core.exceptions import GoogleAPICallError

from src.backend import analysis, cases, comparison, llm, users
from src.backend.firebase_client import FirebaseConfigError

ALGORITHM_NAME = "ai_cine_mobileunetv2"
DISCLAIMER = (
    "LLM은 영상을 보지 않고 수치 정보를 토대로 아래 답변을 작성합니다. "
    "진단이나 판정이 아니며, 판단은 검토자가 영상을 보고 합니다."
)
STRUCTURE_LABELS = {
    "lv_cavity": "좌심실 내강",
    "lv_myocardium": "좌심실 심근",
    "rv_cavity": "우심실 내강",
}
# 겹침 구분은 앱이 Dice 기준값으로 정한다 (comparison.overlap_level)
OVERLAP_LABELS = {
    "high": "겹침 큼",
    "medium": "겹침 보통",
    "low": "겹침 작음",
    "none": "비교 기준 없음",
}
_ERRORS = (
    llm.LLMError,
    analysis.AnalysisError,
    cases.CaseError,
    users.UserError,
    FirebaseConfigError,
    ValueError,
)


def _pixel_spacing(dicom_file) -> tuple[float, float] | None:
    spacing = getattr(
        pydicom.dcmread(str(dicom_file), stop_before_pixels=True), "PixelSpacing", None
    )
    return None if spacing is None else (float(spacing[0]), float(spacing[1]))


def _saved_opinion(uid: str, case_id: str, frame: str, payload: dict) -> dict | None:
    """같은 프레임·같은 수치로 지금 요청 문구를 써서 받은 의견 중 가장 최근 것."""
    for record in analysis.list_analyses(uid, case_id):
        if record["frame"] == frame and record["metrics"] == payload:
            found = [
                opinion
                for opinion in analysis.list_opinions(uid, case_id, record["record_id"])
                if opinion.get("instruction") == llm.DEFAULT_INSTRUCTION
            ]
            return found[-1] if found else None
    return None


def _create_opinion(uid, case_id, frame, payload, *, refresh) -> dict:
    record = analysis.save_analysis(
        uid,
        case_id,
        frame=frame,
        algorithm=ALGORITHM_NAME,
        params={},
        metrics=payload,
    )
    return analysis.get_or_create_opinion(
        uid, case_id, record["record_id"], refresh=refresh
    )


def _metric_text(entry: dict) -> str:
    """앱이 계산한 수치 한 줄."""
    if not entry["expert_available"]:
        area = entry.get("ai_area_mm2")
        return f"AI 면적 {area:,.0f} mm²" if area is not None else f"AI 면적 {entry['ai_area_px']:,} px²"
    unit, key = ("mm²", "_mm2") if "ai_area_mm2" in entry else ("px²", "_px")
    return (
        f"Dice {entry['dice']:.2f}, IoU {entry['iou']:.2f}, "
        f"전문가 {entry['expert_area' + key]:,.0f} / AI {entry['ai_area' + key]:,.0f} {unit}"
    )


def _show_metrics(structures: dict, explanations: dict | None = None) -> None:
    """부위 | 앱이 계산한 수치 | 겹침 | LLM 설명. 설명을 받기 전에는 수치만."""
    rows = []
    for name, entry in structures.items():
        row = {
            "부위": STRUCTURE_LABELS[name],
            "앱이 계산한 수치": _metric_text(entry),
            "겹침": OVERLAP_LABELS[entry.get("overlap", "none")],
        }
        if explanations is not None:
            row["LLM 설명"] = explanations.get(name, "-")
        rows.append(row)
    st.dataframe(rows, hide_index=True, use_container_width=True)


def _show(saved: dict) -> None:
    opinion = saved["opinion"]
    st.markdown(f"**요약** {opinion['summary']}")
    if opinion["possibilities"]:
        st.markdown("**이 수치로 생각할 수 있는 것**")
        for item in opinion["possibilities"]:
            st.markdown(f"- {item['statement']}  \n  근거: {item['basis']}")
    if opinion["check_points"]:
        st.markdown("**영상에서 확인해 볼 것**")
        for point in opinion["check_points"]:
            st.markdown(f"- {point}")
    st.caption(f"한계: {opinion['limitations']}")


def render_ai_comment(
    *,
    case_id: str,
    frame: str,
    dicom_file,
    image,
    ai_labels,
    contours: dict,
    user,
    role,
    frame_info: dict | None = None,
    batch_results: dict | None = None,
) -> None:
    """frame_info: {"slice", "slice_count", "phase", "phase_count", "phase_label"} (있으면 함께 보냄)
    batch_results: 같은 케이스의 성능 검증 결과 (있으면 요약 수치만 함께 보냄)
    """
    st.divider()
    st.subheader("LLM 참고 코멘트")
    st.caption(DISCLAIMER)

    try:
        ai_masks = comparison.masks_from_labels(ai_labels)
        expert_masks = comparison.expert_masks_from_contours(image.shape, contours)
        metrics = comparison.compare_masks(
            ai_masks, expert_masks, pixel_spacing=_pixel_spacing(dicom_file)
        )
        case_summary = comparison.case_validation_summary(batch_results)
    except (ValueError, KeyError) as error:
        st.info(str(error))
        return

    only_ai = [
        STRUCTURE_LABELS[name]
        for name, entry in metrics.items()
        if not entry["expert_available"]
    ]
    if only_ai:
        st.caption(f"전문가 윤곽이 없어 AI 결과만 설명하는 부위: {', '.join(only_ai)}")
    # 사람이 AI 분할 결과를 판정하는 칸은 3단계 '검토하기'에 있다. 그때 쓸 이 프레임의 결과를 기억해 둔다.
    st.session_state["last_ai"] = {"case_id": case_id, "frame": frame, "model": ALGORITHM_NAME, "metrics": metrics}
    payload = {"structures": metrics}
    if frame_info:
        payload["frame"] = frame_info
    if case_summary:
        payload["case_validation"] = case_summary

    try:
        saved = _saved_opinion(user.uid, case_id, frame, payload)
    except users.PermissionDenied:
        _show_metrics(metrics)
        st.info("이 케이스의 코멘트는 담당 검토자와 관리 권한이 있는 사용자만 볼 수 있습니다.")
        return
    except cases.CaseError:
        _show_metrics(metrics)
        st.info("아직 배정되지 않은 케이스입니다. 담당 검토자를 배정한 뒤 사용하세요.")
        return
    except (*_ERRORS, GoogleAPICallError):
        st.error("저장된 코멘트를 불러오지 못했습니다.")
        return

    if role != users.REVIEWER:
        st.info("코멘트 생성은 담당 검토자만 할 수 있습니다.")
    else:
        label = "코멘트 다시 생성" if saved else "LLM 설명 받기"
        if st.button(label, key=f"llm_comment_{case_id}_{frame}"):
            try:
                with st.spinner("LLM 설명을 받는 중..."):
                    saved = _create_opinion(
                        user.uid, case_id, frame, payload, refresh=bool(saved)
                    )
            except _ERRORS as error:
                st.error(str(error))
            except GoogleAPICallError:
                st.error("저장소에 연결하지 못했습니다. 잠시 후 다시 시도하세요.")

    explanations = (
        {item["name"]: item["explanation"] for item in saved["opinion"]["structures"]}
        if saved
        else None
    )
    _show_metrics(metrics, explanations)
    if saved:
        _show(saved)


# ---- 시안 모양 화면(components/ai_ui)에 보낼 값 ----
# [han 수정 2026-12-10] 위의 render_ai_comment는 그대로 두고, custom component용 값을 만드는 함수를 더했다.


def frame_comparison(image, ai_labels, contours: dict, dicom_file, frame_info: dict | None, batch_results):
    """AI 분할과 전문가 윤곽을 비교한 수치와 LLM에 보낼 값. 비교할 수 없으면 ValueError(KeyError)."""
    ai_masks = comparison.masks_from_labels(ai_labels)
    expert_masks = comparison.expert_masks_from_contours(image.shape, contours)
    metrics = comparison.compare_masks(ai_masks, expert_masks, pixel_spacing=_pixel_spacing(dicom_file))
    payload = {"structures": metrics}
    if frame_info:
        payload["frame"] = frame_info
    summary = comparison.case_validation_summary(batch_results)
    if summary:
        payload["case_validation"] = summary
    return metrics, payload


def _area_text(entry: dict, key: str) -> str:
    unit, suffix = ("mm²", "_mm2") if "ai_area_mm2" in entry else ("px²", "_px")
    return f"{entry[key + suffix]:,.0f} {unit}"


def metric_row(name: str, entry: dict) -> dict:
    """표의 한 줄: 부위, 앱이 계산한 수치, 겹침 (시안 renderLlm의 .lr)."""
    level = entry.get("overlap", "none")
    row = {
        "id": name,
        "name": STRUCTURE_LABELS[name],
        "overlap": {"label": OVERLAP_LABELS[level], "level": level},
        "small": [],
    }
    if not entry["expert_available"]:
        row["num"] = f"AI 면적 {_area_text(entry, 'ai_area')}"
        return row
    unit, suffix = ("mm²", "_mm2") if "ai_area_mm2" in entry else ("px²", "_px")
    row["num"] = f"Dice {entry['dice']:.2f}, IoU {entry['iou']:.2f}"
    row["small"] = [
        f"전문가 {entry['expert_area' + suffix]:,.0f} / AI {entry['ai_area' + suffix]:,.0f} {unit}, "
        f"면적 오차 {entry['area_error_percent']:.1f}%",
        f"AI에만 {entry['false_positive' + suffix]:,.0f}, 전문가에만 {entry['false_negative' + suffix]:,.0f} {unit}",
    ]
    return row


def ai_panel(*, case_id: str, frame: str, metrics: dict, payload: dict, user, role: str,
             pending: bool = False, error: str | None = None) -> dict:
    """AI 분할 탭 아래 LLM 칸의 내용 (표, 받은 설명, 버튼)."""
    from src.ui import llm_panel

    rows = [metric_row(name, entry) for name, entry in metrics.items()]
    return llm_panel.build(
        role=role,
        rows=rows,
        load_saved=lambda: _saved_opinion(user.uid, case_id, frame, payload),
        explanations=lambda saved: {item["name"]: item["explanation"] for item in saved["opinion"]["structures"]},
        unassigned=llm_panel.UNASSIGNED_AI,
        pending=pending,
        error=error,
        ask="llm_ai",
        columns="ai",
    )


def request_ai_opinion(*, case_id: str, frame: str, payload: dict, user) -> str | None:
    """LLM 설명을 받아 저장한다 (이미 받은 것이 있으면 다시 받는다). 잘 안 되면 화면에 보일 문장을, 잘 되면 None을 돌려준다."""
    try:
        refresh = bool(_saved_opinion(user.uid, case_id, frame, payload))
        _create_opinion(user.uid, case_id, frame, payload, refresh=refresh)
    except users.PermissionDenied:
        return "설명 받기는 담당 검토자만 할 수 있습니다."
    except _ERRORS as error:
        return str(error)
    except GoogleAPICallError:
        return "저장소에 연결하지 못했습니다. 잠시 후 다시 시도하세요."
    return None


def remember_for_review(case_id: str, frame: str, metrics: dict) -> None:
    """3단계 '검토하기'의 AI 결과 판정 칸이 쓸 이 프레임의 결과를 기억해 둔다."""
    st.session_state["last_ai"] = {"case_id": case_id, "frame": frame, "model": ALGORITHM_NAME, "metrics": metrics}

