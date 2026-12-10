"""사용자 관리 화면 (관리 담당자 전용)

app.py:
    from src.ui.user_admin_view import render_user_management
    render_user_management(user, case_ids=case_ids)

- 화면에 들어올 때와 저장할 때 모두 서버에 저장된 역할로 관리자인지 다시 확인한다.
- 역할 저장은 users.set_role()이 트랜잭션 안에서 관리자 확인과 함께 처리한다 (components/pages_events.py).
- 자신의 역할은 바꿀 수 없다 (관리자가 없어지는 상황 방지).
- 화면은 components/pages_ui.*가 시안(ia-redesign.html) 그대로 그린다.
"""

from __future__ import annotations

import time
import zlib
from datetime import datetime

import streamlit as st

from src.backend import user_directory, users
from src.backend.review_store import ReviewStoreError
from src.review import review_page
from src.ui import pages_common as pc
from src.ui.auth_view import ROLE_CACHE_SECONDS, ROLE_LABELS  # noqa: F401  (ROLE_CACHE_SECONDS: 다른 곳에서 가져다 씀)
from src.ui.components import pages_ui

ACCOUNTS_CACHE_SECONDS = 30
ROLE_CHOICES = [users.REVIEWER, users.REGISTRAR, users.ADMIN]  # 시안의 고르는 순서


def _last_seen() -> dict[str, str]:
    """uid -> 마지막 로그인 'MM-DD HH:MM'. Authentication에서 읽지 못하면 빈 값 (표에는 '—')."""
    try:
        from firebase_admin import auth

        from src.backend.firebase_client import init_firebase

        init_firebase()
        seen = {}
        for account in auth.list_users().iterate_all():
            ms = getattr(account.user_metadata, "last_sign_in_timestamp", None)
            if ms:
                seen[account.uid] = datetime.fromtimestamp(ms / 1000, pc.KST).strftime("%m-%d %H:%M")
        return seen
    except Exception:
        return {}


def _accounts(force: bool = False) -> list[dict]:
    cached = st.session_state.get("admin_accounts")
    if not force and cached and time.monotonic() - cached[1] < ACCOUNTS_CACHE_SECONDS:
        return cached[0]
    accounts = user_directory.list_accounts()
    seen = _last_seen()
    accounts = [{**a, "seen": seen.get(a["uid"], "")} for a in accounts]
    st.session_state["admin_accounts"] = (accounts, time.monotonic())
    return accounts


def _label(account: dict) -> str:
    return account["email"] or account["uid"]


def _load_text(account: dict, states: list[dict]) -> str:
    """맡은 케이스: 검토 담당자는 건수, 그 밖의 역할은 '—'."""
    if account["role"] != users.REVIEWER:
        return "—"
    mine = [s.get("status") or "received" for s in states if s.get("assignee") == account["uid"]]
    doing = sum(s in ("assigned", "in_review") for s in mine)
    revision = sum(s == "revision" for s in mine)
    done = sum(s == "completed" for s in mine)
    parts = [f"검토 중 {doing}" if doing else "", f"재검토 요청 {revision}" if revision else "",
             f"완료 {done}" if done else ""]
    return ", ".join(p for p in parts if p) or "—"


def build_page(accounts: list[dict], states: list[dict], my_uid: str) -> dict:
    """컴포넌트에 보낼 값 (시안 tt-users)."""
    groups = (
        ("all", "전체", accounts),
        (users.ADMIN, ROLE_LABELS[users.ADMIN], [a for a in accounts if a["role"] == users.ADMIN]),
        (users.REVIEWER, ROLE_LABELS[users.REVIEWER], [a for a in accounts if a["role"] == users.REVIEWER]),
        (users.REGISTRAR, ROLE_LABELS[users.REGISTRAR], [a for a in accounts if a["role"] == users.REGISTRAR]),
        ("none", "역할 없음", [a for a in accounts if a["role"] not in ROLE_CHOICES]),
    )

    def row(a: dict) -> dict:
        has_role = a["role"] in ROLE_CHOICES
        return {"id": a["uid"], "pick": a["uid"] != my_uid,  # 자신의 역할은 바꿀 수 없다
                "cells": [{"t": _label(a) + (" (나)" if a["uid"] == my_uid else "")},
                          {"t": ROLE_LABELS.get(a["role"], "역할 없음"), "c": "" if has_role else "sub"},
                          {"t": _load_text(a, states)}, {"t": a.get("seen") or "—"}]}

    action = {
        "pick": True, "lead": "select", "needRole": True, "joiner": "로", "verb": "바꾸기", "event": "set_role",
        "options": [{"value": r, "label": ROLE_LABELS[r]} for r in ROLE_CHOICES],
        "confirmRole": users.ADMIN, "confirmText": "한 번 더 눌러 확인",
    }
    return {
        "title": "사용자 관리",
        "tabs": [{"key": g[0], "label": g[1], "dot": "none", "count": len(g[2])} for g in groups],
        "cols": [{"label": "계정", "w": "30%", "cls": "id"}, {"label": "역할", "w": "20%"},
                 {"label": "맡은 케이스", "w": "24%", "cls": "sub"}, {"label": "최근 접속", "cls": "sub"}],
        "check": True, "flush": True, "rows": {g[0]: [row(a) for a in g[2]] for g in groups},
        "actions": {g[0]: action for g in groups},
        "hint": "", "empty": "이 역할의 계정이 없습니다.",
        "version": zlib.crc32(repr([(a["uid"], a["role"]) for a in accounts]).encode()),
        "fixKey": repr([len(g[2]) for g in groups]),
    }


def render_user_management(user, case_ids: list[str] | None = None) -> None:
    try:
        users.require_role(user.uid, users.ADMIN)
    except users.PermissionDenied:
        st.error("관리 담당자만 사용할 수 있습니다.")
        return
    try:
        accounts = _accounts()
    except Exception:
        st.error("계정 목록을 불러오지 못했습니다. Firebase 설정(secrets.toml)을 확인하세요.")
        return
    try:
        states = review_page.get_store().get_cases(case_ids) if case_ids else []
    except ReviewStoreError:
        states = []
    pages_ui.mount("page", build_page(accounts, states, user.uid), key="ui_users",
                   ctx={"uid": user.uid, "role": users.ADMIN, "case_ids": [],
                        "labels": {a["uid"]: _label(a) for a in accounts}})
