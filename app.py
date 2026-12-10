from src.imaging.ai_class_labels import (
    class_display_name,
    class_for_expert_region,
    class_option,
)
from src.imaging.ai_segmentation import (
    load_model,
    predict_dicom,
    overlay_ai,
)
from src.imaging.ai_evaluation import (
    expert_region_masks,
    compare_masks,
    difference_overlay,
)
from src.imaging.ai_batch_evaluation import (
    eligible_case_frames,
    run_case_evaluation,
    LV_CAVITY,
    LV_MYO,
)
from src.imaging.contour import (
    load_contours,
    calculate_contour_areas,
    draw_contours,
    analyze_contour_roi,
)
import numpy as np
import plotly.graph_objects as go
from PIL import Image
from streamlit_cropper import st_cropper
from src.imaging.roi_analysis import analyze_roi
from pathlib import Path

import streamlit as st

from src.imaging.dicom_loader import load_dicom
from src.imaging.image_processing import (
    apply_clahe,
    apply_gaussian_blur,
    apply_canny,
)
from src.ui.ai_comment_view import render_ai_comment
from src.ui.auth_view import require_login
from src.ui.auth_view import ROLE_LABELS
from src.backend.access import GUEST
from src.ui.assign_view import render_assign
from src.ui.home_view import render_explore, render_intake, render_my_work
from src.ui.layout import CASE_PAGE, page_key, page_notice, render_top_bar
from src.ui.ui_kit import FOCUS_KEY
from src.review.review_page import get_store as get_review_store
from src.backend.access import can_view_case, require_view
from src.backend.worklist import build_worklist
from src.ui.cine_view import cine_state_key, load_case_series, render_cine_player
from src.backend.review_store import ReviewStoreError
from src.backend.users import PermissionDenied
from src.ui.user_admin_view import render_user_management
from src.ui import viewer_tools
from src.ui import case_steps
from src.ui import step2_image  # [han 수정 2026-12-10]
from src.ui import step2_ai  # [han 수정 2026-12-10] AI 분할, 성능 검증 탭
from src.ui.llm_tab_view import render_image_comment, render_validation_comment
from src.backend.llm_payloads import case_positions, image_payload, validation_payload
from src.review import review_page

st.set_page_config(
    page_title="Sunnybrook Cardiac PACS",
    page_icon="🫀",
    layout="wide",
    initial_sidebar_state="collapsed",
)


st.markdown("""
<style>

/* ==============================
   3. 메인 화면 제목
============================== */

[data-testid="stMain"] h2 {
    font-size: 30px !important;
}

[data-testid="stMain"] h3 {
    font-size: 24px !important;
}

/* ==============================
   4. 입력창 라벨
============================== */

[data-testid="stMain"] [data-testid="stWidgetLabel"] p {
    font-size: 16px !important;
    font-weight: 500 !important;
}

/* ==============================
   5. 검색창 및 선택창
============================== */

[data-testid="stMain"] input {
    font-size: 16px !important;
    min-height: 40px !important;
}

[data-testid="stMain"] [data-baseweb="select"] {
    font-size: 16px !important;
    min-height: 44px !important;
}

[data-testid="stMain"] [data-baseweb="select"] span {
    font-size: 16px !important;
}

/* ==============================
   6. 보조 설명
============================== */

[data-testid="stMain"] [data-testid="stCaptionContainer"] p {
    font-size: 14px !important;
}

</style>
""", unsafe_allow_html=True)


ROOT = Path(__file__).resolve().parent

MODEL_PATH = ROOT / "models" / "cine_model.onnx"

@st.cache_resource
def get_ai_model():
    return load_model(MODEL_PATH)


TRAIN_DIR = (
    ROOT
    / "data"
    / "Sunnybrook Cardiac MR Database DICOMPart3"
    / "Sunnybrook Cardiac MR Database DICOMPart3"
    / "TrainingDataDICOM"
)

CONTOUR_DIR = (
    ROOT
    / "data"
    / "Sunnybrook Cardiac MR Database ContoursPart3"
    / "Sunnybrook Cardiac MR Database ContoursPart3"
    / "TrainingDataContours"
)

