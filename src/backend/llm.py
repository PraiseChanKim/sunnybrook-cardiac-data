"""AI 분할 결과에 대한 LLM 참고 의견 요청 (Google AI Studio, Interactions API).

교육용 참고 의견이며 진단에 쓰지 않는다. 보내는 것은 PNG 영상과 수치뿐이다.
"""

from __future__ import annotations

import base64
import json
import time
import tomllib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import requests

SECRETS_PATH = Path(__file__).resolve().parents[2] / ".streamlit" / "secrets.toml"
API_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"

MAX_ATTEMPTS = 3
TIMEOUT_SECONDS = 30
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 요청 전체 제한(20MB)보다 작게 둔다 (base64로 늘어남)
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

STRUCTURES = ("lv_cavity", "lv_myocardium", "rv_cavity")
AGREEMENTS = ("good", "partial", "poor", "unknown")

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "structures": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "enum": list(STRUCTURES)},
                    "agreement": {"type": "string", "enum": list(AGREEMENTS)},
                    "comment": {"type": "string"},
                },
                "required": ["name", "agreement", "comment"],
            },
        },
        "check_points": {"type": "array", "items": {"type": "string"}},
        "limitations": {"type": "string"},
    },
    "required": ["summary", "structures", "check_points", "limitations"],
}

# 요청 문구는 초안이다. 팀에서 물을 내용을 정하면 바꾼다.
DEFAULT_INSTRUCTION = (
    "심장 MRI 한 장에 대한 AI 분할 결과의 영상과 수치입니다. 일부 부위는 전문가가 그린 "
    "윤곽(비교 기준)이 함께 있습니다. "
    "당신의 역할은 이미 계산된 결과를 해석하고 짧은 코멘트를 남기는 것입니다. 한국어로 답하세요.\n"
    "- 직접 분할하거나 수치를 새로 계산하지 말고, 주어진 수치만 인용하세요.\n"
    "- expert_available이 true인 부위: AI가 전문가보다 넓게 또는 좁게 잡았는지, 차이가 한쪽에 "
    "몰려 있는지, 겹친 영상에서 어느 위치가 다른지 설명하세요.\n"
    "- expert_available이 false인 부위: 비교 기준이 없으므로 맞고 틀림을 말하지 말고, AI가 칠한 "
    "위치와 모양만 설명하며 agreement는 unknown으로 두세요. '잘', '정확히', '적절히'처럼 "
    "품질을 평가하는 표현을 쓰지 마세요.\n"
    "- summary는 2문장 이내, comment는 부위마다 1~2문장, check_points는 3개 이내로 쓰세요. "
    "check_points는 검토자가 영상에서 실제로 살펴볼 위치나 항목입니다.\n"
    "- 수치가 주어진 부위만 structures에 넣으세요.\n"
    "- 질병이나 정상 여부는 판단하지 말고, 영상에서 확인할 수 없는 것은 추측하지 마세요."
)


class LLMError(Exception):
    """의견 생성 실패. 메시지는 화면에 그대로 보여줄 수 있는 한국어 안내."""


class _FormatError(Exception):
    """응답이 약속한 형식이 아님. 메시지는 재요청 때 모델에게 알려준다."""


@dataclass(frozen=True)
class LLMConfig:
    api_key: str
    model: str


def load_config() -> LLMConfig:
    section = None
    try:
        import streamlit as st

        if "gemini" in st.secrets:
            section = dict(st.secrets["gemini"])
    except Exception:
        pass

    if section is None:
        try:
            with SECRETS_PATH.open("rb") as f:
                section = tomllib.load(f).get("gemini")
        except (OSError, tomllib.TOMLDecodeError) as error:
            raise LLMError("secrets.toml 파일을 읽을 수 없습니다.") from error

    section = section or {}
    api_key = str(section.get("api_key", "")).strip()
    model = str(section.get("model", "")).strip()
    if not api_key or not model:
        raise LLMError("secrets.toml의 [gemini] api_key와 model을 채워 주세요.")
    return LLMConfig(api_key, model)


def validate_opinion(data) -> dict:
    """응답 JSON을 검사하고 약속한 항목만 담아 돌려준다."""
    if not isinstance(data, dict):
        raise _FormatError("최상위 값이 JSON 객체가 아닙니다.")

    def text(source: dict, key: str) -> str:
        value = source.get(key)
        if not isinstance(value, str) or not value.strip():
            raise _FormatError(f"'{key}'는 비어 있지 않은 문자열이어야 합니다.")
        return value.strip()

    structures = data.get("structures")
    if not isinstance(structures, list):
        raise _FormatError("'structures'는 배열이어야 합니다.")
    checked = []
    for item in structures:
        if not isinstance(item, dict):
            raise _FormatError("'structures'의 항목은 객체여야 합니다.")
        if item.get("name") not in STRUCTURES:
            raise _FormatError(f"'name'은 {', '.join(STRUCTURES)} 중 하나여야 합니다.")
        if item.get("agreement") not in AGREEMENTS:
            raise _FormatError(
                f"'agreement'는 {', '.join(AGREEMENTS)} 중 하나여야 합니다."
            )
        checked.append(
            {
                "name": item["name"],
                "agreement": item["agreement"],
                "comment": text(item, "comment"),
            }
        )
    names = [item["name"] for item in checked]
    if len(names) != len(set(names)):
        raise _FormatError("'structures'에 같은 'name'이 두 번 있습니다.")

    check_points = data.get("check_points")
    if not isinstance(check_points, list) or not all(
        isinstance(point, str) for point in check_points
    ):
        raise _FormatError("'check_points'는 문자열 배열이어야 합니다.")

    return {
        "summary": text(data, "summary"),
        "structures": checked,
        "check_points": [point.strip() for point in check_points if point.strip()],
        "limitations": text(data, "limitations"),
    }


