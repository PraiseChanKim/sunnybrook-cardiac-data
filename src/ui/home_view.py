"""역할별 첫 화면: 내 업무(검토), 케이스 접수(등록·관리), 둘러보기(Guest).

시안: personal/han/design/ia-redesign.html
모든 목록은 worklist/access 범위 안에서만 만든다 (docs/access-policy.md).
"""

from __future__ import annotations

import html

import streamlit as st

from src.backend import access, case_timeline, users
from src.backend.review_store import Change, ReviewStoreError
from src.backend.worklist import masked_names
from src.imaging.dicom_loader import load_dicom
from src.review import review_page
from src.review.review_status import TransitionError, apply_action
from src.ui import help_content, ui_kit, viewer_tools
from src.ui.assign_view import image_count
from src.ui.case_admin_view import render_register_form
from src.ui.cine_view import encode_png_base64, load_case_series
from src.ui.ui_kit import Column


def _status(state: dict) -> str:
    return state.get("status") or "received"


def _load(case_ids: list[str], user, role: str):
    store = review_page.get_store()
    states = store.get_cases(case_ids)
    visible = access.visible_cases(states, getattr(user, "uid", None), role)
    names = masked_names(s.get("assignee") for s in visible) if role == access.GUEST else store.get_names()
    return store, visible, names


def _reason(store, case_id: str) -> dict | None:
    try:
        return case_timeline.latest_revision_request(store.list_history(case_id))
    except ReviewStoreError:
        return None


def _common_columns(train_dir, names) -> list[Column]:
    return [
        Column("케이스", 2.0, lambda r: html.escape(r["id"]), "id"),
        Column("환자 그룹", 2.2, lambda r: help_content.case_group(r["id"]) or "—", "sub"),
        Column("영상", 1.3, lambda r: f'{image_count(str(train_dir), r["id"])}장', "sub"),
        Column("상태", 1.5, lambda r: ui_kit.status_html(_status(r))),
        Column("담당", 1.6, lambda r: html.escape(names.get(r.get("assignee"), "—") if r.get("assignee") else "—"),
               "sub"),
    ]


# ── 검토 담당자: 내 업무 ──────────────────────────────
def render_my_work(case_ids: list[str], user, *, train_dir) -> None:
    ui_kit.hero("내 업무")
    try:
        store, states, names = _load(case_ids, user, users.REVIEWER)
    except ReviewStoreError as error:
        st.error(str(error))
        return
    mine = [s for s in states if s.get("assignee") == user.uid]
    tabs = (
        ("doing", "검토 중", [s for s in mine if _status(s) in ("assigned", "in_review")], "doing"),
        ("revision", "재검토 요청", [s for s in mine if _status(s) == "revision"], "rev"),
        ("done", "검토 완료", [s for s in mine if _status(s) == "completed"], "done"),
        ("shared", "다른 담당자 완료",
         [s for s in states if _status(s) == "completed" and s.get("assignee") != user.uid], None),
    )
    tab = ui_kit.tabs("mine_tab", [(t[0], t[1], len(t[2]), t[3]) for t in tabs])
    rows = [{"id": s["case_id"], **s} for s in next(t[2] for t in tabs if t[0] == tab)]
    reasons = {r["id"]: _reason(store, r["id"]) for r in rows if _status(r) == "revision"}

    def detail(r):
        req = reasons.get(r["id"])
        return f'<b>내가 남긴 사유</b>{html.escape(req["reason"])}' if req else ""

    ui_kit.table("mine", tab, rows, _common_columns(train_dir, names)[:4], selectable=False,
                 min_rows=max(len(t[2]) for t in tabs) or 1, detail=detail, on_open=ui_kit.open_case)
    if not rows:
        ui_kit.empty("이 상태의 케이스가 없습니다.")


# ── 등록 담당자 · 관리 담당자: 케이스 접수 ─────────────
_REG_OPEN = "intake_register_open"
_MSG_KEY = "intake_msg"


def _toggle_register() -> None:
    st.session_state[_REG_OPEN] = not st.session_state.get(_REG_OPEN, False)


