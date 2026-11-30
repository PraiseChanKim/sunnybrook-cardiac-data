import pytest

from src.backend import firebase_client, users
from src.backend.users import (
    ADMIN,
    REGISTRAR,
    REVIEWER,
    PermissionDenied,
    UserError,
)


class FakeSnapshot:
    def __init__(self, data):
        self.exists = data is not None
        self._data = data

    def to_dict(self):
        return None if self._data is None else dict(self._data)


class FakeRef:
    def __init__(self, docs, uid):
        self.docs = docs
        self.uid = uid

    def get(self, transaction=None):
        return FakeSnapshot(self.docs.get(self.uid))


class FakeTransaction:
    def set(self, ref, data, merge=False):
        current = ref.docs.get(ref.uid, {}) if merge else {}
        ref.docs[ref.uid] = {**current, **data}


class FakeDB:
    def __init__(self):
        self.docs = {
            "boss": {"role": ADMIN},
            "reg": {"role": REGISTRAR},
            "rev": {"role": REVIEWER, "name": "검토자"},
        }

    def collection(self, name):
        assert name == users.USERS_COLLECTION
        return self

    def document(self, uid):
        return FakeRef(self.docs, uid)

    def transaction(self):
        return FakeTransaction()


def run_directly(func):
    return func


def change_role(db, actor, target, role):
    users.set_role(actor, target, role, db=db, transactional=run_directly)


def test_role_names_match_review_rules():
    assert users.ROLES == {"registrar", "reviewer", "admin"}


def test_get_role_returns_saved_role():
    assert users.get_role("rev", db=FakeDB()) == REVIEWER


def test_get_role_is_none_for_unregistered_user():
    assert users.get_role("stranger", db=FakeDB()) is None


@pytest.mark.parametrize("stored", ["", "owner", None, ["admin"]])
def test_get_role_ignores_invalid_stored_role(stored):
    db = FakeDB()
    db.docs["odd"] = {"role": stored}
    assert users.get_role("odd", db=db) is None


@pytest.mark.parametrize("uid", ["", "  ", None, "a/b"])
def test_invalid_uid_is_rejected(uid):
    with pytest.raises(UserError, match="사용자 ID"):
        users.get_role(uid, db=FakeDB())


def test_require_role_allows_listed_role():
    assert users.require_role("rev", REVIEWER, ADMIN, db=FakeDB()) == REVIEWER


@pytest.mark.parametrize("uid", ["reg", "stranger"])
def test_require_role_denies_other_users(uid):
    with pytest.raises(PermissionDenied, match="권한"):
        users.require_role(uid, REVIEWER, db=FakeDB())


def test_admin_registers_new_user():
    db = FakeDB()
    change_role(db, "boss", "newbie", REVIEWER)
    assert db.docs["newbie"]["role"] == REVIEWER
    assert db.docs["newbie"]["updated_by"] == "boss"
    assert db.docs["newbie"]["updated_at"]


def test_changing_role_keeps_other_fields():
    db = FakeDB()
    change_role(db, "boss", "rev", REGISTRAR)
    assert db.docs["rev"]["role"] == REGISTRAR
    assert db.docs["rev"]["name"] == "검토자"


@pytest.mark.parametrize("actor", ["reg", "rev", "stranger"])
def test_only_admin_can_change_role(actor):
    db = FakeDB()
    with pytest.raises(PermissionDenied):
        change_role(db, actor, "newbie", ADMIN)
    assert "newbie" not in db.docs


@pytest.mark.parametrize("role", ["", "owner", None, ["admin"]])
def test_unknown_role_is_rejected(role):
    db = FakeDB()
    with pytest.raises(UserError, match="역할"):
        change_role(db, "boss", "rev", role)
    assert db.docs["rev"]["role"] == REVIEWER


def test_admin_cannot_change_own_role():
    db = FakeDB()
    with pytest.raises(UserError, match="자신의 역할"):
        change_role(db, "boss", "boss", REVIEWER)
    assert db.docs["boss"]["role"] == ADMIN


@pytest.mark.skipif(
    not firebase_client.SECRETS_PATH.exists(), reason="secrets.toml 없음"
)
def test_live_role_change_in_firestore(monkeypatch):
    # 실제 users 컬렉션을 건드리지 않도록 시험용 컬렉션을 사용한다.
    monkeypatch.setattr(users, "USERS_COLLECTION", "_pytest_users")
    db = firebase_client.get_db()
    admin = db.collection(users.USERS_COLLECTION).document("pytest_admin")
    target = db.collection(users.USERS_COLLECTION).document("pytest_target")
    try:
        admin.set({"role": ADMIN})
        users.set_role("pytest_admin", "pytest_target", REVIEWER, db=db)
        assert users.get_role("pytest_target", db=db) == REVIEWER

        with pytest.raises(PermissionDenied):
            users.set_role("pytest_target", "pytest_admin", REGISTRAR, db=db)
        assert users.get_role("pytest_admin", db=db) == ADMIN
    finally:
        admin.delete()
        target.delete()
