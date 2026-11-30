from __future__ import annotations

from datetime import datetime, timezone

from firebase_admin import firestore

from src.backend.firebase_client import get_db

# 검토 상태 규칙(review_status)의 역할 이름과 같아야 합니다.
REGISTRAR = "registrar"  # 등록 담당자: 케이스·영상 접수
REVIEWER = "reviewer"  # 검토 담당자: 처리·비교·메모
ADMIN = "admin"  # 관리 담당자: 배정·진행 현황, 역할 변경

ROLES = frozenset({REGISTRAR, REVIEWER, ADMIN})
USERS_COLLECTION = "users"


class UserError(Exception):
    """역할 처리 실패. 메시지는 화면에 그대로 보여줄 수 있는 한국어 안내."""


class PermissionDenied(UserError):
    pass


def _user_ref(db, uid: str):
    if not isinstance(uid, str) or not uid.strip() or "/" in uid:
        raise UserError("사용자 ID가 올바르지 않습니다.")
    return db.collection(USERS_COLLECTION).document(uid)


def _role_of(snapshot) -> str | None:
    if not snapshot.exists:
        return None
    role = (snapshot.to_dict() or {}).get("role")
    return role if isinstance(role, str) and role in ROLES else None


def _check_allowed(role: str | None, allowed) -> str:
    if role is None or role not in allowed:
        raise PermissionDenied("이 작업을 할 권한이 없습니다.")
    return role


def get_role(uid: str, *, db=None) -> str | None:
    """저장된 역할을 돌려준다. 미등록 사용자나 잘못된 값은 None."""
    db = db if db is not None else get_db()
    return _role_of(_user_ref(db, uid).get())


def require_role(uid: str, *allowed: str, db=None) -> str:
    """데이터를 읽거나 바꾸기 전에 호출한다. 허용된 역할이 아니면 PermissionDenied."""
    return _check_allowed(get_role(uid, db=db), allowed)


def set_role(
    actor_uid: str,
    target_uid: str,
    role: str,
    *,
    db=None,
    transactional=firestore.transactional,
    now: datetime | None = None,
) -> None:
    """관리자(actor)가 다른 사용자(target)의 역할을 저장한다."""
    if not isinstance(role, str) or role not in ROLES:
        raise UserError("알 수 없는 역할입니다.")

    db = db if db is not None else get_db()
    actor_ref = _user_ref(db, actor_uid)
    target_ref = _user_ref(db, target_uid)

    # 관리자가 스스로 권한을 내려 관리자가 없어지는 상황을 막는다.
    if actor_uid == target_uid:
        raise UserError("자신의 역할은 바꿀 수 없습니다.")

    def change(transaction):
        # 권한 확인과 저장을 한 트랜잭션에 묶어, 그 사이에 권한이 바뀌는 경우를 막는다.
        actor = actor_ref.get(transaction=transaction)
        _check_allowed(_role_of(actor), {ADMIN})
        transaction.set(
            target_ref,
            {
                "role": role,
                "updated_by": actor_uid,
                "updated_at": (now or datetime.now(timezone.utc)).isoformat(),
            },
            merge=True,
        )

    transactional(change)(db.transaction())
