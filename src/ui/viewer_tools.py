"""MRI 뷰어에서 모든 역할이 같이 쓰는 도구 화면.

- 케이스 머리글 (상태 배지·환자 그룹·영상 크기·담당)
- 밝기·대비(창 조절): 화면 표시에만 쓰고 분석 수치는 원본으로 계산한다
- 현재 화면 PNG 저장
- 좌심실 기능(EDV·ESV·EF) 추정 탭
- DICOM 정보 (환자 식별 정보 제외)
- 처리 이력, 보완 요청 사유, 보완 영상 추가 (등록 담당자)
"""

from __future__ import annotations

import html

import streamlit as st

from src.backend import access, case_info, case_timeline, storage, users
from src.backend.review_store import ReviewStoreError
from src.backend.users import PermissionDenied
from src.imaging import dicom_info, lv_function, viewing
from src.review.review_status import REVISION
from src.ui import help_content
from src.ui.cine_view import load_case_series, load_slice_pngs
from src.ui import ui_kit

LEVEL_KEY = "view_level"
WIDTH_KEY = "view_width"
UPLOAD_MSG_KEY = "topup_msg"

_HEADER_CSS = """
<style>
.case-head { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 14px; margin: 2px 0 10px; }
.case-head .case-id { font-size: 22px; font-weight: 700; }
.case-head .meta { opacity: 0.65; font-size: 13px; }
.case-head .meta b { opacity: 1; font-weight: 600; }
</style>
"""


# ── 케이스 머리글 ─────────────────────────────────────
def render_case_header(where, case_id: str, state: dict | None, *, slice_count: int,
                       phase_count: int, role: str, names: dict[str, str]) -> None:
    rows = dict(case_info.case_header(
        state, slice_count=slice_count, phase_count=phase_count,
        role=role, names=names, case_id=case_id,
    ))
    status = (state or {}).get("status") or "received"
    meta = [help_content.case_group(case_id), rows.get("검사 구분"), rows.get("영상"),
            f"담당 {rows.get('담당')}"]
    if rows.get("최근 변경"):
        meta.append(f"최근 변경 {rows['최근 변경']}")
    where.markdown(
        _HEADER_CSS
        + '<div class="case-head">'
        + f'<span class="case-id">{html.escape(case_id)}</span>'
        + ui_kit.status_html(status)
        + "".join(f'<span class="meta">{html.escape(m)}</span>' for m in meta if m)
        + "</div>",
        unsafe_allow_html=True,
    )


# ── 밝기·대비 ─────────────────────────────────────────
def current_window() -> tuple[float, float]:
    return (float(st.session_state.get(LEVEL_KEY, viewing.DEFAULT_LEVEL)),
            float(st.session_state.get(WIDTH_KEY, viewing.DEFAULT_WIDTH)))


def is_default_window(window: tuple[float, float]) -> bool:
    return window == (viewing.DEFAULT_LEVEL, viewing.DEFAULT_WIDTH)


def _set_window(level: float, width: float) -> None:
    st.session_state[LEVEL_KEY] = float(round(level * 2) / 2)
    st.session_state[WIDTH_KEY] = float(max(1.0, round(width)))


def render_window_control(where, image) -> tuple[float, float]:
    """밝기·대비 조절 메뉴. 고른 (중심, 폭)을 돌려준다."""
    st.session_state.setdefault(LEVEL_KEY, viewing.DEFAULT_LEVEL)
    st.session_state.setdefault(WIDTH_KEY, viewing.DEFAULT_WIDTH)
    label = "밝기·대비" if is_default_window(current_window()) else "밝기·대비 ●"
    with where.popover(label, icon=":material/contrast:"):
        st.slider("밝기 중심", 0.0, 255.0, step=0.5, key=LEVEL_KEY,
                  help="낮추면 영상이 밝아지고, 높이면 어두워집니다.")
        st.slider("대비 폭", 1.0, 255.0, step=1.0, key=WIDTH_KEY,
                  help="좁힐수록 대비가 강해집니다.")
        auto, reset = st.columns(2)
        auto.button("자동", key="view_window_auto", width="stretch",
                    on_click=lambda: _set_window(*viewing.auto_window(image)))
        reset.button("원래대로", key="view_window_reset", width="stretch",
                     on_click=lambda: _set_window(viewing.DEFAULT_LEVEL, viewing.DEFAULT_WIDTH))
        st.caption("화면 표시만 바뀝니다. ROI·면적 같은 분석 수치는 원본으로 계산합니다.")
    return current_window()


