import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from google.api_core.exceptions import AlreadyExists, ServiceUnavailable

from src.backend import cases, firebase_client, users
from src.backend.cases import CaseError
from src.backend.users import ADMIN, REGISTRAR, REVIEWER, PermissionDenied

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


class FakeSnapshot:
    def __init__(self, data):
        self.exists = data is not None
        self._data = data

    def to_dict(self):
        return None if self._data is None else dict(self._data)


class FakeRef:
    def __init__(self, docs, doc_id, error=None):
        self.docs = docs
        self.doc_id = doc_id
        self.error = error

    def get(self):
        return FakeSnapshot(self.docs.get(self.doc_id))

    def create(self, data):
        if self.error:
            raise self.error
        if self.doc_id in self.docs:
            raise AlreadyExists("exists")
        self.docs[self.doc_id] = dict(data)


class FakeCollection:
    def __init__(self, docs, error=None, filters=()):
        self.docs = docs
        self.error = error
        self.filters = filters

    def document(self, doc_id):
        return FakeRef(self.docs, doc_id, self.error)

    def where(self, *, filter):
        assert filter.op_string == "=="
        added = (filter.field_path, filter.value)
        return FakeCollection(self.docs, self.error, self.filters + (added,))

    def stream(self):
        return [
            FakeSnapshot(data)
            for data in self.docs.values()
            if all(data.get(field) == value for field, value in self.filters)
        ]


class FakeDB:
    def __init__(self, save_error=None):
        self.save_error = save_error
        self.data = {
            users.USERS_COLLECTION: {
                "boss": {"role": ADMIN},
                "reg": {"role": REGISTRAR},
                "rev": {"role": REVIEWER},
            },
            cases.CASES_COLLECTION: {},
        }

    def collection(self, name):
        error = self.save_error if name == cases.CASES_COLLECTION else None
        return FakeCollection(self.data[name], error)

    @property
    def cases(self):
        return self.data[cases.CASES_COLLECTION]


def make_db():
    """ID 순서와 다르게 저장된 케이스 3개. SC-N-02만 'rev'에게 배정되어 있다."""
    db = FakeDB()
    for case_id, exam_type, status, assignee in (
        ("SC-N-02", "cine MRI", cases.ASSIGNED, "rev"),
        ("SC-HF-I-01", "cine MRI", cases.RECEIVED, None),
        ("SC-HYP-01", "Delayed Enhancement", cases.ASSIGNED, "other"),
    ):
        db.cases[case_id] = {
            "case_id": case_id,
            "exam_type": exam_type,
            "status": status,
            "assignee": assignee,
        }
    return db


def ids(found):
    return [case["case_id"] for case in found]


def test_status_names_match_review_rules():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "personal" / "yu"))
    try:
        import review_status
    finally:
        sys.path.pop(0)
    assert set(cases.STATUSES) == set(review_status.STATUS_LABELS)


@pytest.mark.parametrize("actor", ["reg", "boss"])
def test_register_saves_received_case(actor):
    db = FakeDB()
    saved = cases.register_case(actor, " SC-HF-I-01 ", " cine MRI ", db=db, now=NOW)
    assert saved == db.cases["SC-HF-I-01"]
    assert saved == {
        "case_id": "SC-HF-I-01",
        "exam_type": "cine MRI",
        "status": "received",
        "assignee": None,
        "created_by": actor,
        "created_at": NOW.isoformat(),
        "updated_at": NOW.isoformat(),
    }


@pytest.mark.parametrize("actor", ["rev", "stranger"])
def test_register_is_denied_for_other_users(actor):
    db = FakeDB()
    with pytest.raises(PermissionDenied):
        cases.register_case(actor, "SC-N-02", "cine MRI", db=db)
    assert db.cases == {}


def test_register_does_not_overwrite_existing_case():
    db = make_db()
    before = dict(db.cases["SC-N-02"])
    with pytest.raises(CaseError, match="이미 등록된"):
        cases.register_case("reg", "SC-N-02", "다른 검사", db=db)
    assert db.cases["SC-N-02"] == before


@pytest.mark.parametrize(
    "case_id", ["", "  ", None, "a/b", "..", "-abc", "케이스", "a" * 65]
)
def test_register_rejects_invalid_case_id(case_id):
    db = FakeDB()
    with pytest.raises(CaseError, match="케이스 ID"):
        cases.register_case("reg", case_id, "cine MRI", db=db)
    assert db.cases == {}


@pytest.mark.parametrize("exam_type", ["", "   ", None, "가" * 101])
def test_register_rejects_invalid_exam_type(exam_type):
    db = FakeDB()
    with pytest.raises(CaseError, match="검사 구분"):
        cases.register_case("reg", "SC-N-02", exam_type, db=db)
    assert db.cases == {}


def test_register_reports_save_failure_in_korean():
    db = FakeDB(save_error=ServiceUnavailable("down"))
    with pytest.raises(CaseError, match="저장하지 못했습니다"):
        cases.register_case("reg", "SC-N-02", "cine MRI", db=db)


@pytest.mark.parametrize("actor", ["reg", "boss"])
def test_get_case_returns_any_case(actor):
    assert cases.get_case(actor, "SC-HYP-01", db=make_db())["assignee"] == "other"


