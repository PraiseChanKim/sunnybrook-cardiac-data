"""분석 수치에 대한 LLM 참고 의견 요청 (Google AI Studio, Interactions API).

세 종류(kind)가 있다. 요청 문구와 응답 형식은 수치의 "kind"로 고른다 (없으면 AI 분할).
    ai_segmentation  AI 분할 결과 (DEFAULT_INSTRUCTION, 응답의 부위 목록은 structures)
    image_processing 영상처리 전후 ROI 비교 (IMAGE_INSTRUCTION, 응답의 항목 목록은 items)
    case_validation  케이스 성능 검증 분포 (VALIDATION_INSTRUCTION, items)
좌심실 기능(EF 등)에는 쓰지 않는다. 숫자 자체가 임상 의미를 가져 설명만 해도 진단처럼 읽힌다.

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

# 될 때까지 부른다: 아래 모델을 차례로, 모델마다 최대 MAX_ATTEMPTS번
DEFAULT_MODELS = ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite")
MAX_ATTEMPTS = 30
MAX_WAIT_SECONDS = 8  # 한도 초과·서버 오류 뒤 기다리는 시간의 상한
TIMEOUT_SECONDS = 30
MAX_ITEMS = 3  # possibilities, check_points 최대 개수

STRUCTURES = ("lv_cavity", "lv_myocardium", "rv_cavity")
# 판정처럼 읽히는 말. 응답에 있으면 형식 오류로 보고 다시 요청한다 ("비정상"은 "정상"에 걸린다)
JUDGMENT_WORDS = (
    "진단", "질환", "질병", "정상", "양호", "우수", "불량",
    "정확하", "확실", "틀림없", "명백", "신뢰할 수",
)
# 영상처리·성능 검증 탭에서 더 막는 말: 설정이나 모델을 평가·추천하는 표현
# (AI 분할 탭은 예전 응답과 같게 두려고 JUDGMENT_WORDS만 쓴다)
RECOMMENDATION_WORDS = (
    "더 낫", "더 좋", "적절", "적합", "바람직", "추천", "권장",
    "성능이 좋", "성능이 높", "성능이 낮", "성능이 부족",
)
# 가능성 문장에 꼭 들어가야 하는 말 (단정 대신 가능성으로)
HEDGES = ("수 있", "가능성", "생각할 수")

AI_SEGMENTATION = "ai_segmentation"
IMAGE_PROCESSING = "image_processing"
CASE_VALIDATION = "case_validation"
# items 형식을 쓰는 종류의 항목 이름과 화면 이름. LLM은 이 이름 중에서만 고른다.
ITEM_NAMES = {
    IMAGE_PROCESSING: {
        "mean": "평균 밝기",
        "spread": "밝기 퍼짐 (std, p5~p95)",
        "range": "최소·최대",
        "histogram": "히스토그램 모양",
    },
    CASE_VALIDATION: {
        "overall": "전체 분포",
        "position": "단면 위치별 (위·가운데·아래)",
        "phase": "ED와 ES",
        "low_frames": "기준값 아래 프레임",
    },
}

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
    fallbacks: tuple[str, ...] = ()

    @property
    def models(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.model, *self.fallbacks)))


# 영상처리·성능 검증 탭의 공통 앞부분 (personal/han/design/llm-prompts.md)
COMMON_PREFIX = (
    "아래 JSON은 심장 cine MRI에 대해 앱이 계산한 수치입니다. 영상은 보내지 않았습니다. "
    "당신은 영상을 보지 못하며 수치만으로 설명합니다. 교육용 참고 설명이며 한국어로 답하세요.\n\n"
    "[규칙]\n"
    "1. 주어진 수치만 인용하고, 새로 계산하거나 없는 수치를 지어내지 마세요.\n"
    "2. 영상을 보지 않았으므로 모양·위치·해부 구조를 본 것처럼 쓰지 마세요.\n"
    "3. 판정하지 마세요. 정상/비정상, 질병이나 진단, 'AI가 정확하다·양호하다', "
    "'어떤 설정이 더 좋다', 검토를 끝내도 된다는 말을 쓰지 않습니다.\n"
    "4. 해석은 가능성으로만 씁니다. 예: '이 정도 수치라면 ~를 생각할 수 있습니다', "
    "'~일 수 있습니다'. possibilities의 statement마다 근거 수치를 basis에 '항목=값' 형태로 적으세요.\n"
    "5. 가능성은 영상처리·분할·비교 방법에 관한 것만 씁니다. 환자 상태에 관한 가능성은 쓰지 마세요.\n"
    "6. check_points는 검토자가 영상에서 직접 확인해 볼 항목입니다. "
    "위치가 수치에 있으면(단면·위상) 함께 적으세요.\n"
    "7. summary는 2문장 이내, 설명은 항목마다 1~2문장, possibilities와 check_points는 각각 3개 이내."
)


def _items_format(kind: str) -> str:
    names = ", ".join(f"{name}={label}" for name, label in ITEM_NAMES[kind].items())
    return (
        "\n\n[답 형식]\n"
        f"- items의 name은 다음 중 하나입니다: {names}. 수치가 주어진 항목만, 같은 name은 한 번만 넣으세요.\n"
        "- summary, items[{name, explanation}], possibilities[{statement, basis}], "
        "check_points[], limitations를 채우세요."
    )


IMAGE_INSTRUCTION = (
    COMMON_PREFIX
    + "\n\n[수치 안내]\n"
    "- original은 처리 전, processed는 처리 후 같은 ROI의 밝기 통계입니다 (0~255).\n"
    "- std는 밝기가 퍼진 정도, p5·p95는 하위 5%·상위 5% 경계, histogram_16은 밝기를 "
    "16구간으로 나눈 픽셀 수입니다.\n"
    "- algorithm.params는 검토자가 고른 설정값입니다. window는 화면 표시 범위(있을 때만), "
    "frame은 단면 번호(1이 심장 위쪽)와 위상, phase_label(ED=확장기말, ES=수축기말)입니다.\n"
    "[이 탭에서 쓸 것]\n"
    "- items에는 평균, 퍼진 정도(std, p5~p95), 히스토그램 모양이 처리 전후로 어떻게 달라졌는지 씁니다.\n"
    "- possibilities는 영상처리 효과에 관한 것만: 대비가 커졌을 수 있음, 잡음이 줄었을 수 있음, "
    "밝거나 어두운 쪽 세부가 잘렸을 수 있음, 경계가 강조됐을 수 있음 등.\n"
    "- '이 설정이 적절하다·더 낫다'는 판정이므로 쓰지 않습니다."
    + _items_format(IMAGE_PROCESSING)
)

VALIDATION_INSTRUCTION = (
    COMMON_PREFIX
    + "\n\n[수치 안내]\n"
    "- frames는 전문가 윤곽이 있는 프레임(ED, ES)마다 AI와 전문가 영역을 비교한 값입니다. "
    "단면 1이 심장 위쪽입니다.\n"
    "- summary는 앱이 frames로 계산한 요약입니다. mean_dice_by_position은 단면을 "
    "위·가운데·아래로 3등분한 평균입니다.\n"
    "- frames_below_low는 Dice가 앱 기준값(0.70)보다 낮은 프레임 수입니다. 값이 null이면 "
    "그 묶음에 프레임이 없다는 뜻입니다.\n"
    "[이 탭에서 쓸 것]\n"
    "- items에는 Dice가 어디에 몰려 낮거나 높은지(위치, ED와 ES) 분포를 씁니다.\n"
    "- possibilities는 비교 방법과 분할에 관한 것만: 위쪽 단면은 경계 판단이 갈렸을 수 있음, "
    "ES는 면적이 작아 Dice가 크게 흔들릴 수 있음, 실패 프레임은 윤곽 파일 문제일 수 있음 등.\n"
    "- 'AI 모델의 성능이 좋다·부족하다'는 판정이므로 쓰지 않습니다.\n"
    "- check_points에는 다시 볼 프레임을 단면·위상으로 적습니다 (예: '단면 1 ES')."
    + _items_format(CASE_VALIDATION)
)

INSTRUCTIONS = {
    AI_SEGMENTATION: DEFAULT_INSTRUCTION,
    IMAGE_PROCESSING: IMAGE_INSTRUCTION,
    CASE_VALIDATION: VALIDATION_INSTRUCTION,
}


def kind_of(metrics) -> str:
    """수치의 종류. "kind"가 없으면 AI 분할 (예전에 저장한 수치와 같게)."""
    if isinstance(metrics, dict):
        return metrics.get("kind") or AI_SEGMENTATION
    return AI_SEGMENTATION


def instruction_for(metrics) -> str:
    """이 수치를 보낼 때 쓰는 지금 요청 문구. 저장된 의견을 고를 때도 이것과 같은지 본다."""
    kind = kind_of(metrics)
    if kind not in INSTRUCTIONS:
        raise LLMError("알 수 없는 수치 종류입니다.")
    return INSTRUCTIONS[kind]


def response_schema(kind: str) -> dict:
    """종류별 응답 형식. AI 분할은 RESPONSE_SCHEMA 그대로, 나머지는 structures 대신 items."""
    if kind == AI_SEGMENTATION:
        return RESPONSE_SCHEMA
    properties = dict(RESPONSE_SCHEMA["properties"])
    del properties["structures"]
    properties["items"] = {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "enum": list(ITEM_NAMES[kind])},
                "explanation": {"type": "string"},
            },
            "required": ["name", "explanation"],
        },
    }
    return {
        "type": "object",
        "properties": properties,
        "required": ["summary", "items", "possibilities", "check_points", "limitations"],
    }


def _allowed_items(metrics: dict | None, kind: str) -> set[str]:
    """수치에 있는 항목만 말할 수 있다."""
    allowed = set(ITEM_NAMES[kind])
    if kind == CASE_VALIDATION:
        summary = (metrics or {}).get("summary") or {}
        if summary.get("mean_dice_ed") is None and summary.get("mean_dice_es") is None:
            allowed.discard("phase")
        positions = summary.get("mean_dice_by_position") or {}
        if not any(value is not None for value in positions.values()):
            allowed.discard("position")
    return allowed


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
    models = tuple(dict.fromkeys((*DEFAULT_MODELS, model)))
    return LLMConfig(api_key, models[0], models[1:])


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

    kind = kind_of(metrics)
    if kind == AI_SEGMENTATION:
        key = "structures"
        allowed = set((metrics or {}).get("structures", {})) or set(STRUCTURES)
        banned = JUDGMENT_WORDS
    elif kind in ITEM_NAMES:
        key = "items"
        allowed = _allowed_items(metrics, kind)
        banned = JUDGMENT_WORDS + RECOMMENDATION_WORDS
    else:
        raise _FormatError("알 수 없는 수치 종류입니다.")

    checked = []
    for item in items(key):
        if not isinstance(item, dict):
            raise _FormatError(f"'{key}'의 항목은 객체여야 합니다.")
        if item.get("name") not in allowed:
            raise _FormatError(f"'name'은 {', '.join(sorted(allowed))} 중 하나여야 합니다.")
        checked.append({"name": item["name"], "explanation": text(item, "explanation")})
    names = [item["name"] for item in checked]
    if len(names) != len(set(names)):
        raise _FormatError(f"'{key}'에 같은 'name'이 두 번 있습니다.")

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
        key: checked,
        "possibilities": possibilities,
        "check_points": check_points,
        "limitations": text(data, "limitations"),
    }
    found = sorted(
        {word for word in banned if word in json.dumps(opinion, ensure_ascii=False)}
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
    required = {
        AI_SEGMENTATION: ("structures",),
        IMAGE_PROCESSING: ("original", "processed"),
        CASE_VALIDATION: ("frames", "summary"),
    }.get(kind_of(metrics))
    if (
        not isinstance(metrics, dict)
        or required is None
        or not all(metrics.get(key) for key in required)
    ):
        raise LLMError("보낼 수치가 없습니다.")
    numbers = json.dumps(metrics, ensure_ascii=False, allow_nan=False)
    return [{"type": "text", "text": f"{instruction}\n\n수치: {numbers}"}]


def request_opinion(
    metrics: dict,
    *,
    instruction: str | None = None,
    config: LLMConfig | None = None,
    post=requests.post,
    sleep=time.sleep,
    now: datetime | None = None,
) -> dict:
    """수치를 보내 참고 의견을 받는다. 영상은 보내지 않는다.

    metrics: AI 분할은 {"structures": comparison.compare_masks 결과, "frame": ..., "case_validation": ...}
             영상처리·성능 검증은 llm_payloads.image_payload / validation_payload 결과 ("kind" 포함)
             JSON으로 바꿀 수 있어야 한다 (NaN 불가)
    instruction: 생략하면 수치의 kind에 맞는 지금 요청 문구 (instruction_for)
    반환: {"opinion", "model", "instruction", "metrics", "attempts", "requested_at"}

    형식 오류, 연결 실패, 호출 한도 초과, 서버 오류가 나면 config.models를 번갈아 부르며
    모델마다 MAX_ATTEMPTS번까지 다시 부른다. 모델을 쓸 수 없으면(400, 404 등) 그 모델은 빼고,
    키가 잘못됐으면(401, 403) 다시 부르지 않는다.
    """
    if instruction is None:
        instruction = instruction_for(metrics)
    parts = _build_input(metrics, instruction)  # 보낼 수치가 없거나 종류를 모르면 여기서 멈춘다
    schema = response_schema(kind_of(metrics))
    config = config or load_config()
    failure = "의견을 만들지 못했습니다."

    # 모델을 번갈아 부른다 (3.1 lite, 3.5 lite, 3.1 lite, ...). 한 모델이 몰려 있어도 다른 모델이 바로 답할 수 있고,
    # 한 모델을 연달아 불러 분당 한도에 걸리는 것도 줄어든다. 모델마다 최대 MAX_ATTEMPTS번.
    live = list(config.models)
    tries = {model: 0 for model in live}
    feedback = {model: None for model in live}
    total = 0
    rounds = 0
    while live:
        rounds += 1
        waited_for = False  # 이번 바퀴에 기다려야 하는 실패(한도, 서버, 연결)가 있었는지
        for model in list(live):
            if tries[model] >= MAX_ATTEMPTS:
                live.remove(model)
                continue
            tries[model] += 1
            total += 1
            request_parts = parts
            if feedback[model]:
                note = f"이전 응답의 형식이 틀렸습니다: {feedback[model]} 형식을 지켜 다시 답하세요."
                request_parts = parts + [{"type": "text", "text": note}]

            try:
                response = post(
                    API_URL,
                    headers={"x-goog-api-key": config.api_key},
                    json={
                        "model": model,
                        "input": request_parts,
                        "response_format": {
                            "type": "text",
                            "mime_type": "application/json",
                            "schema": schema,
                        },
                    },
                    timeout=TIMEOUT_SECONDS,
                )
            except requests.RequestException:
                failure = "LLM 서버에 연결할 수 없습니다."
                waited_for = True
                continue
            status = response.status_code
            if status == 200:
                try:
                    opinion = _parse_response(response.json(), metrics)
                except (ValueError, _FormatError) as error:
                    feedback[model] = str(error)
                    failure = "LLM 응답이 약속한 형식이 아닙니다."
                    continue  # 형식 오류는 기다리지 않고 바로 다시 부른다.
                return {
                    "opinion": opinion,
                    "model": model,
                    "instruction": instruction,
                    "metrics": metrics,
                    "attempts": total,
                    "requested_at": (now or datetime.now(timezone.utc)).isoformat(),
                }
            if status in (401, 403):
                raise LLMError(f"LLM 요청이 거절되었습니다. (HTTP {status}) API 키를 확인하세요.")
            if status == 429:
                failure = "LLM 호출 한도를 넘었습니다. 잠시 후 다시 시도하세요."
                waited_for = True
            elif status >= 500:
                failure = "LLM 서버에 오류가 있습니다."
                waited_for = True
            else:
                # 모델을 쓸 수 없거나 요청을 받지 않는다: 같은 모델로 다시 불러도 같으니 빼고 다른 모델로 간다
                failure = f"LLM 요청이 거절되었습니다. (HTTP {status}) 모델 이름을 확인하세요."
                live.remove(model)
        live = [model for model in live if tries[model] < MAX_ATTEMPTS]
        if live and waited_for:
            sleep(min(2**rounds, MAX_WAIT_SECONDS))

    raise LLMError(f"{failure} (모델 {len(config.models)}개, 모두 {total}번 시도)")
