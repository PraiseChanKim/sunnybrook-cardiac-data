from __future__ import annotations

from dataclasses import dataclass

import requests

from src.backend.firebase_client import get_api_key

SIGN_IN_URL = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword"
RESET_URL = "https://identitytoolkit.googleapis.com/v1/accounts:sendOobCode"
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


# 비밀번호 재설정 메일 오류. 가입 여부를 알려 주지 않도록 EMAIL_NOT_FOUND는 성공처럼 처리한다.
RESET_ERROR_MESSAGES = {
    "INVALID_EMAIL": "이메일 형식이 올바르지 않습니다.",
    "MISSING_EMAIL": "이메일을 입력해 주세요.",
    "TOO_MANY_ATTEMPTS_TRY_LATER": "요청이 너무 많습니다. 잠시 후 다시 시도하세요.",
    "RESET_PASSWORD_EXCEED_LIMIT": "요청이 너무 많습니다. 잠시 후 다시 시도하세요.",
}
_SILENT_RESET_ERRORS = {"EMAIL_NOT_FOUND"}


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


def send_password_reset(
    email: str,
    *,
    api_key: str | None = None,
    post=requests.post,
    timeout: float = 10,
) -> None:
    """Firebase에 비밀번호 재설정 메일 발송을 요청한다.

    가입되지 않은 이메일이어도 성공과 똑같이 끝난다. (가입 여부를 알려 주지 않음)
    화면은 성공하면 "가입된 이메일이면 재설정 메일을 보냈습니다"처럼 안내한다.
    """
    email = (email or "").strip()
    if not email:
        raise AuthError("이메일을 입력해 주세요.")

    try:
        response = post(
            RESET_URL,
            params={"key": api_key or get_api_key()},
            json={"requestType": "PASSWORD_RESET", "email": email},
            timeout=timeout,
        )
        if response.status_code == 200:
            return
        data = response.json()
    except (requests.RequestException, ValueError):
        raise AuthError("인증 서버에 연결할 수 없습니다. 잠시 후 다시 시도하세요.")

    error = data.get("error", {}) if isinstance(data, dict) else {}
    code = str(error.get("message", "") if isinstance(error, dict) else "").split(" : ")[0]
    if code in _SILENT_RESET_ERRORS:
        return
    raise AuthError(RESET_ERROR_MESSAGES.get(code, "재설정 메일을 보내지 못했습니다. 잠시 후 다시 시도하세요."))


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
