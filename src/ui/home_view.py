"""역할별 첫 화면: 내 업무(검토), 케이스 접수(등록, 관리), 둘러보기(Guest).

시안: personal/han/design/ia-redesign.html
모든 목록은 worklist/access 범위 안에서만 만든다 (docs/access-policy.md).
화면은 components/pages_ui.*가 시안 그대로 그리고, 눌린 것은 components/pages_events.py가 처리한다.
"""

from __future__ import annotations

import time
import zlib

import streamlit as st

from src.backend import access, case_timeline, users
from src.backend.case_info import DEFAULT_EXAM_TYPE
from src.backend.review_store import ReviewStoreError
from src.backend.worklist import masked_names
from src.imaging.dicom_loader import load_dicom
from src.review import review_page
from src.ui import help_content, viewer_tools
from src.ui import pages_common as pc
from src.ui.assign_view import image_count  # noqa: F401  (다른 파일이 여기서 가져다 쓴다)
from src.ui.case_admin_view import render_register_form
from src.ui.cine_view import encode_png_base64, load_case_series
from src.ui.components import pages_events, pages_ui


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


def _version(states: list[dict]) -> int:
    return zlib.crc32(repr([(s["case_id"], _status(s), s.get("assignee")) for s in states]).encode())


# ── 검토 담당자: 내 업무 ──────────────────────────────
_ACTIVITY_SECONDS = 20


def _activity(store, case_id: str) -> tuple[int, str | None, bool]:
    """(메모 수, 가장 최근 작업 시각, 그 작업이 배정인지). 읽기를 줄이려고 잠시 보관한다."""
    cache = st.session_state.setdefault("mine_activity", {})
    hit = cache.get(case_id)
    if hit and time.monotonic() - hit[0] < _ACTIVITY_SECONDS:
        return hit[1]
    try:
        memos = [m for m in store.list_memos(case_id)]
        history = store.list_history(case_id)
    except ReviewStoreError:
        memos, history = [], []
    events = [(m.get("at") or "", False) for m in memos] + [
        (h.get("at") or "", h.get("action") in ("assign", "reassign")) for h in history]
    events = [e for e in events if e[0]]
    latest = max(events, default=(None, False))
    value = (len(memos), latest[0], latest[1])
    cache[case_id] = (time.monotonic(), value)
    return value


def build_my_work(store, states: list[dict], names: dict, uid: str, train_dir) -> dict:
    mine = [s for s in states if s.get("assignee") == uid]
    groups = (
        ("doing", "검토 중", [s for s in mine if _status(s) in ("assigned", "in_review")], "doing"),
        ("revision", "재검토 요청", [s for s in mine if _status(s) == "revision"], "rev"),
        ("done", "검토 완료", [s for s in mine if _status(s) == "completed"], "done"),
        ("shared", "다른 담당자 완료",
         [s for s in states if _status(s) == "completed" and s.get("assignee") != uid], None),
    )

    def row(s: dict, shared: bool) -> dict:
        cid = s["case_id"]
        memos, at, assigned = _activity(store, cid)
        if shared:
            recent = f'{pc.when_text(at)[:5]} {names.get(s.get("assignee")) or ""}'.strip() if at else "—"
        elif at and assigned and not memos:
            recent = f"{pc.when_text(at)[:5]} 배정"
        else:
            recent = pc.when_text(at)
        detail = None
        if _status(s) == "revision":
            req = _reason(store, cid)
            if req:
                detail = {"label": "내가 남긴 사유", "text": req["reason"]}
        return {"id": cid, "who": s.get("assignee") or "", "detail": detail, "cells": [
            {"t": cid}, {"t": pc.group_label(cid)}, {"t": pc.series_text(str(train_dir), cid)},
            pc.status_cell(_status(s)), {"t": f"{memos}개" if memos else "—"}, {"t": recent}, {"t": "열기 →"}]}

    return {
        "title": "내 업무",
        "tabs": [{"key": g[0], "label": g[1], "dot": g[3], "count": len(g[2])} for g in groups],
        "cols": [{"label": "케이스", "w": "17%", "cls": "id"}, {"label": "환자 그룹", "w": "18%", "cls": "sub"},
                 {"label": "영상", "w": "17%", "cls": "sub"}, {"label": "상태", "w": "13%"},
                 {"label": "메모", "w": "10%", "cls": "sub"}, {"label": "최근 작업", "w": "14%", "cls": "sub"},
                 {"label": "", "cls": "open"}],
        "check": False, "open": True, "flush": True,
        "rows": {g[0]: [row(s, g[0] == "shared") for s in g[2]] for g in groups},
        "actions": {g[0]: None for g in groups}, "hint": "줄을 누르면 엽니다",
        "version": _version(states), "fixKey": repr([len(g[2]) for g in groups]),
    }


def render_my_work(case_ids: list[str], user, *, train_dir) -> None:
    try:
        store, states, names = _load(case_ids, user, users.REVIEWER)
    except ReviewStoreError as error:
        st.error(str(error))
        return
    pages_ui.mount("page", build_my_work(store, states, names, user.uid, train_dir), key="ui_mine",
                   ctx={"uid": user.uid, "role": users.REVIEWER, "case_ids": [s["case_id"] for s in states]})