# ── PNG 저장 ──────────────────────────────────────────
def render_snapshot_button(where, image, contours, *, case_id: str, slice_no: int,
                           phase: int, window: tuple[float, float]) -> None:
    shown = viewing.apply_window(image, *window)
    where.download_button(
        "PNG 저장",
        data=viewing.to_png_bytes(shown, contours or None),
        file_name=viewing.snapshot_filename(case_id, slice_no, phase,
                                            "contour" if contours else ""),
        mime="image/png",
        icon=":material/download:",
        key="view_snapshot",
        help="지금 위상 한 장을 밝기·대비와 윤곽선 표시 그대로 저장합니다.",
    )


# ── 좌심실 기능 ───────────────────────────────────────
@st.cache_data(show_spinner="좌심실 부피를 계산하는 중...", max_entries=32)
def case_lv(dicom_root: str, case_id: str, contour_root: str) -> dict:
    return lv_function.case_lv_function(load_case_series(dicom_root, case_id),
                                        contour_root, case_id)


def phase_markers(lv: dict) -> dict[int, str]:
    if "error" in lv:
        return {}
    return {lv["ed_phase"]: "ED", lv["es_phase"]: "ES"}


def render_lv_function(lv: dict, selected_slice: int, ed_es_images=None) -> None:
    """좌심실 기능 탭 (시안 ia-redesign.html): 큰 EF와 용적, 단면별 면적 그래프, ED·ES 영상과 식.

    정상 범위나 높다·낮다는 쓰지 않는다 (안내문 7쪽: 진단처럼 표현하지 않는다).
    ed_es_images: (ED 영상, ES 영상) 지금 단면의 두 위상. 없으면 그리지 않는다.
    """
    if "error" in lv:
        st.info(lv["error"])
        return
    st.markdown(
        '<div style="display:flex;align-items:flex-end;gap:56px;margin:4px 0 22px">'
        f'<div><div style="font-size:44px;font-weight:700;line-height:1.1">{lv["ef_pct"]:.1f}%</div>'
        '<div style="font-size:13px;opacity:.62">박출률 (EF)</div></div>'
        + "".join(
            f'<div><div style="font-size:26px;font-weight:700">{value:.1f}</div>'
            f'<div style="font-size:12px;opacity:.62">{label}</div></div>'
            for value, label in ((lv["edv_ml"], "EDV mL"), (lv["esv_ml"], "ESV mL"), (lv["sv_ml"], "SV mL"))
        )
        + "</div>",
        unsafe_allow_html=True,
    )
    chart_col, side_col = st.columns([1.2, 1], gap="large")
    rows = lv["per_slice"]
    with chart_col:
        st.markdown('<div style="font-size:12px;opacity:.5">단면별 좌심실 면적 (mm²)&nbsp;&nbsp;'
                    '<span style="color:#ff999c">■</span> ED&nbsp; <span style="color:#d0393e">■</span> ES</div>',
                    unsafe_allow_html=True)
        st.bar_chart(
            {
                "단면": [f"{r['slice']:02d}" for r in rows],
                "ED": [r["ed_area_mm2"] or 0 for r in rows],
                "ES": [r["es_area_mm2"] or 0 for r in rows],
            },
            x="단면", y=["ED", "ES"], color=["#ff999c", "#d0393e"], stack=False, height=280,
        )
    with side_col:
        st.markdown('<div style="font-size:12px;opacity:.5">ED, ES 위상</div>', unsafe_allow_html=True)
        if ed_es_images is not None:
            a, b = st.columns(2)
            a.image(ed_es_images[0], caption=f"ED 위상 {lv['ed_phase']}", use_container_width=True)
            b.image(ed_es_images[1], caption=f"ES 위상 {lv['es_phase']}", use_container_width=True)
        st.latex(r"V = \sum_{i=1}^{N} A_i \, \Delta z")
        st.latex(r"\mathrm{EF} = \frac{\mathrm{EDV} - \mathrm{ESV}}{\mathrm{EDV}} \times 100\%")
        st.caption(f"A_i: 단면 i의 좌심실 면적, Δz: 단면 간격 ({lv['spacing_mm']:g} mm), "
                   f"계산에 쓴 단면 {len(lv['slices_used'])}개")