# [han 수정 2026-12-10] 영상 확대·이동과 ROI 전후 비교는 src/ui/step2_image.py와 components/image_ui.js로 옮겼다.


# ------------------------------------------
# Login
# ------------------------------------------

# 로그인하지 않았거나 역할이 없으면 여기서 실행이 멈춥니다.
user, role = require_login()

# ------------------------------------------
# 상단 바 (로고 · 역할별 메뉴 · 계정)
# ------------------------------------------

page = render_top_bar(user, role)

# 역할별 업무 목록 제목
WORKLIST_TITLES = {"reviewer": "내 업무", "admin": "전체 케이스", "registrar": "케이스", "guest": "검토가 끝난 케이스"}

# ------------------------------------------
# Local Dataset
# ------------------------------------------

if TRAIN_DIR.exists():
    cases = sorted(
        folder
        for folder in TRAIN_DIR.iterdir()
        if folder.is_dir() and (folder / "DICOM").is_dir()
    )
else:
    cases = []

# 화면마다 key가 다른 칸에 그린다: 메뉴를 바꾸면 새 화면이 살짝 올라오며 나타난다.
# (아래 케이스 화면이 길어 with 블록 대신 열어 두고, 스크립트가 끝나면 그대로 닫힌다)
st.container(key=page_key(page)).__enter__()
case_ids = [case.name for case in cases]

# ------------------------------------------
# 역할별 첫 화면
# ------------------------------------------

if page == "배정":
    render_assign(case_ids, user, train_dir=TRAIN_DIR)

elif page == "내 업무":
    render_my_work(case_ids, user, train_dir=TRAIN_DIR)

elif page == "접수":
    render_intake(case_ids, user, role, train_dir=TRAIN_DIR)

elif page == "둘러보기":
    render_explore(case_ids, user, train_dir=TRAIN_DIR, contour_dir=CONTOUR_DIR)

elif page == "사용자":
    render_user_management(user, case_ids=case_ids)

# ------------------------------------------
# 케이스 작업 공간 (모든 역할 공통)
# ------------------------------------------

