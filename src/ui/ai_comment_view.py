"""AI 분석 영역 아래의 'LLM 참고 코멘트' 화면.

버튼을 누르면 비교 수치를 저장하고 LLM 코멘트를 받아 저장한다. 같은 결과의 코멘트가
이미 있으면 다시 호출하지 않고 보여준다. 저장과 호출 권한은 담당 검토자에게만 있다.
"""

from __future__ import annotations

import pydicom
import streamlit as st
from google.api_core.exceptions import GoogleAPICallError

from src.backend import analysis, cases, comparison, llm, users
from src.backend.firebase_client import FirebaseConfigError
from src.review.review_page import render_ai_verdict

ALGORITHM_NAME = "ai_cine_mobileunetv2"
DISCLAIMER = "교육용 참고 코멘트입니다. 진단이 아니며 검토자가 영상으로 확인해야 합니다."
STRUCTURE_LABELS = {
    "lv_cavity": "좌심실 내강",
    "lv_myocardium": "좌심실 심근",
    "rv_cavity": "우심실 내강",
}
AGREEMENT_LABELS = {
    "good": "일치 양호",
    "partial": "부분 일치",
    "poor": "불일치 큼",
    "unknown": "비교 기준 없음",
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


def _saved_opinion(uid: str, case_id: str, frame: str, metrics: dict) -> dict | None:
    for record in analysis.list_analyses(uid, case_id):
        if record["frame"] == frame and record["metrics"] == metrics:
            found = analysis.list_opinions(uid, case_id, record["record_id"])
            return found[-1] if found else None
    return None


def _create_opinion(uid, case_id, frame, metrics, images, *, refresh) -> dict:
    record = analysis.save_analysis(
        uid,
        case_id,
        frame=frame,
        algorithm=ALGORITHM_NAME,
        params={},
        metrics=metrics,
    )
    return analysis.get_or_create_opinion(
        uid, case_id, record["record_id"], images, refresh=refresh
    )


def _show(saved: dict) -> None:
    opinion = saved["opinion"]
    with st.container(border=True):
        st.write(opinion["summary"])
        for item in opinion["structures"]:
            st.markdown(
                f"**{STRUCTURE_LABELS[item['name']]}** · "
                f"{AGREEMENT_LABELS[item['agreement']]}"
            )
            st.write(item["comment"])
        if opinion["check_points"]:
            st.markdown("**확인할 점**")
            for point in opinion["check_points"]:
                st.markdown(f"- {point}")
        st.caption(f"한계: {opinion['limitations']}")
        st.caption(f"{saved['model']} · {saved['requested_at'][:19]} (UTC)")


def render_ai_comment(
    *, case_id: str, frame: str, dicom_file, image, ai_labels, contours: dict, user, role
) -> None:
    st.divider()
    st.subheader("LLM 참고 코멘트")
    st.caption(DISCLAIMER)

    try:
        ai_masks = comparison.masks_from_labels(ai_labels)
        expert_masks = comparison.expert_masks_from_contours(image.shape, contours)
        metrics = comparison.compare_masks(
            ai_masks, expert_masks, pixel_spacing=_pixel_spacing(dicom_file)
        )
    except ValueError as error:
        st.info(str(error))
        return

    only_ai = [
        STRUCTURE_LABELS[name]
        for name, entry in metrics.items()
        if not entry["expert_available"]
    ]
    if only_ai:
        st.caption(f"전문가 윤곽이 없어 AI 결과만 설명하는 부위: {', '.join(only_ai)}")

    try:
        saved = _saved_opinion(user.uid, case_id, frame, metrics)
    except users.PermissionDenied:
        st.info("이 케이스의 코멘트는 담당 검토자와 관리 권한이 있는 사용자만 볼 수 있습니다.")
        return
    except cases.CaseError:
        st.info("아직 배정되지 않은 케이스입니다. 담당 검토자를 배정한 뒤 사용하세요.")
        return
    except (*_ERRORS, GoogleAPICallError):
        st.error("저장된 코멘트를 불러오지 못했습니다.")
        # LLM 코멘트를 못 불러와도 사람 판정은 남길 수 있게 한다
        render_ai_verdict(case_id, frame, ALGORITHM_NAME, metrics, user, role)
        return

    if role != users.REVIEWER:
        st.info("코멘트 생성은 담당 검토자만 할 수 있습니다.")
    else:
        label = "코멘트 다시 생성" if saved else "LLM 코멘트 생성"
        if st.button(label, key=f"llm_comment_{case_id}_{frame}"):
            try:
                images = comparison.build_images(image, ai_masks, expert_masks)
                with st.spinner("LLM 코멘트를 만드는 중..."):
                    saved = _create_opinion(
                        user.uid, case_id, frame, metrics, images, refresh=bool(saved)
                    )
            except _ERRORS as error:
                st.error(str(error))
            except GoogleAPICallError:
                st.error("저장소에 연결하지 못했습니다. 잠시 후 다시 시도하세요.")

    if saved:
        _show(saved)

    # 사람이 AI 결과를 승인·수정 필요·거절로 판정 (C 담당, 검토 메모로 저장)
    render_ai_verdict(case_id, frame, ALGORITHM_NAME, metrics, user, role)
