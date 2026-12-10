"""사용자 관리 화면 (관리 담당자 전용)

app.py:
    from src.ui.user_admin_view import render_user_management
    render_user_management(user)

- 화면에 들어올 때와 저장할 때 모두 서버에 저장된 역할로 관리자인지 다시 확인한다.
- 역할 저장은 users.set_role()이 트랜잭션 안에서 관리자 확인과 함께 처리한다.
- 자신의 역할은 바꿀 수 없다 (관리자가 없어지는 상황 방지).
"""

from __future__ import annotations

import html
import time

import streamlit as st

from src.backend import user_directory, users
from src.ui import ui_kit
from src.ui.auth_view import ROLE_CACHE_SECONDS, ROLE_LABELS

ACCOUNTS_CACHE_SECONDS = 30
ROLE_CHOICES = [users.REGISTRAR, users.REVIEWER, users.ADMIN]


def _accounts(force: bool = False) -> list[dict]:
    cached = st.session_state.get("admin_accounts")
    if not force and cached and time.monotonic() - cached[1] < ACCOUNTS_CACHE_SECONDS:
        return cached[0]
    accounts = user_directory.list_accounts()
    st.session_state["admin_accounts"] = (accounts, time.monotonic())
    return accounts


def _label(account: dict) -> str:
    return account["email"] or account["uid"]


_SCOPE = "users"


def _on_save(actor_uid: str, accounts: list[dict], target_uids: list[str]) -> None:
    role = st.session_state.get("admin_role")
    by_uid = {a["uid"]: a for a in accounts}
    targets = [by_uid[u] for u in target_uids if u in by_uid]
    if not targets:
        st.session_state["admin_msg"] = ("error", "역할을 바꿀 계정을 고르세요.")
        return
    if role == users.ADMIN and not st.session_state.get("admin_confirm"):
        st.session_state["admin_msg"] = (
            "error", "관리 담당자 권한을 주려면 확인란에 체크하세요.")
        return
    changed, failed = [], []
    for target in targets:
        try:
            users.set_role(actor_uid, target["uid"], role)
            changed.append(_label(target))
        except users.UserError as e:
            failed.append(f"{_label(target)}: {e}")
    if failed:
        st.session_state["admin_msg"] = ("error", " / ".join(failed))
    else:
        st.session_state["admin_msg"] = (
            "success",
            f"{', '.join(changed)}의 역할을 '{ROLE_LABELS[role]}'(으)로 바꿨습니다. "
            f"해당 사용자 화면에는 최대 {ROLE_CACHE_SECONDS}초 뒤에 반영됩니다.",
        )
    st.session_state.pop("admin_accounts", None)  # 목록 새로 읽기
    st.session_state.pop("admin_confirm", None)
    ui_kit._clear_picks(_SCOPE)


def render_user_management(user) -> None:
    ui_kit.hero("사용자 관리")
    try:
        users.require_role(user.uid, users.ADMIN)
    except users.PermissionDenied:
        st.error("관리 담당자만 사용할 수 있습니다.")
        return

    msg = st.session_state.pop("admin_msg", None)
    if msg:
        getattr(st, msg[0])(msg[1])

    try:
        accounts = _accounts()
    except Exception:
        st.error("계정 목록을 불러오지 못했습니다. Firebase 설정(secrets.toml)을 확인하세요.")
        return

    groups = (
        ("all", "전체", accounts),
        (users.ADMIN, ROLE_LABELS[users.ADMIN], [a for a in accounts if a["role"] == users.ADMIN]),
        (users.REVIEWER, ROLE_LABELS[users.REVIEWER], [a for a in accounts if a["role"] == users.REVIEWER]),
        (users.REGISTRAR, ROLE_LABELS[users.REGISTRAR], [a for a in accounts if a["role"] == users.REGISTRAR]),
        ("none", "역할 없음", [a for a in accounts if a["role"] not in ROLE_CHOICES]),
    )
    tab = ui_kit.tabs("users_tab", [(g[0], g[1], len(g[2]), None) for g in groups])
    rows = [{"id": a["uid"], **a} for a in next(g[2] for g in groups if g[0] == tab)]
    columns = [
        ui_kit.Column("계정", 3.2, lambda r: html.escape(_label(r)) + (" (나)" if r["uid"] == user.uid else ""), "id"),
        ui_kit.Column("역할", 2.4, lambda r: html.escape(ROLE_LABELS.get(r["role"], "역할 없음")),
                      ""),
    ]
    picked = ui_kit.table(_SCOPE, tab, rows, columns, can_pick=True,
                          disabled_ids={user.uid},  # 자신의 역할은 바꿀 수 없다
                          min_rows=len(accounts) or 1)

    def lead(where):
        where.selectbox("역할", ROLE_CHOICES, format_func=ROLE_LABELS.get, index=1, key="admin_role",
                        label_visibility="collapsed")
    ui_kit.action_line("users_act", lead, "로", "바꾸기", disabled=not picked,
                       on_click=_on_save, args=(user.uid, accounts, picked))
    if st.session_state.get("admin_role") == users.ADMIN and picked:
        with st.container(horizontal=True, horizontal_alignment="center"):
            st.checkbox("관리 담당자는 모든 메뉴와 역할 변경 권한을 갖습니다. 부여할까요?", key="admin_confirm")
    st.caption("자신의 역할은 바꿀 수 없습니다. 새 계정은 Firebase 콘솔에서 만듭니다. "
               "바꾼 기록(변경자·시각)은 users 문서에 함께 저장됩니다.")
