"""영상처리(ROI 전후 비교)·성능 검증 탭 아래의 'LLM 참고 코멘트'와 검토하기의 'LLM 참고 모음'.

AI 분할 탭(ai_comment_view)과 같은 방식이다. 앱이 계산한 수치를 먼저 보여 주고, 담당
검토자가 버튼을 누르면 그 수치를 저장한 뒤 수치만 LLM에 보내 설명을 받아 저장한다 (영상은
보내지 않는다). 같은 수치의 코멘트가 이미 있으면 다시 부르지 않고 보여 준다.
요청 문구와 응답 형식은 수치의 kind로 정해진다 (llm.instruction_for).
"""

from __future__ import annotations

import streamlit as st
from google.api_core.exceptions import GoogleAPICallError

from src.backend import analysis, cases, llm, users
from src.backend.access import GUEST
from src.backend.firebase_client import FirebaseConfigError
from src.backend.llm_payloads import image_rows, validation_rows

IMAGE_ALGORITHM = "llm_image_roi"
VALIDATION_ALGORITHM = "llm_case_validation"
AI_ALGORITHM = "ai_cine_mobileunetv2"  # ai_comment_view.ALGORITHM_NAME과 같아야 한다
VALIDATION_FRAME = "case"  # 성능 검증은 케이스 전체에 대한 수치

# 저장된 분석 결과의 알고리즘 이름 → 'LLM 참고 모음'에 보일 탭 이름
KIND_LABELS = {
    IMAGE_ALGORITHM: "영상",
    AI_ALGORITHM: "AI 분할",
    VALIDATION_ALGORITHM: "성능 검증",
}
DISCLAIMER = (
    "LLM은 영상을 보지 않고 수치 정보를 토대로 아래 답변을 작성합니다. "
    "진단이나 판정이 아니며, 판단은 검토자가 영상을 보고 합니다."
)
_ERRORS = (
    llm.LLMError,
    analysis.AnalysisError,
    cases.CaseError,
    users.UserError,
    FirebaseConfigError,
    ValueError,
)


def _saved_opinion(uid: str, case_id: str, frame: str, payload: dict) -> dict | None:
    """같은 프레임·같은 수치로 지금 요청 문구를 써서 받은 의견 중 가장 최근 것."""
    instruction = llm.instruction_for(payload)
    for record in analysis.list_analyses(uid, case_id):
        if record["frame"] == frame and record["metrics"] == payload:
            found = [
                opinion
                for opinion in analysis.list_opinions(uid, case_id, record["record_id"])
                if opinion.get("instruction") == instruction
            ]
            return found[-1] if found else None
    return None


def _create_opinion(uid, case_id, frame, payload, *, algorithm, params, refresh) -> dict:
    record = analysis.save_analysis(
        uid,
        case_id,
        frame=frame,
        algorithm=algorithm,
        params=params,
        metrics=payload,
    )
    return analysis.get_or_create_opinion(uid, case_id, record["record_id"], refresh=refresh)


def _show_rows(kind: str, rows: list[tuple[str, str]], explanations: dict | None = None) -> None:
    """항목 | 앱이 계산한 수치 | LLM 설명. 설명을 받기 전에는 수치만."""
    labels = llm.ITEM_NAMES[kind]
    table = []
    for name, text in rows:
        row = {"항목": labels.get(name, name), "앱이 계산한 수치": text}
        if explanations is not None:
            row["LLM 설명"] = explanations.get(name, "-")
        table.append(row)
    if table:
        st.dataframe(table, hide_index=True, use_container_width=True)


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


def _render(*, kind, algorithm, params, case_id, frame, payload, rows, user, role) -> None:
    st.divider()
    st.subheader("LLM 참고 코멘트")
    st.caption(DISCLAIMER)

    try:
        saved = _saved_opinion(user.uid, case_id, frame, payload)
    except users.PermissionDenied:
        _show_rows(kind, rows)
        st.info("이 케이스의 코멘트는 담당 검토자와 관리 권한이 있는 사용자만 볼 수 있습니다.")
        return
    except cases.CaseError:
        _show_rows(kind, rows)
        st.info("아직 배정되지 않은 케이스입니다. 담당 검토자를 배정한 뒤 사용하세요.")
        return
    except (*_ERRORS, GoogleAPICallError):
        _show_rows(kind, rows)
        st.error("저장된 코멘트를 불러오지 못했습니다.")
        return

    if role != users.REVIEWER:
        st.info("코멘트 생성은 담당 검토자만 할 수 있습니다.")
    else:
        label = "코멘트 다시 생성" if saved else "LLM 설명 받기"
        if st.button(label, key=f"llm_{kind}_{case_id}_{frame}"):
            try:
                with st.spinner("LLM 설명을 받는 중..."):
                    saved = _create_opinion(
                        user.uid, case_id, frame, payload,
                        algorithm=algorithm, params=params, refresh=bool(saved),
                    )
            except _ERRORS as error:
                st.error(str(error))
            except GoogleAPICallError:
                st.error("저장소에 연결하지 못했습니다. 잠시 후 다시 시도하세요.")

    explanations = (
        {item["name"]: item["explanation"] for item in saved["opinion"].get("items", [])}
        if saved
        else None
    )
    _show_rows(kind, rows, explanations)
    if saved:
        _show(saved)


