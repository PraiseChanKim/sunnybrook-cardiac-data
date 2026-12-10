"""AI 분할 결과에 대한 LLM 참고 의견 요청 (Google AI Studio, Interactions API).

교육용 참고 의견이며 진단에 쓰지 않는다. **보내는 것은 앱이 계산한 수치뿐이다.**
영상은 보내지 않는다. 지금은 공개 데이터(CC0)라 보낼 수 있지만, 실제 병원의 비공개 영상은
외부 서비스로 보낼 수 없으므로 처음부터 그런 시스템을 기준으로 설계한다.

LLM은 수치를 설명하고 "이 수치라면 ~일 수 있다"는 가능성까지만 말한다. 판정(정상 여부,
질병, AI가 정확한지, 검토를 끝내도 되는지)은 하지 않는다. 겹침 구분(high/medium/low)도
LLM이 아니라 앱이 Dice 기준값으로 정해 수치에 담아 보낸다.
"""

from __future__ import annotations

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
MAX_ITEMS = 3  # possibilities, check_points 최대 개수

STRUCTURES = ("lv_cavity", "lv_myocardium", "rv_cavity")
# 판정처럼 읽히는 말. 응답에 있으면 형식 오류로 보고 다시 요청한다 ("비정상"은 "정상"에 걸린다)
JUDGMENT_WORDS = (
    "진단", "질환", "질병", "정상", "양호", "우수", "불량",
    "정확하", "확실", "틀림없", "명백", "신뢰할 수",
)
# 가능성 문장에 꼭 들어가야 하는 말 (단정 대신 가능성으로)
HEDGES = ("수 있", "가능성", "생각할 수")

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
                    "explanation": {"type": "string"},
                },
                "required": ["name", "explanation"],
            },
        },
        "possibilities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "statement": {"type": "string"},
                    "basis": {"type": "string"},
                },
                "required": ["statement", "basis"],
            },
        },
        "check_points": {"type": "array", "items": {"type": "string"}},
        "limitations": {"type": "string"},
    },
    "required": ["summary", "structures", "possibilities", "check_points", "limitations"],
}

