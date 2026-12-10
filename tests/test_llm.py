import json

import pytest
import requests

from src.backend import llm
from src.backend.llm import LLMConfig, LLMError

CONFIG = LLMConfig(api_key="test-key", model="test-model")
METRICS = {
    "structures": {"lv_cavity": {"expert_available": True, "dice": 0.9, "overlap": "high"}},
    "frame": {"slice": 1, "slice_count": 10, "phase": 1, "phase_count": 20, "phase_label": "ED"},
}

OPINION = {
    "summary": "좌심실 내강의 Dice는 0.9입니다.",
    "structures": [{"name": "lv_cavity", "explanation": "겹친 면적이 대부분입니다."}],
    "possibilities": [
        {"statement": "AI가 전문가보다 조금 좁게 칠했을 수 있습니다.", "basis": "dice=0.9"}
    ],
    "check_points": ["내강 경계"],
    "limitations": "한 프레임의 수치만 보았습니다.",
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
    kwargs.setdefault("metrics", METRICS)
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
    # 영상은 보내지 않는다: 요청 문구와 수치가 담긴 텍스트 하나뿐
    assert [p["type"] for p in kwargs["json"]["input"]] == ["text"]
    assert '"dice": 0.9' in kwargs["json"]["input"][0]["text"]


@pytest.mark.parametrize(
    "bad",
    [
        ok(text="JSON이 아닌 답"),
        ok(opinion={"summary": "항목 부족"}),
        ok(opinion={**OPINION, "structures": [{"name": "aorta"}]}),
        ok(opinion={**OPINION, "structures": OPINION["structures"] * 2}),
        # 수치에 없는 부위를 말함
        ok(opinion={**OPINION, "structures": [{"name": "rv_cavity", "explanation": "x"}]}),
        # 가능성이 아니라 단정
        ok(opinion={**OPINION, "possibilities": [{"statement": "AI가 좁게 칠했다.", "basis": "dice=0.9"}]}),
        # 판정하는 말
        ok(opinion={**OPINION, "summary": "AI 분할이 양호합니다."}),
        ok(opinion={**OPINION, "check_points": ["비정상 소견 확인"]}),
        ok(opinion={**OPINION, "possibilities": OPINION["possibilities"] * 4}),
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


def test_prompt_limits_llm_to_explanation_and_possibilities():
    text = llm.DEFAULT_INSTRUCTION
    assert "영상은 보내지 않았습니다" in text
    assert "판정하지 마세요" in text and "가능성으로만" in text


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


def test_models_take_turns_until_one_answers():
    config = LLMConfig("test-key", "a", ("b",))
    waits = []
    post = FakePost(FakeResponse(503), FakeResponse(429), FakeResponse(503), ok())
    result = llm.request_opinion(METRICS, config=config, post=post, sleep=waits.append)
    assert [c[1]["json"]["model"] for c in post.calls] == ["a", "b", "a", "b"]
    assert result["model"] == "b" and result["attempts"] == 4
    assert waits == [2]


def test_each_model_is_tried_at_most_max_attempts():
    config = LLMConfig("test-key", "a", ("b",))
    post = FakePost(*[FakeResponse(503)] * (2 * llm.MAX_ATTEMPTS))
    waits = []
    with pytest.raises(LLMError, match="60번"):
        llm.request_opinion(METRICS, config=config, post=post, sleep=waits.append)
    models = [c[1]["json"]["model"] for c in post.calls]
    assert models.count("a") == models.count("b") == llm.MAX_ATTEMPTS
    assert max(waits) <= llm.MAX_WAIT_SECONDS


def test_unavailable_model_moves_on_at_once():
    config = LLMConfig("test-key", "a", ("b",))
    post = FakePost(FakeResponse(404), ok())
    result = llm.request_opinion(METRICS, config=config, post=post, sleep=lambda s: None)
    assert result["model"] == "b" and len(post.calls) == 2


@pytest.mark.parametrize("metrics", [{}, {"structures": {}}, None])
def test_nothing_is_sent_without_metrics(metrics):
    post = FakePost()
    with pytest.raises(LLMError):
        ask(post, metrics=metrics)
    assert post.calls == []


def test_load_config_reads_gemini_section(monkeypatch, tmp_path):
    path = tmp_path / "secrets.toml"
    path.write_text('[gemini]\napi_key = "k"\nmodel = "m"\n', encoding="utf-8")
    monkeypatch.setattr(llm, "SECRETS_PATH", path)
    monkeypatch.setattr("streamlit.secrets", {})
    config = llm.load_config()
    assert config.api_key == "k"
    assert config.models == (*llm.DEFAULT_MODELS, "m")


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