# ── 등록 담당자 · 관리 담당자: 케이스 접수 ─────────────
def build_intake(store, states: list[dict], names: dict, role: str, train_dir) -> dict:
    groups = (
        ("revision", "재검토 요청", [s for s in states if _status(s) == "revision"], "rev"),
        ("todo", "검토 전", [s for s in states if _status(s) == "received"], "wait"),
        ("doing", "검토 중", [s for s in states if _status(s) in ("assigned", "in_review")], "doing"),
        ("done", "검토 완료", [s for s in states if _status(s) == "completed"], "done"),
    )
    can_resubmit = role == users.REGISTRAR  # 재제출은 등록 담당자만 (검토 규칙)

    def row(s: dict) -> dict:
        cid = s["case_id"]
        count, first = pc.image_info(str(train_dir), cid)
        detail = None
        if _status(s) == "revision":
            req = _reason(store, cid)
            if req:
                who = names.get(req.get("by")) or "검토 담당자"
                detail = {"label": f'{who}, {pc.when_text(req.get("at"))}', "text": req["reason"],
                          "button": "보완 영상 추가 →"}
        return {"id": cid, "who": s.get("assignee") or "", "detail": detail, "cells": [
            {"t": cid}, {"t": DEFAULT_EXAM_TYPE}, {"t": f"{count}장"}, pc.status_cell(_status(s)),
            {"t": names.get(s.get("assignee")) or "—" if s.get("assignee") else "—"}, {"t": pc.day_text(first)}]}

    actions = {g[0]: None for g in groups}
    if can_resubmit:
        actions["revision"] = {"pick": True, "lead": "text", "leadText": "고른 케이스를", "joiner": "",
                               "verb": "재제출하기", "event": "resubmit"}
    return {
        "title": "", "tabs": [{"key": g[0], "label": g[1], "dot": g[3], "count": len(g[2])} for g in groups],
        "cols": [{"label": "케이스", "w": "17%", "cls": "id"}, {"label": "검사 구분", "w": "14%", "cls": "sub"},
                 {"label": "영상", "w": "12%", "cls": "sub"}, {"label": "상태", "w": "14%"},
                 {"label": "담당", "w": "13%", "cls": "sub"}, {"label": "접수", "cls": "sub"}],
        "check": True, "open": True, "flush": True,
        "rows": {g[0]: [row(s) for s in g[2]] for g in groups},
        "actions": actions, "hint": "줄을 누르면 케이스를 엽니다",
        "version": _version(states), "fixKey": repr([len(g[2]) for g in groups]),
    }


def render_intake(case_ids: list[str], user, role: str, *, train_dir) -> None:
    opened = st.session_state.get(pages_events.REG_OPEN_KEY, False)
    ctx = {"uid": user.uid, "role": role, "case_ids": list(case_ids)}
    pages_ui.mount("hero", {"title": "케이스 접수", "open": opened,
                            "toggle": {"open": "+ 새 케이스 등록", "close": "− 등록 닫기"}},
                   key="ui_intake_hero", ctx=ctx)
    if opened:
        with st.container(key="intake_reg", gap=None):
            render_register_form(user, train_dir=train_dir)
    try:
        store, states, names = _load(case_ids, user, role)
    except ReviewStoreError as error:
        st.error(str(error))
        return
    pages_ui.mount("page", build_intake(store, states, names, role, train_dir), key="ui_intake",
                   ctx={**ctx, "case_ids": [s["case_id"] for s in states]})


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


def build_explore(done: list[str], train_dir, contour_dir) -> dict:
    cards = []
    for cid in done:
        lv = viewer_tools.case_lv(str(train_dir), cid, str(contour_dir))
        cards.append({"id": cid, "group": pc.group_key(cid) or "", "thumb": thumbnail(str(train_dir), cid),
                      "ef": f'EF {lv["ef_pct"]:.1f}%' if "ef_pct" in lv else "",
                      "meta": f"{pc.group_label(cid)}, {pc.series_text(str(train_dir), cid)}"})
    tabs = [{"key": "all", "label": "전체", "dot": "none", "count": len(cards)}] + [
        {"key": k, "label": pc.group_label(f"SC-{k}-00"), "dot": "none",
         "count": sum(c["group"] == k for c in cards)} for k in _GROUP_KEYS]
    return {"title": "둘러보기", "gallery": True, "tabs": tabs, "cards": cards, "flush": True,
            "empty": "아직 공개된 케이스가 없습니다. 검토가 끝난 케이스 중 담당 검토자가 공개한 것만 여기에 보입니다.",
            "version": zlib.crc32(repr([c["id"] for c in cards]).encode())}


def render_explore(case_ids: list[str], user, *, train_dir, contour_dir) -> None:
    try:
        _, states, _ = _load(case_ids, user, access.GUEST)
    except ReviewStoreError as error:
        st.error(str(error))
        return
    done = [s["case_id"] for s in states if _status(s) == "completed"]
    pages_ui.mount("page", build_explore(done, train_dir, contour_dir), key="ui_explore",
                   ctx={"uid": None, "role": access.GUEST, "case_ids": done})