def _rows_or_default(rows, payload, build):
    return list(rows) if rows is not None else build(payload)


def render_image_comment(
    *,
    case_id: str,
    frame: str,
    payload: dict | None,
    rows: list[tuple[str, str]] | None,
    user,
    role,
) -> None:
    """영상 탭: 영상처리 전후 ROI 비교 아래에 둔다.

    payload: llm_payloads.image_payload 결과. 영상처리를 고르지 않았거나 ROI가 없으면 None.
    rows: (항목 이름, 앱이 계산한 수치 글). 항목 이름은 llm.ITEM_NAMES["image_processing"]의 키.
          None이면 llm_payloads.image_rows(payload)로 만든다.
    """
    if role == GUEST:
        return
    if payload is None:
        st.caption(
            "영상처리를 고르고 ROI를 지정하면, 처리 전후 밝기 수치에 대한 "
            "LLM 참고 코멘트를 받을 수 있습니다."
        )
        return
    _render(
        kind=llm.IMAGE_PROCESSING,
        algorithm=IMAGE_ALGORITHM,
        params=payload.get("algorithm", {}),
        case_id=case_id,
        frame=frame,
        payload=payload,
        rows=_rows_or_default(rows, payload, image_rows),
        user=user,
        role=role,
    )


def render_validation_comment(
    *,
    case_id: str,
    payload: dict | None,
    rows: list[tuple[str, str]] | None,
    user,
    role,
) -> None:
    """성능 검증 탭: 케이스 성능 검증 결과 아래에 둔다.

    payload: llm_payloads.validation_payload 결과. 검증을 아직 안 돌렸으면 None.
    rows: (항목 이름, 앱이 계산한 수치 글). 항목 이름은 llm.ITEM_NAMES["case_validation"]의 키.
          None이면 llm_payloads.validation_rows(payload)로 만든다.
    """
    if role == GUEST:
        return
    if payload is None:
        st.caption(
            "케이스 성능 검증을 실행하면, 프레임별 Dice 분포에 대한 "
            "LLM 참고 코멘트를 받을 수 있습니다."
        )
        return
    _render(
        kind=llm.CASE_VALIDATION,
        algorithm=VALIDATION_ALGORITHM,
        params={"region": payload.get("region"), "ai_class": payload.get("ai_class")},
        case_id=case_id,
        frame=VALIDATION_FRAME,
        payload=payload,
        rows=_rows_or_default(rows, payload, validation_rows),
        user=user,
        role=role,
    )


def _where(record: dict) -> str:
    """확인해 볼 것이 나온 곳. 프레임 위치가 수치에 있으면 단면·위상으로."""
    if record.get("frame") == VALIDATION_FRAME:
        return "케이스 전체"
    info = (record.get("metrics") or {}).get("frame") or {}
    if info.get("slice") is not None and info.get("phase") is not None:
        text = f"단면 {info['slice']}, 위상 {info['phase']}"
        return text + (f" ({info['phase_label']})" if info.get("phase_label") else "")
    return str(record.get("frame"))


