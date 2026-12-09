"""사용자 목록 조회 (사용자 관리 화면용)

Firebase Authentication의 계정 목록과 Firestore users 컬렉션의 역할을 합쳐 보여준다.
역할 변경 자체는 users.set_role()이 관리자 확인과 함께 처리한다.
"""

from __future__ import annotations

from typing import Callable, Iterable

from src.backend import users


def _auth_accounts() -> Iterable[tuple[str, str]]:
    """Firebase Authentication에 등록된 (uid, email) 목록."""
    from firebase_admin import auth

    from src.backend.firebase_client import init_firebase

    init_firebase()
    for account in auth.list_users().iterate_all():
        yield account.uid, account.email or ""


def _stored_roles(db) -> dict[str, str]:
    """users 컬렉션의 uid → 역할 (잘못된 값은 제외)."""
    roles = {}
    for snapshot in db.collection(users.USERS_COLLECTION).stream():
        role = (snapshot.to_dict() or {}).get("role")
        if isinstance(role, str) and role in users.ROLES:
            roles[snapshot.id] = role
    return roles


def list_accounts(
    *,
    db=None,
    auth_accounts: Callable[[], Iterable[tuple[str, str]]] | None = None,
) -> list[dict]:
    """계정 목록 [{uid, email, role}]. 역할이 없으면 role=None. 이메일 순으로 정렬."""
    if db is None:
        from src.backend.firebase_client import get_db

        db = get_db()
    roles = _stored_roles(db)
    accounts = [
        {"uid": uid, "email": email, "role": roles.get(uid)}
        for uid, email in (auth_accounts or _auth_accounts)()
    ]
    return sorted(accounts, key=lambda a: (a["email"] or a["uid"]).lower())
