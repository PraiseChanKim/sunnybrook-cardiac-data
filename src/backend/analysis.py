"""분석 결과와 LLM 참고 의견의 저장·조회.

저장 위치 (숫자와 글만 저장하고 영상과 마스크는 저장하지 않는다)
    cases/{case_id}/analyses/{record_id}
    cases/{case_id}/analyses/{record_id}/opinions/{opinion_id}

분석 결과 dict는 검토 메모의 처리 기록(record_id, case_id, algorithm, params, frame)으로
그대로 쓸 수 있다.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime, timezone

from google.api_core.exceptions import AlreadyExists, GoogleAPICallError

from src.backend import cases, llm, users
from src.backend.firebase_client import get_db

ANALYSES_COLLECTION = "analyses"
OPINIONS_COLLECTION = "opinions"
_RECORD_ID_PATTERN = re.compile(r"analysis_[0-9a-f]{16}")


class AnalysisError(Exception):
    """분석 결과 처리 실패. 메시지는 화면에 그대로 보여줄 수 있는 한국어 안내."""


def _now_iso(now: datetime | None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat()


def _require_assignee(actor_uid: str, case_id: str, db) -> dict:
    """저장과 LLM 호출은 담당 검토자만 할 수 있다."""
    users.require_role(actor_uid, users.REVIEWER, db=db)
    case = cases.get_case(actor_uid, case_id, db=db)
    # 완료된 케이스는 다른 검토자에게도 보이지만(읽기 전용), 저장과 LLM 호출은 담당 검토자만 한다
    if case.get("assignee") != actor_uid:
        raise users.PermissionDenied("이 케이스의 담당 검토자만 분석 결과를 저장하거나 LLM 의견을 요청할 수 있습니다.")
    return case


def _analyses(db, case_id: str):
    case_ref = db.collection(cases.CASES_COLLECTION).document(case_id)
    return case_ref.collection(ANALYSES_COLLECTION)


def _record_ref(db, case_id: str, record_id: str):
    if not isinstance(record_id, str) or not _RECORD_ID_PATTERN.fullmatch(record_id):
        raise AnalysisError("분석 결과 ID가 올바르지 않습니다.")
    return _analyses(db, case_id).document(record_id)


def save_analysis(
    actor_uid: str,
    case_id: str,
    *,
    frame: int | str,
    algorithm: str,
    params: dict,
    metrics: dict,
    db=None,
    now: datetime | None = None,
) -> dict:
    """분석 결과를 저장한다. 내용이 같은 결과가 이미 있으면 그것을 돌려준다."""
    db = db if db is not None else get_db()
    case_id = _require_assignee(actor_uid, case_id, db)["case_id"]
    if not isinstance(algorithm, str) or not algorithm.strip():
        raise AnalysisError("알고리즘 이름이 필요합니다.")
    if not metrics:
        raise AnalysisError("저장할 수치가 없습니다.")

    content = {
        "case_id": case_id,
        "frame": frame,
        "algorithm": algorithm.strip(),
        "params": params,
        "metrics": metrics,
    }
    try:
        canonical = json.dumps(content, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise AnalysisError("저장할 수 없는 값이 있습니다.") from error

    record_id = "analysis_" + hashlib.sha256(canonical.encode()).hexdigest()[:16]
    record = {
        "record_id": record_id,
        **json.loads(canonical),
        "created_by": actor_uid,
        "created_at": _now_iso(now),
    }

    ref = _record_ref(db, case_id, record_id)
    try:
        ref.create(record)
    except AlreadyExists:
        return ref.get().to_dict()
    except GoogleAPICallError as error:
        raise AnalysisError("분석 결과를 저장하지 못했습니다.") from error
    return record


def list_analyses(actor_uid: str, case_id: str, *, db=None) -> list[dict]:
    """케이스의 분석 결과를 저장 시간순으로. 조회 권한은 케이스 조회와 같다."""
    db = db if db is not None else get_db()
    case_id = cases.get_case(actor_uid, case_id, db=db)["case_id"]
    found = [snapshot.to_dict() for snapshot in _analyses(db, case_id).stream()]
    return sorted(found, key=lambda record: record["created_at"])


def list_opinions(actor_uid: str, case_id: str, record_id: str, *, db=None) -> list[dict]:
    """분석 결과 하나에 대한 의견을 생성 시간순으로."""
    db = db if db is not None else get_db()
    case_id = cases.get_case(actor_uid, case_id, db=db)["case_id"]
    ref = _record_ref(db, case_id, record_id)
    found = [s.to_dict() for s in ref.collection(OPINIONS_COLLECTION).stream()]
    return sorted(found, key=lambda opinion: opinion["requested_at"])


def get_or_create_opinion(
    actor_uid: str,
    case_id: str,
    record_id: str,
    *,
    refresh: bool = False,
    db=None,
    request=llm.request_opinion,
) -> dict:
    """저장된 의견이 있으면 돌려주고, 없으면 LLM을 불러 저장한다.

    LLM에는 분석 결과에 저장된 수치만 보낸다 (영상은 보내지 않는다).

    refresh=True면 새로 만든다. 이전 의견은 인용될 수 있으므로 지우지 않는다.
    요청 문구가 바뀐 경우에도 새로 만든다. 요청 문구는 수치의 kind로 정한다 (llm.instruction_for).
    LLM 호출 실패는 llm.LLMError.
    """
    db = db if db is not None else get_db()
    case_id = _require_assignee(actor_uid, case_id, db)["case_id"]
    ref = _record_ref(db, case_id, record_id)
    snapshot = ref.get()
    if not snapshot.exists:
        raise AnalysisError("분석 결과를 찾을 수 없습니다.")

    metrics = snapshot.to_dict()["metrics"]
    # 수치 종류(영상처리·AI 분할·성능 검증)마다 요청 문구가 다르다. 지금 문구로 받은 것만 다시 쓴다.
    instruction = llm.instruction_for(metrics)
    if not refresh:
        saved = [
            opinion
            for opinion in list_opinions(actor_uid, case_id, record_id, db=db)
            if opinion.get("instruction") == instruction
        ]
        if saved:
            return saved[-1]

    result = request(metrics)
    opinion_id = f"opinion_{uuid.uuid4().hex[:12]}"
    opinion = {
        **result,
        "opinion_id": opinion_id,
        "record_id": record_id,
        "case_id": case_id,
        "requested_by": actor_uid,
    }
    try:
        ref.collection(OPINIONS_COLLECTION).document(opinion_id).create(opinion)
    except GoogleAPICallError as error:
        raise AnalysisError("LLM 의견을 저장하지 못했습니다.") from error
    return opinion
