"""케이스 배정 관리 (관리 담당자 첫 화면, 등록 담당자도 접수 다음에 쓴다).

시안: personal/han/design/ia-redesign.html 의 '배정'
- 위: 검토 담당자별 업무량 막대 (검토 중, 재검토 요청, 검토 완료). 누르면 배정 대상으로 고르고,
  그 사람이 맡은 케이스만 강조하고 다른 사람 케이스는 흐리게 한다. 다시 누르면 선택 해제.
- 탭: 검토 전, 검토 중, 재검토 요청, 검토 완료
- 표에서 여러 건을 골라 맨 아래 한 줄로 배정 / 담당자 변경 / 다시 열기
  (다시 열기는 관리 담당자만. 등록 담당자는 배정과 담당자 변경만 한다)
- 화면은 components/pages_ui.*가 시안 그대로 그린다. 상태 변경은 components/pages_events.py가
  검토 규칙(apply_action)과 서버 역할 재확인(check_role)을 그대로 따라 처리한다.
"""

from __future__ import annotations

import zlib
from pathlib import Path

import streamlit as st

from src.backend import users
from src.backend.review_store import ReviewStoreError
from src.review import review_page
from src.ui import pages_common as pc
from src.ui.components import pages_ui

TABS = (
    # 값, 이름, 포함 상태, 점 색
    ("todo", "검토 전", ("received",), "wait"),
    ("doing", "검토 중", ("assigned", "in_review"), "doing"),
    ("revision", "재검토 요청", ("revision",), "rev"),
    ("done", "검토 완료", ("completed",), "done"),
)
# 탭마다 맨 아래 동작 (시안 TABS): 담당자 고르기가 필요한지, 어떤 이벤트인지
ACTIONS = {
    "todo": {"pick": True, "lead": "select", "needTarget": True, "joiner": "에게", "verb": "배정하기", "event": "assign"},
    "doing": {"pick": True, "lead": "select", "needTarget": True, "joiner": "에게", "verb": "변경하기", "event": "reassign"},
    "revision": None,
    "done": {"pick": True, "lead": "input", "placeholder": "다시 여는 사유", "needReason": True, "joiner": "",
             "verb": "다시 열기", "event": "reopen"},
}
COLS = (
    {"label": "케이스", "w": "17%", "cls": "id"},
    {"label": "환자 그룹", "w": "20%", "cls": "sub"},
    {"label": "영상", "w": "19%", "cls": "sub"},
    {"label": "상태", "w": "13%"},
    {"label": "담당", "w": "14%", "cls": "sub who"},
    {"label": "접수", "cls": "sub"},
)


def _status(state: dict) -> str:
    return state.get("status") or "received"


@st.cache_data(ttl=60, show_spinner=False)
def image_count(train_dir: str, case_id: str) -> int:
    folder = Path(train_dir) / case_id / "DICOM"
    return sum(1 for p in folder.glob("*.dcm")) if folder.is_dir() else 0


def reviewer_counts(states: list[dict], uid: str) -> tuple[int, int, int]:
    """(검토 중(배정 포함), 재검토 요청, 검토 완료) 건수."""
    mine = [_status(s) for s in states if s.get("assignee") == uid]
    return (sum(s in ("assigned", "in_review") for s in mine),
            sum(s == "revision" for s in mine),
            sum(s == "completed" for s in mine))


def actions_for(role: str) -> dict:
    """역할별 맨 아래 동작. 등록 담당자는 다시 열기를 할 수 없다 (검토 규칙 reopen)."""
    if role == users.ADMIN:
        return ACTIONS
    return {**ACTIONS, "done": None}


def build_page(states: list[dict], names: dict, reviewers: list[str], train_dir,
               role: str = users.ADMIN) -> dict:
    """컴포넌트에 보낼 값 (시안 renderRows, renderReviewers)."""
    reviewers = sorted(reviewers, key=lambda uid: (sum(reviewer_counts(states, uid)[:2]), names.get(uid, uid)))
    groups = {t[0]: [s for s in states if _status(s) in t[2]] for t in TABS}
    rows = {
        key: [{"id": s["case_id"], "who": s.get("assignee") or "", "cells": [
            {"t": s["case_id"]}, {"t": pc.group_label(s["case_id"])},
            {"t": pc.series_text(str(train_dir), s["case_id"])}, pc.status_cell(_status(s)),
            {"t": names.get(s.get("assignee")) or "—" if s.get("assignee") else "—"},
            {"t": pc.day_text(pc.image_info(str(train_dir), s["case_id"])[1])}]} for s in group]
        for key, group in groups.items()
    }
    return {
        "title": "케이스 배정 관리",
        "team": [{"uid": uid, "name": names.get(uid, uid[:8]), "counts": list(reviewer_counts(states, uid))}
                 for uid in reviewers],
        "teamEmpty": "" if reviewers else "검토 담당자 역할을 가진 계정이 없습니다. 사용자 관리에서 먼저 지정하세요.",
        "tabs": [{"key": t[0], "label": t[1], "dot": t[3], "count": len(groups[t[0]])} for t in TABS],
        "cols": list(COLS), "check": True, "rows": rows, "actions": actions_for(role), "hint": "보기만 가능",
        "version": zlib.crc32(repr([(s["case_id"], _status(s), s.get("assignee")) for s in states]).encode()),
        "fixKey": repr({k: len(v) for k, v in groups.items()}),
    }


def render_assign(case_ids: list[str], user, role: str = users.ADMIN, *, train_dir) -> None:
    store = review_page.get_store()
    try:
        states = store.get_cases(case_ids)
        names = store.get_names()
        reviewers = review_page.list_reviewers()
    except ReviewStoreError as error:
        st.error(str(error))
        return
    pages_ui.mount("page", build_page(states, names, reviewers, train_dir, role), key="ui_assign",
                   ctx={"uid": user.uid, "role": role, "case_ids": list(case_ids)})
