import pytest

from src.backend import access, users
from src.backend.case_info import STATUS_TONES, case_header
from src.backend.cases import STATUSES

NAMES = {"rev1": "검토자 이"}
STATE = {
    "case_id": "SC-HF-I-01",
    "status": "in_review",
    "assignee": "rev1",
    "exam_type": "cine MRI (SAX)",
    "updated_at": "2026-12-09T15:05:00+00:00",
}


def header(state, role=users.ADMIN, names=NAMES, **kwargs):
    return case_header(state, slice_count=10, phase_count=20, role=role, names=names, **kwargs)


def test_full_header():
    assert header(STATE) == [
        ("케이스", "SC-HF-I-01"),
        ("상태", "검토 중"),
        ("검사 구분", "cine MRI (SAX)"),
        ("영상", "단면 10 × 위상 20"),
        ("담당", "검토자 이"),
        ("최근 변경", "2026-12-10 00:05"),
    ]


def test_missing_state_defaults():
    rows = dict(header(None, case_id="SC-N-02"))
    assert rows["케이스"] == "SC-N-02"
    assert rows["상태"] == "접수"
    assert rows["검사 구분"] == "cine MRI"
    assert rows["담당"] == "미배정"
    assert "최근 변경" not in rows


def test_unknown_assignee_name_is_shortened():
    rows = dict(header({**STATE, "assignee": "abcdefghijkl"}, names={}))
    assert rows["담당"] == "abcdefgh"


def test_guest_sees_masked_assignee():
    rows = dict(header({**STATE, "status": "completed"}, role=access.GUEST))
    assert rows["담당"] == "검토 담당자 A"
    assert "검토자 이" not in repr(rows) and "rev1" not in repr(rows)


def test_guest_keeps_already_masked_label_from_list():
    rows = dict(header(STATE, role=access.GUEST, names={"rev1": "검토 담당자 C"}))
    assert rows["담당"] == "검토 담당자 C"


@pytest.mark.parametrize("role", [users.ADMIN, users.REGISTRAR, users.REVIEWER, access.GUEST])
def test_unassigned_for_every_role(role):
    assert dict(header({"status": "received"}, role=role))["담당"] == "미배정"


def test_status_tones_cover_every_status():
    assert set(STATUS_TONES) == set(STATUSES)
    assert STATUS_TONES == {
        "received": "muted", "assigned": "pale", "in_review": "brand",
        "revision": "deep", "completed": "done",
    }
