import pytest

from src.backend import access, cases, worklist
from src.backend.users import ADMIN, REGISTRAR, REVIEWER


def case(case_id, status, assignee=None):
    return {"case_id": case_id, "status": status, "assignee": assignee}


CASES = [
    case("A", cases.RECEIVED),
    case("B", cases.ASSIGNED, "me"),
    case("C", cases.IN_REVIEW, "me"),
    case("D", cases.REVISION, "me"),
    case("E", cases.COMPLETED, "me"),
    {**case("F", cases.COMPLETED, "other"), "public": True},  # 담당 검토자가 공개함
    case("G", cases.IN_REVIEW, "other"),
    case("H", cases.ASSIGNED, "other"),
    {"case_id": "I"},  # Firestore에 아직 없는 케이스 (접수로 본다)
]


def groups(result):
    return {g["key"]: [c["case_id"] for c in g["cases"]] for g in result}


def test_reviewer_worklist_splits_my_cases_and_shared_completed():
    result = worklist.build_worklist(CASES, "me", REVIEWER)
    assert [g["key"] for g in result] == ["todo", "waiting", "mine_done", "shared"]
    assert groups(result) == {
        "todo": ["B", "C"],
        "waiting": ["D"],
        "mine_done": ["E"],
        "shared": ["F"],
    }


def test_reviewer_never_gets_unfinished_cases_of_others():
    every = [c["case_id"] for g in worklist.build_worklist(CASES, "me", REVIEWER) for c in g["cases"]]
    assert "G" not in every and "H" not in every and "A" not in every and "I" not in every


def test_admin_worklist_puts_unassigned_first():
    assert groups(worklist.build_worklist(CASES, "boss", ADMIN)) == {
        "unassigned": ["A", "I"],
        "revision": ["D"],
        "in_progress": ["B", "C", "G", "H"],
        "done": ["E", "F"],
    }


def test_registrar_worklist_puts_revision_first():
    assert groups(worklist.build_worklist(CASES, "reg", REGISTRAR)) == {
        "revision": ["D"],
        "in_progress": ["A", "B", "C", "G", "H", "I"],
        "done": ["E", "F"],
    }


def test_guest_worklist_has_only_completed_cases():
    # Guest: 완료이면서 공개된 케이스만 (E는 완료지만 비공개)
    assert groups(worklist.build_worklist(CASES, None, access.GUEST)) == {"done": ["F"]}


@pytest.mark.parametrize("role", [None, "", "superuser"])
def test_unknown_role_gets_empty_worklist(role):
    assert worklist.build_worklist(CASES, "me", role) == []


def test_status_counts_follow_access_scope():
    assert worklist.status_counts(CASES, "boss", ADMIN) == {
        cases.RECEIVED: 2, cases.ASSIGNED: 2, cases.IN_REVIEW: 2,
        cases.REVISION: 1, cases.COMPLETED: 2,
    }
    # 검토 담당자: 내 케이스 4개 + 다른 사람의 완료 1개
    assert worklist.status_counts(CASES, "me", REVIEWER) == {
        cases.RECEIVED: 0, cases.ASSIGNED: 1, cases.IN_REVIEW: 1,
        cases.REVISION: 1, cases.COMPLETED: 2,
    }
    assert worklist.status_counts(CASES, None, access.GUEST)[cases.COMPLETED] == 1
    assert sum(worklist.status_counts(CASES, None, access.GUEST).values()) == 1


def test_reviewer_load_counts_only_active_cases():
    assert worklist.reviewer_load(CASES, ["me", "other", "idle"]) == {"me": 3, "other": 2, "idle": 0}


def test_masked_names_are_stable_and_hide_ids():
    names = worklist.masked_names(["rev-b", None, "rev-a", "rev-b"])
    assert names == {"rev-a": "검토 담당자 A", "rev-b": "검토 담당자 B"}
    assert worklist.masked_names(["rev-b", "rev-a"]) == names


def test_masked_names_go_past_z():
    names = worklist.masked_names([f"u{i:02d}" for i in range(28)])
    assert names["u25"] == "검토 담당자 Z"
    assert names["u26"] == "검토 담당자 AA"
    assert names["u27"] == "검토 담당자 AB"