# 요청 문구. 영상 없이 수치만 보고, 설명과 가능성까지만 말하게 한다.
DEFAULT_INSTRUCTION = (
    "아래 JSON은 심장 cine MRI 한 프레임에서 AI 분할 결과를 전문가 윤곽과 비교해 앱이 계산한 "
    "수치입니다. 영상은 보내지 않았습니다. 당신은 영상을 보지 못하며 수치만으로 설명합니다. "
    "교육용 참고 설명이며 한국어로 답하세요.\n\n"
    "[수치 안내]\n"
    "- structures: 부위별 수치. lv_cavity=좌심실 내강, lv_myocardium=좌심실 심근, "
    "rv_cavity=우심실 내강. expert_available이 false면 전문가 윤곽이 없어 AI 면적만 있습니다.\n"
    "- dice, iou: AI와 전문가 영역의 겹침 정도(0~1). overlap(high/medium/low/none)은 앱이 Dice "
    "기준값(0.85 이상 high, 0.70 미만 low)으로 정한 구분이니 다시 정하지 말고 그대로 쓰세요.\n"
    "- area_difference = AI 면적 - 전문가 면적, area_error_percent는 그 절대 비율(%).\n"
    "- false_positive = AI에만 칠해진 면적, false_negative = 전문가 윤곽에만 있는 면적, "
    "true_positive = 겹친 면적. _px는 픽셀, _mm2는 제곱밀리미터.\n"
    "- frame: 단면 번호(1이 심장 위쪽)와 개수, 위상 번호와 개수, phase_label(ED=확장기말, "
    "ES=수축기말)이 있으면 함께 줍니다.\n"
    "- case_validation: 같은 케이스의 다른 프레임까지 비교한 요약(있을 때만).\n\n"
    "[규칙]\n"
    "1. 주어진 수치만 인용하고, 새로 계산하거나 없는 수치를 지어내지 마세요.\n"
    "2. 영상을 보지 않았으므로 모양·위치·해부 구조를 본 것처럼 쓰지 마세요.\n"
    "3. 판정하지 마세요. 정상/비정상, 질병이나 진단, 'AI가 정확하다·양호하다·신뢰할 수 있다', "
    "검토를 끝내도 된다는 말을 쓰지 않습니다.\n"
    "4. 해석은 가능성으로만 씁니다. 예: '이 정도 수치라면 ~를 생각할 수 있습니다', "
    "'~일 수 있습니다'. possibilities의 statement마다 근거 수치를 basis에 '항목=값' 형태로 적으세요.\n"
    "5. 가능성은 분할 결과와 비교 방법에 관한 것만 씁니다. 예: AI가 전문가보다 넓게(좁게) "
    "칠했을 수 있음, 면적이 작아 Dice가 크게 흔들릴 수 있음, 심장 위쪽 단면이라 경계 판단이 "
    "갈렸을 수 있음. 환자 상태에 관한 가능성은 쓰지 마세요.\n"
    "6. check_points는 검토자가 영상에서 직접 확인해 볼 항목입니다.\n"
    "7. summary는 2문장 이내, explanation은 부위마다 1~2문장, possibilities와 check_points는 "
    "각각 3개 이내. structures에는 수치가 주어진 부위만 넣으세요."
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


def validate_opinion(data, metrics: dict | None = None) -> dict:
    """응답 JSON을 검사하고 약속한 항목만 담아 돌려준다.

    판정하는 말이 있거나, 가능성을 단정으로 쓰거나, 수치에 없는 부위를 말하면 형식 오류다.
    """
    if not isinstance(data, dict):
        raise _FormatError("최상위 값이 JSON 객체가 아닙니다.")

    def text(source: dict, key: str) -> str:
        value = source.get(key)
        if not isinstance(value, str) or not value.strip():
            raise _FormatError(f"'{key}'는 비어 있지 않은 문자열이어야 합니다.")
        return value.strip()

    def items(key: str) -> list:
        value = data.get(key)
        if not isinstance(value, list):
            raise _FormatError(f"'{key}'는 배열이어야 합니다.")
        return value

    allowed = set((metrics or {}).get("structures", {})) or set(STRUCTURES)
    checked = []
    for item in items("structures"):
        if not isinstance(item, dict):
            raise _FormatError("'structures'의 항목은 객체여야 합니다.")
        if item.get("name") not in allowed:
            raise _FormatError(f"'name'은 {', '.join(sorted(allowed))} 중 하나여야 합니다.")
        checked.append({"name": item["name"], "explanation": text(item, "explanation")})
    names = [item["name"] for item in checked]
    if len(names) != len(set(names)):
        raise _FormatError("'structures'에 같은 'name'이 두 번 있습니다.")

    possibilities = []
    for item in items("possibilities"):
        if not isinstance(item, dict):
            raise _FormatError("'possibilities'의 항목은 객체여야 합니다.")
        statement = text(item, "statement")
        if not any(hedge in statement for hedge in HEDGES):
            raise _FormatError(
                "'possibilities'의 statement는 '~일 수 있습니다'처럼 가능성으로 써야 합니다."
            )
        possibilities.append({"statement": statement, "basis": text(item, "basis")})
    if len(possibilities) > MAX_ITEMS:
        raise _FormatError(f"'possibilities'는 {MAX_ITEMS}개 이내여야 합니다.")

    check_points = items("check_points")
    if not all(isinstance(point, str) for point in check_points):
        raise _FormatError("'check_points'는 문자열 배열이어야 합니다.")
    check_points = [point.strip() for point in check_points if point.strip()][:MAX_ITEMS]

    opinion = {
        "summary": text(data, "summary"),
        "structures": checked,
        "possibilities": possibilities,
        "check_points": check_points,
        "limitations": text(data, "limitations"),
    }
    found = sorted(
        {word for word in JUDGMENT_WORDS if word in json.dumps(opinion, ensure_ascii=False)}
    )
    if found:
        raise _FormatError(
            f"판정하는 표현({', '.join(found)})은 쓰지 마세요. 수치 설명과 가능성까지만 씁니다."
        )
    return opinion


def _parse_response(body, metrics: dict | None = None) -> dict:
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
    return validate_opinion(data, metrics)


def _build_input(metrics: dict, instruction: str) -> list[dict]:
    """요청 내용: 요청 문구 + 수치(JSON) 텍스트 하나. 영상은 넣지 않는다."""
    if not isinstance(metrics, dict) or not metrics.get("structures"):
        raise LLMError("보낼 수치가 없습니다.")
    numbers = json.dumps(metrics, ensure_ascii=False, allow_nan=False)
    return [{"type": "text", "text": f"{instruction}\n\n수치: {numbers}"}]


def request_opinion(
    metrics: dict,
    *,
    instruction: str = DEFAULT_INSTRUCTION,
    config: LLMConfig | None = None,
    post=requests.post,
    sleep=time.sleep,
    now: datetime | None = None,
) -> dict:
    """수치를 보내 참고 의견을 받는다. 영상은 보내지 않는다.

    metrics: {"structures": comparison.compare_masks 결과, "frame": ..., "case_validation": ...}
             JSON으로 바꿀 수 있어야 한다 (NaN 불가)
    반환: {"opinion", "model", "instruction", "metrics", "attempts", "requested_at"}

    형식 오류, 연결 실패, 호출 한도 초과, 서버 오류는 MAX_ATTEMPTS번까지 다시 부른다.
    키나 요청이 잘못된 경우는 다시 부르지 않는다.
    """
    config = config or load_config()
    parts = _build_input(metrics, instruction)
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
                    opinion = _parse_response(response.json(), metrics)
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
