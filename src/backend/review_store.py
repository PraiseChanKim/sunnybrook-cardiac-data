"""검토 상태·메모·이력의 저장소.

Firestore 저장 위치
    cases/{case_id}                      상태(status), 담당 검토자(assignee),
                                         Guest 공개 여부(public, 담당 검토자가 정함)
    cases/{case_id}/memos/{memo_id}      검토 메모
    cases/{case_id}/history/{id}         상태 변경 이력
    profiles/{uid}                       화면에 보여줄 이름

ReviewStore가 앱에서 쓰는 저장소다. MemoryReviewStore는 Firebase 없이 확인하는
테스트와 로컬 실행에서만 쓰며, 프로그램을 끄면 기록이 사라진다.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from firebase_admin import firestore
from google.api_core.exceptions import GoogleAPICallError

from src.backend import access, users
from src.backend.cases import CASES_COLLECTION, RECEIVED
from src.backend.firebase_client import FirebaseConfigError, get_db

MEMOS_COLLECTION = "memos"
HISTORY_COLLECTION = "history"
PROFILES_COLLECTION = "profiles"
DEFAULT_EXAM_TYPE = "cine MRI"  # 등록 없이 검토 화면에서 처음 배정한 케이스의 검사 구분


class ReviewStoreError(Exception):
    """저장소 읽기·쓰기 실패. 메시지는 화면에 그대로 보여줄 수 있는 한국어 안내."""


@dataclass
class Change:
    """한 번에 함께 저장할 변경. 하나라도 실패하면 아무것도 저장하지 않는다."""

    status: str
    assignee: str | None
    memos: list = field(default_factory=list)
    history: list = field(default_factory=list)


def _state(case_id: str, data: dict | None) -> dict:
    data = data or {}
    return {
        "case_id": case_id,
        "status": data.get("status", RECEIVED),
        "assignee": data.get("assignee"),
        "public": data.get("public") is True,
    }


def _public_change(case: dict, actor_uid: str, role: str, public) -> dict:
    """공개 여부 변경을 검사하고 이력 한 줄을 돌려준다. 바꿀 수 없으면 PermissionDenied."""
    if not isinstance(public, bool):
        raise ValueError("공개 여부는 True 또는 False여야 합니다.")
    if not access.can_set_public(case, actor_uid, role):
        raise users.PermissionDenied("공개 여부는 이 케이스의 담당 검토자만 정할 수 있습니다.")
    return {
        "action": "publish" if public else "unpublish",
        "from_status": case["status"],
        "to_status": case["status"],
        "by": actor_uid,
        "role": role,
        "assignee": case["assignee"],
        "reason": "",
        "at": datetime.now(timezone.utc).isoformat(),
    }


def _memo_delete_entry(case: dict, memo: dict, actor_uid: str, role: str) -> dict:
    """메모를 지웠다는 이력 한 줄 (공개 여부 변경처럼 상태는 그대로). 어떤 메모였는지는 memo_id로만 남긴다."""
    return {
        "action": "memo_delete",
        "from_status": case["status"],
        "to_status": case["status"],
        "by": actor_uid,
        "role": role,
        "assignee": case["assignee"],
        "reason": "",
        "memo_id": memo.get("memo_id"),
        "at": datetime.now(timezone.utc).isoformat(),
    }


class ReviewStore:
    def __init__(self, db=None, *, transactional=firestore.transactional):
        self._db = db
        self._transactional = transactional

    def _client(self):
        if self._db is None:
            self._db = get_db()
        return self._db

    def _case_ref(self, case_id: str):
        return self._client().collection(CASES_COLLECTION).document(case_id)

    def _guard(self, work):
        try:
            return work()
        except (GoogleAPICallError, FirebaseConfigError) as error:
            raise ReviewStoreError(
                "검토 기록 저장소에 연결하지 못했습니다. 잠시 후 다시 시도하세요."
            ) from error

    # ── 읽기 ──
    def get_case(self, case_id: str) -> dict:
        return self._guard(
            lambda: _state(case_id, self._case_ref(case_id).get().to_dict())
        )

    def get_cases(self, case_ids: list[str]) -> list[dict]:
        def work():
            stream = self._client().collection(CASES_COLLECTION).stream()
            saved = {snapshot.id: snapshot.to_dict() for snapshot in stream}
            return [_state(case_id, saved.get(case_id)) for case_id in case_ids]

        return self._guard(work)

    def _list(self, case_id: str, name: str) -> list[dict]:
        def work():
            stream = self._case_ref(case_id).collection(name).stream()
            return sorted((s.to_dict() for s in stream), key=lambda item: item["at"])

        return self._guard(work)

    def list_memos(self, case_id: str) -> list[dict]:
        return self._list(case_id, MEMOS_COLLECTION)

    def list_history(self, case_id: str) -> list[dict]:
        return self._list(case_id, HISTORY_COLLECTION)

    def get_names(self) -> dict[str, str]:
        def work():
            stream = self._client().collection(PROFILES_COLLECTION).stream()
            return {s.id: s.to_dict().get("name", "") for s in stream}

        return self._guard(work)

    # ── 쓰기 ──
    def remember_name(self, uid: str, name: str) -> None:
        self._guard(
            lambda: self._client()
            .collection(PROFILES_COLLECTION)
            .document(uid)
            .set({"name": name})
        )

    def apply(self, case_id: str, actor_uid: str, change) -> None:
        """change(현재 케이스) -> Change 를 한 트랜잭션으로 저장한다.

        현재 상태를 트랜잭션 안에서 읽으므로, 동시에 바꾼 경우에도 규칙 검사가 유지된다.
        """

        def work():
            case_ref = self._case_ref(case_id)

            def run(transaction):
                snapshot = case_ref.get(transaction=transaction)
                current = _state(case_id, snapshot.to_dict())
                result = change(current)
                now = datetime.now(timezone.utc).isoformat()

                data = {
                    "case_id": case_id,
                    "status": result.status,
                    "assignee": result.assignee,
                    "updated_at": now,
                }
                if not snapshot.exists:
                    data.update(
                        exam_type=DEFAULT_EXAM_TYPE,
                        created_by=actor_uid,
                        created_at=now,
                    )
                changed = (result.status, result.assignee) != (
                    current["status"],
                    current["assignee"],
                )
                if changed or not snapshot.exists:
                    transaction.set(case_ref, data, merge=True)
                for memo in result.memos:
                    ref = case_ref.collection(MEMOS_COLLECTION).document(memo["memo_id"])
                    transaction.create(ref, memo)
                for entry in result.history:
                    ref = case_ref.collection(HISTORY_COLLECTION).document(
                        uuid.uuid4().hex
                    )
                    transaction.create(ref, {**entry, "case_id": case_id})

            self._transactional(run)(self._client().transaction())

        self._guard(work)

    def update_memo(self, case_id: str, memo_id: str, change) -> None:
        """change(현재 케이스, 현재 메모) -> 새 메모 를 한 트랜잭션으로 저장한다."""

        def work():
            case_ref = self._case_ref(case_id)
            memo_ref = case_ref.collection(MEMOS_COLLECTION).document(memo_id)

            def run(transaction):
                case = _state(case_id, case_ref.get(transaction=transaction).to_dict())
                memo = memo_ref.get(transaction=transaction).to_dict()
                if memo is None:
                    raise ReviewStoreError("메모를 찾을 수 없습니다.")
                transaction.set(memo_ref, change(case, memo))

            self._transactional(run)(self._client().transaction())

        self._guard(work)

    def delete_memo(self, case_id: str, memo_id: str, check, actor_uid: str | None = None,
                    role: str | None = None) -> None:
        """check(현재 케이스, 현재 메모)가 통과하면 메모를 지운다. 검사는 호출하는 쪽이 넘긴다.

        actor_uid를 주면 누가 지웠는지 이력에도 남긴다 (지운 메모는 복구되지 않으므로)."""

        def work():
            case_ref = self._case_ref(case_id)
            memo_ref = case_ref.collection(MEMOS_COLLECTION).document(memo_id)

            def run(transaction):
                case = _state(case_id, case_ref.get(transaction=transaction).to_dict())
                memo = memo_ref.get(transaction=transaction).to_dict()
                if memo is None:
                    raise ReviewStoreError("메모를 찾을 수 없습니다.")
                check(case, memo)
                transaction.delete(memo_ref)
                if actor_uid:
                    entry = _memo_delete_entry(case, memo, actor_uid, role)
                    ref = case_ref.collection(HISTORY_COLLECTION).document(uuid.uuid4().hex)
                    transaction.create(ref, {**entry, "case_id": case_id})

            self._transactional(run)(self._client().transaction())

        self._guard(work)

    def set_public(self, case_id: str, actor_uid: str, role: str, public: bool) -> None:
        """Guest 공개 여부를 정한다. 담당 검토자만 (access.can_set_public). 이력에도 남긴다."""

        def work():
            case_ref = self._case_ref(case_id)

            def run(transaction):
                case = _state(case_id, case_ref.get(transaction=transaction).to_dict())
                entry = _public_change(case, actor_uid, role, public)
                transaction.set(
                    case_ref,
                    {"public": public, "public_by": actor_uid, "public_at": entry["at"]},
                    merge=True,
                )
                ref = case_ref.collection(HISTORY_COLLECTION).document(uuid.uuid4().hex)
                transaction.create(ref, {**entry, "case_id": case_id})

            self._transactional(run)(self._client().transaction())

        self._guard(work)


class MemoryReviewStore:
    """테스트·로컬 실행 전용. ReviewStore와 같은 동작을 메모리에서 한다."""

    def __init__(self):
        self.cases: dict[str, dict] = {}
        self.memos: list[dict] = []
        self.history: list[dict] = []
        self.names: dict[str, str] = {}
        self._lock = threading.Lock()

    def get_case(self, case_id):
        return _state(case_id, self.cases.get(case_id))

    def get_cases(self, case_ids):
        return [self.get_case(case_id) for case_id in case_ids]

    def list_memos(self, case_id):
        return [dict(m) for m in self.memos if m["case_id"] == case_id]

    def list_history(self, case_id):
        return [dict(h) for h in self.history if h["case_id"] == case_id]

    def get_names(self):
        return dict(self.names)

    def remember_name(self, uid, name):
        self.names[uid] = name

    def apply(self, case_id, actor_uid, change):
        with self._lock:
            result = change(self.get_case(case_id))
            self.cases[case_id] = {
                **self.cases.get(case_id, {}),  # 공개 여부는 상태가 바뀌어도 그대로
                "case_id": case_id,
                "status": result.status,
                "assignee": result.assignee,
            }
            self.memos.extend(result.memos)
            self.history.extend({**h, "case_id": case_id} for h in result.history)

    def update_memo(self, case_id, memo_id, change):
        with self._lock:
            for index, memo in enumerate(self.memos):
                if memo["memo_id"] == memo_id and memo["case_id"] == case_id:
                    self.memos[index] = change(self.get_case(case_id), dict(memo))
                    return
            raise ReviewStoreError("메모를 찾을 수 없습니다.")

    def delete_memo(self, case_id, memo_id, check, actor_uid=None, role=None):
        with self._lock:
            for index, memo in enumerate(self.memos):
                if memo["memo_id"] == memo_id and memo["case_id"] == case_id:
                    case = self.get_case(case_id)
                    check(case, dict(memo))
                    del self.memos[index]
                    if actor_uid:
                        self.history.append({**_memo_delete_entry(case, memo, actor_uid, role), "case_id": case_id})
                    return
            raise ReviewStoreError("메모를 찾을 수 없습니다.")

    def set_public(self, case_id, actor_uid, role, public):
        with self._lock:
            case = self.get_case(case_id)
            entry = _public_change(case, actor_uid, role, public)
            self.cases[case_id] = {**self.cases.get(case_id, {}), **case, "public": public}
            self.history.append({**entry, "case_id": case_id})