# ── DICOM 정보 ────────────────────────────────────────
def render_dicom_details(path) -> None:
    with st.expander("DICOM 정보"):
        try:
            rows = dicom_info.dicom_details(path)
        except ValueError as error:
            st.warning(str(error))
            return
        st.markdown(
            "\n".join(["| 항목 | 값 |", "|---|---|"]
                      + [f"| {name} | {value} |" for name, value in rows])
        )
        st.caption("환자 이름·ID·날짜 같은 개인 정보는 보여 주지 않습니다.")


# ── 처리 이력 · 보완 요청 · 보완 영상 ─────────────────
def _on_topup(actor_uid: str, case: dict, train_dir: str, key: str) -> None:
    files = st.session_state.get(key) or []
    if not files:
        st.session_state[UPLOAD_MSG_KEY] = ("error", "추가할 DICOM 파일을 고르세요.")
        return
    try:
        saved = storage.add_case_images(
            actor_uid, case, [(f.name, f.getvalue()) for f in files], train_dir=train_dir
        )
    except (storage.StorageError, PermissionDenied) as error:
        st.session_state[UPLOAD_MSG_KEY] = ("error", str(error))
        return
    load_case_series.clear()
    load_slice_pngs.clear()
    case_lv.clear()
    st.session_state[UPLOAD_MSG_KEY] = ("success", f"영상 {len(saved)}장을 추가했습니다.")


def _history(store, case_id: str) -> list[dict] | None:
    try:
        return store.list_history(case_id)
    except ReviewStoreError as error:
        st.caption(str(error))
        return None


def _on_public(case_id: str, store, uid: str, role: str, key: str) -> None:
    try:
        store.set_public(case_id, uid, role, bool(st.session_state.get(key)))
        st.toast("Guest에게 공개했습니다." if st.session_state.get(key) else "Guest 공개를 해제했습니다.")
    except (PermissionDenied, ReviewStoreError, ValueError) as error:
        st.session_state[key] = not st.session_state.get(key)
        st.toast(str(error))


def render_public_toggle(case_id: str, state: dict | None, *, store, user, role: str) -> None:
    """Guest 공개 여부. 담당 검토자만 바꾸고(검토 중·완료), 다른 담당자는 상태만 본다. Guest에게는 안 보인다."""
    if role == access.GUEST:
        return
    state = state or {}
    public = state.get("public") is True
    if access.can_set_public(state, user.uid, role):
        key = f"public_{case_id}"
        st.toggle(
            "Guest 공개", value=public, key=key,
            on_change=_on_public, args=(case_id, store, user.uid, role, key),
            help="검토가 끝난 케이스 중 공개한 것만 Guest(로그인 없이 둘러보기)가 봅니다. 기본은 비공개입니다.",
        )
    else:
        mine = role == users.REVIEWER and state.get("assignee") == user.uid
        note = "검토를 시작하면 정할 수 있습니다" if mine else "담당 검토자가 정합니다"
        st.caption(f"Guest 공개: {'공개' if public else '비공개'} ({note})")


