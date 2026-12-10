import pytest
import requests

from src.backend import auth
from src.backend.auth import AuthError


class FakeResponse:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


def fake_post(status_code, body):
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse(status_code, body)

    post.calls = calls
    return post


OK_BODY = {
    "localId": "uid-1",
    "email": "a@test.com",
    "idToken": "id-token",
    "refreshToken": "refresh-token",
}


def error_body(code):
    return {"error": {"code": 400, "message": code}}


def test_sign_in_success_returns_user():
    post = fake_post(200, OK_BODY)
    user = auth.sign_in(" a@test.com ", "pw", api_key="k", post=post)
    assert user.uid == "uid-1"
    assert user.email == "a@test.com"
    assert post.calls[0][1]["json"]["email"] == "a@test.com"
    assert post.calls[0][1]["params"] == {"key": "k"}


@pytest.mark.parametrize("email,password", [("", "pw"), ("a@test.com", ""), ("  ", "pw")])
def test_sign_in_rejects_empty_input(email, password):
    post = fake_post(200, OK_BODY)
    with pytest.raises(AuthError, match="입력"):
        auth.sign_in(email, password, api_key="k", post=post)
    assert post.calls == []


@pytest.mark.parametrize(
    "code,expected",
    [
        ("INVALID_LOGIN_CREDENTIALS", "올바르지 않습니다"),
        ("EMAIL_NOT_FOUND", "올바르지 않습니다"),
        ("INVALID_PASSWORD", "올바르지 않습니다"),
        ("USER_DISABLED", "비활성화"),
        ("TOO_MANY_ATTEMPTS_TRY_LATER : Access to this account...", "너무 많습니다"),
        ("SOMETHING_ELSE", "실패"),
    ],
)
def test_sign_in_maps_firebase_errors_to_korean(code, expected):
    post = fake_post(400, error_body(code))
    with pytest.raises(AuthError, match=expected):
        auth.sign_in("a@test.com", "pw", api_key="k", post=post)


def test_sign_in_network_error():
    def post(url, **kwargs):
        raise requests.ConnectionError()

    with pytest.raises(AuthError, match="연결"):
        auth.sign_in("a@test.com", "pw", api_key="k", post=post)


def test_login_stores_user_and_logout_clears_it():
    state = {}
    assert auth.current_user(state) is None

    user = auth.login("a@test.com", "pw", state, api_key="k", post=fake_post(200, OK_BODY))
    assert auth.current_user(state) == user

    auth.logout(state)
    assert auth.current_user(state) is None


def test_failed_login_keeps_session_empty():
    state = {}
    with pytest.raises(AuthError):
        auth.login(
            "a@test.com", "bad", state, api_key="k",
            post=fake_post(400, error_body("INVALID_LOGIN_CREDENTIALS")),
        )
    assert auth.current_user(state) is None


def test_logout_without_login_is_safe():
    auth.logout({})


# ── 비밀번호 재설정 메일 (send_password_reset) ──

def test_password_reset_sends_request():
    post = fake_post(200, {"email": "a@test.com"})
    assert auth.send_password_reset(" a@test.com ", api_key="k", post=post, timeout=3) is None
    url, kwargs = post.calls[0]
    assert url == auth.RESET_URL
    assert kwargs["params"] == {"key": "k"}
    assert kwargs["json"] == {"requestType": "PASSWORD_RESET", "email": "a@test.com"}
    assert kwargs["timeout"] == 3


@pytest.mark.parametrize("email", ["", "   ", None])
def test_password_reset_rejects_empty_email(email):
    post = fake_post(200, {})
    with pytest.raises(AuthError, match="입력"):
        auth.send_password_reset(email, api_key="k", post=post)
    assert post.calls == []


def test_password_reset_unknown_email_looks_like_success():
    # 가입 여부를 알려 주지 않는다
    post = fake_post(400, error_body("EMAIL_NOT_FOUND"))
    assert auth.send_password_reset("nobody@test.com", api_key="k", post=post) is None


@pytest.mark.parametrize(
    "code,expected",
    [
        ("TOO_MANY_ATTEMPTS_TRY_LATER : Too many requests", "너무 많습니다"),
        ("INVALID_EMAIL", "형식"),
        ("SOMETHING_ELSE", "보내지 못했습니다"),
    ],
)
def test_password_reset_maps_errors_to_korean(code, expected):
    with pytest.raises(AuthError, match=expected):
        auth.send_password_reset("a@test.com", api_key="k", post=fake_post(400, error_body(code)))


@pytest.mark.parametrize("body", [{}, {"error": "text"}, ["odd"]])
def test_password_reset_unexpected_error_body_is_generic(body):
    with pytest.raises(AuthError, match="보내지 못했습니다"):
        auth.send_password_reset("a@test.com", api_key="k", post=fake_post(500, body))


def test_password_reset_network_error():
    def post(url, **kwargs):
        raise requests.Timeout()

    with pytest.raises(AuthError, match="연결"):
        auth.send_password_reset("a@test.com", api_key="k", post=post)


def test_password_reset_non_json_error_response():
    class BadJson(FakeResponse):
        def json(self):
            raise ValueError("not json")

    with pytest.raises(AuthError, match="연결"):
        auth.send_password_reset("a@test.com", api_key="k", post=lambda url, **kw: BadJson(502, None))