def _resubmit(case_ids: list[str], actor_uid: str) -> None:
    try:
        review_page.check_role(actor_uid, users.REGISTRAR)  # 재제출은 등록 담당자만 (검토 규칙)
    except review_page.AccessDenied as error:
        st.session_state[_MSG_KEY] = ("error", str(error))
        return
    done, failed = [], []
    for cid in case_ids:
        def change(case):
            r = apply_action(case, "resubmit", actor_uid, users.REGISTRAR)
            return Change(r.new_status, r.assignee, history=[r.history_entry])
        try:
            review_page.get_store().apply(cid, actor_uid, change)
            done.append(cid)
        except (TransitionError, ReviewStoreError) as error:
            failed.append(f"{cid}: {error}")
    st.session_state[_MSG_KEY] = ("error", " / ".join(failed)) if failed else (
        "success", f"{len(done)}건을 재제출했습니다. 검토 담당자에게 다시 넘어갑니다.")
    ui_kit._clear_picks("intake")


def render_intake(case_ids: list[str], user, role: str, *, train_dir) -> None:
    ui_kit.hero("케이스 접수")
    msg = st.session_state.pop(_MSG_KEY, None)
    if msg:
        st.toast(msg[1], icon=":material/check_circle:" if msg[0] == "success" else ":material/error:")

    opened = st.session_state.get(_REG_OPEN, False)
    ui_kit.css(""".st-key-intake_reg_toggle button { color: #ff999c; font-weight: 700; }
.st-key-intake_reg { max-width: 760px; margin: 0 auto 10px; animation: kit-row-in 300ms cubic-bezier(.2,.8,.2,1) both; }""")
    with st.container(key="intake_reg_toggle", horizontal=True, horizontal_alignment="center"):
        st.button("− 등록 닫기" if opened else "+ 새 케이스 등록", key="intake_reg_btn", type="tertiary",
                  on_click=_toggle_register)
    if opened:
        with st.container(key="intake_reg"):
            render_register_form(user, train_dir=train_dir)

    try:
        store, states, names = _load(case_ids, user, role)
    except ReviewStoreError as error:
        st.error(str(error))
        return
    tabs = (
        ("revision", "재검토 요청", [s for s in states if _status(s) == "revision"], "rev"),
        ("todo", "검토 전", [s for s in states if _status(s) == "received"], "wait"),
        ("doing", "검토 중", [s for s in states if _status(s) in ("assigned", "in_review")], "doing"),
        ("done", "검토 완료", [s for s in states if _status(s) == "completed"], "done"),
    )
    tab = ui_kit.tabs("intake_tab", [(t[0], t[1], len(t[2]), t[3]) for t in tabs])
    rows = [{"id": s["case_id"], **s} for s in next(t[2] for t in tabs if t[0] == tab)]
    reasons = {r["id"]: _reason(store, r["id"]) for r in rows if _status(r) == "revision"}

    def detail(r):
        req = reasons.get(r["id"])
        if not req:
            return ""
        who = names.get(req.get("by"), "검토 담당자")
        return f'<b>{html.escape(who)} · {case_timeline.format_kst(req.get("at"))}</b>{html.escape(req["reason"])}'

    can_resubmit = tab == "revision" and role == users.REGISTRAR
    picked = ui_kit.table("intake", tab, rows, _common_columns(train_dir, names), can_pick=can_resubmit,
                          min_rows=max(len(t[2]) for t in tabs) or 1, detail=detail, on_open=ui_kit.open_case)
    if not rows:
        ui_kit.empty("이 상태의 케이스가 없습니다.")
    if can_resubmit:
        ui_kit.action_line(
            "intake_act",
            lambda where: where.markdown('<div class="kit-lead" style="text-align:right;opacity:.62">고른 케이스를</div>',
                                         unsafe_allow_html=True),
            "", "재제출하기", disabled=not picked, on_click=_resubmit, args=(picked, user.uid))
        st.markdown('<div style="text-align:center;font-size:13px;opacity:.5;margin-top:4px">'
                    "영상을 보충하려면 줄 끝의 '열기 →'로 케이스를 열고 오른쪽 '보완 영상 추가'를 쓰세요.</div>",
                    unsafe_allow_html=True)
    else:
        ui_kit.action_line("intake_act", None, "", "줄 끝의 '열기 →'로 케이스를 엽니다", disabled=True)