def _parse_response(body) -> dict:
    if not isinstance(body, dict) or body.get("status") != "completed":
        raise _FormatError("응답이 끝까지 생성되지 않았습니다.")
    try:
        output = [s for s in body["steps"] if s.get("type") == "model_output"][-1]
        raw = "".join(
            part["text"] for part in output["content"] if part.get("type") == "text"
        )
        data = json.loads(raw)
    except (KeyError, IndexError, TypeError, AttributeError, ValueError) as error:
        raise _FormatError("응답에서 JSON을 읽을 수 없습니다.") from error
    return validate_opinion(data)


def _mark_without_expert(opinion: dict, metrics: dict) -> dict:
    """비교 기준이 없는 부위는 모델의 답과 관계없이 일치도를 unknown으로 둔다."""
    for item in opinion["structures"]:
        entry = metrics.get(item["name"])
        if not isinstance(entry, dict) or entry.get("expert_available") is False:
            item["agreement"] = "unknown"
    return opinion


def _build_input(
    images: list[tuple[str, bytes]], metrics: dict, instruction: str
) -> list[dict]:
    if not images:
        raise LLMError("보낼 영상이 없습니다.")
    if not all(data.startswith(_PNG_SIGNATURE) for _, data in images):
        raise LLMError("PNG 영상만 보낼 수 있습니다.")
    if sum(len(data) for _, data in images) > MAX_IMAGE_BYTES:
        raise LLMError("보낼 영상의 용량이 너무 큽니다.")

    numbers = json.dumps(metrics, ensure_ascii=False, allow_nan=False)
    parts = [{"type": "text", "text": f"{instruction}\n\n수치: {numbers}"}]
    for label, data in images:
        parts.append({"type": "text", "text": f"다음 영상: {label}"})
        parts.append(
            {
                "type": "image",
                "data": base64.b64encode(data).decode("ascii"),
                "mime_type": "image/png",
            }
        )
    return parts


def request_opinion(
    images: list[tuple[str, bytes]],
    metrics: dict,
    *,
    instruction: str = DEFAULT_INSTRUCTION,
    config: LLMConfig | None = None,
    post=requests.post,
    sleep=time.sleep,
    now: datetime | None = None,
) -> dict:
    """영상과 수치를 보내 참고 의견을 받는다.

    images: (설명, PNG 바이트) 목록. comparison.build_images의 결과
    metrics: JSON으로 바꿀 수 있는 수치 dict (NaN 불가)
    반환: {"opinion", "model", "instruction", "metrics", "attempts", "requested_at"}

    형식 오류, 연결 실패, 호출 한도 초과, 서버 오류는 MAX_ATTEMPTS번까지 다시 부른다.
    키나 요청이 잘못된 경우는 다시 부르지 않는다.
    """
    config = config or load_config()
    parts = _build_input(images, metrics, instruction)
    feedback = None
    failure = "의견을 만들지 못했습니다."

    for attempt in range(1, MAX_ATTEMPTS + 1):
        request_parts = parts
        if feedback:
            note = f"이전 응답의 형식이 틀렸습니다: {feedback} 형식을 지켜 다시 답하세요."
            request_parts = parts + [{"type": "text", "text": note}]

        try:
            response = post(
                API_URL,
                headers={"x-goog-api-key": config.api_key},
                json={
                    "model": config.model,
                    "input": request_parts,
                    "response_format": {
                        "type": "text",
                        "mime_type": "application/json",
                        "schema": RESPONSE_SCHEMA,
                    },
                },
                timeout=TIMEOUT_SECONDS,
            )
        except requests.RequestException:
            failure = "LLM 서버에 연결할 수 없습니다."
        else:
            status = response.status_code
            if status == 200:
                try:
                    opinion = _mark_without_expert(
                        _parse_response(response.json()), metrics
                    )
                except (ValueError, _FormatError) as error:
                    feedback = str(error)
                    failure = "LLM 응답이 약속한 형식이 아닙니다."
                    continue  # 형식 오류는 기다리지 않고 바로 다시 부른다.
                return {
                    "opinion": opinion,
                    "model": config.model,
                    "instruction": instruction,
                    "metrics": metrics,
                    "attempts": attempt,
                    "requested_at": (now or datetime.now(timezone.utc)).isoformat(),
                }
            if status == 429:
                failure = "LLM 호출 한도를 넘었습니다. 잠시 후 다시 시도하세요."
            elif status >= 500:
                failure = "LLM 서버에 오류가 있습니다."
            else:
                raise LLMError(
                    f"LLM 요청이 거절되었습니다. (HTTP {status}) API 키와 모델 이름을 확인하세요."
                )

        if attempt < MAX_ATTEMPTS:
            sleep(2**attempt)

    raise LLMError(f"{failure} ({MAX_ATTEMPTS}번 시도)")
