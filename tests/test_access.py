import pytest

from src.backend import access, cases
from src.backend.users import ADMIN, REGISTRAR, REVIEWER, PermissionDenied
from src.review import review_status

GUEST = access.GUEST


def case(status, assignee=None, case_id="SC-N-02"):
    return {"case_id": case_id, "status": status, "assignee": assignee}


def test_status_names_match_case_statuses():
    assert access.IN_REVIEW == cases.IN_REVIEW


def test_completed_name_matches_case_status():
    assert access.COMPLETED == cases.COMPLETED == review_status.COMPLETED


@pytest.mark.parametrize("role", [ADMIN, REGISTRAR])
@pytest.mark.parametrize("status", cases.STATUSES)
def test_admin_and_registrar_see_every_case(role, status):
    assert access.can_view_case(case(status, "someone"), "me", role)


@pytest.mark.parametrize("role", [ADMIN, REGISTRAR])
def test_admin_and_registrar_see_unregistered_case(role):
    # Firestore에 아직 문서가 없는 케이스(로컬 데이터만 있음)
    assert access.can_view_case(None, "me", role)
    assert access.can_view_case({"case_id": "SC-N-02"}, "me", role)


@pytest.mark.parametrize("status", cases.STATUSES)
def test_reviewer_sees_own_case_in_every_status(status):
    assert access.can_view_case(case(status, "me"), "me", REVIEWER)


@pytest.mark.parametrize(
    "status", [cases.RECEIVED, cases.ASSIGNED, cases.IN_REVIEW, cases.REVISION]
)
def test_reviewer_cannot_see_unfinished_case_of_others(status):
    assert not access.can_view_case(case(status, "other"), "me", REVIEWER)


def test_reviewer_sees_completed_case_of_others():
    assert access.can_view_case(case(cases.COMPLETED, "other"), "me", REVIEWER)


def test_reviewer_cannot_see_unregistered_or_unassigned_case():
    assert not access.can_view_case(None, "me", REVIEWER)
    assert not access.can_view_case(case(cases.RECEIVED, None), "me", REVIEWER)
    # uid가 없으면 담당자 없는 케이스와 우연히 같아지지 않아야 한다.
    assert not access.can_view_case(case(cases.ASSIGNED, None), None, REVIEWER)


def test_guest_sees_only_completed_and_public_cases():
    public = {"public": True}
    assert access.can_view_case({**case(cases.COMPLETED, "other"), **public}, None, GUEST)
    # 검토가 끝났어도 담당 검토자가 공개로 정하지 않았으면 Guest는 못 본다
    assert not access.can_view_case(case(cases.COMPLETED, "other"), None, GUEST)
    assert not access.can_view_case({**case(cases.COMPLETED, "o"), "public": "yes"}, None, GUEST)
    for status in (cases.RECEIVED, cases.ASSIGNED, cases.IN_REVIEW, cases.REVISION):
        assert not access.can_view_case({**case(status, "other"), **public}, None, GUEST)
    assert not access.can_view_case(None, None, GUEST)


def test_public_flag_does_not_change_staff_access():
    assert access.can_view_case(case(cases.COMPLETED, "other"), "me", REVIEWER)
    assert access.can_view_case(case(cases.COMPLETED, "other"), "x", ADMIN)


def test_only_assigned_reviewer_sets_public_while_in_review_or_completed():
    for status in (cases.IN_REVIEW, cases.COMPLETED):
        assert access.can_set_public(case(status, "me"), "me", REVIEWER)
        assert not access.can_set_public(case(status, "other"), "me", REVIEWER)
        for role in (ADMIN, REGISTRAR, GUEST):
            assert not access.can_set_public(case(status, "me"), "me", role)
    for status in (cases.RECEIVED, cases.ASSIGNED, cases.REVISION):
        assert not access.can_set_public(case(status, "me"), "me", REVIEWER)
    assert not access.can_set_public(None, "me", REVIEWER)


@pytest.mark.parametrize("role", [None, "", "superuser"])
def test_unknown_role_sees_nothing(role):
    assert not access.can_view_case(case(cases.COMPLETED, "me"), "me", role)


def test_visible_cases_keeps_order_and_filters():
    found = access.visible_cases(
        [
            case(cases.COMPLETED, "other", "A"),
            case(cases.IN_REVIEW, "other", "B"),
            case(cases.ASSIGNED, "me", "C"),
            case(cases.RECEIVED, None, "D"),
        ],
        "me",
        REVIEWER,
    )
    assert [c["case_id"] for c in found] == ["A", "C"]


def test_require_view_raises_for_hidden_case():
    access.require_view(case(cases.ASSIGNED, "me"), "me", REVIEWER)
    with pytest.raises(PermissionDenied, match="볼 권한"):
        access.require_view(case(cases.ASSIGNED, "other"), "me", REVIEWER)
