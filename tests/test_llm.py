import json

import pytest
import requests

from src.backend import llm
from src.backend.llm import LLMConfig, LLMError

CONFIG = LLMConfig(api_key="test-key", model="test-model")
PNG = b"\x89PNG\r\n\x1a\nfake"
IMAGES = [("원본", PNG)]

OPINION = {
    "summary": "두 결과가 대체로 비슷합니다.",
    "structures": [{"name": "lv_cavity", "agreement": "good", "comment": "경계가 유사"}],
    "check_points": ["심첨부 단면 확인"],
    "limitations": "한 장만 비교했습니다.",
}


class FakeResponse:
    def __init__(self, status_code=200, body=None):
        self.status_code = status_code
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


def ok(opinion=OPINION, text=None, status="completed"):
    text = json.dumps(opinion, ensure_ascii=False) if text is None else text
    step = {"type": "model_output", "content": [{"type": "text", "text": text}]}
    return FakeResponse(body={"status": status, "steps": [{"type": "thought"}, step]})


class FakePost:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def ask(post, waits=None, **kwargs):
    waits = [] if waits is None else waits
    kwargs.setdefault("images", IMAGES)
    kwargs.setdefault("metrics", {"lv_cavity": {"expert_available": True, "dice": 0.9}})
    return llm.request_opinion(config=CONFIG, post=post, sleep=waits.append, **kwargs)


def test_success_returns_opinion_and_sends_key_in_header():
    post = FakePost(ok())
    result = ask(post)

    assert result["opinion"] == OPINION
    assert result["model"] == "test-model"
    assert result["attempts"] == 1
    url, kwargs = post.calls[0]
    assert url == llm.API_URL and "test-key" not in url
    assert kwargs["headers"] == {"x-goog-api-key": "test-key"}
    assert kwargs["json"]["response_format"]["mime_type"] == "application/json"
    assert [p["type"] for p in kwargs["json"]["input"]] == ["text", "text", "image"]


@pytest.mark.parametrize(
    "bad",
    [
        ok(text="JSON이 아닌 답"),
        ok(opinion={"summary": "항목 부족"}),
        ok(opinion={**OPINION, "structures": [{"name": "aorta"}]}),
        ok(opinion={**OPINION, "structures": OPINION["structures"] * 2}),
        ok(status="incomplete"),
        FakeResponse(body=None),
    ],
)
def test_bad_format_is_retried_with_feedback(bad):
    post = FakePost(bad, ok())
    waits = []
    result = ask(post, waits)

    assert result["attempts"] == 2
    assert waits == []
    assert "형식이 틀렸습니다" in post.calls[1][1]["json"]["input"][-1]["text"]


def test_structure_without_expert_is_always_unknown():
    metrics = {"lv_cavity": {"expert_available": False, "ai_area_px": 10}}
    result = ask(FakePost(ok()), metrics=metrics)  # 모델은 good이라고 답함
    assert result["opinion"]["structures"][0]["agreement"] == "unknown"


def test_bad_format_gives_up_after_max_attempts():
    post = FakePost(*[ok(text="x")] * llm.MAX_ATTEMPTS)
    with pytest.raises(LLMError, match="형식"):
        ask(post)
    assert len(post.calls) == llm.MAX_ATTEMPTS


@pytest.mark.parametrize(
    "failure",
    [FakeResponse(429), FakeResponse(503), requests.ConnectionError("down")],
)
def test_temporary_failure_waits_and_retries(failure):
    waits = []
    result = ask(FakePost(failure, failure, ok()), waits)
    assert result["attempts"] == 3
    assert waits == [2, 4]


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_rejected_request_is_not_retried(status):
    post = FakePost(FakeResponse(status))
    with pytest.raises(LLMError, match=str(status)) as error:
        ask(post)
    assert len(post.calls) == 1
    assert "test-key" not in str(error.value)


@pytest.mark.parametrize("images", [[], [("DICOM", b"DICM....")]])
def test_only_png_images_are_sent(images):
    post = FakePost()
    with pytest.raises(LLMError):
        ask(post, images=images)
    assert post.calls == []


def test_load_config_reads_gemini_section(monkeypatch, tmp_path):
    path = tmp_path / "secrets.toml"
    path.write_text('[gemini]\napi_key = "k"\nmodel = "m"\n', encoding="utf-8")
    monkeypatch.setattr(llm, "SECRETS_PATH", path)
    monkeypatch.setattr("streamlit.secrets", {})
    assert llm.load_config() == LLMConfig("k", "m")


@pytest.mark.parametrize(
    "content", ['[gemini]\napi_key = ""\nmodel = "m"\n', "[firebase]\n", "api_key = x"]
)
def test_load_config_rejects_missing_or_broken_settings(monkeypatch, tmp_path, content):
    path = tmp_path / "secrets.toml"
    path.write_text(content, encoding="utf-8")
    monkeypatch.setattr(llm, "SECRETS_PATH", path)
    monkeypatch.setattr("streamlit.secrets", {})
    with pytest.raises(LLMError):
        llm.load_config()
