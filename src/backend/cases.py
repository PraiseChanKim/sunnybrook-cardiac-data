from __future__ import annotations

import re
from datetime import datetime, timezone

from google.api_core.exceptions import AlreadyExists, GoogleAPICallError
from google.cloud.firestore_v1.base_query import FieldFilter

from src.backend import access, users
from src.backend.firebase_client import get_db

CASES_COLLECTION = "cases"

# 검토 상태 규칙(review_status)의 상태 이름과 같아야 합니다.
RECEIVED = "received"  # 접수
ASSIGNED = "assigned"  # 배정
IN_REVIEW = "in_review"  # 검토 중
REVISION = "revision"  # 보완 요청
COMPLETED = "completed"  # 완료

STATUSES = (RECEIVED, ASSIGNED, IN_REVIEW, REVISION, COMPLETED)

MAX_EXAM_TYPE_LENGTH = 100
# 문서 ID와 data/ 아래 폴더 이름으로 함께 쓰므로 경로 문자를 허용하지 않는다.
_CASE_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")


class CaseError(Exception):
    """케이스 처리 실패. 메시지는 화면에 그대로 보여줄 수 있는 한국어 안내."""


def _check_case_id(case_id: str) -> str:
    case_id = case_id.strip() if isinstance(case_id, str) else ""
    if not _CASE_ID_PATTERN.fullmatch(case_id):
        raise CaseError(
            "케이스 ID는 영문, 숫자, '-', '_'로 64자까지 입력해야 합니다."
        )
    return case_id


def _check_exam_type(exam_type: str) -> str:
    exam_type = exam_type.strip() if isinstance(exam_type, str) else ""
    if not exam_type:
        raise CaseError("검사 구분을 입력해야 합니다.")
    if len(exam_type) > MAX_EXAM_TYPE_LENGTH:
        raise CaseError(f"검사 구분은 {MAX_EXAM_TYPE_LENGTH}자까지 쓸 수 있습니다.")
    return exam_type


def register_case(
    actor_uid: str,
    case_id: str,
    exam_type: str,
    *,
    db=None,
    now: datetime | None = None,
) -> dict:
    """새 케이스를 '접수' 상태로 저장한다. 등록 담당자와 관리자만 가능."""
    db = db if db is not None else get_db()
    users.require_role(actor_uid, users.REGISTRAR, users.ADMIN, db=db)

    case_id = _check_case_id(case_id)
    saved_at = (now or datetime.now(timezone.utc)).isoformat()
    case = {
        "case_id": case_id,
        "exam_type": _check_exam_type(exam_type),
        "status": RECEIVED,
        "assignee": None,
        "created_by": actor_uid,
        "created_at": saved_at,
        "updated_at": saved_at,
    }

    try:
        # create()는 같은 ID의 문서가 있으면 실패하므로 기존 케이스를 덮어쓰지 않는다.
        db.collection(CASES_COLLECTION).document(case_id).create(case)
    except AlreadyExists as error:
        raise CaseError("이미 등록된 케이스 ID입니다.") from error
    except GoogleAPICallError as error:
        raise CaseError("케이스를 저장하지 못했습니다. 잠시 후 다시 시도하세요.") from error
    return case


def get_case(actor_uid: str, case_id: str, *, db=None) -> dict:
    """케이스 하나를 돌려준다.

    검토 담당자는 자신에게 배정된 케이스와 완료된 케이스만 볼 수 있다 (docs/access-policy.md).
    """
    db = db if db is not None else get_db()
    role = users.require_role(actor_uid, *users.ROLES, db=db)
    case_id = _check_case_id(case_id)

    snapshot = db.collection(CASES_COLLECTION).document(case_id).get()
    case = snapshot.to_dict() if snapshot.exists else None

    if role == users.REVIEWER and not access.can_view_case(case, actor_uid, role):
        # 담당이 아닌 케이스는 있는지 여부도 알려주지 않는다.
        raise users.PermissionDenied("이 작업을 할 권한이 없습니다.")
    if case is None:
        raise CaseError("케이스를 찾을 수 없습니다.")
    return case


def search_cases(
    actor_uid: str,
    *,
    keyword: str = "",
    status: str | None = None,
    db=None,
) -> list[dict]:
    """케이스 목록을 ID 순서로 돌려준다.

    keyword: 케이스 ID나 검사 구분에 포함된 글자 (대소문자 구분 없음)
    status: 지정하면 그 상태의 케이스만
    검토 담당자에게는 자신에게 배정된 케이스와 완료된 케이스만 보인다.
    """
    db = db if db is not None else get_db()
    role = users.require_role(actor_uid, *users.ROLES, db=db)
    if status is not None and status not in STATUSES:
        raise CaseError("알 수 없는 상태입니다.")

    collection = db.collection(CASES_COLLECTION)
    if role == users.REVIEWER:
        # 배정된 케이스와 완료된 케이스를 따로 읽어 합친다. (둘 다 해당하면 한 번만)
        queries = [
            collection.where(filter=FieldFilter("assignee", "==", actor_uid)),
            collection.where(filter=FieldFilter("status", "==", COMPLETED)),
        ]
    else:
        queries = [collection]
    merged = {}
    for query in queries:
        for snapshot in query.stream():
            case = snapshot.to_dict()
            merged[case.get("case_id", "")] = case

    # Firestore는 부분 문자열 검색이 없어 읽은 뒤에 거른다. (케이스 수가 적은 교육용 범위)
    needle = (keyword or "").strip().lower()
    found = []
    for case in merged.values():
        if status is not None and case.get("status") != status:
            continue
        text = f"{case.get('case_id', '')} {case.get('exam_type', '')}".lower()
        if needle and needle not in text:
            continue
        found.append(case)
    return sorted(found, key=lambda case: case.get("case_id", ""))