# ── Guest: 둘러보기 ───────────────────────────────────
@st.cache_data(show_spinner=False, max_entries=64)
def thumbnail(dicom_root: str, case_id: str) -> str | None:
    """가운데 단면 첫 위상을 PNG base64로. 없으면 None."""
    series = load_case_series(dicom_root, case_id)
    if not series:
        return None
    slices = sorted(series)
    frames = series[slices[(len(slices) - 1) // 2]]
    try:
        image, _ = load_dicom(frames[0].path)
    except Exception:
        return None
    return encode_png_base64(image)


_GROUP_KEYS = ("N", "HF-I", "HF-NI", "HYP")


def _group_key(case_id: str) -> str | None:
    label = help_content.case_group(case_id)
    return next((k for k in _GROUP_KEYS if help_content.CASE_GROUPS[k] == label), None)


def render_explore(case_ids: list[str], user, *, train_dir, contour_dir) -> None:
    ui_kit.hero("둘러보기")
    try:
        _, states, _ = _load(case_ids, user, access.GUEST)
    except ReviewStoreError as error:
        st.error(str(error))
        return
    done = [s["case_id"] for s in states if _status(s) == "completed"]
    if not done:
        ui_kit.empty("아직 공개된 케이스가 없습니다. 검토가 끝난 케이스 중 담당 검토자가 공개한 것만 여기에 보입니다.")
        return
    options = [("all", "전체", len(done), None)] + [
        (k, help_content.CASE_GROUPS[k], sum(_group_key(c) == k for c in done), None) for k in _GROUP_KEYS
    ]
    tab = ui_kit.tabs("explore_tab", options)
    shown = [c for c in done if tab == "all" or _group_key(c) == tab]

    ui_kit.css(""".gal-ph { aspect-ratio: 1 / 1; border-radius: 12px; overflow: hidden; background: #000;
  transition: transform 240ms ease, box-shadow 240ms ease; }
.gal-ph img { width: 100%; height: 100%; object-fit: cover; display: block; }
.gal-ph:hover { transform: translateY(-3px); box-shadow: 0 10px 24px rgba(0,0,0,.35); }
.gal-t { display: flex; justify-content: space-between; align-items: baseline; margin-top: 8px; }
.gal-t b { font-size: 15px; } .gal-t span { font-size: 13px; color: #ff999c; }
.gal-m { font-size: 13px; opacity: .62; }
[class*="st-key-gal_open_"] button { color: #ff999c; padding-left: 0; }
[class*="st-key-gal_cards_"] [data-testid="stColumn"] { animation: kit-row-in 280ms cubic-bezier(.2,.8,.2,1) both; }""")
    with st.container(key=f"gal_cards_{tab}"):
        for start in range(0, len(shown), 4):
            cols = st.columns(4, gap="medium")
            for col, cid in zip(cols, shown[start:start + 4]):
                lv = viewer_tools.case_lv(str(train_dir), cid, str(contour_dir))
                ef = f'EF {lv["ef_pct"]:.1f}%' if "ef_pct" in lv else ""
                thumb = thumbnail(str(train_dir), cid)
                img = f'<img src="data:image/png;base64,{thumb}" alt="{html.escape(cid)}">' if thumb else ""
                series = load_case_series(str(train_dir), cid)
                with col:
                    st.markdown(
                        f'<div class="gal-ph">{img}</div>'
                        f'<div class="gal-t"><b>{html.escape(cid)}</b><span>{ef}</span></div>'
                        f'<div class="gal-m">{help_content.case_group(cid) or ""} · 단면 {len(series)}</div>',
                        unsafe_allow_html=True,
                    )
                    st.button("보기 →", key=f"gal_open_{ui_kit.safe_key(cid)}", type="tertiary",
                              on_click=ui_kit.open_case, args=(cid,))
