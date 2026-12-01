from __future__ import annotations

from dataclasses import dataclass

import requests

from src.backend.firebase_client import get_api_key

SIGN_IN_URL = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword"
SESSION_KEY = "auth_user"

ERROR_MESSAGES = {
    "EMAIL_NOT_FOUND": "이메일 또는 비밀번호가 올바르지 않습니다.",
    "INVALID_PASSWORD": "이메일 또는 비밀번호가 올바르지 않습니다.",
    "INVALID_LOGIN_CREDENTIALS": "이메일 또는 비밀번호가 올바르지 않습니다.",
    "INVALID_EMAIL": "이메일 형식이 올바르지 않습니다.",
    "USER_DISABLED": "비활성화된 계정입니다. 관리자에게 문의하세요.",
    "TOO_MANY_ATTEMPTS_TRY_LATER": "로그인 시도가 너무 많습니다. 잠시 후 다시 시도하세요.",
}


class AuthError(Exception):
    pass


@dataclass(frozen=True)
class AuthUser:
    uid: str
    email: str
    id_token: str
    refresh_token: str


def sign_in(
    email: str,
    password: str,
    *,
    api_key: str | None = None,
    post=requests.post,
    timeout: float = 10,
) -> AuthUser:
    email = email.strip()
    if not email or not password:
        raise AuthError("이메일과 비밀번호를 입력해 주세요.")

    try:
        response = post(
            SIGN_IN_URL,
            params={"key": api_key or get_api_key()},
            json={"email": email, "password": password, "returnSecureToken": True},
            timeout=timeout,
        )
        data = response.json()
    except (requests.RequestException, ValueError):
        raise AuthError("로그인 서버에 연결할 수 없습니다. 잠시 후 다시 시도하세요.")

    if response.status_code != 200:
        code = str(data.get("error", {}).get("message", "")).split(" : ")[0]
        raise AuthError(ERROR_MESSAGES.get(code, "로그인에 실패했습니다."))

    return AuthUser(
        uid=data["localId"],
        email=data["email"],
        id_token=data["idToken"],
        refresh_token=data["refreshToken"],
    )


def _session(state):
    if state is not None:
        return state
    import streamlit as st

    return st.session_state


def login(email: str, password: str, state=None, **kwargs) -> AuthUser:
    user = sign_in(email, password, **kwargs)
    _session(state)[SESSION_KEY] = user
    return user


def logout(state=None) -> None:
    _session(state).pop(SESSION_KEY, None)


def current_user(state=None) -> AuthUser | None:
    return _session(state).get(SESSION_KEY)
