"""사용자 관리 화면 (관리 담당자 전용)

app.py:
    from src.ui.user_admin_view import render_user_management
    render_user_management(user)

- 화면에 들어올 때와 저장할 때 모두 서버에 저장된 역할로 관리자인지 다시 확인한다.
- 역할 저장은 users.set_role()이 트랜잭션 안에서 관리자 확인과 함께 처리한다.
- 자신의 역할은 바꿀 수 없다 (관리자가 없어지는 상황 방지).
"""

from __future__ import annotations

import time

import streamlit as st

from src.backend import user_directory, users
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


def _on_save(actor_uid: str, accounts: list[dict]) -> None:
    target_uid = st.session_state.get("admin_target")
    role = st.session_state.get("admin_role")
    target = next((a for a in accounts if a["uid"] == target_uid), None)
    if target is None:
        st.session_state["admin_msg"] = ("error", "역할을 바꿀 계정을 선택하세요.")
        return
    if role == users.ADMIN and not st.session_state.get("admin_confirm"):
        st.session_state["admin_msg"] = (
            "error", "관리 담당자 권한을 주려면 확인란에 체크하세요.")
        return
    try:
        users.set_role(actor_uid, target_uid, role)
    except users.UserError as e:
        st.session_state["admin_msg"] = ("error", str(e))
        return
    st.session_state["admin_msg"] = (
        "success",
        f"{_label(target)}의 역할을 '{ROLE_LABELS[role]}'(으)로 바꿨습니다. "
        f"해당 사용자 화면에는 최대 {ROLE_CACHE_SECONDS}초 뒤에 반영됩니다.",
    )
    st.session_state.pop("admin_accounts", None)  # 목록 새로 읽기


def render_user_management(user) -> None:
    try:
        users.require_role(user.uid, users.ADMIN)
    except users.PermissionDenied:
        st.error("관리 담당자만 사용할 수 있습니다.")
        return

    msg = st.session_state.pop("admin_msg", None)
    if msg:
        getattr(st, msg[0])(msg[1])

    top1, top2 = st.columns([4, 1])
    top1.caption("Firebase에 등록된 계정과 역할입니다. 새 계정은 Firebase 콘솔에서 만듭니다.")
    refresh = top2.button("목록 새로고침", width="stretch")
    try:
        accounts = _accounts(force=refresh)
    except Exception:
        st.error("계정 목록을 불러오지 못했습니다. Firebase 설정(secrets.toml)을 확인하세요.")
        return

    st.dataframe(
        [{"이메일": _label(a),
          "역할": ROLE_LABELS.get(a["role"], "역할 없음 (로그인해도 사용 불가)"),
          "": "나" if a["uid"] == user.uid else ""}
         for a in accounts],
        hide_index=True,
    )

    others = [a for a in accounts if a["uid"] != user.uid]
    if not others:
        st.info("역할을 바꿀 다른 계정이 없습니다.")
        return

    st.subheader("역할 지정")
    by_uid = {a["uid"]: a for a in others}
    c1, c2 = st.columns(2)
    c1.selectbox("계정", list(by_uid), format_func=lambda uid: _label(by_uid[uid]),
                 key="admin_target")
    current = by_uid[st.session_state["admin_target"]]["role"]
    c2.selectbox("역할", ROLE_CHOICES, format_func=ROLE_LABELS.get,
                 index=ROLE_CHOICES.index(current) if current in ROLE_CHOICES else 1,
                 key="admin_role")
    if st.session_state.get("admin_role") == users.ADMIN:
        st.checkbox("관리 담당자는 모든 메뉴와 역할 변경 권한을 갖습니다. 부여할까요?",
                    key="admin_confirm")
    st.button("역할 저장", type="primary", on_click=_on_save, args=(user.uid, accounts))
    st.caption("자신의 역할은 바꿀 수 없습니다. 바꾼 기록(변경자·시각)은 users 문서에 함께 저장됩니다.")
