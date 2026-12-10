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

# ==========================================
# MRI 확대 / 축소 / 이동 뷰어
# ==========================================


def render_zoomable_image(image, key, contours=None):
    height, width = image.shape
    level, window_width = viewer_tools.current_window()  # 밝기·대비: 표시 범위만 바꾼다

    fig = go.Figure(
        data=go.Heatmap(
            z=image,
            colorscale=[
                [0.0, "#000000"],
                [1.0, "#FFFFFF"],
            ],
            zmin=level - window_width / 2,
            zmax=level + window_width / 2,
            showscale=False,
            hoverinfo="skip",
            zsmooth=False,
        )
    )

    # ======================================
    # 좌심실 윤곽선 표시
    # ======================================

    if contours:
        colors = {
            "inner": "#00FF00",
            "outer": "#FFA500",
        }

        for name, points in contours.items():

            # 마지막 점과 첫 점을 연결
            closed_points = np.vstack(
                [points, points[0]]
            )

            fig.add_trace(
                go.Scatter(
                    x=closed_points[:, 0],
                    y=closed_points[:, 1],
                    mode="lines",
                    line=dict(
                        color=colors[name],
                        width=2,
                    ),
                    name=name,
                    showlegend=False,
                    hoverinfo="skip",
                )
            )

    # ======================================
    # 기존 확대 / 이동 기능
    # ======================================

    fig.update_layout(
        height=460,
        dragmode="pan",
        paper_bgcolor="#000000",
        plot_bgcolor="#000000",
        margin=dict(l=0, r=0, t=0, b=0),
        uirevision=key,
    )

    fig.update_xaxes(
        range=[-0.5, width - 0.5],
        visible=False,
        showgrid=False,
        zeroline=False,
    )

    fig.update_yaxes(
        range=[height - 0.5, -0.5],
        visible=False,
        showgrid=False,
        zeroline=False,
        scaleanchor="x",
        scaleratio=1,
    )

    st.plotly_chart(
        fig,
        use_container_width=True,
        theme=None,
        key=key,
        config={
            "scrollZoom": True,
            "displayModeBar": True,
            "displaylogo": False,
        },
    )


# ==========================================
# 원본 / 처리 결과 ROI 통계 비교 UI
# ==========================================

