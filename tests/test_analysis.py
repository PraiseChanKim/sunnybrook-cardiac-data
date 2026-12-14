from datetime import datetime, timezone

import pytest
from google.api_core.exceptions import AlreadyExists

from src.backend import analysis, cases, llm, users
from src.backend.users import ADMIN, REVIEWER, PermissionDenied

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
METRICS = {"lv_cavity": {"dice": 0.9}}


class FakeSnapshot:
    def __init__(self, data):
        self.exists = data is not None
        self._data = data

    def to_dict(self):
        return None if self._data is None else dict(self._data)


class FakeRef:
    def __init__(self, store, path):
        self.store = store
        self.path = path

    def get(self):
        return FakeSnapshot(self.store.get(self.path))

    def create(self, data):
        if self.path in self.store:
            raise AlreadyExists("exists")
        self.store[self.path] = dict(data)

    def collection(self, name):
        return FakeCollection(self.store, f"{self.path}/{name}")


class FakeCollection:
    def __init__(self, store, path):
        self.store = store
        self.path = path

    def document(self, doc_id):
        return FakeRef(self.store, f"{self.path}/{doc_id}")

    def stream(self):
        prefix = f"{self.path}/"
        return [
            FakeSnapshot(data)
            for path, data in self.store.items()
            if path.startswith(prefix) and "/" not in path[len(prefix) :]
        ]


class FakeDB:
    def __init__(self):
        self.store = {
            f"{users.USERS_COLLECTION}/boss": {"role": ADMIN},
            f"{users.USERS_COLLECTION}/rev": {"role": REVIEWER},
            f"{users.USERS_COLLECTION}/other": {"role": REVIEWER},
            f"{cases.CASES_COLLECTION}/C1": {"case_id": "C1", "assignee": "rev"},
        }

    def collection(self, name):
        return FakeCollection(self.store, name)


class FakeLLM:
    def __init__(self):
        self.calls = []

    def __call__(self, metrics):
        self.calls.append(metrics)
        return {
            "opinion": {"summary": f"의견 {len(self.calls)}"},
            "instruction": llm.DEFAULT_INSTRUCTION,
            "requested_at": f"2026-12-09T12:00:0{len(self.calls)}+00:00",
        }


def save(db, actor="rev", **changes):
    values = {
        "frame": 3,
        "algorithm": "threshold",
        "params": {"level": 100},
        "metrics": METRICS,
    }
    values.update(changes)
    return analysis.save_analysis(actor, "C1", db=db, now=NOW, **values)


def opinion(db, record_id, request, actor="rev", **kwargs):
    return analysis.get_or_create_opinion(
        actor, "C1", record_id, db=db, request=request, **kwargs
    )


def test_saved_record_fits_memo_processing_record():
    db = FakeDB()
    record = save(db)
    assert {"record_id", "case_id", "algorithm", "params", "frame"} <= set(record)
    assert analysis.list_analyses("rev", "C1", db=db) == [record]
    assert analysis.list_analyses("boss", "C1", db=db) == [record]


def test_same_result_is_stored_once():
    db = FakeDB()
    assert save(db) == save(db)
    assert save(db, frame=4)["record_id"] != save(db)["record_id"]
    assert len(analysis.list_analyses("rev", "C1", db=db)) == 2


@pytest.mark.parametrize("actor", ["boss", "other"])
def test_only_assigned_reviewer_can_save_or_request(actor):
    db = FakeDB()
    with pytest.raises(PermissionDenied):
        save(db, actor)

    record = save(db)
    request = FakeLLM()
    with pytest.raises(PermissionDenied):
        opinion(db, record["record_id"], request, actor)
    assert request.calls == []


@pytest.mark.parametrize(
    "changes", [{"algorithm": " "}, {"metrics": {}}, {"metrics": {"x": float("nan")}}]
)
def test_invalid_values_are_not_saved(changes):
    with pytest.raises(analysis.AnalysisError):
        save(FakeDB(), **changes)


def test_opinion_is_reused_until_refresh():
    db = FakeDB()
    record_id = save(db)["record_id"]
    request = FakeLLM()

    first = opinion(db, record_id, request)
    assert opinion(db, record_id, request) == first
    assert request.calls == [METRICS]

    second = opinion(db, record_id, request, refresh=True)
    assert second["opinion_id"] != first["opinion_id"]
    saved = analysis.list_opinions("rev", "C1", record_id, db=db)
    assert saved == [first, second]


def test_failed_call_saves_nothing():
    db = FakeDB()
    record_id = save(db)["record_id"]

    def fail(metrics):
        raise llm.LLMError("실패")

    with pytest.raises(llm.LLMError):
        opinion(db, record_id, fail)
    assert analysis.list_opinions("rev", "C1", record_id, db=db) == []


@pytest.mark.parametrize("record_id", ["analysis_0000000000000000", "a/b"])
def test_unknown_record_is_rejected(record_id):
    with pytest.raises(analysis.AnalysisError):
        opinion(FakeDB(), record_id, FakeLLM())


def test_other_reviewer_cannot_save_or_request_on_completed_case():
    """완료된 케이스는 다른 검토자에게도 보이지만 읽기 전용이다. 저장과 LLM 호출은 담당 검토자만."""
    db = FakeDB()
    db.store[f"{cases.CASES_COLLECTION}/C1"]["status"] = "completed"
    with pytest.raises(PermissionDenied):
        save(db, "other")

    record = save(db)  # 담당 검토자는 된다
    request = FakeLLM()
    with pytest.raises(PermissionDenied):
        opinion(db, record["record_id"], request, "other")
    assert request.calls == []