def case_check_points(uid: str, case_id: str) -> list[dict]:
    """케이스에 저장된 LLM 코멘트들의 '영상에서 확인해 볼 것'을 한 목록으로 (검토하기 'LLM 참고 모음').

    LLM을 다시 부르지 않고 앱이 모은다. 분석 결과마다 지금 요청 문구로 받은 가장 최근 의견만 쓴다.
    반환: [{"text", "kind" (영상/AI 분할/성능 검증), "where" (단면·위상, 파일 이름, "케이스 전체"),
            "summary"}], 같은 글은 한 번만. 볼 권한이 없거나 불러오지 못하면 [].
    """
    try:
        records = analysis.list_analyses(uid, case_id)
        found, seen = [], set()
        for record in records:
            kind = KIND_LABELS.get(record.get("algorithm"))
            if kind is None:
                continue
            try:
                instruction = llm.instruction_for(record.get("metrics"))
            except llm.LLMError:
                continue
            opinions = [
                opinion
                for opinion in analysis.list_opinions(uid, case_id, record["record_id"])
                if opinion.get("instruction") == instruction
            ]
            if not opinions:
                continue
            opinion = opinions[-1]["opinion"]
            for text in opinion.get("check_points", []):
                text = str(text).strip()
                if not text or text in seen:
                    continue
                seen.add(text)
                found.append(
                    {
                        "text": text,
                        "kind": kind,
                        "where": _where(record),
                        "summary": opinion.get("summary", ""),
                    }
                )
        return found
    except (*_ERRORS, GoogleAPICallError):
        return []


# ---- 시안 모양 화면(components/ai_ui)에 보낼 값 (성능 검증 탭) ----
# [han 수정 2026-12-10] 위의 render_validation_comment는 그대로 두고, custom component용 값을 만드는 함수를 더했다.


def validation_view_rows(payload: dict) -> list[dict]:
    """시안 llmPanel의 성능 검증 줄: 평균 Dice, ED와 ES, 위 가운데 아래, 기준 미만 프레임 (값은 앱이 계산한 것)."""
    from src.backend.comparison import OVERLAP_LOW

    summary = payload["summary"]

    def two(value):
        return "-" if value is None else f"{value:.2f}"

    rows = [{
        "id": "overall", "name": "평균 Dice (최소 ~ 최대)",
        "num": f"{two(summary['mean_dice'])} ({two(summary['min_dice'])} ~ {two(summary['max_dice'])})",
    }]
    if summary["mean_dice_ed"] is not None or summary["mean_dice_es"] is not None:
        rows.append({"id": "phase", "name": "ED 평균 / ES 평균",
                     "num": f"{two(summary['mean_dice_ed'])} / {two(summary['mean_dice_es'])}"})
    positions = summary["mean_dice_by_position"]
    if any(value is not None for value in positions.values()):
        rows.append({"id": "position", "name": "위 / 가운데 / 아래 단면 평균",
                     "num": " / ".join(two(positions.get(key)) for key in ("upper", "middle", "lower"))})
    rows.append({"id": "low_frames", "name": f"기준({OVERLAP_LOW:.2f}) 미만 프레임",
                 "num": f"{summary['frames_below_low']} / {summary['evaluated']}"})
    return [{**row, "small": [], "overlap": None} for row in rows]


def validation_panel(*, case_id: str, payload: dict | None, user, role: str,
                     pending: bool = False, error: str | None = None) -> dict:
    """성능 검증 탭 아래 LLM 칸의 내용. Guest에게는 아무것도 보이지 않는다 (mode: "none")."""
    from src.ui import llm_panel

    if role == GUEST:
        return {"mode": "none"}
    if payload is None:
        return {"mode": "none"}
    return llm_panel.build(
        role=role,
        rows=validation_view_rows(payload),
        load_saved=lambda: _saved_opinion(user.uid, case_id, VALIDATION_FRAME, payload),
        explanations=lambda saved: {item["name"]: item["explanation"] for item in saved["opinion"].get("items", [])},
        unassigned=llm_panel.UNASSIGNED_VAL,
        pending=pending,
        error=error,
        ask="llm_val",
        columns="val",
    )


def request_validation_opinion(*, case_id: str, payload: dict, user) -> str | None:
    """LLM 설명을 받아 저장한다 (이미 받은 것이 있으면 다시 받는다). 잘 안 되면 화면에 보일 문장, 잘 되면 None."""
    try:
        refresh = bool(_saved_opinion(user.uid, case_id, VALIDATION_FRAME, payload))
        _create_opinion(
            user.uid, case_id, VALIDATION_FRAME, payload,
            algorithm=VALIDATION_ALGORITHM,
            params={"region": payload.get("region"), "ai_class": payload.get("ai_class")},
            refresh=refresh,
        )
    except users.PermissionDenied:
        return "설명 받기는 담당 검토자만 할 수 있습니다."
    except _ERRORS as error:
        return str(error)
    except GoogleAPICallError:
        return "저장소에 연결하지 못했습니다. 잠시 후 다시 시도하세요."
    return None
