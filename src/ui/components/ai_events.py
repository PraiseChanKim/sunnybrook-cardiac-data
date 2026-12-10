"""'AI 분할', '성능 검증' 탭 컴포넌트가 보낸 이벤트를 처리한다.

화면(JS)은 눌린 것을 {id, type, payload}로 알려 주기만 하고, 상태 변경과 권한 확인은 모두 여기(Python)에서 한다.
같은 id는 두 번 처리하지 않는다 (컴포넌트 값은 rerun 후에도 남아 있을 수 있다).
state는 st.session_state 또는 같은 방식으로 쓰는 dict다 (테스트에서 직접 넘긴다).

단면과 위상은 오른쪽 '위치' 칸의 위젯 값(slice_..., phase_...)을 바꿔서 옮긴다. 시안처럼 탭을 오가도 같은 곳을 본다.
"""

from __future__ import annotations

from src.backend import users
from src.ui.components.case_events import already_seen

METHOD_KEY = "ai_method"          # 0 AI 모델, 1 Otsu + 형태학, 2 영역 확장
DIFF_KEY = "ai_diff"              # 픽셀 일치 보기
REGION_KEY = "ai_val_region"      # 성능 검증에서 비교할 전문가 영역: "cavity" 또는 "myo"
FORCE_KEY = "ai_val_force"        # 케이스 전체 다시 계산
PENDING_KEY = "ai_llm_pending"    # LLM 설명을 받는 중인 칸의 이름
ERROR_KEY = "ai_llm_error"        # (칸의 이름, 받지 못한 이유)
TAB_KEY = "viewer_tabs"
AI_TAB_LABEL = "AI 분할"
METHOD_COUNT = 3
REGIONS = ("cavity", "myo")


def _set_phase(state, ctx: dict, slice_no: int, phase: int) -> None:
    """오른쪽 '위치' 칸의 위상 위젯(슬라이더 또는 '윤곽선 있는 위상만' 선택 상자)을 옮긴다."""
    case_id = ctx["case_id"]
    if not 1 <= phase <= int(ctx.get("phase_count") or 0):
        return
    if state.get("only_contours"):
        if phase in ctx.get("contour_phases", ()) and slice_no == ctx.get("slice"):
            state[f"phase_c_{case_id}_{slice_no}"] = phase
    else:
        state[f"phase_{case_id}_{slice_no}"] = phase


def _set_slice(state, ctx: dict, slice_no: int, phase: int | None) -> None:
    if slice_no not in ctx.get("slices", ()):
        return
    state[ctx["slice_key"]] = slice_no
    if phase:
        _set_phase(state, ctx, slice_no, phase)


def handle(event: dict | None, ctx: dict, state) -> bool:
    """ctx: case_id, role, slice_key, slice, slices, phase, phase_count, phases {"ED": n, "ES": n},
    contour_phases, llm_key (지금 열린 칸의 이름).

    처리했으면 True. 모르는 이벤트, 이미 처리한 id, 허용되지 않은 값은 무시한다.
    """
    if not isinstance(event, dict) or already_seen(state, event.get("id")):
        return False
    kind, payload = event.get("type"), event.get("payload") or {}

    if kind == "ai_phase":
        phase = (ctx.get("phases") or {}).get(payload.get("name"))
        if not phase:
            return False
        _set_phase(state, ctx, ctx["slice"], int(phase))
        return True
    if kind == "ai_slice":
        delta = payload.get("delta")
        slices = list(ctx.get("slices", ()))
        if delta not in (-1, 1) or ctx.get("slice") not in slices:
            return False
        target = min(len(slices) - 1, max(0, slices.index(ctx["slice"]) + delta))
        _set_slice(state, ctx, slices[target], ctx.get("phase"))
        return True
    if kind == "ai_method":
        method = payload.get("method")
        if not isinstance(method, int) or isinstance(method, bool) or not 0 <= method < METHOD_COUNT:
            return False
        state[METHOD_KEY] = method
        if method != 0:
            state[REGION_KEY] = "cavity"   # 알고리즘 방법은 좌심실 내강만 나눈다
        return True
    if kind == "ai_diff":
        state[DIFF_KEY] = bool(payload.get("on"))
        return True
    if kind == "ai_goto":  # 성능 검증의 칸이나 그림을 누르면 그 단면과 위상으로 AI 분할 탭을 연다
        slice_no, phase = payload.get("slice"), payload.get("phase")
        if not isinstance(slice_no, int) or not isinstance(phase, int):
            return False
        if slice_no not in ctx.get("slices", ()):
            return False
        _set_slice(state, ctx, slice_no, None)
        state[f"phase_{ctx['case_id']}_{slice_no}"] = phase if 1 <= phase <= int(ctx.get("phase_count") or 0) else 1
        if state.get("only_contours") and phase in ctx.get("contour_phases", ()):
            state[f"phase_c_{ctx['case_id']}_{slice_no}"] = phase
        state[TAB_KEY] = AI_TAB_LABEL
        return True
    if kind == "val_region":
        region = payload.get("region")
        if region not in REGIONS:
            return False
        if region == "myo" and state.get(METHOD_KEY, 0) != 0:
            return False
        state[REGION_KEY] = region
        return True
    if kind == "val_recalc":
        state[FORCE_KEY] = True
        return True
    if kind in ("llm_ai", "llm_val"):
        # 설명 받기는 담당 검토자만. 실제 권한은 저장소가 한 번 더 확인한다
        if ctx.get("role") != users.REVIEWER or not ctx.get("llm_key"):
            return False
        state[PENDING_KEY] = ctx["llm_key"]
        return True
    return False