def show_roi_comparison(before, after, algorithm, title):

    st.subheader(title)

    st.caption(
        "동일한 픽셀 영역에서 원본과 처리 결과를 "
        "비교합니다. (0~255 밝기값 기준)"
    )

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "ROI Area",
        f"{before['area']:,} px²"
    )

    col2.metric(
        "Mean 변화",
        f"{after['mean']:.2f}",
        delta=f"{after['mean'] - before['mean']:+.2f}",
        delta_color="off",
        help=f"원본 Mean: {before['mean']:.2f}",
    )

    col3.metric(
        "Std 변화",
        f"{after['std']:.2f}",
        delta=f"{after['std'] - before['std']:+.2f}",
        delta_color="off",
        help=f"원본 Std: {before['std']:.2f}",
    )

    st.caption(
        f"원본 Mean / Std: "
        f"{before['mean']:.2f} / {before['std']:.2f} | "
        f"처리 후 Mean / Std: "
        f"{after['mean']:.2f} / {after['std']:.2f}"
    )

    # Canny Edge에서는 에지 픽셀 밀도도 계산
    if algorithm == "Canny Edge":

        st.metric(
            "Edge Density",
            f"{after['edge_density']:.2f}%"
        )

    # 원본과 처리 결과 히스토그램 겹쳐 그리기
    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=np.arange(256),
            y=before["histogram"],
            mode="lines",
            name="Original",
            line=dict(color="#94A3B8", width=2),
        )
    )

    fig.add_trace(
        go.Scatter(
            x=np.arange(256),
            y=after["histogram"],
            mode="lines",
            name=algorithm,
            line=dict(color="#60A5FA", width=2),
        )
    )

    fig.update_layout(
        title="ROI Intensity Distribution",
        xaxis_title="Gray Level (0-255)",
        yaxis_title="Pixel Count",
        height=300,
        margin=dict(l=20, r=20, t=45, b=20),
        legend=dict(orientation="h"),
    )

    st.plotly_chart(
        fig,
        use_container_width=True,
        key=f"hist_compare_{title}_{algorithm}",
    )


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
    render_user_management(user)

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
    # [han 수정 2026-12-10] 시안 .stage2처럼: 왼쪽은 남는 폭, 오른쪽은 320px, 칸 사이 40px (폭과 간격은 case_steps._CSS)
    with st.container(key="stage2", horizontal=True):
        viewer_col, tool_col = st.container(key="stage2_view"), st.container(key="stage2_tool")

    with tool_col:
        st.markdown('<div class="work-title">위치</div>', unsafe_allow_html=True)
        slice_key = f"slice_{selected_case.name}"
        if slice_key not in st.session_state and ctx.get("slice") in series:
            st.session_state[slice_key] = ctx["slice"]
        selected_slice = st.selectbox(
            "단면 (심장 위 → 아래)",
            list(series),
            format_func=lambda n: f"단면 {n} / {slice_count}",
            index=(slice_count - 1) // 2,  # 처음에는 심장 가운데 단면 (좌심실이 잘 보임)
            key=slice_key,
        )
        slice_frames = series[selected_slice]
        phase_count = len(slice_frames)

        contour_phases = [
            frame.phase for frame in slice_frames
            if load_contours(CONTOUR_DIR, selected_case.name, frame.path.stem)
        ]

        only_contours = st.checkbox(
            "윤곽선 있는 위상만",
            value=False,
            key="only_contours",
        )

        if only_contours:
            if not contour_phases:
                st.info("이 단면에는 전문가 윤곽선이 있는 위상이 없습니다.")
                st.stop()
            selected_phase = st.selectbox(
                "위상",
                contour_phases,
                format_func=lambda p: f"위상 {p} / {phase_count}",
                key=f"phase_c_{selected_case.name}_{selected_slice}",
            )
        else:
            phase_key = f"phase_{selected_case.name}_{selected_slice}"
            if phase_key not in st.session_state and ctx.get("slice") == selected_slice and ctx.get("phase"):
                st.session_state[phase_key] = min(int(ctx["phase"]), phase_count)
            selected_phase = st.slider(
                "위상 (분석할 한 장)",
                min_value=1,
                max_value=phase_count,
                value=1,
                key=phase_key,
            )

        selected_file = slice_frames[selected_phase - 1].path
        st.caption(f"파일: {selected_file.name}")
        if contour_phases:
            st.caption("전문가 윤곽: 위상 " + ", ".join(map(str, contour_phases)))
        if markers:
            st.caption(", ".join(f"{name} 위상 {phase}" for phase, name in sorted(markers.items())))

        st.markdown('<div class="work-title">영상처리</div>', unsafe_allow_html=True)
        if "view_algorithm" not in st.session_state and ctx.get("algorithm"):
            st.session_state["view_algorithm"] = ctx["algorithm"]
        algorithm = st.selectbox(
            "영상처리 선택",
            [
                "Original",
                "CLAHE",
                "Gaussian Blur",
                "Canny Edge",
            ],
            key="view_algorithm",
        )

        params = {}

        if algorithm == "CLAHE":
            params["clip_limit"] = st.slider(
                "Clip Limit", 1.0, 10.0, 2.0, 0.5
            )
            params["tile_size"] = st.slider(
                "Tile Grid Size", 2, 16, 8
            )

        elif algorithm == "Gaussian Blur":
            params["kernel_size"] = st.slider(
                "Kernel Size", 3, 15, 5, 2
            )
            params["sigma"] = st.slider(
                "Sigma", 0.0, 5.0, 1.0, 0.5
            )

        elif algorithm == "Canny Edge":
            params["low"] = st.slider(
                "Low Threshold", 0, 250, 50
            )
            params["high"] = st.slider(
                "High Threshold", 1, 300, 150
            )

        st.markdown('<div class="work-title">표시</div>', unsafe_allow_html=True)
        compare = st.checkbox(
            "원본 / 결과 비교",
            value=True,
        )

        roi_enabled = st.checkbox(
            "ROI 분석 모드",
            value=True,
        )

        show_contours = st.checkbox(
            "좌심실 윤곽선 표시",
            value=True,
        )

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
            viewer_tools.render_lv_function(lv_result, selected_slice, ed_es_images)

        with tab_view:
            # 재생: 같은 단면의 위상 20장을 반복 재생 (cine)
            # 분석: 고른 위상 한 장에 영상처리·ROI·윤곽 면적 분석
            mode_col, window_col, save_col = st.columns(
                [3, 1.4, 1.2], vertical_alignment="center"
            )
            view_mode = mode_col.radio(
                "보기",
                ["재생", "분석"],
                horizontal=True,
                key="view_mode",
                label_visibility="collapsed",
            )
            view_window = viewer_tools.render_window_control(window_col, original)
            viewer_tools.render_snapshot_button(
                save_col, original, contours,  # 윤곽선 표시를 켰을 때만 채워져 있다
                case_id=selected_case.name, slice_no=selected_slice,
                phase=selected_phase, window=view_window,
            )

            if view_mode == "재생":
                render_cine_player(
                    slice_frames,
                    case_id=selected_case.name,
                    contour_root=CONTOUR_DIR,
                    overlay=show_contours,
                    size=480,
                    start_phase=selected_phase,
                    title=f"{selected_case.name}, 단면 {selected_slice}/{slice_count}",
                    state_key=cine_state_key(selected_case.name, selected_slice),
                    markers=markers,
                    window=view_window,
                )
                st.caption(
                    "재생은 이 단면의 위상 전체를 반복합니다. "
                    "영상처리·ROI는 '분석'에서 고른 위상 한 장에 적용됩니다."
                )

            if view_mode == "분석":
                # ==================================
                # ROI 분석 모드
                # ==================================

                if roi_enabled:

                    # 원본 MRI와 처리 결과를 나란히 배치
                    original_col, processed_col = st.columns(
                        [1, 1],
                        gap="medium",
                    )

                    roi_result = None

                    # ==================================
                    # 왼쪽: 원본 MRI + ROI 선택
                    # ==================================

                    with original_col:

                        st.caption("Original MRI + ROI")

                        img_height, img_width = original.shape

                        display_width = 400
                        display_height = round(
                            img_height * display_width / img_width
                        )

                        # 원본 MRI 위에 좌심실 윤곽선 추가
                        roi_display_source = (
                            draw_contours(original, contours)
                            if contours
                            else original
                        )

                        display_image = Image.fromarray(
                            roi_display_source
                        ).resize(
                            (display_width, display_height),
                            resample=Image.Resampling.NEAREST,
                        )

                        rect = st_cropper(
                            display_image,
                            realtime_update=True,
                            box_color="#00FF00",
                            aspect_ratio=None,
                            return_type="box",
                            should_resize_image=False,
                            key=(
                                f"roi_{selected_case.name}_"
                                f"{selected_file.name}"
                            ),
                        )

                        # 표시 좌표 -> 실제 MRI 픽셀 좌표
                        scale_x = img_width / display_width
                        scale_y = img_height / display_height

                        x1 = round(rect["left"] * scale_x)
                        y1 = round(rect["top"] * scale_y)

                        x2 = round(
                            (rect["left"] + rect["width"]) * scale_x
                        )

                        y2 = round(
                            (rect["top"] + rect["height"]) * scale_y
                        )

                        try:
                            roi_result = analyze_roi(
                                original,
                                x=x1,
                                y=y1,
                                width=x2 - x1,
                                height=y2 - y1,
                            )

                        except ValueError as error:
                            st.warning(str(error))

                    # ==================================
                    # 오른쪽: 영상처리 결과
                    # ==================================

                    with processed_col:

                        if algorithm != "Original":

                            st.caption(f"Processed MRI - {algorithm}")

                             # 확대 / 축소 / 이동 가능한 MRI 뷰어
                            render_zoomable_image(
                                processed,
                                key=(
                                    f"roi_processed_{selected_case.name}_"
                                    f"{selected_file.stem}_{algorithm}"
                                ),
                                contours=contours,
                            )

                        else:

                            st.caption("Processed MRI")

                            st.info(
                                "오른쪽 Analysis Tools에서 "
                                "CLAHE, Gaussian Blur 또는 "
                                "Canny Edge를 선택하세요."
                            )

                    # ==================================
                    # 아래: ROI 통계
                    # ==================================

                    if roi_result is not None:

                        st.divider()
                        st.subheader("ROI Statistics")
                        st.caption("원본 MRI의 8비트 밝기값 기준")

                        col1, col2, col3 = st.columns(3)

                        col1.metric(
                            "Mean",
                            f"{roi_result['mean']:.2f}",
                        )

                        col2.metric(
                            "Std",
                            f"{roi_result['std']:.2f}",
                        )

                        col3.metric(
                            "Area",
                            f"{roi_result['area']} px²",
                        )

                        col4, col5 = st.columns(2)

                        col4.metric(
                            "Min",
                            roi_result["min"],
                        )

                        col5.metric(
                            "Max",
                            roi_result["max"],
                        )

                        st.caption(
                            f"ROI 좌표: "
                            f"x={roi_result['x']}, "
                            f"y={roi_result['y']}, "
                            f"width={roi_result['width']}, "
                            f"height={roi_result['height']}"
                        )

                        # ==================================
                        # 선택된 ROI + 히스토그램
                        # ==================================

                        roi_col, hist_col = st.columns(
                            [1, 2],
                            gap="medium",
                        )

                        with roi_col:

                            st.subheader("Selected ROI")

                            st.image(
                                roi_result["roi_image"],
                                clamp=True,
                                use_container_width=True,
                            )

                        with hist_col:

                            st.subheader("ROI Histogram")

                            st.bar_chart(
                                roi_result["histogram"],
                                x_label="Gray Level (0-255)",
                                y_label="Pixel Count",
                                height=260,
                            )
                        
                        # ==================================
                        # 수동 ROI의 영상처리 전후 비교
                        # ==================================

                        if algorithm != "Original":

                            processed_roi = analyze_roi(
                                processed,
                                x=roi_result["x"],
                                y=roi_result["y"],
                                width=roi_result["width"],
                                height=roi_result["height"],
                            )

                            # Canny Edge Density 계산
                            processed_roi["edge_density"] = (
                                np.count_nonzero(
                                    processed_roi["roi_image"]
                                )
                                / processed_roi["area"]
                                * 100
                            )

                            show_roi_comparison(
                                roi_result,
                                processed_roi,
                                algorithm,
                                "Manual ROI - Before / After",
                            )
                            # LLM 참고 코멘트: 처리 전후 ROI 수치만 보낸다 (영상은 보내지 않음)
                            render_image_comment(
                                case_id=selected_case.name, frame=selected_file.stem,
                                payload=image_payload(
                                    frame_info={"slice": int(selected_slice), "slice_count": slice_count,
                                                "phase": int(selected_phase), "phase_count": phase_count,
                                                "phase_label": (markers or {}).get(selected_phase)},
                                    algorithm=algorithm, params=params, roi_box=None,
                                    before=roi_result, after=processed_roi,
                                    window=dict(zip(("level", "width"), viewer_tools.current_window())),
                                ),
                                rows=None, user=user, role=role,
                            )
                        else:
                            render_image_comment(case_id=selected_case.name, frame=selected_file.stem,
                                                 payload=None, rows=None, user=user, role=role)
                    

                # ==================================
                # 일반 MRI 뷰어 모드
                # ==================================

            
                # ==================================
                # 일반 MRI 뷰어 모드
                # ==================================

                else:

                    st.caption(
                        "마우스 휠: 확대/축소 | "
                        "드래그: 이동 | "
                        "상단 도구: 초기화"
                    )

                    if compare and algorithm != "Original":

                        left, right = st.columns(2)

                        with left:
                            st.caption("Original MRI")

                            render_zoomable_image(
                                original,
                                key=(
                                    f"original_{selected_case.name}_"
                                    f"{selected_file.stem}"
                                ),
                                contours=contours,
                            )

                        with right:
                            st.caption(f"Processed MRI - {algorithm}")

                            render_zoomable_image(
                                processed,
                                key=(
                                    f"processed_{selected_case.name}_"
                                    f"{selected_file.stem}_{algorithm}"
                                ),
                                contours=contours,
                            )

                    else:

                        st.caption(algorithm)

                        render_zoomable_image(
                            processed,
                            key=(
                                f"viewer_{selected_case.name}_"
                                f"{selected_file.stem}_{algorithm}"
                            ),
                            contours=contours,
                        )


                # ==================================
                # 좌심실 윤곽선 면적 분석
                # ==================================

                if show_contours:

                    st.divider()
                    st.subheader("LV Contour Analysis")

                    if contours:

                        areas = calculate_contour_areas(
                            original.shape,
                            contours,
                        )

                        col1, col2, col3 = st.columns(3)

                        col1.metric(
                            "Endocardium",
                            f"{areas['inner']:,} px²"
                            if "inner" in areas else "없음",
                        )

                        col2.metric(
                            "Epicardium",
                            f"{areas['outer']:,} px²"
                            if "outer" in areas else "없음",
                        )

                        col3.metric(
                            "Myocardium",
                            f"{areas['myocardium']:,} px²"
                            if "myocardium" in areas else "계산 불가",
                        )

                        st.caption(
                            "초록색: 좌심실 내벽 | "
                            "주황색: 좌심실 외벽"
                        )

                    else:

                        st.info(
                            "현재 MRI 영상에는 윤곽선 데이터가 없습니다."
                        )
            
                # ==================================
                # 좌심실 윤곽선 기반 전후 ROI 비교
                # ==================================

                if show_contours and contours:

                    st.divider()
                    st.subheader("LV ROI Quantitative Comparison")

                    # 데이터가 있는 영역만 선택 가능
                    region_options = {}

                    if "inner" in contours and "outer" in contours:
                        region_options["심근 (Myocardium)"] = "myocardium"

                    if "inner" in contours:
                        region_options["좌심실 내강 (LV Cavity)"] = "inner"

                    if "outer" in contours:
                        region_options["외벽 내부 (Epicardium)"] = "outer"

                    region_label = st.selectbox(
                        "분석할 좌심실 영역",
                        list(region_options.keys()),
                    )

                    region = region_options[region_label]

                    # 원본 윤곽선 ROI 분석
                    original_stats = analyze_contour_roi(
                        original,
                        contours,
                        region,
                    )

                    if algorithm == "Original":

                        st.metric(
                            "선택 영역 면적",
                            f"{original_stats['area']:,} px²"
                        )

                        st.info(
                            "영상처리 알고리즘을 선택하면 "
                            "처리 전후 ROI 비교 결과가 표시됩니다."
                        )

                    else:

                        # 동일한 영역에서 영상처리 후 분석
                        processed_stats = analyze_contour_roi(
                            processed,
                            contours,
                            region,
                        )

                        show_roi_comparison(
                            original_stats,
                            processed_stats,
                            algorithm,
                            f"{region_label} - Before / After",
                        )
                    
                # ==================================
                # AI Cardiac Segmentation
                # ==================================

                st.divider()

            with tab_ai:

                st.caption(
                    "사전학습 AI 모델을 이용한 심장 MRI 자동 분할"
                )

                if st.button("AI 분석 실행"):

                    with st.spinner("AI 분석 중..."):

                        ai_mask = predict_dicom(
                            selected_file,
                            get_ai_model(),
                        )

                        st.session_state["ai_result"] = {
                            "file": str(selected_file),
                            "mask": ai_mask,
                        }

                result = st.session_state.get("ai_result")

                if (
                    result is not None
                    and result["file"] == str(selected_file)
                ):

                    ai_mask = result["mask"]

                    col1, col2 = st.columns(2)

                    with col1:
                        st.markdown("**Original MRI**")
                        st.image(
                            original,
                            use_container_width=True,
                        )

                    with col2:
                        st.markdown("**AI Prediction**")
                        st.image(
                            overlay_ai(original, ai_mask),
                            use_container_width=True,
                        )

                    st.subheader("AI Segmentation Statistics")

                    labels, counts = np.unique(
                        ai_mask,
                        return_counts=True,
                    )

                    for label, count in zip(labels, counts):

                        if label == 0:
                            continue

                        st.metric(
                            class_display_name(int(label)),
                            f"{int(count):,} px²",
                        )

                    st.caption(
                        "클래스 대응(잠정): Class 1=좌심실 내강, "
                        "Class 2=좌심실 심근, Class 3=우심실 내강. "
                        "모델 원본의 클래스 인덱스와 최종 교차검증이 필요합니다."
                    )

                    # ==============================================
                    # AI prediction vs Sunnybrook expert contours
                    # This runs even if the viewer contour toggle is off.
                    # ==============================================
                    st.divider()
                    st.subheader("AI vs Expert Contour Evaluation")
                    st.caption(
                        "동일한 DICOM 프레임의 전문가 윤곽선을 픽셀 마스크로 변환하여 "
                        "AI 예측과 비교합니다."
                    )

                    expert_contours = contours if contours else load_contours(
                        CONTOUR_DIR,
                        selected_case.name,
                        selected_file.stem,
                    )
                    expert_masks = expert_region_masks(
                        original.shape, expert_contours
                    )

                    if not expert_masks:
                        st.info(
                            "이 프레임에는 비교 가능한 전문가 윤곽선이 없습니다. "
                            "왼쪽의 '윤곽선 있는 영상만 보기'를 체크하고 "
                            "내벽(i-contour)이 있는 영상을 선택해 주세요. "
                            "심근 평가에는 내벽과 외벽이 모두 필요합니다."
                        )
                    else:
                        region_name = st.selectbox(
                            "비교할 전문가 영역",
                            list(expert_masks.keys()),
                            key="ai_expert_region",
                        )
                        class_id = class_for_expert_region(region_name)
                        st.caption(f"AI 비교 클래스 (자동 고정): {class_option(class_id)}")
                        reference = expert_masks[region_name]
                        predicted = (ai_mask == class_id)
                        metrics = compare_masks(predicted, reference)

                        left, right = st.columns(2)
                        with left:
                            st.markdown("**Expert Contour (Ground Truth)**")
                            st.image(
                                draw_contours(original, expert_contours),
                                use_container_width=True,
                            )
                        with right:
                            st.markdown("**Pixel-level Agreement**")
                            st.image(
                                difference_overlay(
                                    original, predicted, reference
                                ),
                                use_container_width=True,
                            )

                        st.caption(
                            "🟢 일치(TP), 🟠 AI만 예측(FP), "
                            "🔵 전문가만 표시(FN)"
                        )

                        metric_cols = st.columns(3)
                        metric_cols[0].metric(
                            "Dice Score", f"{metrics['dice']:.4f}"
                        )
                        metric_cols[1].metric(
                            "IoU", f"{metrics['iou']:.4f}"
                        )
                        metric_cols[2].metric(
                            "면적 오차율", f"{metrics['area_error_percent']:.2f}%"
                        )

                        st.table([
                            {
                                "비교 영역": region_name,
                                "AI 클래스": class_option(class_id),
                                "AI 면적": f"{metrics['ai_area']:,} px²",
                                "전문가 면적": f"{metrics['expert_area']:,} px²",
                                "면적 차이 (AI-전문가)": (
                                    f"{metrics['area_difference']:+,} px²"
                                ),
                            }
                        ])

                        # Compare every raw class ID against the same expert
                        # mask. High Dice is evidence, not anatomical proof.
                        with st.expander("전체 클래스별 Dice 비교"):
                            rows = []
                            for candidate in (1, 2, 3):
                                score = compare_masks(
                                    ai_mask == candidate, reference
                                )
                                rows.append({
                                    "AI Class": class_option(candidate),
                                    "Dice": round(score["dice"], 4),
                                    "IoU": round(score["iou"], 4),
                                    "AI 면적(px²)": score["ai_area"],
                                    "전문가 면적(px²)": score["expert_area"],
                                })
                            st.dataframe(
                                rows,
                                use_container_width=True,
                                hide_index=True,
                            )

                        st.caption(
                            "이 평가는 선택한 한 장의 2D MRI에서 계산한 값입니다. "
                            "심장 부피나 진단 정확도를 의미하지 않으며, "
                            "학습 데이터와 Sunnybrook 데이터의 차이로 "
                            "성능이 달라질 수 있습니다."
                        )





                    if role == GUEST:
                        st.caption("LLM 참고 코멘트는 담당자만 볼 수 있습니다.")
                    else:
                        render_ai_comment(
                            case_id=selected_case.name,
                            frame=selected_file.stem,
                            dicom_file=selected_file,
                            image=original,
                            ai_labels=ai_mask,
                            contours=expert_contours,
                            user=user,
                            role=role,
                            # LLM에는 영상 대신 이 프레임의 위치와 케이스 검증 요약 수치만 보낸다
                            frame_info={
                                "slice": int(selected_slice),
                                "slice_count": slice_count,
                                "phase": int(selected_phase),
                                "phase_count": phase_count,
                                "phase_label": (markers or {}).get(selected_phase),
                            },
                            batch_results=(
                                st.session_state.get("ai_batch_results")
                                if (st.session_state.get("ai_batch_results") or {}).get("case")
                                == selected_case.name
                                else None
                            ),
                        )

                with tab_batch:
                    # ==============================================
                    # CASE-LEVEL AI PERFORMANCE VALIDATION (2D)
                    # ==============================================
                    st.caption(
                        "현재 케이스에서 전문가 윤곽선이 있는 프레임을 한 번에 평가합니다. "
                        "정답 윤곽선은 모델 입력에 사용되지 않고, 추론 후 점수 계산에만 사용됩니다."
                    )

                    batch_region = st.selectbox(
                        "일괄 검증할 전문가 영역",
                        [LV_CAVITY, LV_MYO],
                        key="ai_batch_region",
                    )
                    batch_class = class_for_expert_region(batch_region)
                    st.caption(f"AI 비교 클래스 (자동 고정): {class_option(batch_class)}")
                    eligible_batch_files = eligible_case_frames(
                        dicom_files, CONTOUR_DIR, selected_case.name, batch_region
                    )
                    st.caption(
                        f"검증 대상: {len(eligible_batch_files)}장 / 전체 {len(dicom_files)}장 "
                        f"· 선택한 클래스: {class_option(batch_class)}"
                    )
                    if st.button(
                        "선택 케이스 일괄 검증 실행",
                        disabled=not eligible_batch_files,
                        key="ai_batch_execute",
                    ):
                        progress = st.progress(0, text="AI 검증 준비 중")
                        with st.spinner("전문가가 표시한 프레임들을 AI로 추론하고 비교하는 중..."):
                            session = get_ai_model()
                            batch_results = run_case_evaluation(
                                dicom_files=dicom_files,
                                contour_root=CONTOUR_DIR,
                                case_name=selected_case.name,
                                region=batch_region,
                                ai_class=int(batch_class),
                                predict=lambda frame: predict_dicom(frame, session),
                                load_expert=load_contours,
                                on_progress=lambda n, total: progress.progress(
                                    n / total, text=f"AI 검증: {n}/{total}장"
                                ),
                            )
                        progress.empty()
                        st.session_state["ai_batch_results"] = batch_results

                    batch_results = st.session_state.get("ai_batch_results")
                    if (
                        batch_results is not None
                        and batch_results["case"] == selected_case.name
                        and batch_results["region"] == batch_region
                        and batch_results["ai_class"] == int(batch_class)
                    ):
                        batch_rows = batch_results["rows"]
                        batch_errors = batch_results["errors"]
                        if batch_rows:
                            # Each frame has equal weight (mean 2D Dice across evaluated frames).
                            mean_dice = float(np.mean([row["Dice"] for row in batch_rows]))
                            mean_iou = float(np.mean([row["IoU"] for row in batch_rows]))
                            metric_a, metric_b, metric_c = st.columns(3)
                            metric_a.metric("평균 Dice (프레임 기준)", f"{mean_dice:.4f}")
                            metric_b.metric("평균 IoU", f"{mean_iou:.4f}")
                            metric_c.metric("평가 성공", f"{len(batch_rows)}/{batch_results['eligible_count']}장")

                            st.markdown("**프레임별 평가 결과 (Dice 낮은 순)**")
                            sorted_rows = sorted(batch_rows, key=lambda row: row["Dice"])
                            st.dataframe(sorted_rows, use_container_width=True, hide_index=True)

                            # Export ONLY numeric evaluation rows, not patient image data.
                            import csv
                            from io import StringIO
                            csv_buffer = StringIO()
                            writer = csv.DictWriter(csv_buffer, fieldnames=list(sorted_rows[0].keys()))
                            writer.writeheader()
                            writer.writerows(sorted_rows)
                            st.download_button(
                                "평가 수치 CSV 저장",
                                data=csv_buffer.getvalue().encode("utf-8-sig"),
                                file_name=f"{selected_case.name}_class{batch_class}_dice.csv",
                                mime="text/csv",
                                key="ai_batch_download",
                            )

                            worst, best = sorted_rows[0], sorted_rows[-1]
                            st.markdown("**상대적으로 성능이 낮은 영상과 높은 영상**")
                            st.caption(
                                "아래 최고·최저 사례는 선택한 케이스 내 상대 비교일 뿐, "
                                "임상적 성공·실패 판정 기준은 아닙니다."
                            )
                            preview_tabs = st.tabs(["Dice 낮은 영상", "Dice 높은 영상"])
                            for tab, row in zip(preview_tabs, [worst, best]):
                                with tab:
                                    preview_path = selected_case / "DICOM" / row["파일"]
                                    original_preview, _ = load_dicom(preview_path)
                                    preview_contours = load_contours(
                                        CONTOUR_DIR, selected_case.name, preview_path.stem
                                    )
                                    preview_expert = expert_region_masks(
                                        original_preview.shape, preview_contours
                                    )[batch_region]
                                    preview_pred = (
                                        batch_results["predictions"][str(preview_path)] == batch_class
                                    )
                                    st.caption(f"{row['파일']} · Dice {row['Dice']:.4f}")
                                    pcol1, pcol2 = st.columns(2)
                                    with pcol1:
                                        st.markdown("전문가 윤곽선")
                                        st.image(
                                            draw_contours(original_preview, preview_contours),
                                            use_container_width=True,
                                        )
                                    with pcol2:
                                        st.markdown("AI/전문가 일치 비교")
                                        st.image(
                                            difference_overlay(
                                                original_preview, preview_pred, preview_expert
                                            ),
                                            use_container_width=True,
                                        )
                        else:
                            st.warning("이번 일괄 평가에서 성공한 프레임이 없습니다. 아래 오류를 확인하세요.")

                        if batch_errors:
                            st.warning(f"검증하지 못한 프레임 {len(batch_errors)}장")
                            st.dataframe(batch_errors, use_container_width=True, hide_index=True)

                        st.caption(
                            "Class 1=LV 내강, 2=심근, 3=RV 내강은 해부학적 모양을 근거로 한 "
                            "잠정 대응입니다. 최종 인덱스 검증 전까지 임상적 해석에 사용하지 마세요. "
                            "Dice 평균은 검증 가능한 2D 프레임들의 평균이며, 3D 부피·진단 성능을 뜻하지 않습니다."
                        )
                        # LLM 참고 코멘트: 프레임별 Dice 분포 수치만 보낸다
                        render_validation_comment(
                            case_id=selected_case.name,
                            payload=validation_payload(batch_results, case_positions(series, markers), slice_count),
                            rows=None, user=user, role=role,
                        )
                    else:
                        render_validation_comment(case_id=selected_case.name, payload=None, rows=None,
                                                  user=user, role=role)


            # ==================================
            # DICOM Metadata
            # ==================================

            viewer_tools.render_dicom_details(selected_file)



    except Exception as error:
        st.error(f"MRI 처리 오류: {error}")

    # 2단계 아래: 보면서 바로 쓰는 메모 (그때의 프레임·처리 설정이 함께 저장된다)
    case_steps.render_memo_strip(selected_case.name, store=store, user=user, role=role,
                                 positions=positions, names=display_names, tab=open_tab)
    case_steps.render_pager(2, role, case_id=selected_case.name)

page_notice()