def test_get_case_reports_missing_case():
    with pytest.raises(CaseError, match="찾을 수 없습니다"):
        cases.get_case("reg", "SC-NONE", db=make_db())


def test_reviewer_gets_assigned_case():
    assert cases.get_case("rev", "SC-N-02", db=make_db())["case_id"] == "SC-N-02"


@pytest.mark.parametrize("case_id", ["SC-HYP-01", "SC-HF-I-01", "SC-NONE"])
def test_reviewer_cannot_get_other_cases(case_id):
    with pytest.raises(PermissionDenied):
        cases.get_case("rev", case_id, db=make_db())


def test_unregistered_user_cannot_read():
    with pytest.raises(PermissionDenied):
        cases.get_case("stranger", "SC-N-02", db=make_db())
    with pytest.raises(PermissionDenied):
        cases.search_cases("stranger", db=make_db())


@pytest.mark.parametrize("actor", ["reg", "boss"])
def test_search_lists_all_cases_in_id_order(actor):
    found = cases.search_cases(actor, db=make_db())
    assert ids(found) == ["SC-HF-I-01", "SC-HYP-01", "SC-N-02"]


def test_reviewer_search_shows_only_assigned_cases():
    db = make_db()
    assert ids(cases.search_cases("rev", db=db)) == ["SC-N-02"]
    assert cases.search_cases("rev", keyword="HYP", db=db) == []


def add_completed(db, case_id, assignee):
    db.cases[case_id] = {
        "case_id": case_id,
        "exam_type": "cine MRI",
        "status": cases.COMPLETED,
        "assignee": assignee,
    }


def test_reviewer_gets_completed_case_of_others():
    # 검토가 끝난 케이스는 담당이 아니어도 읽을 수 있다 (docs/access-policy.md)
    db = make_db()
    add_completed(db, "SC-HF-NI-03", "other")
    assert cases.get_case("rev", "SC-HF-NI-03", db=db)["case_id"] == "SC-HF-NI-03"


def test_reviewer_search_adds_completed_cases_once():
    db = make_db()
    add_completed(db, "SC-HF-NI-03", "other")
    add_completed(db, "SC-N-03", "rev")  # 내 케이스이면서 완료: 한 번만 나와야 한다
    assert ids(cases.search_cases("rev", db=db)) == ["SC-HF-NI-03", "SC-N-02", "SC-N-03"]
    done = cases.search_cases("rev", status=cases.COMPLETED, db=db)
    assert ids(done) == ["SC-HF-NI-03", "SC-N-03"]


@pytest.mark.parametrize(
    "keyword, expected",
    [
        ("hf-i", ["SC-HF-I-01"]),
        (" enhancement ", ["SC-HYP-01"]),
        ("cine", ["SC-HF-I-01", "SC-N-02"]),
        ("없는 검색어", []),
    ],
)
def test_search_by_keyword(keyword, expected):
    assert ids(cases.search_cases("reg", keyword=keyword, db=make_db())) == expected


def test_search_by_status_and_keyword():
    db = make_db()
    assigned = cases.search_cases("reg", status=cases.ASSIGNED, db=db)
    assert ids(assigned) == ["SC-HYP-01", "SC-N-02"]
    both = cases.search_cases("reg", status=cases.ASSIGNED, keyword="cine", db=db)
    assert ids(both) == ["SC-N-02"]


def test_search_rejects_unknown_status():
    with pytest.raises(CaseError, match="상태"):
        cases.search_cases("reg", status="done", db=make_db())


@pytest.mark.skipif(
    not firebase_client.SECRETS_PATH.exists(), reason="secrets.toml 없음"
)
def test_live_register_and_search_in_firestore(monkeypatch):
    # 실제 users, cases 컬렉션을 건드리지 않도록 시험용 컬렉션을 사용한다.
    monkeypatch.setattr(users, "USERS_COLLECTION", "_pytest_users")
    monkeypatch.setattr(cases, "CASES_COLLECTION", "_pytest_cases")
    db = firebase_client.get_db()
    reviewer = db.collection(users.USERS_COLLECTION).document("pytest_case_reviewer")
    registrar = db.collection(users.USERS_COLLECTION).document("pytest_case_registrar")
    case = db.collection(cases.CASES_COLLECTION).document("PYTEST-001")
    try:
        registrar.set({"role": REGISTRAR})
        reviewer.set({"role": REVIEWER})
        case.delete()

        cases.register_case("pytest_case_registrar", "PYTEST-001", "cine MRI", db=db)
        with pytest.raises(CaseError, match="이미 등록된"):
            cases.register_case(
                "pytest_case_registrar", "PYTEST-001", "cine MRI", db=db
            )
        found = cases.search_cases("pytest_case_registrar", keyword="pytest", db=db)
        assert ids(found) == ["PYTEST-001"]

        # 배정 전에는 검토 담당자에게 보이지 않고, 배정하면 보인다.
        assert cases.search_cases("pytest_case_reviewer", db=db) == []
        case.update({"assignee": "pytest_case_reviewer"})
        assert ids(cases.search_cases("pytest_case_reviewer", db=db)) == ["PYTEST-001"]
    finally:
        case.delete()
        registrar.delete()
        reviewer.delete()