def render_case_requests(case_id: str, state: dict | None, *, store, user, role: str,
                         names: dict[str, str], train_dir, show_request: bool = True) -> None:
    """검토 탭 아래: 재검토 요청 사유(있으면)와 보완 영상 추가(등록·관리 담당자)."""
    state = state or {"case_id": case_id, "status": "received", "assignee": None}
    # [han 수정 2026-12-10] show_request=False이면 요청 사유는 3단계 화면(컴포넌트)이 이미 보여 준다
    if show_request and state.get("status") == REVISION and role != access.GUEST:
        history = _history(store, case_id)
        request = case_timeline.latest_revision_request(history or [])
        if request:
            who = names.get(request["by"], "검토 담당자")
            st.warning(
                f"**재검토 요청**&nbsp; {who}, {case_timeline.format_kst(request['at'])}\n\n"
                f"{request['reason']}",
                icon=":material/assignment_return:",
            )

    if role in (users.REGISTRAR, users.ADMIN) and state.get("status") in storage.ADDABLE_STATUSES:
        with st.expander("보완 영상 추가", expanded=state.get("status") == REVISION):
            key = f"topup_files_{case_id}"
            st.file_uploader("DICOM 파일", type=["dcm"], accept_multiple_files=True, key=key)
            st.button("영상 추가", key=f"topup_{case_id}", width="stretch",
                      on_click=_on_topup, args=(user.uid, state, str(train_dir), key))
            message = st.session_state.pop(UPLOAD_MSG_KEY, None)
            if message:
                getattr(st, message[0])(message[1])
            if state.get("status") == REVISION:
                st.caption("영상을 보충한 뒤 위의 '보완 후 재제출'을 누르세요.")


def render_case_history(case_id: str, *, store, role: str, names: dict[str, str]) -> None:
    """이력 탭: 상태 변경 기록 (Guest는 이름을 가리고 사유를 뺀다)."""
    history = _history(store, case_id)
    if history is None:
        return
    rows = case_timeline.timeline(history, names, mask=role == access.GUEST)
    if not rows:
        st.caption("아직 상태 변경 기록이 없습니다.")
    for row in rows:
        line = f"`{row['at']}` **{row['action_label']}**&nbsp; {row['from_label']} → {row['to_label']}, {row['who']}"
        if row.get("assignee") and row["action_label"] in ("담당자 배정", "담당자 변경"):
            line += f" → {row['assignee']}"
        st.markdown(line)
        if row.get("reason"):
            st.caption(f"사유: {row['reason']}")


def render_case_report(case_id: str, *, store, user, role: str, show_memos: bool = True) -> None:
    """리포트 탭: 요약 리포트와 전체 메모. 내가 쓴 메모는 여기서 고칠 수 있다 (검토 관리 메뉴를 대신함)."""
    from src.review import review_page
    from src.review.review_memo import can_write_memo, describe_processing
    from src.review.review_report import build_report, report_to_markdown

    try:
        case = store.get_case(case_id)
        memos = store.list_memos(case_id)
        history = store.list_history(case_id)
    except ReviewStoreError as error:
        st.error(str(error))
        return
    name = review_page._name
    rep = build_report(case, memos, history, generated_by=name(user.uid))
    m1, m2 = st.columns(2)
    m1.metric("메모", f"{rep['memo_count']}개")
    m2.metric("검토 소요", rep["review_time"] or "-")
    if rep["algorithms"]:
        st.caption("사용한 처리: " + ", ".join(f"{k} {n}회" for k, n in rep["algorithms"].items()))
    md = report_to_markdown(rep)
    st.download_button("리포트 내려받기 (.md)", md, file_name=f"report_{case_id}.md", mime="text/markdown",
                       key=f"report_dl_{case_id}", icon=":material/download:", width="stretch")
    st.caption(rep["disclaimer"])
    if not show_memos:  # 3단계에서는 메모를 가운데에서 따로 보여 준다
        return
    for m in reversed(memos):
        with st.container(border=True):
            st.write(m["text"])
            st.caption(f"commented by {name(m['by'])} at {review_page._hhmm(m['at'])}, {describe_processing(m)}"
                       + (f", 수정 {len(m['edits'])}회" if m["edits"] else ""))
            if m["by"] == user.uid and can_write_memo(case, user.uid, role):
                with st.expander("수정하기"):
                    st.text_area("새 내용", value=m["text"], key=f"review_edit_{m['memo_id']}")
                    st.button("수정 저장", key=f"review_save_{m['memo_id']}", on_click=review_page._on_edit,
                              args=(case_id, m["memo_id"], user.uid, role))
            for e in m["edits"]:
                tag = " (완료 후 수정)" if e.get("after_completion") else ""
                st.caption(f"↳ {review_page._hhmm(e['at'])}{tag} 이전 내용: {e['old_text']}")