elif page == CASE_PAGE:
    # 케이스 화면도 다른 화면과 같은 폭(1320px)·같은 좌우 여백을 쓴다 (layout._SHELL_CSS)

    if not cases:
        st.error(
            "로컬 DICOM 데이터를 찾을 수 없습니다. "
            "data 폴더에 Sunnybrook 데이터셋이 있는지 확인하세요."
        )
        st.stop()

    # 역할별로 볼 수 있는 케이스만 남긴다 (docs/access-policy.md)
    # 상태를 읽지 못하면 아무것도 보여 주지 않는다.
    try:
        case_states = {
            state["case_id"]: state
            for state in get_review_store().get_cases([case.name for case in cases])
        }
    except ReviewStoreError as error:
        st.error(str(error))
        st.stop()

    viewable_cases = [
        case for case in cases
        if can_view_case(case_states.get(case.name), user.uid, role)
    ]

    if not viewable_cases:
        st.info(
            "지금 볼 수 있는 케이스가 없습니다. "
            + ("담당자의 검토가 끝난 케이스가 생기면 여기에 보입니다."
               if role == GUEST else
               "배정된 케이스나 검토가 끝난 케이스가 생기면 여기에 보입니다.")
        )
        st.stop()

    # ======================================
    # 3단계: 1 케이스 고르기 → 2 영상 분석 → 3 검토하기 (src/ui/case_steps.py, 시안 ia-redesign.html)
    # ======================================
    store = get_review_store()
    if role != GUEST:
        try:
            review_page._load_names(user)  # 화면 표시 이름 (담당 칸)
        except ReviewStoreError:
            pass
    names_for_list = {} if role == GUEST else st.session_state.get("review_names", {})
    local_ids = {case.name: case for case in viewable_cases}
    # [han 수정 2026-12-10] 시안 cwGroups 순서 (관리 담당자: 검토 전, 검토 중, 재검토 요청, 검토 완료)
    ordered_states = case_steps.ordered_states(
        [case_states.get(name, {"case_id": name}) for name in local_ids], user.uid, role)
    order = [state["case_id"] for state in ordered_states]
    guest_names = case_steps.masked_assignees(ordered_states, role)

    # 첫 화면(내 업무·접수·둘러보기)에서 케이스를 눌러 들어왔으면 1단계를 건너뛰고 2단계부터
    focus = st.session_state.pop(FOCUS_KEY, None)
    if focus in local_ids:
        case_steps.open_case(focus, 2)
    picked_id = st.session_state.get(case_steps.PICK_KEY)
    if picked_id not in local_ids:
        picked_id = None
        st.session_state[case_steps.STEP_KEY] = 1
    step = case_steps.current_step()

    # 화면 틀(컴포넌트)이 보낸 이벤트를 Python에서 처리할 때 쓰는 값
    case_steps.configure(uid=user.uid, role=role, case_ids=order, case_id=picked_id, names=names_for_list,
                         train_dir=TRAIN_DIR)
    case_steps.render_toast()  # 저장, 배정 같은 결과는 시안처럼 화면 아래 가운데에 잠깐 보인다
    case_steps.render_steps(step, role, picked_id is not None)

    if step == 1:
        if role == GUEST:  # Guest는 둘러보기에서 고른다
            st.session_state[case_steps.STEP_KEY] = 1
        case_steps.render_pick(ordered_states, names=names_for_list, train_dir=TRAIN_DIR,
                               contour_dir=CONTOUR_DIR, role=role)
        page_notice()
        st.stop()

    selected_case = local_ids[picked_id]
    # 영상·AI·검토 패널을 읽기 직전에 한 번 더 확인한다.
    try:
        require_view(case_states.get(selected_case.name), user.uid, role)
    except PermissionDenied as error:
        st.error(str(error))
        st.stop()

    # DICOM 헤더로 단면(심장 위→아래)과 위상(심장 주기)을 나눈다. 파일명 순서에 기대지 않는다.
    series = load_case_series(str(TRAIN_DIR), selected_case.name)
    if not series:
        st.warning("이 케이스에 DICOM 파일이 없습니다.")
        st.stop()
    slice_count = len(series)
    # 케이스의 모든 DICOM 파일 (케이스 성능 검증 탭에서 씀)
    dicom_files = sorted(frame.path for frames in series.values() for frame in frames)
    positions = case_steps.frame_index(series)
    case_state = case_states.get(selected_case.name) or {"case_id": selected_case.name}
    display_names = {} if role == GUEST else st.session_state.get("review_names", {})
    case_steps.configure(uid=user.uid, role=role, case_ids=order, positions=positions, case_id=selected_case.name,
                         names=display_names, train_dir=TRAIN_DIR, case_state=case_state)
    first_phase_count = len(next(iter(series.values())))

    case_steps.render_header(
        selected_case.name, case_state, order, slice_count=slice_count, phase_count=first_phase_count,
        role=role, uid=user.uid, names=display_names, masked=guest_names,
    )
    # 지금 보는 시점 (2단계 위젯이 3단계에서 지워져도 되살린다)
    ctx = st.session_state.get(case_steps.CTX_KEY) or {}
    if ctx.get("case") != selected_case.name:
        ctx = {}
    lv_result = viewer_tools.case_lv(str(TRAIN_DIR), selected_case.name, str(CONTOUR_DIR))
    markers = viewer_tools.phase_markers(lv_result)

    # ======================================
    # 3단계: 검토하기 · 보완 · 기록 · 연습
    # ======================================
    if step == 3:
        snap_slice = ctx.get("slice") or list(series)[(slice_count - 1) // 2]
        snap_frames = series.get(snap_slice) or next(iter(series.values()))
        snap_phase = min(ctx.get("phase") or 1, len(snap_frames))
        snap_algo = ctx.get("algorithm") or "Original"
        snap_file = snap_frames[snap_phase - 1].path
        try:
            snap_image, _ = load_dicom(snap_file)
            if snap_algo == "CLAHE":
                snap_image = apply_clahe(snap_image, clip_limit=ctx.get("params", {}).get("clip_limit", 2.0),
                                         tile_size=ctx.get("params", {}).get("tile_size", 8))
            elif snap_algo == "Gaussian Blur":
                snap_image = apply_gaussian_blur(snap_image, kernel_size=ctx.get("params", {}).get("kernel_size", 5),
                                                 sigma=ctx.get("params", {}).get("sigma", 1.0))
            elif snap_algo == "Canny Edge":
                snap_image = apply_canny(snap_image, low_threshold=ctx.get("params", {}).get("low", 50),
                                         high_threshold=ctx.get("params", {}).get("high", 150))
        except Exception:
            snap_image = None
        label = markers.get(snap_phase) if markers else None
        snap_caption = (f"단면 {snap_slice}, 위상 {snap_phase} / {len(snap_frames)}"
                        + (f" ({label})" if label else "") + f"\n{'원본' if snap_algo == 'Original' else snap_algo}")

        ef_text = f'{lv_result["ef_pct"]:.1f}%' if "error" not in lv_result else "-"
        case_steps.render_review_step(
            selected_case.name, case_state, store=store, user=user, role=role, positions=positions,
            names=display_names, snapshot=snap_image, snapshot_caption=snap_caption,
            back_label="영상 분석에서 다시 보기", case_states=case_states, ef=ef_text, train_dir=TRAIN_DIR,
            snapshot_file=snap_file, dicom_files=dicom_files, ai_model=get_ai_model, contour_dir=CONTOUR_DIR,
            markers=markers, masked=guest_names,
        )
        try:
            memos_now = store.list_memos(selected_case.name)
            case_now = store.get_case(selected_case.name)
        except ReviewStoreError:
            memos_now, case_now = [], case_state
        # 검토를 끝내면 같은 묶음의 다음 케이스로 (시안 caseList)
        case_steps.render_pager(3, role, case_id=selected_case.name,
                                next_case=case_steps.next_in_group(ordered_states, selected_case.name, user.uid, role),
                                decide=case_steps.decide_buttons(
                                    selected_case.name, case_now, memos_now, user, role))
        page_notice()
        st.stop()

    # ======================================
    # 2단계: 영상 분석 (왼쪽 탭 · 오른쪽 위치와 영상처리 옵션)
    # ======================================
    # [han 수정 2026-12-10] 시안처럼 영상 탭 안에 영상과 오른쪽 옵션(단면, 위상, 영상처리)을 함께 그린다.
    # 지금 보는 곳(단면, 위상, 알고리즘, 설정값)은 세션 값이고 src/ui/step2_image.py가 정한다.
    viewer_col = st.container(key="stage2_view")
    view = step2_image.resolve_view(selected_case.name, series, ctx)
    selected_slice, slice_frames, phase_count = view.selected_slice, view.slice_frames, view.phase_count
    selected_phase, selected_file = view.selected_phase, view.selected_file
    algorithm, params = view.algorithm, view.params
    compare, roi_enabled, show_contours = view.compare, view.roi_enabled, view.show_exp

    # 지금 보는 시점을 기억한다: 메모에 함께 저장되고(검토 기록), 3단계 '해당 영상'에 쓴다
    review_page.remember_viewing(selected_case.name, selected_file.stem, algorithm, params)
    st.session_state[case_steps.CTX_KEY] = {
        "case": selected_case.name, "slice": selected_slice, "phase": selected_phase,
        "algorithm": algorithm, "params": dict(params),
    }

    open_tab = "img"  # 지금 열린 분석 탭 (아래 메모 칸의 빠른 문구가 탭마다 다르다)

    # Load and process the selected MRI
    try:
        original, metadata = load_dicom(selected_file)

          # 현재 케이스 및 DICOM 파일과 일치하는 윤곽선
        contours = {}

        if show_contours:
            contours = load_contours(
            CONTOUR_DIR,
            selected_case.name,
            selected_file.stem,
        )
            
        if algorithm == "CLAHE":
            processed = apply_clahe(
                original,
                clip_limit=params["clip_limit"],
                tile_size=params["tile_size"],
            )

        elif algorithm == "Gaussian Blur":
            processed = apply_gaussian_blur(
                original,
                kernel_size=params["kernel_size"],
                sigma=params["sigma"],
            )

        elif algorithm == "Canny Edge":
            if params["low"] >= params["high"]:
                st.error(
                    "High Threshold는 Low Threshold보다 커야 합니다."
                )
                st.stop()

            processed = apply_canny(
                original,
                low_threshold=params["low"],
                high_threshold=params["high"],
            )
        else:
            processed = original

        
        
        with viewer_col:
            # [han 수정 2026-12-10] on_change="rerun": 지금 열린 탭을 알아야 아래 메모 칸의 빠른 문구를 탭별로 바꾼다
            tab_view, tab_lv, tab_ai, tab_batch = st.tabs(
                ["영상", "좌심실 기능", "AI 분할", "성능 검증"], key="viewer_tabs", on_change="rerun"
            )
            open_tab = next((name for name, tab in zip(case_steps.TAB_KEYS, (tab_view, tab_lv, tab_ai, tab_batch))
                             if tab.open), "img")

        with tab_lv:
            # 지금 단면의 ED·ES 위상 영상 (좌심실 기능 탭 오른쪽)
            ed_es_images = None
            if "error" not in lv_result:
                try:
                    ed_es_images = tuple(
                        load_dicom(slice_frames[min(int(lv_result[k]), phase_count) - 1].path)[0]
                        for k in ("ed_phase", "es_phase"))
                except Exception:
                    ed_es_images = None
            step2_image.render_lv_tab(lv_result, view, ed_es_images, selected_case.name, CONTOUR_DIR)  # [han 수정 2026-12-10]

        with tab_view:
            # [han 수정 2026-12-10] 영상 탭 전체(영상, 재생, 오른쪽 옵션, ROI, LLM 참고 코멘트)는 step2_image가 시안대로 그린다
            step2_image.render_image_tab(
                case_id=selected_case.name, view=view, original=original, processed=processed, markers=markers,
                contour_dir=CONTOUR_DIR, user=user, role=role, slice_count=slice_count, dicom_path=selected_file,
            )

            # [han 수정 2026-12-10] AI 분할, 성능 검증 탭은 시안대로 새 모듈(src/ui/step2_ai.py)이 그린다.
            # 계산(AI 추론, Dice, 케이스 전체 검증)은 기존 함수를 그대로 부른다.
            with tab_ai:
                if open_tab == "ai":
                    step2_ai.render_ai_tab(
                        case_id=selected_case.name, selected_file=selected_file, original=original,
                        contour_dir=CONTOUR_DIR, slice_no=selected_slice, slice_count=slice_count,
                        slices=list(series), slice_key=f"slice_{selected_case.name}", phase=selected_phase, phase_count=phase_count,
                        markers=markers, contour_phases=[f.phase for f in slice_frames if load_contours(CONTOUR_DIR, selected_case.name, f.path.stem)], get_model=get_ai_model,
                        user=user, role=role,
                    )

            with tab_batch:
                if open_tab == "val":
                    step2_ai.render_val_tab(
                        case_id=selected_case.name, dicom_files=dicom_files, contour_dir=CONTOUR_DIR, series=series,
                        slice_no=selected_slice, slice_count=slice_count, slices=list(series), slice_key=f"slice_{selected_case.name}",
                        phase=selected_phase, phase_count=phase_count, markers=markers,
                        contour_phases=[f.phase for f in slice_frames if load_contours(CONTOUR_DIR, selected_case.name, f.path.stem)], positions=positions, get_model=get_ai_model,
                        user=user, role=role,
                    )

            # [han 수정 2026-12-10] DICOM 정보는 영상 탭의 'DICOM 정보 ▾' 글자 버튼으로 옮겼다



    except Exception as error:
        st.error(f"MRI 처리 오류: {error}")

    # 2단계 아래: 보면서 바로 쓰는 메모 (그때의 프레임·처리 설정이 함께 저장된다)
    case_steps.render_memo_strip(selected_case.name, store=store, user=user, role=role,
                                 positions=positions, names=display_names, tab=open_tab)
    case_steps.render_pager(2, role, case_id=selected_case.name)

page_notice()
